#!/usr/bin/env python3
"""Summarise DIA-NN XIC parquet exports."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import pandas as pd
import typer

try:  # pragma: no cover - resolved at runtime depending on package layout
    from .diann.xic import (
        XicError,
        load_xic,
        summarise_features,
        summarise_precursors,
    )
except ImportError:  # pragma: no cover
    from .diann_monitor.diann.xic import (  # type: ignore[attr-defined]
        XicError,
        load_xic,
        summarise_features,
        summarise_precursors,
    )

app = typer.Typer(
    add_completion=False,
    help="Summarise DIA-NN chromatogram (XIC) parquet files",
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _echo_table(title: str, table, limit: Optional[int]) -> None:
    if table is None or table.empty:
        typer.echo(f"{title}: (no rows)")
        return

    display = table.head(limit) if limit else table
    typer.echo(f"\n{title}")
    typer.echo("-" * len(title))
    if isinstance(display, pd.DataFrame):
        typer.echo(display.to_string(index=False, float_format=lambda value: f"{value:,.4g}"))
    else:
        typer.echo(str(display))


@app.command()
def summary(
    xic: Path = typer.Argument(..., exists=True, dir_okay=False, help="Path to DIA-NN .xic.parquet"),
    group: str = typer.Option(
        "feature",
        "--group",
        help="Aggregation level: 'feature' (precursor+feature) or 'precursor'",
        case_sensitive=False,
        show_default=True,
    ),
    feature: List[str] = typer.Option(
        [],
        "--feature",
        help="Filter to specific feature names (repeatable)",
    ),
    precursor: List[str] = typer.Option(
        [],
        "--precursor",
        help="Filter to specific precursor identifiers (repeatable)",
    ),
    min_apex: Optional[float] = typer.Option(
        None,
        "--min-apex",
        help="Minimum apex intensity to keep rows",
    ),
    top: Optional[int] = typer.Option(
        20,
        "--top",
        help="Limit rows shown in console (use 0 to show all)",
        show_default=True,
    ),
    outdir: Optional[Path] = typer.Option(
        None,
        "--outdir",
        help="Write summary CSV to this directory",
    ),
) -> None:
    """Summarise a DIA-NN chromatogram parquet."""

    try:
        df = load_xic(xic)
    except (FileNotFoundError, XicError) as exc:  # pragma: no cover - CLI behaviour
        typer.secho(str(exc), fg=typer.colors.RED)
        raise typer.Exit(code=1) from exc

    if feature:
        df = df[df["feature"].isin(feature)]
    if precursor:
        df = df[df["pr"].isin(precursor)]

    group_key = group.strip().lower()
    if group_key == "feature":
        summary_df = summarise_features(df)
        title = "XIC feature summary"
    elif group_key == "precursor":
        summary_df = summarise_precursors(df)
        title = "XIC precursor summary"
    else:  # pragma: no cover - Typer should keep this unreachable
        raise typer.BadParameter("Expected 'feature' or 'precursor'")

    if min_apex is not None and "apex_intensity" in summary_df.columns:
        summary_df = summary_df[summary_df["apex_intensity"] >= min_apex]

    limit = None if (top is None or top == 0) else max(top, 1)
    _echo_table(title, summary_df, limit)

    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
        suffix = f"{group_key}_summary"
        output_path = outdir / f"{xic.stem}.{suffix}.csv"
        summary_df.to_csv(output_path, index=False)
        typer.echo(f"Wrote {output_path}")


def main() -> None:
    """Allow `python -m diann_monitor.diann_xic ...`."""

    app()


if __name__ == "__main__":  # pragma: no cover
    main()
