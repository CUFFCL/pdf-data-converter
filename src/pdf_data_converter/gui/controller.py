"""Mediates between the widgets and the services layer.

Button callbacks land here and are translated into service calls; business
logic lives in :mod:`pdf_data_converter.services` and
:mod:`pdf_data_converter.core`. All background work goes through
:class:`TaskRunner`, whose events are drained on the Tk thread in :meth:`poll`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from pdf_data_converter.core.continuation import can_join, join_tables, split_table
from pdf_data_converter.core.errors import ConverterError, InvalidInputError
from pdf_data_converter.core.models import ExtractedTable
from pdf_data_converter.exporters.base import CsvDelimiter, ExportFormat, ExportRequest
from pdf_data_converter.gui import theme
from pdf_data_converter.gui.document_panel import details_text, pages_text
from pdf_data_converter.gui.export_panel import ExportPanelState
from pdf_data_converter.gui.formatting import plural
from pdf_data_converter.services.conversion import (
    AnalysisOutcome,
    ExportOutcome,
    analyze_job,
    build_export_request,
    export_job,
    output_dir_for,
    planned_output_path,
)
from pdf_data_converter.services.session import DocumentEntry, DocumentQueue, DocumentStatus
from pdf_data_converter.services.settings import AppSettings, SettingsStore
from pdf_data_converter.services.tasks import (
    Job,
    TaskCancelled,
    TaskFailed,
    TaskItemDone,
    TaskProgress,
    TaskRunner,
    TaskSucceeded,
)
from pdf_data_converter.utils.paths import log_dir
from pdf_data_converter.utils.system import open_path
from pdf_data_converter.utils.validation import validate_base_name, validate_output_dir

if TYPE_CHECKING:
    from pdf_data_converter.gui.main_window import MainWindow

logger = logging.getLogger(__name__)

POLL_INTERVAL_MS = 40
ANALYZE, EXPORT = "analyze", "export"


def _cancel_note(kind: str | None, *, forced: bool) -> str:
    """Status detail after a cancel; honest about force-stopped exports."""
    if kind != EXPORT:
        return ""
    if forced:
        return "The worker had to be force-stopped; a hidden .partial file may remain."
    return "No partial files were left behind."


class AppController:
    def __init__(self, view: MainWindow, store: SettingsStore, settings: AppSettings) -> None:
        self.view = view
        self.store = store
        self.settings = settings
        self.queue = DocumentQueue()
        self.runner = TaskRunner()
        self._preview_ids: dict[int, int] = {}
        self._task_kind: str | None = None
        self._task_started = 0.0
        self._batch_errors: list[tuple[str, ConverterError]] = []
        self._batch_entries: list[DocumentEntry] = []

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.runner.warm_up()
        self.refresh()
        self.view.after(POLL_INTERVAL_MS, self.poll)

    def shutdown(self) -> None:
        self.runner.shutdown()
        self.store.save(replace(self.settings, window_geometry=self.view.saved_geometry()))

    # ------------------------------------------------------------------ documents
    def browse(self) -> None:
        paths = self.view.ask_open_pdfs()
        if paths:
            self.add_files(paths)

    def add_files(self, paths: Sequence[Path]) -> None:
        result = self.queue.add(paths)
        if result.added:
            self.queue.select(result.added[0].entry_id)
        if result.skipped:
            reasons = "; ".join(f"{p.name}: {why}" for p, why in result.skipped[:3])
            more = f" (+{len(result.skipped) - 3} more)" if len(result.skipped) > 3 else ""
            self.view.status.show_message(
                f"Skipped {plural(len(result.skipped), 'file')}",
                reasons + more,
                color=theme.WARNING,
            )
        elif result.added:
            self.view.status.show_message(f"Added {plural(len(result.added), 'PDF')}")
        self.refresh()
        if result.added and self.settings.analyze_on_add and not self.runner.busy:
            self.analyze()

    def select(self, entry_id: int) -> None:
        self.queue.select(entry_id)
        self.refresh()

    def remove(self, entry_id: int) -> None:
        if self.runner.busy:
            return
        self.queue.remove(entry_id)
        self._preview_ids.pop(entry_id, None)
        self.refresh()

    def clear(self) -> None:
        if self.runner.busy:
            return
        self.queue.clear()
        self._preview_ids.clear()
        self.view.status.show_message("Ready", progress=0)
        self.refresh()

    # ------------------------------------------------------------------ tables
    def toggle_table(self, table_id: int, selected: bool) -> None:
        if (entry := self.queue.current) is not None:
            entry.set_table_selected(table_id, selected)
            self._refresh_export(entry)

    def select_all_tables(self, selected: bool) -> None:
        entry = self.queue.current
        if entry is None or entry.analysis is None:
            return
        for table in entry.analysis.tables:
            entry.set_table_selected(table.table_id, selected)
        self.refresh()

    # ------------------------------------------------------------------ manual grouping
    def split_previewed_table(self) -> None:
        entry = self.queue.current
        table = self._preview_table(entry)
        if self.runner.busy or entry is None or entry.analysis is None or table is None:
            return
        if not table.is_joined:
            return
        tables, id_map = split_table(entry.analysis.tables, table.table_id)
        entry.replace_tables(tables, id_map)
        self._preview_ids[entry.entry_id] = id_map[table.table_id][0]
        self.view.status.show_message(
            f"Split into {table.part_count} tables", "Use Join ↑ to combine them again."
        )
        self.refresh()

    def join_previewed_with_previous(self) -> None:
        entry = self.queue.current
        table = self._preview_table(entry)
        previous = self._previous_table(entry, table)
        if self.runner.busy or entry is None or entry.analysis is None:
            return
        if table is None or previous is None or not can_join(previous, table):
            return
        tables, id_map = join_tables(entry.analysis.tables, previous.table_id, table.table_id)
        entry.replace_tables(tables, id_map)
        self._preview_ids[entry.entry_id] = id_map[previous.table_id][0]
        self.view.status.show_message("Tables joined", "Use Split to separate them again.")
        self.refresh()

    @staticmethod
    def _previous_table(
        entry: DocumentEntry | None, table: ExtractedTable | None
    ) -> ExtractedTable | None:
        if entry is None or entry.analysis is None or table is None:
            return None
        tables = entry.analysis.tables
        index = next((i for i, t in enumerate(tables) if t.table_id == table.table_id), 0)
        return tables[index - 1] if index > 0 else None

    def preview_table(self, table_id: int) -> None:
        if (entry := self.queue.current) is not None:
            self._preview_ids[entry.entry_id] = table_id
            self._refresh_tables(entry)

    # ------------------------------------------------------------------ export options
    def set_format(self, export_format: ExportFormat) -> None:
        self._update_settings(replace(self.settings, export_format=export_format))

    def set_delimiter(self, delimiter: CsvDelimiter) -> None:
        self._update_settings(replace(self.settings, csv_delimiter=delimiter))

    def set_output_name(self, name: str) -> None:
        if (entry := self.queue.current) is not None:
            entry.output_name = name
            text, ok = self._planned_text(entry)
            self.view.export_panel.update_planned(text, ok)

    def choose_output_folder(self) -> None:
        current = self.queue.current
        initial = output_dir_for(current, self.settings) if current else None
        if (folder := self.view.ask_directory(initial)) is not None:
            self._update_settings(replace(self.settings, output_dir=str(folder)))

    def reset_output_folder(self) -> None:
        self._update_settings(replace(self.settings, output_dir=None))

    def apply_settings(self, updated: AppSettings) -> None:
        merge_changed = updated.join_continued_tables != self.settings.join_continued_tables
        self._update_settings(updated)
        self.view.apply_theme(updated.theme)
        if merge_changed and any(e.analysis for e in self.queue.entries):
            for entry in self.queue.entries:
                if entry.analysis is not None:
                    entry.status = DocumentStatus.PENDING
            self.view.status.show_message(
                "Settings saved", "Click Analyze to re-analyze with the new table-merging setting."
            )
            self.refresh()

    def _update_settings(self, updated: AppSettings) -> None:
        self.settings = updated
        self.store.save(updated)
        self.refresh()

    # ------------------------------------------------------------------ jobs
    def analyze(self) -> None:
        if self.runner.busy:
            return
        targets = self.queue.pending()
        if not targets and (current := self.queue.current) is not None:
            targets = [current]
        if not targets:
            return
        for entry in targets:
            entry.mark_analyzing()
        self._batch_entries = list(targets)
        jobs = [(entry.entry_id, entry.path) for entry in targets]
        options = self.settings.analysis_options()
        self._start(ANALYZE, analyze_job, jobs, options)

    def convert(self) -> None:
        if (entry := self.queue.current) is not None and entry.can_export:
            self._export([entry])

    def convert_all(self) -> None:
        self._export(self.queue.exportable())

    def _export(self, entries: Sequence[DocumentEntry]) -> None:
        if self.runner.busy or not entries:
            return
        try:
            requests = [(e.entry_id, self._validated_request(e)) for e in entries]
        except ConverterError as error:
            self.view.show_error(error)
            return
        for entry in entries:
            entry.status = DocumentStatus.EXPORTING
        self._batch_entries = list(entries)
        self._start(EXPORT, export_job, requests)

    def _validated_request(self, entry: DocumentEntry) -> ExportRequest:
        """Fail fast on the GUI thread for problems the user can fix immediately."""
        request = build_export_request(entry, self.settings, self.settings.export_format)
        try:
            validate_base_name(request.base_name)
            validate_output_dir(request.output_dir)
        except InvalidInputError as error:
            raise InvalidInputError(
                f"{entry.name}: {error.user_message}", hints=error.hints, title=error.title
            ) from error
        return request

    def cancel(self) -> None:
        if self.runner.busy:
            self.runner.cancel()
            self.view.status.set_cancel_enabled(False)
            self.view.status.show_message("Cancelling…", "Finishing the current step safely.")

    def _start(self, kind: str, job: Job, *args: object) -> None:
        self._task_kind = kind
        self._task_started = time.perf_counter()
        self._batch_errors = []
        self.runner.start(kind, job, *args)
        self.view.status.set_busy(True)
        self.view.status.show_message("Analyzing…" if kind == ANALYZE else "Exporting…")
        self.refresh()

    # ------------------------------------------------------------------ event loop
    def poll(self) -> None:
        latest_progress = None
        for event in self.runner.poll():
            if isinstance(event, TaskProgress):
                latest_progress = event.update
            elif isinstance(event, TaskItemDone):
                self._apply_outcome(event.payload)
            elif isinstance(event, TaskSucceeded):
                self._finish(cancelled=False)
            elif isinstance(event, TaskFailed):
                self._finish(cancelled=False)
                self.view.show_error(event.error)
            elif isinstance(event, TaskCancelled):
                self._finish(cancelled=True, forced=event.forced)
        if latest_progress is not None and self.runner.busy and not self.runner.cancel_requested:
            self.view.status.show_progress(latest_progress)
        self.view.after(POLL_INTERVAL_MS, self.poll)

    def _apply_outcome(self, payload: object) -> None:
        if isinstance(payload, AnalysisOutcome):
            entry = self.queue.get(payload.entry_id)
            if entry is None:
                return
            if payload.result is not None:
                entry.apply_analysis(payload.result)
                if payload.result.tables:
                    self._preview_ids[entry.entry_id] = payload.result.tables[0].table_id
            elif payload.error is not None:
                entry.apply_failure(payload.error)
                self._batch_errors.append((entry.name, payload.error))
        elif isinstance(payload, ExportOutcome):
            entry = self.queue.get(payload.entry_id)
            if entry is None:
                return
            if payload.result is not None:
                entry.apply_export(payload.result)
            elif payload.error is not None:
                entry.restore_idle_status()
                self._batch_errors.append((entry.name, payload.error))
        self.refresh()

    def _finish(self, *, cancelled: bool, forced: bool = False) -> None:
        kind, self._task_kind = self._task_kind, None
        for entry in self.queue.entries:
            if entry.status in (DocumentStatus.ANALYZING, DocumentStatus.EXPORTING):
                entry.restore_idle_status()
        self.view.status.set_busy(False)
        elapsed = time.perf_counter() - self._task_started
        if cancelled:
            what = "Analysis" if kind == ANALYZE else "Export"
            note = _cancel_note(kind, forced=forced)
            self.view.status.show_message(
                f"{what} cancelled", note, color=theme.WARNING, progress=0
            )
        elif kind == ANALYZE:
            self._report_analysis(self._batch_entries, elapsed)
        else:
            self._report_export(elapsed)
        self._report_batch_errors()
        self.refresh()
        if not cancelled and self.settings.analyze_on_add and self.queue.pending():
            self.analyze()  # PDFs added while a job was running

    def _report_analysis(self, analyzed: Sequence[DocumentEntry], elapsed: float) -> None:
        results = [e.analysis for e in analyzed if e.analysis is not None]
        if not results:
            if self._batch_errors:
                self.view.status.show_message("Analysis failed", color=theme.DANGER, progress=0)
            return
        tables = sum(len(r.tables) for r in results)
        rows = sum(r.total_rows for r in results)
        if len(results) == 1 and results[0].likely_scanned:
            message, color = "Scanned or image-based PDF", theme.WARNING
        elif tables:
            message, color = f"{plural(tables, 'table')} found", theme.SUCCESS
        else:
            message, color = "No structured tables found", theme.WARNING
        scope = f"{plural(len(results), 'PDF')} · " if len(results) > 1 else ""
        detail = f"{scope}{plural(rows, 'row')} · analyzed in {elapsed:.1f} s"
        self.view.status.show_message(message, detail, color=color, progress=1)

    def _report_export(self, elapsed: float) -> None:
        done = [
            e for e in self._batch_entries if e.last_export and e.status is DocumentStatus.EXPORTED
        ]
        if not done:
            self.view.status.show_message("Export failed", color=theme.DANGER, progress=0)
            return
        if len(done) == 1 and done[0].last_export is not None:
            result = done[0].last_export
            detail = (
                f"{result.output_path.name} · {plural(result.table_count, 'table')}, "
                f"{plural(result.row_count, 'row')} · {elapsed:.1f} s"
            )
        else:
            detail = f"{plural(len(done), 'PDF')} converted in {elapsed:.1f} s"
        self.view.status.show_message("Export complete", detail, color=theme.SUCCESS, progress=1)
        if self.settings.open_after_export and len(done) == 1:
            self.open_output()

    def _report_batch_errors(self) -> None:
        errors, self._batch_errors = self._batch_errors, []
        if len(errors) == 1:
            self.view.show_error(errors[0][1])
        elif errors:
            lines = [f"{name}: {error.user_message}" for name, error in errors[:8]]
            self.view.show_error(
                ConverterError(
                    f"{plural(len(errors), 'document')} could not be processed.",
                    hints=lines,
                    title="Some documents failed",
                )
            )

    # ------------------------------------------------------------------ opening results
    def open_output(self) -> None:
        entry = self.queue.current
        if entry is not None and entry.last_export is not None:
            self._open(entry.last_export.output_path)

    def open_output_folder(self) -> None:
        entry = self.queue.current
        if entry is not None and entry.last_export is not None:
            self._open(entry.last_export.containing_folder)

    def open_log_folder(self) -> None:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        self._open(folder)

    def _open(self, path: Path) -> None:
        try:
            open_path(path)
        except OSError:
            logger.warning("Could not open %s", path, exc_info=True)
            self.view.show_error(
                ConverterError(
                    f"“{path.name}” could not be opened.",
                    hints=("It may have been moved or deleted.",),
                    title="Could not open",
                )
            )

    # ------------------------------------------------------------------ rendering
    def refresh(self) -> None:
        entry = self.queue.current
        locked = self.runner.busy
        self.view.drop_zone.set_compact(bool(self.queue.entries))
        self.view.file_queue.render(self.queue.entries, self.queue.current_id, locked=locked)
        self.view.summary.show(entry)
        self._refresh_tables(entry)
        self.view.pages_view.set_text(pages_text(entry))
        self.view.details_view.set_text(details_text(entry))
        self._refresh_export(entry)
        last = entry.last_export if entry else None
        self.view.status.set_open_enabled(
            not locked and last is not None and last.output_path.exists()
        )

    def _preview_table(self, entry: DocumentEntry | None) -> ExtractedTable | None:
        if entry is None or entry.analysis is None or not entry.analysis.tables:
            return None
        wanted = self._preview_ids.get(entry.entry_id)
        tables = entry.analysis.tables
        return next((t for t in tables if t.table_id == wanted), tables[0])

    def _refresh_tables(self, entry: DocumentEntry | None) -> None:
        table = self._preview_table(entry)
        preview_id = table.table_id if table else None
        previous = self._previous_table(entry, table)
        self.view.table_list.render(
            entry,
            preview_id,
            locked=self.runner.busy,
            can_split=table is not None and table.is_joined,
            can_join=previous is not None and table is not None and can_join(previous, table),
        )
        self.view.preview.show(table)

    def _planned_text(self, entry: DocumentEntry) -> tuple[str, bool]:
        if entry.analysis is None:
            return "Analyze the PDF to see what will be exported.", True
        if not entry.selected_tables:
            return "Select at least one table to export.", False
        try:
            path = planned_output_path(entry, self.settings, self.settings.export_format)
        except InvalidInputError as error:
            return error.user_message, False
        return f"Will be saved as: {path}", True

    def _refresh_export(self, entry: DocumentEntry | None) -> None:
        busy = self.runner.busy
        exportable = self.queue.exportable()
        planned, ok = self._planned_text(entry) if entry else ("", True)
        folder = self.settings.output_dir or "Same folder as each PDF"
        self.view.export_panel.apply(
            ExportPanelState(
                export_format=self.settings.export_format,
                delimiter=self.settings.csv_delimiter,
                output_name=entry.output_name if entry else "",
                folder_text=folder,
                planned_text=planned,
                planned_ok=ok,
                name_enabled=entry is not None and not busy,
                options_enabled=not busy,
                can_analyze=not busy and bool(self.queue.entries),
                can_convert=not busy and entry is not None and entry.can_export,
                can_convert_all=not busy and len(exportable) >= 2,
                convert_all_count=len(exportable),
            )
        )
