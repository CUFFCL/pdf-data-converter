"""Input validation with user-facing error messages."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from pdf_data_converter.core.errors import InvalidInputError, PdfReadError

PDF_SUFFIX = ".pdf"
MAX_BASE_NAME_LENGTH = 120
_HEADER_SCAN_BYTES = 1024
_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_KNOWN_EXTENSIONS = (".xlsx", ".csv")


def is_pdf_path(path: Path) -> bool:
    return path.suffix.lower() == PDF_SUFFIX


def validate_pdf_path(path: Path) -> Path:
    """Check that ``path`` is an existing, readable file that starts like a PDF.

    Deeper problems (corruption, encryption) are detected when the PDF is
    parsed; this is the cheap first line of defence.
    """
    path = Path(path)
    if not path.exists():
        raise InvalidInputError(f"“{path.name}” could not be found.", title="File not found")
    if not path.is_file():
        raise InvalidInputError(f"“{path.name}” is not a file.")
    if not is_pdf_path(path):
        raise InvalidInputError(
            f"“{path.name}” is not a PDF file.", hints=("Only .pdf files are supported.",)
        )
    try:
        with path.open("rb") as handle:
            head = handle.read(_HEADER_SCAN_BYTES)
    except OSError as exc:
        raise InvalidInputError(
            f"“{path.name}” could not be opened.",
            hints=(
                "It may be open in another program.",
                "You may not have permission to read it.",
            ),
        ) from exc
    if not head:
        raise PdfReadError(f"“{path.name}” is empty.")
    if b"%PDF-" not in head:
        raise PdfReadError(
            f"“{path.name}” does not contain PDF data.",
            hints=("The file may have been renamed from another format.",),
        )
    return path


def validate_output_dir(directory: Path) -> Path:
    """Check that ``directory`` exists and that we can create files in it."""
    directory = Path(directory)
    if not directory.exists():
        raise InvalidInputError("The output folder does not exist.", hints=(str(directory),))
    if not directory.is_dir():
        raise InvalidInputError("The selected output location is not a folder.")
    try:
        with tempfile.TemporaryFile(dir=directory):
            pass
    except OSError as exc:
        raise InvalidInputError(
            "Files cannot be saved in the selected output folder.",
            hints=("You may not have permission to write there.", "Choose another folder."),
        ) from exc
    return directory


def validate_base_name(name: str) -> str:
    """Validate a user-typed output name (without extension) and return it cleaned.

    Windows naming rules are enforced on every platform so that exports stay
    portable.
    """
    cleaned = name.strip()
    for extension in _KNOWN_EXTENSIONS:
        if cleaned.lower().endswith(extension):
            cleaned = cleaned[: -len(extension)].rstrip()
    if not cleaned:
        raise InvalidInputError("Please enter a name for the output file.")
    if _INVALID_NAME_CHARS.search(cleaned):
        raise InvalidInputError(
            "The output name contains characters that are not allowed.",
            hints=('Avoid these characters: < > : " / \\ | ? *',),
        )
    if cleaned.endswith("."):
        raise InvalidInputError("The output name cannot end with a period.")
    if cleaned.split(".")[0].upper() in _RESERVED_NAMES:
        raise InvalidInputError(f"“{cleaned}” is a reserved name on Windows.")
    if len(cleaned) > MAX_BASE_NAME_LENGTH:
        raise InvalidInputError(
            f"The output name is too long (maximum {MAX_BASE_NAME_LENGTH} characters)."
        )
    return cleaned


def safe_base_name(text: str, fallback: str = "export") -> str:
    """Derive a valid output name from arbitrary text (e.g. a PDF file stem)."""
    cleaned = _INVALID_NAME_CHARS.sub("_", text).strip().rstrip(". ")
    if cleaned.split(".")[0].upper() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    cleaned = cleaned[:MAX_BASE_NAME_LENGTH].rstrip(". ")
    return cleaned or fallback
