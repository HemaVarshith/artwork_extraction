from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance
import pytest

from app.services.artwork_deduplication_service import (
    compare_artwork_images,
    deduplicate_artworks,
)
from app.services.pipeline_service import run_pipeline


def _make_textured_artwork(
    path: Path,
    size: tuple[int, int] = (320, 400),
    bg: tuple[int, int, int] = (235, 228, 215),
    primary: tuple[int, int, int] = (40, 90, 145),
    accent: tuple[int, int, int] = (195, 110, 55),
    shape: str = "circle_diagonal",
    fmt: str = "PNG",
    quality: int = 95,
) -> Path:
    im = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(im)
    w, h = size
    if shape == "circle_diagonal":
        draw.ellipse((w * 0.15, h * 0.15, w * 0.85, h * 0.65), fill=primary)
        draw.polygon([(0, h), (w * 0.6, h * 0.55), (w, h * 0.75), (w, h)], fill=accent)
    elif shape == "bars_horizon":
        draw.rectangle((w * 0.1, h * 0.2, w * 0.9, h * 0.45), fill=primary)
        draw.rectangle((w * 0.2, h * 0.55, w * 0.8, h * 0.85), fill=accent)
    elif shape == "square_center":
        draw.rectangle((w * 0.2, h * 0.2, w * 0.8, h * 0.8), fill=primary)
        draw.ellipse((w * 0.35, h * 0.35, w * 0.65, h * 0.65), fill=accent)
    im.save(path, format=fmt, quality=quality)
    return path


def _artwork_record(
    record_id: str,
    title: str = "El horizonte de una memoria",
    artist: str = "Melissa Rios",
    medium: str = "Oil on canvas",
    dimensions: str = "55 x 45 cm",
    year: str = "2026",
    price: str = "$ 5,000.00",
    page: int = 1,
    primary_image: str | None = None,
) -> dict:
    return {
        "id": record_id,
        "artist_name": artist,
        "artwork_title": title,
        "medium": medium,
        "dimensions": {"original": dimensions},
        "year_created": year,
        "price": price,
        "signed": None,
        "currency": None,
        "primary_image": primary_image,
        "installation_images": [],
        "detail_images": [],
        "page_numbers": [page],
        "confidence": 0.9,
        "raw_text": f"{artist}\n{title}, {year}\n{medium}\n{dimensions}\n{price}",
        "extra_metadata": {},
    }


def test_same_metadata_and_same_image_merges_duplicate(tmp_path):
    img_a = _make_textured_artwork(tmp_path / "a.png", shape="circle_diagonal")
    img_b = _make_textured_artwork(tmp_path / "b.png", shape="circle_diagonal")

    artworks = [
        _artwork_record("1", page=4, primary_image=str(img_a)),
        _artwork_record("2", page=6, primary_image=str(img_b)),
    ]
    result = deduplicate_artworks(artworks, tmp_path)

    assert len(result) == 1
    assert result[0]["page_numbers"] == [4, 6]
    assert result[0]["extra_metadata"]["duplicate_verified_by_image"] is True


def test_same_metadata_and_different_image_retains_both(tmp_path):
    img_a = _make_textured_artwork(tmp_path / "a.png", shape="circle_diagonal")
    img_b = _make_textured_artwork(tmp_path / "b.png", shape="bars_horizon")

    artworks = [
        _artwork_record("1", page=5, primary_image=str(img_a)),
        _artwork_record("2", page=6, primary_image=str(img_b)),
    ]
    result = deduplicate_artworks(artworks, tmp_path)

    assert len(result) == 2
    assert [r["page_numbers"] for r in result] == [[5], [6]]
    assert [r["primary_image"] for r in result] == [str(img_a), str(img_b)]


def test_same_title_different_medium_and_different_image_retains_both(tmp_path):
    img_a = _make_textured_artwork(tmp_path / "a.png", shape="circle_diagonal")
    img_b = _make_textured_artwork(tmp_path / "b.png", shape="bars_horizon")

    artworks = [
        _artwork_record("1", medium="Oil on canvas", page=1, primary_image=str(img_a)),
        _artwork_record("2", medium="Acrylic on paper", page=2, primary_image=str(img_b)),
    ]
    result = deduplicate_artworks(artworks, tmp_path)
    assert len(result) == 2


