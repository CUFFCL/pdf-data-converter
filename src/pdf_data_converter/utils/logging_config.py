"""Application logging setup.

Logs contain timestamps, levels, module names and messages about *what the
application did* (file names, counts, timings, errors). Extracted document
content is never logged.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "pdf_data_converter.log"
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_MAX_BYTES = 1_000_000
_BACKUP_COUNT = 3


def configure_logging(directory: Path, level: int = logging.INFO) -> Path | None:
    """Configure file (and, when available, console) logging.

    Returns the log file path, or ``None`` if the log directory is not
    writable (the app still runs, logging to stderr only).
    """
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    formatter = logging.Formatter(LOG_FORMAT)
    for noisy in ("pdfminer", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if sys.stderr is not None:  # None in windowed (pythonw / PyInstaller) builds
        console = logging.StreamHandler()
        console.setLevel(logging.WARNING)
        console.setFormatter(formatter)
        root.addHandler(console)

    log_file = directory / LOG_FILE_NAME
    try:
        directory.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_file, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
        )
    except OSError:
        logging.getLogger(__name__).warning("File logging disabled: %s not writable", directory)
        return None
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    return log_file
