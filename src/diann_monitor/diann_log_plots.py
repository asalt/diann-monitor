#!/usr/bin/env python3
"""
Parse DIA-NN logs and plot progress/ID counts.

Now with:
  - Skips "empty" logs that contain no FDR lines.
  - Aggregate plots (1% FDR by default, configurable):
      * combined_<fdr>_over_time.png
      * latest_<fdr>_bar.png (per FDR curve)
      * cumulative_<fdr>_over_time.png (per-log cumulative overlays)
  - Per-run folders mirror the per-log views with IDs-over-time and cumulative
    overlays for the selected aggregate FDR curve, plus an "all FDRs" cumulative
    panel and CSV per run.

Usage:
  diann-log-plots "logs/diann*.log"
  python -m diann_monitor.diann_log_plots "logs/diann*.log"

Additional options:
  --aggregate-fdr {50,5,1,0.1}     Aggregate plots focus on this FDR curve (default: 1)
  --outdir PATH                    Output directory for CSV/PNG artifacts (default: diann_plots)
  --sort {name,aggregate,duration} Order summary + aggregate views (default: name)
  --label-width INT                Wrap display labels at roughly this width (default: 20 characters)
  --no-pretty-labels               Keep raw log names (skip separator cleanup + wrapping)
  --replace-plots/--keep-plots     Overwrite existing PNGs (default: replace)
  --replace-data/--keep-data       Overwrite CSV/TSV exports (default: keep existing)
"""
import csv
import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple
import matplotlib

# ``Agg`` backend ensures plots render in headless environments (CLI/CI).
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import typer

from .diann.constants import FDR_ORDER, FDR_SERIES, SORT_CHOICES
from .diann.output import (
    expand_patterns,
    plot_batches_facet,
    plot_cumulative,
    plot_cumulative_all_ids,
    plot_runs_facet,
    prettify_label,
    write_log_outputs,
    cumulative_value,
)
from .diann.parser import (
    BatchEvent,
    DiannEvent,
    DiannLogStream,
    MetadataEvent,
    RunEvent,
    SnapshotEvent,
    StartEvent,
    parse_log,
)


app = typer.Typer(
    add_completion=False,
    help="Parse DIA-NN logs and visualize identification progress",
    context_settings={"help_option_names": ["-h", "--help"]},
)

def _validate_aggregate_choice(value: str) -> str:
    value = value.strip()
    if value not in FDR_SERIES:
        raise typer.BadParameter(f"Expected one of {', '.join(FDR_SERIES.keys())}")
    return value


def _validate_sort_choice(value: str) -> str:
    value = value.strip()
    if value not in SORT_CHOICES:
        raise typer.BadParameter(f"Expected one of {', '.join(SORT_CHOICES)}")
    return value




def _sort_records(records: List[Dict[str, Any]], mode: str, aggregate_key: str) -> None:
    agg_field = FDR_SERIES[aggregate_key]["field"]

    def aggregate_total(rec: Dict) -> int:
        return cumulative_value(rec["data"][agg_field])

    if mode == "aggregate":
        records.sort(key=aggregate_total, reverse=True)
    elif mode == "duration":
        records.sort(key=lambda rec: rec["data"]["times_min"][-1] if rec["data"]["times_min"] else 0, reverse=True)
    else:
        records.sort(key=lambda rec: rec["name"])


def _event_to_payload(log_path: str, event: DiannEvent) -> Dict[str, Any]:
    payload = {"log": log_path, "kind": event.kind}
    if isinstance(event, SnapshotEvent):
        minutes = event.minutes
        if isinstance(minutes, float) and (math.isnan(minutes) or math.isinf(minutes)):
            minutes = None
        payload.update({
            "minutes": minutes,
            "ids50": event.ids50,
            "ids5": event.ids5,
            "ids1": event.ids1,
            "ids01": event.ids01,
            "run": event.run,
            "batch_index": event.batch_index,
            "batch_total": event.batch_total,
            "ordinal": event.ordinal,
        })
    elif isinstance(event, RunEvent):
        payload.update({
            "name": event.name,
            "raw_path": event.raw_path,
            "sequence": event.sequence,
            "file_index": event.file_index,
            "file_total": event.file_total,
        })
    elif isinstance(event, BatchEvent):
        payload.update({
            "run": event.run,
            "batch_index": event.batch_index,
            "batch_total": event.batch_total,
        })
    elif isinstance(event, MetadataEvent):
        payload.update({
            "scope": event.scope,
            "run": event.run,
            "data": event.data,
        })
    elif isinstance(event, StartEvent):
        payload["timestamp"] = event.timestamp.isoformat() if event.timestamp else None
    else:
        payload["data"] = asdict(event)
    return payload


