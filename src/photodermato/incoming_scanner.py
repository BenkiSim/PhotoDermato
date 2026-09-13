from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from . import exif_utils

logger = logging.getLogger(__name__)


def _capture_order_key(path: Path) -> datetime:
    """Date de prise de vue (EXIF) si disponible, sinon date de modification
    du fichier. Utilisée pour afficher les photos dans leur ordre réel de
    prise de vue plutôt que dans leur ordre d'arrivée sur le disque : les
    deux peuvent diverger lors d'un import groupé (rattrapage après coupure,
    transfert manuel de plusieurs patients à la fois)."""
    dt = exif_utils.get_capture_datetime(path)
    if dt is not None:
        return dt
    try:
        return datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return datetime.max


class IncomingScanner:
    """Détecte les photos du dossier entrant.

    Un fichier n'est signalé comme "stable" (prêt à être affiché) que
    lorsque sa taille est restée identique pendant `stability_checks`
    appels consécutifs à `poll_new_stable_files` : cela évite d'afficher la
    vignette d'un fichier que Syncthing est encore en train d'écrire
    (transfert partiel).
    """

    def __init__(self, incoming_folder: Path, image_extensions: list[str], stability_checks: int):
        self.incoming_folder = incoming_folder
        self.image_extensions = image_extensions
        self.stability_checks = stability_checks
        self._known_files: set[Path] = set()
        self._pending: dict[Path, tuple[int, int]] = {}
        # Rempli à chaque poll_new_stable_files() : évite à l'appelant (la
        # fenêtre principale) de relister le dossier une seconde fois rien
        # que pour détecter les fichiers disparus.
        self.last_candidates: set[Path] = set()

    @property
    def pending_count(self) -> int:
        """Nombre de fichiers vus mais pas encore jugés stables (taille pas
        encore confirmée inchangée sur `stability_checks` appels
        consécutifs) : probablement un transfert encore en cours. Permet à
        l'appelant de proposer une nouvelle vérification bornée sans avoir
        à scanner en continu en arrière-plan."""
        return len(self._pending)

    def list_candidates(self) -> list[Path]:
        """Tous les fichiers image actuellement présents dans le dossier
        entrant (stables ou non), pour permettre de détecter ceux qui ont
        disparu (déplacés) depuis le dernier appel."""
        if not self.incoming_folder.is_dir():
            return []
        try:
            return [
                p
                for p in self.incoming_folder.iterdir()
                if p.is_file() and p.suffix.lower() in self.image_extensions
            ]
        except OSError as exc:
            logger.error("Impossible de lister le dossier entrant %s : %s", self.incoming_folder, exc)
            return []

    def poll_new_stable_files(self) -> list[Path]:
        """Renvoie les fichiers nouvellement stables depuis le dernier
        appel, triés par date réelle de prise de vue."""
        candidates = self.list_candidates()
        candidates_set = set(candidates)
        self.last_candidates = candidates_set
        # Un fichier connu a disparu s'il ne fait plus partie du listage
        # qu'on vient de faire : évite un appel .exists() (donc un accès
        # disque) par fichier déjà connu à chaque cycle, coûteux dès que le
        # dossier entrant accumule beaucoup de photos.
        self._known_files &= candidates_set

        newly_stable: list[Path] = []
        for path in candidates:
            if path in self._known_files:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue

            prev_size, stable_count = self._pending.get(path, (None, 0))
            stable_count = stable_count + 1 if prev_size == size else 0
            self._pending[path] = (size, stable_count)

            if stable_count >= self.stability_checks:
                del self._pending[path]
                self._known_files.add(path)
                newly_stable.append(path)

        return sorted(newly_stable, key=_capture_order_key)
