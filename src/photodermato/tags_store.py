from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def load_tags(path: Path) -> list[str]:
    """Relit le fichier de tags à chaque appel (pas de cache), pour que les
    modifications faites par un utilisateur non technique soient prises en
    compte sans redémarrer l'application."""
    if not path.exists():
        logger.warning("Fichier de tags %s introuvable.", path)
        return []

    tags: list[str] = []
    seen: set[str] = set()
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            tag = line.strip()
            if not tag or tag.startswith("#"):
                continue
            if tag not in seen:
                tags.append(tag)
                seen.add(tag)
    return tags


def append_tags(path: Path, new_tags: list[str]) -> None:
    """Ajoute de nouveaux tags à la fin du fichier (sans doublon avec les
    tags déjà présents), pour harmoniser au fil du temps les tags/pathologies
    utilisés d'une session à l'autre."""
    existing = set(load_tags(path))
    to_add = [tag for tag in new_tags if tag not in existing]
    if not to_add:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for tag in to_add:
            f.write(tag + "\n")
