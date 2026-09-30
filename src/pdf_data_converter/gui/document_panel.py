"""Summary card (file facts + analysis stats) and the Pages / Details views."""

from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from pdf_data_converter.core.models import ExtractedTable
from pdf_data_converter.gui import theme
from pdf_data_converter.gui.formatting import analysis_status, document_meta, page_line
from pdf_data_converter.services.session import DocumentEntry, DocumentStatus

SEVERITY_COLORS = {"success": theme.SUCCESS, "warning": theme.WARNING, "danger": theme.DANGER}


class StatTile(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, fonts: theme.Fonts, label: str) -> None:
        super().__init__(master, fg_color=theme.SURFACE_ALT, corner_radius=10, width=118)
        self._value = ctk.CTkLabel(self, text="–", font=fonts.stat_value)
        self._value.pack(anchor="w", padx=12, pady=(8, 0))
        ctk.CTkLabel(self, text=label, font=fonts.small, text_color=theme.MUTED).pack(
            anchor="w", padx=12, pady=(0, 8)
        )

    def set(self, value: int | None) -> None:
        self._value.configure(text="–" if value is None else f"{value:,}")


class DocumentSummary(ctk.CTkFrame):
    """File name, size/pages, analysis status and the four headline numbers."""

    def __init__(self, master: tk.Misc, fonts: theme.Fonts) -> None:
        super().__init__(master, fg_color=theme.SURFACE, corner_radius=theme.RADIUS)
        self.grid_columnconfigure(0, weight=1)
        self._name = ctk.CTkLabel(self, text="No PDF selected", font=fonts.heading, anchor="w")
        self._name.grid(row=0, column=0, sticky="sw", padx=theme.PAD, pady=(theme.PAD, 0))
        self._meta = ctk.CTkLabel(
            self, text="", font=fonts.body, text_color=theme.MUTED, anchor="w"
        )
        self._meta.grid(row=1, column=0, sticky="w", padx=theme.PAD)
        self._status = ctk.CTkLabel(
            self,
            text="Add a PDF to get started.",
            font=fonts.body,
            anchor="w",
            justify="left",
            text_color=theme.MUTED,
            wraplength=380,
        )
        self._status.grid(row=2, column=0, sticky="nw", padx=theme.PAD, pady=(0, theme.PAD))

        stats = ctk.CTkFrame(self, fg_color="transparent")
        stats.grid(row=0, column=1, rowspan=3, sticky="e", padx=(0, theme.PAD - 4), pady=theme.PAD)
        self._tiles = {}
        for column, label in enumerate(("Pages", "Tables", "Rows", "Images ignored")):
            tile = StatTile(stats, fonts, label)
            tile.grid(row=0, column=column, sticky="ns", padx=4)
            self._tiles[label] = tile

    def show(self, entry: DocumentEntry | None) -> None:
        if entry is None:
            self._name.configure(text="No PDF selected")
            self._meta.configure(text="")
            self._set_status("Add a PDF to get started.", theme.MUTED)
            self._set_stats(None, None, None, None)
            return
        self._name.configure(text=entry.name)
        self._meta.configure(text=document_meta(entry))
        analysis = entry.analysis
        if entry.status is DocumentStatus.ANALYZING:
            self._set_status("Analyzing…", theme.ACCENT)
        elif entry.error is not None:
            self._set_status(f"✕ {entry.error.user_message}", theme.DANGER)
        elif analysis is not None:
            text, severity = analysis_status(analysis)
            if entry.last_export is not None:
                text += f"  ·  Last export: {entry.last_export.output_path.name}"
            self._set_status(text, SEVERITY_COLORS[severity])
        else:
            self._set_status("Waiting for analysis.", theme.MUTED)
        if analysis is None:
            self._set_stats(None, None, None, None)
        else:
            self._set_stats(
                analysis.document.page_count,
                len(analysis.tables),
                analysis.total_rows,
                analysis.images_ignored,
            )

    def _set_status(self, text: str, color: theme.Color) -> None:
        self._status.configure(text=text, text_color=color)

    def _set_stats(self, *values: int | None) -> None:
        for tile, value in zip(self._tiles.values(), values, strict=True):
            tile.set(value)


class ReadOnlyText(ctk.CTkTextbox):
    """Selectable, non-editable text view."""

    def __init__(self, master: tk.Misc, font: ctk.CTkFont) -> None:
        super().__init__(master, font=font, wrap="none", fg_color=theme.SURFACE_ALT)
        self.configure(state="disabled")

    def set_text(self, text: str) -> None:
        if text == getattr(self, "_text", None):
            return
        self._text = text
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.insert("1.0", text)
        self.configure(state="disabled")


def pages_text(entry: DocumentEntry | None) -> str:
    if entry is None or entry.analysis is None:
        return "Page breakdown appears here after analysis."
    joined = [t for t in entry.analysis.tables if t.is_joined]

    def owner(number: int) -> ExtractedTable | None:
        return next((t for t in joined if t.page_start <= number <= t.page_end), None)

    return "\n".join(page_line(page, owner(page.page_number)) for page in entry.analysis.pages)


def details_text(entry: DocumentEntry | None) -> str:
    if entry is None or entry.analysis is None:
        return "Document details appear here after analysis."
    analysis = entry.analysis
    lines = [
        f"File:            {entry.path}",
        f"Analysis time:   {analysis.duration_seconds:.2f} s",
        f"Text characters: {analysis.total_chars:,}",
        "",
        "PDF metadata",
    ]
    lines += [f"  {key + ':':<15}{value}" for key, value in analysis.document.metadata] or [
        "  (none)"
    ]
    lines += [
        "",
        "Images, logos, signatures, charts and other graphics are never exported.",
        "Only text-based table data is extracted; no OCR is performed.",
    ]
    return "\n".join(lines)
