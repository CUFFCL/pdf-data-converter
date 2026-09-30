"""Spreadsheet exporters (Excel and CSV)."""

from __future__ import annotations

from pdf_data_converter.exporters.base import Exporter, ExportFormat
from pdf_data_converter.exporters.csv_exporter import CsvExporter
from pdf_data_converter.exporters.excel_exporter import ExcelExporter


def create_exporter(export_format: ExportFormat) -> Exporter:
    if export_format is ExportFormat.XLSX:
        return ExcelExporter()
    return CsvExporter()
