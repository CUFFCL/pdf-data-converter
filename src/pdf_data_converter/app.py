"""Application entry point: logging, settings, and the main window."""

from __future__ import annotations

import argparse
import logging
import multiprocessing
import platform
import sys
from collections.abc import Sequence
from pathlib import Path

from pdf_data_converter import APP_TITLE, __version__
from pdf_data_converter.services.settings import SettingsStore
from pdf_data_converter.utils.logging_config import configure_logging
from pdf_data_converter.utils.paths import log_dir

logger = logging.getLogger(__name__)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="pdf-data-converter", description=APP_TITLE)
    parser.add_argument("files", nargs="*", type=Path, help="PDF files to open on start-up")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    multiprocessing.freeze_support()  # required for the worker process in PyInstaller builds
    args = _parse_args(argv)
    log_file = configure_logging(log_dir())
    logger.info(
        "Starting %s %s (Python %s, %s); log: %s",
        APP_TITLE,
        __version__,
        platform.python_version(),
        platform.platform(),
        log_file,
    )
    sys.excepthook = _log_uncaught

    from pdf_data_converter.gui.main_window import MainWindow  # Tk only when the GUI runs

    store = SettingsStore()
    window = MainWindow(store, store.load())
    if args.files:
        window.after(300, lambda: window.controller.add_files(args.files))
    window.mainloop()
    logger.info("Exiting")
    return 0


def _log_uncaught(exc_type: type[BaseException], exc: BaseException, tb: object) -> None:
    logger.critical("Uncaught exception", exc_info=(exc_type, exc, tb))  # type: ignore[arg-type]


if __name__ == "__main__":
    raise SystemExit(main())