def test_same_image_different_resolution_format_and_brightness_is_duplicate(tmp_path):
    img_orig = _make_textured_artwork(tmp_path / "orig.png", size=(600, 750), shape="circle_diagonal", fmt="PNG")
    with Image.open(img_orig) as im:
        resized = im.resize((240, 300), Image.Resampling.LANCZOS)
        bright = ImageEnhance.Brightness(resized).enhance(1.10)
        img_var = tmp_path / "variant.jpg"
        bright.save(img_var, format="JPEG", quality=65)

    cmp_result = compare_artwork_images(img_orig, img_var)
    assert cmp_result["decision"] == "duplicate"
    assert cmp_result["confidence"] >= 0.90

    artworks = [
        _artwork_record("1", page=1, primary_image=str(img_orig)),
        _artwork_record("2", page=2, primary_image=str(img_var)),
    ]
    result = deduplicate_artworks(artworks, tmp_path)
    assert len(result) == 1
    assert result[0]["page_numbers"] == [1, 2]


def test_same_metadata_with_missing_image_retains_both(tmp_path):
    img_a = _make_textured_artwork(tmp_path / "a.png", shape="circle_diagonal")

    artworks = [
        _artwork_record("1", page=1, primary_image=str(img_a)),
        _artwork_record("2", page=2, primary_image=None),
    ]
    result = deduplicate_artworks(artworks, tmp_path)

    assert len(result) == 2
    assert result[0]["extra_metadata"]["deduplication_review"] is True
    assert result[1]["extra_metadata"]["deduplication_review"] is True


def test_similar_looking_but_different_artwork_images_retained(tmp_path):
    # Same outer palette and geometry family, but different inner composition & color
    img_a = _make_textured_artwork(
        tmp_path / "sim_a.png",
        primary=(40, 80, 140),
        accent=(200, 120, 60),
        shape="circle_diagonal",
    )
    img_b = _make_textured_artwork(
        tmp_path / "sim_b.png",
        primary=(150, 45, 70),
        accent=(60, 140, 95),
        shape="square_center",
    )
    img_same_shape_diff_color = _make_textured_artwork(
        tmp_path / "sim_c.png",
        primary=(150, 45, 70),
        accent=(50, 130, 80),
        shape="circle_diagonal",
    )

    assert compare_artwork_images(img_a, img_b)["decision"] == "different"
    assert compare_artwork_images(img_a, img_same_shape_diff_color)["decision"] != "duplicate"

    artworks = [
        _artwork_record("1", page=1, primary_image=str(img_a)),
        _artwork_record("2", page=2, primary_image=str(img_b)),
        _artwork_record("3", page=3, primary_image=str(img_same_shape_diff_color)),
    ]
    result = deduplicate_artworks(artworks, tmp_path)
    assert len(result) == 3


def test_different_titles_identical_metadata_and_same_image_not_auto_merged(tmp_path):
    img_a = _make_textured_artwork(tmp_path / "a.png", shape="circle_diagonal")
    img_b = _make_textured_artwork(tmp_path / "b.png", shape="circle_diagonal")

    artworks = [
        _artwork_record("1", title="Title One", page=1, primary_image=str(img_a)),
        _artwork_record("2", title="Title Two", page=2, primary_image=str(img_b)),
    ]
    result = deduplicate_artworks(artworks, tmp_path)
    assert len(result) == 2


def test_reference_pdf_retains_all_horizonte_artworks(tmp_path, monkeypatch):
    ref_pdf = Path(__file__).resolve().parents[1] / "storage" / "uploads" / "4c94121e52ec4408a39e5c9d620cc80d.pdf"
    if not ref_pdf.exists():
        pytest.skip("Reference PDF not present in local storage.")

    monkeypatch.setattr("app.services.pipeline_service.OUTPUT_DIR", tmp_path)
    result = run_pipeline(ref_pdf, "ref-test")

    horizonte = [
        a for a in result["artworks"]
        if (a.get("artwork_title") or "").lower() == "el horizonte de una memoria"
    ]
    assert len(result["artworks"]) == 12
    assert len(horizonte) == 3
    assert [a["page_numbers"] for a in horizonte] == [[4], [5], [6]]
    assert len({a["primary_image"] for a in horizonte}) == 3