@app.command()
def stream(
    patterns: List[str] = typer.Argument(..., metavar="PATTERN", help="Glob pattern(s) pointing to DIA-NN logs"),
    kinds: List[str] = typer.Option(
        [],
        "--kind",
        "-k",
        help="Filter event kinds to emit (repeatable)",
    ),
) -> None:
    """Stream DIA-NN log events as JSON lines."""

    logs = expand_patterns(patterns)
    if not logs:
        pat_display = ", ".join(patterns)
        typer.echo(f"No logs matched patterns: {pat_display}")
        raise typer.Exit(code=1)

    allowed = {kind.lower() for kind in kinds if kind}
    for log_path in logs:
        stream = DiannLogStream(log_path)
        for event in stream.iter_events():
            if allowed and event.kind not in allowed:
                continue
            typer.echo(json.dumps(_event_to_payload(log_path, event)))



@app.command()
def plot(
    patterns: List[str] = typer.Argument(..., metavar="PATTERN", help="Glob pattern(s) pointing to DIA-NN logs"),
    aggregate_fdr: str = typer.Option(
        "1",
        "--aggregate-fdr",
        "-f",
        callback=_validate_aggregate_choice,
        help="FDR curve to highlight in aggregate visuals",
        show_default=True,
    ),
    outdir: Path = typer.Option(
        Path("diann_plots"),
        "--outdir",
        "-o",
        help="Output directory for CSV/PNG artifacts",
        show_default=True,
    ),
    sort: str = typer.Option(
        "name",
        "--sort",
        "-s",
        callback=_validate_sort_choice,
        help="Ordering for summary rows and aggregate plots",
        show_default=True,
    ),
    dpi: int = typer.Option(150, "--dpi", help="Figure DPI for saved PNGs", show_default=True, min=50),
    alpha: float = typer.Option(
        0.65,
        "--alpha",
        help="Line transparency for overlays (0..1)",
        min=0.0,
        max=1.0,
        show_default=True,
    ),
    ids_figsize: str = typer.Option(
        "9.5x5.0",
        "--ids-figsize",
        help="Figure size (WxH) for per-log and per-run plots",
        show_default=True,
    ),
    agg_figsize: str = typer.Option(
        "8x5",
        "--agg-figsize",
        help="Figure size (WxH) for combined/cumulative plots",
        show_default=True,
    ),
    label_width: int = typer.Option(
        20,
        "--label-width",
        help="Wrap display labels at roughly this width",
        show_default=True,
        min=0,
    ),
    pretty_labels: bool = typer.Option(
        True,
        "--pretty-labels/--no-pretty-labels",
        help="Toggle separator cleanup and wrapping for labels",
        show_default=True,
    ),
    replace_plots: bool = typer.Option(
        True,
        "--replace-plots/--keep-plots",
        help="Overwrite existing PNG outputs",
        show_default=True,
    ),
    replace_data: bool = typer.Option(
        False,
        "--replace-data/--keep-data",
        help="Overwrite existing CSV/TSV exports",
        show_default=True,
    ),
) -> None:
    """Parse DIA-NN logs, export per-log CSV/PNG artifacts, and build aggregate plots."""

    outdir.mkdir(exist_ok=True, parents=True)

    def _parse_figsize(spec: str, default: Tuple[float, float]) -> Tuple[float, float]:
        try:
            parts = spec.lower().replace(" ", "").split("x")
            if len(parts) == 2:
                w = float(parts[0])
                h = float(parts[1])
                if w > 0 and h > 0:
                    return (w, h)
        except Exception:
            pass
        return default

    ids_size = _parse_figsize(ids_figsize, (9.5, 5.0))
    agg_size = _parse_figsize(agg_figsize, (8.0, 5.0))

    logs = expand_patterns(patterns)
    if not logs:
        pat_display = ", ".join(patterns)
        typer.echo(f"No logs matched patterns: {pat_display}")
        raise typer.Exit(code=1)

    agg_cfg = FDR_SERIES[aggregate_fdr]

    records: List[Dict[str, Any]] = []
    for log in logs:
        data = parse_log(log)
        name = Path(log).name
        if not data["times_min"]:
            continue

        latest_summary = write_log_outputs(
            name,
            data,
            outdir,
            aggregate_fdr,
            agg_cfg,
            label_width,
            pretty_labels,
            dpi,
            ids_size,
            alpha,
            replace_data,
            replace_plots,
        )
        records.append({"name": name, "data": data, "latest": latest_summary})

    if not records:
        typer.echo("Matched logs but none contained FDR lines; nothing to plot.")
        raise typer.Exit()

    _sort_records(records, sort, aggregate_fdr)

    sum_path = outdir / "summary_latest.csv"
    cumulative_columns = [f"{FDR_SERIES[key]['column']}_cumulative" for key in FDR_ORDER]
    fieldnames = [
        "log",
        "precursors",
        "files_total",
        "runs_seen",
        "latest_minutes",
        "progress_fraction",
        "eta_minutes",
        "eta_minutes_remaining",
    ] + [FDR_SERIES[key]["column"] for key in FDR_ORDER] + cumulative_columns
    summary_written = False
    if replace_data or not sum_path.exists():
        with open(sum_path, "w", newline="") as sf:
            writer = csv.DictWriter(sf, fieldnames=fieldnames)
            writer.writeheader()
            for rec in records:
                writer.writerow(rec["latest"])
        summary_written = True

    agg_cfg = FDR_SERIES[aggregate_fdr]
    display_names = [prettify_label(rec["name"], label_width, pretty_labels) for rec in records]

    combined_path = outdir / f"combined_{agg_cfg['slug']}_over_time.png"
    plot_reports: List[Dict[str, Any]] = []
    if replace_plots or not combined_path.exists():
        fig = plt.figure(figsize=agg_size)
        for rec, display in zip(records, display_names):
            plt.plot(
                rec["data"]["times_min"],
                rec["data"][agg_cfg["field"]],
                label=display,
                alpha=alpha,
            )
        plt.title(f"{agg_cfg['label']} over time")
        plt.xlabel("minutes")
        plt.ylabel(agg_cfg["label"])
        if len(records) <= 10:
            plt.legend(loc="best")
        plt.tight_layout()
        plt.savefig(combined_path, dpi=dpi)
        plt.close(fig)
        plot_reports.append({"path": combined_path, "written": True})
    else:
        plot_reports.append({"path": combined_path, "written": False})

    bar_reports: List[Dict[str, Any]] = []
    for key in FDR_ORDER:
        cfg = FDR_SERIES[key]
        cumulative_values = [cumulative_value(rec["data"][cfg["field"]]) for rec in records]
        bar_path = outdir / f"latest_{cfg['slug']}_bar.png"
        if replace_plots or not bar_path.exists():
            fig = plt.figure(figsize=(max(7, 0.32 * len(display_names) + 3), 5))
            xtick_rotation = 0 if pretty_labels else 90
            plt.bar(range(len(display_names)), cumulative_values)
            plt.xticks(range(len(display_names)), display_names, rotation=xtick_rotation)
            plt.ylabel(f"Cumulative {cfg['label']}")
            plt.title(f"Cumulative {cfg['label']} per log")
            plt.tight_layout()
            plt.savefig(bar_path, dpi=dpi)
            plt.close(fig)
            bar_reports.append({"path": bar_path, "written": True})
        else:
            bar_reports.append({"path": bar_path, "written": False})

    cumulative_report = plot_cumulative(
        records,
        agg_cfg,
        outdir,
        label_width,
        pretty_labels,
        dpi,
        replace_plots,
        replace_data,
        agg_size,
        alpha,
    )
    cumulative_all_report = plot_cumulative_all_ids(
        records,
        outdir,
        dpi,
        replace_plots,
        replace_data,
        agg_size,
        alpha,
    )

    if records:
        typer.echo("Progress estimates:")
        for rec in records:
            latest = rec["latest"]
            progress_val = latest.get("progress_fraction")
            eta_remaining = latest.get("eta_minutes_remaining")
            eta_total = latest.get("eta_minutes")
            label = rec["name"]
            if isinstance(progress_val, (int, float)):
                progress_pct = round(progress_val * 100, 2)
                if isinstance(eta_remaining, (int, float)) and isinstance(eta_total, (int, float)):
                    typer.echo(
                        f" - {label}: {progress_pct}% complete, ETA total {eta_total} min (remaining {eta_remaining} min)"
                    )
                else:
                    typer.echo(f" - {label}: {progress_pct}% complete")
            else:
                typer.echo(f" - {label}: insufficient data for progress estimate")

    run_facets: List[Dict[str, Any]] = []
    batch_facets: List[Dict[str, Any]] = []
    global_batch_tables: List[Dict[str, Any]] = []
    log_csv_written = 0
    log_csv_kept = 0
    total_run_timeseries_written = 0
    total_run_timeseries_kept = 0
    total_run_batch_written = 0
    total_run_batch_kept = 0
    total_run_plot_written = 0
    total_run_plot_kept = 0
    total_run_cumulative_written = 0
    total_run_cumulative_kept = 0
    total_run_cumulative_all_plot_written = 0
    total_run_cumulative_all_plot_kept = 0
    total_run_cumulative_all_csv_written = 0
    total_run_cumulative_all_csv_kept = 0
    for rec in records:
        artifacts = rec["data"].setdefault("artifacts", {})
        main_csv = artifacts.get("main_csv")
        if main_csv:
            if main_csv.get("written"):
                log_csv_written += 1
            else:
                log_csv_kept += 1
        runs = rec["data"].get("runs") or {}
        run_facet = plot_runs_facet(
            rec["name"],
            runs,
            agg_cfg,
            outdir,
            label_width,
            pretty_labels,
            dpi,
            replace_plots,
            alpha,
        )
        if run_facet:
            artifacts["run_facet"] = run_facet
            run_facets.append(run_facet)

        batch_facet = plot_batches_facet(
            rec["name"],
            runs,
            agg_cfg,
            outdir,
            label_width,
            pretty_labels,
            dpi,
            replace_plots,
            alpha,
        )
        if batch_facet:
            artifacts["batch_facet"] = batch_facet
            batch_facets.append(batch_facet)

        for info in artifacts.get("run_timeseries", []):
            if info.get("written"):
                total_run_timeseries_written += 1
            else:
                total_run_timeseries_kept += 1
        for info in artifacts.get("run_batches", []):
            if info.get("written"):
                total_run_batch_written += 1
            else:
                total_run_batch_kept += 1
        for info in artifacts.get("run_plots", []):
            if info.get("written"):
                total_run_plot_written += 1
            else:
                total_run_plot_kept += 1
        for info in artifacts.get("run_cumulative", []):
            if info.get("written"):
                total_run_cumulative_written += 1
            else:
                total_run_cumulative_kept += 1
        for info in artifacts.get("run_cumulative_all", []):
            if isinstance(info, dict):
                plot_info = info.get("plot")
                csv_info = info.get("csv")
                if plot_info:
                    if plot_info.get("written"):
                        total_run_cumulative_all_plot_written += 1
                    else:
                        total_run_cumulative_all_plot_kept += 1
                if csv_info:
                    if csv_info.get("written"):
                        total_run_cumulative_all_csv_written += 1
                    else:
                        total_run_cumulative_all_csv_kept += 1
        batch_table = artifacts.get("global_batches")
        if batch_table:
            global_batch_tables.append(batch_table)

    typer.echo(f"Wrote {len(records)} non-empty logs to CSV/PNG in: {outdir}")
    summary_status = " (written)" if summary_written else " (kept existing)"
    typer.echo(f"Summary: {sum_path}{summary_status}")

    if plot_reports:
        typer.echo("Aggregate plots:")
        for report in plot_reports:
            status = " (written)" if report.get("written") else " (kept)"
            typer.echo(f" - {report['path']}{status}")

    if bar_reports:
        typer.echo("Bar plots:")
        for report in bar_reports:
            status = " (written)" if report.get("written") else " (kept)"
            typer.echo(f" - {report['path']}{status}")

    if cumulative_report:
        typer.echo("Cumulative plot:")
        status_plot = " (written)" if cumulative_report["plot"].get("written") else " (kept)"
        typer.echo(f" - {cumulative_report['plot']['path']}{status_plot}")
        status_csv = " (written)" if cumulative_report["csv"].get("written") else " (kept)"
        typer.echo(f" - {cumulative_report['csv']['path']}{status_csv}")

    if cumulative_all_report:
        typer.echo("Cumulative IDs (all FDRs):")
        status_plot = " (written)" if cumulative_all_report["plot"].get("written") else " (kept)"
        typer.echo(f" - {cumulative_all_report['plot']['path']}{status_plot}")
        status_csv = " (written)" if cumulative_all_report["csv"].get("written") else " (kept)"
        typer.echo(f" - {cumulative_all_report['csv']['path']}{status_csv}")

    if run_facets:
        typer.echo("Run facets:")
        for report in run_facets:
            status = " (written)" if report.get("written") else " (kept)"
            typer.echo(f" - {report['path']}{status}")

    if batch_facets:
        typer.echo("Batch facets:")
        for report in batch_facets:
            status = " (written)" if report.get("written") else " (kept)"
            typer.echo(f" - {report['path']}{status}")

    if global_batch_tables:
        typer.echo("Batch tables:")
        for report in global_batch_tables:
            status = " (written)" if report.get("written") else " (kept)"
            typer.echo(f" - {report['path']}{status}")

    if log_csv_written or log_csv_kept:
        typer.echo(
            "Log timeseries CSVs: wrote "
            f"{log_csv_written}, kept {log_csv_kept}"
        )
    if total_run_timeseries_written or total_run_timeseries_kept:
        typer.echo(
            "Run timeseries CSVs: wrote "
            f"{total_run_timeseries_written}, kept {total_run_timeseries_kept}"
        )
    if total_run_batch_written or total_run_batch_kept:
        typer.echo(
            "Run batch CSVs: wrote "
            f"{total_run_batch_written}, kept {total_run_batch_kept}"
        )
    if total_run_plot_written or total_run_plot_kept:
        typer.echo(
            "Run plots: wrote "
            f"{total_run_plot_written}, kept {total_run_plot_kept}"
        )
    if total_run_cumulative_written or total_run_cumulative_kept:
        typer.echo(
            "Run cumulative plots: wrote "
            f"{total_run_cumulative_written}, kept {total_run_cumulative_kept}"
        )
    if total_run_cumulative_all_plot_written or total_run_cumulative_all_plot_kept:
        typer.echo(
            "Run cumulative (all FDRs) plots: wrote "
            f"{total_run_cumulative_all_plot_written}, kept {total_run_cumulative_all_plot_kept}"
        )
    if total_run_cumulative_all_csv_written or total_run_cumulative_all_csv_kept:
        typer.echo(
            "Run cumulative (all FDRs) CSVs: wrote "
            f"{total_run_cumulative_all_csv_written}, kept {total_run_cumulative_all_csv_kept}"
        )


def main() -> None:
    """Helper to allow `python diann_log_plots.py ...` execution."""
    app()


if __name__ == "__main__":
    main()
