"""Background job execution in a separate worker *process*.

Why a process and not a thread: PDF parsing (pdfminer) is CPU-bound pure
Python. In a thread it competes with the Tk main loop for the GIL. Measured
with ``scripts/benchmark_worker.py`` (60/250-page PDFs): the thread variant
took 1.76 s / 3.21 s versus 0.63 s / 2.11 s for the process, and stalled the
UI up to 4x longer. A process also lets us force-stop a pathological PDF that
hangs the parser, and a parser crash cannot take the GUI down with it.

Protocol:
* The GUI calls :meth:`TaskRunner.start` with a *picklable* module-level job
  function and its arguments. The job receives a :class:`TaskContext`.
* The worker streams immutable events back over a multiprocessing queue; the
  GUI thread drains them with :meth:`TaskRunner.poll` (via ``widget.after``),
  so no Tk widget is ever touched from another thread.
* Cancellation is cooperative through a shared event; if the worker does not
  stop within :data:`HARD_CANCEL_SECONDS`, the process is terminated.
* Log records from the worker are forwarded to the main process's handlers.
"""

from __future__ import annotations

import logging
import multiprocessing
import queue
import time
from collections.abc import Callable
from dataclasses import dataclass
from logging.handlers import QueueHandler, QueueListener
from multiprocessing.process import BaseProcess
from typing import Any

from pdf_data_converter.core.errors import ConverterError, OperationCancelled, unexpected_error
from pdf_data_converter.core.progress import CancellationToken, ProgressUpdate

logger = logging.getLogger(__name__)

HARD_CANCEL_SECONDS = 5.0
_SHUTDOWN = None


@dataclass(frozen=True, slots=True)
class TaskProgress:
    update: ProgressUpdate


@dataclass(frozen=True, slots=True)
class TaskItemDone:
    """Intermediate result, e.g. one document of a batch finished."""

    payload: object


@dataclass(frozen=True, slots=True)
class TaskSucceeded:
    result: object


@dataclass(frozen=True, slots=True)
class TaskFailed:
    error: ConverterError


@dataclass(frozen=True, slots=True)
class TaskCancelled:
    forced: bool = False
    """True when the worker ignored the cancel request and had to be terminated.

    Cleanup code in the worker (e.g. removal of staged ``.partial`` export
    files) may not have run in that case."""


TaskEvent = TaskProgress | TaskItemDone | TaskSucceeded | TaskFailed | TaskCancelled
TERMINAL_EVENTS = (TaskSucceeded, TaskFailed, TaskCancelled)


class TaskContext:
    """Handed to a job; the only channel a worker has back to the GUI."""

    def __init__(self, send: Callable[[TaskEvent], None], cancel: CancellationToken) -> None:
        self._send = send
        self.cancel = cancel

    def progress(self, update: ProgressUpdate) -> None:
        self._send(TaskProgress(update))

    def emit(self, payload: object) -> None:
        self._send(TaskItemDone(payload))


Job = Callable[..., object]
"""A module-level function ``job(*args, context)``; must be picklable."""


def run_job(job: Job, args: tuple[Any, ...], context: TaskContext) -> TaskEvent:
    """Execute a job and convert its outcome into a terminal event."""
    try:
        result = job(*args, context)
    except OperationCancelled:
        logger.info("Task cancelled")
        return TaskCancelled()
    except ConverterError as exc:
        logger.warning("Task failed: %s", exc.user_message)
        return TaskFailed(exc)
    except Exception:
        logger.exception("Unexpected error in background task")
        return TaskFailed(unexpected_error())
    return TaskSucceeded(result)


def _worker_main(
    jobs: multiprocessing.Queue[Any],
    events: multiprocessing.Queue[Any],
    cancel_flag: Any,
    log_queue: multiprocessing.Queue[Any],
    log_level: int,
) -> None:  # pragma: no cover - runs in the child process
    root = logging.getLogger()
    root.handlers[:] = [QueueHandler(log_queue)]
    root.setLevel(log_level)
    logging.getLogger("pdfminer").setLevel(logging.WARNING)
    # Import the heavy PDF stack now so the first job starts immediately.
    import pdf_data_converter.services.conversion  # noqa: F401

    token = CancellationToken(cancel_flag)
    while True:
        try:
            item = jobs.get()
        except (EOFError, KeyboardInterrupt):
            break
        if item is _SHUTDOWN:
            break
        task_id, job, args = item

        def send(event: TaskEvent, task_id: int = task_id) -> None:
            events.put((task_id, event))

        send(run_job(job, args, TaskContext(send, token)))


