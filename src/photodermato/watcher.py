from __future__ import annotations

import logging
import threading
from pathlib import Path

from .config import Config
from .session import SessionManager

logger = logging.getLogger(__name__)


class Watcher:
    """Surveille le dossier entrant par polling.

    Un fichier n'est transmis à la session que lorsque sa taille est restée
    identique pendant `stability_checks` cycles consécutifs : cela évite de
    traiter un fichier que Syncthing est encore en train d'écrire (transfert
    partiel), sans dépendre d'événements filesystem qu'il faudrait
    dédupliquer.
    """

    def __init__(self, config: Config, session_manager: SessionManager):
        self.config = config
        self.session_manager = session_manager
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._known_files: set[Path] = set()
        self._pending: dict[Path, tuple[int, int]] = {}

    def stop(self) -> None:
        self._stop_event.set()

    def pause(self) -> None:
        self._pause_event.set()
        logger.info("Surveillance mise en pause.")

    def resume(self) -> None:
        self._pause_event.clear()
        logger.info("Surveillance reprise.")

    @property
    def is_paused(self) -> bool:
        return self._pause_event.is_set()

    def run(self) -> None:
        logger.info("Surveillance démarrée sur %s", self.config.incoming_folder)
        while not self._stop_event.is_set():
            try:
                if not self._pause_event.is_set():
                    self._poll_once()
            except Exception:
                logger.exception("Erreur inattendue pendant la surveillance du dossier entrant.")
            self._stop_event.wait(self.config.poll_interval_seconds)

    def _poll_once(self) -> None:
        incoming = self.config.incoming_folder
        if not incoming.is_dir():
            logger.error("Dossier entrant introuvable : %s", incoming)
            return

        # Nettoyage des fichiers déjà déplacés/traités, pour ne pas laisser
        # grossir indéfiniment l'ensemble de suivi en mémoire.
        self._known_files = {p for p in self._known_files if p.exists()}

        try:
            candidates = [
                p
                for p in incoming.iterdir()
                if p.is_file() and p.suffix.lower() in self.config.image_extensions
            ]
        except OSError as exc:
            logger.error("Impossible de lister le dossier entrant %s : %s", incoming, exc)
            return

        for path in sorted(candidates, key=lambda p: p.stat().st_mtime):
            if path in self._known_files:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue

            prev_size, stable_count = self._pending.get(path, (None, 0))
            stable_count = stable_count + 1 if prev_size == size else 0
            self._pending[path] = (size, stable_count)

            if stable_count >= self.config.stability_checks:
                del self._pending[path]
                self._known_files.add(path)
                logger.debug("Nouvelle photo stable détectée : %s", path)
                self.session_manager.add_photo(path)

        self.session_manager.check_timeout()
