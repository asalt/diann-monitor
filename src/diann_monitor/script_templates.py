"""Utilities for rendering shell scripts from Jinja2 templates configured via TOML."""

from __future__ import annotations

import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from jinja2 import BaseLoader, Environment, StrictUndefined

try:  # Python 3.11+
    import tomllib  # type: ignore[attr-defined]
except ModuleNotFoundError:  # pragma: no cover - fallback for Python <3.11
    import tomli as tomllib  # type: ignore[assignment]


@dataclass
class ScriptSpec:
    """Represents a single script rendering request."""

    name: str
    template: Path
    output: Path
    context: Dict[str, Any]
    chmod: Optional[int] = None
    newline: str = "lf"


class ScriptTemplateError(RuntimeError):
    """Raised when a script template configuration is invalid."""


@dataclass
class TemplateConfig:
    scripts: List[ScriptSpec]
    aliases: Dict[str, Dict[str, Any]]


class ScriptTemplateRenderer:
    """Render bash scripts from Jinja2 templates defined in a TOML config."""

    def __init__(self, base_dir: Path, logger) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.logger = logger
        self._jinja = Environment(
            loader=BaseLoader(),
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
            undefined=StrictUndefined,
        )

    def render_from_config(
        self,
        config_path: Path,
        *,
        dry_run: bool = False,
        global_vars: Optional[Dict[str, Any]] = None,
        aliases: Optional[Iterable[str]] = None,
    ) -> List[Path]:
        config = self._load_config(config_path)
        alias_contexts: List[Dict[str, Any]] = []
        if aliases:
            for alias_name in aliases:
                alias_key = alias_name.strip()
                if alias_key not in config.aliases:
                    raise ScriptTemplateError(
                        f"Unknown alias '{alias_key}'. Available: {', '.join(sorted(config.aliases)) or 'none'}"
                    )
                alias_contexts.append(config.aliases[alias_key])
        written: List[Path] = []
        for spec in config.scripts:
            context = dict(spec.context)
            for alias_context in alias_contexts:
                context.update(alias_context)
            if global_vars:
                context.update(global_vars)
            rendered = self._render_template(spec.template, context)
            if dry_run:
                self.logger.info("[dry-run] Would write %s", spec.output)
            else:
                self._write_script(spec, rendered)
                written.append(spec.output)
        return written

    # ------------------------------------------------------------------
    def _render_template(self, template_path: Path, context: Dict[str, Any]) -> str:
        template_path = template_path.resolve()
        if not template_path.exists():
            raise ScriptTemplateError(f"Template file not found: {template_path}")
        source = template_path.read_text(encoding="utf-8")
        template = self._jinja.from_string(source)
        return template.render(**context)

    def _write_script(self, spec: ScriptSpec, payload: str) -> None:
        output_path = spec.output.resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = self._normalise_newlines(payload, spec.newline)
        output_path.write_text(payload, encoding="utf-8")
        if spec.chmod is not None:
            output_path.chmod(spec.chmod)
        elif not output_path.stat().st_mode & stat.S_IXUSR:
            # Ensure scripts are executable by default if not already.
            mode = output_path.stat().st_mode | stat.S_IXUSR
            output_path.chmod(mode)
        self.logger.info("Wrote %s", output_path)

    # ------------------------------------------------------------------
    def _load_config(self, config_path: Path) -> TemplateConfig:
        config_path = config_path.resolve()
        if not config_path.exists():
            raise ScriptTemplateError(f"Config file not found: {config_path}")
        data = tomllib.loads(config_path.read_text(encoding="utf-8"))
        raw_scripts = data.get("scripts")
        if not raw_scripts:
            raise ScriptTemplateError("Config missing 'scripts' array")
        if isinstance(raw_scripts, dict):
            raw_scripts = [raw_scripts]
        if not isinstance(raw_scripts, list):
            raise ScriptTemplateError("'scripts' must be an array of tables")

        specs: List[ScriptSpec] = []
        for index, item in enumerate(raw_scripts):
            if not isinstance(item, dict):
                raise ScriptTemplateError(f"Script entry #{index + 1} must be a table")
            spec = self._build_spec(item, config_path=config_path, index=index)
            specs.append(spec)
        aliases = self._build_aliases(data.get("aliases", {}))
        return TemplateConfig(scripts=specs, aliases=aliases)

    def _build_spec(self, item: Dict[str, Any], *, config_path: Path, index: int) -> ScriptSpec:
        name = str(item.get("name") or f"script_{index + 1}")

        template_raw = item.get("template")
        if not template_raw:
            raise ScriptTemplateError(f"Script '{name}' missing 'template' path")
        template_path = Path(template_raw)
        if not template_path.is_absolute():
            template_path = (config_path.parent / template_path).resolve()

        output_raw = item.get("output")
        if not output_raw:
            raise ScriptTemplateError(f"Script '{name}' missing 'output' path")
        output_path = Path(output_raw)
        if not output_path.is_absolute():
            output_path = (self.base_dir / output_path).resolve()

        context = item.get("context", {}) or {}
        if not isinstance(context, dict):
            raise ScriptTemplateError(f"Script '{name}' context must be a table")

        chmod_value = item.get("chmod")
        chmod = self._parse_mode(chmod_value, name) if chmod_value is not None else None

        newline = str(item.get("newline", "lf")).lower()
        if newline not in {"lf", "crlf"}:
            raise ScriptTemplateError(
                f"Script '{name}' newline must be 'lf' or 'crlf' (got {newline!r})"
            )

        return ScriptSpec(
            name=name,
            template=template_path,
            output=output_path,
            context=context,
            chmod=chmod,
            newline=newline,
        )

    @staticmethod
    def _parse_mode(raw: Any, name: str) -> int:
        if isinstance(raw, int):
            return raw
        text = str(raw).strip()
        try:
            return int(text, 8 if text.isdigit() else 0)
        except ValueError as exc:  # pragma: no cover - defensive
            raise ScriptTemplateError(
                f"Script '{name}' chmod value {raw!r} is not a valid integer"
            ) from exc

    @staticmethod
    def _normalise_newlines(content: str, mode: str) -> str:
        content = content.replace("\r\n", "\n")
        if mode == "crlf":
            return content.replace("\n", "\r\n")
        return content

    @staticmethod
    def _build_aliases(raw_aliases: Any) -> Dict[str, Dict[str, Any]]:
        if raw_aliases is None:
            return {}
        if not isinstance(raw_aliases, dict):
            raise ScriptTemplateError("'aliases' must be a table mapping names to contexts")
        aliases: Dict[str, Dict[str, Any]] = {}
        for name, payload in raw_aliases.items():
            if not isinstance(payload, dict):
                raise ScriptTemplateError(f"Alias '{name}' must be a table of key/value pairs")
            aliases[str(name)] = dict(payload)
        return aliases


def parse_key_values(pairs: Iterable[str]) -> Dict[str, Any]:
    """Parse `key=value` strings into a dictionary with basic type coercion."""

    result: Dict[str, Any] = {}
    for pair in pairs:
        if "=" not in pair:
            raise ScriptTemplateError(f"Expected KEY=VALUE, got: {pair}")
        key, value = pair.split("=", 1)
        key = key.strip()
        if not key:
            raise ScriptTemplateError(f"Invalid key in assignment: {pair}")
        result[key] = _coerce_literal(value.strip())
    return result


def _coerce_literal(value: str) -> Any:
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered == "none":
        return None
    try:
        if value.startswith("0") and len(value) > 1:
            return int(value, 0)
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value
