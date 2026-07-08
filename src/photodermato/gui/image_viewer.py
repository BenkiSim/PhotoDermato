from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Optional

from PIL import Image, ImageOps, ImageTk

logger = logging.getLogger(__name__)

MIN_SCALE = 0.1
MAX_SCALE = 8.0
ZOOM_STEP = 1.15
INITIAL_WINDOW = (900, 700)


class ImageViewerWindow(tk.Toplevel):
    """Aperçu agrandi et zoomable d'une photo, pour en vérifier le contenu
    (netteté, code-barre lisible, bon patient...). Molette pour zoomer,
    barres de défilement pour se déplacer une fois zoomé."""

    def __init__(self, master: tk.Misc, path: Path):
        super().__init__(master)
        self.title(path.name)
        self.geometry(f"{INITIAL_WINDOW[0]}x{INITIAL_WINDOW[1]}")
        self._scale = 1.0
        self._tk_image: Optional[ImageTk.PhotoImage] = None

        try:
            with Image.open(path) as img:
                self._original: Optional[Image.Image] = ImageOps.exif_transpose(img).convert("RGB")
        except Exception as exc:
            logger.warning("Impossible d'ouvrir l'aperçu de %s : %s", path, exc)
            self._original = None

        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self._canvas = tk.Canvas(container, background="black", highlightthickness=0)
        vbar = ttk.Scrollbar(container, orient="vertical", command=self._canvas.yview)
        hbar = ttk.Scrollbar(container, orient="horizontal", command=self._canvas.xview)
        self._canvas.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")

        if self._original is None:
            self._canvas.create_text(
                20, 20, anchor="nw", text="Aperçu indisponible (image illisible)", fill="white"
            )
        else:
            self.update_idletasks()
            self._fit_to_window()
            self._render()

        self._canvas.bind("<MouseWheel>", self._on_wheel_windows_macos)
        self._canvas.bind("<Button-4>", self._on_wheel_linux_up)
        self._canvas.bind("<Button-5>", self._on_wheel_linux_down)
        self.bind("<Escape>", lambda _e: self.destroy())

        self.lift()
        self.focus_force()

    def _fit_to_window(self) -> None:
        assert self._original is not None
        width, height = self._original.size
        win_w = max(self.winfo_width() - 20, 200)
        win_h = max(self.winfo_height() - 20, 200)
        self._scale = min(win_w / width, win_h / height, 1.0)

    def _render(self) -> None:
        if self._original is None:
            return
        width = max(1, int(self._original.width * self._scale))
        height = max(1, int(self._original.height * self._scale))
        resized = self._original.resize((width, height), Image.LANCZOS)
        self._tk_image = ImageTk.PhotoImage(resized)
        self._canvas.delete("all")
        self._canvas.create_image(0, 0, image=self._tk_image, anchor="nw")
        self._canvas.configure(scrollregion=(0, 0, width, height))

    def _zoom(self, factor: float) -> None:
        if self._original is None:
            return
        new_scale = min(MAX_SCALE, max(MIN_SCALE, self._scale * factor))
        if new_scale == self._scale:
            return
        self._scale = new_scale
        self._render()

    def _on_wheel_windows_macos(self, event: tk.Event) -> None:
        self._zoom(ZOOM_STEP if event.delta > 0 else 1 / ZOOM_STEP)

    def _on_wheel_linux_up(self, _event: tk.Event) -> None:
        self._zoom(ZOOM_STEP)

    def _on_wheel_linux_down(self, _event: tk.Event) -> None:
        self._zoom(1 / ZOOM_STEP)
