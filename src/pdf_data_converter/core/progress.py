"""Progress reporting and cooperative cancellation primitives.

Long-running operations accept a :data:`ProgressCallback` and a
:class:`CancellationToken`. Neither knows anything about the GUI, which keeps
the core engine usable (and testable) from plain Python.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pdf_data_converter.core.errors import OperationCancelled


@dataclass(frozen=True, slots=True)
class ProgressUpdate:
    phase: str
    """Short description of the current activity, e.g. ``"Analyzing PDF…"``."""

    detail: str = ""
    """Finer-grained position, e.g. ``"Page 4 of 12"``."""

    current: int = 0
    total: int = 0

    @property
    def fraction(self) -> float | None:
        """Completion in ``[0, 1]``, or ``None`` when the total is unknown."""
        if self.total <= 0:
            return None
        return min(max(self.current / self.total, 0.0), 1.0)


ProgressCallback = Callable[[ProgressUpdate], None]


def ignore_progress(_update: ProgressUpdate) -> None:
    """Default callback for callers that do not care about progress."""


class EventLike(Protocol):
    def set(self) -> None: ...
    def is_set(self) -> bool: ...


class CancellationToken:
    """Flag checked cooperatively by workers between work units.

    Backed by a :class:`threading.Event` by default; pass a
    ``multiprocessing`` event to share cancellation across processes.
    """

    def __init__(self, event: EventLike | None = None) -> None:
        self._event: EventLike = event if event is not None else threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise OperationCancelled
