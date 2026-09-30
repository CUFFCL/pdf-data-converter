"""Module-level job functions for TaskRunner tests (must be importable by the
spawned worker process, so they cannot live inside test functions)."""

from __future__ import annotations

import os
import time

from pdf_data_converter.core.errors import InvalidInputError
from pdf_data_converter.core.progress import ProgressUpdate
from pdf_data_converter.services.tasks import TaskContext


def counting_job(count: int, context: TaskContext) -> int:
    for index in range(count):
        context.cancel.raise_if_cancelled()
        context.progress(ProgressUpdate("Counting", f"{index + 1} of {count}", index + 1, count))
        context.emit(index)
    return count * 10


def failing_job(context: TaskContext) -> None:
    raise InvalidInputError("Bad input", hints=("hint one",), title="Custom title")


def buggy_job(context: TaskContext) -> None:
    raise ZeroDivisionError("bug")


def slow_cooperative_job(context: TaskContext) -> None:
    for _ in range(500):
        context.cancel.raise_if_cancelled()
        time.sleep(0.01)


def stubborn_job(context: TaskContext) -> None:
    """Ignores cancellation, like a parser stuck on a pathological PDF."""
    time.sleep(60)


def crashing_job(context: TaskContext) -> None:
    os._exit(3)
