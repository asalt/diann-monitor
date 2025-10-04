"""Shared constants for DIA-NN log parsing and plotting."""
from __future__ import annotations

from typing import Dict, Sequence

FDR_SERIES: Dict[str, Dict[str, str]] = {
    "50": {"field": "ids50", "column": "IDs_50pct", "label": "50% FDR IDs", "slug": "50pct"},
    "5": {"field": "ids5", "column": "IDs_5pct", "label": "5% FDR IDs", "slug": "5pct"},
    "1": {"field": "ids1", "column": "IDs_1pct", "label": "1% FDR IDs", "slug": "1pct"},
    "0.1": {"field": "ids01", "column": "IDs_0p1pct", "label": "0.1% FDR IDs", "slug": "0p1pct"},
}

FDR_ORDER: Sequence[str] = ("50", "5", "1", "0.1")
SORT_CHOICES: Sequence[str] = ("name", "aggregate", "duration")

__all__ = ["FDR_SERIES", "FDR_ORDER", "SORT_CHOICES"]
