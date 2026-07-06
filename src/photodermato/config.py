from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "incoming_folder": "./incoming",
    "shared_folder": "./partage",
    "unidentified_subfolder": "_non_identifiees",
    "ipp_regex": r"^(\d+)$",
    "session_window_minutes": 15,
    "poll_interval_seconds": 5,
    "stability_checks": 2,
    "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".tiff"],
    "tags_file": "./tags.txt",
    "log_file": "./logs/photodermato.log",
    "log_level": "INFO",
}


@dataclass
class Config:
    incoming_folder: Path
    shared_folder: Path
    unidentified_subfolder: str
    ipp_regex: str
    session_window_minutes: int
    poll_interval_seconds: int
    stability_checks: int
    image_extensions: list[str]
    tags_file: Path
    log_file: Path
    log_level: str

    @property
    def unidentified_folder(self) -> Path:
        return self.shared_folder / self.unidentified_subfolder


def load_config(path: str | Path) -> Config:
    """Charge config.json ; les clés absentes retombent sur DEFAULTS.

    Les chemins relatifs du fichier de configuration sont résolus par
    rapport au dossier contenant ce fichier (pas au répertoire courant du
    process), pour que la config reste valide quel que soit l'endroit
    d'où l'application est lancée.
    """
    path = Path(path)
    data = dict(DEFAULTS)
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            user_data = json.load(f)
        data.update(user_data)
    else:
        logger.warning(
            "Fichier de configuration %s introuvable, utilisation des valeurs par défaut.", path
        )

    base_dir = path.resolve().parent

    def resolve(value: str) -> Path:
        candidate = Path(value)
        return candidate if candidate.is_absolute() else (base_dir / candidate).resolve()

    return Config(
        incoming_folder=resolve(data["incoming_folder"]),
        shared_folder=resolve(data["shared_folder"]),
        unidentified_subfolder=data["unidentified_subfolder"],
        ipp_regex=data["ipp_regex"],
        session_window_minutes=int(data["session_window_minutes"]),
        poll_interval_seconds=int(data["poll_interval_seconds"]),
        stability_checks=int(data["stability_checks"]),
        image_extensions=[ext.lower() for ext in data["image_extensions"]],
        tags_file=resolve(data["tags_file"]),
        log_file=resolve(data["log_file"]),
        log_level=data["log_level"],
    )
