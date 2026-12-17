"""Background jobs for long tasks (model fits, data pulls), so web requests never block.

One worker thread runs jobs in order: Meridian fits use most of the CPU, so running them in parallel would only slow each down. Job state lives in memory; finished runs are on disk, so a restart loses only the job list.
"""

from __future__ import annotations

import io
import threading
import traceback
import uuid
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

MAX_JOBS_KEPT = 50
LOG_TAIL_CHARS = 20_000


class _JobLog(io.TextIOBase):
    """A write-only stream that keeps the last LOG_TAIL_CHARS characters for one job."""

    def __init__(self) -> None:
        self._buf = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            self._buf = (self._buf + text)[-LOG_TAIL_CHARS:]
        return len(text)

    def value(self) -> str:
        with self._lock:
            return self._buf


@dataclass
class Job:
    id: str
    kind: str  # "fit" | "pull"
    label: str
    status: str = "queued"  # queued | running | succeeded | failed
    created: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    started: str | None = None
    finished: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    _log: _JobLog = field(default_factory=_JobLog, repr=False)

    def to_dict(self, include_log: bool = True) -> dict[str, Any]:
        out = {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "status": self.status,
            "created": self.created,
            "started": self.started,
            "finished": self.finished,
            "result": self.result,
            "error": self.error,
        }
        if include_log:
            out["log"] = self._log.value()
        return out


class _ThreadRoutedStdout(io.TextIOBase):
    """sys.stdout replacement that sends a job thread's prints to its own log.

    ``contextlib.redirect_stdout`` swaps the process-wide stream, which would mix output from the web server's threads into a job log. This routes by thread instead.
    """

    def __init__(self, fallback) -> None:
        self.fallback = fallback
        self.targets: dict[int, _JobLog] = {}

    def write(self, text: str) -> int:
        target = self.targets.get(threading.get_ident())
        return (target or self.fallback).write(text)

    def flush(self) -> None:
        self.fallback.flush()


class JobRunner:
    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mmm-job")
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()
        self._stdout: _ThreadRoutedStdout | None = None

    def _install_stdout(self) -> _ThreadRoutedStdout:
        import sys

        if self._stdout is None or sys.stdout is not self._stdout:
            self._stdout = _ThreadRoutedStdout(sys.stdout)
            sys.stdout = self._stdout
        return self._stdout

    def submit(self, kind: str, label: str, fn: Callable[[], dict[str, Any]]) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, label=label)
        with self._lock:
            self._jobs[job.id] = job
            while len(self._jobs) > MAX_JOBS_KEPT:
                oldest = next(iter(self._jobs))
                if self._jobs[oldest].status in ("queued", "running"):
                    break
                self._jobs.pop(oldest)
        router = self._install_stdout()

        def run() -> None:
            job.status, job.started = "running", datetime.now(UTC).isoformat()
            router.targets[threading.get_ident()] = job._log
            try:
                job.result = fn()
                job.status = "succeeded"
            except Exception as err:  # reported to the user via the job, never crashes the server
                job.error = str(err) or type(err).__name__
                job._log.write("\n" + "".join(traceback.format_exception_only(type(err), err)))
                job.status = "failed"
            finally:
                router.targets.pop(threading.get_ident(), None)
                job.finished = datetime.now(UTC).isoformat()

        self._executor.submit(run)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        return list(reversed(self._jobs.values()))

    def busy(self) -> bool:
        return any(j.status in ("queued", "running") for j in self._jobs.values())
