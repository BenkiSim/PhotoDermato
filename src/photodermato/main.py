from __future__ import annotations

import argparse
import bisect
import hashlib
import logging
import multiprocessing
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from PIL import Image, ImageOps, ImageTk

from . import exif_utils, os_utils
from .config import load_config
from .gui import theme
from .gui.add_to_existing_window import AddToExistingWindow
from .gui.confirmation_window import ConfirmationWindow
from .gui.image_viewer import ImageViewerWindow
from .gui.widgets import ToastNotification, Tooltip
from .incoming_scanner import IncomingScanner
from .logging_config import setup_logging
from .session import Session, build_session

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = (56, 56)
DRAG_THRESHOLD_PX = 3
BURST_GAP_MINUTES = 5
# Délai maximal accordé au décodage d'une photo (vignette + date EXIF)
# avant de l'abandonner et de passer à la suivante : certains fichiers
# (énormes, corrompus, ou avec des métadonnées EXIF malformées) peuvent
# bloquer indéfiniment un décodage classique. Voir _decode_photo_worker.
THUMBNAIL_DECODE_TIMEOUT_SECONDS = 6
THUMBNAIL_POLL_MS = 30
# Nombre de photos décodées "en même temps" (chacune dans son propre
# thread de travail) : tire parti des processeurs multi-cœurs pour réduire
# le temps de chargement total d'un gros dossier entrant, sans pour autant
# créer un thread par photo d'un coup (inutile et plus lourd).
MAX_CONCURRENT_DECODES = 4
# Nombre de lignes "réellement construites" (widgets Tk) dans la liste :
# bien moins que le nombre de photos affichées, quel qu'il soit. Seules
# les lignes visibles à l'écran (+ une marge) occupent un de ces
# emplacements ; en faire défiler la liste change simplement quelle photo
# chaque emplacement affiche, au lieu de créer/détruire des widgets à
# chaque photo. C'est ce qui garde le chargement et le défilement rapides
# même avec plusieurs centaines, voire milliers, de photos accumulées.
INITIAL_ROW_POOL_SIZE = 40
INITIAL_HEADER_POOL_SIZE = 8
RENDER_BUFFER_PX = 400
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


def _thumbnail_cache_file(cache_dir: Path, path: Path) -> Optional[Path]:
    """Chemin du fichier de vignette mis en cache pour cette photo, ou None
    si son état (taille, date de modification) n'a pas pu être lu. La clé
    inclut la taille et la date de modification : si le fichier change
    (remplacé, resynchronisé...), une nouvelle clé est calculée et l'ancien
    cache est simplement ignoré plutôt qu'invalidé explicitement."""
    try:
        stat = path.stat()
    except OSError:
        return None
    key = hashlib.sha1(
        f"{path}|{stat.st_mtime_ns}|{stat.st_size}".encode("utf-8", "surrogateescape")
    ).hexdigest()
    return cache_dir / f"{key}.png"


def _decode_photo_worker(
    path: Path,
    size: tuple[int, int],
    result_queue: "queue.Queue",
    cache_dir: Optional[Path],
) -> None:
    """Exécuté dans un thread de travail séparé, jamais dans le thread
    principal (celui de Tk) : décode la vignette et lit la date de prise
    de vue EXIF d'une photo. Isole ainsi une photo anormalement longue à
    traiter (fichier énorme, corrompu, ou métadonnées EXIF malformées
    pouvant provoquer une boucle dans certaines versions de Pillow) du
    reste de l'application, qui ne se fige plus jamais en l'attendant —
    voir App._process_thumbnail_batch, qui abandonne l'attente après
    THUMBNAIL_DECODE_TIMEOUT_SECONDS et passe à la photo suivante sans
    bloquer le chargement des autres.

    Si une vignette déjà décodée pour ce fichier (même taille, même date
    de modification) existe dans le cache disque, elle est relue
    directement au lieu de redécoder la photo originale : un
    rafraîchissement ou un redémarrage répété sur un dossier entrant qui
    n'a pas beaucoup changé devient alors quasi instantané."""
    thumb_image: Optional[Image.Image] = None
    error: Optional[str] = None
    cache_file = _thumbnail_cache_file(cache_dir, path) if cache_dir is not None else None

    if cache_file is not None and cache_file.exists():
        try:
            with Image.open(cache_file) as cached:
                thumb_image = cached.convert("RGB").copy()
        except Exception:
            thumb_image = None  # cache corrompu/illisible : on retombe sur un décodage normal

    if thumb_image is not None:
        # La date EXIF n'est pas mise en cache (le format du cache reste
        # une simple image) : sa lecture seule, sans décodage des pixels,
        # reste rapide même à chaque rafraîchissement.
        capture_dt = exif_utils.get_capture_datetime(path)
        result_queue.put((path, thumb_image, capture_dt, None))
        return

    capture_dt = None
    try:
        with Image.open(path) as img:
            # Date EXIF lue sur l'objet déjà ouvert : évite d'ouvrir deux
            # fois le même fichier (une fois pour la vignette, une fois
            # pour la date), ce qui comptait double sur le disque à chaque
            # photo d'un gros import.
            capture_dt = exif_utils.capture_datetime_from_image(img)
            # Décodage direct à taille réduite (bien plus rapide qu'un
            # décodage plein format suivi d'un redimensionnement) :
            # important pour rester fluide avec beaucoup de photos de
            # smartphone haute résolution dans le dossier entrant.
            img.draft("RGB", size)
            img = ImageOps.exif_transpose(img)
            img.thumbnail(size)
            thumb_image = img.copy()  # indépendante du fichier, transmissible entre threads
    except Exception as exc:
        error = str(exc)

    if thumb_image is not None and cache_file is not None:
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            thumb_image.save(cache_file, format="PNG")
        except Exception:
            pass  # le cache est une simple optimisation, jamais bloquant

    result_queue.put((path, thumb_image, capture_dt, error))


