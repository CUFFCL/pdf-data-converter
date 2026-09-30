"""Large drag-and-drop target with a Browse button."""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from pathlib import Path

import customtkinter as ctk

from pdf_data_converter.gui import theme

logger = logging.getLogger(__name__)

try:  # optional: the app works (browse only) if the native tkdnd library is missing
    from tkinterdnd2 import DND_FILES
except ImportError:  # pragma: no cover - depends on installation
    DND_FILES = None


class DropZone(ctk.CTkFrame):
    def __init__(
        self,
        master: tk.Misc,
        fonts: theme.Fonts,
        on_files: Callable[[list[Path]], None],
        on_browse: Callable[[], None],
        *,
        dnd_available: bool,
    ) -> None:
        super().__init__(
            master,
            fg_color=theme.ACCENT_SOFT,
            border_color=theme.ACCENT,
            border_width=2,
            corner_radius=theme.RADIUS,
        )
        self._on_files = on_files
        self._dnd_available = dnd_available and DND_FILES is not None
        self.grid_columnconfigure(0, weight=1)

        self._icon = ctk.CTkLabel(self, text="⇩", font=fonts.icon, text_color=theme.ACCENT)
        self._icon.grid(row=0, column=0, pady=(18, 0))
        title = "Drop PDF here" if self._dnd_available else "Add a PDF"
        self._title = ctk.CTkLabel(self, text=title, font=fonts.drop_title)
        self._title.grid(row=1, column=0, pady=(2, 0))
        self._hint = ctk.CTkLabel(
            self, text="You can add several PDFs at once", font=fonts.small, text_color=theme.MUTED
        )
        self._hint.grid(row=2, column=0)
        self._button = ctk.CTkButton(
            self, text="Browse PDF…", command=on_browse, width=150, height=34
        )
        self._button.grid(row=3, column=0, pady=(10, 18))

        if self._dnd_available:
            self._register_drop_target(self)

    def _register_drop_target(self, widget: tk.Misc) -> None:
        """Register the frame and every inner Tk widget; tkdnd targets are per-widget."""
        try:
            widget.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
            widget.dnd_bind("<<DropEnter>>", self._on_enter)  # type: ignore[attr-defined]
            widget.dnd_bind("<<DropLeave>>", self._on_leave)  # type: ignore[attr-defined]
            widget.dnd_bind("<<Drop>>", self._on_drop)  # type: ignore[attr-defined]
        except tk.TclError:
            logger.warning("Could not register drop target", exc_info=True)
            return
        for child in widget.winfo_children():
            self._register_drop_target(child)

    def _on_enter(self, event: object) -> str:
        self.configure(fg_color=theme.ACCENT_SOFT_ACTIVE)
        return getattr(event, "action", "copy")

    def _on_leave(self, _event: object) -> None:
        self.configure(fg_color=theme.ACCENT_SOFT)

    def _on_drop(self, event: object) -> str:
        self.configure(fg_color=theme.ACCENT_SOFT)
        data = str(getattr(event, "data", ""))
        paths = [Path(item) for item in self.tk.splitlist(data) if item]
        self._on_files(paths)
        return getattr(event, "action", "copy")

    def set_compact(self, compact: bool) -> None:
        """Shrink once documents are loaded so the queue gets the space."""
        if compact:
            self._icon.grid_remove()
            self._hint.grid_remove()
            self._title.configure(text="Drop more PDFs here" if self._dnd_available else "Add PDFs")
            self._title.grid_configure(pady=(12, 0))
            self._button.grid_configure(pady=(8, 12))
        else:
            self._icon.grid()
            self._hint.grid()
            self._title.configure(text="Drop PDF here" if self._dnd_available else "Add a PDF")
            self._title.grid_configure(pady=(2, 0))
            self._button.grid_configure(pady=(10, 18))
