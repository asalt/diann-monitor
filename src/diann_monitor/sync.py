from __future__ import annotations

import shlex
import subprocess
from pathlib import Path
from typing import Iterable, List, Optional

from .config import Settings


class RsyncSyncer:
    def __init__(self, settings: Settings, logger, base_path: Optional[Path] = None) -> None:
        self.settings = settings
        self.logger = logger
        self.base_path = Path(base_path or settings.config_dir).resolve()

    # Synchronize local files to remote host
    def push(self, dry_run: bool = False) -> None:
        local_paths = self._resolve_local_paths(self.settings.sync.local_sync_paths)
        if not local_paths:
            self.logger.warning("No local paths defined for synchronization; skipping push")
            return

        for source in local_paths:
            if not source.exists():
                self.logger.warning("Skipping missing path: %s", source)
                continue
            cmd = self._build_rsync_command(
                source=str(source) + ("/" if source.is_dir() else ""),
                destination=self._remote_destination(self.settings.sync.remote_sync_dir),
                dry_run=dry_run,
            )
            self._run(cmd)

    # Fetch remote artifacts back to local workspace
    def pull(self, dry_run: bool = False, paths: Optional[Iterable[Path]] = None) -> None:
        destination = (self.base_path / self.settings.pull.local_destination).resolve()
        destination.mkdir(parents=True, exist_ok=True)
        to_fetch = list(paths) if paths is not None else list(self.settings.pull.pull_paths)
        if not to_fetch:
            self.logger.warning("No remote pull paths defined; skipping pull")
            return
        for remote_path in to_fetch:
            cmd = self._build_rsync_command(
                source=self._remote_destination(remote_path),
                destination=str(destination),
                dry_run=dry_run,
            )
            self._run(cmd)

    # Build rsync command with ssh options, include/exclude patterns, and flags.
    def _build_rsync_command(self, source: str, destination: str, dry_run: bool) -> List[str]:
        cmd = ["rsync", *self.settings.sync.rsync_base_flags]
        if dry_run:
            cmd.append("--dry-run")
        include_file = self.settings.sync.include_file
        if include_file:
            include_path = include_file if include_file.is_absolute() else (self.base_path / include_file)
            cmd.append(f"--include-from={include_path}")
        for pattern in self.settings.sync.exclude_patterns:
            cmd.append(f"--exclude={pattern}")
        cmd.extend(self._build_remote_shell())
        cmd.extend([source, destination])
        return cmd

    def _build_remote_shell(self) -> List[str]:
        ssh_parts = ["ssh", "-p", str(self.settings.remote.port)]
        if self.settings.remote.ssh_key:
            ssh_parts.extend(["-i", str(self.settings.remote.ssh_key)])
        if self.settings.remote.ssh_options:
            ssh_parts.extend(shlex.split(self.settings.remote.ssh_options))
        return ["-e", " ".join(ssh_parts)]

    def _remote_destination(self, remote_path: Path) -> str:
        remote = self.settings.remote
        target = remote_path
        if not target.is_absolute():
            target = remote.base_dir / target
        return f"{remote.user}@{remote.host}:{target}"

    def _resolve_local_paths(self, paths: Iterable[Path]) -> List[Path]:
        resolved = []
        for entry in paths:
            candidate = (self.base_path / entry).resolve() if not entry.is_absolute() else entry
            resolved.append(candidate)
        return resolved

    def _run(self, cmd: List[str]) -> None:
        self.logger.info("Running: %s", " ".join(cmd))
        subprocess.run(cmd, check=True)
