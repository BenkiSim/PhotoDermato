from pathlib import Path

from photodermato import barcode as barcode_module


def test_read_barcode_texts_decodes_code128(make_barcode_photo):
    photo = make_barcode_photo("123456789")
    texts = barcode_module.read_barcode_texts(photo)
    assert "123456789" in texts


def test_read_barcode_texts_decodes_leading_repeated_digits(make_barcode_photo):
    # Cas qui tronquait l'IPP avec l'encodeur Code128 par défaut de
    # python-barcode (voir _Code128NoStartOptimization dans conftest.py).
    photo = make_barcode_photo("999888")
    texts = barcode_module.read_barcode_texts(photo)
    assert "999888" in texts


def test_read_barcode_texts_on_plain_photo_returns_empty(make_plain_photo):
    photo = make_plain_photo()
    assert barcode_module.read_barcode_texts(photo) == []


def test_read_barcode_texts_on_corrupted_file_does_not_raise(tmp_path: Path):
    bad = tmp_path / "corrupted.jpg"
    bad.write_bytes(b"not a real jpeg")
    assert barcode_module.read_barcode_texts(bad) == []


def test_extract_ipp_with_capture_group():
    assert barcode_module.extract_ipp(["123456789"], r"^(\d+)$") == "123456789"


def test_extract_ipp_with_prefix_pattern():
    assert barcode_module.extract_ipp(["HOP-987654-A"], r"HOP-(\d+)-A") == "987654"


def test_extract_ipp_returns_none_when_no_match():
    assert barcode_module.extract_ipp(["abc"], r"^(\d+)$") is None


def test_extract_ipp_returns_none_on_invalid_regex():
    assert barcode_module.extract_ipp(["123"], r"(unclosed") is None
