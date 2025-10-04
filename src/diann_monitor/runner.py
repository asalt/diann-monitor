from __future__ import annotations

import datetime as dt
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable, List, Optional

import yaml

from .config import Settings


class RemoteCommandRunner:
    def __init__(self, settings: Settings, logger, base_path: Optional[Path] = None) -> None:
        self.settings = settings
        self.logger = logger
        self.base_path = Path(base_path or settings.config_dir).resolve()
        self.log_dir = (self.base_path / settings.logging.local_log_dir / "remote_runs").resolve()
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._ssh_base = self._build_ssh_base()

    def run_batch_file(
        self,
        commands_file: Path,
        parallel_override: Optional[bool] = None,
        keep_going_override: Optional[bool] = None,
    ) -> None:
        payload = self._load_commands(commands_file)
        batches = payload.get("batches", [])
        if not batches:
            self.logger.warning("No batches defined in %s", commands_file)
            return

        for batch in batches:
            batch_name = batch.get("name", "batch")
            commands = batch.get("commands", [])
            if not commands:
                self.logger.info("Skipping empty batch '%s'", batch_name)
                continue
            mode = batch.get("mode", "sequential").lower()
            working_dir = batch.get("working_dir")
            run_parallel = parallel_override if parallel_override is not None else mode == "parallel"
            keep_going = keep_going_override if keep_going_override is not None else self.settings.commands.keep_going
            self.logger.info(
                "Executing batch '%s' (%s) with %d commands",
                batch_name,
                "parallel" if run_parallel else "sequential",
                len(commands),
            )
            self.run_commands(
                commands=commands,
                working_dir=working_dir,
                parallel=run_parallel,
                keep_going=keep_going,
                pool_size=self.settings.commands.parallel_pool_size,
                batch_name=batch_name,
            )

    def run_commands(
        self,
        commands: Iterable[str],
        working_dir: Optional[str] = None,
        parallel: bool = False,
        keep_going: bool = False,
        pool_size: Optional[int] = None,
        batch_name: str = "adhoc",
    ) -> None:
        commands = list(commands)
        if not commands:
            self.logger.info("No commands to run")
            return

        if parallel:
            self._run_parallel(commands, working_dir, keep_going, pool_size, batch_name)
        else:
            self._run_sequential(commands, working_dir, keep_going, batch_name)

    def run_single(self, command: str, working_dir: Optional[str] = None) -> int:
        return self._execute(command, working_dir, batch_name="single", index=0)

    # internal helpers -----------------------------------------------------

    def _run_sequential(self, commands: List[str], working_dir: Optional[str], keep_going: bool, batch_name: str) -> None:
        for index, command in enumerate(commands):
            return_code = self._execute(command, working_dir, batch_name, index)
            if return_code != 0:
                msg = f"Command failed (exit {return_code}): {command}"
                if keep_going:
                    self.logger.error("%s | continuing due to keep_going", msg)
                else:
                    self.logger.error("%s | stopping batch", msg)
                    break

    def _run_parallel(
        self,
        commands: List[str],
        working_dir: Optional[str],
        keep_going: bool,
        pool_size: Optional[int],
        batch_name: str,
    ) -> None:
        pool_limit = pool_size or self.settings.commands.parallel_pool_size
        futures = {}
        with ThreadPoolExecutor(max_workers=pool_limit) as executor:
            for index, command in enumerate(commands):
                futures[executor.submit(self._execute, command, working_dir, batch_name, index)] = command
            for future in as_completed(futures):
                command = futures[future]
                try:
                    return_code = future.result()
                except Exception as exc:  # pragma: no cover - subprocess errors propagate
                    self.logger.exception("Command raised exception: %s", command)
                    if not keep_going:
                        raise exc
                    continue
                if return_code != 0:
                    self.logger.error("Command failed (exit %s): %s", return_code, command)
                    if not keep_going:
                        raise RuntimeError(f"Command failed: {command}")

    def _execute(self, command: str, working_dir: Optional[str], batch_name: str, index: int) -> int:
        timestamp = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        logfile = self.log_dir / f"{batch_name}_{index:02d}_{timestamp}.log"
        remote_command = self._prepare_remote_command(command, working_dir)
        ssh_cmd = [*self._ssh_base, remote_command]
        self.logger.info("Running remote command: %s", command)
        with logfile.open("w", encoding="utf-8") as stream:
            stream.write(f"# Command: {command}\n")
            stream.write(f"# Started: {dt.datetime.utcnow().isoformat()}Z\n")
            stream.flush()
            result = subprocess.run(
                ssh_cmd,
                stdout=stream,
                stderr=subprocess.STDOUT,
                text=True,
            )
        if result.returncode == 0:
            self.logger.info("Command succeeded: %s", command)
        else:
            self.logger.error("Command failed with exit %s: %s", result.returncode, command)
        return result.returncode

    def _prepare_remote_command(self, command: str, working_dir: Optional[str]) -> str:
        remote_dir = None
        if working_dir:
            candidate = Path(working_dir)
            remote_dir = candidate if candidate.is_absolute() else self.settings.remote.base_dir / candidate
        if remote_dir:
            cmd = f"cd {shlex.quote(str(remote_dir))} && {command}"
        else:
            cmd = command
        return cmd

    def _build_ssh_base(self) -> List[str]:
        remote = self.settings.remote
        ssh_cmd = ["ssh", "-p", str(remote.port)]
        if self.settings.commands.ssh_multiplex:
            control_path = Path("~/.ssh/diann_monitor_%s_%s" % (remote.host, remote.port)).expanduser()
            ssh_cmd.extend(
                [
                    "-o",
                    f"ControlPath={control_path}",
                    "-o",
                    "ControlMaster=auto",
                    "-o",
                    "ControlPersist=600",
                ]
            )
        if remote.ssh_key:
            ssh_cmd.extend(["-i", str(remote.ssh_key)])
        if remote.ssh_options:
            ssh_cmd.extend(shlex.split(remote.ssh_options))
        ssh_cmd.append(f"{remote.user}@{remote.host}")
        return ssh_cmd

    def _load_commands(self, commands_file: Path) -> dict:
        path = commands_file if commands_file.is_absolute() else (self.base_path / commands_file)
        with path.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}