class TaskRunner:
    """Runs one job at a time in a persistent, lazily started worker process."""

    def __init__(self) -> None:
        self._mp = multiprocessing.get_context("spawn")
        self._jobs: multiprocessing.Queue[Any] = self._mp.Queue()
        self._events: multiprocessing.Queue[Any] = self._mp.Queue()
        self._log_queue: multiprocessing.Queue[Any] = self._mp.Queue()
        self._cancel_flag = self._mp.Event()
        self._process: BaseProcess | None = None
        self._listener: QueueListener | None = None
        self._task_id = 0
        self._busy = False
        self._cancel_requested_at: float | None = None
        self.name = ""

    # ------------------------------------------------------------------ lifecycle
    def warm_up(self) -> None:
        """Start the worker ahead of time so the first job does not wait for it."""
        self._ensure_worker()

    def _ensure_worker(self) -> None:
        if self._process is not None and self._process.is_alive():
            return
        if self._listener is None:
            self._listener = QueueListener(
                self._log_queue, *logging.getLogger().handlers, respect_handler_level=True
            )
            self._listener.start()
        self._process = self._mp.Process(
            target=_worker_main,
            args=(
                self._jobs,
                self._events,
                self._cancel_flag,
                self._log_queue,
                logging.getLogger().getEffectiveLevel(),
            ),
            name="pdc-worker",
            daemon=True,
        )
        self._process.start()
        logger.info("Started worker process (pid %s)", self._process.pid)

    def shutdown(self, timeout: float = 3.0) -> None:
        """Stop the worker, cancelling a running job so temp files get cleaned up."""
        if self._busy:
            self._cancel_flag.set()
        process = self._process
        if process is not None and process.is_alive():
            self._jobs.put(_SHUTDOWN)
            process.join(timeout)
            if process.is_alive():
                logger.warning("Worker did not exit in time; terminating it")
                process.terminate()
                process.join(1.0)
        self._process = None
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    # ------------------------------------------------------------------ jobs
    @property
    def busy(self) -> bool:
        """True from :meth:`start` until the terminal event has been polled."""
        return self._busy

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_requested_at is not None

    def start(self, name: str, job: Job, *args: Any) -> None:
        if self._busy:
            raise RuntimeError(f"Task {self.name!r} is still running")
        self._ensure_worker()
        self._cancel_flag.clear()
        self._cancel_requested_at = None
        self._task_id += 1
        self._busy = True
        self.name = name
        self._jobs.put((self._task_id, job, args))

    def cancel(self) -> None:
        if self._busy and self._cancel_requested_at is None:
            self._cancel_flag.set()
            self._cancel_requested_at = time.monotonic()

    def poll(self, limit: int = 500) -> list[TaskEvent]:
        """Drain pending events. Must be called from the GUI thread."""
        events: list[TaskEvent] = []
        while len(events) < limit:
            try:
                task_id, event = self._events.get_nowait()
            except queue.Empty:
                break
            if task_id != self._task_id:
                continue  # left over from a task that was force-stopped
            events.append(event)
            if isinstance(event, TERMINAL_EVENTS):
                self._busy = False
        if self._busy:
            events.extend(self._check_worker())
        return events

    def _check_worker(self) -> list[TaskEvent]:
        process = self._process
        if process is None or not process.is_alive():
            logger.error(
                "Worker process stopped unexpectedly (exit code %s)",
                process.exitcode if process else None,
            )
            self._busy = False
            self._process = None
            return [TaskFailed(unexpected_error())]
        requested = self._cancel_requested_at
        if requested is not None and time.monotonic() - requested > HARD_CANCEL_SECONDS:
            logger.warning(
                "Worker ignored cancellation for %.0fs; terminating", HARD_CANCEL_SECONDS
            )
            process.terminate()
            process.join(2.0)
            self._process = None
            self._busy = False
            return [TaskCancelled(forced=True)]
        return []
