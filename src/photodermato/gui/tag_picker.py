from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from . import theme


class TagPicker(ttk.Frame):
    """Widget de sélection de tags par recherche : une barre de recherche
    filtre en direct la liste des tags prédéfinis dans une liste déroulante
    (plus pratique qu'une rangée de cases à cocher quand la liste est
    longue) ; les tags choisis apparaissent sous forme de "puces"
    retirables, avec une pastille de couleur reprenant la catégorie du tag
    (déduite des sections de tags.txt) pour repérer vite la bonne famille
    de pathologies. Un texte qui ne correspond à aucun tag existant peut
    être ajouté tel quel (nouveau tag libre) avec Entrée."""

    def __init__(
        self,
        master: tk.Misc,
        available_tags: list[str],
        tag_categories: Optional[dict[str, str]] = None,
        category_colors: Optional[dict[str, str]] = None,
        on_change: Optional[Callable[[], None]] = None,
    ):
        super().__init__(master)
        self.available_tags = available_tags
        self.tag_categories = tag_categories or {}
        self.category_colors = category_colors or {}
        self.selected: list[str] = []
        self._on_change = on_change
        palette = theme.current_palette()
        self._default_dot = palette.muted

        self._chips_frame = ttk.Frame(self)
        self._chips_frame.pack(fill="x")

        search_row = ttk.Frame(self)
        search_row.pack(fill="x", pady=(4, 0))
        ttk.Label(search_row, text="Rechercher / ajouter un tag : ").pack(side="left")
        self._search_var = tk.StringVar()
        self._entry = ttk.Entry(search_row, textvariable=self._search_var)
        self._entry.pack(side="left", fill="x", expand=True)
        self._entry.bind("<KeyRelease>", self._on_key_release)
        self._entry.bind("<Return>", self._on_enter)
        self._entry.bind("<Down>", self._focus_listbox)

        list_row = ttk.Frame(self)
        list_row.pack(fill="x", pady=(2, 0))
        self._listbox = tk.Listbox(
            list_row,
            height=6,
            exportselection=False,
            background=palette.surface,
            foreground=palette.ink,
            selectbackground=palette.accent,
            selectforeground=palette.accent_ink,
            borderwidth=1,
            relief="solid",
            highlightthickness=0,
            font=theme.FONT_BODY,
        )
        self._listbox.pack(side="left", fill="both", expand=True)
        list_scrollbar = ttk.Scrollbar(list_row, orient="vertical", command=self._listbox.yview)
        self._listbox.configure(yscrollcommand=list_scrollbar.set)
        list_scrollbar.pack(side="right", fill="y")
        # Un simple clic ajoute déjà le tag (plus rapide qu'un double-clic à
        # confirmer), la sélection au clavier (flèches + Entrée) fonctionne
        # aussi pour une utilisation sans souris.
        self._listbox.bind("<ButtonRelease-1>", self._on_listbox_activate)
        self._listbox.bind("<Return>", self._on_listbox_activate)

        self._refresh_listbox("")
        self._render_chips()

    # -- recherche ------------------------------------------------------
    def _matching_tags(self, query: str) -> list[str]:
        q = query.strip().lower()
        candidates = [t for t in self.available_tags if t not in self.selected]
        if not q:
            return candidates
        return [t for t in candidates if q in t.lower()]

    def _dot_color(self, tag: str) -> str:
        category = self.tag_categories.get(tag)
        if category is None:
            return self._default_dot
        return self.category_colors.get(category, self._default_dot)

    def _refresh_listbox(self, query: str) -> None:
        self._listbox.delete(0, "end")
        for tag in self._matching_tags(query):
            self._listbox.insert("end", tag)
            self._listbox.itemconfig("end", foreground=self._dot_color(tag))

    def _on_key_release(self, event: tk.Event) -> None:
        if event.keysym in ("Up", "Down", "Return"):
            return
        self._refresh_listbox(self._search_var.get())

    def _on_enter(self, _event: tk.Event) -> Optional[str]:
        # Si un texte était en cours de saisie, Entrée l'ajoute comme tag et
        # s'arrête là ("break" empêche la liaison <Return> globale de la
        # fenêtre de valider toute la session en même temps). Si la barre
        # était vide, il n'y a rien à faire ici : on laisse Entrée continuer
        # son chemin pour que la validation globale s'exécute normalement.
        return "break" if self.commit_pending_input() else None

    def commit_pending_input(self) -> bool:
        """Ajoute comme tag le texte encore présent dans la barre de
        recherche, s'il y en a, sans attendre que l'utilisateur appuie sur
        Entrée. Appelé avant de valider une session : un tag tapé mais non
        confirmé ne doit pas être silencieusement perdu (et donc jamais
        proposé à l'enregistrement dans tags.txt). Renvoie True si un tag a
        effectivement été ajouté."""
        text = self._search_var.get().strip()
        if not text:
            return False
        matches = self._matching_tags(text)
        exact = next((t for t in matches if t.lower() == text.lower()), None)
        self._add_tag(exact or text)
        return True

    def _focus_listbox(self, _event: tk.Event) -> str:
        if self._listbox.size() > 0:
            self._listbox.focus_set()
            self._listbox.selection_clear(0, "end")
            self._listbox.selection_set(0)
            self._listbox.activate(0)
        return "break"

    def _on_listbox_activate(self, _event: tk.Event) -> str:
        selection = self._listbox.curselection()
        if selection:
            self._add_tag(self._listbox.get(selection[0]))
        # Toujours "break" (même sans sélection) : Entrée dans cette liste
        # ne doit jamais valider toute la session par la liaison globale.
        return "break"

    # -- gestion des tags choisis ------------------------------------------
    def _add_tag(self, tag: str) -> None:
        tag = tag.strip()
        if tag and tag not in self.selected:
            self.selected.append(tag)
            self._render_chips()
            if self._on_change is not None:
                self._on_change()
        self._search_var.set("")
        self._refresh_listbox("")
        self._entry.focus_set()

    def _remove_tag(self, tag: str) -> None:
        if tag in self.selected:
            self.selected.remove(tag)
            self._render_chips()
            self._refresh_listbox(self._search_var.get())
            if self._on_change is not None:
                self._on_change()

    def _render_chips(self) -> None:
        for widget in self._chips_frame.winfo_children():
            widget.destroy()
        if not self.selected:
            ttk.Label(self._chips_frame, text="Aucun tag sélectionné.", style="Muted.TLabel").pack(side="left")
            return
        for tag in self.selected:
            chip = ttk.Frame(self._chips_frame, style="Card.TFrame", padding=(8, 4))
            chip.pack(side="left", padx=3, pady=2)
            palette = theme.current_palette()
            tk.Frame(chip, width=8, height=8, background=self._dot_color(tag)).pack(side="left", padx=(0, 6))
            tk.Label(chip, text=tag, background=palette.surface, foreground=palette.ink, font=theme.FONT_BODY).pack(
                side="left"
            )
            close_btn = tk.Label(
                chip,
                text="✕",
                background=palette.surface,
                foreground=palette.muted,
                font=theme.FONT_SMALL,
                cursor="hand2",
                padx=6,
            )
            close_btn.pack(side="left")
            close_btn.bind("<Button-1>", lambda _e, t=tag: self._remove_tag(t))

    def get_selected_tags(self) -> list[str]:
        return list(self.selected)
