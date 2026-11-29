from pathlib import Path

from photodermato import tags_store


def test_load_tags_ignores_blank_and_comment_lines_and_dedups(tmp_path: Path):
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text(
        "# commentaire\n\nconsultation\nsuivi\nconsultation\n   \n#autre\nbiopsie\n",
        encoding="utf-8",
    )
    assert tags_store.load_tags(tags_file) == ["consultation", "suivi", "biopsie"]


def test_load_tags_missing_file_returns_empty_list(tmp_path: Path):
    assert tags_store.load_tags(tmp_path / "nope.txt") == []


def test_load_tags_rereads_file_each_call(tmp_path: Path):
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text("consultation\n", encoding="utf-8")
    assert tags_store.load_tags(tags_file) == ["consultation"]

    tags_file.write_text("consultation\nsuivi\n", encoding="utf-8")
    assert tags_store.load_tags(tags_file) == ["consultation", "suivi"]


def test_append_tags_adds_new_tags_to_existing_file(tmp_path: Path):
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text("consultation\n", encoding="utf-8")

    tags_store.append_tags(tags_file, ["melanome", "biopsie"])

    assert tags_store.load_tags(tags_file) == ["consultation", "melanome", "biopsie"]


def test_append_tags_skips_duplicates(tmp_path: Path):
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text("consultation\nsuivi\n", encoding="utf-8")

    tags_store.append_tags(tags_file, ["suivi", "melanome"])

    assert tags_store.load_tags(tags_file) == ["consultation", "suivi", "melanome"]


def test_append_tags_creates_missing_file(tmp_path: Path):
    tags_file = tmp_path / "sub" / "tags.txt"

    tags_store.append_tags(tags_file, ["consultation"])

    assert tags_store.load_tags(tags_file) == ["consultation"]


def test_load_tags_with_categories_uses_nearest_heading(tmp_path: Path):
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text(
        "# Dermatoses inflammatoires\n"
        "Dermatite atopique\n"
        "Psoriasis\n"
        "\n"
        "# Infections virales\n"
        "Molluscum contagiosum\n",
        encoding="utf-8",
    )
    assert tags_store.load_tags_with_categories(tags_file) == {
        "Dermatite atopique": "Dermatoses inflammatoires",
        "Psoriasis": "Dermatoses inflammatoires",
        "Molluscum contagiosum": "Infections virales",
    }


def test_load_tags_with_categories_defaults_to_autres_before_any_heading(tmp_path: Path):
    tags_file = tmp_path / "tags.txt"
    tags_file.write_text("Cicatrice\n# Tumeurs\nKyste\n", encoding="utf-8")
    categories = tags_store.load_tags_with_categories(tags_file)
    assert categories["Cicatrice"] == "Autres"
    assert categories["Kyste"] == "Tumeurs"


def test_load_tags_with_categories_missing_file_returns_empty_dict(tmp_path: Path):
    assert tags_store.load_tags_with_categories(tmp_path / "nope.txt") == {}
