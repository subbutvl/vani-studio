"""Module 1.3: run long jobs off the UI thread, with progress, pause, resume, cancel.

    runner = JobRunner()
    job = runner.submit(fn, name="Build loop", gpu=False)
    job.signals.progress.connect(bar_update)       # (percent, label), on the UI thread
    job.signals.finished.connect(on_done)          # result object

fn(progress, cancel) runs in its own QThread. progress(percent, label) reports
progress; progress.log(text) adds a log line; cancel.check() is the safe point
for pause and cancel. At most one GPU job runs at a time; later GPU jobs wait.
"""

from __future__ import annotations

import itertools
import logging
import traceback
from collections import deque
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal, Slot

from vani.core.cancel import CancelToken, JobCancelled

log = logging.getLogger(__name__)

__all__ = ["CancelToken", "JobCancelled", "Job", "JobRunner", "JobSignals", "Progress"]

_ids = itertools.count(1)


class JobSignals(QObject):
    progress = Signal(int, str)   # percent, stage label
    log = Signal(str)
    finished = Signal(object)     # result object
    failed = Signal(str)          # traceback text
    cancelled = Signal()
    done = Signal(str)            # job id; always last, whatever the outcome


class Progress:
    """The progress callable handed to job functions."""

    def __init__(self, signals: JobSignals) -> None:
        self._signals = signals

    def __call__(self, percent: int, label: str = "") -> None:
        self._signals.progress.emit(int(max(0, min(100, percent))), label)

    def log(self, text: str) -> None:
        self._signals.log.emit(text)


class _Worker(QObject):
    def __init__(self, job: "Job") -> None:
        super().__init__()
        self._job = job

    @Slot()
    def run(self) -> None:
        job = self._job
        try:
            job.cancel_token.check()
            result = job.fn(Progress(job.signals), job.cancel_token)
        except JobCancelled:
            job.state = "cancelled"
            job.signals.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - every failure must reach the UI
            job.state = "failed"
            job.error = exc
            job.signals.failed.emit("".join(traceback.format_exception(exc)))
        else:
            job.state = "finished"
            job.result = result
            job.signals.finished.emit(result)
        finally:
            job.signals.done.emit(job.id)


class Job:
    def __init__(self, fn: Callable[[Progress, CancelToken], Any], name: str, gpu: bool = False) -> None:
        self.id = f"job{next(_ids):04d}"
        self.fn = fn
        self.name = name
        self.gpu = gpu
        self.signals = JobSignals()
        self.cancel_token = CancelToken()
        self.state = "queued"  # queued | running | finished | failed | cancelled
        self.result: Any = None
        self.error: BaseException | None = None
        self._thread: QThread | None = None
        self._worker: _Worker | None = None


class JobRunner(QObject):
    job_started = Signal(str)
    job_done = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._jobs: dict[str, Job] = {}
        self._gpu_queue: deque[Job] = deque()
        self._gpu_busy = False

    def submit(self, fn: Callable[[Progress, CancelToken], Any], name: str = "job", gpu: bool = False) -> Job:
        job = Job(fn, name, gpu)
        self._jobs[job.id] = job
        if gpu and self._gpu_busy:
            self._gpu_queue.append(job)
        else:
            self._start(job)
        return job

    def _start(self, job: Job) -> None:
        if job.cancel_token.is_cancelled:  # cancelled while queued
            job.state = "cancelled"
            job.signals.cancelled.emit()
            job.signals.done.emit(job.id)
            self._on_done(job.id)
            return
        if job.gpu:
            self._gpu_busy = True
        thread = QThread()
        worker = _Worker(job)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        job.signals.done.connect(thread.quit)
        # Bound slot of this QObject -> queued onto the UI thread, never run in the worker.
        job.signals.done.connect(self._on_done)
        job._thread, job._worker = thread, worker
        job.state = "running"
        thread.start()
        self.job_started.emit(job.id)

    @Slot(str)
    def _on_done(self, job_id: str) -> None:
        job = self._jobs[job_id]
        if job._thread is not None:
            job._thread.wait()
            job._worker = None
            job._thread = None
        if job.gpu:
            self._gpu_busy = False
            if self._gpu_queue:
                self._start(self._gpu_queue.popleft())
        self.job_done.emit(job.id)

    def get(self, job_id: str) -> Job:
        return self._jobs[job_id]

    def cancel(self, job_id: str) -> None:
        self._jobs[job_id].cancel_token.cancel()

    def pause(self, job_id: str) -> None:
        self._jobs[job_id].cancel_token.pause()

    def resume(self, job_id: str) -> None:
        self._jobs[job_id].cancel_token.resume()

    def cancel_all(self) -> None:
        for job in self._jobs.values():
            job.cancel_token.cancel()

    def running(self) -> list[Job]:
        return [j for j in self._jobs.values() if j.state in ("queued", "running")]
