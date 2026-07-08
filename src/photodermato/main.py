from __future__ import annotations

import argparse
import logging
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from PIL import Image, ImageOps, ImageTk

from . import exif_utils, os_utils
from .config import load_config
from .gui.confirmation_window import ConfirmationWindow
from .gui.image_viewer import ImageViewerWindow
from .incoming_scanner import IncomingScanner
from .logging_config import setup_logging
from .session import Session, build_session

logger = logging.getLogger(__name__)

GRID_THUMBNAIL_SIZE = (140, 140)
LIST_THUMBNAIL_SIZE = (56, 56)
GRID_COLUMNS = 5
DRAG_THRESHOLD_PX = 3
DATE_LABEL_NORMAL = {"font": ("TkDefaultFont", 9), "foreground": "#555555"}
DATE_LABEL_HIGHLIGHT = {"font": ("TkDefaultFont", 9, "bold"), "foreground": "#a6640a"}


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
        self._view_mode = "list"  # "list" ou "grid"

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

        ttk.Label(toolbar, text="  Affichage : ").pack(side="left", padx=(16, 0))
        self._list_mode_btn = ttk.Button(
            toolbar, text="☰ Liste", command=lambda: self._set_view_mode("list")
        )
        self._list_mode_btn.pack(side="left")
        self._grid_mode_btn = ttk.Button(
            toolbar, text="▦ Grille", command=lambda: self._set_view_mode("grid")
        )
        self._grid_mode_btn.pack(side="left", padx=(4, 0))
        self._update_view_mode_buttons()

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

    def _update_view_mode_buttons(self) -> None:
        self._list_mode_btn.state(["disabled" if self._view_mode == "list" else "!disabled"])
        self._grid_mode_btn.state(["disabled" if self._view_mode == "grid" else "!disabled"])

    def _set_view_mode(self, mode: str) -> None:
        if mode == self._view_mode:
            return
        self._view_mode = mode
        self._update_view_mode_buttons()

        selected_paths = {p for p, var in self._selected_vars.items() if var.get()}
        paths = list(self._ordered_paths)
        for path in paths:
            self._cells[path].destroy()
        self._cells.clear()
        self._selected_vars.clear()
        self._thumbnail_refs.clear()
        self._ordered_paths.clear()

        for path in paths:
            self._add_thumbnail(path)
            if path in selected_paths:
                self._selected_vars[path].set(1)

        self._relayout()
        self._update_selection_count()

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

    def _format_capture_dt(self, path: Path) -> str:
        dt = exif_utils.get_capture_datetime(path)
        if dt is not None:
            return dt.strftime("%d/%m/%Y %H:%M:%S")
        return "Date de prise de vue inconnue"

    def _bind_drag(self, *widgets: tk.Widget) -> None:
        for widget in widgets:
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)
            widget.bind("<ButtonRelease-1>", self._on_drag_end)

    def _bind_hover_highlight(self, date_label: tk.Label, *hover_widgets: tk.Widget) -> None:
        def on_enter(_e: tk.Event) -> None:
            date_label.configure(**DATE_LABEL_HIGHLIGHT)

        def on_leave(_e: tk.Event) -> None:
            date_label.configure(**DATE_LABEL_NORMAL)

        for widget in hover_widgets:
            widget.bind("<Enter>", on_enter)
            widget.bind("<Leave>", on_leave)

    def _make_zoom_button(self, master: tk.Misc, path: Path) -> tk.Label:
        zoom_btn = tk.Label(
            master, text="🔍", background="#222222", foreground="white", cursor="hand2", padx=3
        )
        zoom_btn.bind("<Button-1>", lambda e, p=path: ImageViewerWindow(self.root, p))
        return zoom_btn

    def _add_thumbnail(self, path: Path) -> None:
        if path in self._selected_vars:
            return
        var = tk.IntVar(value=0)
        if self._view_mode == "list":
            cell = self._build_list_row(path, var)
        else:
            cell = self._build_grid_cell(path, var)

        self._selected_vars[path] = var
        self._cells[path] = cell
        self._ordered_paths.append(path)

    def _build_grid_cell(self, path: Path, var: tk.IntVar) -> ttk.Frame:
        cell = ttk.Frame(self._grid_frame, padding=6, relief="groove", borderwidth=1)
        thumb = self._load_thumbnail(path, GRID_THUMBNAIL_SIZE)
        if thumb is not None:
            self._thumbnail_refs[path] = thumb
            image_container = tk.Frame(cell)
            image_container.pack()
            image_label = ttk.Label(image_container, image=thumb)
            image_label.pack()
            image_label.bind("<Double-Button-1>", lambda e, p=path: ImageViewerWindow(self.root, p))
            zoom_btn = self._make_zoom_button(image_container, path)
            zoom_btn.place(relx=1.0, rely=0.0, anchor="ne", x=-2, y=2)
        else:
            image_label = ttk.Label(cell, text="(illisible)", width=18, anchor="center")
            image_label.pack(ipady=50)

        date_label = tk.Label(cell, text=self._format_capture_dt(path), **DATE_LABEL_NORMAL)
        date_label.pack(pady=(2, 0))
        self._bind_hover_highlight(date_label, cell, image_label)

        ttk.Checkbutton(cell, text=path.name, variable=var, command=self._update_selection_count).pack(
            fill="x"
        )

        # Un glisser commencé sur la vignette ou le fond de la cellule doit
        # aussi déclencher la sélection par rectangle (la case à cocher,
        # elle, garde son comportement de bascule au clic simple).
        self._bind_drag(cell, image_label)
        return cell

    def _build_list_row(self, path: Path, var: tk.IntVar) -> ttk.Frame:
        row = ttk.Frame(self._grid_frame, padding=4, relief="groove", borderwidth=1)
        ttk.Checkbutton(row, variable=var, command=self._update_selection_count).pack(side="left")

        thumb = self._load_thumbnail(path, LIST_THUMBNAIL_SIZE)
        if thumb is not None:
            self._thumbnail_refs[path] = thumb
            image_container = tk.Frame(row)
            image_container.pack(side="left", padx=6)
            image_label = ttk.Label(image_container, image=thumb)
            image_label.pack()
            image_label.bind("<Double-Button-1>", lambda e, p=path: ImageViewerWindow(self.root, p))
            zoom_btn = self._make_zoom_button(image_container, path)
            zoom_btn.place(relx=1.0, rely=0.0, anchor="ne")
        else:
            image_label = ttk.Label(row, text="(illisible)", width=10, anchor="center")
            image_label.pack(side="left", padx=6)

        name_label = ttk.Label(row, text=path.name, width=32, anchor="w")
        name_label.pack(side="left", padx=6)

        date_label = tk.Label(row, text=self._format_capture_dt(path), **DATE_LABEL_NORMAL)
        date_label.pack(side="left", padx=6)
        self._bind_hover_highlight(date_label, row, image_label, name_label)

        self._bind_drag(row, image_label, name_label)
        return row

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

        if self._view_mode == "list":
            self._grid_frame.columnconfigure(0, weight=1)
            for index, path in enumerate(self._ordered_paths):
                self._cells[path].grid(row=index, column=0, padx=4, pady=2, sticky="ew")
        else:
            for index, path in enumerate(self._ordered_paths):
                row, col = divmod(index, GRID_COLUMNS)
                self._cells[path].grid(row=row, column=col, padx=4, pady=4, sticky="n")

    def _load_thumbnail(self, path: Path, size: tuple[int, int]) -> Optional[ImageTk.PhotoImage]:
        try:
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail(size)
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
