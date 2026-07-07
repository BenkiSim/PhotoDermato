from __future__ import annotations

from datetime import datetime
from pathlib import Path

import barcode.codex
from barcode.writer import ImageWriter
from PIL import Image
import piexif
import pytest


class _Code128NoStartOptimization(barcode.codex.Code128):
    """python-barcode fusionne par défaut le symbole de démarrage avec la
    première paire de chiffres (optimisation de taille). Ce raccourci est mal
    décodé aussi bien par zbar que par zxing-cpp : un contenu commençant par
    deux chiffres identiques (ex: "999888") se retrouve tronqué à la lecture
    (ex: "9888") avec les deux décodeurs. Ce n'est donc pas un bug de
    l'application ni d'un décodeur en particulier, mais un Code128 non
    conforme produit par cette optimisation de python-barcode. On la
    désactive ici pour générer des images de test fidèles à un encodage
    Code128 standard."""

    def _try_to_optimize(self, encoded: list[int]) -> list[int]:
        return encoded


def _make_barcode_image(content: str, path_stub: Path) -> Path:
    code = _Code128NoStartOptimization(content, writer=ImageWriter())
    saved_path = code.save(str(path_stub), options={"write_text": False, "quiet_zone": 4})
    return Path(saved_path)


@pytest.fixture
def make_barcode_photo(tmp_path: Path):
    def _make(content: str, filename: str = "etiquette.jpg", capture_dt: datetime | None = None) -> Path:
        stub = tmp_path / f"{Path(filename).stem}_src"
        generated = _make_barcode_image(content, stub)

        dest = tmp_path / filename
        img = Image.open(generated).convert("RGB")

        exif_bytes = None
        if capture_dt is not None:
            exif_dict = {"Exif": {piexif.ExifIFD.DateTimeOriginal: capture_dt.strftime("%Y:%m:%d %H:%M:%S")}}
            exif_bytes = piexif.dump(exif_dict)

        if exif_bytes is not None:
            img.save(dest, "jpeg", exif=exif_bytes)
        else:
            img.save(dest, "jpeg")
        return dest

    return _make


@pytest.fixture
def make_plain_photo(tmp_path: Path):
    def _make(filename: str = "photo.jpg", capture_dt: datetime | None = None) -> Path:
        dest = tmp_path / filename
        img = Image.new("RGB", (200, 200), color=(200, 100, 100))

        exif_bytes = None
        if capture_dt is not None:
            exif_dict = {"Exif": {piexif.ExifIFD.DateTimeOriginal: capture_dt.strftime("%Y:%m:%d %H:%M:%S")}}
            exif_bytes = piexif.dump(exif_dict)

        if exif_bytes is not None:
            img.save(dest, "jpeg", exif=exif_bytes)
        else:
            img.save(dest, "jpeg")
        return dest

    return _make
