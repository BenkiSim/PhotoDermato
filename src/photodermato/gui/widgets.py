from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps, ImageTk

from . import theme

logger = logging.getLogger(__name__)

_TOOLTIP_DELAY_MS = 500
_TOAST_DURATION_MS = 3200
_HOVER_PREVIEW_DELAY_MS = 250
_HOVER_PREVIEW_MAX_SIZE = (520, 520)


def _new_popup(master: tk.Misc) -> tk.Toplevel:
    """Toplevel sans décoration, caché tant que sa position finale n'est
    pas fixée. Sans ce `withdraw` initial, la fenêtre apparaît d'abord à
    l'emplacement par défaut de Tk (souvent sous le curseur) avant d'être
    déplacée : sur un popup lié à <Enter>/<Leave>, ce bref passage sous le
    curseur déclenche un <Leave> sur le widget survolé, qui referme le
    popup, qui redéclenche <Enter>... une boucle de clignotement infinie."""
    win = tk.Toplevel(master)
    win.withdraw()
    win.wm_overrideredirect(True)
    try:
        win.wm_attributes("-topmost", True)
    except tk.TclError:
        pass
    return win


def _place_popup(win: tk.Toplevel, x: int, y: int) -> None:
    win.update_idletasks()
    win.wm_geometry(f"+{max(x, 0)}+{max(y, 0)}")
    win.deiconify()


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
        self._tip = _new_popup(self.widget)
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
        x = self.widget.winfo_rootx() + 8
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        _place_popup(self._tip, x, y)

    def _hide(self, _event: Optional[tk.Event] = None) -> None:
        self._cancel_timer()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


class HoverPreview:
    """Aperçu agrandi d'une photo affiché dès le survol (sans clic), pour
    vérifier rapidement son contenu en parcourant la liste. Un léger délai
    évite de décoder une image à chaque fois que la souris ne fait que
    passer au-dessus en descendant la liste."""

    def __init__(self, widget: tk.Widget, path: Path):
        self.widget = widget
        self.path = path
        self._after_id: Optional[str] = None
        self._win: Optional[tk.Toplevel] = None
        self._image_ref: Optional[ImageTk.PhotoImage] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: tk.Event) -> None:
        self._cancel_timer()
        self._after_id = self.widget.after(_HOVER_PREVIEW_DELAY_MS, self._show)

    def _cancel_timer(self) -> None:
        if self._after_id is not None:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self) -> None:
        if self._win is not None or not self.widget.winfo_exists():
            return
        try:
            with Image.open(self.path) as img:
                # Décodage direct à taille réduite (beaucoup plus rapide
                # qu'un décodage plein format suivi d'un redimensionnement,
                # important pour rester fluide sur des photos de smartphone
                # haute résolution).
                img.draft("RGB", _HOVER_PREVIEW_MAX_SIZE)
                img = ImageOps.exif_transpose(img)
                img.thumbnail(_HOVER_PREVIEW_MAX_SIZE)
                self._image_ref = ImageTk.PhotoImage(img)
        except Exception as exc:
            logger.warning("Impossible de générer l'aperçu au survol pour %s : %s", self.path, exc)
            return

        palette = theme.current_palette()
        self._win = _new_popup(self.widget)
        border = tk.Frame(self._win, background=palette.line, padx=1, pady=1)
        border.pack()
        tk.Label(border, image=self._image_ref, background=palette.surface).pack()

        self._win.update_idletasks()
        win_w = self._win.winfo_reqwidth()
        win_h = self._win.winfo_reqheight()
        screen_w = self.widget.winfo_screenwidth()
        screen_h = self.widget.winfo_screenheight()

        x = self.widget.winfo_rootx() + self.widget.winfo_width() + 16
        if x + win_w > screen_w:
            x = max(0, self.widget.winfo_rootx() - win_w - 16)
        y = self.widget.winfo_rooty()
        if y + win_h > screen_h:
            y = max(0, screen_h - win_h - 10)
        _place_popup(self._win, x, y)

    def _hide(self, _event: Optional[tk.Event] = None) -> None:
        self._cancel_timer()
        if self._win is not None:
            self._win.destroy()
            self._win = None
        self._image_ref = None


class ToastNotification:
    """Notification discrète et temporaire (coin bas-droit de la fenêtre),
    pour les confirmations simples qui n'ont pas besoin d'un clic pour être
    refermées (contrairement aux messagebox bloquantes)."""

    def __init__(self, parent: tk.Misc, message: str, kind: str = "good", duration_ms: int = _TOAST_DURATION_MS):
        palette = theme.current_palette()
        accent_color = {"good": palette.good, "danger": palette.danger, "warn": palette.warn}.get(kind, palette.good)
        icon = {"good": "✓", "danger": "✕", "warn": "⚠"}.get(kind, "✓")

        top = _new_popup(parent)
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
            x = parent.winfo_rootx() + parent.winfo_width() - top.winfo_reqwidth() - 24
            y = parent.winfo_rooty() + parent.winfo_height() - top.winfo_reqheight() - 24
            _place_popup(top, x, y)
        except tk.TclError:
            top.deiconify()

        top.after(duration_ms, lambda: top.winfo_exists() and top.destroy())
