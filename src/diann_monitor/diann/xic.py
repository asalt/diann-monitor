"""Helpers for summarising DIA-NN chromatogram (XIC) parquet exports."""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

import pandas as pd

REQUIRED_COLUMNS: Sequence[str] = ("pr", "feature", "info", "rt", "value")


class XicError(RuntimeError):
    """Raised when an XIC parquet is missing expected columns."""


def load_xic(path: Path | str, columns: Sequence[str] | None = None) -> pd.DataFrame:
    """Load a DIA-NN XIC parquet into a DataFrame.

    Parameters
    ----------
    path:
        Path to the `.xic.parquet` file.
    columns:
        Optional subset of columns to retain. When omitted, the canonical columns
        (``pr``, ``feature``, ``info``, ``rt``, ``value``) are loaded.
    """

    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(file_path)

    selected = list(columns) if columns is not None else list(REQUIRED_COLUMNS)
    df = pd.read_parquet(file_path, columns=selected)

    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise XicError(
            f"XIC file {file_path.name} is missing required columns: {', '.join(missing)}"
        )

    return df



def summarise_features(df: pd.DataFrame) -> pd.DataFrame:
    """Summarise chromatogram metrics by precursor and feature.

    The result includes the number of points, RT span, AUC (sum of intensities),
    apex RT/intensity, and the number of distinct ``info`` traces per feature.
    """

    group_cols = ["pr", "feature"]
    grouped = df.groupby(group_cols, dropna=False)

    summary = grouped.agg(
        points=("value", "size"),
        info_count=("info", "nunique"),
        rt_start=("rt", "min"),
        rt_stop=("rt", "max"),
        rt_mean=("rt", "mean"),
        intensity_sum=("value", "sum"),
        intensity_max=("value", "max"),
        intensity_mean=("value", "mean"),
    )

    apex = grouped.apply(lambda g: g.loc[g["value"].idxmax(), ["rt", "value"]])
    apex = apex.rename(columns={"rt": "apex_rt", "value": "apex_intensity"})
    summary = summary.join(apex)
    summary["rt_span"] = summary["rt_stop"] - summary["rt_start"]

    summary = summary.reset_index()
    summary = summary.sort_values(
        ["pr", "feature", "intensity_max"], ascending=[True, True, False]
    ).reset_index(drop=True)
    return summary


def summarise_precursors(df: pd.DataFrame) -> pd.DataFrame:
    """Summarise chromatogram metrics aggregated per precursor."""

    grouped = df.groupby("pr", dropna=False)

    summary = grouped.agg(
        points=("value", "size"),
        features=("feature", "nunique"),
        info_count=("info", "nunique"),
        rt_start=("rt", "min"),
        rt_stop=("rt", "max"),
        rt_mean=("rt", "mean"),
        intensity_sum=("value", "sum"),
        intensity_max=("value", "max"),
        intensity_mean=("value", "mean"),
    )

    apex = grouped.apply(lambda g: g.loc[g["value"].idxmax(), ["rt", "value"]])
    apex = apex.rename(columns={"rt": "apex_rt", "value": "apex_intensity"})
    summary = summary.join(apex)
    summary["rt_span"] = summary["rt_stop"] - summary["rt_start"]

    ms1_presence = grouped["feature"].apply(lambda s: bool((s == "ms1").any()))
    summary["has_ms1"] = ms1_presence.to_numpy()

    summary = summary.reset_index().rename(columns={"pr": "precursor"})
    summary = summary.sort_values("intensity_max", ascending=False).reset_index(drop=True)
    return summary


__all__ = [
    "REQUIRED_COLUMNS",
    "XicError",
    "load_xic",
    "summarise_features",
    "summarise_precursors",
]
