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
from .image_viewer import ImageViewerWindow

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = (160, 160)
DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%Y%m%d")


class ConfirmationWindow(tk.Toplevel):
    """Fenêtre de confirmation d'une session (sélection manuelle de photos
    faite dans la fenêtre principale) : vignettes, IPP, date, tags.

    `on_resolved(action, session)` est appelé à la fermeture, avec
    action = "validated" | "cancelled" | "unidentified".
    """

    def __init__(
        self,
        master: tk.Misc,
        session: Session,
        config: Config,
        on_resolved: Callable[[str, Session], None],
    ):
        super().__init__(master)
        self.session = session
        self.config = config
        self.on_resolved = on_resolved
        self._thumbnail_refs: list[ImageTk.PhotoImage] = []
        self._selected_tags_order: list[str] = []

        self.title("Nouvelle session photo - PhotoDermato")
        self.geometry("860x680")
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        self._build_widgets()
        self.lift()
        self.focus_force()

    # ------------------------------------------------------------------
    def _build_widgets(self) -> None:
        photos = self.session.sorted_photos()

        header = ttk.Frame(self, padding=10)
        header.pack(fill="x")

        if self.session.ipp:
            ttk.Label(
                header,
                text=f"IPP détecté : {self.session.ipp}",
                font=("TkDefaultFont", 14, "bold"),
            ).pack(anchor="w")
            self._ipp_var = tk.StringVar(value=self.session.ipp)
        else:
            ttk.Label(
                header,
                text="⚠ IPP non détecté — saisie manuelle requise",
                foreground="red",
                font=("TkDefaultFont", 12, "bold"),
            ).pack(anchor="w")
            ipp_row = ttk.Frame(header)
            ipp_row.pack(anchor="w", pady=(4, 0))
            ttk.Label(ipp_row, text="IPP : ").pack(side="left")
            self._ipp_var = tk.StringVar()
            ttk.Entry(ipp_row, textvariable=self._ipp_var, width=20).pack(side="left")

        session_date = self.session.session_date
        date_row = ttk.Frame(header)
        date_row.pack(anchor="w", pady=(8, 0))
        if session_date:
            ttk.Label(date_row, text=f"Date de prise de vue : {session_date:%d/%m/%Y}").pack(side="left")
            self._date_var = tk.StringVar(value=session_date.strftime("%d/%m/%Y"))
        else:
            ttk.Label(
                date_row,
                text="⚠ Date de prise de vue inconnue — saisie manuelle requise (JJ/MM/AAAA) : ",
                foreground="red",
            ).pack(side="left")
            self._date_var = tk.StringVar()
            ttk.Entry(date_row, textvariable=self._date_var, width=12).pack(side="left")

        # -- vignettes, dans l'ordre chronologique --------------------
        thumb_outer = ttk.LabelFrame(self, text="Photos de la session", padding=8)
        thumb_outer.pack(fill="both", expand=True, padx=10, pady=10)

        canvas = tk.Canvas(thumb_outer, height=210, highlightthickness=0)
        scrollbar = ttk.Scrollbar(thumb_outer, orient="horizontal", command=canvas.xview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(xscrollcommand=scrollbar.set)
        canvas.pack(side="top", fill="both", expand=True)
        scrollbar.pack(side="bottom", fill="x")

        for photo in photos:
            cell = ttk.Frame(inner, padding=5)
            cell.pack(side="left")
            thumb = self._load_thumbnail(photo.path)
            if thumb is not None:
                thumb_label = ttk.Label(cell, image=thumb)
                thumb_label.pack()
                thumb_label.bind(
                    "<Double-Button-1>", lambda e, p=photo.path: ImageViewerWindow(self, p)
                )
            else:
                ttk.Label(cell, text="(illisible)", width=20, anchor="center").pack(ipady=60)
            caption = photo.capture_dt.strftime("%H:%M:%S") if photo.capture_dt else photo.path.name
            ttk.Label(cell, text=caption).pack()

        # -- tags -------------------------------------------------------
        tags_frame = ttk.LabelFrame(self, text="Tags", padding=10)
        tags_frame.pack(fill="x", padx=10, pady=(0, 10))

        self._available_tags = tags_store.load_tags(self.config.tags_file)
        tags_header = ttk.Frame(tags_frame)
        tags_header.pack(fill="x")
        ttk.Button(tags_header, text="Modifier la liste des tags", command=self._open_tags_file).pack(
            side="right"
        )

        checks_row = ttk.Frame(tags_frame)
        checks_row.pack(fill="x")
        for tag in self._available_tags:
            var = tk.IntVar(value=0)
            ttk.Checkbutton(
                checks_row,
                text=tag,
                variable=var,
                command=lambda t=tag, v=var: self._on_tag_toggled(t, v),
            ).pack(side="left", padx=4)

        free_row = ttk.Frame(tags_frame)
        free_row.pack(fill="x", pady=(8, 0))
        ttk.Label(free_row, text="Tags supplémentaires (séparés par des virgules) : ").pack(side="left")
        self._free_text_var = tk.StringVar()
        ttk.Entry(free_row, textvariable=self._free_text_var).pack(side="left", fill="x", expand=True)

        # -- boutons ------------------------------------------------------
        buttons = ttk.Frame(self, padding=10)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Valider et déplacer", command=self._on_validate).pack(side="left")
        ttk.Button(buttons, text="Annuler", command=self._on_cancel).pack(side="left", padx=8)
        ttk.Button(buttons, text="Classer en non identifié", command=self._on_unidentified).pack(side="right")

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

    def _on_tag_toggled(self, tag: str, var: "tk.IntVar") -> None:
        if var.get():
            if tag not in self._selected_tags_order:
                self._selected_tags_order.append(tag)
        elif tag in self._selected_tags_order:
            self._selected_tags_order.remove(tag)

    # -- actions ----------------------------------------------------------
    def _collect_tags(self) -> list[str]:
        tags = list(self._selected_tags_order)
        free_text = self._free_text_var.get().strip()
        if free_text:
            for part in free_text.replace(";", ",").split(","):
                part = part.strip()
                if part:
                    tags.append(part)
        return tags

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

        tags = self._collect_tags()
        folder_name = mover.build_folder_name(ipp, tags, date)
        dest_dir = self.config.shared_folder / folder_name
        photo_paths = [p.path for p in self.session.sorted_photos()]

        if not mover.move_session(photo_paths, dest_dir):
            messagebox.showerror(
                "Dossier partagé inaccessible",
                "Impossible d'accéder au dossier partagé. Les photos restent dans le dossier "
                "entrant ; réessayez une fois le dossier de nouveau accessible.",
                parent=self,
            )
            return

        self._offer_to_save_new_tags(tags)

        self.destroy()
        self.on_resolved("validated", self.session)

    def _offer_to_save_new_tags(self, tags: list[str]) -> None:
        new_tags = [t for t in tags if t not in self._available_tags]
        if not new_tags:
            return
        label = ", ".join(f'"{t}"' for t in new_tags)
        if messagebox.askyesno(
            "Nouveaux tags",
            f"Ajouter {label} à la liste des tags prédéfinis, pour qu'ils apparaissent "
            "comme cases à cocher la prochaine fois ?",
            parent=self,
        ):
            tags_store.append_tags(self.config.tags_file, new_tags)

    def _on_cancel(self) -> None:
        self.destroy()
        self.on_resolved("cancelled", self.session)

    def _on_unidentified(self) -> None:
        if not messagebox.askyesno(
            "Confirmer",
            "Classer ces photos comme non identifiées, pour un tri manuel ultérieur ?",
            parent=self,
        ):
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest_dir = self.config.unidentified_folder / timestamp
        photo_paths = [p.path for p in self.session.sorted_photos()]

        if not mover.move_session(photo_paths, dest_dir):
            messagebox.showerror(
                "Dossier partagé inaccessible",
                "Impossible d'accéder au dossier partagé. Les photos restent dans le dossier entrant.",
                parent=self,
            )
            return

        self.destroy()
        self.on_resolved("unidentified", self.session)
