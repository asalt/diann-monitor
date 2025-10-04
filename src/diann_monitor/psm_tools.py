"""Utilities for collecting PSM metadata and generating diagnostic plots.

This module scans processed FragPipe exports (``psm.tsv`` files), captures
Lightweight metadata – including the directory layout – and provides a small
CLI for plotting specific peptide spectral matches across runs.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set

import matplotlib

# ``Agg`` backend keeps matplotlib headless, which is ideal for CI/CLI usage.
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


SEQUENCE_MOD_COLUMN = "sequence_mod"
DEFAULT_BASE_DIR = Path("data/processed/timsTOF_DDA_AGEmodies_all")
DEFAULT_INCLUDE_MODS = (
    "K(72.0211)",
    "K(58.0055)",
)
DEFAULT_EXCLUDE_RESIDUES = ("M", "C")
MOD_PATTERN = re.compile(r"^(?P<count>\d+)?(?P<residue>[A-Z])\((?P<mass>-?\d+(?:\.\d+)?)\)$")


class PSMToolsError(RuntimeError):
    """Raised when expected PSM assets are missing or malformed."""


def find_psm_tables(base_dir: Path) -> Dict[str, Path]:
    """Return a mapping of sample identifier to ``psm.tsv`` path.

    The sample identifier is the immediate directory name that contains the
    ``psm.tsv`` file. Only direct children are considered so we maintain a
    well-defined sample scope.
    """

    resolved = base_dir.expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise PSMToolsError(f"Base directory does not exist: {base_dir}")

    mapping: Dict[str, Path] = {}
    for child in sorted(resolved.iterdir()):
        if not child.is_dir():
            continue
        table = child / "psm.tsv"
        if table.exists():
            mapping[child.name] = table

    if not mapping:
        raise PSMToolsError(
            f"No psm.tsv files found under {resolved}. Expected layout: <sample>/psm.tsv"
        )

    return mapping


def build_directory_tree(root: Path) -> Dict[str, object]:
    """Recursively capture the directory structure rooted at ``root``.

    Each node records its name, relative path and type. Files also include size
    (bytes) and last-modified timestamp.
    """

    root = root.resolve()

    def _walk(path: Path) -> Dict[str, object]:
        relative = "." if path == root else str(path.relative_to(root))
        node: Dict[str, object] = {
            "name": path.name,
            "path": relative,
            "type": "directory" if path.is_dir() else "file",
        }

        if path.is_dir():
            children = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
            node["children"] = [_walk(child) for child in children]
        else:
            stat = path.stat()
            node.update(
                {
                    "size_bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(
                        stat.st_mtime, tz=timezone.utc
                    ).isoformat(),
                }
            )

        return node

    return _walk(root)


def ensure_sequence_mod_column(df: pd.DataFrame) -> pd.DataFrame:
    """Populate ``sequence_mod`` using ``Modified Peptide`` or ``Peptide``."""

    if "Peptide" not in df.columns:
        raise PSMToolsError("Expected column 'Peptide' to derive sequence_mod")

    if "Modified Peptide" in df.columns:
        modified = df["Modified Peptide"].fillna("")
        sequence_mod = modified.where(modified.str.len() > 0, df["Peptide"])
    else:
        sequence_mod = df["Peptide"]

    df[SEQUENCE_MOD_COLUMN] = sequence_mod
    return df


@dataclass
class SampleSummary:
    sample_id: str
    psm_relative_path: str
    psm_size_bytes: int
    psm_last_modified: str
    psm_count: int
    unique_peptides: int
    unique_sequence_mods: int
    median_intensity: Optional[float] = None
    median_hyperscore: Optional[float] = None
    median_delta_mass: Optional[float] = None

    def to_dict(self) -> Dict[str, object]:
        data = {
            "sample_id": self.sample_id,
            "psm_relative_path": self.psm_relative_path,
            "psm_size_bytes": self.psm_size_bytes,
            "psm_last_modified": self.psm_last_modified,
            "psm_count": self.psm_count,
            "unique_peptides": self.unique_peptides,
            "unique_sequence_mods": self.unique_sequence_mods,
        }

        if self.median_intensity is not None:
            data["median_intensity"] = self.median_intensity
        if self.median_hyperscore is not None:
            data["median_hyperscore"] = self.median_hyperscore
        if self.median_delta_mass is not None:
            data["median_delta_mass"] = self.median_delta_mass

        return data


def _try_float(value: object) -> Optional[float]:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(result):  # type: ignore[arg-type]
        return None
    return result


def summarise_sample(sample_id: str, table_path: Path, base_dir: Path) -> SampleSummary:
    df = pd.read_csv(table_path, sep="\t")
    ensure_sequence_mod_column(df)

    stat = table_path.stat()
    relative_path = str(table_path.relative_to(base_dir))

    intensity_median = None
    if "Intensity" in df.columns:
        intensity_median = _try_float(df["Intensity"].median())

    hyperscore_median = None
    if "Hyperscore" in df.columns:
        hyperscore_median = _try_float(df["Hyperscore"].median())

    delta_mass_median = None
    if "Delta Mass" in df.columns:
        delta_mass_median = _try_float(df["Delta Mass"].median())

    return SampleSummary(
        sample_id=sample_id,
        psm_relative_path=relative_path,
        psm_size_bytes=stat.st_size,
        psm_last_modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        psm_count=int(df.shape[0]),
        unique_peptides=int(df["Peptide"].nunique(dropna=True)),
        unique_sequence_mods=int(df[SEQUENCE_MOD_COLUMN].nunique(dropna=True)),
        median_intensity=intensity_median,
        median_hyperscore=hyperscore_median,
        median_delta_mass=delta_mass_median,
    )


def collect_metadata(base_dir: Path) -> Dict[str, object]:
    base_dir = base_dir.expanduser().resolve()
    sample_tables = find_psm_tables(base_dir)

    summaries = [
        summarise_sample(sample_id, table_path, base_dir).to_dict()
        for sample_id, table_path in sample_tables.items()
    ]

    metadata = {
        "base_directory": str(base_dir),
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "directory_tree": build_directory_tree(base_dir),
        "sample_summaries": summaries,
    }
    return metadata


def load_psm_dataframe(
    base_dir: Path,
    include_samples: Optional[Iterable[str]] = None,
    columns: Optional[Iterable[str]] = None,
) -> pd.DataFrame:
    base_dir = base_dir.expanduser().resolve()
    sample_tables = find_psm_tables(base_dir)

    if include_samples is not None:
        requested = set(include_samples)
        missing = requested - set(sample_tables)
        if missing:
            raise PSMToolsError(f"Unknown sample ids requested: {sorted(missing)}")
        sample_tables = {k: v for k, v in sample_tables.items() if k in requested}

    frames: List[pd.DataFrame] = []
    for sample_id, path in sample_tables.items():
        read_args = dict(sep="\t")  # type: ignore[var-annotated]
        if columns is not None:
            read_args["usecols"] = list(columns)
        df = pd.read_csv(path, **read_args)
        df.insert(0, "sample_id", sample_id)
        ensure_sequence_mod_column(df)
        frames.append(df)

    if not frames:
        raise PSMToolsError("No frames loaded; check samples filter")

    return pd.concat(frames, ignore_index=True)


def _normalize_column(df: pd.DataFrame, candidate: str) -> str:
    lower_map = {col.lower(): col for col in df.columns}
    key = candidate.lower()
    if key not in lower_map:
        raise PSMToolsError(f"Column '{candidate}' not found in dataframe. Available: {sorted(df.columns)}")
    return lower_map[key]


def plot_psm(
    base_dir: Path,
    identifier: str,
    identifier_field: str = SEQUENCE_MOD_COLUMN,
    x: str = "Retention",
    y: str = "Intensity",
    include_samples: Optional[Iterable[str]] = None,
    output: Optional[Path] = None,
    dpi: int = 150,
) -> Path:
    df = load_psm_dataframe(base_dir, include_samples=include_samples)

    identifier_col = _normalize_column(df, identifier_field)
    x_col = _normalize_column(df, x)
    y_col = _normalize_column(df, y)

    filtered = df[df[identifier_col] == identifier]
    if filtered.empty:
        raise PSMToolsError(
            f"No rows match {identifier_field}='{identifier}'. Check the identifier or use --samples to broaden scope."
        )

    if output is None:
        safe_identifier = "".join(c if c.isalnum() else "_" for c in identifier)
        output = Path("plots/psm") / f"{identifier_col}_{safe_identifier}_{y_col}_vs_{x_col}.png"

    output.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(8, 5))
    for sample_id, sample_frame in filtered.groupby("sample_id"):
        ax.scatter(
            sample_frame[x_col],
            sample_frame[y_col],
            label=sample_id,
            alpha=0.7,
            edgecolors="none",
        )

    ax.set_title(f"{identifier_col} = {identifier}")
    ax.set_xlabel(x_col)
    ax.set_ylabel(y_col)
    ax.legend(title="sample_id", loc="best")
    ax.grid(True, linewidth=0.3, alpha=0.4)
    fig.tight_layout()
    fig.savefig(output, dpi=dpi)
    plt.close(fig)

    return output


def extract_mod_tokens(value: object) -> Set[str]:
    tokens: Set[str] = set()
    if value is None:
        return tokens

    for raw_part in str(value).split(","):
        part = raw_part.strip()
        if not part:
            continue
        match = MOD_PATTERN.match(part)
        if not match:
            continue
        residue = match.group("residue")
        mass = match.group("mass")
        tokens.add(f"{residue}({mass})")
    return tokens


def filter_psms_by_modifications(
    df: pd.DataFrame,
    include_mods: Sequence[str],
    exclude_residues: Sequence[str],
) -> pd.DataFrame:
    include = {mod.strip() for mod in include_mods if mod.strip()}
    exclude = {res.strip().upper() for res in exclude_residues if res.strip()}

    if not include:
        raise PSMToolsError("At least one modification must be supplied via --include-mod")

    df = df.copy()
    df["_mod_tokens"] = df["Assigned Modifications"].fillna("").map(extract_mod_tokens)

    if not df["_mod_tokens"].map(bool).any():
        raise PSMToolsError("No modification tokens detected in Assigned Modifications column")

    df["_matched_mods"] = df["_mod_tokens"].map(lambda tokens: sorted(tokens & include))

    mask_include = df["_matched_mods"].map(bool)
    if not mask_include.any():
        raise PSMToolsError(
            "No PSMs matched requested modifications. Adjust --include-mod or add more samples."
        )

    df = df[mask_include]

    if exclude:
        df = df[
            ~df["_mod_tokens"].map(
                lambda tokens: any(token.split("(")[0] in exclude for token in tokens)
            )
        ]

    df = df[df["_matched_mods"].map(bool) & df["_mod_tokens"].map(bool)]
    if df.empty:
        raise PSMToolsError(
            "No PSMs remain after applying inclusion/exclusion filters. Adjust your criteria."
        )
    return df


def _quantile(series: pd.Series, q: float) -> Optional[float]:
    if series.empty:
        return None
    return _try_float(series.quantile(q))


def summarize_modifications(
    df: pd.DataFrame,
    include_mods: Sequence[str],
    exclude_residues: Sequence[str],
) -> Dict[str, pd.DataFrame]:
    filtered = filter_psms_by_modifications(df, include_mods, exclude_residues)
    exploded = filtered.explode("_matched_mods").rename(columns={"_matched_mods": "modification"})

    annotation_col = None
    for candidate in ("Gene", "Mapped Genes", "Protein", "Protein Description"):
        if candidate in exploded.columns:
            if exploded[candidate].dropna().astype(str).str.strip().ne("").any():
                annotation_col = candidate
                break

    def _top_annotations(group: pd.Series, limit: int = 3) -> str:
        values = (
            group.dropna()
            .astype(str)
            .str.split(",")
            .explode()
            .str.strip()
        )
        values = values[values.ne("")]
        if values.empty:
            return ""
        return "; ".join(values.value_counts().head(limit).index.tolist())

    detail_records: List[Dict[str, object]] = []
    for (modification, sample_id, sequence_mod), group in exploded.groupby(
        ["modification", "sample_id", SEQUENCE_MOD_COLUMN]
    ):
        record: Dict[str, object] = {
            "modification": modification,
            "sample_id": sample_id,
            SEQUENCE_MOD_COLUMN: sequence_mod,
            "psm_count": int(group.shape[0]),
            "intensity_median": _try_float(group.get("Intensity", pd.Series(dtype=float)).median()),
            "intensity_q1": _quantile(group.get("Intensity", pd.Series(dtype=float)), 0.25),
            "intensity_q3": _quantile(group.get("Intensity", pd.Series(dtype=float)), 0.75),
            "hyperscore_median": _try_float(
                group.get("Hyperscore", pd.Series(dtype=float)).median()
            ),
            "delta_mass_median": _try_float(
                group.get("Delta Mass", pd.Series(dtype=float)).median()
            ),
            "retention_median": _try_float(
                group.get("Retention", pd.Series(dtype=float)).median()
            ),
        }
        if annotation_col:
            record["top_annotations"] = _top_annotations(group[annotation_col])
        else:
            record["top_annotations"] = ""
        detail_records.append(record)

    detail = pd.DataFrame(detail_records)
    if not detail.empty:
        detail = detail.sort_values(["modification", "sample_id", SEQUENCE_MOD_COLUMN]).reset_index(
            drop=True
        )

    summary_records: List[Dict[str, object]] = []
    for (modification, sample_id), group in exploded.groupby(["modification", "sample_id"]):
        summary_records.append(
            {
                "modification": modification,
                "sample_id": sample_id,
                "psm_count": int(group.shape[0]),
                "unique_sequence_mods": int(group[SEQUENCE_MOD_COLUMN].nunique(dropna=True)),
                "intensity_median": _try_float(group.get("Intensity", pd.Series(dtype=float)).median()),
                "intensity_q1": _quantile(group.get("Intensity", pd.Series(dtype=float)), 0.25),
                "intensity_q3": _quantile(group.get("Intensity", pd.Series(dtype=float)), 0.75),
                "hyperscore_median": _try_float(
                    group.get("Hyperscore", pd.Series(dtype=float)).median()
                ),
                "delta_mass_median": _try_float(
                    group.get("Delta Mass", pd.Series(dtype=float)).median()
                ),
            }
        )

    summary = pd.DataFrame(summary_records)
    if not summary.empty:
        summary = summary.sort_values(["modification", "sample_id"]).reset_index(drop=True)

    return {"detail": detail, "summary": summary}


def generate_modification_plots(
    base_dir: Path,
    detail_df: pd.DataFrame,
    plot_dir: Path,
    top_n: int,
) -> List[Path]:
    if top_n <= 0:
        return []

    plot_dir.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []

    ranking = (
        detail_df.groupby(["modification", SEQUENCE_MOD_COLUMN])["psm_count"].sum().reset_index()
    )

    for modification in sorted(ranking["modification"].unique()):
        subset = ranking[ranking["modification"] == modification]
        top_sequences = (
            subset.sort_values("psm_count", ascending=False)
            .head(top_n)[SEQUENCE_MOD_COLUMN]
            .tolist()
        )
        for sequence_mod in top_sequences:
            include_samples = (
                detail_df[
                    (detail_df["modification"] == modification)
                    & (detail_df[SEQUENCE_MOD_COLUMN] == sequence_mod)
                ]["sample_id"].unique().tolist()
            )
            safe_mod = "".join(c if c.isalnum() else "_" for c in modification)
            output = plot_dir / f"{safe_mod}__{''.join(c if c.isalnum() else '_' for c in sequence_mod)}.png"
            outputs.append(
                plot_psm(
                    base_dir=base_dir,
                    identifier=sequence_mod,
                    include_samples=include_samples,
                    output=output,
                )
            )

    return outputs


def _metadata_command(args: argparse.Namespace) -> None:
    metadata = collect_metadata(Path(args.base_dir))

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(metadata, handle, indent=2)


def _plot_command(args: argparse.Namespace) -> None:
    include_samples = args.sample if args.sample else None
    output = Path(args.output) if args.output else None
    generated = plot_psm(
        base_dir=Path(args.base_dir),
        identifier=args.identifier,
        identifier_field=args.identifier_field,
        x=args.x,
        y=args.y,
        include_samples=include_samples,
        output=output,
        dpi=args.dpi,
    )
    print(generated)


def _mods_command(args: argparse.Namespace) -> None:
    base_dir = Path(args.base_dir)
    include_mods: Sequence[str] = args.include_mod if args.include_mod else DEFAULT_INCLUDE_MODS
    exclude_residues: Sequence[str] = (
        args.exclude_residue if args.exclude_residue else DEFAULT_EXCLUDE_RESIDUES
    )

    df = load_psm_dataframe(base_dir, include_samples=args.sample)
    results = summarize_modifications(df, include_mods, exclude_residues)

    if args.output_psms:
        required_cols = [
            "sample_id",
            SEQUENCE_MOD_COLUMN,
            "Assigned Modifications",
            "matched_modifications",
            "Retention",
            "Intensity",
            "Hyperscore",
            "Delta Mass",
            "Ion Mobility",
        ]
        filtered = filter_psms_by_modifications(df, include_mods, exclude_residues).copy()
        filtered["matched_modifications"] = filtered["_matched_mods"].map(lambda mods: ";".join(mods))
        available_cols = [col for col in required_cols if col in filtered.columns]
        extra_candidates = [
            "Protein",
            "Protein Description",
            "Protein ID",
            "Entry Name",
            "Gene",
            "Mapped Genes",
        ]
        extra_cols = [col for col in extra_candidates if col in filtered.columns]
        psms_path = Path(args.output_psms)
        psms_path.parent.mkdir(parents=True, exist_ok=True)
        selected_cols = available_cols + [col for col in extra_cols if col not in available_cols]
        filtered[selected_cols].to_csv(psms_path, index=False)

    detail_path = Path(args.output_detail)
    detail_path.parent.mkdir(parents=True, exist_ok=True)
    results["detail"].to_csv(detail_path, index=False)

    summary_path = Path(args.output_summary)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(results["summary"].to_dict(orient="records"), handle, indent=2)

    if args.plot_dir:
        generate_modification_plots(
            base_dir=base_dir,
            detail_df=results["detail"],
            plot_dir=Path(args.plot_dir),
            top_n=args.top_n,
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PSM metadata and plotting utilities")
    subparsers = parser.add_subparsers(dest="command", required=True)

    metadata_parser = subparsers.add_parser("metadata", help="Export directory-aware PSM metadata as JSON")
    metadata_parser.add_argument(
        "--base-dir",
        default=DEFAULT_BASE_DIR,
        help="Directory containing <sample>/psm.tsv folders",
    )
    metadata_parser.add_argument(
        "--output",
        default="docs/data/psm_metadata.json",
        help="Where to write the metadata JSON (default: docs/data/psm_metadata.json)",
    )
    metadata_parser.set_defaults(func=_metadata_command)

    plot_parser = subparsers.add_parser("plot", help="Plot a specific PSM across samples")
    plot_parser.add_argument(
        "--base-dir",
        default=DEFAULT_BASE_DIR,
        help="Directory containing <sample>/psm.tsv folders",
    )
    plot_parser.add_argument(
        "--identifier",
        required=True,
        help="Exact identifier to match (defaults to sequence_mod values)",
    )
    plot_parser.add_argument(
        "--identifier-field",
        default=SEQUENCE_MOD_COLUMN,
        help="Column used for identifier matching (case-insensitive)",
    )
    plot_parser.add_argument(
        "--x",
        default="Retention",
        help="Column to map to the X axis (case-insensitive)",
    )
    plot_parser.add_argument(
        "--y",
        default="Intensity",
        help="Column to map to the Y axis (case-insensitive)",
    )
    plot_parser.add_argument(
        "--sample",
        action="append",
        dest="sample",
        help="Restrict plotting to specific sample ids (repeatable)",
    )
    plot_parser.add_argument(
        "--output",
        help="Optional output path for the figure (default auto-generates under plots/psm)",
    )
    plot_parser.add_argument("--dpi", type=int, default=150, help="Figure DPI (default: 150)")
    plot_parser.set_defaults(func=_plot_command)

    mods_parser = subparsers.add_parser(
        "mods", help="Aggregate and plot PSMs carrying specific modifications"
    )
    mods_parser.add_argument(
        "--base-dir",
        default=DEFAULT_BASE_DIR,
        help="Directory containing <sample>/psm.tsv folders",
    )
    mods_parser.add_argument(
        "--include-mod",
        action="append",
        dest="include_mod",
        help="Modification token to include (e.g., K(72.0211)); repeatable",
    )
    mods_parser.add_argument(
        "--exclude-residue",
        action="append",
        dest="exclude_residue",
        help="Residue letter to exclude entirely (default: M, C)",
    )
    mods_parser.add_argument(
        "--sample",
        action="append",
        dest="sample",
        help="Restrict to specific sample ids (repeatable)",
    )
    mods_parser.add_argument(
        "--output-detail",
        default="docs/data/psm_modifications_detail.csv",
        help="CSV path for per-sequence_mod detail output",
    )
    mods_parser.add_argument(
        "--output-summary",
        default="docs/data/psm_modifications_summary.json",
        help="JSON path for per-sample summary output",
    )
    mods_parser.add_argument(
        "--output-psms",
        help="Optional CSV path to write per-PSM rows after filtering",
    )
    mods_parser.add_argument(
        "--plot-dir",
        help="Optional directory to store generated plots",
    )
    mods_parser.add_argument(
        "--top-n",
        type=int,
        default=3,
        help="Number of top SequenceMods (by PSM count) to plot for each modification",
    )
    mods_parser.set_defaults(func=_mods_command)

    return parser


def main(argv: Optional[List[str]] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":  # pragma: no cover - CLI entrypoint
    main()
