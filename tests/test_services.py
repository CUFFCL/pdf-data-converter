import json
import pickle
import time
from pathlib import Path

import pytest

from pdf_data_converter.core.cell_types import DateOrder
from pdf_data_converter.core.errors import ConverterError, InvalidInputError, PdfReadError
from pdf_data_converter.exporters.base import CsvDelimiter, ExportFormat
from pdf_data_converter.services import tasks
from pdf_data_converter.services.conversion import build_export_request, planned_output_path
from pdf_data_converter.services.session import DocumentQueue, DocumentStatus
from pdf_data_converter.services.settings import AppSettings, SettingsStore, ThemeMode
from pdf_data_converter.services.tasks import (
    TaskCancelled,
    TaskEvent,
    TaskFailed,
    TaskItemDone,
    TaskProgress,
    TaskRunner,
    TaskSucceeded,
)
from tests import jobs
from tests.conftest import make_document, make_table


class TestSettings:
    def test_round_trip(self, tmp_path: Path) -> None:
        store = SettingsStore(tmp_path / "settings.json")
        settings = AppSettings(
            theme=ThemeMode.LIGHT,
            csv_delimiter=CsvDelimiter.SEMICOLON,
            date_order=DateOrder.DAY_FIRST,
            output_dir=str(tmp_path),
        )
        assert store.save(settings)
        assert store.load() == settings

    def test_missing_or_corrupt_file_gives_defaults(self, tmp_path: Path) -> None:
        path = tmp_path / "settings.json"
        assert SettingsStore(path).load() == AppSettings()
        path.write_text("{not json")
        assert SettingsStore(path).load() == AppSettings()
        path.write_text("[1, 2]")
        assert SettingsStore(path).load() == AppSettings()

    def test_invalid_values_fall_back_individually(self, tmp_path: Path) -> None:
        path = tmp_path / "settings.json"
        path.write_text(
            json.dumps({"theme": "Neon", "csv_delimiter": ";", "excel_autosize": "yes", "x": 1})
        )
        settings = SettingsStore(path).load()
        assert settings.theme is ThemeMode.SYSTEM
        assert settings.csv_delimiter is CsvDelimiter.SEMICOLON
        assert settings.excel_autosize is True

    def test_options_mapping(self) -> None:
        settings = AppSettings(excel_freeze_header=False, csv_protect_formulas=False)
        assert settings.excel_options().freeze_header is False
        assert settings.csv_options().protect_formulas is False


class TestDocumentQueue:
    def test_add_skips_invalid_and_duplicates(self, pdfs: dict[str, Path], tmp_path: Path) -> None:
        queue = DocumentQueue()
        (tmp_path / "notes.txt").write_text("x")
        result = queue.add(
            [pdfs["invoice"], pdfs["invoice"], tmp_path / "notes.txt", tmp_path / "missing.pdf"]
        )
        assert len(result.added) == 1
        assert [reason for _, reason in result.skipped] == [
            "already in the list",
            "not a PDF file",
            "file not found",
        ]
        assert queue.current_id == result.added[0].entry_id
        assert result.added[0].output_name == "invoice"

    def test_remove_selects_neighbour(self, pdfs: dict[str, Path]) -> None:
        queue = DocumentQueue()
        a, b, c = queue.add([pdfs["invoice"], pdfs["statement"], pdfs["multi"]]).added
        queue.select(b.entry_id)
        queue.remove(b.entry_id)
        assert queue.current_id == c.entry_id
        queue.remove(c.entry_id)
        assert queue.current_id == a.entry_id
        queue.clear()
        assert queue.current is None

    def test_analysis_lifecycle(self, pdfs: dict[str, Path], analyses: dict) -> None:
        queue = DocumentQueue()
        (entry,) = queue.add([pdfs["multi"]]).added
        assert queue.pending() == [entry]
        entry.mark_analyzing()
        entry.apply_analysis(analyses["multi"])
        assert entry.status is DocumentStatus.READY
        assert entry.status_text == "Ready · 3 tables"
        assert len(entry.selected_tables) == 3
        entry.set_table_selected(2, False)
        assert [t.table_id for t in entry.selected_tables] == [1, 3]
        assert queue.exportable() == [entry]
        entry.apply_failure(PdfReadError("broken"))
        assert entry.status is DocumentStatus.FAILED
        assert not entry.can_export


