"""Design tokens (colors as ``(light, dark)`` pairs, spacing, fonts) and ttk styling."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

import customtkinter as ctk

Color = tuple[str, str]

PAD = 16
GAP = 10
RADIUS = 12

BACKGROUND: Color = ("#f3f5f9", "#111318")
SURFACE: Color = ("#ffffff", "#1a1d24")
SURFACE_ALT: Color = ("#f7f8fb", "#20242d")
BORDER: Color = ("#dfe3ea", "#2b303b")
TEXT: Color = ("#151a23", "#e8ebf1")
MUTED: Color = ("#5d6677", "#98a1b3")
ACCENT: Color = ("#2563eb", "#3b82f6")
ACCENT_SOFT: Color = ("#e8efff", "#1c2638")
ACCENT_SOFT_ACTIVE: Color = ("#d4e2ff", "#243556")
SUCCESS: Color = ("#15803d", "#4ade80")
WARNING: Color = ("#b45309", "#fbbf24")
DANGER: Color = ("#b91c1c", "#f87171")
NEUTRAL_BUTTON: Color = ("#e4e8ef", "#2a2f3a")
NEUTRAL_BUTTON_HOVER: Color = ("#d5dbe5", "#353b48")

TREE_COLORS = {
    "Light": {
        "bg": "#ffffff",
        "fg": "#151a23",
        "head_bg": "#eef1f6",
        "head_fg": "#151a23",
        "select": "#d4e2ff",
        "stripe": "#f7f9fc",
        "border": "#dfe3ea",
    },
    "Dark": {
        "bg": "#1a1d24",
        "fg": "#e8ebf1",
        "head_bg": "#242935",
        "head_fg": "#e8ebf1",
        "select": "#243556",
        "stripe": "#1f232b",
        "border": "#2b303b",
    },
}


class Fonts:
    """Fonts must be created after the Tk root exists, hence a class, not constants."""

    def __init__(self) -> None:
        self.title = ctk.CTkFont(size=22, weight="bold")
        self.subtitle = ctk.CTkFont(size=13)
        self.heading = ctk.CTkFont(size=15, weight="bold")
        self.body = ctk.CTkFont(size=13)
        self.body_bold = ctk.CTkFont(size=13, weight="bold")
        self.small = ctk.CTkFont(size=12)
        self.stat_value = ctk.CTkFont(size=20, weight="bold")
        self.drop_title = ctk.CTkFont(size=17, weight="bold")
        self.icon = ctk.CTkFont(size=34)
        self.mono_family = tkfont.nametofont("TkFixedFont").actual("family")
        self.mono = ctk.CTkFont(family=self.mono_family, size=12)


def current_mode() -> str:
    return "Dark" if ctk.get_appearance_mode() == "Dark" else "Light"


def pick(color: Color) -> str:
    """Resolve a ``(light, dark)`` pair for plain Tk widgets."""
    return color[1] if current_mode() == "Dark" else color[0]


def style_treeview(root: tk.Misc, style_name: str = "Preview.Treeview") -> None:
    colors = TREE_COLORS[current_mode()]
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")  # the only built-in theme that honours custom colors
    style.configure(
        style_name,
        background=colors["bg"],
        fieldbackground=colors["bg"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
        rowheight=26,
        borderwidth=0,
    )
    style.map(
        style_name,
        background=[("selected", colors["select"])],
        foreground=[("selected", colors["fg"])],
    )
    style.configure(
        f"{style_name}.Heading",
        background=colors["head_bg"],
        foreground=colors["head_fg"],
        relief="flat",
        borderwidth=0,
        padding=(8, 6),
    )
    style.map(f"{style_name}.Heading", background=[("active", colors["select"])])
