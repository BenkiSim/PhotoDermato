import os
import time
from datetime import datetime
from pathlib import Path

from photodermato.incoming_scanner import IncomingScanner


def test_file_only_reported_once_stable_for_configured_cycles(tmp_path: Path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    scanner = IncomingScanner(incoming, [".jpg"], stability_checks=1)

    f = incoming / "a.jpg"
    f.write_bytes(b"hello")

    assert scanner.poll_new_stable_files() == []  # 1er cycle : pas encore stable
    assert scanner.poll_new_stable_files() == [f]  # 2e cycle : taille inchangée
    assert scanner.poll_new_stable_files() == []  # déjà signalé, pas de doublon


def test_growing_file_resets_stability_count(tmp_path: Path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    scanner = IncomingScanner(incoming, [".jpg"], stability_checks=1)

    f = incoming / "a.jpg"
    f.write_bytes(b"partial")
    assert scanner.poll_new_stable_files() == []
    f.write_bytes(b"partial-plus-more-data")  # taille change : transfert en cours
    assert scanner.poll_new_stable_files() == []
    assert scanner.poll_new_stable_files() == [f]


def test_non_image_extensions_are_ignored(tmp_path: Path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    scanner = IncomingScanner(incoming, [".jpg"], stability_checks=1)

    (incoming / "note.txt").write_text("pas une photo")
    (incoming / "photo.jpg").write_bytes(b"data")

    scanner.poll_new_stable_files()
    result = scanner.poll_new_stable_files()
    assert [p.name for p in result] == ["photo.jpg"]


def test_list_candidates_includes_unstable_files(tmp_path: Path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    scanner = IncomingScanner(incoming, [".jpg"], stability_checks=2)

    f = incoming / "a.jpg"
    f.write_bytes(b"data")

    assert scanner.list_candidates() == [f]


def test_poll_orders_by_capture_time_not_arrival_order(tmp_path: Path, make_barcode_photo, make_plain_photo):
    incoming = tmp_path / "incoming"
    incoming.mkdir()

    early = make_plain_photo(filename="early.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0))
    late = make_barcode_photo("111111", filename="late.jpg", capture_dt=datetime(2026, 3, 1, 14, 0, 0))

    # Arrivée sur le disque dans l'ordre inverse de la prise de vue.
    now = time.time()
    late_dest = incoming / late.name
    early_dest = incoming / early.name
    late.rename(late_dest)
    early.rename(early_dest)
    os.utime(late_dest, (now, now))
    os.utime(early_dest, (now + 5, now + 5))

    scanner = IncomingScanner(incoming, [".jpg"], stability_checks=1)
    scanner.poll_new_stable_files()
    result = scanner.poll_new_stable_files()

    assert [p.name for p in result] == ["early.jpg", "late.jpg"]
