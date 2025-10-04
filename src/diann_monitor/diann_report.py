#!/usr/bin/env python3
"""Summarise DIA-NN main report parquet exports."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import pandas as pd
import typer

try:  # pragma: no cover - resolved at runtime depending on package layout
    from .diann.report_summary import (
        DEFAULT_REPORT_COLUMNS,
        load_report,
        summarise_runs,
        summarise_unimods,
    )
except ImportError:  # pragma: no cover
    from .diann_monitor.diann.report_summary import (  # type: ignore[attr-defined]
        DEFAULT_REPORT_COLUMNS,
        load_report,
        summarise_runs,
        summarise_unimods,
    )

app = typer.Typer(
    add_completion=False,
    help="Summarise DIA-NN report parquet files at the run and UniMod level",
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _ensure_columns(extra: List[str]) -> List[str]:
    columns = list(DEFAULT_REPORT_COLUMNS)
    for col in extra:
        if col and col not in columns:
            columns.append(col)
    return columns


def _echo_table(title: str, table):
    if table is None or table.empty:
        typer.echo(f"{title}: (no rows)")
        return

    typer.echo(f"\n{title}")
    typer.echo("-" * len(title))
    if isinstance(table, pd.DataFrame):
        typer.echo(table.to_string(index=False, float_format=lambda value: f"{value:,.4g}"))
    else:
        typer.echo(str(table))


@app.command()
def summary(
    report: Path = typer.Argument(..., exists=True, dir_okay=False, help="Path to DIA-NN report parquet"),
    q_threshold: float = typer.Option(0.01, "--q-threshold", help="Maximum Q.Value to count as passing"),
    ptm_threshold: List[float] = typer.Option(
        [0.75, 0.9, 0.99],
        "--ptm-threshold",
        help="PTM.Site.Confidence cut-off to count (repeatable)",
        show_default=True,
    ),
    unimod: List[str] = typer.Option(
        [],
        "--unimod",
        help="UniMod identifier to summarise (repeatable)",
    ),
    include_overall: bool = typer.Option(
        True,
        "--include-overall/--skip-overall",
        help="Append an overall row that collapses all runs",
    ),
    extra_column: List[str] = typer.Option(
        [],
        "--column",
        help="Additional column to load (repeatable)",
    ),
    outdir: Optional[Path] = typer.Option(
        None,
        "--outdir",
        help="Write summary CSV outputs to this directory",
    ),
) -> None:
    """Generate per-run and UniMod summaries from a DIA-NN report parquet."""

    columns = _ensure_columns(list(extra_column))
    df, missing = load_report(report, columns=columns)

    if missing:
        missing_cols = ", ".join(sorted(missing))
        typer.secho(f"Warning: missing columns: {missing_cols}", fg=typer.colors.YELLOW)

    run_summary = summarise_runs(df, q_value_threshold=q_threshold, ptm_thresholds=ptm_threshold)

    unimod_ids = unimod or ["UniMod:21"]
    unimod_summary = summarise_unimods(
        df,
        unimod_ids,
        q_value_threshold=q_threshold,
        ptm_thresholds=ptm_threshold,
    )

    if include_overall:
        overall_df = df.copy()
        overall_df["Run"] = "ALL"
        overall_run = summarise_runs(
            overall_df,
            q_value_threshold=q_threshold,
            ptm_thresholds=ptm_threshold,
        )
        run_summary = pd.concat([run_summary, overall_run], ignore_index=True)

        overall_unimod_frames = []
        for identifier in unimod_ids:
            mask = df["Modified.Sequence"].str.contains(identifier, case=False, na=False)
            if not mask.any():
                continue
            subset = df.loc[mask].copy()
            subset["Run"] = "ALL"
            overall_uni = summarise_runs(
                subset,
                q_value_threshold=q_threshold,
                ptm_thresholds=ptm_threshold,
            )
            overall_uni.insert(1, "unimod", identifier)
            overall_unimod_frames.append(overall_uni)
        if overall_unimod_frames:
            overall_unimod = pd.concat(overall_unimod_frames, ignore_index=True)
            unimod_summary = pd.concat([unimod_summary, overall_unimod], ignore_index=True)

    _echo_table("Run summary", run_summary)
    _echo_table("UniMod summary", unimod_summary)

    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
        run_path = outdir / f"{report.stem}.run_summary.csv"
        unimod_path = outdir / f"{report.stem}.unimod_summary.csv"
        run_summary.to_csv(run_path, index=False)
        typer.echo(f"Wrote {run_path}")
        if not unimod_summary.empty:
            unimod_summary.to_csv(unimod_path, index=False)
            typer.echo(f"Wrote {unimod_path}")


def main() -> None:
    """Allow `python -m diann_monitor.diann_report ...`."""

    app()


if __name__ == "__main__":  # pragma: no cover
    main()
