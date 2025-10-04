"""DIA-NN log parsing utilities with streaming support."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import re
from typing import Any, Dict, Iterator, List, Literal, Optional, Tuple

from .constants import FDR_ORDER, FDR_SERIES

TIME_RE = re.compile(r"\[(\d+):(\d+)\]")
FDR_LINE_RE = re.compile(r"Number of IDs at .*FDR:\s*([0-9, ]+)")
PREC_RE = re.compile(r"(\d+)\s+precursors generated")
PROC_FILE_RE = re.compile(r"File #(\d+)/(\d+)")
FILES_TOTAL_RE = re.compile(r"(\d+)\s+files will be processed")
RUN_LOAD_RE = re.compile(r"Loading run\s+(.+)")
RUN_LOADED_RE = re.compile(r"Run loaded:\s*(\d+)\s+MS1 scans and\s+(\d+)\s+MS2 scans in\s+(\d+)\s+cycles")
MS_RANGE_RE = re.compile(r"Detected MS/MS range:\s*([0-9.]+)\s*-\s*([0-9.]+)")
BATCH_RE = re.compile(r"Processing batch #(\d+) out of (\d+)")
CALIB_RE = re.compile(r"Calibrating with mass accuracies\s*([0-9.]+)\s*\(MS1\),\s*([0-9.]+)\s*\(MS2\)")
START_RE = re.compile(r"Current date and time:\s*(.+)")


@dataclass
class StartEvent:
    """Represents detection of the DIA-NN job start timestamp."""

    kind: Literal["start"] = "start"
    timestamp: datetime | None = None


@dataclass
class RunEvent:
    """Signals that a new run is being processed."""

    name: str
    raw_path: Optional[str]
    sequence: int
    file_index: Optional[int]
    file_total: Optional[int]
    kind: Literal["run"] = "run"


@dataclass
class BatchEvent:
    """Exposes batch progress for the current run."""

    run: str
    batch_index: int
    batch_total: int
    kind: Literal["batch"] = "batch"


@dataclass
class MetadataEvent:
    """Communicates metadata updates for the log or an individual run."""

    scope: Literal["log", "run"]
    data: Dict[str, Any]
    run: Optional[str] = None
    kind: Literal["metadata"] = "metadata"


@dataclass
class SnapshotEvent:
    """Captures an identification snapshot for a particular minute."""

    minutes: float
    ids50: int
    ids5: int
    ids1: int
    ids01: int
    run: Optional[str] = None
    batch_index: Optional[int] = None
    batch_total: Optional[int] = None
    ordinal: int = 0
    kind: Literal["snapshot"] = "snapshot"


DiannEvent = StartEvent | RunEvent | BatchEvent | MetadataEvent | SnapshotEvent


def _ensure_run(store: Dict[str, Dict[str, Any]], name: str) -> Dict[str, Any]:
    run = store.get(name)
    if run is None:
        run = {
            "raw_path": None,
            "times_min": [],
            "ids50": [],
            "ids5": [],
            "ids1": [],
            "ids01": [],
            "batches": [],
            "metadata": {},
        }
        store[name] = run
    return run


class DiannLogStream:
    """Stateful parser that can emit DIA-NN log events as they are read."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.times_min: List[float] = []
        self.ids50: List[int] = []
        self.ids5: List[int] = []
        self.ids1: List[int] = []
        self.ids01: List[int] = []
        self.batches: List[Dict[str, Any]] = []
        self.runs: Dict[str, Dict[str, Any]] = {}
        self.start_time: datetime | None = None
        self.precursors: Optional[int] = None
        self.file_prog: Optional[Tuple[int, int]] = None
        self.files_total: Optional[int] = None
        self._snapshot_counter = 0

    def iter_events(self) -> Iterator[DiannEvent]:
        """Yield events in chronological order while updating parser state."""

        last_ts_min: Optional[float] = None
        current_run: Optional[str] = None
        current_batch_index: Optional[int] = None
        current_batch_total: Optional[int] = None
        current_file_index: Optional[int] = None
        current_file_total: Optional[int] = None
        run_sequence = 0

        with self.path.open("r", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.rstrip("\n")

                if self.start_time is None:
                    start_match = START_RE.search(line)
                    if start_match:
                        ts_raw = start_match.group(1).strip()
                        self.start_time = self._parse_start_time(ts_raw)
                        yield StartEvent(timestamp=self.start_time)

                tsm = TIME_RE.search(line)
                if tsm:
                    minutes = int(tsm.group(1))
                    seconds = int(tsm.group(2))
                    last_ts_min = minutes + seconds / 60.0

                fdrm = FDR_LINE_RE.search(line)
                if fdrm:
                    nums = [int(x) for x in re.findall(r"\d+", fdrm.group(1))]
                    if len(nums) >= 4:
                        snapshot = self._handle_snapshot(
                            minutes=last_ts_min,
                            ids50=nums[0],
                            ids5=nums[1],
                            ids1=nums[2],
                            ids01=nums[3],
                            run=current_run,
                            batch_index=current_batch_index,
                            batch_total=current_batch_total,
                        )
                        yield snapshot
                        current_batch_index = None
                    continue

                if self.precursors is None:
                    pm = PREC_RE.search(line)
                    if pm:
                        try:
                            self.precursors = int(pm.group(1))
                            yield MetadataEvent(scope="log", data={"precursors": self.precursors})
                        except ValueError:
                            self.precursors = None

                pfm = PROC_FILE_RE.search(line)
                if pfm:
                    try:
                        current = int(pfm.group(1))
                        total = int(pfm.group(2))
                        current_file_index = current
                        current_file_total = total
                        self.file_prog = (current, total)
                        if self.files_total is None:
                            self.files_total = total
                        yield MetadataEvent(
                            scope="log",
                            data={"file_progress": {"current": current, "total": total}},
                        )
                    except ValueError:
                        current_file_index = None
                        current_file_total = None
                    continue

                files_total_match = FILES_TOTAL_RE.search(line)
                if files_total_match and self.files_total is None:
                    try:
                        self.files_total = int(files_total_match.group(1))
                        yield MetadataEvent(scope="log", data={"files_total": self.files_total})
                    except ValueError:
                        self.files_total = None

                run_match = RUN_LOAD_RE.search(line)
                if run_match:
                    run_path = run_match.group(1).strip()
                    run_name = Path(run_path).name
                    current_run = run_name
                    run_data = _ensure_run(self.runs, run_name)
                    if not run_data["raw_path"]:
                        run_data["raw_path"] = run_path
                    run_sequence += 1
                    run_data["metadata"].setdefault("sequence", run_sequence)
                    if current_file_index is not None:
                        run_data["metadata"]["file_index"] = current_file_index
                    if current_file_total is not None:
                        run_data["metadata"]["file_total"] = current_file_total
                    yield RunEvent(
                        name=run_name,
                        raw_path=run_path,
                        sequence=run_sequence,
                        file_index=current_file_index,
                        file_total=current_file_total,
                    )
                    current_batch_index = None
                    current_batch_total = None
                    continue

                if current_run:
                    run_data = _ensure_run(self.runs, current_run)
                    loaded_match = RUN_LOADED_RE.search(line)
                    if loaded_match:
                        payload = {
                            "ms1_scans": int(loaded_match.group(1)),
                            "ms2_scans": int(loaded_match.group(2)),
                            "cycles": int(loaded_match.group(3)),
                        }
                        run_data["metadata"].update(payload)
                        yield MetadataEvent(scope="run", run=current_run, data=payload)
                        continue

                    range_match = MS_RANGE_RE.search(line)
                    if range_match:
                        payload = {
                            "msms_range": {
                                "min_mz": float(range_match.group(1)),
                                "max_mz": float(range_match.group(2)),
                            }
                        }
                        run_data["metadata"].update(payload)
                        yield MetadataEvent(scope="run", run=current_run, data=payload)
                        continue

                    calib_match = CALIB_RE.search(line)
                    if calib_match:
                        payload = {
                            "calibration_ppm": {
                                "ms1": float(calib_match.group(1)),
                                "ms2": float(calib_match.group(2)),
                            }
                        }
                        run_data["metadata"].update(payload)
                        yield MetadataEvent(scope="run", run=current_run, data=payload)
                        continue

                batch_match = BATCH_RE.search(line)
                if batch_match:
                    current_batch_index = int(batch_match.group(1))
                    current_batch_total = int(batch_match.group(2))
                    if current_run:
                        run_data = _ensure_run(self.runs, current_run)
                        run_data["metadata"]["batch_total"] = current_batch_total
                        yield BatchEvent(
                            run=current_run,
                            batch_index=current_batch_index,
                            batch_total=current_batch_total,
                        )
                    continue

    def _handle_snapshot(
        self,
        *,
        minutes: Optional[float],
        ids50: int,
        ids5: int,
        ids1: int,
        ids01: int,
        run: Optional[str],
        batch_index: Optional[int],
        batch_total: Optional[int],
    ) -> SnapshotEvent:
        timestamp = minutes if minutes is not None else float("nan")
        self.times_min.append(timestamp)
        self.ids50.append(ids50)
        self.ids5.append(ids5)
        self.ids1.append(ids1)
        self.ids01.append(ids01)

        if run:
            run_data = _ensure_run(self.runs, run)
            run_data["times_min"].append(timestamp)
            run_data["ids50"].append(ids50)
            run_data["ids5"].append(ids5)
            run_data["ids1"].append(ids1)
            run_data["ids01"].append(ids01)
            if batch_index is not None:
                batch_entry = {
                    "run": run,
                    "batch_index": batch_index,
                    "batch_total": batch_total,
                    "minutes": timestamp,
                }
                for key in FDR_ORDER:
                    field = FDR_SERIES[key]["column"]
                    value = (
                        ids50 if key == "50"
                        else ids5 if key == "5"
                        else ids1 if key == "1"
                        else ids01
                    )
                    batch_entry[field] = value
                run_data["batches"].append(batch_entry)
                self.batches.append(batch_entry.copy())

        self._snapshot_counter += 1
        return SnapshotEvent(
            minutes=timestamp,
            ids50=ids50,
            ids5=ids5,
            ids1=ids1,
            ids01=ids01,
            run=run,
            batch_index=batch_index,
            batch_total=batch_total,
            ordinal=self._snapshot_counter,
        )

    @staticmethod
    def _parse_start_time(raw: str) -> datetime | None:
        try:
            return datetime.strptime(raw, "%a %b %d %H:%M:%S %Y")
        except ValueError:
            try:
                return datetime.fromisoformat(raw)
            except ValueError:
                return None

    def to_record(self) -> Dict[str, Any]:
        """Return the accumulated parse dictionary compatible with legacy code."""

        return {
            "path": str(self.path),
            "times_min": self.times_min,
            "ids50": self.ids50,
            "ids5": self.ids5,
            "ids1": self.ids1,
            "ids01": self.ids01,
            "precursors": self.precursors,
            "file_prog": self.file_prog,
            "files_total": self.files_total,
            "runs": self.runs,
            "batches": self.batches,
            "start_time": self.start_time,
        }


def open_log_stream(path: str | Path) -> DiannLogStream:
    """Create a streaming parser for the provided log path."""

    return DiannLogStream(path)


def stream_log_events(path: str | Path) -> Iterator[DiannEvent]:
    """Convenience wrapper that yields events without exposing the stream state."""

    stream = open_log_stream(path)
    yield from stream.iter_events()


def parse_log(path: str | Path) -> Dict[str, Any]:
    """Parse a DIA-NN log and return the aggregate record structure."""

    stream = open_log_stream(path)
    for _ in stream.iter_events():
        pass
    return stream.to_record()


__all__ = [
    "BatchEvent",
    "DiannEvent",
    "DiannLogStream",
    "MetadataEvent",
    "RunEvent",
    "SnapshotEvent",
    "StartEvent",
    "open_log_stream",
    "parse_log",
    "stream_log_events",
]
