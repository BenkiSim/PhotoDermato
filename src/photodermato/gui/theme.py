from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from tkinter import ttk
from typing import Optional


@dataclass(frozen=True)
class Palette:
    ink: str
    paper: str
    surface: str
    surface_muted: str
    line: str
    muted: str
    accent: str
    accent_strong: str
    accent_soft: str
    accent_ink: str
    good: str
    good_soft: str
    warn: str
    warn_soft: str
    danger: str
    danger_soft: str


LIGHT = Palette(
    ink="#1B211F",
    paper="#F7F4EF",
    surface="#FFFFFF",
    surface_muted="#EFEBE3",
    line="#E1DCD0",
    muted="#716C61",
    accent="#1E7C74",
    accent_strong="#155F59",
    accent_soft="#E2F1EE",
    accent_ink="#FFFFFF",
    good="#2E7D46",
    good_soft="#E7F3E9",
    warn="#A8671E",
    warn_soft="#F7ECDC",
    danger="#AE3B32",
    danger_soft="#F8E7E4",
)

DARK = Palette(
    ink="#EAE6DD",
    paper="#12191A",
    surface="#1A2322",
    surface_muted="#212B29",
    line="#2B3634",
    muted="#98A29C",
    accent="#49B0A4",
    accent_strong="#6BC4B9",
    accent_soft="#1C3230",
    accent_ink="#052220",
    good="#5FBF7E",
    good_soft="#1C3324",
    warn="#D79A4B",
    warn_soft="#3A2E1C",
    danger="#E17A70",
    danger_soft="#3A211E",
)

# Palette réservée aux pastilles de catégorie de tags (distincte de la
# couleur d'accent, pour ne pas la confondre avec la sélection/les actions
# principales). Attribuée dans l'ordre d'apparition des catégories, en
# boucle si le fichier tags.txt en définit plus que la palette n'en a.
CATEGORY_PALETTE = [
    "#7B5CA6",  # violet - inflammatoire
    "#AE3B32",  # rouge - infectieux
    "#3E6E8E",  # bleu - vasculaire / pigmentaire
    "#A8671E",  # ambre - tumeurs
    "#3F7D5C",  # vert - génodermatoses
    "#A44768",  # rose - auto-immun
    "#6B6B3F",  # olive - cheveux / ongles
    "#8A8578",  # gris chaud - autres
]


def assign_category_colors(categories: list[str]) -> dict[str, str]:
    """Attribue une couleur stable à chaque catégorie, dans l'ordre de
    première apparition (donc reproductible d'un lancement à l'autre tant
    que l'ordre des sections de tags.txt ne change pas)."""
    colors: dict[str, str] = {}
    for category in categories:
        if category not in colors:
            colors[category] = CATEGORY_PALETTE[len(colors) % len(CATEGORY_PALETTE)]
    return colors


# -- polices --------------------------------------------------------------
# Objets Font nommés et partagés entre tous les widgets : changer leur
# taille via set_scale() met à jour l'affichage instantanément, sans
# reconstruire l'interface (bouton "taille du texte").
_SCALES = {"small": 0.88, "normal": 1.0, "large": 1.18}
_BASE_SIZES = {"body": 10, "heading": 15, "mono": 10, "small": 9}

FONT_BODY: Optional[tkfont.Font] = None
FONT_BODY_BOLD: Optional[tkfont.Font] = None
FONT_HEADING: Optional[tkfont.Font] = None
FONT_MONO: Optional[tkfont.Font] = None
FONT_SMALL: Optional[tkfont.Font] = None

_current_scale_name = "normal"
_current_palette: Palette = LIGHT


def init_fonts(root: tk.Misc) -> None:
    """À appeler une seule fois, juste après la création de la fenêtre
    racine (les objets Font ont besoin d'un interpréteur Tk existant)."""
    global FONT_BODY, FONT_BODY_BOLD, FONT_HEADING, FONT_MONO, FONT_SMALL
    FONT_BODY = tkfont.Font(root=root, family="TkDefaultFont", size=_BASE_SIZES["body"])
    FONT_BODY_BOLD = tkfont.Font(root=root, family="TkDefaultFont", size=_BASE_SIZES["body"], weight="bold")
    FONT_HEADING = tkfont.Font(root=root, family="TkDefaultFont", size=_BASE_SIZES["heading"], weight="bold")
    FONT_MONO = tkfont.Font(root=root, family="Courier New", size=_BASE_SIZES["mono"])
    FONT_SMALL = tkfont.Font(root=root, family="TkDefaultFont", size=_BASE_SIZES["small"])
    set_scale("normal")


def set_scale(name: str) -> None:
    """Ajuste la taille de tous les textes de l'application (bouton
    A-/A/A+ de la barre d'outils)."""
    global _current_scale_name
    if name not in _SCALES or FONT_BODY is None:
        return
    _current_scale_name = name
    factor = _SCALES[name]
    for font_obj, base_key in (
        (FONT_BODY, "body"),
        (FONT_BODY_BOLD, "body"),
        (FONT_HEADING, "heading"),
        (FONT_MONO, "mono"),
        (FONT_SMALL, "small"),
    ):
        if font_obj is not None:
            font_obj.configure(size=max(7, round(_BASE_SIZES[base_key] * factor)))


def current_scale() -> str:
    return _current_scale_name


