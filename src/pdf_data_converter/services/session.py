"""GUI-independent state of the document queue (batch mode)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path

from pdf_data_converter.core.errors import ConverterError
from pdf_data_converter.core.models import AnalysisResult, ExtractedTable
from pdf_data_converter.exporters.base import ExportResult
from pdf_data_converter.utils.validation import is_pdf_path, safe_base_name


class DocumentStatus(StrEnum):
    PENDING = "Waiting"
    ANALYZING = "Analyzing…"
    READY = "Ready"
    NO_TABLES = "No tables"
    FAILED = "Error"
    EXPORTING = "Exporting…"
    EXPORTED = "Exported"


@dataclass(eq=False, slots=True)
class DocumentEntry:
    entry_id: int
    path: Path
    output_name: str
    status: DocumentStatus = DocumentStatus.PENDING
    analysis: AnalysisResult | None = None
    error: ConverterError | None = None
    selected_table_ids: set[int] = field(default_factory=set)
    last_export: ExportResult | None = None

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def selected_tables(self) -> tuple[ExtractedTable, ...]:
        if self.analysis is None:
            return ()
        return tuple(t for t in self.analysis.tables if t.table_id in self.selected_table_ids)

    @property
    def can_export(self) -> bool:
        return bool(self.selected_tables) and self.status not in (
            DocumentStatus.ANALYZING,
            DocumentStatus.EXPORTING,
        )

    @property
    def status_text(self) -> str:
        if self.status in (DocumentStatus.READY, DocumentStatus.EXPORTED) and self.analysis:
            count = len(self.analysis.tables)
            return f"{self.status.value} · {count} table{'s' if count != 1 else ''}"
        return self.status.value

    def mark_analyzing(self) -> None:
        self.status, self.error = DocumentStatus.ANALYZING, None

    def apply_analysis(self, result: AnalysisResult) -> None:
        self.analysis, self.error = result, None
        self.selected_table_ids = {t.table_id for t in result.tables}
        self.status = DocumentStatus.READY if result.tables else DocumentStatus.NO_TABLES

    def apply_failure(self, error: ConverterError) -> None:
        self.analysis, self.error = None, error
        self.selected_table_ids.clear()
        self.status = DocumentStatus.FAILED

    def apply_export(self, result: ExportResult) -> None:
        self.last_export = result
        self.status = DocumentStatus.EXPORTED

    def restore_idle_status(self) -> None:
        """Return to a resting state after a cancelled operation."""
        if self.analysis is not None:
            self.status = DocumentStatus.READY if self.analysis.tables else DocumentStatus.NO_TABLES
        elif self.error is not None:
            self.status = DocumentStatus.FAILED
        else:
            self.status = DocumentStatus.PENDING

    def replace_tables(
        self, tables: tuple[ExtractedTable, ...], id_map: dict[int, tuple[int, ...]]
    ) -> None:
        """Swap in re-grouped tables (manual split/join), keeping the selection."""
        if self.analysis is None:
            return
        self.analysis = replace(self.analysis, tables=tables)
        self.selected_table_ids = {
            new for old in self.selected_table_ids for new in id_map.get(old, ())
        }

    def set_table_selected(self, table_id: int, selected: bool) -> None:
        if selected:
            self.selected_table_ids.add(table_id)
        else:
            self.selected_table_ids.discard(table_id)


@dataclass(frozen=True, slots=True)
class AddResult:
    added: tuple[DocumentEntry, ...]
    skipped: tuple[tuple[Path, str], ...]


class DocumentQueue:
    def __init__(self) -> None:
        self._entries: list[DocumentEntry] = []
        self._next_id = 1
        self.current_id: int | None = None

    @property
    def entries(self) -> tuple[DocumentEntry, ...]:
        return tuple(self._entries)

    @property
    def current(self) -> DocumentEntry | None:
        return self.get(self.current_id) if self.current_id is not None else None

    def get(self, entry_id: int) -> DocumentEntry | None:
        return next((e for e in self._entries if e.entry_id == entry_id), None)

    def add(self, paths: Iterable[Path]) -> AddResult:
        """Add PDFs, skipping non-PDFs, missing files and duplicates."""
        known = {self._key(e.path) for e in self._entries}
        added: list[DocumentEntry] = []
        skipped: list[tuple[Path, str]] = []
        for raw in paths:
            path = Path(raw).absolute()  # relative CLI paths must not leak into the UI
            if not is_pdf_path(path):
                skipped.append((path, "not a PDF file"))
            elif not path.is_file():
                skipped.append((path, "file not found"))
            elif self._key(path) in known:
                skipped.append((path, "already in the list"))
            else:
                entry = DocumentEntry(self._next_id, path, safe_base_name(path.stem))
                self._next_id += 1
                known.add(self._key(path))
                self._entries.append(entry)
                added.append(entry)
        if added and self.current_id is None:
            self.current_id = added[0].entry_id
        return AddResult(tuple(added), tuple(skipped))

    def remove(self, entry_id: int) -> None:
        index = next((i for i, e in enumerate(self._entries) if e.entry_id == entry_id), None)
        if index is None:
            return
        del self._entries[index]
        if self.current_id == entry_id:
            neighbour = self._entries[min(index, len(self._entries) - 1)] if self._entries else None
            self.current_id = neighbour.entry_id if neighbour else None

    def clear(self) -> None:
        self._entries.clear()
        self.current_id = None

    def select(self, entry_id: int) -> None:
        if self.get(entry_id) is not None:
            self.current_id = entry_id

    def pending(self) -> list[DocumentEntry]:
        return [e for e in self._entries if e.status is DocumentStatus.PENDING]

    def exportable(self) -> list[DocumentEntry]:
        return [e for e in self._entries if e.can_export]

    @staticmethod
    def _key(path: Path) -> str:
        return str(path.resolve()).casefold()
