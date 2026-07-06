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
