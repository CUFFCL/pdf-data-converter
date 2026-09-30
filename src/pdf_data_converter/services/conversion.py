"""Batch analysis/export jobs executed inside a :class:`TaskRunner` worker.

Each document in a batch succeeds or fails independently: one broken PDF
never prevents the others from being processed. Results are streamed back to
the GUI per document through :meth:`TaskContext.emit`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from pdf_data_converter.core.analyzer import AnalysisOptions, PdfAnalyzer
from pdf_data_converter.core.errors import ConverterError, InvalidInputError, unexpected_error
from pdf_data_converter.core.models import AnalysisResult
from pdf_data_converter.core.progress import ProgressCallback, ProgressUpdate
from pdf_data_converter.exporters import create_exporter
from pdf_data_converter.exporters.base import Exporter, ExportFormat, ExportRequest, ExportResult
from pdf_data_converter.exporters.csv_exporter import MULTI_TABLE_DIR_SUFFIX
from pdf_data_converter.services.session import DocumentEntry
from pdf_data_converter.services.settings import AppSettings
from pdf_data_converter.services.tasks import TaskContext
from pdf_data_converter.utils.paths import unique_path
from pdf_data_converter.utils.validation import validate_base_name

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AnalysisOutcome:
    entry_id: int
    result: AnalysisResult | None = None
    error: ConverterError | None = None


@dataclass(frozen=True, slots=True)
class ExportOutcome:
    entry_id: int
    result: ExportResult | None = None
    error: ConverterError | None = None


def output_dir_for(entry: DocumentEntry, settings: AppSettings) -> Path:
    """The configured output folder, or the PDF's own folder by default."""
    if settings.output_dir:
        return Path(settings.output_dir)
    return entry.path.parent


def planned_output_path(
    entry: DocumentEntry, settings: AppSettings, export_format: ExportFormat
) -> Path:
    """Where an export would be written right now (collision suffix included).

    Raises :class:`InvalidInputError` if the output name is not valid.
    """
    base_name = validate_base_name(entry.output_name)
    folder = output_dir_for(entry, settings)
    if export_format is ExportFormat.CSV and len(entry.selected_tables) > 1:
        return unique_path(folder / f"{base_name}{MULTI_TABLE_DIR_SUFFIX}", is_dir=True)
    return unique_path(folder / f"{base_name}{export_format.extension}")


def build_export_request(
    entry: DocumentEntry, settings: AppSettings, export_format: ExportFormat
) -> ExportRequest:
    if entry.analysis is None:
        raise InvalidInputError("This PDF has not been analyzed yet.", title="Not analyzed")
    return ExportRequest(
        document=entry.analysis.document,
        tables=entry.selected_tables,
        output_dir=output_dir_for(entry, settings),
        base_name=entry.output_name,
        format=export_format,
        csv=settings.csv_options(),
        excel=settings.excel_options(),
    )


def _prefixed(context: TaskContext, phase: str) -> ProgressCallback:
    def report(update: ProgressUpdate) -> None:
        context.progress(ProgressUpdate(phase, update.detail, update.current, update.total))

    return report


def _batch_label(verb: str, name: str, index: int, total: int) -> str:
    return f"{verb} {name}" + (f" ({index} of {total})" if total > 1 else "") + "…"


class ConversionService:
    def __init__(
        self,
        analyzer: PdfAnalyzer | None = None,
        exporter_factory: Callable[[ExportFormat], Exporter] = create_exporter,
    ) -> None:
        self._analyzer = analyzer or PdfAnalyzer()
        self._exporter_factory = exporter_factory

    def analyze_documents(
        self,
        jobs: Sequence[tuple[int, Path]],
        options: AnalysisOptions,
        context: TaskContext,
    ) -> list[AnalysisOutcome]:
        outcomes: list[AnalysisOutcome] = []
        for index, (entry_id, path) in enumerate(jobs, start=1):
            context.cancel.raise_if_cancelled()
            phase = _batch_label("Analyzing", path.name, index, len(jobs))
            try:
                result = self._analyzer.analyze(
                    path, options, progress=_prefixed(context, phase), cancel=context.cancel
                )
                outcome = AnalysisOutcome(entry_id, result=result)
            except ConverterError as exc:
                outcome = AnalysisOutcome(entry_id, error=exc)
            except Exception:
                logger.exception("Unexpected error analyzing %s", path.name)
                outcome = AnalysisOutcome(entry_id, error=unexpected_error())
            context.emit(outcome)
            outcomes.append(outcome)
        return outcomes

    def export_documents(
        self, requests: Sequence[tuple[int, ExportRequest]], context: TaskContext
    ) -> list[ExportOutcome]:
        outcomes: list[ExportOutcome] = []
        for index, (entry_id, request) in enumerate(requests, start=1):
            context.cancel.raise_if_cancelled()
            phase = _batch_label("Exporting", request.document.name, index, len(requests))
            exporter = self._exporter_factory(request.format)
            try:
                result = exporter.export(
                    request, progress=_prefixed(context, phase), cancel=context.cancel
                )
                outcome = ExportOutcome(entry_id, result=result)
            except ConverterError as exc:
                outcome = ExportOutcome(entry_id, error=exc)
            except Exception:
                logger.exception("Unexpected error exporting %s", request.document.name)
                outcome = ExportOutcome(entry_id, error=unexpected_error())
            context.emit(outcome)
            outcomes.append(outcome)
        return outcomes


# ----------------------------------------------------------------- worker jobs
# Module-level functions so they can be pickled and run in the worker process.
# Outcomes are streamed per document via ``context.emit``; nothing is returned.


def analyze_job(
    jobs: Sequence[tuple[int, Path]], options: AnalysisOptions, context: TaskContext
) -> None:
    ConversionService().analyze_documents(jobs, options, context)


def export_job(requests: Sequence[tuple[int, ExportRequest]], context: TaskContext) -> None:
    ConversionService().export_documents(requests, context)
