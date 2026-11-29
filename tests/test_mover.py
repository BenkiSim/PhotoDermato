from datetime import datetime
from pathlib import Path

from photodermato import mover


def test_sanitize_component_keeps_spaces_and_hyphens_for_readability():
    assert mover.sanitize_component("Dermatite atopique") == "Dermatite atopique"
    assert mover.sanitize_component("pré-opératoire") == "pre-operatoire"
    assert mover.sanitize_component("") == ""


def test_sanitize_component_strips_only_invalid_filename_chars():
    assert mover.sanitize_component('a/b\\c:d*e?f"g<h>i|j') == "abcdefghij"
    assert mover.sanitize_component("post_op #2") == "post_op #2"


def test_sanitize_component_collapses_multiple_spaces():
    assert mover.sanitize_component("  trop   d'espaces  ") == "trop d'espaces"


def test_build_folder_name_basic():
    name = mover.build_folder_name("123456", ["Consultation", "Suivi"], datetime(2026, 7, 6))
    assert name == "Consultation_Suivi_06-07-2026_123456"


def test_build_folder_name_keeps_multi_word_tags_readable():
    name = mover.build_folder_name(
        "123456", ["Dermatite atopique", "///", "Molluscum contagiosum"], datetime(2026, 1, 2)
    )
    assert name == "Dermatite atopique_Molluscum contagiosum_02-01-2026_123456"


def test_build_folder_name_omits_ipp_component_when_missing():
    # Session classée en "non identifiée" (pas d'IPP connu) : les tags et
    # la date doivent malgré tout apparaître dans le nom du dossier.
    name = mover.build_folder_name(None, ["Eczema"], datetime(2026, 7, 6))
    assert name == "Eczema_06-07-2026"


def test_build_folder_name_with_no_ipp_and_no_tags_keeps_only_date():
    name = mover.build_folder_name("", [], datetime(2026, 7, 6))
    assert name == "06-07-2026"


def test_move_session_moves_files(tmp_path: Path):
    src_dir = tmp_path / "incoming"
    src_dir.mkdir()
    f1 = src_dir / "a.jpg"
    f2 = src_dir / "b.jpg"
    f1.write_bytes(b"one")
    f2.write_bytes(b"two")

    dest_dir = tmp_path / "partage" / "123456_consultation_20260706"
    ok = mover.move_session([f1, f2], dest_dir)

    assert ok is True
    assert not f1.exists()
    assert not f2.exists()
    assert (dest_dir / "a.jpg").read_bytes() == b"one"
    assert (dest_dir / "b.jpg").read_bytes() == b"two"


def test_move_session_reports_progress_after_each_file(tmp_path: Path):
    src_dir = tmp_path / "incoming"
    src_dir.mkdir()
    f1 = src_dir / "a.jpg"
    f2 = src_dir / "b.jpg"
    f1.write_bytes(b"one")
    f2.write_bytes(b"two")

    calls: list[tuple[int, int]] = []
    dest_dir = tmp_path / "partage" / "session"
    ok = mover.move_session([f1, f2], dest_dir, on_progress=lambda done, total: calls.append((done, total)))

    assert ok is True
    assert calls == [(1, 2), (2, 2)]


def test_move_session_handles_name_collision(tmp_path: Path):
    src_dir = tmp_path / "incoming"
    src_dir.mkdir()
    f1 = src_dir / "a.jpg"
    f1.write_bytes(b"first")

    dest_dir = tmp_path / "partage" / "session1"
    dest_dir.mkdir(parents=True)
    (dest_dir / "a.jpg").write_bytes(b"already-there")

    ok = mover.move_session([f1], dest_dir)

    assert ok is True
    assert (dest_dir / "a.jpg").read_bytes() == b"already-there"
    assert (dest_dir / "a_1.jpg").read_bytes() == b"first"


def test_move_session_returns_false_and_keeps_files_when_dest_unavailable(tmp_path: Path):
    src_dir = tmp_path / "incoming"
    src_dir.mkdir()
    f1 = src_dir / "a.jpg"
    f1.write_bytes(b"data")

    # Un fichier existant à la place du dossier de destination attendu fait
    # échouer mkdir(), simulant un dossier partagé inaccessible.
    blocking_file = tmp_path / "partage"
    blocking_file.write_text("not a directory")
    dest_dir = blocking_file / "123456_20260706"

    ok = mover.move_session([f1], dest_dir)

    assert ok is False
    assert f1.exists()
    assert f1.read_bytes() == b"data"
