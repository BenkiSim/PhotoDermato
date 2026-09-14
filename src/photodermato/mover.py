from __future__ import annotations

import logging
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

# Caractères interdits dans un nom de fichier/dossier sur Windows (le plus
# restrictif des systèmes cibles), plus les caractères de contrôle.
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTIPLE_SPACES = re.compile(r"\s+")


def sanitize_component(value: str) -> str:
    """Nettoie un composant de nom de dossier/fichier : translittère les
    accents, retire uniquement les caractères réellement interdits sur un
    système de fichiers, et normalise les espaces. Contrairement à une
    simple restriction aux caractères alphanumériques, les espaces sont
    conservés pour que les tags à plusieurs mots (ex: "Dermatite atopique")
    restent lisibles par un humain dans le nom du dossier."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = _INVALID_FILENAME_CHARS.sub("", ascii_only)
    return _MULTIPLE_SPACES.sub(" ", cleaned).strip()


def build_folder_name(ipp: Optional[str], tags: Iterable[str], date: datetime) -> str:
    """Nom de dossier au format diagnostic(s)_JJ-MM-AAAA_IPP : les tags
    (diagnostic) en premier pour regrouper visuellement les dossiers par
    pathologie, la date au format jour-mois-année, l'IPP en dernier.

    `ipp` peut être None/vide (session classée en non identifiée, sans IPP
    connu) : la composante finale est alors simplement omise plutôt que de
    laisser un IPP vide dans le nom — les tags et la date restent malgré
    tout utilisés, pour que le dossier reste lisible et se retrouve
    facilement lors d'un tri manuel ultérieur."""
    parts: list[str] = []
    for tag in tags:
        cleaned = sanitize_component(tag)
        if cleaned:
            parts.append(cleaned)
    parts.append(date.strftime("%d-%m-%Y"))
    if ipp:
        cleaned_ipp = sanitize_component(ipp)
        if cleaned_ipp:
            parts.append(cleaned_ipp)
    return "_".join(parts)


def _unique_destination(dest_dir: Path, filename: str) -> Path:
    target = dest_dir / filename
    if not target.exists():
        return target
    stem, suffix = Path(filename).stem, Path(filename).suffix
    counter = 1
    while True:
        candidate = dest_dir / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def move_session(
    photo_paths: list[Path],
    dest_dir: Path,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> bool:
    """Déplace (jamais copie) les photos vers dest_dir. Si la destination
    est inaccessible (disque non monté, réseau coupé...), n'effectue aucun
    déplacement et renvoie False : les photos restent dans le dossier
    entrant, ni supprimées ni dupliquées, pour un nouvel essai ultérieur.

    Si fourni, on_progress(nombre_déplacées, total) est appelé après chaque
    fichier déplacé, pour permettre à l'IHM d'afficher une barre de
    progression (utile si le dossier partagé est sur un volume réseau
    lent)."""
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Dossier partagé inaccessible, session conservée dans le dossier entrant : %s", exc)
        return False

    total = len(photo_paths)
    moved: list[Path] = []
    try:
        for path in photo_paths:
            if not path.exists():
                logger.warning("Photo introuvable au moment du déplacement (déjà traitée ?) : %s", path)
                continue
            target = _unique_destination(dest_dir, path.name)
            shutil.move(str(path), str(target))
            moved.append(target)
            if on_progress is not None:
                on_progress(len(moved), total)
        logger.info("Session déplacée vers %s (%d photo(s)).", dest_dir, len(moved))
        return True
    except OSError as exc:
        logger.error(
            "Échec du déplacement vers %s après %d photo(s) déplacée(s) : %s", dest_dir, len(moved), exc
        )
        return False
