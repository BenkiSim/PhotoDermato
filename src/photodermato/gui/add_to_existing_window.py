from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable, Optional

from .. import mover
from . import theme

logger = logging.getLogger(__name__)


class AddToExistingWindow(tk.Toplevel):
    """Fenêtre pour ajouter des photos du dossier entrant à un dossier de
    session déjà créé dans le dossier partagé — pour une photo oubliée
    après coup, sans repasser par une nouvelle session complète (IPP,
    tags...). Liste les dossiers existants, le plus récemment créé/modifié
    en premier (cas le plus fréquent : on vient de valider une session et
    on se rend compte qu'il manque une photo)."""

    def __init__(
        self,
        master: tk.Misc,
        shared_folder: Path,
        photo_paths: list[Path],
        on_done: Callable[[Path], None],
    ):
        super().__init__(master)
        self.shared_folder = shared_folder
        self.photo_paths = photo_paths
        self.on_done = on_done
        self._folders: list[Path] = []
        self._visible_folders: list[Path] = []

        palette = theme.current_palette()
        self.configure(background=palette.paper)
        self.title(f"Ajouter {len(photo_paths)} photo(s) à un dossier existant")
        self.geometry("560x520")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._confirm())

        self._build_widgets()
        self._load_folders()
        self.lift()
        self.focus_force()

    def _build_widgets(self) -> None:
        header = ttk.Frame(self, padding=(14, 12, 14, 6))
        header.pack(fill="x")
        ttk.Label(
            header, text=f"{len(self.photo_paths)} photo(s) sélectionnée(s) — choisir le dossier de destination :",
        ).pack(anchor="w")

        search_frame = ttk.Frame(self, padding=(14, 0))
        search_frame.pack(fill="x")
        ttk.Label(search_frame, text="🔎", style="MutedSurface.TLabel").pack(side="left", padx=(0, 4))
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_a: self._refresh_list())
        search_entry = ttk.Entry(search_frame, textvariable=self._search_var)
        search_entry.pack(side="left", fill="x", expand=True)
        search_entry.focus_set()

        list_frame = ttk.Frame(self, padding=14)
        list_frame.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        self._listbox = tk.Listbox(
            list_frame, activestyle="dotbox", exportselection=False,
            yscrollcommand=scrollbar.set, font=theme.FONT_MONO,
        )
        scrollbar.configure(command=self._listbox.yview)
        self._listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._listbox.bind("<Double-Button-1>", lambda _e: self._confirm())

        buttons = ttk.Frame(self, padding=(14, 10))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Annuler", command=self.destroy).pack(side="left")
        ttk.Button(buttons, text="Ajouter", style="Primary.TButton", command=self._confirm).pack(side="right")

    def _load_folders(self) -> None:
        try:
            self._folders = [p for p in self.shared_folder.rglob("*") if p.is_dir()]
        except OSError as exc:
            logger.error("Impossible de lister le dossier partagé %s : %s", self.shared_folder, exc)
            self._folders = []
        # Le plus récemment créé/modifié en premier : c'est presque
        # toujours la session qu'on vient de valider et à laquelle il
        # manque une photo.
        self._folders.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        self._refresh_list()

    def _refresh_list(self) -> None:
        query = self._search_var.get().strip().lower()
        self._listbox.delete(0, "end")
        if query:
            self._visible_folders = [
                f for f in self._folders if query in f.relative_to(self.shared_folder).as_posix().lower()
            ]
        else:
            self._visible_folders = list(self._folders)
        if not self._visible_folders:
            self._listbox.insert("end", "(aucun dossier)")
            self._listbox.configure(state="disabled")
            return
        self._listbox.configure(state="normal")
        for folder in self._visible_folders:
            self._listbox.insert("end", str(folder.relative_to(self.shared_folder)))
        self._listbox.selection_set(0)  # le plus récent présélectionné : Entrée suffit dans le cas courant

    def _confirm(self) -> None:
        if not self._visible_folders:
            messagebox.showinfo("Aucun dossier", "Aucun dossier de destination trouvé.", parent=self)
            return
        selection = self._listbox.curselection()
        if not selection:
            messagebox.showinfo("Aucun dossier sélectionné", "Choisissez un dossier de destination.", parent=self)
            return
        dest_dir = self._visible_folders[selection[0]]

        ok = mover.move_session(self.photo_paths, dest_dir)
        if not ok:
            messagebox.showerror(
                "Dossier inaccessible",
                f"Impossible d'ajouter les photos à :\n{dest_dir}",
                parent=self,
            )
            return

        self.destroy()
        self.on_done(dest_dir)
