from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import barcode, exif_utils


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


def build_session(paths: list[Path], ipp_regex: str) -> Session:
    """Construit une session à partir d'une sélection manuelle de photos :
    lit le code-barre et la date EXIF de chacune, et retient le premier IPP
    trouvé parmi la sélection."""
    photos: list[Photo] = []
    ipp: Optional[str] = None
    for path in paths:
        texts = barcode.read_barcode_texts(path)
        candidate = barcode.extract_ipp(texts, ipp_regex) if texts else None
        capture_dt = exif_utils.get_capture_datetime(path)
        photos.append(Photo(path=path, capture_dt=capture_dt))
        if ipp is None and candidate is not None:
            ipp = candidate
    return Session(photos=photos, ipp=ipp)
