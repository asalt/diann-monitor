from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .config import Settings, load_settings
from .logging_utils import configure_logging
from .runner import RemoteCommandRunner
from .script_templates import (
    ScriptTemplateError,
    ScriptTemplateRenderer,
    parse_key_values,
)
from .reflections import analyze_reflections, render_report
from .sync import RsyncSyncer


def _default_config_path() -> Path:
    preferred = Path("config/diann_monitor.yaml")
    if preferred.exists():
        return preferred
    return Path("config/fragpipe_env.yaml")


def _detect_project_root(settings: Settings) -> Path:
    config_dir = settings.config_dir
    if config_dir.name.lower() == "config" and config_dir.parent.exists():
        return config_dir.parent
    return config_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DIA-NN monitor toolkit")
    parser.add_argument(
        "--config",
        type=Path,
        default=_default_config_path(),
        help="Path to configuration YAML (default: config/diann_monitor.yaml, falling back to config/fragpipe_env.yaml)",
    )

    subparsers = parser.add_subparsers(dest="command")

    sync_parser = subparsers.add_parser("sync", help="Synchronize files with the remote host")
    sync_sub = sync_parser.add_subparsers(dest="sync_action")

    push_parser = sync_sub.add_parser("push", help="Push local files to remote")
    push_parser.add_argument("--dry-run", action="store_true", help="Preview rsync operations without applying")

    pull_parser = sync_sub.add_parser("pull", help="Fetch artifacts from remote")
    pull_parser.add_argument("--dry-run", action="store_true", help="Preview rsync operations without applying")
    pull_parser.add_argument("--path", action="append", default=[], help="Additional remote path to pull")
    pull_parser.add_argument(
        "--include-remote-logs",
        action="store_true",
        help="Convenience flag that adds 'logs/' under the remote base directory",
    )

    run_parser = subparsers.add_parser("run", help="Execute FragPipe commands on the remote host")
    run_parser.add_argument("--commands-file", type=Path, help="YAML file describing command batches")
    run_parser.add_argument(
        "--command",
        action="append",
        dest="commands",
        help="Ad-hoc command to execute (can be repeated)",
    )
    run_parser.add_argument("--working-dir", help="Remote working directory (overrides batch values)")
    run_parser.add_argument("--parallel", action="store_true", help="Run provided commands in parallel")
    run_parser.add_argument("--keep-going", action="store_true", help="Continue after failures")

    subparsers.add_parser("show-config", help="Print the loaded configuration for debugging")
    subparsers.add_parser("show-commands", help="List available console scripts and entry points")

    scripts_parser = subparsers.add_parser(
        "generate-scripts",
        help="Render bash scripts from Jinja2 templates defined in a TOML file",
    )
    scripts_parser.add_argument(
        "--scripts-config",
        type=Path,
        default=Path("config/scripts.toml"),
        help="Path to scripts TOML definition (default: config/scripts.toml)",
    )
    scripts_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview template rendering without writing files",
    )
    scripts_parser.add_argument(
        "--var",
        dest="vars",
        action="append",
        default=[],
        help="Global KEY=VALUE to merge into every template context (repeatable)",
    )
    scripts_parser.add_argument(
        "--alias",
        dest="aliases",
        action="append",
        default=[],
        help="Apply a named alias from the scripts config (repeatable)",
    )

    reflections_parser = subparsers.add_parser(
        "analyze-reflections",
        help="Cluster agent reflections JSONL logs for thematic summaries",
    )
    reflections_parser.add_argument(
        "--log",
        type=Path,
        default=Path("dev/logs/agent_reflections.jsonl"),
        help="Path to reflections JSONL file",
    )
    reflections_parser.add_argument(
        "--clusters",
        type=int,
        default=3,
        help="Number of clusters to compute",
    )
    reflections_parser.add_argument(
        "--components",
        type=int,
        default=5,
        help="Latent dimensions to preserve during embedding",
    )
    reflections_parser.add_argument(
        "--max-vocab",
        type=int,
        default=1000,
        help="Maximum vocabulary size",
    )
    reflections_parser.add_argument(
        "--export",
        type=Path,
        help="Optional path to write JSON summary",
    )
    reflections_parser.add_argument(
        "--top-terms",
        type=int,
        default=8,
        help="Number of cluster-level keywords to display",
    )
    reflections_parser.add_argument(
        "--top-entry-terms",
        type=int,
        default=5,
        help="Number of per-entry keywords to display",
    )

    return parser


