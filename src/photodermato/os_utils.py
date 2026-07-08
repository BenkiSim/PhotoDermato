from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def open_path(path: Path) -> None:
    """Ouvre un fichier ou un dossier avec l'application par défaut du
    système (Finder/Explorateur de fichiers, éditeur de texte associé...).
    Lève OSError si l'ouverture échoue."""
    if sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=True)
    elif sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.run(["xdg-open", str(path)], check=True)
