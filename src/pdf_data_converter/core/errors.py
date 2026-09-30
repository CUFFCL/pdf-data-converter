"""Exception hierarchy separating user-facing messages from technical detail.

Every error raised deliberately by the application derives from
:class:`ConverterError`. It carries a short title, a plain-language message and
optional hints that the GUI can show as-is; the technical cause is chained via
``raise ... from exc`` and only ever written to the log.
"""

from __future__ import annotations

from collections.abc import Sequence


class ConverterError(Exception):
    title: str = "Something went wrong"

    def __init__(
        self,
        message: str,
        *,
        hints: Sequence[str] = (),
        title: str | None = None,
    ) -> None:
        super().__init__(message)
        self.user_message = message
        self.hints = tuple(hints)
        if title is not None:
            self.title = title

    def __reduce__(self) -> tuple[object, ...]:
        # Errors travel from the worker process to the GUI; keep hints and title.
        return (_rebuild, (type(self), self.user_message, self.hints, self.title))


class InvalidInputError(ConverterError):
    title = "Invalid input"


class PdfReadError(ConverterError):
    title = "Could not read this PDF"

    DEFAULT_HINTS = (
        "The PDF is damaged or incomplete.",
        "The file is password protected.",
        "The file is not really a PDF.",
    )


class EncryptedPdfError(PdfReadError):
    title = "Password-protected PDF"


class ExportError(ConverterError):
    title = "Export failed"


class OperationCancelled(BaseException):
    """Raised inside workers when the user cancels. Not an error condition.

    Derives from :class:`BaseException` (like :class:`asyncio.CancelledError`)
    so that ``except Exception`` error boundaries can never swallow a cancel.
    """


def _rebuild(
    cls: type[ConverterError], message: str, hints: tuple[str, ...], title: str
) -> ConverterError:
    return cls(message, hints=hints, title=title)


def unexpected_error() -> ConverterError:
    """Generic wrapper for bugs/unforeseen failures; details belong in the log."""
    return ConverterError(
        "An unexpected problem occurred.",
        hints=("Technical details were written to the application log.",),
    )
