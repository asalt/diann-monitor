"""Summaries for DIA-NN main report parquet exports."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

import pandas as pd
import pyarrow.parquet as pq

# Core columns needed for the default summaries. We only request columns that
# actually exist in the report to keep memory usage down when possible.
DEFAULT_REPORT_COLUMNS: Sequence[str] = (
    "Run",
    "Precursor.Id",
    "Modified.Sequence",
    "Proteotypic",
    "Precursor.Quantity",
    "Ms1.Area",
    "Q.Value",
    "PTM.Site.Confidence",
)


def _format_threshold(value: float) -> str:
    """Convert a numeric threshold into a compact token (e.g. 0.9 -> 0p9)."""

    return str(value).replace(".", "p")


def _normalise_thresholds(values: Iterable[float]) -> List[float]:
    """Deduplicate + sort numeric thresholds."""

    unique = {float(v) for v in values}
    return sorted(unique)


def load_report(
    path: Path | str,
    columns: Sequence[str] | None = None,
) -> Tuple[pd.DataFrame, List[str]]:
    """Load a DIA-NN report parquet as a DataFrame.

    Returns the DataFrame alongside a list of columns that were requested but
    missing from the file so callers can surface informational warnings.
    """

    report_path = Path(path)
    if not report_path.exists():
        raise FileNotFoundError(report_path)

    pf = pq.ParquetFile(report_path)
    available = set(pf.schema.names)

    requested = list(columns) if columns is not None else list(DEFAULT_REPORT_COLUMNS)
    present = [col for col in requested if col in available]
    missing = [col for col in requested if col not in available]

    if not present:
        raise ValueError(
            f"None of the requested columns are present in {report_path.name}: {requested}"
        )

    df = pd.read_parquet(report_path, columns=present)
    return df, missing


def summarise_runs(
    df: pd.DataFrame,
    q_value_threshold: float = 0.01,
    ptm_thresholds: Sequence[float] | None = None,
) -> pd.DataFrame:
    """Summarise core metrics per run from a DIA-NN report DataFrame."""

    if "Run" not in df.columns:
        raise ValueError("Report DataFrame is missing the 'Run' column")

    thresholds = _normalise_thresholds(ptm_thresholds or [])
    working = df.copy()

    if "Proteotypic" in working.columns:
        working["Proteotypic"] = (
            pd.to_numeric(working["Proteotypic"], errors="coerce").fillna(0).astype(int)
        )

    if "Q.Value" in working.columns:
        working["__pass_q"] = working["Q.Value"] <= q_value_threshold

    ptm_labels: List[Tuple[str, float]] = []
    if "PTM.Site.Confidence" in working.columns:
        for threshold in thresholds:
            label = f"__ptm_ge_{_format_threshold(threshold)}"
            working[label] = working["PTM.Site.Confidence"] >= threshold
            ptm_labels.append((label, threshold))

    grouped = working.groupby("Run", dropna=False)
    summary = grouped.size().rename("row_count").to_frame()

    has_precursor_ids = "Precursor.Id" in working.columns

    if has_precursor_ids:
        summary["precursors_total"] = grouped["Precursor.Id"].nunique()

    if "Modified.Sequence" in working.columns:
        summary["modified_sequences"] = grouped["Modified.Sequence"].nunique()

    if "Proteotypic" in working.columns:
        summary["proteotypic_precursors"] = grouped["Proteotypic"].sum()

    if "__pass_q" in working.columns:
        summary["precursors_q_pass"] = grouped["__pass_q"].sum()
        if has_precursor_ids:
            summary["precursors_q_pass_unique"] = grouped.apply(
                lambda g: g.loc[g["__pass_q"], "Precursor.Id"].nunique()
            )

    if "Precursor.Quantity" in working.columns:
        summary["precursor_quantity_sum"] = grouped["Precursor.Quantity"].sum()
        summary["precursor_quantity_median"] = grouped["Precursor.Quantity"].median()

    if "Ms1.Area" in working.columns:
        summary["ms1_area_sum"] = grouped["Ms1.Area"].sum()
        summary["ms1_area_median"] = grouped["Ms1.Area"].median()

    if "PTM.Site.Confidence" in working.columns:
        summary["ptm_site_confidence_median"] = grouped["PTM.Site.Confidence"].median()

    for label, threshold in ptm_labels:
        count_column = f"ptm_ge_{_format_threshold(threshold)}"
        summary[count_column] = grouped[label].sum()
        if has_precursor_ids:
            summary[f"{count_column}_unique"] = grouped.apply(
                lambda g, col=label: g.loc[g[col], "Precursor.Id"].nunique()
            )

    summary = summary.reset_index().rename(columns={"Run": "run"})

    if "precursors_q_pass" in summary.columns:
        if "precursors_q_pass_unique" in summary.columns and "precursors_total" in summary.columns:
            summary["precursors_q_pass_fraction"] = (
                summary["precursors_q_pass_unique"] / summary["precursors_total"]
            ).fillna(0.0)
        elif "precursors_total" in summary.columns:
            summary["precursors_q_pass_fraction"] = (
                summary["precursors_q_pass"] / summary["precursors_total"]
            ).fillna(0.0)
        if "row_count" in summary.columns:
            summary["precursors_q_pass_fraction_rows"] = (
                summary["precursors_q_pass"] / summary["row_count"]
            ).fillna(0.0)

    for label, threshold in ptm_labels:
        count_column = f"ptm_ge_{_format_threshold(threshold)}"
        fraction_column = f"{count_column}_fraction"
        if count_column in summary.columns:
            unique_column = f"{count_column}_unique"
            if unique_column in summary.columns and "precursors_total" in summary.columns:
                summary[fraction_column] = (
                    summary[unique_column] / summary["precursors_total"]
                ).fillna(0.0)
            elif "precursors_total" in summary.columns:
                summary[fraction_column] = (
                    summary[count_column] / summary["precursors_total"]
                ).fillna(0.0)
            if "row_count" in summary.columns:
                summary[f"{fraction_column}_rows"] = (
                    summary[count_column] / summary["row_count"]
                ).fillna(0.0)

    summary = summary.sort_values("run").reset_index(drop=True)
    return summary


def summarise_unimod(
    df: pd.DataFrame,
    unimod_id: str,
    q_value_threshold: float = 0.01,
    ptm_thresholds: Sequence[float] | None = None,
) -> pd.DataFrame:
    """Summarise rows matching a specific UniMod identifier per run."""

    if "Modified.Sequence" not in df.columns:
        raise ValueError("Report DataFrame is missing the 'Modified.Sequence' column")

    unimod_mask = df["Modified.Sequence"].str.contains(unimod_id, case=False, na=False)
    if not unimod_mask.any():
        return pd.DataFrame(columns=["run", "unimod"])

    subset = df.loc[unimod_mask].copy()
    summary = summarise_runs(subset, q_value_threshold=q_value_threshold, ptm_thresholds=ptm_thresholds)
    summary.insert(1, "unimod", unimod_id)
    return summary


def summarise_unimods(
    df: pd.DataFrame,
    unimod_ids: Sequence[str],
    q_value_threshold: float = 0.01,
    ptm_thresholds: Sequence[float] | None = None,
) -> pd.DataFrame:
    """Convenience wrapper that concatenates UniMod summaries for multiple IDs."""

    summaries = []
    for identifier in unimod_ids:
        if not identifier:
            continue
        summary = summarise_unimod(
            df,
            identifier,
            q_value_threshold=q_value_threshold,
            ptm_thresholds=ptm_thresholds,
        )
        if not summary.empty:
            summaries.append(summary)

    if not summaries:
        return pd.DataFrame(columns=["run", "unimod"])

    combined = pd.concat(summaries, ignore_index=True)
    combined = combined.sort_values(["unimod", "run"]).reset_index(drop=True)
    return combined


__all__ = [
    "DEFAULT_REPORT_COLUMNS",
    "load_report",
    "summarise_runs",
    "summarise_unimod",
    "summarise_unimods",
]
