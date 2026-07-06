from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import ExifTags, Image

logger = logging.getLogger(__name__)

_DATETIME_ORIGINAL = 36867
_DATETIME_DIGITIZED = 36868
_DATETIME_MODIFIED = 306


def get_capture_datetime(path: Path) -> Optional[datetime]:
    """Retourne la date/heure de prise de vue (EXIF DateTimeOriginal en
    priorité), ou None si absente/illisible. Ne fait jamais de repli sur la
    date du fichier : ce choix est laissé à l'appelant (ici, l'IHM demande
    une saisie manuelle si aucune date EXIF n'est trouvée sur la session)."""
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if not exif:
                return None

            candidates = []
            try:
                exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
                candidates.append(exif_ifd.get(_DATETIME_ORIGINAL))
                candidates.append(exif_ifd.get(_DATETIME_DIGITIZED))
            except Exception:
                pass
            candidates.append(exif.get(_DATETIME_MODIFIED))

            for value in candidates:
                if not value:
                    continue
                try:
                    return datetime.strptime(value, "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    continue
    except Exception as exc:
        logger.warning("Impossible de lire les métadonnées EXIF de %s : %s", path, exc)
    return None
