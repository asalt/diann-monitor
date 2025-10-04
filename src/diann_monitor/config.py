from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


@dataclasses.dataclass
class RemoteConfig:
    host: str
    user: str
    port: int
    base_dir: Path
    ssh_key: Optional[Path]
    ssh_options: Optional[str]


@dataclasses.dataclass
class SyncConfig:
    local_sync_paths: List[Path]
    remote_sync_dir: Path
    rsync_base_flags: List[str]
    include_file: Optional[Path]
    exclude_patterns: List[str]


@dataclasses.dataclass
class PullConfig:
    pull_paths: List[Path]
    local_destination: Path


@dataclasses.dataclass
class LoggingConfig:
    local_log_dir: Path
    level: str


@dataclasses.dataclass
class CommandDefaults:
    default_batch_file: Optional[Path]
    ssh_multiplex: bool
    parallel_pool_size: int
    keep_going: bool


@dataclasses.dataclass
class Settings:
    remote: RemoteConfig
    sync: SyncConfig
    pull: PullConfig
    logging: LoggingConfig
    commands: CommandDefaults
    raw: Dict[str, Any]
    config_path: Path
    config_dir: Path

    def to_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), default=str, indent=2)


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        return yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Configuration file not found: {path}") from exc


def load_settings(config_path: Path | str) -> Settings:
    path = Path(config_path).expanduser().resolve()
    payload = _load_yaml(path)

    remote_section = payload.get("remote", {})
    sync_section = payload.get("sync", {})
    pull_section = payload.get("pull", {})
    logging_section = payload.get("logging", {})
    command_section = payload.get("commands", {})

    remote = RemoteConfig(
        host=_require(remote_section, "host", path),
        user=_require(remote_section, "user", path),
        port=int(remote_section.get("port", 22)),
        base_dir=Path(_require(remote_section, "base_dir", path)),
        ssh_key=Path(remote_section["ssh_key"]).expanduser() if remote_section.get("ssh_key") else None,
        ssh_options=remote_section.get("ssh_options"),
    )

    sync = SyncConfig(
        local_sync_paths=[Path(p) for p in sync_section.get("local_sync_paths", [])],
        remote_sync_dir=Path(_require(sync_section, "remote_sync_dir", path)),
        rsync_base_flags=[str(flag) for flag in sync_section.get("rsync_base_flags", ["-az", "--info=progress2"])],
        include_file=Path(sync_section["include_file"]).expanduser() if sync_section.get("include_file") else None,
        exclude_patterns=[str(p) for p in sync_section.get("exclude_patterns", [])],
    )

    pull = PullConfig(
        pull_paths=[Path(p) for p in pull_section.get("pull_paths", [])],
        local_destination=Path(pull_section.get("local_destination", "./")),
    )

    logging_cfg = LoggingConfig(
        local_log_dir=Path(logging_section.get("local_log_dir", "logs")),
        level=str(logging_section.get("level", "INFO")),
    )

    commands = CommandDefaults(
        default_batch_file=Path(command_section["default_batch_file"]) if command_section.get("default_batch_file") else None,
        ssh_multiplex=bool(command_section.get("ssh_multiplex", False)),
        parallel_pool_size=int(command_section.get("parallel_pool_size", 4)),
        keep_going=bool(command_section.get("keep_going", False)),
    )

    return Settings(
        remote=remote,
        sync=sync,
        pull=pull,
        logging=logging_cfg,
        commands=commands,
        raw=payload,
        config_path=path,
        config_dir=path.parent,
    )


def _require(section: Dict[str, Any], key: str, origin: Path) -> Any:
    if key not in section or section[key] in (None, ""):
        raise ValueError(f"Missing required key '{key}' in configuration file: {origin}")
    return section[key]
