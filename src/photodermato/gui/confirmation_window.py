from __future__ import annotations

import logging
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable, Optional

from PIL import Image, ImageOps, ImageTk

from .. import mover, os_utils, tags_store
from ..config import Config
from ..session import Session
from . import theme
from .image_viewer import ImageViewerWindow
from .tag_picker import TagPicker
from .widgets import HoverPreview, Tooltip

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = (160, 160)
CAROUSEL_CELL_WIDTH = 176
DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%Y%m%d")
_STEP_LABELS = ["Photos", "Patient & date", "Tags", "Confirmer"]


class _Stepper(ttk.Frame):
    """Indicateur d'avancement de la session (photos vérifiées → patient et
    date renseignés → tags → confirmation). Purement visuel : les champs
    restent tous modifiables en même temps, ce n'est pas un assistant à
    étapes forcées."""

    def __init__(self, master: tk.Misc):
        super().__init__(master, style="Toolbar.TFrame", padding=(16, 10))
        palette = theme.current_palette()
        self._circles: list[tk.Label] = []
        self._labels: list[tk.Label] = []
        for index, text in enumerate(_STEP_LABELS):
            if index > 0:
                line = tk.Frame(self, height=1, background=palette.line)
                line.pack(side="left", fill="x", expand=True, padx=6)
            step = tk.Frame(self, background=palette.surface_muted)
            step.pack(side="left")
            circle = tk.Label(
                step,
                text=str(index + 1),
                width=2,
                font=theme.FONT_BODY_BOLD,
                background=palette.surface,
                foreground=palette.muted,
            )
            circle.pack(side="left")
            label = tk.Label(
                step,
                text=text,
                font=theme.FONT_SMALL,
                background=palette.surface_muted,
                foreground=palette.muted,
                padx=6,
            )
            label.pack(side="left")
            self._circles.append(circle)
            self._labels.append(label)

    def set_states(self, states: list[str]) -> None:
        palette = theme.current_palette()
        for index, (circle, label, state) in enumerate(zip(self._circles, self._labels, states)):
            if state == "done":
                circle.configure(text="✓", background=palette.good, foreground="#FFFFFF")
                label.configure(foreground=palette.ink)
            elif state == "active":
                circle.configure(text=str(index + 1), background=palette.accent, foreground=palette.accent_ink)
                label.configure(foreground=palette.ink)
            else:
                circle.configure(text=str(index + 1), background=palette.surface, foreground=palette.muted)
                label.configure(foreground=palette.muted)


