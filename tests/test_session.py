from datetime import datetime

from photodermato.session import build_session

IPP_REGEX = r"^(\d+)$"


def test_build_session_detects_ipp_from_selection(make_barcode_photo, make_plain_photo):
    label = make_barcode_photo("111111", filename="label.jpg")
    clinical1 = make_plain_photo(filename="c1.jpg")
    clinical2 = make_plain_photo(filename="c2.jpg")

    session = build_session([label, clinical1, clinical2], IPP_REGEX)

    assert session.ipp == "111111"
    assert len(session.photos) == 3


def test_build_session_ipp_is_none_when_no_barcode_in_selection(make_plain_photo):
    photos = [make_plain_photo(filename="a.jpg"), make_plain_photo(filename="b.jpg")]

    session = build_session(photos, IPP_REGEX)

    assert session.ipp is None
    assert len(session.photos) == 2


def test_build_session_uses_first_ipp_found_regardless_of_order(make_barcode_photo, make_plain_photo):
    clinical = make_plain_photo(filename="c1.jpg")
    label = make_barcode_photo("222222", filename="label.jpg")

    session = build_session([clinical, label], IPP_REGEX)

    assert session.ipp == "222222"


def test_session_date_uses_earliest_exif_and_none_when_absent(make_plain_photo):
    early = make_plain_photo(filename="early.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0))
    late = make_plain_photo(filename="late.jpg", capture_dt=datetime(2026, 3, 1, 9, 10, 0))

    session = build_session([late, early], IPP_REGEX)

    assert session.session_date == datetime(2026, 3, 1, 9, 0, 0)


def test_session_date_is_none_when_no_photo_has_exif(make_plain_photo):
    session = build_session([make_plain_photo(filename="a.jpg")], IPP_REGEX)

    assert session.session_date is None


def test_sorted_photos_orders_by_capture_time(make_plain_photo):
    early = make_plain_photo(filename="early.jpg", capture_dt=datetime(2026, 3, 1, 9, 0, 0))
    late = make_plain_photo(filename="late.jpg", capture_dt=datetime(2026, 3, 1, 9, 10, 0))

    session = build_session([late, early], IPP_REGEX)

    assert [p.path.name for p in session.sorted_photos()] == ["early.jpg", "late.jpg"]
