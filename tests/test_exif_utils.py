from datetime import datetime

from photodermato import exif_utils


def test_get_capture_datetime_reads_datetime_original(make_plain_photo):
    dt = datetime(2026, 6, 15, 10, 30, 0)
    photo = make_plain_photo(capture_dt=dt)
    assert exif_utils.get_capture_datetime(photo) == dt


def test_get_capture_datetime_returns_none_without_exif(make_plain_photo):
    photo = make_plain_photo()
    assert exif_utils.get_capture_datetime(photo) is None


def test_get_capture_datetime_returns_none_on_corrupted_file(tmp_path):
    bad = tmp_path / "corrupted.jpg"
    bad.write_bytes(b"not a real jpeg")
    assert exif_utils.get_capture_datetime(bad) is None