def current_palette() -> Palette:
    return _current_palette


def apply_theme(root: tk.Tk, dark: bool) -> ttk.Style:
    """(Ré)applique la palette claire ou sombre à toute l'application. Peut
    être appelée à nouveau à tout moment (bascule jour/nuit) : les widgets
    existants utilisant les styles nommés ci-dessous se mettent à jour
    immédiatement."""
    global _current_palette
    palette = DARK if dark else LIGHT
    _current_palette = palette

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    root.configure(background=palette.paper)

    style.configure(".", background=palette.paper, foreground=palette.ink, font=FONT_BODY)
    style.configure("TFrame", background=palette.paper)
    style.configure("TLabel", background=palette.paper, foreground=palette.ink, font=FONT_BODY)
    style.configure(
        "TButton",
        font=FONT_BODY_BOLD,
        padding=(10, 6),
        background=palette.surface,
        foreground=palette.ink,
        bordercolor=palette.line,
        focusthickness=0,
        relief="flat",
    )
    style.map(
        "TButton",
        background=[("active", palette.surface_muted), ("disabled", palette.surface_muted)],
        foreground=[("disabled", palette.muted)],
    )

    style.configure("Primary.TButton", background=palette.accent, foreground=palette.accent_ink)
    style.map(
        "Primary.TButton",
        background=[("active", palette.accent_strong), ("disabled", palette.surface_muted)],
    )

    style.configure("Warn.TButton", background=palette.surface, foreground=palette.warn, bordercolor=palette.warn)
    style.map("Warn.TButton", background=[("active", palette.warn_soft)])

    style.configure("Link.TButton", background=palette.paper, foreground=palette.accent_strong, borderwidth=0, padding=(2, 2))
    style.map("Link.TButton", background=[("active", palette.paper)])

    style.configure("Toolbar.TFrame", background=palette.surface_muted)
    style.configure("SelectionBar.TFrame", background=palette.paper)
    style.configure("Card.TFrame", background=palette.surface, bordercolor=palette.line, relief="solid", borderwidth=1)
    style.configure(
        "Selected.TFrame", background=palette.accent_soft, bordercolor=palette.accent, relief="solid", borderwidth=2
    )
    style.configure("Hover.TFrame", background=palette.surface, bordercolor=palette.muted, relief="solid", borderwidth=1)
    style.configure("DangerBanner.TFrame", background=palette.danger_soft)
    style.configure("WarnBanner.TFrame", background=palette.warn_soft)
    style.configure("Preview.TFrame", background=palette.surface_muted)

    style.configure("Muted.TLabel", background=palette.paper, foreground=palette.muted, font=FONT_SMALL)
    style.configure("MutedSurface.TLabel", background=palette.surface, foreground=palette.muted, font=FONT_SMALL)
    style.configure("Heading.TLabel", background=palette.paper, font=FONT_HEADING, foreground=palette.ink)
    style.configure("Good.TLabel", background=palette.paper, foreground=palette.good, font=FONT_BODY_BOLD)
    style.configure("Danger.TLabel", background=palette.paper, foreground=palette.danger, font=FONT_BODY_BOLD)
    style.configure("Mono.TLabel", background=palette.paper, font=FONT_MONO, foreground=palette.ink)
    style.configure("MonoAccent.TLabel", background=palette.accent_soft, font=FONT_MONO, foreground=palette.accent_strong)
    style.configure("DayHeader.TLabel", background=palette.paper, font=FONT_BODY_BOLD, foreground=palette.ink)
    style.configure("DayCount.TLabel", background=palette.paper, font=FONT_SMALL, foreground=palette.muted)

    style.configure(
        "TEntry",
        fieldbackground=palette.surface,
        foreground=palette.ink,
        bordercolor=palette.line,
        insertcolor=palette.ink,
    )
    style.configure("Valid.TEntry", fieldbackground=palette.good_soft, bordercolor=palette.good)
    style.configure("Invalid.TEntry", fieldbackground=palette.danger_soft, bordercolor=palette.danger)

    style.configure("TCheckbutton", background=palette.surface, foreground=palette.ink, font=FONT_BODY)
    style.map(
        "TCheckbutton",
        # L'état ttk "selected" ici correspond à "case cochée" (pas à notre
        # style Selected.TFrame) : sans ce map explicite, le thème clam
        # retombe sur un fond clair par défaut même en thème sombre.
        background=[("selected", palette.accent_soft), ("!selected", palette.surface)],
        foreground=[("selected", palette.ink), ("disabled", palette.muted)],
    )
    style.configure(
        "TCombobox", fieldbackground=palette.surface, foreground=palette.ink, background=palette.surface
    )
    style.configure("Horizontal.TScale", background=palette.surface_muted)
    style.configure(
        "TScrollbar", background=palette.surface_muted, troughcolor=palette.paper, bordercolor=palette.line
    )
    style.configure("TLabelframe", background=palette.paper, bordercolor=palette.line)
    style.configure("TLabelframe.Label", background=palette.paper, foreground=palette.muted, font=FONT_BODY_BOLD)
    style.configure(
        "TProgressbar", background=palette.accent, troughcolor=palette.surface_muted, bordercolor=palette.line
    )
    style.configure("TNotebook", background=palette.paper, bordercolor=palette.line)

    return style
