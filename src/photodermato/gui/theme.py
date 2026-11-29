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
    burst_a: str
    burst_b: str


PALETTE = Palette(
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
    # Repère visuel des rafales (groupes de photos rapprochées dans le
    # temps) dans la liste principale : deux teintes neutres, alternées
    # d'un groupe au suivant, volontairement distinctes de accent_soft
    # (réservée à la sélection) et des teintes good/warn/danger (qui
    # porteraient une connotation de statut hors de propos ici).
    burst_a="#EEF0F7",
    burst_b="#F3EFE4",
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
FONT_BODY: Optional[tkfont.Font] = None
FONT_BODY_BOLD: Optional[tkfont.Font] = None
FONT_HEADING: Optional[tkfont.Font] = None
FONT_MONO: Optional[tkfont.Font] = None
FONT_SMALL: Optional[tkfont.Font] = None


def init_fonts(root: tk.Misc) -> None:
    """À appeler une seule fois, juste après la création de la fenêtre
    racine (les objets Font ont besoin d'un interpréteur Tk existant)."""
    global FONT_BODY, FONT_BODY_BOLD, FONT_HEADING, FONT_MONO, FONT_SMALL
    FONT_BODY = tkfont.Font(root=root, family="Times New Roman", size=11)
    FONT_BODY_BOLD = tkfont.Font(root=root, family="Times New Roman", size=11, weight="bold")
    FONT_HEADING = tkfont.Font(root=root, family="Times New Roman", size=16, weight="bold")
    # Reste en monospace (Courier New) : utilisée pour les noms de fichier
    # et l'IPP, où l'alignement des caractères facilite la lecture — Times
    # New Roman n'étant pas une police à chasse fixe, l'utiliser ici
    # nuirait à la lisibilité plutôt que d'aider.
    FONT_MONO = tkfont.Font(root=root, family="Courier New", size=10)
    FONT_SMALL = tkfont.Font(root=root, family="Times New Roman", size=10)


def current_palette() -> Palette:
    return PALETTE


def apply_theme(root: tk.Tk) -> ttk.Style:
    """Applique la palette et la typographie à toute l'application. Thème
    unique (pas de bascule clair/sombre) pour garder l'interface simple."""
    palette = PALETTE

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

    # Même apparence que Link.TButton (s'intègre dans la même barre
    # d'actions rapides), mais en rouge : pour une action destructrice
    # (suppression définitive) qui doit rester visuellement distincte des
    # actions de tri/sélection ordinaires juste à côté.
    style.configure("DangerLink.TButton", background=palette.paper, foreground=palette.danger, borderwidth=0, padding=(2, 2))
    style.map("DangerLink.TButton", background=[("active", palette.paper)])

    style.configure("Toolbar.TFrame", background=palette.surface_muted)
    style.configure("SelectionBar.TFrame", background=palette.paper)

    # Lignes de la liste principale : fond plat, sans bordure ni relief.
    style.configure("Row.TFrame", background=palette.paper, borderwidth=0, relief="flat")
    style.configure("RowSelected.TFrame", background=palette.accent_soft, borderwidth=0, relief="flat")
    # Repère visuel des rafales (voir _recompute_burst_membership dans
    # main.py) : deux teintes alternées d'un groupe de photos rapprochées
    # au suivant, pour les distinguer d'un coup d'œil avant même de
    # cliquer sur « Trouver une rafale ». Priorité à RowSelected.TFrame
    # dès qu'une photo du groupe est cochée.
    style.configure("Burst1.TFrame", background=palette.burst_a, borderwidth=0, relief="flat")
    style.configure("Burst2.TFrame", background=palette.burst_b, borderwidth=0, relief="flat")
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

    style.configure("TCheckbutton", background=palette.paper, foreground=palette.ink, font=FONT_BODY)
    style.map(
        "TCheckbutton",
        # L'état ttk "selected" ici correspond à "case cochée" (pas à notre
        # style RowSelected.TFrame) : sans ce map explicite, le thème clam
        # retombe sur un fond clair par défaut.
        background=[("selected", palette.accent_soft), ("!selected", palette.paper)],
        foreground=[("selected", palette.ink), ("disabled", palette.muted)],
    )
    style.configure(
        "TCombobox", fieldbackground=palette.surface, foreground=palette.ink, background=palette.surface
    )
    style.configure(
        "TScrollbar", background=palette.surface_muted, troughcolor=palette.paper, bordercolor=palette.line
    )
    style.configure("TLabelframe", background=palette.paper, bordercolor=palette.line)
    style.configure("TLabelframe.Label", background=palette.paper, foreground=palette.muted, font=FONT_BODY_BOLD)
    style.configure(
        "TProgressbar", background=palette.accent, troughcolor=palette.surface_muted, bordercolor=palette.line
    )

    return style
