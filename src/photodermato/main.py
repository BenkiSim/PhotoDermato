from __future__ import annotations

import argparse
import logging
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from PIL import Image, ImageOps, ImageTk

from . import os_utils
from .config import load_config
from .gui.confirmation_window import ConfirmationWindow
from .gui.image_viewer import ImageViewerWindow
from .incoming_scanner import IncomingScanner
from .logging_config import setup_logging
from .session import Session, build_session

logger = logging.getLogger(__name__)

THUMBNAIL_SIZE = (140, 140)
GRID_COLUMNS = 5
DRAG_THRESHOLD_PX = 3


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
        self._current_dialog: Optional[ConfirmationWindow] = None
        self._drag_start: Optional[tuple[float, float]] = None
        self._drag_rect_id: Optional[int] = None

        self.root = tk.Tk()
        self.root.title("PhotoDermato — dossier entrant")
        self.root.geometry("980x720")

        self._build_widgets()
        self._refresh_incoming()

    def run(self) -> None:
        logger.info("PhotoDermato démarré (tri manuel).")
        self.root.mainloop()

    # -- construction -------------------------------------------------
    def _build_widgets(self) -> None:
        toolbar = ttk.Frame(self.root, padding=8)
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Ouvrir le dossier entrant", command=self._open_incoming_folder).pack(
            side="left"
        )
        ttk.Button(toolbar, text="Ouvrir le dossier partagé", command=self._open_shared_folder).pack(
            side="left", padx=8
        )

        content = ttk.Frame(self.root)
        content.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self._canvas = tk.Canvas(content, highlightthickness=0)
        scrollbar = ttk.Scrollbar(content, orient="vertical", command=self._canvas.yview)
        self._grid_frame = ttk.Frame(self._canvas)
        self._grid_frame.bind(
            "<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        )
        self._canvas.create_window((0, 0), window=self._grid_frame, anchor="nw")
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        for widget in (self._canvas, self._grid_frame):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)

        self._empty_label = ttk.Label(
            self._grid_frame, text="Aucune photo dans le dossier entrant pour le moment.", padding=20
        )
        self._empty_label.grid(row=0, column=0)

        bottom = ttk.Frame(self.root, padding=8)
        bottom.pack(fill="x")
        self._selection_label = ttk.Label(bottom, text="0 photo(s) sélectionnée(s)")
        self._selection_label.pack(side="left")
        ttk.Button(
            bottom,
            text="Créer une session avec la sélection",
            command=self._create_session_from_selection,
        ).pack(side="right")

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

    # -- sélection par glisser-déposer (rectangle) -------------------------
    def _grid_relative_point(self, event: tk.Event) -> tuple[float, float]:
        return (
            event.x_root - self._grid_frame.winfo_rootx(),
            event.y_root - self._grid_frame.winfo_rooty(),
        )

    def _on_drag_start(self, event: tk.Event) -> None:
        self._drag_start = self._grid_relative_point(event)
        if self._drag_rect_id is not None:
            self._canvas.delete(self._drag_rect_id)
            self._drag_rect_id = None

    def _on_drag_motion(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        x1, y1 = self._grid_relative_point(event)
        if self._drag_rect_id is None:
            self._drag_rect_id = self._canvas.create_rectangle(
                x0, y0, x1, y1, outline="#3399ff", width=2, dash=(4, 2)
            )
        else:
            self._canvas.coords(self._drag_rect_id, x0, y0, x1, y1)

    def _on_drag_end(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        x1, y1 = self._grid_relative_point(event)
        self._drag_start = None
        if self._drag_rect_id is not None:
            self._canvas.delete(self._drag_rect_id)
            self._drag_rect_id = None

        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        if (right - left) < DRAG_THRESHOLD_PX and (bottom - top) < DRAG_THRESHOLD_PX:
            return  # simple clic, pas un glisser : on ne touche pas à la sélection

        for path in self._ordered_paths:
            cell = self._cells[path]
            cx0, cy0 = cell.winfo_x(), cell.winfo_y()
            cx1, cy1 = cx0 + cell.winfo_width(), cy0 + cell.winfo_height()
            intersects = cx0 < right and cx1 > left and cy0 < bottom and cy1 > top
            self._selected_vars[path].set(1 if intersects else 0)
        self._update_selection_count()

    # -- rafraîchissement du dossier entrant -----------------------------
    def _refresh_incoming(self) -> None:
        try:
            candidates = set(self.scanner.list_candidates())
            new_paths = self.scanner.poll_new_stable_files()
        except Exception:
            logger.exception("Erreur pendant le rafraîchissement du dossier entrant.")
            candidates, new_paths = set(), []

        vanished = [p for p in self._ordered_paths if p not in candidates]
        for path in vanished:
            self._remove_thumbnail(path)

        for path in new_paths:
            self._add_thumbnail(path)

        if vanished or new_paths:
            self._relayout()

        self.root.after(max(1, self.config.poll_interval_seconds) * 1000, self._refresh_incoming)

    def _add_thumbnail(self, path: Path) -> None:
        if path in self._selected_vars:
            return
        cell = ttk.Frame(self._grid_frame, padding=6, relief="groove", borderwidth=1)
        var = tk.IntVar(value=0)
        thumb = self._load_thumbnail(path)
        if thumb is not None:
            self._thumbnail_refs[path] = thumb
            image_label = ttk.Label(cell, image=thumb)
            image_label.pack()
            image_label.bind("<Double-Button-1>", lambda e, p=path: ImageViewerWindow(self.root, p))
        else:
            image_label = ttk.Label(cell, text="(illisible)", width=18, anchor="center")
            image_label.pack(ipady=50)
        ttk.Checkbutton(cell, text=path.name, variable=var, command=self._update_selection_count).pack(
            fill="x"
        )

        # Un glisser commencé sur la vignette ou le fond de la cellule doit
        # aussi déclencher la sélection par rectangle (la case à cocher,
        # elle, garde son comportement de bascule au clic simple).
        for widget in (cell, image_label):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)

        self._selected_vars[path] = var
        self._cells[path] = cell
        self._ordered_paths.append(path)

    def _remove_thumbnail(self, path: Path) -> None:
        cell = self._cells.pop(path, None)
        if cell is not None:
            cell.destroy()
        self._selected_vars.pop(path, None)
        self._thumbnail_refs.pop(path, None)
        if path in self._ordered_paths:
            self._ordered_paths.remove(path)

    def _relayout(self) -> None:
        if self._ordered_paths:
            self._empty_label.grid_remove()
        else:
            self._empty_label.grid()
        for index, path in enumerate(self._ordered_paths):
            row, col = divmod(index, GRID_COLUMNS)
            self._cells[path].grid(row=row, column=col, padx=4, pady=4, sticky="n")

    def _load_thumbnail(self, path: Path) -> Optional[ImageTk.PhotoImage]:
        try:
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail(THUMBNAIL_SIZE)
                return ImageTk.PhotoImage(img)
        except Exception as exc:
            logger.warning("Impossible de générer la vignette pour %s : %s", path, exc)
            return None

    def _update_selection_count(self) -> None:
        count = sum(1 for var in self._selected_vars.values() if var.get())
        self._selection_label.config(text=f"{count} photo(s) sélectionnée(s)")

    # -- création de session ----------------------------------------------
    def _create_session_from_selection(self) -> None:
        if self._current_dialog is not None:
            messagebox.showinfo(
                "Session en cours", "Terminez d'abord la fenêtre de session déjà ouverte.", parent=self.root
            )
            return
        selected = [p for p in self._ordered_paths if self._selected_vars[p].get()]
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
        self._update_selection_count()


def main() -> None:
    parser = argparse.ArgumentParser(description="PhotoDermato - tri des photos médicales")
    parser.add_argument("--config", default="config.json", help="Chemin vers config.json")
    args = parser.parse_args()

    app = App(args.config)
    app.run()


if __name__ == "__main__":
    main()
