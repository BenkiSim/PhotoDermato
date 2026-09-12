from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Optional

from . import theme

_TOOLTIP_DELAY_MS = 500
_TOAST_DURATION_MS = 3200


class Tooltip:
    """Info-bulle affichée au survol prolongé d'un widget (boutons peu
    explicites comme l'icône de zoom, les icônes de tri/affichage...)."""

    def __init__(self, widget: tk.Widget, text: str):
        self.widget = widget
        self.text = text
        self._after_id: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: tk.Event) -> None:
        self._cancel_timer()
        self._after_id = self.widget.after(_TOOLTIP_DELAY_MS, self._show)

    def _cancel_timer(self) -> None:
        if self._after_id is not None:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self) -> None:
        if self._tip is not None or not self.widget.winfo_exists():
            return
        palette = theme.current_palette()
        x = self.widget.winfo_rootx() + 8
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self._tip = tk.Toplevel(self.widget)
        self._tip.wm_overrideredirect(True)
        try:
            self._tip.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        self._tip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            self._tip,
            text=self.text,
            background=palette.ink,
            foreground=palette.paper,
            font=theme.FONT_SMALL,
            padx=8,
            pady=4,
            borderwidth=0,
        ).pack()

    def _hide(self, _event: Optional[tk.Event] = None) -> None:
        self._cancel_timer()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


class ToastNotification:
    """Notification discrète et temporaire (coin bas-droit de la fenêtre),
    pour les confirmations simples qui n'ont pas besoin d'un clic pour être
    refermées (contrairement aux messagebox bloquantes)."""

    def __init__(self, parent: tk.Misc, message: str, kind: str = "good", duration_ms: int = _TOAST_DURATION_MS):
        palette = theme.current_palette()
        accent_color = {"good": palette.good, "danger": palette.danger, "warn": palette.warn}.get(kind, palette.good)
        icon = {"good": "✓", "danger": "✕", "warn": "⚠"}.get(kind, "✓")

        top = tk.Toplevel(parent)
        top.wm_overrideredirect(True)
        try:
            top.wm_attributes("-topmost", True)
        except tk.TclError:
            pass

        border = tk.Frame(top, background=accent_color)
        border.pack(fill="both", expand=True)
        inner = tk.Frame(border, background=palette.surface, padx=14, pady=10)
        inner.pack(fill="both", expand=True, padx=(4, 0))

        tk.Label(
            inner, text=icon, background=palette.surface, foreground=accent_color, font=theme.FONT_BODY_BOLD
        ).pack(side="left", padx=(0, 8))
        tk.Label(
            inner,
            text=message,
            background=palette.surface,
            foreground=palette.ink,
            font=theme.FONT_BODY,
            wraplength=280,
            justify="left",
        ).pack(side="left")

        parent.update_idletasks()
        top.update_idletasks()
        try:
            x = parent.winfo_rootx() + parent.winfo_width() - top.winfo_width() - 24
            y = parent.winfo_rooty() + parent.winfo_height() - top.winfo_height() - 24
            top.wm_geometry(f"+{max(x, 0)}+{max(y, 0)}")
        except tk.TclError:
            pass

        top.after(duration_ms, lambda: top.winfo_exists() and top.destroy())


class AlertBanner(ttk.Frame):
    """Bandeau d'alerte à fort contraste (fond teinté + icône), pour les
    messages qui doivent vraiment attirer l'œil (IPP ou date manquants)."""

    def __init__(self, master: tk.Misc, text: str, kind: str = "danger"):
        palette = theme.current_palette()
        style_name = "DangerBanner.TFrame" if kind == "danger" else "WarnBanner.TFrame"
        background = palette.danger_soft if kind == "danger" else palette.warn_soft
        color = palette.danger if kind == "danger" else palette.warn
        icon = "✕" if kind == "danger" else "⚠"

        super().__init__(master, style=style_name, padding=(12, 9))
        tk.Label(self, text=icon, background=background, foreground=color, font=theme.FONT_BODY_BOLD).pack(
            side="left", padx=(0, 8)
        )
        tk.Label(
            self,
            text=text,
            background=background,
            foreground=color,
            font=theme.FONT_BODY_BOLD,
            wraplength=560,
            justify="left",
        ).pack(side="left", fill="x", expand=True)
