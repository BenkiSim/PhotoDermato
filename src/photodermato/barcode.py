from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps
from pyzbar.pyzbar import decode as zbar_decode

logger = logging.getLogger(__name__)


def read_barcode_texts(path: Path) -> list[str]:
    """Lit tous les codes-barres présents sur l'image. Une photo illisible
    ou corrompue est journalisée et traitée comme "aucun code-barre",
    sans lever d'exception (ne doit jamais bloquer le traitement des
    autres photos)."""
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode != "L":
                img = img.convert("L")
            results = zbar_decode(img)
            return [r.data.decode("utf-8", errors="ignore") for r in results]
    except Exception as exc:
        logger.warning("Photo illisible ou corrompue, lecture du code-barre ignorée pour %s : %s", path, exc)
        return []


def extract_ipp(texts: list[str], pattern: str) -> Optional[str]:
    """Applique la regex configurée au contenu de chaque code-barre lu et
    renvoie le premier IPP trouvé. Si la regex a un groupe de capture, sa
    valeur est utilisée ; sinon, la correspondance entière est utilisée."""
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        logger.error("Regex IPP invalide (%s) : %s", pattern, exc)
        return None

    for text in texts:
        match = regex.search(text)
        if match:
            return match.group(1) if match.groups() else match.group(0)
    return None
