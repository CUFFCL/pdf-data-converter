"""Detected-table list (with export checkboxes) and spreadsheet-style preview."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import font as tkfont
from tkinter import ttk
from typing import Literal

import customtkinter as ctk

from pdf_data_converter.core.cell_types import looks_like_value
from pdf_data_converter.core.models import ConfidenceLevel, ExtractedTable
from pdf_data_converter.gui import theme
from pdf_data_converter.gui.formatting import page_range
from pdf_data_converter.services.session import DocumentEntry

PREVIEW_ROW_LIMIT = 50
MAX_PREVIEW_COLUMN_WIDTH = 320
MIN_PREVIEW_COLUMN_WIDTH = 60
Anchor = Literal["w", "e", "center"]
CELL_PADDING = 24
# Only doubtful detections are colored, so they stand out.
CONFIDENCE_COLORS = {
    ConfidenceLevel.MEDIUM: theme.WARNING,
    ConfidenceLevel.LOW: theme.DANGER,
}


def is_numeric_column(values: Sequence[str]) -> bool:
    filled = [v for v in values if v]
    return bool(filled) and sum(1 for v in filled if looks_like_value(v)) / len(filled) >= 0.8


NumberedRow = tuple[int, tuple[str, ...]]


def row_pages(table: ExtractedTable) -> list[int]:
    """Source page of every row (joined tables keep per-part row counts)."""
    if not table.is_joined:
        return [table.page_start] * table.row_count
    pages = [part.page for part in table.parts for _ in range(part.row_count)]
    return (pages + [table.page_end] * table.row_count)[: table.row_count]


def filter_rows(table: ExtractedTable, query: str, limit: int) -> tuple[list[NumberedRow], int]:
    """1-based numbered rows matching ``query`` (case-insensitive, any cell).

    Returns at most ``limit`` rows plus the total number of matches.
    """
    needle = query.strip().casefold()
    numbered = enumerate(table.rows, start=1)
    if not needle:
        return list(numbered)[:limit], table.row_count
    matches = [(n, row) for n, row in numbered if any(needle in c.casefold() for c in row)]
    return matches[:limit], len(matches)


CHECKED, UNCHECKED = "☑", "☐"


def pages_cell(table: ExtractedTable) -> str:
    """``3`` or ``1–14 (14)`` — the number in brackets is how many page parts were joined."""
    pages = page_range(table)
    return f"{pages} ({table.part_count})" if table.is_joined else pages


class TableList(ctk.CTkFrame):
    """Detected tables as a Treeview (scales to thousands of tables).

    Click the check column or press Space to include/exclude a table from the
    export; selecting a row shows it in the preview.
    """

    def __init__(
        self,
        master: tk.Misc,
        fonts: theme.Fonts,
        on_toggle: Callable[[int, bool], None],
        on_preview: Callable[[int], None],
        on_select_all: Callable[[bool], None],
        on_split: Callable[[], None],
        on_join: Callable[[], None],
    ) -> None:
        super().__init__(master, fg_color="transparent", width=380)
        self._on_toggle = on_toggle
        self._on_preview = on_preview
        self._locked = False
        self._shown: tuple[object, ...] = ()
        self._checked: set[int] = set()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text="Detected tables", font=fonts.body_bold).grid(
            row=0, column=0, sticky="w"
        )
        self._all = self._small_button(header, "All", lambda: on_select_all(True))
        self._all.grid(row=0, column=1, padx=(0, 4))
        self._none = self._small_button(header, "None", lambda: on_select_all(False))
        self._none.grid(row=0, column=2, padx=(0, 10))
        self._split = self._small_button(header, "Split", on_split, width=52)
        self._split.grid(row=0, column=3, padx=(0, 4))
        self._join = self._small_button(header, "Join ↑", on_join, width=56)
        self._join.grid(row=0, column=4)

        columns = ("use", "table", "pages", "size", "confidence")
        self._tree = ttk.Treeview(
            self, style="Preview.Treeview", columns=columns, show="headings", selectmode="browse"
        )
        specs: tuple[tuple[str, str, int, Anchor], ...] = (
            ("use", "✓", 34, "center"),
            ("table", "Table", 120, "w"),
            ("pages", "Pages", 64, "w"),
            ("size", "Rows × cols", 80, "e"),
            ("confidence", "Confidence", 76, "w"),
        )
        for column, title, width, anchor in specs:
            self._tree.heading(column, text=title, anchor=anchor)
            self._tree.column(
                column, width=width, minwidth=30, anchor=anchor, stretch=column == "table"
            )
        self._tree.grid(row=1, column=0, sticky="nsew")
        scroll = ctk.CTkScrollbar(self, command=self._tree.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self._tree.configure(yscrollcommand=scroll.set)
        self._hint = ctk.CTkLabel(
            self, text="", font=fonts.small, text_color=theme.MUTED, anchor="w"
        )
        self._hint.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self._tree.bind("<<TreeviewSelect>>", self._selected)
        self._tree.bind("<Button-1>", self._clicked, add="+")
        self._tree.bind("<space>", self._space)
        ctk.AppearanceModeTracker.add(self._restyle, self)
        self._restyle()

    @staticmethod
    def _small_button(
        master: tk.Misc, text: str, command: Callable[[], None], width: int = 48
    ) -> ctk.CTkButton:
        return ctk.CTkButton(
            master,
            text=text,
            width=width,
            height=24,
            command=command,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        )

    def _restyle(self, _mode: object = None) -> None:
        for level, color in CONFIDENCE_COLORS.items():
            self._tree.tag_configure(level.value, foreground=theme.pick(color))

    def render(
        self,
        entry: DocumentEntry | None,
        preview_id: int | None,
        *,
        locked: bool,
        can_split: bool = False,
        can_join: bool = False,
    ) -> None:
        self._locked = locked
        self._split.configure(state="normal" if can_split and not locked else "disabled")
        self._join.configure(state="normal" if can_join and not locked else "disabled")
        tables = entry.analysis.tables if entry and entry.analysis else ()
        state = "disabled" if locked or not tables else "normal"
        self._all.configure(state=state)
        self._none.configure(state=state)
        identity = (id(entry), id(entry.analysis) if entry else None)
        if identity != self._shown:
            self._shown = identity
            self._tree.delete(*self._tree.get_children())
            for table in tables:
                self._tree.insert(
                    "",
                    "end",
                    iid=str(table.table_id),
                    tags=(table.confidence_level.value,),
                    values=(
                        UNCHECKED,
                        table.display_name,
                        pages_cell(table),
                        f"{table.row_count:,} × {table.column_count}",
                        table.confidence_level.value,
                    ),
                )
            self._checked = set()
        wanted = entry.selected_table_ids if entry else set()
        for table_id in self._checked ^ wanted:
            if self._tree.exists(str(table_id)):
                mark = CHECKED if table_id in wanted else UNCHECKED
                self._tree.set(str(table_id), "use", mark)
        self._checked = set(wanted)
        iid = str(preview_id)
        if preview_id is not None and self._tree.exists(iid) and self._tree.selection() != (iid,):
            self._tree.selection_set(iid)
            self._tree.see(iid)
        previewed = next((t for t in tables if t.table_id == preview_id), None)
        if previewed is not None and previewed.is_joined:
            self._hint.configure(
                text=f"{previewed.display_name}: one table joined from "
                f"{previewed.part_count} page parts · Split undoes it"
            )
        elif tables:
            self._hint.configure(
                text=f"{len(wanted)} of {len(tables)} selected for export · Space toggles"
            )
        else:
            self._hint.configure(
                text="No tables to show." if entry and entry.analysis else "Nothing analyzed yet."
            )

    def _selected(self, _event: object) -> None:
        selection = self._tree.selection()
        if selection:
            self._on_preview(int(selection[0]))

    def _toggle(self, iid: str) -> None:
        if self._locked or not iid:
            return
        table_id = int(iid)
        self._on_toggle(table_id, table_id not in self._checked)

    def _clicked(self, event: tk.Event[ttk.Treeview]) -> None:
        if self._tree.identify_column(event.x) == "#1":
            self._toggle(self._tree.identify_row(event.y))

    def _space(self, _event: object) -> str:
        selection = self._tree.selection()
        if selection:
            self._toggle(selection[0])
        return "break"


class PreviewTable(ctk.CTkFrame):
    def __init__(self, master: tk.Misc, fonts: theme.Fonts) -> None:
        super().__init__(master, fg_color="transparent")
        self._table: ExtractedTable | None = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        top.grid_columnconfigure(0, weight=1)
        self._title = ctk.CTkLabel(top, text="Preview", font=fonts.body_bold, anchor="w")
        self._title.grid(row=0, column=0, sticky="w")
        # No textvariable: CTkEntry hides its placeholder when one is bound.
        self.search = ctk.CTkEntry(top, placeholder_text="Search rows…  (Ctrl+F)", width=220)
        self.search.grid(row=0, column=1, sticky="e")
        self.search.bind("<KeyRelease>", lambda _e: self._populate())

        theme.style_treeview(self)
        self._tree = ttk.Treeview(
            self, style="Preview.Treeview", show="headings", selectmode="browse"
        )
        self._tree.grid(row=1, column=0, sticky="nsew")
        y_scroll = ctk.CTkScrollbar(self, command=self._tree.yview)
        y_scroll.grid(row=1, column=1, sticky="ns")
        x_scroll = ctk.CTkScrollbar(self, orientation="horizontal", command=self._tree.xview)
        x_scroll.grid(row=2, column=0, sticky="ew")
        self._tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self._caption = ctk.CTkLabel(
            self, text="", font=fonts.small, text_color=theme.MUTED, anchor="w"
        )
        self._caption.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ctk.AppearanceModeTracker.add(self._restyle, self)
        self._restyle()

    def _query(self) -> str:
        return str(self.search.get())

    def _restyle(self, _mode: object = None) -> None:
        theme.style_treeview(self)
        colors = theme.TREE_COLORS[theme.current_mode()]
        self._tree.tag_configure("odd", background=colors["stripe"])
        self._tree.tag_configure("even", background=colors["bg"])

    def show(self, table: ExtractedTable | None) -> None:
        self._table = table
        self._title.configure(text=table.title if table else "Preview")
        self._populate()

    def _populate(self) -> None:
        tree = self._tree
        tree.delete(*tree.get_children())
        table = self._table
        if table is None:
            # displaycolumns may still reference the "page" column of a joined table;
            # Tk refuses to drop a column that is still displayed, so reset it first.
            tree["displaycolumns"] = "#all"
            tree["columns"] = ()
            self._caption.configure(text="Select a table to preview it.")
            return
        columns = ["page", *(f"c{i}" for i in range(table.column_count + 1))]
        tree["columns"] = columns
        tree["displaycolumns"] = columns if table.is_joined else columns[1:]
        tree.heading("page", text="Page")
        tree.column("page", width=48, minwidth=40, stretch=False, anchor="e")
        tree.heading("c0", text="#")
        tree.column("c0", width=46, minwidth=40, stretch=False, anchor="e")
        pages = row_pages(table)
        for index, name in enumerate(table.header, start=1):
            tree.heading(f"c{index}", text=name)
        rows, matched = filter_rows(table, self._query(), PREVIEW_ROW_LIMIT)
        self._size_columns(table, [row for _, row in rows])
        for position, (number, row) in enumerate(rows):
            tag = "even" if position % 2 else "odd"
            tree.insert("", "end", values=(pages[number - 1], number, *row), tags=(tag,))
        caption = self._caption_text(len(rows), matched, table.row_count)
        if table.is_joined:
            caption += f" · joined from {table.part_count} page parts (pages {page_range(table)})"
        self._caption.configure(text=caption)

    def _size_columns(self, table: ExtractedTable, rows: Sequence[tuple[str, ...]]) -> None:
        """Fit columns to the visible content; right-align numeric columns."""
        measure = tkfont.nametofont("TkDefaultFont").measure
        for index, name in enumerate(table.header):
            values = [row[index] for row in rows]
            longest = max([name, *values], key=len)
            width = min(
                MAX_PREVIEW_COLUMN_WIDTH,
                max(MIN_PREVIEW_COLUMN_WIDTH, measure(longest) + CELL_PADDING),
            )
            anchor: Anchor = "e" if is_numeric_column(values) else "w"
            self._tree.column(
                f"c{index + 1}",
                width=width,
                minwidth=MIN_PREVIEW_COLUMN_WIDTH,
                stretch=False,
                anchor=anchor,
            )

    def _caption_text(self, shown: int, matched: int, total: int) -> str:
        if self._query().strip():
            return f"{matched:,} matching rows of {total:,} (showing {shown:,})"
        if shown < total:
            return f"Showing the first {shown:,} of {total:,} rows"
        return f"Showing all {total:,} rows"
