"""Filesystem helpers: app directories, collision-free names, atomic finalize."""

from __future__ import annotations

import itertools
import logging
import os
import shutil
import tempfile
from pathlib import Path

import platformdirs

logger = logging.getLogger(__name__)

APP_NAME = "PDFDataConverter"
HOME_OVERRIDE_ENV = "PDF_DATA_CONVERTER_HOME"
"""If set, config and logs live under this directory (portable/dev/test use)."""

_MAX_FINALIZE_ATTEMPTS = 1000


def _override_root() -> Path | None:
    value = os.environ.get(HOME_OVERRIDE_ENV)
    return Path(value) if value else None


def config_dir() -> Path:
    root = _override_root()
    if root is not None:
        return root / "config"
    return platformdirs.user_config_path(APP_NAME, appauthor=False, roaming=True)


def log_dir() -> Path:
    root = _override_root()
    if root is not None:
        return root / "logs"
    return platformdirs.user_log_path(APP_NAME, appauthor=False)


def unique_path(path: Path, *, is_dir: bool = False) -> Path:
    """Return ``path`` if unused, else ``name (1).ext``, ``name (2).ext``, …"""
    if not path.exists():
        return path
    stem, suffix = (path.name, "") if is_dir else (path.stem, path.suffix)
    for counter in itertools.count(1):
        candidate = path.with_name(f"{stem} ({counter}){suffix}")
        if not candidate.exists():
            return candidate
    raise AssertionError("unreachable")  # pragma: no cover


def temp_file_for(target: Path) -> Path:
    """Create an empty hidden temp file next to ``target`` (same filesystem)."""
    handle, name = tempfile.mkstemp(prefix=f".{target.stem}.", suffix=".partial", dir=target.parent)
    os.close(handle)
    return Path(name)


def temp_dir_for(target: Path) -> Path:
    """Create a hidden temp directory next to ``target`` (same filesystem)."""
    return Path(tempfile.mkdtemp(prefix=f".{target.name}.", suffix=".partial", dir=target.parent))


def _move_exclusive(source: Path, destination: Path) -> None:
    """Move without ever replacing an existing destination."""
    if source.is_dir():
        if destination.exists():
            raise FileExistsError(destination)
        source.rename(destination)  # never replaces an existing directory on Windows
        return
    try:
        os.link(source, destination)  # atomic, fails if destination exists
    except FileExistsError:
        raise
    except OSError:  # hard links unsupported on this filesystem
        if destination.exists():
            raise FileExistsError(destination) from None
        source.rename(destination)
        return
    source.unlink()


def finalize_no_overwrite(temp: Path, target: Path) -> Path:
    """Publish a finished temp file/dir as ``target`` or the next free variant.

    Returns the final path. Existing files are never overwritten.
    """
    is_dir = temp.is_dir()
    for _ in range(_MAX_FINALIZE_ATTEMPTS):
        final = unique_path(target, is_dir=is_dir)
        try:
            _move_exclusive(temp, final)
        except FileExistsError:
            continue
        return final
    raise FileExistsError(f"Could not find a free name for {target.name}")


def remove_path(path: Path) -> None:
    """Delete a temp file/dir; failures are logged, never raised."""
    try:
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    except OSError:
        logger.warning("Could not remove temporary path %s", path, exc_info=True)
