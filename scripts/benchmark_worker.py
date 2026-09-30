"""Benchmark: background *process* (current design) vs a background *thread*.

Runs the real GUI with an isolated profile, analyzes the same PDFs once with
the production ``TaskRunner`` (worker process) and once with a thread-based
runner exposing the identical API, and reports wall-clock time plus the
longest stall of the Tk event loop (a responsiveness measure).

It documents why analysis and export run in a separate process; it does
not change application behaviour.

Usage: python scripts/benchmark_worker.py [--pages 60] [--repeat 2]
"""

from __future__ import annotations

import argparse
import os
import queue
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]


class ThreadTaskRunner:
    """Same public API as services.tasks.TaskRunner, but runs jobs in a thread."""

    def __init__(self) -> None:
        from pdf_data_converter.core.progress import CancellationToken

        self._events: queue.Queue[Any] = queue.Queue()
        self._flag = threading.Event()
        self._token = CancellationToken(self._flag)
        self._busy = False
        self.name = ""

    busy = property(lambda self: self._busy)
    cancel_requested = property(lambda self: self._flag.is_set())

    def warm_up(self) -> None:
        """Threads need no warm-up."""

    def shutdown(self, timeout: float = 3.0) -> None:
        self._flag.set()

    def cancel(self) -> None:
        self._flag.set()

    def start(self, name: str, job: Any, *args: Any) -> None:
        from pdf_data_converter.services.tasks import TaskContext, run_job

        self._busy, self.name = True, name
        self._flag.clear()
        context = TaskContext(self._events.put, self._token)
        thread = threading.Thread(
            target=lambda: self._events.put(run_job(job, args, context)), daemon=True
        )
        thread.start()

    def poll(self, limit: int = 500) -> list[Any]:
        from pdf_data_converter.services.tasks import TERMINAL_EVENTS

        events = []
        while len(events) < limit:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break
            events.append(event)
            if isinstance(event, TERMINAL_EVENTS):
                self._busy = False
        return events


def measure(runner_factory: Any, pdfs: list[Path], workdir: Path) -> tuple[float, float]:
    import pdf_data_converter.gui.controller as controller_module
    from pdf_data_converter.gui.main_window import MainWindow
    from pdf_data_converter.services.settings import AppSettings, SettingsStore

    original = controller_module.TaskRunner
    controller_module.TaskRunner = runner_factory  # type: ignore[misc]
    try:
        window = MainWindow(SettingsStore(workdir / "settings.json"), AppSettings())
    finally:
        controller_module.TaskRunner = original  # type: ignore[misc]
    state: dict[str, Any] = {"gaps": []}

    def begin() -> None:
        state["start"] = state["last"] = time.perf_counter()
        window.controller.add_files(pdfs)
        window.after(20, check)

    def check() -> None:
        now = time.perf_counter()
        state["gaps"].append(now - state["last"])
        state["last"] = now
        if window.controller.runner.busy:
            window.after(20, check)
        else:
            state["elapsed"] = now - state["start"]
            window.quit()

    window.after(2500, begin)  # let the worker process warm up, as a user would
    window.mainloop()
    window.controller.shutdown()
    window.destroy()
    return state["elapsed"], max(state["gaps"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=60)
    parser.add_argument("--repeat", type=int, default=2)
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="pdc-bench-"))
    os.environ["PDF_DATA_CONVERTER_HOME"] = str(workdir / "home")

    from tests import pdf_factory

    from pdf_data_converter.core.analyzer import PdfAnalyzer
    from pdf_data_converter.services.tasks import TaskRunner

    scenarios = {
        f"{args.pages}-page PDF, {args.pages} tables": [
            pdf_factory.long_pdf(workdir / "long.pdf", pages=args.pages)
        ],
        "3 small PDFs (batch)": [
            pdf_factory.statement_pdf(workdir / "a.pdf"),
            pdf_factory.multi_table_pdf(workdir / "b.pdf"),
            pdf_factory.invoice_pdf(workdir / "c.pdf"),
        ],
    }
    print(f"{'scenario':32} {'runner':8} {'direct':>8} {'in app':>8} {'max UI stall':>13}")
    for label, pdfs in scenarios.items():
        started = time.perf_counter()
        for pdf in pdfs:
            PdfAnalyzer().analyze(pdf)
        direct = time.perf_counter() - started
        for runner_name, factory in (("process", TaskRunner), ("thread", ThreadTaskRunner)):
            runs = [measure(factory, pdfs, workdir) for _ in range(args.repeat)]
            elapsed = statistics.median(r[0] for r in runs)
            stall = max(r[1] for r in runs)
            timings = f"{direct:7.2f}s {elapsed:7.2f}s {stall * 1000:10.0f} ms"
            print(f"{label:32} {runner_name:8} {timings}", flush=True)


if __name__ == "__main__":
    main()
