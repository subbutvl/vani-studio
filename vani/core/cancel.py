"""CancelToken and progress callback types, shared by engines, audio tools and workers.

Pure stdlib (no Qt), so headless code and the GUI use the same objects.
Long-running code calls cancel.check() at safe points: it waits while the job
is paused and raises JobCancelled once the job is cancelled.
"""

from __future__ import annotations

import threading
from typing import Callable, Protocol


class JobCancelled(Exception):
    """Raised inside a job when the user pressed Cancel."""


class CancelToken:
    def __init__(self) -> None:
        self._cancelled = threading.Event()
        self._running = threading.Event()
        self._running.set()

    def cancel(self) -> None:
        self._cancelled.set()
        self._running.set()  # wake a paused job so it can stop

    def pause(self) -> None:
        if not self._cancelled.is_set():
            self._running.clear()

    def resume(self) -> None:
        self._running.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    @property
    def is_paused(self) -> bool:
        return not self._running.is_set()

    def wait_if_paused(self, poll_s: float = 0.1) -> None:
        while not self._running.wait(poll_s):
            pass

    def check(self) -> None:
        """Safe point: block while paused, raise JobCancelled if cancelled."""
        self.wait_if_paused()
        if self._cancelled.is_set():
            raise JobCancelled()


class ProgressFn(Protocol):
    def __call__(self, percent: int, label: str = "") -> None: ...


def no_progress(percent: int, label: str = "") -> None:
    """Default progress callback that does nothing."""


def scaled(progress: ProgressFn, start: int, end: int) -> Callable[[int, str], None]:
    """Map a sub-task's 0-100 onto start-end of the parent's progress bar."""

    def inner(percent: int, label: str = "") -> None:
        pct = max(0, min(100, percent))
        progress(start + (end - start) * pct // 100, label)

    return inner
