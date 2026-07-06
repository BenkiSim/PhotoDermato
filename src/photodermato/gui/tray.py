from __future__ import annotations

import logging
import sys
import threading
from typing import Callable

logger = logging.getLogger(__name__)

try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    # Au-delà d'un simple ImportError, l'import de pystray peut échouer à
    # l'exécution (ex : pas de serveur d'affichage / backend indisponible
    # sur une machine headless) : on désactive alors simplement l'icône
    # plutôt que de laisser planter toute l'application.
    pystray = None  # type: ignore[assignment]


def _build_icon_image():
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, size - 4, size - 4), fill=(30, 120, 200, 255))
    draw.text((size // 2 - 8, size // 2 - 8), "PD", fill="white")
    return img


class TrayIcon:
    """Icône de zone de notification : statut, pause/reprise, sessions
    différées, quitter.

    Support best-effort : fiable sous Windows et Linux. Sous macOS, pystray
    impose que la boucle de l'icône tourne sur le thread principal, ce qui
    est incompatible avec la mainloop Tkinter utilisée ici pour les
    fenêtres de confirmation ; l'icône y est donc désactivée automatiquement
    et l'application continue de fonctionner normalement en arrière-plan
    (fenêtres de confirmation incluses), simplement sans icône visible.
    """

    def __init__(
        self,
        is_paused: Callable[[], bool],
        on_toggle_pause: Callable[[], None],
        on_quit: Callable[[], None],
        list_deferred: Callable[[], list],
        on_resume_deferred: Callable[[object], None],
    ):
        self._is_paused = is_paused
        self._on_toggle_pause = on_toggle_pause
        self._on_quit = on_quit
        self._list_deferred = list_deferred
        self._on_resume_deferred = on_resume_deferred
        self._icon = None

    def start(self) -> None:
        if pystray is None:
            logger.warning("pystray non disponible : l'icône de zone de notification est désactivée.")
            return
        if sys.platform == "darwin":
            logger.warning(
                "Icône de zone de notification désactivée sur macOS (limitation connue de "
                "pystray avec Tkinter) ; l'application continue de fonctionner normalement."
            )
            return
        try:
            self._icon = pystray.Icon("PhotoDermato", _build_icon_image(), "PhotoDermato", menu=self._build_menu())
            threading.Thread(target=self._icon.run, daemon=True).start()
        except Exception:
            logger.exception("Impossible de démarrer l'icône de zone de notification, poursuite sans elle.")
            self._icon = None

    def refresh(self) -> None:
        if self._icon is not None:
            self._icon.menu = self._build_menu()
            self._icon.update_menu()

    def stop(self) -> None:
        if self._icon is not None:
            self._icon.stop()

    def _build_menu(self):
        def toggle_pause(icon, item):
            self._on_toggle_pause()
            self.refresh()

        def quit_app(icon, item):
            self._on_quit()

        deferred = self._list_deferred()
        if deferred:
            deferred_menu = pystray.Menu(
                *(
                    pystray.MenuItem(label, (lambda s: lambda icon, item: self._on_resume_deferred(s))(session))
                    for label, session in deferred
                )
            )
        else:
            deferred_menu = pystray.Menu(pystray.MenuItem("(aucune)", None, enabled=False))

        return pystray.Menu(
            pystray.MenuItem("Reprendre" if self._is_paused() else "Mettre en pause", toggle_pause),
            pystray.MenuItem(f"Sessions différées ({len(deferred)})", deferred_menu),
            pystray.MenuItem("Quitter", quit_app),
        )
