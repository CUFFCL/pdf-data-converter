"""Sidebar list of loaded PDFs with per-document status (batch queue)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence

import customtkinter as ctk

from pdf_data_converter.gui import theme
from pdf_data_converter.gui.formatting import document_meta
from pdf_data_converter.services.session import DocumentEntry, DocumentStatus

STATUS_COLORS: dict[DocumentStatus, theme.Color] = {
    DocumentStatus.PENDING: theme.MUTED,
    DocumentStatus.ANALYZING: theme.ACCENT,
    DocumentStatus.READY: theme.SUCCESS,
    DocumentStatus.NO_TABLES: theme.WARNING,
    DocumentStatus.FAILED: theme.DANGER,
    DocumentStatus.EXPORTING: theme.ACCENT,
    DocumentStatus.EXPORTED: theme.SUCCESS,
}
MAX_NAME_CHARS = 34


def _shorten(text: str, limit: int = MAX_NAME_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


class FileQueuePanel(ctk.CTkFrame):
    def __init__(
        self,
        master: tk.Misc,
        fonts: theme.Fonts,
        on_select: Callable[[int], None],
        on_remove: Callable[[int], None],
        on_clear: Callable[[], None],
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._fonts = fonts
        self._on_select = on_select
        self._on_remove = on_remove
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        header.grid_columnconfigure(0, weight=1)
        self._title = ctk.CTkLabel(header, text="Documents", font=fonts.heading, anchor="w")
        self._title.grid(row=0, column=0, sticky="w")
        self._clear = ctk.CTkButton(
            header,
            text="Clear",
            width=60,
            height=26,
            command=on_clear,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        )
        self._clear.grid(row=0, column=1, sticky="e")

        self._list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self._list.grid(row=1, column=0, sticky="nsew")
        self._list.grid_columnconfigure(0, weight=1)
        self._empty = ctk.CTkLabel(
            self._list, text="No PDFs added yet.", text_color=theme.MUTED, font=fonts.small
        )
        self._rows: dict[int, _QueueRow] = {}

    def render(
        self, entries: Sequence[DocumentEntry], current_id: int | None, *, locked: bool
    ) -> None:
        """Update the list in place: rows are created once and only reconfigured."""
        self._title.configure(text=f"Documents ({len(entries)})" if entries else "Documents")
        self._clear.configure(state="disabled" if locked or not entries else "normal")
        wanted = {entry.entry_id for entry in entries}
        for entry_id in [i for i in self._rows if i not in wanted]:
            self._rows.pop(entry_id).card.destroy()
        if not entries:
            self._empty.grid(row=0, column=0, pady=12)
            return
        self._empty.grid_remove()
        for index, entry in enumerate(entries):
            row = self._rows.get(entry.entry_id)
            if row is None:
                row = self._rows[entry.entry_id] = _QueueRow(
                    self._list, self._fonts, entry.entry_id, self._on_select, self._on_remove
                )
            row.card.grid(row=index, column=0, sticky="ew", pady=3, padx=(0, 4))
            row.update(entry, selected=entry.entry_id == current_id, locked=locked)


class _QueueRow:
    def __init__(
        self,
        master: tk.Misc,
        fonts: theme.Fonts,
        entry_id: int,
        on_select: Callable[[int], None],
        on_remove: Callable[[int], None],
    ) -> None:
        self._state: tuple[object, ...] = ()
        self.card = ctk.CTkFrame(master, border_width=1, corner_radius=8)
        self.card.grid_columnconfigure(0, weight=1)
        self._name = ctk.CTkLabel(self.card, text="", font=fonts.body_bold, anchor="w")
        self._name.grid(row=0, column=0, sticky="w", padx=(10, 4), pady=(6, 0))
        self._meta = ctk.CTkLabel(
            self.card, text="", font=fonts.small, text_color=theme.MUTED, anchor="w"
        )
        self._meta.grid(row=1, column=0, sticky="w", padx=(10, 4))
        self._status = ctk.CTkLabel(self.card, text="", font=fonts.small, anchor="w")
        self._status.grid(row=2, column=0, sticky="w", padx=(10, 4), pady=(0, 6))
        self._remove = ctk.CTkButton(
            self.card,
            text="✕",
            width=28,
            height=28,
            command=lambda: on_remove(entry_id),
            fg_color="transparent",
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.MUTED,
        )
        self._remove.grid(row=0, column=1, rowspan=3, padx=(0, 6))
        for widget in (self.card, self._name, self._meta, self._status):
            widget.bind("<Button-1>", lambda _e: on_select(entry_id))

    def update(self, entry: DocumentEntry, *, selected: bool, locked: bool) -> None:
        state = (
            entry.name,
            document_meta(entry),
            entry.status_text,
            entry.status,
            selected,
            locked,
        )
        if state == self._state:
            return
        self._state = state
        self.card.configure(
            fg_color=theme.ACCENT_SOFT if selected else theme.SURFACE_ALT,
            border_color=theme.ACCENT if selected else theme.BORDER,
        )
        self._name.configure(text=_shorten(entry.name))
        self._meta.configure(text=document_meta(entry))
        self._status.configure(text=entry.status_text, text_color=STATUS_COLORS[entry.status])
        self._remove.configure(state="disabled" if locked else "normal")