class TestConversionPlanning:
    def _entry(self, pdfs: dict[str, Path], analyses: dict, tmp_path: Path):  # type: ignore[no-untyped-def]
        (entry,) = DocumentQueue().add([pdfs["multi"]]).added
        entry.apply_analysis(analyses["multi"])
        return entry, AppSettings(output_dir=str(tmp_path))

    def test_planned_paths(self, pdfs: dict[str, Path], analyses: dict, tmp_path: Path) -> None:
        entry, settings = self._entry(pdfs, analyses, tmp_path)
        assert planned_output_path(entry, settings, ExportFormat.XLSX) == tmp_path / "multi.xlsx"
        assert planned_output_path(entry, settings, ExportFormat.CSV) == tmp_path / "multi_export"
        entry.selected_table_ids = {1}
        assert planned_output_path(entry, settings, ExportFormat.CSV) == tmp_path / "multi.csv"
        (tmp_path / "multi.csv").touch()
        assert planned_output_path(entry, settings, ExportFormat.CSV).name == "multi (1).csv"

    def test_invalid_name_is_reported(
        self, pdfs: dict[str, Path], analyses: dict, tmp_path: Path
    ) -> None:
        entry, settings = self._entry(pdfs, analyses, tmp_path)
        entry.output_name = "bad:name"
        with pytest.raises(InvalidInputError):
            planned_output_path(entry, settings, ExportFormat.XLSX)

    def test_default_output_dir_is_pdf_folder(self, pdfs: dict[str, Path], analyses: dict) -> None:
        (entry,) = DocumentQueue().add([pdfs["multi"]]).added
        entry.apply_analysis(analyses["multi"])
        request = build_export_request(entry, AppSettings(), ExportFormat.XLSX)
        assert request.output_dir == pdfs["multi"].parent
        assert len(request.tables) == 3


def test_errors_survive_pickling() -> None:
    error = PdfReadError("Could not read", hints=("a", "b"), title="Custom")
    clone = pickle.loads(pickle.dumps(error))
    assert type(clone) is PdfReadError
    assert (clone.user_message, clone.hints, clone.title) == (
        "Could not read",
        ("a", "b"),
        "Custom",
    )


def test_request_models_are_picklable(tmp_path: Path) -> None:
    from pdf_data_converter.exporters.base import ExportRequest

    request = ExportRequest(make_document(), (make_table(),), tmp_path, "x", ExportFormat.CSV)
    assert pickle.loads(pickle.dumps(request)) == request


# ------------------------------------------------------------------ worker process


def wait_for_terminal(runner: TaskRunner, timeout: float = 30.0) -> list[TaskEvent]:
    events: list[TaskEvent] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events += runner.poll()
        if not runner.busy:
            return events
        time.sleep(0.02)
    raise AssertionError(f"task did not finish; events so far: {events}")


@pytest.fixture(scope="module")
def runner():  # type: ignore[no-untyped-def]
    task_runner = TaskRunner()
    yield task_runner
    task_runner.shutdown()


class TestTaskRunner:
    def test_progress_items_and_result(self, runner: TaskRunner) -> None:
        runner.start("count", jobs.counting_job, 3)
        events = wait_for_terminal(runner)
        progress = [e.update.detail for e in events if isinstance(e, TaskProgress)]
        items = [e.payload for e in events if isinstance(e, TaskItemDone)]
        assert progress == ["1 of 3", "2 of 3", "3 of 3"]
        assert items == [0, 1, 2]
        assert events[-1] == TaskSucceeded(30)

    def test_user_error_keeps_message_and_hints(self, runner: TaskRunner) -> None:
        runner.start("fail", jobs.failing_job)
        (event,) = wait_for_terminal(runner)
        assert isinstance(event, TaskFailed)
        assert isinstance(event.error, InvalidInputError)
        assert event.error.hints == ("hint one",)
        assert event.error.title == "Custom title"

    def test_bug_becomes_generic_error(self, runner: TaskRunner) -> None:
        runner.start("bug", jobs.buggy_job)
        (event,) = wait_for_terminal(runner)
        assert isinstance(event, TaskFailed)
        assert type(event.error) is ConverterError
        assert "ZeroDivision" not in event.error.user_message  # no tracebacks for users

    def test_only_one_task_at_a_time(self, runner: TaskRunner) -> None:
        runner.start("slow", jobs.slow_cooperative_job)
        with pytest.raises(RuntimeError):
            runner.start("second", jobs.counting_job, 1)
        runner.cancel()
        assert wait_for_terminal(runner)[-1] == TaskCancelled(forced=False)

    def test_runner_is_reusable_after_cancel(self, runner: TaskRunner) -> None:
        runner.start("count", jobs.counting_job, 2)
        assert wait_for_terminal(runner)[-1] == TaskSucceeded(20)


def test_hung_worker_is_terminated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasks, "HARD_CANCEL_SECONDS", 0.5)
    runner = TaskRunner()
    try:
        runner.start("stuck", jobs.stubborn_job)
        time.sleep(1.0)  # let the worker pick up the job
        runner.cancel()
        assert wait_for_terminal(runner, timeout=10)[-1] == TaskCancelled(forced=True)
        runner.start("after", jobs.counting_job, 1)  # a fresh worker takes over
        assert wait_for_terminal(runner)[-1] == TaskSucceeded(10)
    finally:
        runner.shutdown()


def test_crashed_worker_is_reported() -> None:
    runner = TaskRunner()
    try:
        runner.start("crash", jobs.crashing_job)
        events = wait_for_terminal(runner)
        assert isinstance(events[-1], TaskFailed)
    finally:
        runner.shutdown()
