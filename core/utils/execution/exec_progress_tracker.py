# core/utils/execution/exec_progress_tracker.py
# VERSION ID: 01

import threading
import time
from typing import Optional


class ProgressTracker:
    """[GLOBAL-ARC-46] Thread-safe real-time micro-batch progress, throughput, and ETA tracker."""

    def __init__(self, total: int, in_flight: int = 0, unit: str = "blk") -> None:
        self.total = max(1, int(total))
        self.done = 0
        self.in_flight = max(0, int(in_flight))
        self.unit = unit
        self.start_time = time.time()
        self._lock = threading.Lock()

    def step(self, completed_delta: int = 1, in_flight: Optional[int] = None) -> None:
        with self._lock:
            self.done = min(self.total, self.done + int(completed_delta))
            if in_flight is not None:
                self.in_flight = max(0, int(in_flight))

    def format_progress(self) -> str:
        with self._lock:
            done, total = self.done, self.total
            rem = max(0, total - done)
            active_if = min(self.in_flight, rem) if rem > 0 else 0
            elapsed = max(0.001, time.time() - self.start_time)
            rate = done / elapsed
            eta_s = (rem / rate) if rate > 0.0 else 0.0
            pct = (done * 100.0) / total
            return (
                f"Done: {done}/{total} ({pct:.1f}%) | In-flight: {active_if} "
                f"| Rate: {rate:.1f} {self.unit}/s | ETA: {eta_s:.1f}s"
            )
