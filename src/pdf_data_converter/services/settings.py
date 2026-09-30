"""User preferences persisted as JSON in the per-user config directory.

Only non-sensitive preferences are stored (theme, export options, window
geometry, the chosen output folder). Document names, recent files and
extracted content are deliberately never persisted.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields
from enum import StrEnum
from pathlib import Path
from typing import Any

from pdf_data_converter.core.analyzer import AnalysisOptions
from pdf_data_converter.core.cell_types import DateOrder
from pdf_data_converter.exporters.base import (
    CsvDelimiter,
    CsvEncoding,
    CsvOptions,
    ExcelOptions,
    ExportFormat,
)
from pdf_data_converter.utils.paths import config_dir

logger = logging.getLogger(__name__)

SETTINGS_FILE_NAME = "settings.json"


class ThemeMode(StrEnum):
    SYSTEM = "System"
    DARK = "Dark"
    LIGHT = "Light"


@dataclass(frozen=True, slots=True)
class AppSettings:
    theme: ThemeMode = ThemeMode.SYSTEM
    export_format: ExportFormat = ExportFormat.XLSX
    csv_delimiter: CsvDelimiter = CsvDelimiter.COMMA
    csv_encoding: CsvEncoding = CsvEncoding.UTF8_SIG
    csv_protect_formulas: bool = True
    excel_autosize: bool = True
    excel_freeze_header: bool = True
    excel_auto_filter: bool = True
    excel_convert_values: bool = True
    excel_summary_sheet: bool = True
    date_order: DateOrder = DateOrder.KEEP_TEXT
    join_continued_tables: bool = True
    analyze_on_add: bool = True
    open_after_export: bool = False
    output_dir: str | None = None
    """``None`` means "next to each source PDF"."""

    window_geometry: str | None = None

    def csv_options(self) -> CsvOptions:
        return CsvOptions(self.csv_delimiter, self.csv_encoding, self.csv_protect_formulas)

    def excel_options(self) -> ExcelOptions:
        return ExcelOptions(
            autosize_columns=self.excel_autosize,
            freeze_header=self.excel_freeze_header,
            auto_filter=self.excel_auto_filter,
            convert_values=self.excel_convert_values,
            include_summary=self.excel_summary_sheet,
            date_order=self.date_order,
        )

    def analysis_options(self) -> AnalysisOptions:
        return AnalysisOptions(join_continued_tables=self.join_continued_tables)

    def to_dict(self) -> dict[str, Any]:
        return {
            key: (value.value if isinstance(value, StrEnum) else value)
            for key, value in asdict(self).items()
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppSettings:
        """Build settings from untrusted JSON; invalid entries fall back to defaults."""
        defaults = cls()
        values: dict[str, Any] = {}
        for spec in fields(cls):
            if spec.name not in data:
                continue
            default = getattr(defaults, spec.name)
            try:
                values[spec.name] = _coerce(data[spec.name], default)
            except (TypeError, ValueError):
                logger.warning("Ignoring invalid setting %r", spec.name)
        return cls(**values)


def _coerce(value: Any, default: Any) -> Any:
    if isinstance(default, StrEnum):
        return type(default)(value)
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        raise TypeError
    if value is None or isinstance(value, str):
        return value
    raise TypeError


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_dir() / SETTINGS_FILE_NAME

    def load(self) -> AppSettings:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return AppSettings()
        except (OSError, ValueError):
            logger.warning("Settings file unreadable, using defaults", exc_info=True)
            return AppSettings()
        if not isinstance(raw, dict):
            logger.warning("Settings file has unexpected structure, using defaults")
            return AppSettings()
        return AppSettings.from_dict(raw)

    def save(self, settings: AppSettings) -> bool:
        """Persist settings atomically. Returns ``False`` (and logs) on failure."""
        temp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps(settings.to_dict(), indent=2), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            logger.warning("Could not save settings to %s", self.path, exc_info=True)
            return False
        return True
