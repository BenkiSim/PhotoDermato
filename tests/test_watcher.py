import os
import queue
import time
from datetime import datetime
from pathlib import Path

from photodermato.config import Config
from photodermato.session import SessionManager
from photodermato.watcher import Watcher


def make_config(incoming: Path, tags_file: Path, log_file: Path) -> Config:
    return Config(
        incoming_folder=incoming,
        shared_folder=incoming.parent / "partage",
        unidentified_subfolder="_non_identifiees",
        ipp_regex=r"^(\d+)$",
        session_window_minutes=15,
        poll_interval_seconds=1,
        stability_checks=1,
        image_extensions=[".jpg"],
        tags_file=tags_file,
        log_file=log_file,
        log_level="INFO",
    )


def test_batch_import_is_grouped_by_capture_time_not_arrival_order(
    tmp_path, make_barcode_photo, make_plain_photo
):
    # Simule un import groupé où les fichiers arrivent sur le disque dans un
    # ordre différent de leur ordre réel de prise de vue (cas fréquent avec
    # un rattrapage Syncthing après coupure). L'étiquette du patient B est
    # supposée illisible (photo simple, sans code-barre) : sans le tri par
    # date EXIF, la photo clinique du patient A se retrouverait séparée de
    # son étiquette.
    incoming = tmp_path / "incoming"
    incoming.mkdir()

    a_label = make_barcode_photo("111111", filename="a_label.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0))
    b_label = make_plain_photo(filename="b_label.jpg", capture_dt=datetime(2026, 3, 1, 14, 0, 0))
    a_clinical = make_plain_photo(filename="a_clinical.jpg", capture_dt=datetime(2026, 3, 1, 9, 5, 0))
    b_clinical = make_plain_photo(filename="b_clinical.jpg", capture_dt=datetime(2026, 3, 1, 14, 5, 0))

    # Ordre d'arrivée sur le disque volontairement différent de l'ordre de
    # prise de vue : a_label, b_label, a_clinical, b_clinical.
    now = time.time()
    for offset, photo in enumerate([a_label, b_label, a_clinical, b_clinical]):
        dest = incoming / photo.name
        photo.rename(dest)
        os.utime(dest, (now + offset, now + offset))

    config = make_config(incoming, tmp_path / "tags.txt", tmp_path / "logs" / "app.log")
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)
    watcher = Watcher(config, manager)

    watcher._poll_once()
    watcher._poll_once()
    manager.flush()

    sessions = []
    while not ready_queue.empty():
        sessions.append(ready_queue.get_nowait())

    assert len(sessions) == 2
    patient_a = next(s for s in sessions if s.ipp == "111111")
    patient_b = next(s for s in sessions if s.ipp is None)
    assert {p.path.name for p in patient_a.photos} == {"a_label.jpg", "a_clinical.jpg"}
    assert {p.path.name for p in patient_b.photos} == {"b_label.jpg", "b_clinical.jpg"}
