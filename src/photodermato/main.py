from __future__ import annotations

import argparse
import logging
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from PIL import Image, ImageOps, ImageTk

from . import exif_utils, os_utils
from .config import load_config
from .gui import theme
from .gui.confirmation_window import ConfirmationWindow
from .gui.image_viewer import ImageViewerWindow
from .gui.widgets import HoverPreview, ToastNotification, Tooltip
from .incoming_scanner import IncomingScanner
from .logging_config import setup_logging
from .session import Session, build_session

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = (56, 56)
DRAG_THRESHOLD_PX = 3
SEARCH_DEBOUNCE_MS = 150
BURST_GAP_MINUTES = 5
THUMBNAIL_BATCH_SIZE = 25
_MONTHS_FR = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]
_SORT_OPTIONS = ["Date de prise de vue", "Nom de fichier", "Ordre d'arrivée"]
_SORT_KEYS = {"Date de prise de vue": "date", "Nom de fichier": "name", "Ordre d'arrivée": "arrival"}


def _format_day_label(day: date) -> str:
    today = date.today()
    if day == today:
        return "Aujourd'hui"
    if day == today - timedelta(days=1):
        return "Hier"
    return f"{day.day} {_MONTHS_FR[day.month - 1]} {day.year}"


class App:
    """Fenêtre principale permanente : affiche en continu les photos du
    dossier entrant, permet de les sélectionner à la souris et de créer une
    session manuellement à partir de la sélection (aucun regroupement
    automatique)."""

    def __init__(self, config_path: str):
        self.config = load_config(config_path)
        setup_logging(self.config)
        self.config.incoming_folder.mkdir(parents=True, exist_ok=True)

        self.scanner = IncomingScanner(
            self.config.incoming_folder, self.config.image_extensions, self.config.stability_checks
        )
        self._ordered_paths: list[Path] = []
        self._selected_vars: dict[Path, tk.IntVar] = {}
        self._cells: dict[Path, ttk.Frame] = {}
        self._thumbnail_refs: dict[Path, ImageTk.PhotoImage] = {}
        self._capture_dt_cache: dict[Path, Optional[datetime]] = {}
        self._day_header_widgets: list[tk.Widget] = []
        self._current_dialog: Optional[ConfirmationWindow] = None
        self._drag_start: Optional[tuple[float, float]] = None
        self._drag_active = False
        self._sort_key = "date"
        self._last_refresh: Optional[datetime] = None
        self._search_after_id: Optional[str] = None
        self._refresh_after_id: Optional[str] = None
        self._pending_new_paths: list[Path] = []
        self._thumbnail_batch_after_id: Optional[str] = None

        self.root = tk.Tk()
        theme.init_fonts(self.root)
        theme.apply_theme(self.root)
        self.root.title("PhotoDermato — dossier entrant")
        self.root.geometry("980x760")

        self._build_widgets()
        self._refresh_incoming()

    def run(self) -> None:
        logger.info("PhotoDermato démarré (tri manuel).")
        self.root.mainloop()

    # -- construction -------------------------------------------------
    def _build_widgets(self) -> None:
        toolbar = ttk.Frame(self.root, padding=10, style="Toolbar.TFrame")
        toolbar.pack(fill="x")

        open_incoming_btn = ttk.Button(toolbar, text="📂 Dossier entrant", command=self._open_incoming_folder)
        open_incoming_btn.pack(side="left")
        Tooltip(open_incoming_btn, "Ouvrir le dossier surveillé dans l'explorateur de fichiers")
        open_shared_btn = ttk.Button(toolbar, text="🗂 Dossier partagé", command=self._open_shared_folder)
        open_shared_btn.pack(side="left", padx=(8, 0))
        Tooltip(open_shared_btn, "Ouvrir le dossier de destination des sessions validées")

        refresh_btn = ttk.Button(toolbar, text="🔄 Actualiser", command=self._manual_refresh)
        refresh_btn.pack(side="left", padx=(8, 0))
        Tooltip(refresh_btn, "Revérifier le dossier entrant tout de suite, sans attendre le prochain cycle")

        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_a: self._schedule_relayout())
        search_frame = ttk.Frame(toolbar)
        search_frame.pack(side="left", fill="x", expand=True, padx=(14, 0))
        ttk.Label(search_frame, text="🔎", style="MutedSurface.TLabel").pack(side="left", padx=(0, 4))
        search_entry = ttk.Entry(search_frame, textvariable=self._search_var)
        search_entry.pack(side="left", fill="x", expand=True)
        Tooltip(search_entry, "Filtrer par nom de fichier")

        def _focus_search(_e: tk.Event) -> str:
            search_entry.focus_set()
            return "break"

        self.root.bind("<Control-f>", _focus_search)
        self.root.bind("<Command-f>", _focus_search)

        self._sort_var = tk.StringVar(value=_SORT_OPTIONS[0])
        sort_combo = ttk.Combobox(
            toolbar, textvariable=self._sort_var, values=_SORT_OPTIONS, state="readonly", width=20
        )
        sort_combo.pack(side="left", padx=(10, 0))
        sort_combo.bind("<<ComboboxSelected>>", self._on_sort_changed)
        Tooltip(sort_combo, "Trier les photos affichées")

        selection_bar = ttk.Frame(self.root, padding=(10, 6), style="SelectionBar.TFrame")
        selection_bar.pack(fill="x")
        quick = ttk.Frame(selection_bar, style="SelectionBar.TFrame")
        quick.pack(side="left")
        ttk.Button(quick, text="Tout sélectionner", style="Link.TButton", command=self._select_all_visible).pack(
            side="left"
        )
        ttk.Label(quick, text=" · ", style="Muted.TLabel").pack(side="left")
        ttk.Button(quick, text="Aucune", style="Link.TButton", command=self._select_none).pack(side="left")
        ttk.Label(quick, text=" · ", style="Muted.TLabel").pack(side="left")
        ttk.Button(quick, text="Inverser", style="Link.TButton", command=self._invert_selection_visible).pack(
            side="left"
        )
        ttk.Label(
            selection_bar, text="Astuce : cliquez-glissez pour sélectionner plusieurs photos à la fois",
            style="Muted.TLabel",
        ).pack(side="right")

        # Barre de suggestions de rafales : masquée tant qu'aucune rafale
        # (photos rapprochées dans le temps, pas encore toutes cochées)
        # n'est détectée. Recalculée à chaque changement de sélection ou de
        # mise en page (voir _update_burst_suggestions).
        self._burst_bar = ttk.Frame(self.root, padding=(10, 4), style="SelectionBar.TFrame")

        content = ttk.Frame(self.root)
        content.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._content_frame = content

        self._canvas = tk.Canvas(content, highlightthickness=0, background=theme.current_palette().paper)
        scrollbar = ttk.Scrollbar(content, orient="vertical", command=self._canvas.yview)
        self._grid_frame = ttk.Frame(self._canvas)
        self._grid_frame.columnconfigure(0, weight=1)
        self._grid_frame.bind(
            "<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        )
        canvas_window = self._canvas.create_window((0, 0), window=self._grid_frame, anchor="nw")
        # Les lignes (sticky="ew") s'étirent sur toute la largeur affichée,
        # pas seulement sur la largeur de leur contenu : la surbrillance de
        # sélection couvre alors toute la ligne, et le glisser-déposer
        # fonctionne aussi dans l'espace vide à droite.
        self._canvas.bind("<Configure>", lambda e: self._canvas.itemconfigure(canvas_window, width=e.width))
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        for widget in (self._canvas, self._grid_frame):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)
            # Défilement à la molette/au trackpad (auparavant seule la barre
            # de défilement à la souris fonctionnait).
            widget.bind("<MouseWheel>", self._on_mousewheel)
            widget.bind("<Button-4>", lambda _e: self._canvas.yview_scroll(-1, "units"))
            widget.bind("<Button-5>", lambda _e: self._canvas.yview_scroll(1, "units"))

        self._empty_label = ttk.Label(
            self._grid_frame,
            text=(
                "Aucune photo pour le moment.\n"
                "Déposez vos photos dans le dossier entrant surveillé :\n"
                f"{self.config.incoming_folder}"
            ),
            padding=30,
            justify="center",
            style="Muted.TLabel",
        )
        self._empty_label.grid(row=0, column=0)

        bottom = ttk.Frame(self.root, padding=10, style="Toolbar.TFrame")
        bottom.pack(fill="x")
        self._selection_label = ttk.Label(bottom, text="0 photo(s) au total", style="MutedSurface.TLabel")
        self._selection_label.pack(side="left")
        self._create_session_btn = ttk.Button(
            bottom,
            text="Créer une session avec la sélection",
            style="Primary.TButton",
            command=self._create_session_from_selection,
        )
        self._create_session_btn.pack(side="right")

    def _on_mousewheel(self, event: tk.Event) -> None:
        # event.delta : multiples de 120 sous Windows, valeurs plus fines
        # (souvent ±1) au trackpad macOS — dans les deux cas, un pas d'écran
        # par événement donne un défilement fluide et prévisible.
        self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _on_sort_changed(self, _event: tk.Event) -> None:
        self._sort_key = _SORT_KEYS.get(self._sort_var.get(), "date")
        self._relayout()

    def _schedule_relayout(self) -> None:
        # Évite de recalculer toute la mise en page à chaque frappe pendant
        # une saisie rapide dans la recherche.
        if self._search_after_id is not None:
            self.root.after_cancel(self._search_after_id)
        self._search_after_id = self.root.after(SEARCH_DEBOUNCE_MS, self._relayout)

    # -- dossiers -------------------------------------------------------
    def _open_incoming_folder(self) -> None:
        self._open_folder(self.config.incoming_folder)

    def _open_shared_folder(self) -> None:
        self._open_folder(self.config.shared_folder)

    def _open_folder(self, path: Path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            os_utils.open_path(path)
        except Exception as exc:
            logger.error("Impossible d'ouvrir le dossier %s : %s", path, exc)
            messagebox.showerror("Erreur", f"Impossible d'ouvrir le dossier :\n{path}", parent=self.root)

    # -- sélection rapide -------------------------------------------------
    def _select_all_visible(self) -> None:
        for path in self._filtered_paths():
            self._selected_vars[path].set(1)

    def _select_none(self) -> None:
        for var in self._selected_vars.values():
            var.set(0)

    def _invert_selection_visible(self) -> None:
        for path in self._filtered_paths():
            var = self._selected_vars[path]
            var.set(0 if var.get() else 1)

    def _compute_time_clusters(self) -> list[list[Path]]:
        """Regroupe les photos actuellement affichées (recherche/filtre
        appliqué) dont la date de prise de vue est connue, par rafales :
        chaque groupe rassemble des photos prises à moins de
        BURST_GAP_MINUTES d'intervalle les unes des autres."""
        dated = sorted(
            (p for p in self._filtered_paths() if self._capture_dt_cache.get(p) is not None),
            key=lambda p: self._capture_dt_cache[p],
        )
        gap = timedelta(minutes=BURST_GAP_MINUTES)
        clusters: list[list[Path]] = []
        current: list[Path] = []
        prev_dt: Optional[datetime] = None
        for path in dated:
            dt = self._capture_dt_cache[path]
            if prev_dt is not None and dt - prev_dt > gap:
                clusters.append(current)
                current = []
            current.append(path)
            prev_dt = dt
        if current:
            clusters.append(current)
        return clusters

    def _update_burst_suggestions(self) -> None:
        """Propose automatiquement de présélectionner les rafales détectées
        (photos rapprochées dans le temps) qui ne sont pas encore
        entièrement cochées. Un clic sur une suggestion coche toutes les
        photos de cette rafale, prêtes pour "Créer une session"."""
        for widget in self._burst_bar.winfo_children():
            widget.destroy()

        suggestions = [
            cluster
            for cluster in self._compute_time_clusters()
            if len(cluster) >= 2 and any(not self._selected_vars[p].get() for p in cluster)
        ]

        if not suggestions:
            self._burst_bar.pack_forget()
            return

        ttk.Label(self._burst_bar, text="📎 Rafales détectées : ", style="Muted.TLabel").pack(side="left")
        for cluster in suggestions[:6]:  # au-delà, la barre deviendrait illisible
            dt = self._capture_dt_cache[cluster[0]]
            day = _format_day_label(dt.date())
            label = f"{day} {dt:%H:%M} · {len(cluster)} photos"
            btn = ttk.Button(
                self._burst_bar, text=label, style="Link.TButton",
                command=lambda c=cluster: self._select_cluster(c),
            )
            btn.pack(side="left", padx=(0, 10))
            Tooltip(btn, "Cliquer pour cocher les photos de cette rafale")

        self._burst_bar.pack(fill="x", before=self._content_frame)

    def _select_cluster(self, cluster: list[Path]) -> None:
        for path in cluster:
            self._selected_vars[path].set(1)

    # -- sélection par glisser-déposer -------------------------------------
    # La sélection est mise à jour en direct pendant le glissement (et non
    # affichée via un rectangle dessiné sur le Canvas) : dans Tkinter, une
    # fenêtre encapsulée dans un Canvas (nos vignettes) est toujours rendue
    # au-dessus de ce qui y est dessiné, donc un rectangle de sélection y
    # resterait invisible dès qu'il passe sous une photo. Surligner
    # directement les cases concernées évite le problème et donne un
    # retour visuel immédiat.
    def _grid_relative_point(self, event: tk.Event) -> tuple[float, float]:
        return (
            event.x_root - self._grid_frame.winfo_rootx(),
            event.y_root - self._grid_frame.winfo_rooty(),
        )

    def _on_drag_start(self, event: tk.Event) -> None:
        self._drag_start = self._grid_relative_point(event)
        self._drag_active = False

    def _on_drag_motion(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        x1, y1 = self._grid_relative_point(event)
        if not self._drag_active:
            if abs(x1 - x0) < DRAG_THRESHOLD_PX and abs(y1 - y0) < DRAG_THRESHOLD_PX:
                return  # simple clic, pas encore un glisser
            self._drag_active = True
        self._apply_drag_selection(x0, y0, x1, y1)

    def _on_drag_end(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        if self._drag_active:
            x0, y0 = self._drag_start
            x1, y1 = self._grid_relative_point(event)
            self._apply_drag_selection(x0, y0, x1, y1)
        self._drag_start = None
        self._drag_active = False

    def _apply_drag_selection(self, x0: float, y0: float, x1: float, y1: float) -> None:
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        for path in self._ordered_paths:
            cell = self._cells[path]
            if not cell.winfo_ismapped():
                continue  # masquée par un filtre de recherche : ne pas la (dé)sélectionner
            cx0, cy0 = cell.winfo_x(), cell.winfo_y()
            cx1, cy1 = cx0 + cell.winfo_width(), cy0 + cell.winfo_height()
            intersects = cx0 < right and cx1 > left and cy0 < bottom and cy1 > top
            self._selected_vars[path].set(1 if intersects else 0)

    # -- rafraîchissement du dossier entrant -----------------------------
    def _manual_refresh(self) -> None:
        """Revérifie le dossier entrant immédiatement (bouton "Actualiser"),
        sans attendre le prochain cycle automatique."""
        if self._refresh_after_id is not None:
            self.root.after_cancel(self._refresh_after_id)
            self._refresh_after_id = None
        self._refresh_incoming()

    def _refresh_incoming(self) -> None:
        try:
            new_paths = self.scanner.poll_new_stable_files()
            candidates = self.scanner.last_candidates
        except Exception:
            logger.exception("Erreur pendant le rafraîchissement du dossier entrant.")
            candidates, new_paths = set(), []

        # Reprogrammé tout de suite : le traitement des nouvelles photos
        # ci-dessous peut être étalé sur plusieurs cycles d'événements (voir
        # _process_thumbnail_batch) sans retarder la prochaine vérification
        # du dossier entrant.
        self._refresh_after_id = self.root.after(
            max(1, self.config.poll_interval_seconds) * 1000, self._refresh_incoming
        )

        vanished = [p for p in self._ordered_paths if p not in candidates]
        for path in vanished:
            self._remove_thumbnail(path)

        self._last_refresh = datetime.now()

        if new_paths:
            self._pending_new_paths.extend(new_paths)
            if self._thumbnail_batch_after_id is None:
                self._process_thumbnail_batch()
        elif vanished:
            self._relayout()
        else:
            self._update_selection_count()  # rafraîchit au moins l'horodatage

    def _process_thumbnail_batch(self) -> None:
        """Ajoute les nouvelles vignettes par petits lots plutôt que toutes
        d'un coup : avec un gros import (des centaines de photos), décoder
        chaque vignette bloque un peu le fil d'exécution Tkinter — étaler le
        travail sur plusieurs passages de la boucle d'événements garde la
        fenêtre réactive (déplaçable, réactualisable) pendant le chargement,
        au lieu d'un long gel perçu comme un plantage."""
        batch = self._pending_new_paths[:THUMBNAIL_BATCH_SIZE]
        del self._pending_new_paths[:THUMBNAIL_BATCH_SIZE]
        for path in batch:
            self._add_thumbnail(path)

        if self._pending_new_paths:
            self._thumbnail_batch_after_id = self.root.after(1, self._process_thumbnail_batch)
        else:
            self._thumbnail_batch_after_id = None
            self._relayout()

    def _format_capture_dt(self, path: Path) -> str:
        dt = self._capture_dt_cache.get(path)
        if dt is not None:
            return dt.strftime("%d/%m/%Y %H:%M:%S")
        return "Date de prise de vue inconnue"

    def _bind_hover_highlight(self, date_label: tk.Label, *hover_widgets: tk.Widget) -> None:
        def on_enter(_e: tk.Event) -> None:
            palette = theme.current_palette()
            date_label.configure(font=theme.FONT_BODY_BOLD, foreground=palette.accent_strong)

        def on_leave(_e: tk.Event) -> None:
            palette = theme.current_palette()
            date_label.configure(font=theme.FONT_SMALL, foreground=palette.muted)

        for widget in hover_widgets:
            # add="+" : ne pas remplacer une éventuelle autre liaison déjà
            # posée sur ce widget (HoverPreview lie aussi <Enter>/<Leave>
            # sur la vignette).
            widget.bind("<Enter>", on_enter, add="+")
            widget.bind("<Leave>", on_leave, add="+")

    def _make_zoom_button(self, master: tk.Misc, path: Path) -> tk.Label:
        zoom_btn = tk.Label(
            master, text="🔍", background="#222222", foreground="white", cursor="hand2", padx=3
        )
        zoom_btn.bind("<Button-1>", lambda e, p=path: ImageViewerWindow(self.root, p))
        Tooltip(zoom_btn, "Cliquer pour zoomer")
        return zoom_btn

    def _add_thumbnail(self, path: Path) -> None:
        if path in self._selected_vars:
            return
        if path not in self._capture_dt_cache:
            self._capture_dt_cache[path] = exif_utils.get_capture_datetime(path)

        var = tk.IntVar(value=0)
        var.trace_add("write", lambda *_a, p=path: self._on_selection_changed(p))

        cell = self._build_list_row(path, var)

        self._selected_vars[path] = var
        self._cells[path] = cell
        self._ordered_paths.append(path)

    def _on_selection_changed(self, path: Path) -> None:
        cell = self._cells.get(path)
        if cell is not None:
            selected = bool(self._selected_vars[path].get())
            try:
                cell.configure(style="RowSelected.TFrame" if selected else "Row.TFrame")
            except tk.TclError:
                pass
        self._update_selection_count()

    def _build_list_row(self, path: Path, var: tk.IntVar) -> ttk.Frame:
        row = ttk.Frame(self._grid_frame, padding=6, style="Row.TFrame")
        draggable_widgets: list[tk.Widget] = [row]
        ttk.Checkbutton(row, variable=var).pack(side="left")

        thumb = self._load_thumbnail(path, THUMBNAIL_SIZE)
        if thumb is not None:
            self._thumbnail_refs[path] = thumb
            image_container = tk.Frame(row, background=theme.current_palette().paper)
            image_container.pack(side="left", padx=6)
            image_label = ttk.Label(image_container, image=thumb)
            image_label.pack()
            image_label.bind("<Double-Button-1>", lambda e, p=path: ImageViewerWindow(self.root, p))
            zoom_btn = self._make_zoom_button(image_container, path)
            zoom_btn.place(relx=1.0, rely=0.0, anchor="ne")
            # Aperçu agrandi au survol, sans clic (utile pour vérifier vite
            # le contenu en parcourant une longue liste).
            HoverPreview(image_label, path)
            draggable_widgets.extend([image_container, image_label])
        else:
            image_label = ttk.Label(row, text="(illisible)", width=10, anchor="center")
            image_label.pack(side="left", padx=6)
            draggable_widgets.append(image_label)

        name_label = ttk.Label(row, text=path.name, width=32, anchor="w", style="Mono.TLabel")
        name_label.pack(side="left", padx=6)
        draggable_widgets.append(name_label)

        date_label = tk.Label(
            row, text=self._format_capture_dt(path), font=theme.FONT_SMALL,
            foreground=theme.current_palette().muted, background=theme.current_palette().paper,
        )
        date_label.pack(side="left", padx=6)
        draggable_widgets.append(date_label)
        self._bind_hover_highlight(date_label, row, image_label, name_label)

        # Le glisser-déposer doit fonctionner depuis n'importe quel point de
        # la ligne (vignette, nom, date...), pas seulement le fond de la
        # ligne : chaque sous-widget est une fenêtre distincte qui ne reçoit
        # pas automatiquement les événements liés sur son parent.
        for widget in draggable_widgets:
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)
        return row

    def _remove_thumbnail(self, path: Path) -> None:
        cell = self._cells.pop(path, None)
        if cell is not None:
            cell.destroy()
        self._selected_vars.pop(path, None)
        self._thumbnail_refs.pop(path, None)
        self._capture_dt_cache.pop(path, None)
        if path in self._ordered_paths:
            self._ordered_paths.remove(path)

    # -- tri / filtrage / regroupement ------------------------------------
    def _filtered_paths(self) -> list[Path]:
        query = self._search_var.get().strip().lower()
        if not query:
            return list(self._ordered_paths)
        return [p for p in self._ordered_paths if query in p.name.lower()]

    def _date_sort_key(self, path: Path):
        dt = self._capture_dt_cache.get(path)
        if dt is None:
            return (1, 0, path.name.lower())
        seconds = dt.hour * 3600 + dt.minute * 60 + dt.second
        return (0, -dt.date().toordinal(), seconds)

    def _group_by_day(self, paths: list[Path]) -> list[tuple[Optional[date], list[Path]]]:
        groups: list[tuple[Optional[date], list[Path]]] = []
        sentinel = object()
        current_key = sentinel
        current_list: list[Path] = []
        for p in paths:
            dt = self._capture_dt_cache.get(p)
            key = dt.date() if dt is not None else None
            if key != current_key:
                if current_list:
                    groups.append((current_key if current_key is not sentinel else None, current_list))
                current_key = key
                current_list = []
            current_list.append(p)
        if current_list:
            groups.append((current_key if current_key is not sentinel else None, current_list))
        return groups

    def _make_day_header(self, day_key: Optional[date], count: int) -> ttk.Frame:
        palette = theme.current_palette()
        label = _format_day_label(day_key) if day_key is not None else "Date inconnue"
        row = ttk.Frame(self._grid_frame)
        ttk.Label(row, text=label, style="DayHeader.TLabel").pack(side="left")
        ttk.Label(row, text=f"  ·  {count} photo(s)", style="DayCount.TLabel").pack(side="left")
        sep = tk.Frame(row, height=1, background=palette.line)
        sep.pack(side="left", fill="x", expand=True, padx=(10, 0))
        return row

    def _relayout(self) -> None:
        self._search_after_id = None
        for header in self._day_header_widgets:
            header.destroy()
        self._day_header_widgets = []

        for path in self._ordered_paths:
            self._cells[path].grid_remove()

        visible = self._filtered_paths()

        if not self._ordered_paths:
            self._empty_label.grid(row=0, column=0)
            self._update_selection_count()
            return
        self._empty_label.grid_remove()

        if not visible:
            placeholder = ttk.Label(
                self._grid_frame, text="Aucune photo ne correspond à la recherche.", style="Muted.TLabel", padding=20
            )
            placeholder.grid(row=0, column=0)
            self._day_header_widgets.append(placeholder)
            self._update_selection_count()
            return

        if self._sort_key == "date":
            visible = sorted(visible, key=self._date_sort_key)
            groups = self._group_by_day(visible)
        elif self._sort_key == "name":
            visible = sorted(visible, key=lambda p: p.name.lower())
            groups = [(None, visible)]
        else:
            groups = [(None, visible)]

        row = 0
        for day_key, day_paths in groups:
            if self._sort_key == "date":
                header = self._make_day_header(day_key, len(day_paths))
                header.grid(row=row, column=0, sticky="ew", pady=(12 if row else 2, 6))
                self._day_header_widgets.append(header)
                row += 1
            for path in day_paths:
                self._cells[path].grid(row=row, column=0, sticky="ew", pady=1)
                row += 1

        self._update_selection_count()

    def _load_thumbnail(self, path: Path, size: tuple[int, int]) -> Optional[ImageTk.PhotoImage]:
        try:
            with Image.open(path) as img:
                # Décodage direct à taille réduite (bien plus rapide qu'un
                # décodage plein format suivi d'un redimensionnement) :
                # important pour rester fluide avec beaucoup de photos de
                # smartphone haute résolution dans le dossier entrant.
                img.draft("RGB", size)
                img = ImageOps.exif_transpose(img)
                img.thumbnail(size)
                return ImageTk.PhotoImage(img)
        except Exception as exc:
            logger.warning("Impossible de générer la vignette pour %s : %s", path, exc)
            return None

    def _update_selection_count(self) -> None:
        total = len(self._ordered_paths)
        count = sum(1 for var in self._selected_vars.values() if var.get())
        refresh_txt = f" · actualisé à {self._last_refresh:%H:%M:%S}" if self._last_refresh else ""
        self._selection_label.config(
            text=f"{total} photo(s) au total · {count} sélectionnée(s){refresh_txt}"
        )
        self._create_session_btn.configure(
            text=f"Créer une session avec la sélection ({count})" if count else "Créer une session avec la sélection"
        )
        self._update_burst_suggestions()

    # -- création de session ----------------------------------------------
    def _create_session_from_selection(self) -> None:
        if self._current_dialog is not None:
            messagebox.showinfo(
                "Session en cours", "Terminez d'abord la fenêtre de session déjà ouverte.", parent=self.root
            )
            return
        selected = [p for p in self._filtered_paths() if self._selected_vars[p].get()]
        if not selected:
            messagebox.showinfo(
                "Aucune sélection", "Cochez au moins une photo avant de créer une session.", parent=self.root
            )
            return

        session = build_session(selected, self.config.ipp_regex)
        self._current_dialog = ConfirmationWindow(
            self.root, session, self.config, on_resolved=self._on_session_resolved
        )

    def _on_session_resolved(self, action: str, session: Session) -> None:
        self._current_dialog = None
        if action in ("validated", "unidentified"):
            for photo in session.photos:
                self._remove_thumbnail(photo.path)
            self._relayout()
            if action == "validated":
                ToastNotification(
                    self.root, "Session créée avec succès — photos déplacées vers le dossier partagé.", kind="good"
                )
            else:
                ToastNotification(self.root, "Photos classées en non identifié.", kind="warn")
        else:
            self._update_selection_count()


def main() -> None:
    parser = argparse.ArgumentParser(description="PhotoDermato - tri des photos médicales")
    parser.add_argument("--config", default="config.json", help="Chemin vers config.json")
    args = parser.parse_args()

    app = App(args.config)
    app.run()


if __name__ == "__main__":
    main()
