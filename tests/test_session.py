import queue
import time
from datetime import datetime

from photodermato.config import Config
from photodermato.session import SessionManager


def make_config(tmp_path, session_window_minutes=15) -> Config:
    return Config(
        incoming_folder=tmp_path / "incoming",
        shared_folder=tmp_path / "partage",
        unidentified_subfolder="_non_identifiees",
        ipp_regex=r"^(\d+)$",
        session_window_minutes=session_window_minutes,
        poll_interval_seconds=1,
        stability_checks=1,
        image_extensions=[".jpg"],
        tags_file=tmp_path / "tags.txt",
        log_file=tmp_path / "logs" / "app.log",
        log_level="INFO",
    )


def test_label_photo_then_clinical_photos_form_one_session(tmp_path, make_barcode_photo, make_plain_photo):
    config = make_config(tmp_path)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    label = make_barcode_photo("111111", filename="label.jpg")
    clinical1 = make_plain_photo(filename="c1.jpg")
    clinical2 = make_plain_photo(filename="c2.jpg")

    manager.add_photo(label)
    manager.add_photo(clinical1)
    manager.add_photo(clinical2)
    manager.flush()

    session = ready_queue.get_nowait()
    assert session.ipp == "111111"
    assert len(session.photos) == 3
    assert ready_queue.empty()


def test_new_label_closes_previous_session(tmp_path, make_barcode_photo):
    config = make_config(tmp_path)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    label1 = make_barcode_photo("111111", filename="label1.jpg")
    label2 = make_barcode_photo("222222", filename="label2.jpg")

    manager.add_photo(label1)
    manager.add_photo(label2)

    first = ready_queue.get_nowait()
    assert first.ipp == "111111"
    assert len(first.photos) == 1

    manager.flush()
    second = ready_queue.get_nowait()
    assert second.ipp == "222222"
    assert len(second.photos) == 1


def test_unlabeled_photos_are_closed_out_when_a_label_arrives(tmp_path, make_plain_photo, make_barcode_photo):
    config = make_config(tmp_path)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    orphan1 = make_plain_photo(filename="orphan1.jpg")
    orphan2 = make_plain_photo(filename="orphan2.jpg")
    label = make_barcode_photo("333333", filename="label.jpg")

    manager.add_photo(orphan1)
    manager.add_photo(orphan2)
    manager.add_photo(label)

    orphan_session = ready_queue.get_nowait()
    assert orphan_session.ipp is None
    assert len(orphan_session.photos) == 2

    manager.flush()
    labeled_session = ready_queue.get_nowait()
    assert labeled_session.ipp == "333333"
    assert len(labeled_session.photos) == 1


def test_large_capture_time_gap_splits_session_even_without_new_label(
    tmp_path, make_barcode_photo, make_plain_photo
):
    # Simule un import groupé où l'étiquette du patient suivant est mal lue
    # (angle, flou) : sans le critère d'écart de temps EXIF, ces deux photos
    # se retrouveraient mélangées dans la même session.
    config = make_config(tmp_path, session_window_minutes=15)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    first_patient_photo = make_barcode_photo(
        "111111", filename="patientA.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0)
    )
    # Étiquette du patient B non fournie/illisible : juste une photo clinique,
    # mais prise 5 heures plus tard.
    second_patient_photo = make_plain_photo(
        filename="patientB.jpg", capture_dt=datetime(2026, 3, 1, 14, 0, 0)
    )

    manager.add_photo(first_patient_photo)
    manager.add_photo(second_patient_photo)

    first_session = ready_queue.get_nowait()
    assert first_session.ipp == "111111"
    assert len(first_session.photos) == 1

    manager.flush()
    second_session = ready_queue.get_nowait()
    assert second_session.ipp is None
    assert len(second_session.photos) == 1


def test_small_capture_time_gap_keeps_same_session(tmp_path, make_barcode_photo, make_plain_photo):
    config = make_config(tmp_path, session_window_minutes=15)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    label = make_barcode_photo("222222", filename="label.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0))
    clinical = make_plain_photo(filename="c1.jpg", capture_dt=datetime(2026, 3, 1, 9, 10, 0))

    manager.add_photo(label)
    manager.add_photo(clinical)
    manager.flush()

    session = ready_queue.get_nowait()
    assert session.ipp == "222222"
    assert len(session.photos) == 2


def test_check_timeout_closes_session_after_inactivity(tmp_path, make_barcode_photo):
    config = make_config(tmp_path, session_window_minutes=0)  # se ferme au 1er check
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    label = make_barcode_photo("444444", filename="label.jpg")
    manager.add_photo(label)
    time.sleep(0.01)
    manager.check_timeout()

    session = ready_queue.get_nowait()
    assert session.ipp == "444444"


def test_check_timeout_does_not_close_before_window_elapsed(tmp_path, make_barcode_photo):
    config = make_config(tmp_path, session_window_minutes=15)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    label = make_barcode_photo("555555", filename="label.jpg")
    manager.add_photo(label)
    manager.check_timeout()

    assert ready_queue.empty()


def test_session_date_uses_earliest_exif_and_none_when_absent(tmp_path, make_plain_photo):
    config = make_config(tmp_path)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    early = make_plain_photo(filename="early.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0))
    late = make_plain_photo(filename="late.jpg", capture_dt=datetime(2026, 3, 1, 9, 10, 0))
    manager.add_photo(early)
    manager.add_photo(late)
    manager.flush()

    session = ready_queue.get_nowait()
    assert session.session_date == datetime(2026, 3, 1, 9, 0, 0)


def test_session_date_is_none_when_no_photo_has_exif(tmp_path, make_plain_photo):
    config = make_config(tmp_path)
    ready_queue: "queue.Queue" = queue.Queue()
    manager = SessionManager(config, ready_queue)

    manager.add_photo(make_plain_photo(filename="a.jpg"))
    manager.flush()

    session = ready_queue.get_nowait()
    assert session.session_date is None
