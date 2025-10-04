"""Output, CSV, and plotting helpers for DIA-NN logs."""
from __future__ import annotations

import csv
import glob
import math
import re
import textwrap
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .constants import FDR_ORDER, FDR_SERIES


def prettify_label(name: str, width: int, enabled: bool) -> str:
    if not enabled:
        return name
    # Replace common separators with spaces to improve readability.
    cleaned = re.sub(r"[_\-|]+", " ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or width <= 0:
        return cleaned or name
    wrapped = textwrap.wrap(cleaned, width=width)
    return "\n".join(wrapped) if wrapped else cleaned


def expand_patterns(patterns: Iterable[str]) -> List[str]:
    """Return a sorted, de-duplicated list of files matching any pattern."""
    seen = set()
    results: List[str] = []
    for pat in patterns:
        for path in glob.glob(pat):
            if path not in seen:
                seen.add(path)
                results.append(path)
    results.sort()
    return results


def safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", value)
    return slug.strip("._") or "run"


def latest_value(series: List[int]) -> int:
    return series[-1] if series else 0


def cumulative_value(series: Sequence[int]) -> int:
    total = 0
    prev = 0
    for value in series:
        if value > prev:
            total += value - prev
        prev = value
    return total


def cumulative_series(series: Sequence[int]) -> List[int]:
    totals: List[int] = []
    total = 0
    prev = 0
    for value in series:
        if value > prev:
            total += value - prev
        prev = value
        totals.append(total)
    return totals


def write_log_outputs(
    name: str,
    data: Dict,
    outdir: Path,
    agg_key: str,
    agg_cfg: Dict[str, Any],
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    ids_figsize: tuple[float, float],
    alpha: float,
    replace_data: bool,
    replace_plots: bool,
) -> Dict:
    """Persist per-log CSV/figure and return latest summary stats."""
    artifacts = data.setdefault("artifacts", {})
    artifacts.setdefault("run_timeseries", [])
    artifacts.setdefault("run_batches", [])
    artifacts.setdefault("run_plots", [])
    artifacts.setdefault("run_cumulative", [])
    artifacts.setdefault("run_cumulative_all", [])
    artifacts.setdefault("global_batches", None)

    csv_path = outdir / f"{name}.timeseries.csv"
    wrote_main_csv = False
    if replace_data or not csv_path.exists():
        with open(csv_path, "w", newline="") as cf:
            writer = csv.writer(cf)
            header = ["minutes"] + [FDR_SERIES[key]["column"] for key in FDR_ORDER]
            writer.writerow(header)
            for idx, minutes in enumerate(data["times_min"]):
                row = [minutes]
                for key in FDR_ORDER:
                    series = data[FDR_SERIES[key]["field"]]
                    row.append(series[idx])
                writer.writerow(row)
        wrote_main_csv = True
    artifacts["main_csv"] = {"path": csv_path, "written": wrote_main_csv}

    fig_path = outdir / f"{name}.ids_over_time.png"
    if replace_plots or not fig_path.exists():
        # Use configurable figure size for per-log IDs-over-time plot
        fig = plt.figure(figsize=ids_figsize)
        for key in FDR_ORDER:
            cfg = FDR_SERIES[key]
            plt.plot(
                data["times_min"],
                data[cfg["field"]],
                label=cfg["label"],
                alpha=alpha,
            )
        title = f"{name}"
        if data["precursors"]:
            title += f"  |  precursors: {data['precursors']:,}"
        alt_compact_path = None
        if data["file_prog"]:
            cur, tot = data["file_prog"]
            title += f"  |  files: {cur}/{tot}"
            # Also save a compact-named variant e.g., diann_cons__04v18_ids_over_time.png
            # Derive a friendly stem by stripping .log and any trailing _YYYYMMDD_HHMMSS
            import re as _re
            stem = name
            if stem.endswith(".log"):
                stem = stem[:-4]
            m = _re.match(r"^(.*?)(?:_\d{8}_\d{6})$", stem)
            if m:
                stem = m.group(1)
            width = len(str(int(tot))) if tot else 1
            cur_str = str(int(cur)).zfill(max(1, width))
            alt_compact_path = outdir / f"{stem}__{cur_str}v{int(tot)}_ids_over_time.png"
        plt.title(title)
        plt.xlabel("minutes (since start)")
        plt.ylabel("ID count")
        plt.legend(loc="best")
        plt.tight_layout()
        plt.savefig(fig_path, dpi=dpi)
        if alt_compact_path is not None:
            plt.savefig(alt_compact_path, dpi=dpi)
        plt.close(fig)
        artifacts["log_plot"] = {"path": fig_path, "written": True}
        if alt_compact_path is not None:
            artifacts["log_plot_compact"] = {"path": alt_compact_path, "written": True}
    else:
        artifacts["log_plot"] = {"path": fig_path, "written": False}
        # If a compact path is relevant and already exists, record it as kept
        if data.get("file_prog"):
            import re as _re
            cur, tot = data["file_prog"]
            stem = name[:-4] if name.endswith(".log") else name
            m = _re.match(r"^(.*?)(?:_\d{8}_\d{6})$", stem)
            if m:
                stem = m.group(1)
            width = len(str(int(tot))) if tot else 1
            cur_str = str(int(cur)).zfill(max(1, width))
            compact = outdir / f"{stem}__{cur_str}v{int(tot)}_ids_over_time.png"
            artifacts["log_plot_compact"] = {"path": compact, "written": False}

    latest_summary = {
        "log": name,
        "precursors": data["precursors"] if data["precursors"] is not None else "",
        "latest_minutes": data["times_min"][-1] if data["times_min"] else "",
    }
    for key in FDR_ORDER:
        cfg = FDR_SERIES[key]
        latest_summary[cfg["column"]] = latest_value(data[cfg["field"]])
        latest_summary[f"{cfg['column']}_cumulative"] = cumulative_value(data[cfg["field"]])

    total_files = data.get("files_total")
    cur_idx = None
    if data.get("file_prog"):
        cur_idx, prog_total = data["file_prog"]
        total_files = total_files or prog_total

    runs = data.get("runs") or {}
    completed_runs = 0
    partial_fraction = 0.0
    fallback_partial = 0.0
    for run_data in runs.values():
        frac = run_progress_fraction(run_data)
        metadata = run_data.get("metadata") or {}
        file_idx = metadata.get("file_index")
        if frac >= 1.0 and file_idx is not None:
            completed_runs += 1
        if cur_idx and file_idx == cur_idx:
            partial_fraction = max(partial_fraction, min(frac, 1.0))
        elif not cur_idx:
            fallback_partial = max(fallback_partial, min(frac, 1.0))
    if not partial_fraction and fallback_partial:
        partial_fraction = fallback_partial

    progress_fraction = None
    eta_total_minutes = None
    eta_remaining_minutes = None
    if total_files:
        baseline_completed = max(completed_runs, (cur_idx - 1) if cur_idx else 0)
        progress_fraction = (baseline_completed + partial_fraction) / total_files
        progress_fraction = min(max(progress_fraction, 0.0), 1.0)
        last_minutes = data["times_min"][-1] if data["times_min"] else None
        if last_minutes and progress_fraction > 0:
            eta_total_minutes = last_minutes / progress_fraction
            eta_remaining_minutes = max(eta_total_minutes - last_minutes, 0.0)

    latest_summary["files_total"] = total_files if total_files is not None else ""
    latest_summary["runs_seen"] = len(runs)
    latest_summary["progress_fraction"] = (
        round(progress_fraction, 4) if progress_fraction is not None else ""
    )
    latest_summary["eta_minutes"] = (
        round(eta_total_minutes, 2) if eta_total_minutes is not None else ""
    )
    latest_summary["eta_minutes_remaining"] = (
        round(eta_remaining_minutes, 2) if eta_remaining_minutes is not None else ""
    )

    if runs:
        run_dir = outdir / f"{name}_runs"
        run_dir.mkdir(exist_ok=True, parents=True)
        for run_name, run_data in runs.items():
            slug = safe_slug(run_name)
            run_csv_path = run_dir / f"{name}.{slug}.timeseries.csv"
            wrote_run_csv = False
            if replace_data or not run_csv_path.exists():
                with open(run_csv_path, "w", newline="") as rf:
                    writer = csv.writer(rf)
                    header = ["minutes"] + [FDR_SERIES[key]["column"] for key in FDR_ORDER]
                    writer.writerow(header)
                    for idx, minutes in enumerate(run_data["times_min"]):
                        row = [minutes]
                        for key in FDR_ORDER:
                            series = run_data[FDR_SERIES[key]["field"]]
                            row.append(series[idx])
                        writer.writerow(row)
                wrote_run_csv = True
            artifacts["run_timeseries"].append({"path": run_csv_path, "written": wrote_run_csv})

            if run_data["batches"]:
                batch_csv_path = run_dir / f"{name}.{slug}.batches.csv"
                wrote_run_batch = False
                if replace_data or not batch_csv_path.exists():
                    with open(batch_csv_path, "w", newline="") as bf:
                        fieldnames = ["run", "batch_index", "batch_total", "minutes"] + [
                            FDR_SERIES[key]["column"] for key in FDR_ORDER
                        ]
                        writer = csv.DictWriter(bf, fieldnames=fieldnames)
                        writer.writeheader()
                        writer.writerows(run_data["batches"])
                    wrote_run_batch = True
                artifacts["run_batches"].append({"path": batch_csv_path, "written": wrote_run_batch})

            run_plot = plot_run_ids(
                log_name=name,
                run_name=run_name,
                run_data=run_data,
                outdir=run_dir,
                label_width=label_width,
                pretty_labels=pretty_labels,
                dpi=dpi,
                ids_figsize=ids_figsize,
                alpha=alpha,
                replace_plots=replace_plots,
            )
            if run_plot:
                artifacts.setdefault("run_plots", []).append(run_plot)

            run_cumulative = plot_run_cumulative(
                log_name=name,
                run_name=run_name,
                run_data=run_data,
                agg_key=agg_key,
                agg_cfg=agg_cfg,
                outdir=run_dir,
                label_width=label_width,
                pretty_labels=pretty_labels,
                dpi=dpi,
                ids_figsize=ids_figsize,
                alpha=alpha,
                replace_plots=replace_plots,
            )
            if run_cumulative:
                artifacts.setdefault("run_cumulative", []).append(run_cumulative)

            run_cumulative_all = plot_run_cumulative_all_ids(
                log_name=name,
                run_name=run_name,
                run_data=run_data,
                outdir=run_dir,
                label_width=label_width,
                pretty_labels=pretty_labels,
                dpi=dpi,
                ids_figsize=ids_figsize,
                alpha=alpha,
                replace_plots=replace_plots,
                replace_data=replace_data,
            )
            if run_cumulative_all:
                artifacts.setdefault("run_cumulative_all", []).append(run_cumulative_all)

    if data.get("batches"):
        batch_out = outdir / f"{name}.batches.csv"
        wrote_batch = False
        if replace_data or not batch_out.exists():
            with open(batch_out, "w", newline="") as bf:
                fieldnames = ["run", "batch_index", "batch_total", "minutes"] + [
                    FDR_SERIES[key]["column"] for key in FDR_ORDER
                ]
                writer = csv.DictWriter(bf, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(data["batches"])
            wrote_batch = True
        artifacts["global_batches"] = {"path": batch_out, "written": wrote_batch}
    else:
        artifacts["global_batches"] = None

    return latest_summary


def facet_layout(count: int) -> tuple[int, int]:
    if count <= 0:
        return 0, 0
    ncols = min(4, max(1, int(math.ceil(math.sqrt(count)))))
    nrows = int(math.ceil(count / ncols))
    return nrows, ncols


def run_progress_fraction(run_data: Dict[str, Any]) -> float:
    batches = run_data.get("batches") or []
    metadata = run_data.get("metadata") or {}
    total_batches = metadata.get("batch_total")
    if total_batches:
        max_index = 0
        for entry in batches:
            try:
                max_index = max(max_index, int(entry.get("batch_index", 0)))
            except (TypeError, ValueError):
                continue
        if total_batches > 0:
            return min(max_index / total_batches, 1.0)
    times = run_data.get("times_min") or []
    if times and metadata.get("ms1_scans"):
        return 1.0
    return 0.0


def plot_runs_facet(
    log_name: str,
    runs: Dict[str, Dict[str, Any]],
    agg_cfg: Dict[str, Any],
    outdir: Path,
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    replace_plots: bool,
    alpha: float,
) -> Dict[str, Any] | None:
    run_items = list(runs.items())
    if not run_items:
        return None

    nrows, ncols = facet_layout(len(run_items))
    if nrows == 0 or ncols == 0:
        return None

    facet_path = outdir / f"{log_name}.facet_{agg_cfg['slug']}_by_run.png"
    if not replace_plots and facet_path.exists():
        return {"path": facet_path, "written": False}

    fig, axes = plt.subplots(nrows, ncols, figsize=(ncols * 4.2, nrows * 3.2), sharex=True, sharey=True)
    axes_arr = axes if isinstance(axes, np.ndarray) else np.array([axes])
    axes_flat = axes_arr.ravel()

    for idx, (run_name, run_data) in enumerate(run_items):
        ax = axes_flat[idx]
        display = prettify_label(run_name, label_width, pretty_labels)
        ax.plot(run_data["times_min"], run_data[agg_cfg["field"]], color="#1f77b4", alpha=alpha)
        ax.set_title(display)
        ax.set_xlabel("minutes")
        if idx % ncols == 0:
            ax.set_ylabel(agg_cfg["label"])
        ax.grid(alpha=0.2)

    for idx in range(len(run_items), len(axes_flat)):
        axes_flat[idx].remove()

    fig.suptitle(f"{log_name}: {agg_cfg['label']} over time (per run)")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(facet_path, dpi=dpi)
    plt.close(fig)
    return {"path": facet_path, "written": True}


def plot_batches_facet(
    log_name: str,
    runs: Dict[str, Dict[str, Any]],
    agg_cfg: Dict[str, Any],
    outdir: Path,
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    replace_plots: bool,
    alpha: float,
) -> Dict[str, Any] | None:
    run_items = [(name, data) for name, data in runs.items() if data["batches"]]
    if not run_items:
        return None

    nrows, ncols = facet_layout(len(run_items))
    if nrows == 0 or ncols == 0:
        return None

    facet_path = outdir / f"{log_name}.facet_{agg_cfg['slug']}_by_batch.png"
    if not replace_plots and facet_path.exists():
        return {"path": facet_path, "written": False}

    fig, axes = plt.subplots(nrows, ncols, figsize=(ncols * 4.2, nrows * 3.2), sharex=False, sharey=True)
    axes_arr = axes if isinstance(axes, np.ndarray) else np.array([axes])
    axes_flat = axes_arr.ravel()

    for idx, (run_name, run_data) in enumerate(run_items):
        ax = axes_flat[idx]
        batches = run_data["batches"]
        x_vals = [entry["batch_index"] for entry in batches]
        y_vals = [entry[agg_cfg["column"]] for entry in batches]
        ax.plot(x_vals, y_vals, marker="o", linestyle="-", color="#ff7f0e", alpha=alpha)
        display = prettify_label(run_name, label_width, pretty_labels)
        ax.set_title(display)
        ax.set_xlabel("batch #")
        if idx % ncols == 0:
            ax.set_ylabel(agg_cfg["label"])
        max_batch = run_data["metadata"].get("batch_total") if run_data.get("metadata") else None
        if max_batch:
            ax.set_xlim(1, max_batch)
        ax.grid(alpha=0.2)

    for idx in range(len(run_items), len(axes_flat)):
        axes_flat[idx].remove()

    fig.suptitle(f"{log_name}: {agg_cfg['label']} by batch")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(facet_path, dpi=dpi)
    plt.close(fig)
    return {"path": facet_path, "written": True}


def extract_run_series(run_data: Dict[str, Any]) -> tuple[List[float], Dict[str, List[int]]]:
    minutes: List[float] = []
    series_points: Dict[str, List[int]] = {key: [] for key in FDR_ORDER}
    time_values = run_data.get("times_min") or []
    raw_series = {
        key: run_data.get(FDR_SERIES[key]["field"]) or []
        for key in FDR_ORDER
    }

    for idx, raw_time in enumerate(time_values):
        try:
            minutes_float = float(raw_time)
        except (TypeError, ValueError):
            continue
        if math.isnan(minutes_float) or math.isinf(minutes_float):
            continue
        if any(idx >= len(values) for values in raw_series.values()):
            continue
        minutes.append(minutes_float)
        for key, values in raw_series.items():
            series_points[key].append(int(values[idx]))

    return minutes, series_points


def plot_run_ids(
    log_name: str,
    run_name: str,
    run_data: Dict[str, Any],
    outdir: Path,
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    ids_figsize: tuple[float, float],
    alpha: float,
    replace_plots: bool,
) -> Dict[str, Any] | None:
    minutes, series_points = extract_run_series(run_data)
    if not minutes:
        return None

    slug = safe_slug(run_name)
    fig_path = outdir / f"{log_name}.{slug}.ids_over_time.png"
    if not replace_plots and fig_path.exists():
        return {"path": fig_path, "written": False}

    fig = plt.figure(figsize=ids_figsize)
    for key in FDR_ORDER:
        cfg = FDR_SERIES[key]
        plt.plot(minutes, series_points[key], label=cfg["label"], alpha=alpha)
    display = prettify_label(run_name, label_width, pretty_labels)
    plt.title(display or run_name)
    plt.xlabel("minutes (since log start)")
    plt.ylabel("ID count")
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(fig_path, dpi=dpi)
    plt.close(fig)
    return {"path": fig_path, "written": True}


def plot_run_cumulative(
    log_name: str,
    run_name: str,
    run_data: Dict[str, Any],
    agg_key: str,
    agg_cfg: Dict[str, Any],
    outdir: Path,
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    ids_figsize: tuple[float, float],
    alpha: float,
    replace_plots: bool,
) -> Dict[str, Any] | None:
    minutes, series_points = extract_run_series(run_data)
    if not minutes:
        return None

    values = series_points.get(agg_key)
    if not values:
        return None

    cumulative_values: List[int] = []
    total = 0
    prev = 0
    for value in values:
        if value > prev:
            total += value - prev
        prev = value
        cumulative_values.append(total)

    if not cumulative_values:
        return None

    slug = safe_slug(run_name)
    fig_path = outdir / f"{log_name}.{slug}.cumulative_{agg_cfg['slug']}_over_time.png"
    if not replace_plots and fig_path.exists():
        return {"path": fig_path, "written": False}

    fig = plt.figure(figsize=ids_figsize)
    plt.plot(minutes, cumulative_values, color="#2ca02c", alpha=alpha)
    display = prettify_label(run_name, label_width, pretty_labels)
    plt.title(f"{display or run_name}: cumulative {agg_cfg['label']}")
    plt.xlabel("minutes (since log start)")
    plt.ylabel(f"Cumulative {agg_cfg['label']}")
    plt.tight_layout()
    plt.savefig(fig_path, dpi=dpi)
    plt.close(fig)
    return {"path": fig_path, "written": True}


def plot_run_cumulative_all_ids(
    log_name: str,
    run_name: str,
    run_data: Dict[str, Any],
    outdir: Path,
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    ids_figsize: tuple[float, float],
    alpha: float,
    replace_plots: bool,
    replace_data: bool,
) -> Dict[str, Any] | None:
    minutes, series_points = extract_run_series(run_data)
    if not minutes:
        return None

    cumulative_map: Dict[str, List[int]] = {}
    for key in FDR_ORDER:
        values = series_points.get(key)
        if not values:
            continue
        cumulative_map[key] = cumulative_series(values)

    if not cumulative_map:
        return None

    slug = safe_slug(run_name)
    csv_path = outdir / f"{log_name}.{slug}.cumulative_ids_timeseries.csv"
    written_csv = False
    if replace_data or not csv_path.exists():
        with open(csv_path, "w", newline="") as cf:
            writer = csv.writer(cf)
            header = ["minutes"] + [FDR_SERIES[key]["column"] for key in FDR_ORDER]
            writer.writerow(header)
            for idx, minutes_val in enumerate(minutes):
                row = [minutes_val]
                for key in FDR_ORDER:
                    totals = cumulative_map.get(key)
                    row.append(totals[idx] if totals and idx < len(totals) else "")
                writer.writerow(row)
        written_csv = True

    fig_path = outdir / f"{log_name}.{slug}.cumulative_ids_over_time.png"
    if not replace_plots and fig_path.exists():
        return {
            "plot": {"path": fig_path, "written": False},
            "csv": {"path": csv_path, "written": written_csv},
        }

    fig = plt.figure(figsize=ids_figsize)
    for key in FDR_ORDER:
        totals = cumulative_map.get(key)
        if not totals:
            continue
        cfg = FDR_SERIES[key]
        plt.plot(minutes, totals, label=cfg["label"], alpha=alpha)
    display = prettify_label(run_name, label_width, pretty_labels)
    plt.title(f"{display or run_name}: cumulative IDs (all FDRs)")
    plt.xlabel("minutes (since log start)")
    plt.ylabel("Cumulative IDs")
    plt.legend(loc="best")
    plt.tight_layout()
    plt.savefig(fig_path, dpi=dpi)
    plt.close(fig)

    return {
        "plot": {"path": fig_path, "written": True},
        "csv": {"path": csv_path, "written": written_csv},
    }


def resolve_log_starts(records: Sequence[Dict[str, Any]]) -> tuple[List[datetime], datetime]:
    starts_raw: List[datetime | None] = []
    actual_starts: List[datetime] = []
    for rec in records:
        data = rec["data"]
        start = data.get("start_time")
        if start is None:
            path = data.get("path")
            if path:
                try:
                    start = datetime.fromtimestamp(Path(path).stat().st_mtime)
                except (OSError, ValueError):
                    start = None
        starts_raw.append(start)
        if start is not None:
            actual_starts.append(start)

    anchor = min(actual_starts) if actual_starts else datetime.now()
    fallback_step = timedelta(seconds=1)
    resolved: List[datetime] = []
    current_anchor = anchor - fallback_step
    for start in starts_raw:
        if start is None:
            current_anchor = current_anchor + fallback_step
            resolved.append(current_anchor)
        else:
            current_anchor = start
            resolved.append(start)

    earliest = min(resolved) if resolved else anchor
    return resolved, earliest


def plot_cumulative(
    records: Sequence[Dict[str, Any]],
    agg_cfg: Dict[str, Any],
    outdir: Path,
    label_width: int,
    pretty_labels: bool,
    dpi: int,
    replace_plots: bool,
    replace_data: bool,
    figsize: tuple[float, float],
    alpha: float,
) -> Dict[str, Any] | None:
    starts, earliest = resolve_log_starts(records)
    if not records or not starts:
        return None

    cumulative_series: List[tuple[str, List[float], List[int], List[datetime]]] = []
    csv_rows: List[tuple[float, str, int, str]] = []

    for rec, start in zip(records, starts):
        data = rec["data"]
        times = data.get("times_min") or []
        series = data.get(agg_cfg["field"]) or []
        if not times or not series:
            continue
        cumulative_total = 0
        prev_value = 0
        rel_minutes: List[float] = []
        totals: List[int] = []
        timestamps: List[datetime] = []
        for minutes, value in zip(times, series):
            try:
                minutes_float = float(minutes)
            except (TypeError, ValueError):
                continue
            if math.isnan(minutes_float) or math.isinf(minutes_float):
                continue
            try:
                dt = start + timedelta(minutes=minutes_float)
            except Exception:
                continue
            if value > prev_value:
                cumulative_total += value - prev_value
            prev_value = value
            rel = (dt - earliest).total_seconds() / 60.0
            rel_minutes.append(rel)
            totals.append(cumulative_total)
            timestamps.append(dt)
            csv_rows.append((rel, rec["name"], cumulative_total, dt.isoformat()))
        if rel_minutes:
            cumulative_series.append((rec["name"], rel_minutes, totals, timestamps))

    if not cumulative_series:
        return None

    csv_rows.sort(key=lambda row: (row[0], row[1]))

    cumulative_csv = outdir / f"cumulative_{agg_cfg['slug']}_timeseries.csv"
    cumulative_png = outdir / f"cumulative_{agg_cfg['slug']}_over_time.png"

    written_csv = False
    if replace_data or not cumulative_csv.exists():
        with open(cumulative_csv, "w", newline="") as cf:
            writer = csv.writer(cf)
            writer.writerow(["minutes", "log", agg_cfg["label"], "timestamp_iso"])
            for minutes_rel, log_name, total, ts_iso in csv_rows:
                writer.writerow([minutes_rel, log_name, total, ts_iso])
        written_csv = True

    written_png = False
    if replace_plots or not cumulative_png.exists():
        fig = plt.figure(figsize=figsize)
        for log_name, rel_minutes, totals, _ in cumulative_series:
            display = prettify_label(log_name, label_width, pretty_labels)
            plt.plot(rel_minutes, totals, label=display, alpha=alpha)
        plt.title(f"Cumulative {agg_cfg['label']} per log")
        plt.xlabel("minutes (since earliest log start)")
        plt.ylabel(agg_cfg["label"])
        if len(cumulative_series) <= 10:
            plt.legend(loc="best")
        plt.tight_layout()
        plt.savefig(cumulative_png, dpi=dpi)
        plt.close(fig)
        written_png = True

    return {
        "csv": {"path": cumulative_csv, "written": written_csv},
        "plot": {"path": cumulative_png, "written": written_png},
    }


def build_global_cumulative(
    records: Sequence[Dict[str, Any]],
    series_key: str,
) -> tuple[List[float], List[int], List[datetime]] | None:
    starts, earliest = resolve_log_starts(records)
    if not records or not starts:
        return None

    events: List[tuple[datetime, int]] = []
    for rec, start in zip(records, starts):
        data = rec["data"]
        times = data.get("times_min") or []
        series = data.get(FDR_SERIES[series_key]["field"]) or []
        prev = 0
        for minutes, value in zip(times, series):
            try:
                minutes_float = float(minutes)
            except (TypeError, ValueError):
                continue
            if math.isnan(minutes_float) or math.isinf(minutes_float):
                continue
            try:
                dt = start + timedelta(minutes=minutes_float)
            except Exception:
                continue
            try:
                value_int = int(value)
            except (TypeError, ValueError):
                continue
            delta = value_int - prev if value_int > prev else 0
            prev = value_int if value_int >= 0 else 0
            if delta > 0:
                events.append((dt, delta))

    if not events:
        return None

    events.sort(key=lambda item: item[0])
    minutes_rel: List[float] = []
    totals: List[int] = []
    timestamps: List[datetime] = []
    running_total = 0
    for dt, delta in events:
        running_total += delta
        rel = (dt - earliest).total_seconds() / 60.0
        minutes_rel.append(rel)
        totals.append(running_total)
        timestamps.append(dt)

    return minutes_rel, totals, timestamps


def plot_cumulative_all_ids(
    records: Sequence[Dict[str, Any]],
    outdir: Path,
    dpi: int,
    replace_plots: bool,
    replace_data: bool,
    figsize: tuple[float, float],
    alpha: float,
) -> Dict[str, Any] | None:
    series_map: Dict[str, tuple[List[float], List[int], List[datetime]]] = {}
    csv_rows: List[tuple[float, str, int, str]] = []

    for key in FDR_ORDER:
        result = build_global_cumulative(records, key)
        if not result:
            continue
        minutes_rel, totals, timestamps = result
        series_map[key] = (minutes_rel, totals, timestamps)
        label = FDR_SERIES[key]["label"]
        for minute, total, dt in zip(minutes_rel, totals, timestamps):
            csv_rows.append((minute, label, total, dt.isoformat()))

    if not series_map:
        return None

    csv_rows.sort(key=lambda row: (row[0], row[1]))

    csv_path = outdir / "cumulative_ids_timeseries.csv"
    written_csv = False
    if replace_data or not csv_path.exists():
        with open(csv_path, "w", newline="") as cf:
            writer = csv.writer(cf)
            writer.writerow(["minutes", "FDR", "Cumulative_IDs", "timestamp_iso"])
            for minute, label, total, ts_iso in csv_rows:
                writer.writerow([minute, label, total, ts_iso])
        written_csv = True

    plot_path = outdir / "cumulative_ids_over_time.png"
    written_plot = False
    if replace_plots or not plot_path.exists():
        fig = plt.figure(figsize=figsize)
        for key in FDR_ORDER:
            series = series_map.get(key)
            if not series:
                continue
            minutes_rel, totals, _ = series
            cfg = FDR_SERIES[key]
            plt.plot(minutes_rel, totals, label=cfg["label"], alpha=alpha)
        plt.title("Cumulative identifications across logs")
        plt.xlabel("minutes (since earliest log start)")
        plt.ylabel("Cumulative IDs")
        plt.legend(loc="best")
        plt.tight_layout()
        plt.savefig(plot_path, dpi=dpi)
        plt.close(fig)
        written_plot = True

    return {
        "csv": {"path": csv_path, "written": written_csv},
        "plot": {"path": plot_path, "written": written_plot},
    }