def _print_command_catalog() -> None:
    commands = [
        ("diann-monitor", "Primary CLI for sync and remote execution"),
        ("fragpipe-env", "Legacy alias for diann-monitor"),
        ("diann-log-plots", "Parse DIA-NN logs, build plots/CSV exports"),
        ("psm-tools", "Inspect and plot PSM exports"),
        ("diann-report", "Summarise DIA-NN report parquet files"),
        ("diann-xic", "Summarise DIA-NN XIC parquet files"),
        ("diann-monitor generate-scripts", "Render bash scripts from Jinja2 templates"),
        ("diann-monitor analyze-reflections", "Cluster agent reflections for themes"),
        ("python -m diann_monitor.diann_log_plots", "Module form of diann-log-plots"),
        ("python -m diann_monitor.cli", "Module form of diann-monitor"),
        ("python -m diann_monitor.diann_report", "Module form of diann-report"),
        ("python -m diann_monitor.diann_xic", "Module form of diann-xic"),
    ]
    print("Available commands:\n")
    width = max(len(name) for name, _ in commands)
    for name, desc in commands:
        print(f"  {name.ljust(width)}  {desc}")



def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 1

    if args.command == "show-commands":
        _print_command_catalog()
        return 0

    if args.command == "analyze-reflections":
        project_root = Path.cwd()
        log_path = args.log if args.log.is_absolute() else project_root / args.log
        try:
            summary = analyze_reflections(
                log_path,
                clusters=args.clusters,
                components=args.components,
                max_vocab=args.max_vocab,
                top_terms=args.top_terms,
                top_entry_terms=args.top_entry_terms,
            )
        except Exception as exc:  # pragma: no cover - CLI surface
            print(f"Error: {exc}")
            return 1
        report = render_report(summary)
        print(report)
        if args.export:
            export_path = args.export if args.export.is_absolute() else project_root / args.export
            export_path.parent.mkdir(parents=True, exist_ok=True)
            with export_path.open("w", encoding="utf-8") as handle:
                json.dump(summary, handle, indent=2)
            print(f"Wrote {export_path}")
        return 0

    settings = load_settings(args.config)
    project_root = _detect_project_root(settings)
    log_dir = settings.logging.local_log_dir
    if not log_dir.is_absolute():
        log_dir = project_root / log_dir
    logger = configure_logging("diann_monitor", log_dir, settings.logging.level)
    logger.debug("Loaded settings from %s", settings.config_path)

    syncer = RsyncSyncer(settings, logger, base_path=project_root)
    runner = RemoteCommandRunner(settings, logger, base_path=project_root)

    if args.command == "sync":
        if args.sync_action == "push":
            syncer.push(dry_run=args.dry_run)
            return 0
        if args.sync_action == "pull":
            additional_paths = [Path(p) for p in args.path]
            if args.include_remote_logs:
                additional_paths.append(Path("logs"))
            syncer.pull(dry_run=args.dry_run, paths=list(settings.pull.pull_paths) + additional_paths)
            return 0
        parser.print_help()
        return 1

    if args.command == "run":
        commands = args.commands or []
        if args.commands_file:
            parallel_override = args.parallel if args.parallel else None
            keep_going_override = args.keep_going if args.keep_going else None
            runner.run_batch_file(
                args.commands_file,
                parallel_override=parallel_override,
                keep_going_override=keep_going_override,
            )
        if commands:
            runner.run_commands(
                commands,
                working_dir=args.working_dir,
                parallel=args.parallel,
                keep_going=args.keep_going,
                pool_size=settings.commands.parallel_pool_size,
            )
        if not args.commands_file and not commands:
            parser.error("Provide --commands-file or at least one --command")
        return 0

    if args.command == "show-config":
        print(settings.to_json())
        return 0

    if args.command == "generate-scripts":
        renderer = ScriptTemplateRenderer(project_root, logger)
        config_path = args.scripts_config
        if not config_path.is_absolute():
            config_path = project_root / config_path
        try:
            extras = parse_key_values(args.vars)
            renderer.render_from_config(
                config_path,
                dry_run=args.dry_run,
                global_vars=extras,
                aliases=args.aliases,
            )
        except ScriptTemplateError as exc:
            logger.error(str(exc))
            return 1
        if args.dry_run:
            logger.info("Dry-run complete; no files written")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