class ConfirmationWindow(tk.Toplevel):
    """Fenêtre de confirmation d'une session (sélection manuelle de photos
    faite dans la fenêtre principale) : vignettes, IPP, date, tags.

    `on_resolved(action, session, removed_photos)` est appelé à la
    fermeture, avec action = "validated" | "cancelled" | "unidentified".
    `removed_photos` liste les photos retirées de la session en cours de
    route (bouton ✕ sur une vignette) : ni déplacées ni supprimées, elles
    doivent redevenir disponibles/décochées dans la fenêtre principale.
    """

    def __init__(
        self,
        master: tk.Misc,
        session: Session,
        config: Config,
        on_resolved: Callable[[str, Session, list], None],
    ):
        super().__init__(master)
        self.session = session
        self.config = config
        self.on_resolved = on_resolved
        self._thumbnail_refs: list[ImageTk.PhotoImage] = []
        self._carousel_dots: list[tk.Frame] = []
        self._carousel_page_count = 1
        # Photos retirées de la session en cours de route (jugées non
        # pertinentes) : ni déplacées, ni supprimées, elles redeviennent
        # simplement disponibles/décochées dans la fenêtre principale.
        self._removed_photos: list = []

        palette = theme.current_palette()
        self.configure(background=palette.paper)
        self.title("Nouvelle session photo - PhotoDermato")
        self.geometry("900x780")
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Escape>", lambda _e: self._on_cancel())
        # Entrée valide et déplace directement, d'où qu'on soit dans la
        # fenêtre (IPP, date...) — sauf dans la barre de recherche de tags,
        # où Entrée doit d'abord juste ajouter le tag tapé : son propre
        # gestionnaire renvoie "break" pour empêcher cette liaison globale
        # de s'exécuter aussi dans ce cas précis.
        self.bind("<Return>", lambda _e: self._on_validate())

        self._build_widgets()
        self._refresh_dynamic()
        self.lift()
        self.focus_force()
        # Le bouton principal est présélectionné : Entrée valide
        # immédiatement, sans clic, pour enchaîner les sessions au clavier.
        self._validate_btn.focus_set()

    # ------------------------------------------------------------------
    def _build_widgets(self) -> None:
        photos = self.session.sorted_photos()

        self._stepper = _Stepper(self)
        self._stepper.pack(fill="x", side="top")

        # Les boutons d'action sont épinglés en bas AVANT que la zone de
        # contenu ne soit empilée : sans cela, le gestionnaire "pack" de
        # Tkinter laisse le contenu (extensible) réclamer toute la place
        # restante en premier, et les boutons se retrouvent rognés si le
        # contenu grandit (plusieurs tags, etc.).
        self._build_actions()

        content = ttk.Frame(self, padding=(16, 14))
        content.pack(fill="both", expand=True, side="top")

        self._build_photos_section(content, photos)
        self._build_fields_section(content)
        self._build_folder_preview(content)
        self._build_tags_section(content)

    # -- photos -------------------------------------------------------
    def _build_photos_section(self, parent: tk.Misc, photos: list) -> None:
        section = ttk.Frame(parent)
        section.pack(fill="x", pady=(0, 16))

        header = ttk.Frame(section)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="Photos de la session", style="Heading.TLabel").pack(side="left")
        self._photos_count_label = ttk.Label(header, text="", style="Muted.TLabel")
        self._photos_count_label.pack(side="left", padx=(10, 0))

        carousel = ttk.Frame(section)
        carousel.pack(fill="x")

        left_btn = ttk.Button(carousel, text="‹", width=3, command=lambda: self._scroll_carousel(-1))
        left_btn.pack(side="left", padx=(0, 6))
        Tooltip(left_btn, "Photo précédente")

        canvas_wrap = ttk.Frame(carousel)
        canvas_wrap.pack(side="left", fill="both", expand=True)
        self._carousel_canvas = tk.Canvas(
            canvas_wrap, height=210, highlightthickness=0, background=theme.current_palette().paper, takefocus=True
        )
        self._carousel_canvas.pack(fill="both", expand=True)
        self._carousel_canvas.bind("<Left>", lambda _e: self._scroll_carousel(-1))
        self._carousel_canvas.bind("<Right>", lambda _e: self._scroll_carousel(1))
        self._carousel_canvas.bind("<Button-1>", lambda _e: self._carousel_canvas.focus_set())
        self._carousel_canvas.configure(xscrollincrement=CAROUSEL_CELL_WIDTH)
        # Molette/trackpad : le défilement vertical naturel du trackpad fait
        # défiler ce bandeau horizontal (pratique courante pour les listes
        # horizontales), sans avoir besoin de maintenir Maj.
        self._carousel_canvas.bind(
            "<MouseWheel>", lambda e: self._scroll_carousel(-1 if e.delta > 0 else 1)
        )
        self._carousel_canvas.bind("<Button-4>", lambda _e: self._scroll_carousel(-1))
        self._carousel_canvas.bind("<Button-5>", lambda _e: self._scroll_carousel(1))

        self._carousel_inner = ttk.Frame(self._carousel_canvas)
        self._carousel_inner.bind(
            "<Configure>", lambda e: self._carousel_canvas.configure(scrollregion=self._carousel_canvas.bbox("all"))
        )
        self._carousel_canvas.create_window((0, 0), window=self._carousel_inner, anchor="nw")
        self._carousel_canvas.configure(xscrollcommand=self._on_carousel_xscroll)

        right_btn = ttk.Button(carousel, text="›", width=3, command=lambda: self._scroll_carousel(1))
        right_btn.pack(side="left", padx=(6, 0))
        Tooltip(right_btn, "Photo suivante")

        self._dots_row = ttk.Frame(section)
        self._dots_row.pack(pady=(8, 0))

        self._populate_carousel(photos)

    def _populate_carousel(self, photos: list) -> None:
        """(Re)construit le bandeau de vignettes, les points de pagination
        et le compteur, à partir de la liste de photos actuelle de la
        session — appelé à la construction puis à chaque retrait d'une
        photo jugée non pertinente."""
        for widget in self._carousel_inner.winfo_children():
            widget.destroy()
        for widget in self._dots_row.winfo_children():
            widget.destroy()
        self._thumbnail_refs.clear()
        self._carousel_dots.clear()

        span = ""
        dated = [p.capture_dt for p in photos if p.capture_dt is not None]
        if dated:
            span = f"{min(dated):%H:%M:%S} – {max(dated):%H:%M:%S}"
        self._photos_count_label.configure(text=f"{len(photos)} photo(s)" + (f" · {span}" if span else ""))

        for photo in photos:
            cell = ttk.Frame(self._carousel_inner, padding=5, width=CAROUSEL_CELL_WIDTH)
            cell.pack(side="left")
            scrollable_widgets: list[tk.Widget] = [cell]
            thumb = self._load_thumbnail(photo.path)
            if thumb is not None:
                image_container = tk.Frame(cell)
                image_container.pack()
                thumb_label = ttk.Label(image_container, image=thumb)
                thumb_label.pack()
                thumb_label.bind("<Double-Button-1>", lambda e, p=photo.path: ImageViewerWindow(self, p))
                HoverPreview(thumb_label, photo.path)
                zoom_btn = tk.Label(
                    image_container,
                    text="🔍",
                    background="#222222",
                    foreground="white",
                    cursor="hand2",
                    padx=3,
                )
                zoom_btn.place(relx=1.0, rely=0.0, anchor="ne", x=-3, y=3)
                zoom_btn.bind("<Button-1>", lambda e, p=photo.path: ImageViewerWindow(self, p))
                Tooltip(zoom_btn, "Cliquer pour zoomer")

                remove_btn = tk.Label(
                    image_container,
                    text="✕",
                    background="#7a1f1f",
                    foreground="white",
                    cursor="hand2",
                    padx=4,
                )
                remove_btn.place(relx=0.0, rely=0.0, anchor="nw", x=3, y=3)
                remove_btn.bind("<Button-1>", lambda e, p=photo: self._remove_photo_from_session(p))
                Tooltip(remove_btn, "Retirer cette photo de la session")
                scrollable_widgets.extend([image_container, thumb_label, zoom_btn, remove_btn])
            else:
                ttk.Label(cell, text="(illisible)", width=20, anchor="center").pack(ipady=60)
            caption = photo.capture_dt.strftime("%H:%M:%S") if photo.capture_dt else photo.path.name
            caption_label = ttk.Label(cell, text=caption, style="Mono.TLabel")
            caption_label.pack()
            scrollable_widgets.append(caption_label)
            # Comme dans la fenêtre principale, <MouseWheel> n'est reçu que
            # par le widget précis sous le pointeur : sans ceci, le
            # défilement du bandeau ne marchait presque jamais, les
            # vignettes couvrant la quasi-totalité de sa surface.
            self._bind_carousel_scroll(*scrollable_widgets)

        self._carousel_page_count = max(1, len(photos))
        palette = theme.current_palette()
        for _ in photos:
            dot = tk.Frame(self._dots_row, width=6, height=6, background=palette.line)
            dot.pack(side="left", padx=3)
            self._carousel_dots.append(dot)
        if self._carousel_dots:
            self._carousel_dots[0].configure(background=palette.accent, width=16)

    def _remove_photo_from_session(self, photo) -> None:
        if len(self.session.photos) <= 1:
            messagebox.showinfo(
                "Impossible de retirer",
                "Il doit rester au moins une photo dans la session. "
                "Utilisez plutôt « Annuler » pour abandonner toute la session.",
                parent=self,
            )
            return
        if photo not in self.session.photos:
            return
        self.session.photos.remove(photo)
        self._removed_photos.append(photo)
        self._populate_carousel(self.session.sorted_photos())

    def _on_carousel_xscroll(self, first: str, last: str) -> None:
        if not self._carousel_dots or self._carousel_page_count <= 0:
            return
        index = round(float(first) * self._carousel_page_count)
        index = max(0, min(index, len(self._carousel_dots) - 1))
        palette = theme.current_palette()
        for i, dot in enumerate(self._carousel_dots):
            if i == index:
                dot.configure(background=palette.accent, width=16)
            else:
                dot.configure(background=palette.line, width=6)

    def _scroll_carousel(self, direction: int) -> None:
        self._carousel_canvas.xview_scroll(direction, "units")

    def _bind_carousel_scroll(self, *widgets: tk.Widget) -> None:
        for widget in widgets:
            widget.bind("<MouseWheel>", lambda e: self._scroll_carousel(-1 if e.delta > 0 else 1), add="+")
            widget.bind("<Button-4>", lambda _e: self._scroll_carousel(-1), add="+")
            widget.bind("<Button-5>", lambda _e: self._scroll_carousel(1), add="+")

    # -- champs patient -------------------------------------------------
    def _build_fields_section(self, parent: tk.Misc) -> None:
        section = ttk.Frame(parent)
        section.pack(fill="x", pady=(0, 14))
        section.columnconfigure(0, weight=1)
        section.columnconfigure(1, weight=1)

        ipp_block = ttk.Frame(section)
        ipp_block.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        ttk.Label(ipp_block, text="IPP", style="Muted.TLabel").pack(anchor="w")
        ipp_row = ttk.Frame(ipp_block)
        ipp_row.pack(fill="x", pady=(2, 0))
        self._ipp_var = tk.StringVar(value=self.session.ipp or "")
        self._ipp_var.trace_add("write", lambda *_a: self._refresh_dynamic())
        self._ipp_entry = ttk.Entry(ipp_row, textvariable=self._ipp_var, font=theme.FONT_MONO)
        self._ipp_entry.pack(side="left", fill="x", expand=True)
        self._ipp_status = tk.Label(ipp_row, font=theme.FONT_BODY_BOLD, padx=6)
        self._ipp_status.pack(side="left")
        self._ipp_hint = ttk.Label(ipp_block, text="", style="Muted.TLabel")
        self._ipp_hint.pack(anchor="w", pady=(3, 0))

        date_block = ttk.Frame(section)
        date_block.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        ttk.Label(date_block, text="Date de prise de vue (JJ/MM/AAAA)", style="Muted.TLabel").pack(anchor="w")
        date_row = ttk.Frame(date_block)
        date_row.pack(fill="x", pady=(2, 0))
        initial_date = self.session.session_date.strftime("%d/%m/%Y") if self.session.session_date else ""
        self._date_var = tk.StringVar(value=initial_date)
        self._date_var.trace_add("write", lambda *_a: self._refresh_dynamic())
        self._date_entry = ttk.Entry(date_row, textvariable=self._date_var, font=theme.FONT_MONO)
        self._date_entry.pack(side="left", fill="x", expand=True)
        self._date_status = tk.Label(date_row, font=theme.FONT_BODY_BOLD, padx=6)
        self._date_status.pack(side="left")
        self._date_hint = ttk.Label(date_block, text="", style="Muted.TLabel")
        self._date_hint.pack(anchor="w", pady=(3, 0))

    def _build_folder_preview(self, parent: tk.Misc) -> None:
        preview = ttk.Frame(parent, style="Preview.TFrame", padding=(12, 9))
        preview.pack(fill="x", pady=(0, 16))
        ttk.Label(preview, text="📁 Le dossier sera nommé :", style="MutedSurface.TLabel").pack(side="left")
        self._folder_preview_label = ttk.Label(preview, text="", style="MonoAccent.TLabel")
        self._folder_preview_label.pack(side="left", padx=(8, 0))

    # -- tags -------------------------------------------------------
    def _build_tags_section(self, parent: tk.Misc) -> None:
        tags_frame = ttk.LabelFrame(parent, text="Tags", padding=10)
        tags_frame.pack(fill="x", pady=(0, 4))

        self._available_tags = tags_store.load_tags(self.config.tags_file)
        tag_categories = tags_store.load_tags_with_categories(self.config.tags_file)
        category_colors = theme.assign_category_colors(list(dict.fromkeys(tag_categories.values())))

        tags_header = ttk.Frame(tags_frame)
        tags_header.pack(fill="x")
        edit_btn = ttk.Button(tags_header, text="Modifier la liste des tags", command=self._open_tags_file)
        edit_btn.pack(side="right")
        Tooltip(edit_btn, "Ouvre tags.txt dans l'éditeur par défaut")

        self._tag_picker = TagPicker(
            tags_frame,
            self._available_tags,
            tag_categories=tag_categories,
            category_colors=category_colors,
            on_change=self._refresh_dynamic,
        )
        self._tag_picker.pack(fill="x", pady=(6, 0))

    # -- actions ------------------------------------------------------
    def _build_actions(self) -> None:
        actions_wrap = ttk.Frame(self)
        actions_wrap.pack(fill="x", side="bottom")

        self._progress_row = ttk.Frame(actions_wrap, padding=(16, 0))
        self._progress_label = ttk.Label(self._progress_row, text="", style="Muted.TLabel")
        self._progress_label.pack(anchor="w")
        self._progress_bar = ttk.Progressbar(self._progress_row, mode="determinate")
        self._progress_bar.pack(fill="x", pady=(2, 8))
        # Masquée par défaut : affichée uniquement pendant le déplacement.

        buttons = ttk.Frame(actions_wrap, padding=(16, 10))
        buttons.pack(fill="x")
        self._validate_btn = ttk.Button(
            buttons, text="Valider et déplacer", style="Primary.TButton", command=self._on_validate
        )
        self._validate_btn.pack(side="left")
        cancel_btn = ttk.Button(buttons, text="Annuler", command=self._on_cancel)
        cancel_btn.pack(side="left", padx=8)
        Tooltip(cancel_btn, "Fermer sans déplacer les photos (raccourci : Échap)")
        unidentified_btn = ttk.Button(
            buttons, text="Classer en non identifié", style="Warn.TButton", command=self._on_unidentified
        )
        unidentified_btn.pack(side="right")

    def _load_thumbnail(self, path: Path) -> Optional[ImageTk.PhotoImage]:
        try:
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail(THUMBNAIL_SIZE)
                photo_image = ImageTk.PhotoImage(img)
                self._thumbnail_refs.append(photo_image)
                return photo_image
        except Exception as exc:
            logger.warning("Impossible de générer la vignette pour %s : %s", path, exc)
            return None

    def _open_tags_file(self) -> None:
        try:
            self.config.tags_file.parent.mkdir(parents=True, exist_ok=True)
            if not self.config.tags_file.exists():
                self.config.tags_file.touch()
            os_utils.open_path(self.config.tags_file)
        except Exception as exc:
            logger.error("Impossible d'ouvrir le fichier de tags %s : %s", self.config.tags_file, exc)
            messagebox.showerror(
                "Erreur", f"Impossible d'ouvrir le fichier :\n{self.config.tags_file}", parent=self
            )

    # -- validation en direct -------------------------------------------
    def _collect_tags(self) -> list[str]:
        return self._tag_picker.get_selected_tags()

    def _parse_date(self) -> Optional[datetime]:
        value = self._date_var.get().strip()
        if not value:
            return None
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
        return None

    def _refresh_dynamic(self) -> None:
        if not hasattr(self, "_ipp_status"):
            return  # appelé une fois pendant la construction, avant que tout existe
        palette = theme.current_palette()

        ipp = self._ipp_var.get().strip()
        ipp_valid = bool(ipp)
        self._ipp_entry.configure(style="Valid.TEntry" if ipp_valid else "Invalid.TEntry")
        self._ipp_status.configure(
            text="✓" if ipp_valid else "!", foreground=palette.good if ipp_valid else palette.danger,
            background=palette.paper,
        )
        self._ipp_hint.configure(
            text="IPP prêt." if ipp_valid else "Saisissez l'IPP du patient.",
            foreground=palette.good if ipp_valid else palette.danger,
        )

        date = self._parse_date()
        date_valid = date is not None
        self._date_entry.configure(style="Valid.TEntry" if date_valid else "Invalid.TEntry")
        self._date_status.configure(
            text="✓" if date_valid else "!", foreground=palette.good if date_valid else palette.danger,
            background=palette.paper,
        )
        self._date_hint.configure(
            text="Date valide." if date_valid else "Date invalide ou manquante (JJ/MM/AAAA).",
            foreground=palette.good if date_valid else palette.danger,
        )

        tags = self._collect_tags()
        ready = ipp_valid and date_valid
        if ready:
            folder_name = mover.build_folder_name(ipp, tags, date)
            self._folder_preview_label.configure(text=folder_name)
        else:
            self._folder_preview_label.configure(text="— complétez l'IPP et la date pour voir le nom du dossier —")

        self._validate_btn.state(["!disabled" if ready else "disabled"])

        self._stepper.set_states(
            [
                "done",
                "done" if ready else "active",
                "done" if tags else ("active" if ready else "todo"),
                "active" if ready else "todo",
            ]
        )

    # -- actions ----------------------------------------------------------
    def _show_progress(self, total: int) -> None:
        self._progress_bar.configure(maximum=max(total, 1), value=0)
        self._progress_label.configure(text=f"Déplacement de {total} photo(s)…")
        self._progress_row.pack(fill="x", before=self._validate_btn.master)
        self.update_idletasks()

    def _update_progress(self, done: int, total: int) -> None:
        self._progress_bar.configure(value=done)
        self._progress_label.configure(text=f"Déplacement en cours… {done}/{total}")
        self.update_idletasks()

    def _hide_progress(self) -> None:
        self._progress_row.pack_forget()

    def _on_validate(self) -> None:
        ipp = self._ipp_var.get().strip()
        if not ipp:
            messagebox.showerror("IPP manquant", "Veuillez saisir l'IPP avant de valider.", parent=self)
            return

        date = self._parse_date()
        if date is None:
            messagebox.showerror(
                "Date manquante ou invalide",
                "Veuillez saisir une date de prise de vue valide (JJ/MM/AAAA).",
                parent=self,
            )
            return

        # Un tag tapé dans la barre de recherche mais jamais confirmé par
        # Entrée/clic (oubli fréquent) était jusqu'ici silencieusement
        # ignoré : ni utilisé dans le nom du dossier, ni proposé à
        # l'enregistrement dans tags.txt. On le valide donc explicitement
        # ici, juste avant de collecter les tags.
        self._tag_picker.commit_pending_input()
        tags = self._collect_tags()
        folder_name = mover.build_folder_name(ipp, tags, date)
        dest_dir = self.config.shared_folder / folder_name
        photo_paths = [p.path for p in self.session.sorted_photos()]

        self._show_progress(len(photo_paths))
        try:
            ok = mover.move_session(photo_paths, dest_dir, on_progress=self._update_progress)
        finally:
            self._hide_progress()

        if not ok:
            messagebox.showerror(
                "Dossier partagé inaccessible",
                "Impossible d'accéder au dossier partagé. Les photos restent dans le dossier "
                "entrant ; réessayez une fois le dossier de nouveau accessible.",
                parent=self,
            )
            return

        self._offer_to_save_new_tags(tags)

        self.destroy()
        self.on_resolved("validated", self.session, self._removed_photos)

    def _offer_to_save_new_tags(self, tags: list[str]) -> None:
        new_tags = [t for t in tags if t not in self._available_tags]
        if not new_tags:
            return
        label = ", ".join(f'"{t}"' for t in new_tags)
        if messagebox.askyesno(
            "Nouveaux tags",
            f"Ajouter {label} à la liste des tags prédéfinis, pour les retrouver "
            "dans la recherche la prochaine fois ?",
            parent=self,
        ):
            tags_store.append_tags(self.config.tags_file, new_tags)

    def _on_cancel(self) -> None:
        self.destroy()
        self.on_resolved("cancelled", self.session, self._removed_photos)

    def _on_unidentified(self) -> None:
        if not messagebox.askyesno(
            "Confirmer",
            "Classer ces photos comme non identifiées, pour un tri manuel ultérieur ?",
            parent=self,
        ):
            return

        # Un IPP manquant ne doit pas empêcher d'utiliser les tags déjà
        # choisis pour nommer le dossier (comme pour la validation
        # normale, un tag tapé mais jamais confirmé par Entrée/clic est
        # validé ici avant d'être collecté).
        self._tag_picker.commit_pending_input()
        tags = self._collect_tags()
        date = self._parse_date() or self.session.session_date or datetime.now()
        folder_base = mover.build_folder_name(None, tags, date)
        # L'horodatage précis (heure:minute:seconde) garantit que deux
        # sessions non identifiées portant les mêmes tags et la même date
        # restent dans des dossiers distincts : sans IPP pour les
        # différencier, les regrouper pourrait mélanger les photos de deux
        # patients différents.
        dest_dir = self.config.unidentified_folder / f"{folder_base}_{datetime.now():%H%M%S}"
        photo_paths = [p.path for p in self.session.sorted_photos()]

        self._show_progress(len(photo_paths))
        try:
            ok = mover.move_session(photo_paths, dest_dir, on_progress=self._update_progress)
        finally:
            self._hide_progress()

        if not ok:
            messagebox.showerror(
                "Dossier partagé inaccessible",
                "Impossible d'accéder au dossier partagé. Les photos restent dans le dossier entrant.",
                parent=self,
            )
            return

        if tags:
            self._offer_to_save_new_tags(tags)

        self.destroy()
        self.on_resolved("unidentified", self.session, self._removed_photos)
