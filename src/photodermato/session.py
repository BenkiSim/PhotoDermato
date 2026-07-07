from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import barcode, exif_utils
from .config import Config

logger = logging.getLogger(__name__)


@dataclass
class Photo:
    path: Path
    capture_dt: Optional[datetime]


@dataclass
class Session:
    photos: list[Photo]
    ipp: Optional[str]
    created_at: float = field(default_factory=time.time)

    @property
    def session_date(self) -> Optional[datetime]:
        """Date de prise de vue de la session : la plus ancienne date EXIF
        disponible parmi les photos. None si aucune photo de la session n'a
        d'EXIF exploitable (l'IHM demande alors une saisie manuelle)."""
        dated = [p.capture_dt for p in self.photos if p.capture_dt is not None]
        return min(dated) if dated else None

    def sorted_photos(self) -> list[Photo]:
        def sort_key(p: Photo):
            if p.capture_dt is not None:
                return (0, p.capture_dt)
            return (1, datetime.fromtimestamp(p.path.stat().st_mtime) if p.path.exists() else datetime.min)

        return sorted(self.photos, key=sort_key)


class _OpenGroup:
    def __init__(self):
        self.photos: list[Photo] = []
        self.ipp: Optional[str] = None
        self.last_activity: float = time.time()
        self.last_capture_dt: Optional[datetime] = None

    def add(self, photo: Photo, ipp_candidate: Optional[str]) -> None:
        self.photos.append(photo)
        self.last_activity = time.time()
        if photo.capture_dt is not None:
            if self.last_capture_dt is None or photo.capture_dt > self.last_capture_dt:
                self.last_capture_dt = photo.capture_dt
        if self.ipp is None and ipp_candidate is not None:
            self.ipp = ipp_candidate


class SessionManager:
    """Regroupe les photos entrantes en sessions.

    Règles de regroupement (validées avec l'utilisateur) :
    - une session accumule toutes les photos jusqu'à ce qu'aucune nouvelle
      photo ne soit ajoutée pendant `session_window_minutes` (fenêtre
      glissante, réinitialisée à chaque nouvelle photo) ;
    - dès qu'une étiquette (code-barre) est identifiée et correspond à un
      IPP différent de celui de la session en cours (ou que la session en
      cours n'a pas encore d'IPP), la session en cours est clôturée
      immédiatement et une nouvelle session démarre avec cette photo ;
    - dès que l'écart entre les dates de prise de vue (EXIF) de deux photos
      consécutives dépasse `session_window_minutes`, la session est
      également clôturée, même sans étiquette relue avec succès. Ce
      deuxième critère couvre le cas d'un import groupé (rattrapage après
      coupure, transfert manuel) où de nombreuses photos de patients
      différents arrivent d'un coup : sans lui, une étiquette mal lue
      (angle, flou) empêcherait toute séparation entre deux patients.

    Thread-safe : `add_photo` est appelé depuis le thread de surveillance,
    et les sessions terminées sont poussées dans `ready_queue`, consommée
    par le thread de l'interface graphique.
    """

    def __init__(self, config: Config, ready_queue: "queue.Queue[Session]"):
        self.config = config
        self.ready_queue = ready_queue
        self._lock = threading.Lock()
        self._group: Optional[_OpenGroup] = None

    def add_photo(self, path: Path) -> None:
        texts = barcode.read_barcode_texts(path)
        ipp_candidate = barcode.extract_ipp(texts, self.config.ipp_regex) if texts else None
        capture_dt = exif_utils.get_capture_datetime(path)
        photo = Photo(path=path, capture_dt=capture_dt)

        with self._lock:
            if self._group is not None and self._group.photos and self._should_split(photo, ipp_candidate):
                self._finalize_locked()

            if self._group is None:
                self._group = _OpenGroup()

            self._group.add(photo, ipp_candidate)

    def _should_split(self, photo: Photo, ipp_candidate: Optional[str]) -> bool:
        group = self._group
        if ipp_candidate is not None and (group.ipp is None or group.ipp != ipp_candidate):
            return True
        if photo.capture_dt is not None and group.last_capture_dt is not None:
            gap_minutes = abs((photo.capture_dt - group.last_capture_dt).total_seconds()) / 60
            if gap_minutes > self.config.session_window_minutes:
                return True
        return False

    def check_timeout(self) -> None:
        with self._lock:
            if self._group is None or not self._group.photos:
                return
            elapsed_minutes = (time.time() - self._group.last_activity) / 60
            if elapsed_minutes >= self.config.session_window_minutes:
                self._finalize_locked()

    def flush(self) -> None:
        """Clôture immédiatement la session en cours (utilisé à l'arrêt de
        l'application, pour ne perdre aucune photo déjà reçue)."""
        with self._lock:
            self._finalize_locked()

    def _finalize_locked(self) -> None:
        if self._group is None or not self._group.photos:
            self._group = None
            return
        session = Session(photos=self._group.photos, ipp=self._group.ipp)
        self._group = None
        logger.info(
            "Session prête : %d photo(s), IPP=%s", len(session.photos), session.ipp or "inconnu"
        )
        self.ready_queue.put(session)
