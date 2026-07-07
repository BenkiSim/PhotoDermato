from __future__ import annotations

import logging
import multiprocessing
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_DECODE_TIMEOUT_SECONDS = 10

# Les photos de smartphone (12+ mégapixels) font planter certaines versions
# de la bibliothèque native zbar (bug connu avec les grandes images). Un
# code-barre reste parfaitement lisible à une résolution bien plus modeste :
# on réduit l'image avant de la transmettre à zbar, ce qui élimine le
# plantage à la source (en plus d'accélérer la lecture).
_MAX_SCAN_DIMENSION = 1600


def _decode_worker(path_str: str, result_queue: "multiprocessing.Queue") -> None:
    """Exécuté dans un processus séparé. La bibliothèque native zbar peut
    planter (SIGSEGV) sur certaines images ; isoler l'appel dans son propre
    processus garantit qu'un tel plantage ne tue jamais l'application
    principale, seulement cette tentative de lecture."""
    try:
        from PIL import Image, ImageOps
        from pyzbar.pyzbar import decode as zbar_decode

        with Image.open(path_str) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode != "L":
                img = img.convert("L")
            if max(img.width, img.height) > _MAX_SCAN_DIMENSION:
                img.thumbnail((_MAX_SCAN_DIMENSION, _MAX_SCAN_DIMENSION), Image.LANCZOS)
            results = zbar_decode(img)
            texts = [r.data.decode("utf-8", errors="ignore") for r in results]
        result_queue.put(("ok", texts))
    except Exception as exc:
        result_queue.put(("error", str(exc)))


def read_barcode_texts(path: Path) -> list[str]:
    """Lit tous les codes-barres présents sur l'image. Une photo illisible,
    corrompue, ou qui fait planter le décodeur natif zbar, est journalisée
    et traitée comme "aucun code-barre", sans jamais bloquer le traitement
    des autres photos ni l'application elle-même."""
    ctx = multiprocessing.get_context("spawn")
    result_queue: "multiprocessing.Queue" = ctx.Queue()
    process = ctx.Process(target=_decode_worker, args=(str(path), result_queue))
    process.start()
    process.join(_DECODE_TIMEOUT_SECONDS)

    if process.is_alive():
        logger.warning("Lecture du code-barre trop longue, abandon pour %s", path)
        process.terminate()
        process.join()
        return []

    if process.exitcode != 0:
        logger.warning(
            "La lecture du code-barre a échoué anormalement (code retour %s) pour %s, "
            "traitée comme non lisible.",
            process.exitcode,
            path,
        )
        return []

    try:
        status, payload = result_queue.get_nowait()
    except Exception:
        logger.warning("Aucun résultat de lecture du code-barre pour %s", path)
        return []

    if status == "error":
        logger.warning("Photo illisible ou corrompue, lecture du code-barre ignorée pour %s : %s", path, payload)
        return []

    return payload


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