class App:
    """Fenêtre principale permanente : affiche en continu les photos du
    dossier entrant, permet de les sélectionner à la souris et de créer une
    session manuellement à partir de la sélection (aucun regroupement
    automatique).

    La liste est "virtualisée" : quel que soit le nombre de photos
    affichées (de quelques-unes à plusieurs milliers), seul un petit
    nombre fixe de lignes est réellement construit sous forme de widgets
    Tk (voir _row_pool/_header_pool) — juste de quoi couvrir la zone
    visible à l'écran, plus une marge. Faire défiler la liste change
    simplement quelle photo chaque emplacement affiche ; ça garde le
    chargement et le défilement rapides indépendamment du nombre total de
    photos accumulées dans le dossier entrant."""

    def __init__(self, config_path: str):
        self.config = load_config(config_path)
        setup_logging(self.config)
        self.config.incoming_folder.mkdir(parents=True, exist_ok=True)

        self.scanner = IncomingScanner(
            self.config.incoming_folder, self.config.image_extensions, self.config.stability_checks
        )
        self._ordered_paths: list[Path] = []
        self._selected: dict[Path, bool] = {}
        self._thumbnail_refs: dict[Path, ImageTk.PhotoImage] = {}
        self._capture_dt_cache: dict[Path, Optional[datetime]] = {}
        self._current_dialog: Optional[ConfirmationWindow] = None
        self._drag_start: Optional[tuple[float, float]] = None
        self._drag_active = False
        self._sort_key = "date"
        # Index de la prochaine rafale à proposer (voir _find_one_burst) :
        # chaque clic remplace la sélection précédente au lieu de s'y
        # ajouter, et fait avancer ce curseur pour proposer une rafale
        # différente au clic suivant.
        self._burst_cursor = 0
        # Repère visuel : chemin -> 0/1 pour les photos appartenant à un
        # groupe de rafale (2 photos ou plus rapprochées dans le temps),
        # recalculé à chaque _relayout(). Absent du dictionnaire = photo
        # isolée, pas de teinte particulière.
        self._burst_membership: dict[Path, int] = {}
        self._last_refresh: Optional[datetime] = None
        self._pending_new_paths: list[Path] = []
        self._thumbnail_batch_after_id: Optional[str] = None
        self._load_progress_total = 0
        self._load_progress_done = 0
        self._loading = False
        self._retry_count = 0
        # Décodage des photos en attente : jusqu'à MAX_CONCURRENT_DECODES
        # threads de travail simultanés (voir _decode_photo_worker),
        # jamais dans le thread principal, pour qu'une (ou plusieurs)
        # photo(s) anormalement longue(s) à traiter ne fige(nt) jamais
        # l'interface. Chaque thread est "daemon" : même abandonné (délai
        # dépassé), il ne peut jamais empêcher l'application de se fermer.
        self._decode_result_queue: "queue.Queue" = queue.Queue()
        self._in_flight_deadlines: dict[Path, float] = {}
        self._abandoned_paths: set[Path] = set()
        # Ordre réel de découverte des photos, indépendant de l'ordre dans
        # lequel leur décodage se termine (voir _process_thumbnail_batch) :
        # utilisé par le tri "Ordre d'arrivée".
        self._arrival_seq: dict[Path, int] = {}
        self._next_arrival_seq = 0
        # Vignettes déjà décodées mises en cache sur le disque, à côté du
        # fichier de log : accélère les rafraîchissements/redémarrages
        # suivants sur un dossier entrant qui n'a pas beaucoup changé.
        self._thumbnail_cache_dir = self.config.log_file.parent / "vignettes_cache"

        # -- liste virtualisée : modèle d'affichage --------------------
        # Liste à plat de ce qui doit apparaître, dans l'ordre : soit un
        # en-tête de jour ("header", date, nombre), soit une photo
        # ("photo", chemin). Reconstruite à chaque _relayout() (recherche,
        # tri, nouvelles photos...) ; c'est une opération légère (pas de
        # création de widgets), rapide même avec des milliers de photos.
        self._display_rows: list[tuple] = []
        self._display_row_tops: list[int] = []
        self._display_total_height = 0
        self._path_to_slot: dict[Path, dict] = {}
        self._row_pool: list[dict] = []
        self._header_pool: list[dict] = []
        self._row_height = 1
        self._header_height = 1

        self.root = tk.Tk()
        # Filet de sécurité : par défaut, une erreur survenant pendant un
        # rafraîchissement de l'interface (n'importe quelle fenêtre, y
        # compris la fenêtre de session) n'est écrite que sur la console —
        # invisible si le terminal n'est pas surveillé — et jamais dans le
        # fichier de log. En la faisant aussi passer par `logger`, elle
        # reste retrouvable après coup, et l'application continue de
        # tourner au lieu de laisser l'incident totalement silencieux.
        self.root.report_callback_exception = self._on_tk_callback_exception
        theme.init_fonts(self.root)
        theme.apply_theme(self.root)
        self.root.title("PhotoDermato — dossier entrant")
        self.root.geometry("980x760")

        self._build_widgets()
        # Pas de scan automatique au démarrage ni en continu : avec un
        # dossier entrant qui a accumulé beaucoup de photos, ça pouvait
        # donner l'impression d'un chargement infini dès l'ouverture. La
        # fenêtre s'ouvre donc instantanément, vide, et c'est le bouton
        # "Actualiser" qui déclenche (et lui seul) la vérification du
        # dossier, avec une barre de progression pendant le chargement.

    def run(self) -> None:
        logger.info("PhotoDermato démarré (tri manuel).")
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            # Interruption depuis le terminal (Ctrl+C) : fermeture propre
            # plutôt qu'une trace d'erreur brute et un code de sortie non
            # nul, alors qu'il ne s'agit pas d'un vrai plantage.
            logger.info("Interruption reçue, fermeture de PhotoDermato.")

    def _on_tk_callback_exception(self, exc, val, tb) -> None:
        """Remplace le comportement par défaut de Tkinter (qui se contente
        d'écrire la trace sur la console) pour toute erreur survenant
        pendant le traitement d'un événement de l'interface — quelle que
        soit la fenêtre concernée, y compris une fenêtre de session : la
        trace complète est aussi journalisée dans le fichier de log (utile
        pour diagnostiquer un incident après coup), et l'application
        continue de fonctionner au lieu de s'arrêter brutalement."""
        logger.error("Erreur interne pendant un rafraîchissement de l'interface.", exc_info=(exc, val, tb))
        try:
            ToastNotification(
                self.root,
                "Une erreur interne est survenue et a été journalisée ; l'application continue.",
                kind="warn",
            )
        except Exception:
            pass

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

        self._refresh_btn = ttk.Button(toolbar, text="🔄 Actualiser", command=self._manual_refresh)
        self._refresh_btn.pack(side="left", padx=(8, 0))
        Tooltip(self._refresh_btn, "Vérifier le dossier entrant et charger les nouvelles photos")

        self._sort_var = tk.StringVar(value=_SORT_OPTIONS[0])
        sort_combo = ttk.Combobox(
            toolbar, textvariable=self._sort_var, values=_SORT_OPTIONS, state="readonly", width=20
        )
        sort_combo.pack(side="left", padx=(10, 0))
        sort_combo.bind("<<ComboboxSelected>>", self._on_sort_changed)
        # Défilement à la molette/au trackpad pour changer directement le
        # tri sans ouvrir le menu : le combobox natif de Tk ne le propose
        # pas par défaut. `break` empêche en plus le défilement global de
        # la liste (voir _on_global_mousewheel) de s'y ajouter.
        sort_combo.bind("<MouseWheel>", self._on_sort_combo_wheel)
        sort_combo.bind("<Button-4>", self._on_sort_combo_wheel)
        sort_combo.bind("<Button-5>", self._on_sort_combo_wheel)
        Tooltip(sort_combo, "Trier les photos affichées (molette pour changer directement)")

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
        ttk.Label(quick, text=" · ", style="Muted.TLabel").pack(side="left")
        delete_btn = ttk.Button(
            quick, text="🗑 Supprimer définitivement", style="DangerLink.TButton",
            command=self._delete_selected_photos,
        )
        delete_btn.pack(side="left")
        Tooltip(
            delete_btn,
            "Efface du disque les photos cochées (irréversible) — pour les\n"
            "photos inutiles (doublons, ratées...), pas pour un simple tri.",
        )
        ttk.Label(
            selection_bar, text="Astuce : cliquez-glissez pour sélectionner plusieurs photos à la fois",
            style="Muted.TLabel",
        ).pack(side="right")

        # Barre de progression pendant le chargement (scan + vignettes) :
        # masquée en dehors d'un rafraîchissement.
        self._load_progress_frame = ttk.Frame(self.root, padding=(10, 6), style="SelectionBar.TFrame")
        self._load_progress_label = ttk.Label(self._load_progress_frame, text="", style="Muted.TLabel")
        self._load_progress_label.pack(anchor="w")
        self._load_progress_bar = ttk.Progressbar(self._load_progress_frame, mode="determinate")
        self._load_progress_bar.pack(fill="x", pady=(4, 0))

        content = ttk.Frame(self.root)
        content.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._content_frame = content

        self._canvas = tk.Canvas(content, highlightthickness=0, background=theme.current_palette().paper)
        self._scrollbar = ttk.Scrollbar(content, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._on_canvas_yscroll)
        self._canvas.pack(side="left", fill="both", expand=True)
        self._scrollbar.pack(side="right", fill="y")
        self._canvas.bind("<Configure>", self._on_canvas_configure)

        self._canvas.bind("<ButtonPress-1>", self._on_drag_start)
        self._canvas.bind("<B1-Motion>", self._on_drag_motion)
        self._canvas.bind("<ButtonRelease-1>", self._on_drag_end)

        # Défilement à la molette/au trackpad : lié directement sur le
        # canevas et (voir _bind_scroll_direct) sur chaque ligne/en-tête du
        # bassin réutilisable, en plus d'une liaison globale de secours qui
        # couvre le reste de la fenêtre (barre d'outils...). Deux liaisons
        # redondantes sur les mêmes widgets ne posent pas de problème : la
        # première à s'exécuter renvoie "break" et empêche l'autre de
        # défiler une deuxième fois.
        self._canvas.bind("<MouseWheel>", self._on_mousewheel_direct)
        self._canvas.bind("<Button-4>", self._on_mousewheel_direct)
        self._canvas.bind("<Button-5>", self._on_mousewheel_direct)
        self.root.bind_all("<MouseWheel>", self._on_global_mousewheel)
        self.root.bind_all("<Button-4>", self._on_global_mousewheel)
        self.root.bind_all("<Button-5>", self._on_global_mousewheel)
        # Alternative fiable au trackpad, indépendante de tout événement de
        # molette : flèches/Page haut-bas pour parcourir la liste au
        # clavier, Origine/Fin pour aller directement au début/à la fin.
        self.root.bind("<Down>", lambda _e: self._scroll_by_keyboard(1))
        self.root.bind("<Up>", lambda _e: self._scroll_by_keyboard(-1))
        self.root.bind("<Next>", lambda _e: self._scroll_by_keyboard(8))
        self.root.bind("<Prior>", lambda _e: self._scroll_by_keyboard(-8))
        self.root.bind("<Home>", lambda _e: self._canvas.yview_moveto(0.0))
        self.root.bind("<End>", lambda _e: self._canvas.yview_moveto(1.0))

        # Étiquette affichée à la place de la liste quand il n'y a encore
        # aucune photo.
        self._empty_label = ttk.Label(self._canvas, padding=30, justify="center", style="Muted.TLabel")
        self._empty_label_item = self._canvas.create_window(0, 0, window=self._empty_label, anchor="nw", state="hidden")

        # Bassin fixe de lignes/en-têtes réellement construits (voir la
        # docstring de App) : créés une fois pour toutes ici, jamais un par
        # photo. _ensure_pool_size peut l'agrandir plus tard si besoin
        # (très grand écran).
        for _ in range(INITIAL_ROW_POOL_SIZE):
            self._row_pool.append(self._create_row_slot())
        for _ in range(INITIAL_HEADER_POOL_SIZE):
            self._header_pool.append(self._create_header_slot())
        self.root.update_idletasks()
        self._row_height = max(self._row_pool[0]["frame"].winfo_reqheight() + 2, 1)
        self._header_height = max(self._header_pool[0]["frame"].winfo_reqheight() + 18, 1)

        self._show_placeholder(
            "Cliquez sur « 🔄 Actualiser » pour charger les photos du\n"
            "dossier entrant surveillé :\n"
            f"{self.config.incoming_folder}"
        )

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

        burst_btn = ttk.Button(
            bottom, text=f"🔗 Trouver une rafale (±{BURST_GAP_MINUTES} min)", style="Link.TButton",
            command=self._find_one_burst,
        )
        burst_btn.pack(side="right", padx=(0, 10))
        Tooltip(
            burst_btn,
            "Coche un groupe de photos prises à moins de\n"
            f"{BURST_GAP_MINUTES} minutes d'intervalle, à la place de la\n"
            "sélection précédente. Ces groupes sont déjà repérés par une\n"
            "légère teinte dans la liste, avant même de cliquer.",
        )

        add_existing_btn = ttk.Button(
            bottom, text="➕ Ajouter à un dossier existant", style="Link.TButton",
            command=self._open_add_to_existing,
        )
        add_existing_btn.pack(side="right", padx=(0, 10))
        Tooltip(
            add_existing_btn,
            "Ajoute les photos cochées à un dossier de session déjà\n"
            "créé dans le dossier partagé (photo oubliée après coup).",
        )

        # Présélectionné dès l'ouverture : la touche Entrée le déclenche
        # directement, sans clic. Comportement contextuel (voir
        # _on_return_pressed) : si rien n'est encore coché, Entrée cherche
        # d'abord une rafale ; une fois une sélection en place, Entrée crée
        # la session — pour enchaîner rafale puis session au clavier.
        self._create_session_btn.focus_set()
        self.root.bind("<Return>", self._on_return_pressed)

    def _on_global_mousewheel(self, event: tk.Event) -> None:
        try:
            if event.widget.winfo_toplevel() is not self.root:
                return  # une autre fenêtre (session, aperçu photo) gère son propre défilement
        except Exception:
            return
        # event.num : 4 (haut) / 5 (bas) sous X11 (Linux). event.delta :
        # multiples de 120 sous Windows, valeurs plus fines (souvent ±1) au
        # trackpad macOS — dans tous les cas, un pas d'écran par événement
        # donne un défilement fluide et prévisible.
        if getattr(event, "num", None) in (4, 5):
            self._canvas.yview_scroll(-1 if event.num == 4 else 1, "units")
        else:
            self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _scroll_by_keyboard(self, units: int) -> None:
        # Alternative fiable au défilement à la molette/trackpad,
        # indépendante de tout événement de molette (flèches Haut/Bas,
        # Page précédente/suivante). Laisse le menu de tri gérer
        # lui-même Haut/Bas quand il a le focus (pour changer le tri, pas
        # faire défiler la liste en dessous).
        if isinstance(self.root.focus_get(), ttk.Combobox):
            return
        self._canvas.yview_scroll(units, "units")

    def _on_canvas_yscroll(self, *args) -> None:
        self._scrollbar.set(*args)
        self._render_visible_rows()

    def _on_canvas_configure(self, _event: tk.Event) -> None:
        self._update_scrollregion()
        self._render_visible_rows()

    def _on_sort_changed(self, _event: tk.Event) -> None:
        self._sort_key = _SORT_KEYS.get(self._sort_var.get(), "date")
        self._relayout()

    def _on_sort_combo_wheel(self, event: tk.Event) -> str:
        current = _SORT_OPTIONS.index(self._sort_var.get())
        up = event.num == 4 if getattr(event, "num", None) in (4, 5) else event.delta > 0
        new_index = max(0, min(len(_SORT_OPTIONS) - 1, current + (-1 if up else 1)))
        if new_index != current:
            self._sort_var.set(_SORT_OPTIONS[new_index])
            self._sort_key = _SORT_KEYS[_SORT_OPTIONS[new_index]]
            self._relayout()
        return "break"  # évite que le défilement global fasse aussi défiler la liste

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
            self._selected[path] = True
        self._resync_visible_selection()

    def _select_none(self) -> None:
        for path in list(self._selected.keys()):
            self._selected[path] = False
        self._resync_visible_selection()

    def _invert_selection_visible(self) -> None:
        for path in self._filtered_paths():
            self._selected[path] = not self._selected.get(path, False)
        self._resync_visible_selection()

    def _resync_visible_selection(self) -> None:
        """Après un changement de sélection en masse (Tout sélectionner,
        Aucune, Inverser, rafale...), répercute l'état sur les lignes
        actuellement affichées à l'écran ; les lignes hors champ liront
        l'état à jour directement depuis le modèle quand elles
        redeviendront visibles."""
        for slot in self._row_pool:
            if slot["path"] is not None:
                slot["var"].set(1 if self._selected.get(slot["path"], False) else 0)
        self._update_selection_count()

    def _compute_time_clusters(self) -> list[list[Path]]:
        """Regroupe les photos actuellement affichées (recherche/filtre
        appliqué) dont la date de prise de vue est connue, par rafales :
        chaque groupe rassemble des photos prises à moins de
        BURST_GAP_MINUTES d'intervalle les unes des autres. Calculé
        uniquement à la demande (bouton "Trouver une rafale"), jamais en
        continu."""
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

    def _display_order_key(self, path: Path):
        """Position d'une photo dans l'ordre d'affichage actuel (tri en
        cours). Utilisé pour que "Trouver une rafale" propose d'abord le
        groupe qui apparaît en premier dans la liste telle qu'elle est
        actuellement triée — pas nécessairement le plus ancien."""
        if self._sort_key == "name":
            return path.name.lower()
        if self._sort_key == "arrival":
            return self._arrival_seq.get(path, 0)
        return self._date_sort_key(path)

    def _ordered_bursts(self) -> list[list[Path]]:
        """Groupes de rafale (2 photos ou plus rapprochées dans le temps),
        dans l'ordre où ils apparaissent dans la liste telle qu'affichée
        (pas forcément l'ordre chronologique : avec le tri par défaut, le
        plus récent est en haut). Base commune à _find_one_burst (choisir
        quel groupe sélectionner) et _recompute_burst_membership (les
        repérer visuellement dans la liste)."""
        clusters = [c for c in self._compute_time_clusters() if len(c) >= 2]
        clusters.sort(key=lambda cluster: min(self._display_order_key(p) for p in cluster))
        return clusters

    def _recompute_burst_membership(self) -> None:
        """Recalcule quelles photos appartiennent à un groupe de rafale,
        pour les teinter dans la liste (voir _row_style_for) — repère
        visuel indépendant de toute sélection, recalculé à chaque
        _relayout() (nouvelles photos, tri changé...)."""
        self._burst_membership = {}
        for index, cluster in enumerate(self._ordered_bursts()):
            tint = index % 2
            for path in cluster:
                self._burst_membership[path] = tint

    def _row_style_for(self, path: Path, selected: bool) -> str:
        if selected:
            return "RowSelected.TFrame"
        tint = self._burst_membership.get(path)
        if tint == 0:
            return "Burst1.TFrame"
        if tint == 1:
            return "Burst2.TFrame"
        return "Row.TFrame"

    def _find_one_burst(self) -> bool:
        """Sélectionne, seulement au clic, un groupe de photos rapprochées
        dans le temps — en commençant par celui qui apparaît le plus haut
        dans la liste telle qu'affichée (pas forcément le plus ancien :
        avec le tri par défaut, le plus récent est en haut). Remplace la
        sélection précédente plutôt que de s'y ajouter : chaque clic
        montre une seule rafale à la fois, jamais un cumul. Un nouveau
        clic fait avancer un curseur interne pour proposer la rafale
        suivante (en boucle une fois toutes parcourues). Renvoie True si
        une rafale a été trouvée et sélectionnée."""
        clusters = self._ordered_bursts()
        if not clusters:
            self._burst_cursor = 0
            messagebox.showinfo(
                "Aucune rafale trouvée",
                f"Aucun groupe de {BURST_GAP_MINUTES} minutes ou moins n'a été trouvé parmi les "
                "photos affichées.",
                parent=self.root,
            )
            return False

        cluster = clusters[self._burst_cursor % len(clusters)]
        self._burst_cursor += 1
        for path in list(self._selected.keys()):
            self._selected[path] = False
        for path in cluster:
            self._selected[path] = True
        self._resync_visible_selection()
        dt = self._capture_dt_cache[cluster[0]]
        ToastNotification(
            self.root,
            f"Rafale sélectionnée : {len(cluster)} photos ({_format_day_label(dt.date())} {dt:%H:%M}).",
            kind="good",
        )
        return True

    def _delete_selected_photos(self) -> None:
        """Efface définitivement du disque les photos actuellement
        cochées (irréversible) : pour les doublons, ratées, ou photos
        sans intérêt qu'il ne sert à rien de garder jusqu'au tri. À ne
        pas confondre avec le bouton « ✕ » de la fenêtre de session, qui
        lui ne fait que retirer une photo d'une session en cours sans
        rien supprimer."""
        selected = [p for p in self._filtered_paths() if self._selected.get(p, False)]
        if not selected:
            messagebox.showinfo(
                "Aucune sélection", "Cochez au moins une photo à supprimer.", parent=self.root
            )
            return
        if not messagebox.askyesno(
            "Supprimer définitivement",
            f"Supprimer définitivement {len(selected)} photo(s) du dossier entrant ?\n\n"
            "Les fichiers seront effacés du disque, pas seulement retirés de cette liste. "
            "Cette action est irréversible.",
            icon="warning",
            parent=self.root,
        ):
            return

        deleted, errors = 0, []
        for path in selected:
            try:
                path.unlink()
            except OSError as exc:
                logger.error("Impossible de supprimer %s : %s", path, exc)
                errors.append(f"{path.name} : {exc}")
                continue
            deleted += 1
            self._remove_thumbnail(path)
        self._relayout()

        if deleted:
            ToastNotification(self.root, f"{deleted} photo(s) supprimée(s) définitivement.", kind="warn")
        if errors:
            messagebox.showerror(
                "Suppression incomplète",
                f"{deleted} photo(s) supprimée(s). Certaines n'ont pas pu l'être :\n\n" + "\n".join(errors),
                parent=self.root,
            )

    # -- sélection par glisser-déposer -------------------------------------
    # La sélection est mise à jour en direct pendant le glissement, sur le
    # modèle (self._selected), pas sur des widgets : avec une liste
    # virtualisée, la plupart des lignes traversées par le rectangle de
    # glissement n'ont de toute façon pas de widget à l'écran. Les lignes
    # actuellement visibles sont en plus restylées immédiatement pour un
    # retour visuel fluide.
    def _canvas_relative_point(self, event: tk.Event) -> tuple[float, float]:
        x = event.x_root - self._canvas.winfo_rootx()
        y = self._canvas.canvasy(event.y_root - self._canvas.winfo_rooty())
        return (x, y)

    def _on_drag_start(self, event: tk.Event) -> None:
        self._drag_start = self._canvas_relative_point(event)
        self._drag_active = False

    def _on_drag_motion(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        x1, y1 = self._canvas_relative_point(event)
        if not self._drag_active:
            if abs(x1 - x0) < DRAG_THRESHOLD_PX and abs(y1 - y0) < DRAG_THRESHOLD_PX:
                return  # simple clic, pas encore un glisser
            self._drag_active = True
        self._apply_drag_selection(y0, y1)

    def _on_drag_end(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        if self._drag_active:
            _x0, y0 = self._drag_start
            _x1, y1 = self._canvas_relative_point(event)
            self._apply_drag_selection(y0, y1)
        else:
            # Simple clic (pas de glissement) : bascule la sélection de la
            # photo cliquée, comme un clic sur sa case à cocher — pratique
            # pour (dé)sélectionner une seule photo sans viser précisément
            # la case, et pour la désélectionner d'un second clic. La case
            # à cocher gère déjà elle-même son propre clic (ttk le fait
            # nativement), donc on ne double-bascule pas si c'est elle qui
            # a reçu l'événement.
            if not isinstance(event.widget, ttk.Checkbutton):
                _x0, y0 = self._drag_start
                self._toggle_photo_at(y0)
        self._drag_start = None
        self._drag_active = False

    def _toggle_photo_at(self, y: float) -> None:
        if not self._display_rows:
            return
        idx = max(bisect.bisect_right(self._display_row_tops, y) - 1, 0)
        if idx >= len(self._display_rows):
            return
        spec = self._display_rows[idx]
        if spec[0] != "photo":
            return
        path = spec[1]
        new_val = not self._selected.get(path, False)
        self._selected[path] = new_val
        slot = self._path_to_slot.get(path)
        if slot is not None:
            slot["var"].set(1 if new_val else 0)
        self._update_selection_count()

    def _apply_drag_selection(self, y0: float, y1: float) -> None:
        if not self._display_rows:
            return
        top, bottom = sorted((y0, y1))
        # Ne parcourt que les lignes dont la position pourrait intersecter
        # le rectangle de glissement (recherche binaire sur les positions
        # déjà triées), plutôt que la liste entière : reste rapide même
        # avec des milliers de photos affichées.
        first_idx = max(bisect.bisect_right(self._display_row_tops, top) - 1, 0)
        last_idx = min(bisect.bisect_left(self._display_row_tops, bottom), len(self._display_rows) - 1)

        changed = False
        for idx in range(first_idx, last_idx + 1):
            spec = self._display_rows[idx]
            if spec[0] != "photo":
                continue
            row_top = self._display_row_tops[idx]
            intersects = row_top < bottom and (row_top + self._row_height) > top
            path = spec[1]
            if self._selected.get(path, False) != intersects:
                self._selected[path] = intersects
                changed = True
                slot = self._path_to_slot.get(path)
                if slot is not None:
                    slot["var"].set(1 if intersects else 0)
        if changed:
            self._update_selection_count()

    # -- rafraîchissement du dossier entrant -----------------------------
    # Volontairement sans minuterie : le dossier entrant n'est vérifié que
    # lorsqu'on clique sur "Actualiser", jamais en continu en arrière-plan
    # (avec beaucoup de photos accumulées, un scan + décodage de vignettes
    # perpétuel donnait l'impression d'un chargement infini).
    def _manual_refresh(self) -> None:
        if self._loading:
            return
        self._loading = True
        self._retry_count = 0
        self._refresh_btn.state(["disabled"])
        self._show_load_progress("Vérification du dossier entrant…", indeterminate=True)
        # Laisse la barre de progression s'afficher avant le scan (qui peut
        # prendre un instant si le dossier contient beaucoup de fichiers).
        self.root.after(1, self._refresh_incoming)

    def _refresh_incoming(self) -> None:
        try:
            new_paths = self.scanner.poll_new_stable_files()
            candidates = self.scanner.last_candidates
        except Exception:
            logger.exception("Erreur pendant le rafraîchissement du dossier entrant.")
            # candidates=None : on ignore la détection des disparus pour ce
            # cycle plutôt que de vider toute la liste affichée à cause
            # d'une erreur de lecture ponctuelle (permission, volume réseau
            # temporairement indisponible...).
            candidates, new_paths = None, []

        vanished = [p for p in self._ordered_paths if p not in candidates] if candidates is not None else []
        for path in vanished:
            self._remove_thumbnail(path)

        self._last_refresh = datetime.now()

        if new_paths:
            self._pending_new_paths.extend(new_paths)
            self._load_progress_total = len(self._pending_new_paths)
            self._load_progress_done = 0
            if self._thumbnail_batch_after_id is None:
                self._process_thumbnail_batch()
        else:
            if vanished:
                self._relayout()
            else:
                self._update_selection_count()  # rafraîchit au moins l'horodatage

            # Un fichier tout juste arrivé doit être revu une deuxième fois
            # avec une taille inchangée avant d'être jugé stable (transfert
            # Syncthing terminé) : sans cela, un rafraîchissement manuel
            # isolé ne montrerait rien pour un fichier encore "en cours".
            # Une seule relance bornée (pas un scan continu) couvre le cas
            # courant sans jamais tourner indéfiniment en arrière-plan.
            if self.scanner.pending_count > 0 and self._retry_count < 5:
                self._retry_count += 1
                self._show_load_progress(
                    f"{self.scanner.pending_count} fichier(s) semblent encore en cours de "
                    "synchronisation, nouvelle vérification dans un instant…",
                    indeterminate=True,
                )
                self.root.after(1500, self._refresh_incoming)
            else:
                self._end_loading()

    def _process_thumbnail_batch(self) -> None:
        """Charge les photos en attente plusieurs à la fois (jusqu'à
        MAX_CONCURRENT_DECODES threads de travail simultanés, voir
        _decode_photo_worker), chacune avec un délai maximal : une photo
        anormalement longue à décoder — fichier énorme, corrompu, ou
        métadonnées EXIF malformées — n'a jamais l'occasion de figer
        l'interface. Elle est simplement laissée de côté après
        THUMBNAIL_DECODE_TIMEOUT_SECONDS, et le chargement continue avec
        les suivantes."""
        now = time.monotonic()

        while len(self._in_flight_deadlines) < MAX_CONCURRENT_DECODES and self._pending_new_paths:
            path = self._pending_new_paths.pop(0)
            # Décodées en parallèle, plusieurs photos peuvent finir dans un
            # ordre différent de celui où elles ont été trouvées (la plus
            # petite ou la plus simple à décoder peut doubler les autres) :
            # ce numéro d'ordre, attribué ici (pas à la fin du décodage),
            # permet au tri "Ordre d'arrivée" de rester fidèle à l'ordre
            # réel de découverte malgré le parallélisme.
            self._arrival_seq[path] = self._next_arrival_seq
            self._next_arrival_seq += 1
            self._in_flight_deadlines[path] = now + THUMBNAIL_DECODE_TIMEOUT_SECONDS
            threading.Thread(
                target=_decode_photo_worker,
                args=(path, THUMBNAIL_SIZE, self._decode_result_queue, self._thumbnail_cache_dir),
                daemon=True,  # ne doit jamais empêcher l'application de se fermer
            ).start()

        while True:
            try:
                path, thumb_image, capture_dt, error = self._decode_result_queue.get_nowait()
            except queue.Empty:
                break
            if path in self._abandoned_paths:
                # Résultat d'un décodage déjà abandonné pour dépassement de
                # délai (voir plus bas) : arrivé trop tard, on l'ignore —
                # la photo a déjà été ajoutée à la liste sans vignette.
                self._abandoned_paths.discard(path)
                continue
            if path not in self._in_flight_deadlines:
                continue  # filet de sécurité : résultat déjà traité
            del self._in_flight_deadlines[path]
            if error:
                logger.warning("Impossible de générer la vignette pour %s : %s", path, error)
            self._finish_one_thumbnail(path, thumb_image, capture_dt)

        for path, deadline in list(self._in_flight_deadlines.items()):
            if now >= deadline:
                logger.warning(
                    "Chargement de %s anormalement long (plus de %d secondes), photo laissée "
                    "de côté pour cette actualisation ; le chargement continue avec les suivantes.",
                    path, THUMBNAIL_DECODE_TIMEOUT_SECONDS,
                )
                del self._in_flight_deadlines[path]
                self._abandoned_paths.add(path)
                # Le thread abandonné continue en arrière-plan jusqu'à sa
                # fin naturelle (rien en Python ne permet de l'interrompre
                # de force), mais étant "daemon", il ne bloque jamais la
                # fermeture de l'application, et l'interface n'est plus
                # jamais gelée en l'attendant.
                self._finish_one_thumbnail(path, None, None)

        if self._pending_new_paths or self._in_flight_deadlines:
            self._thumbnail_batch_after_id = self.root.after(THUMBNAIL_POLL_MS, self._process_thumbnail_batch)
        else:
            self._thumbnail_batch_after_id = None
            self._relayout()
            self._end_loading()

    def _finish_one_thumbnail(
        self, path: Path, thumb_image: Optional[Image.Image], capture_dt: Optional[datetime]
    ) -> None:
        # ImageTk.PhotoImage doit être créé dans le thread principal (Tk
        # n'est pas thread-safe) : c'est pourquoi le thread de travail
        # renvoie une image PIL ordinaire, convertie ici seulement.
        photo_image = ImageTk.PhotoImage(thumb_image) if thumb_image is not None else None
        self._add_thumbnail(path, capture_dt, photo_image)
        self._load_progress_done += 1
        self._show_load_progress(
            f"Chargement des photos… {self._load_progress_done}/{self._load_progress_total}",
            value=self._load_progress_done,
            maximum=self._load_progress_total,
        )
        # Actualise la liste affichée progressivement pendant le
        # chargement (pas seulement à la toute fin) : peu coûteux avec une
        # liste virtualisée, et ça permet de voir les photos apparaître au
        # fur et à mesure plutôt qu'un écran figé jusqu'au bout.
        if self._load_progress_done % 20 == 0:
            self._relayout()

    def _show_load_progress(
        self, text: str, *, indeterminate: bool = False, value: int = 0, maximum: int = 1
    ) -> None:
        self._load_progress_label.configure(text=text)
        if indeterminate:
            self._load_progress_bar.configure(mode="indeterminate", maximum=100)
            self._load_progress_bar.start(12)
        else:
            self._load_progress_bar.stop()
            self._load_progress_bar.configure(mode="determinate", maximum=max(maximum, 1), value=value)
        self._load_progress_frame.pack(fill="x", before=self._content_frame)

    def _end_loading(self) -> None:
        self._loading = False
        self._load_progress_bar.stop()
        self._load_progress_frame.pack_forget()
        self._refresh_btn.state(["!disabled"])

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
            widget.bind("<Enter>", on_enter, add="+")
            widget.bind("<Leave>", on_leave, add="+")

    # -- liste virtualisée : bassin de lignes réutilisables -----------------
    def _open_zoom_for_slot(self, slot: dict) -> None:
        if slot["path"] is not None:
            ImageViewerWindow(self.root, slot["path"])

    def _create_row_slot(self) -> dict:
        """Construit une ligne (widgets Tk) destinée à être réutilisée pour
        afficher n'importe quelle photo au fil du défilement — voir
        _populate_row_slot. Appelé un nombre fixe de fois au démarrage
        (INITIAL_ROW_POOL_SIZE), jamais une fois par photo."""
        row = ttk.Frame(self._canvas, padding=6, style="Row.TFrame")
        slot: dict = {"path": None, "frame": row}

        var = tk.IntVar(value=0)

        def _on_var_changed(*_a, s=slot) -> None:
            p = s["path"]
            if p is None:
                return
            self._selected[p] = bool(s["var"].get())
            try:
                s["frame"].configure(style=self._row_style_for(p, self._selected[p]))
            except tk.TclError:
                pass
            self._update_selection_count()

        var.trace_add("write", _on_var_changed)
        checkbox = ttk.Checkbutton(row, variable=var)
        checkbox.pack(side="left")
        slot["var"] = var
        slot["checkbox"] = checkbox

        # Conteneur de taille fixe (que la vignette soit affichable ou
        # non) : la hauteur de ligne doit rester constante, c'est ce qui
        # permet à la liste virtualisée de calculer la position de chaque
        # ligne sans avoir à construire de widget pour elle.
        image_container = tk.Frame(
            row, width=THUMBNAIL_SIZE[0], height=THUMBNAIL_SIZE[1], background=theme.current_palette().paper
        )
        image_container.pack_propagate(False)
        image_container.pack(side="left", padx=6)
        image_label = ttk.Label(image_container, anchor="center")
        image_label.pack(fill="both", expand=True)
        image_label.bind("<Double-Button-1>", lambda e, s=slot: self._open_zoom_for_slot(s))
        zoom_btn = tk.Label(
            image_container, text="🔍", background="#222222", foreground="white", cursor="hand2", padx=3
        )
        zoom_btn.bind("<Button-1>", lambda e, s=slot: self._open_zoom_for_slot(s))
        Tooltip(zoom_btn, "Cliquer pour zoomer")
        slot["image_container"] = image_container
        slot["image_label"] = image_label
        slot["zoom_btn"] = zoom_btn

        name_label = ttk.Label(row, width=32, anchor="w", style="Mono.TLabel")
        name_label.pack(side="left", padx=6)
        slot["name_label"] = name_label

        date_label = tk.Label(
            row, font=theme.FONT_SMALL, foreground=theme.current_palette().muted,
            background=theme.current_palette().paper,
        )
        date_label.pack(side="left", padx=6)
        slot["date_label"] = date_label
        self._bind_hover_highlight(date_label, row, image_label, name_label)

        # Le glisser-déposer (et le clic simple, voir _on_drag_end) doit
        # fonctionner depuis n'importe quel point de la ligne (vignette,
        # nom, date...), pas seulement le fond de la ligne : chaque
        # sous-widget est une fenêtre distincte qui ne reçoit pas
        # automatiquement les événements liés sur son parent. zoom_btn est
        # volontairement exclu : <Button-1> est un synonyme de
        # <ButtonPress-1>, donc les lier tous les deux sur ce même widget
        # écraserait son ouverture de l'aperçu agrandi.
        for widget in (row, checkbox, image_container, image_label, name_label, date_label):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)
        # Défilement lié explicitement sur chaque widget de la ligne, en
        # plus de la liaison globale (voir _on_global_mousewheel) : sur
        # certaines configurations (trackpad macOS notamment), un
        # événement <MouseWheel> délivré à un widget profondément imbriqué
        # ne remonte pas de façon fiable jusqu'au bindtag "all" — le lier
        # directement ici, sur un bassin de taille fixe (pas un par
        # photo), ne coûte rien et garantit que le défilement marche
        # partout sur la ligne, pas seulement dans les interstices vides.
        self._bind_scroll_direct(row, checkbox, image_container, image_label, zoom_btn, name_label, date_label)

        slot["item"] = self._canvas.create_window(0, 0, window=row, anchor="nw", state="hidden")
        return slot

    def _populate_row_slot(self, slot: dict, path: Path) -> None:
        # Important : affecter le nouveau chemin AVANT de toucher `var` —
        # modifier `var` déclenche son "trace", qui lit `slot["path"]" pour
        # savoir quelle photo (dé)sélectionner. Le faire dans le mauvais
        # ordre écrirait l'état de la nouvelle photo sur l'ancienne.
        slot["path"] = path
        selected = self._selected.get(path, False)
        slot["var"].set(1 if selected else 0)
        slot["frame"].configure(style=self._row_style_for(path, selected))

        thumb = self._thumbnail_refs.get(path)
        if thumb is not None:
            slot["image_label"].configure(image=thumb, text="")
            slot["zoom_btn"].place(relx=1.0, rely=0.0, anchor="ne")
        else:
            slot["image_label"].configure(image="", text="(illisible)")
            slot["zoom_btn"].place_forget()

        slot["name_label"].configure(text=path.name)
        slot["date_label"].configure(text=self._format_capture_dt(path))

    def _create_header_slot(self) -> dict:
        palette = theme.current_palette()
        row = ttk.Frame(self._canvas)
        day_label = ttk.Label(row, style="DayHeader.TLabel")
        day_label.pack(side="left")
        count_label = ttk.Label(row, style="DayCount.TLabel")
        count_label.pack(side="left")
        sep = tk.Frame(row, height=1, background=palette.line)
        sep.pack(side="left", fill="x", expand=True, padx=(10, 0))
        self._bind_scroll_direct(row, day_label, count_label, sep)
        item = self._canvas.create_window(0, 0, window=row, anchor="nw", state="hidden")
        return {"frame": row, "day_label": day_label, "count_label": count_label, "sep": sep, "item": item}

    def _bind_scroll_direct(self, *widgets: tk.Widget) -> None:
        for widget in widgets:
            widget.bind("<MouseWheel>", self._on_mousewheel_direct)
            widget.bind("<Button-4>", self._on_mousewheel_direct)
            widget.bind("<Button-5>", self._on_mousewheel_direct)

    def _on_mousewheel_direct(self, event: tk.Event) -> str:
        if getattr(event, "num", None) in (4, 5):
            self._canvas.yview_scroll(-1 if event.num == 4 else 1, "units")
        else:
            self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"  # empêche le gestionnaire global de faire défiler une deuxième fois

    def _populate_header_slot(self, slot: dict, day_key: Optional[date], count: int) -> None:
        label = _format_day_label(day_key) if day_key is not None else "Date inconnue"
        slot["day_label"].configure(text=label)
        slot["count_label"].configure(text=f"  ·  {count} photo(s)")

    def _ensure_pool_size(self, pool: list, create_fn, needed: int) -> None:
        while len(pool) < needed:
            pool.append(create_fn())

    def _show_placeholder(self, text: str) -> None:
        self._empty_label.configure(text=text)
        self._canvas.itemconfigure(self._empty_label_item, state="normal")
        for slot in self._row_pool:
            if slot["path"] is not None:
                slot["path"] = None
                self._canvas.itemconfigure(slot["item"], state="hidden")
        for slot in self._header_pool:
            self._canvas.itemconfigure(slot["item"], state="hidden")
        self._path_to_slot = {}
        self._display_rows = []
        self._display_row_tops = []
        self._display_total_height = 0
        width = max(self._canvas.winfo_width(), 1)
        height = max(self._canvas.winfo_height(), 1)
        self._canvas.configure(scrollregion=(0, 0, width, height))

    def _hide_placeholder(self) -> None:
        self._canvas.itemconfigure(self._empty_label_item, state="hidden")

    def _update_scrollregion(self) -> None:
        width = max(self._canvas.winfo_width(), 1)
        height = max(self._display_total_height, 1)
        self._canvas.configure(scrollregion=(0, 0, width, height))

    def _render_visible_rows(self) -> None:
        """Cœur de la virtualisation : détermine, à partir de la position
        de défilement actuelle, quelles lignes du modèle (_display_rows)
        doivent être visibles, puis affecte chacune à un emplacement libre
        du bassin de lignes (_row_pool/_header_pool) — sans jamais créer
        de nouveau widget en fonctionnement normal. Appelé à chaque
        défilement, redimensionnement, ou changement de contenu."""
        if not self._display_rows:
            return

        top_frac, bottom_frac = self._canvas.yview()
        visible_top = top_frac * self._display_total_height - RENDER_BUFFER_PX
        visible_bottom = bottom_frac * self._display_total_height + RENDER_BUFFER_PX

        first_idx = max(bisect.bisect_right(self._display_row_tops, visible_top) - 1, 0)
        last_idx = min(bisect.bisect_left(self._display_row_tops, visible_bottom), len(self._display_rows) - 1)
        if last_idx < first_idx:
            last_idx = first_idx

        needed = self._display_rows[first_idx:last_idx + 1]
        needed_tops = self._display_row_tops[first_idx:last_idx + 1]

        n_headers_needed = sum(1 for spec in needed if spec[0] == "header")
        n_photos_needed = len(needed) - n_headers_needed
        self._ensure_pool_size(self._row_pool, self._create_row_slot, n_photos_needed)
        self._ensure_pool_size(self._header_pool, self._create_header_slot, n_headers_needed)

        width = max(self._canvas.winfo_width(), 1)
        photo_cursor = 0
        header_cursor = 0
        used_row_slots: set[int] = set()
        used_header_slots: set[int] = set()
        new_path_to_slot: dict[Path, dict] = {}

        for spec, top in zip(needed, needed_tops):
            if spec[0] == "header":
                slot = self._header_pool[header_cursor]
                header_cursor += 1
                self._populate_header_slot(slot, spec[1], spec[2])
                self._canvas.coords(slot["item"], 0, top)
                self._canvas.itemconfigure(slot["item"], state="normal", width=width)
                used_header_slots.add(id(slot))
            else:
                slot = self._row_pool[photo_cursor]
                photo_cursor += 1
                path = spec[1]
                self._populate_row_slot(slot, path)
                self._canvas.coords(slot["item"], 0, top)
                self._canvas.itemconfigure(slot["item"], state="normal", width=width)
                used_row_slots.add(id(slot))
                new_path_to_slot[path] = slot

        for slot in self._row_pool:
            if id(slot) not in used_row_slots and slot["path"] is not None:
                slot["path"] = None
                self._canvas.itemconfigure(slot["item"], state="hidden")
        for slot in self._header_pool:
            if id(slot) not in used_header_slots:
                self._canvas.itemconfigure(slot["item"], state="hidden")

        self._path_to_slot = new_path_to_slot

    def _add_thumbnail(
        self, path: Path, capture_dt: Optional[datetime], thumb_image: Optional[ImageTk.PhotoImage]
    ) -> None:
        if path in self._selected:
            return
        self._capture_dt_cache[path] = capture_dt
        if thumb_image is not None:
            self._thumbnail_refs[path] = thumb_image
        self._selected[path] = False
        self._ordered_paths.append(path)

    def _remove_thumbnail(self, path: Path) -> None:
        self._selected.pop(path, None)
        self._thumbnail_refs.pop(path, None)
        self._capture_dt_cache.pop(path, None)
        self._path_to_slot.pop(path, None)
        self._arrival_seq.pop(path, None)
        self._burst_membership.pop(path, None)
        if path in self._ordered_paths:
            self._ordered_paths.remove(path)

    # -- tri / regroupement -------------------------------------------------
    def _filtered_paths(self) -> list[Path]:
        # Conservée (sous ce nom) même sans barre de recherche : décrit
        # "l'ensemble des photos actuellement affichées", que d'autres
        # méthodes (tri, rafale, sélection rapide...) utilisent sans avoir
        # à se soucier d'un éventuel filtre.
        return list(self._ordered_paths)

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

    def _relayout(self) -> None:
        self._burst_cursor = 0  # le contenu affiché change : on repart de la première rafale
        self._recompute_burst_membership()
        visible = self._filtered_paths()

        if not visible:
            self._show_placeholder(
                "Cliquez sur « 🔄 Actualiser » pour charger les photos du\n"
                "dossier entrant surveillé :\n"
                f"{self.config.incoming_folder}"
            )
            self._update_selection_count()
            return

        self._hide_placeholder()

        if self._sort_key == "date":
            visible = sorted(visible, key=self._date_sort_key)
            groups = self._group_by_day(visible)
        elif self._sort_key == "name":
            visible = sorted(visible, key=lambda p: p.name.lower())
            groups = [(None, visible)]
        else:
            visible = sorted(visible, key=lambda p: self._arrival_seq.get(p, 0))
            groups = [(None, visible)]

        display_rows: list[tuple] = []
        if self._sort_key == "date":
            for day_key, day_paths in groups:
                display_rows.append(("header", day_key, len(day_paths)))
                display_rows.extend(("photo", p) for p in day_paths)
        else:
            for _day_key, day_paths in groups:
                display_rows.extend(("photo", p) for p in day_paths)

        tops: list[int] = []
        y = 0
        for spec in display_rows:
            tops.append(y)
            y += self._header_height if spec[0] == "header" else self._row_height

        self._display_rows = display_rows
        self._display_row_tops = tops
        self._display_total_height = y

        self._update_scrollregion()
        self._render_visible_rows()
        self._update_selection_count()

    def _update_selection_count(self) -> None:
        total = len(self._ordered_paths)
        count = sum(1 for selected in self._selected.values() if selected)
        refresh_txt = f" · actualisé à {self._last_refresh:%H:%M:%S}" if self._last_refresh else ""
        self._selection_label.config(
            text=f"{total} photo(s) au total · {count} sélectionnée(s){refresh_txt}"
        )
        self._create_session_btn.configure(
            text=f"Créer une session avec la sélection ({count})" if count else "Créer une session avec la sélection"
        )

    # -- création de session ----------------------------------------------
    def _on_return_pressed(self, _event: Optional[tk.Event] = None) -> None:
        """Entrée est contextuelle : si rien n'est encore coché, cherche
        d'abord une rafale (comme un clic sur « Trouver une rafale ») ;
        une fois une sélection en place (par la rafale ou manuellement),
        Entrée crée la session. Permet d'enchaîner rafale → session sans
        toucher la souris : Entrée, Entrée, Entrée..."""
        if any(self._selected.values()):
            self._create_session_from_selection()
        else:
            self._find_one_burst()

    def _open_add_to_existing(self) -> None:
        selected = [p for p in self._filtered_paths() if self._selected.get(p, False)]
        if not selected:
            messagebox.showinfo(
                "Aucune sélection", "Cochez au moins une photo à ajouter.", parent=self.root
            )
            return
        AddToExistingWindow(
            self.root, self.config.shared_folder, selected,
            on_done=lambda dest, photos=selected: self._on_added_to_existing(photos, dest),
        )

    def _on_added_to_existing(self, photos: list[Path], dest_dir: Path) -> None:
        for photo in photos:
            self._remove_thumbnail(photo)
        self._relayout()
        ToastNotification(self.root, f"{len(photos)} photo(s) ajoutée(s) à « {dest_dir.name} ».", kind="good")

    def _create_session_from_selection(self) -> None:
        if self._current_dialog is not None:
            messagebox.showinfo(
                "Session en cours", "Terminez d'abord la fenêtre de session déjà ouverte.", parent=self.root
            )
            return
        selected = [p for p in self._filtered_paths() if self._selected.get(p, False)]
        if not selected:
            messagebox.showinfo(
                "Aucune sélection", "Cochez au moins une photo avant de créer une session.", parent=self.root
            )
            return

        session = build_session(selected, self.config.ipp_regex)
        self._current_dialog = ConfirmationWindow(
            self.root, session, self.config, on_resolved=self._on_session_resolved
        )

    def _on_session_resolved(self, action: str, session: Session, removed_photos: Optional[list] = None) -> None:
        self._current_dialog = None
        # Une photo retirée en cours de route (bouton ✕ dans la fenêtre de
        # session, jugée non pertinente) n'a été ni déplacée ni supprimée :
        # elle reste dans la liste principale, simplement décochée.
        for photo in removed_photos or []:
            if photo.path in self._selected:
                self._selected[photo.path] = False
        if removed_photos:
            self._resync_visible_selection()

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

    try:
        app = App(args.config)
        app.run()
    except Exception:
        # Filet de sécurité final : une erreur qui, contrairement à celles
        # survenant pendant un événement de l'interface (voir
        # `_on_tk_callback_exception`), se produit en dehors de toute
        # fenêtre (ex. démarrage, lecture de la configuration) n'était
        # jusqu'ici visible que dans la console, potentiellement perdue si
        # le terminal n'était pas surveillé. On la journalise ici aussi
        # avant de laisser l'application se fermer, pour qu'un incident
        # reste diagnosticable après coup à partir du fichier de log.
        logging.getLogger(__name__).exception("Erreur fatale, PhotoDermato va se fermer.")
        sys.exit(1)


if __name__ == "__main__":
    # Nécessaire sur macOS/Windows dès qu'un module utilise
    # `multiprocessing` (la lecture du code-barre, isolée dans un
    # processus séparé par précaution) : sans cet appel, un exécutable
    # packagé pourrait, dans certaines configurations, retenter de
    # relancer toute l'application dans le processus enfant. Inoffensif
    # dans tous les autres cas (ex. lancement normal en développement).
    multiprocessing.freeze_support()
    main()
