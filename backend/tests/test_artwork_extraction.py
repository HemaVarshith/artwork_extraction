from app.services.artwork_extraction_service import _extract_title, _valid_title


def test_extract_title_with_year_range():
    lines = [
        "Antonio Calderara",
        "La chiesa dell'Inviolata, 1957-58",
        "Oil on panel",
        "40 x 51 cm (15 3/4 x 20 1/8 in)",
    ]
    assert _extract_title(lines, "Antonio Calderara") == "La chiesa dell'Inviolata"


def test_long_artwork_title_is_valid():
    title = "Spazio Luce al caro Giorgio Luciani in amicizia Antonio Calderara"
    assert _valid_title(title)


def test_arternal_viewing_room_rows():
    from app.routers.upload_router import _extract_arternal_rows

    url = "https://shrine.rooms.inventory.gallery/33370/yi-liu-the-other-sea-or-nada-miami-2026"
    rows = _extract_arternal_rows(url)
    assert len(rows) == 11
    assert rows[0]["artist"] == "Yi Liu"
    assert rows[0]["title"] == "The Other Sea"
    assert rows[0]["year"] == "2026"
    # assert rows[0]["medium"] == "Oil and acrylic on linen"
    assert rows[0]["medium"] == "Oil, acrylic and glitter on linen"


def test_wrapped_artwork_title_is_combined():
    lines = [
        "already dead",
        "before I put them",
        "in a vase, 2026",
        "Cast bronze",
        "37 x 8 in",
    ]
    assert _extract_title(lines) == "already dead before I put them in a vase"


def test_untitled_and_numeric_titles_are_valid():
    assert _valid_title("Untitled")
    assert _valid_title("Untitled (1)")
    assert _valid_title("1")
    assert _valid_title("2021")
    assert _valid_title("III.1")


def test_extract_untitled_with_year():
    lines = ["Untitled, 2026", "Oil on canvas", "40 x 50 cm"]
    assert _extract_title(lines) == "Untitled"


def test_extract_numeric_title_with_year():
    lines = ["1, 2026", "Mixed media", "20 x 30 cm"]
    assert _extract_title(lines) == "1"


def test_untitled_nd_title_is_combined():
    lines = ["Franne Davids", "Untitled, n.d.", "Oil on canvas", "50” H x 59.5” W"]
    assert _extract_title(lines, "Franne Davids") == "Untitled"


def test_artist_first_sentence_title_second_sentence():
    lines = [
        "Marina Reyes Franco",
        "The river remembers, 2024",
        "Oil on canvas",
        "40 x 50 cm",
    ]
    assert _extract_title(lines, "Marina Reyes Franco") == "The river remembers"


def test_artist_period_title_layout():
    from app.services.artwork_extraction_service import _parse_region

    text = "Willem de Kooning. Untitled IV, 1978\nOil on canvas\n70¼ × 80¼ inches"
    record = _parse_region(text, {"page_number": 3}, {"page_type": "artwork_candidate"})
    assert record["artist_name"] == "Willem de Kooning"
    assert record["artwork_title"] == "Untitled IV"
    assert record["year_created"] == "1978"


def test_artist_first_title_second_layout():
    from app.services.artwork_extraction_service import _parse_region

    cases = [
        ("Jules de Balincourt\nAfter the Gods, 2026\nOil and oil stick on panel", "Jules de Balincourt", "After the Gods"),
        ("Ali Banisadr\nThe Alchemist, 2025\nBronze", "Ali Banisadr", "The Alchemist"),
        ("Ali Banisadr\nAnimus, 2025\nBronze", "Ali Banisadr", "Animus"),
        ("Ali Banisadr\nMnemosyne, 2026\nOil on linen", "Ali Banisadr", "Mnemosyne"),
    ]
    for text, artist, title in cases:
        record = _parse_region(text, {"page_number": 1}, {"page_type": "artwork_candidate"})
        assert record["artist_name"] == artist
        assert record["artwork_title"] == title


def test_artist_prefixed_catalogue_title():
    from app.services.artwork_extraction_service import _parse_region

    cases = [
        ("Erin Shirreff, Ctlg. 4, 2026\nArchival pigment prints\n189.6 x 154.9 cm", "Erin Shirreff", "Ctlg. 4", "2026"),
        ("Bony Ramirez, The Custodian, 2026\nBronze", "Bony Ramirez", "The Custodian", "2026"),
        ("Shaan Syed, EP 2.12, 2026\nOil on linen", "Shaan Syed", "EP 2.12", "2026"),
    ]
    for text, artist, title, year in cases:
        record = _parse_region(text, {"page_number": 1}, {"page_type": "artwork_candidate"})
        assert record["artist_name"] == artist
        assert record["artwork_title"] == title
        assert record["year_created"] == year


def test_duplicate_overview_and_detail_pages_are_merged(tmp_path):
    from PIL import Image
    from app.services.artwork_deduplication_service import deduplicate_artworks
    from app.services.artwork_extraction_service import extract_artworks

    pages = [
        {
            "page_number": 2,
            "text": "Gideon Appah\nNostalgia, 2026\nOil on canvas\n200 x 220 cm",
            "width": 595,
            "height": 842,
            "blocks": [],
            "ocr_blocks": [],
            "is_scanned": False,
            "image_count": 1,
        },
        {
            "page_number": 4,
            "text": "GIDEON APPAH\nNostalgia, 2026\nOil on canvas\n200 x 220 cm\nDescription\nA detailed artwork description.",
            "width": 595,
            "height": 842,
            "blocks": [],
            "ocr_blocks": [],
            "is_scanned": False,
            "image_count": 1,
        },
    ]

    # Stage 1 (without images) must NOT drop records based on metadata alone.
    records = extract_artworks(pages)
    assert len(records) == 2

    img_a = tmp_path / "page2.png"
    img_b = tmp_path / "page4.png"
    Image.new("RGB", (300, 300), (80, 120, 160)).save(img_a)
    Image.new("RGB", (300, 300), (80, 120, 160)).save(img_b)
    records[0]["primary_image"] = str(img_a)
    records[1]["primary_image"] = str(img_b)

    # Stage 2 merges when metadata AND artwork images match.
    merged = deduplicate_artworks(records, tmp_path)
    assert len(merged) == 1
    assert merged[0]["artwork_title"] == "Nostalgia"
    assert merged[0]["page_numbers"] == [2, 4]


def test_tempera_grassa_composite_artwork_layout():
    from app.services.artwork_extraction_service import _parse_region

    text = (
        "Peter Mohall\n"
        "Blomsterstillleben på rundt bord på stranden, 2026\n"
        "Tempera Grassa, Charcoal and Acrylic Composite\n"
        "on Jute Canvas in Oak Artist’s Frame\n"
        "123 x 93 cm (48.4 x 36.6 inches)"
    )
    record = _parse_region(text, {"page_number": 1}, {"page_type": "artwork_candidate"})

    assert record is not None
    assert record["artist_name"] == "Peter Mohall"
    assert record["artwork_title"] == "Blomsterstillleben på rundt bord på stranden"
    assert record["year_created"] == "2026"
    assert record["medium"] == "Tempera Grassa, Charcoal and Acrylic Composite on Jute Canvas in Oak Artist’s Frame"
    assert record["dimensions"]["original"] == "123 x 93 cm"


def test_same_metadata_different_inventory_codes_remain_distinct():
    from app.services.artwork_extraction_service import extract_artworks

    pages = [
        {
            "page_number": 1,
            "text": "Santiago Parra\nUntitled, 2026\nAcrylic on Canvas\n170 x 170 cm\n(PAR159)",
            "width": 595,
            "height": 842,
            "blocks": [],
            "ocr_blocks": [],
            "is_scanned": False,
            "image_count": 1,
        },
        {
            "page_number": 2,
            "text": "Santiago Parra\nUntitled, 2026\nAcrylic on Canvas\n170 x 170 cm\n(PAR160)",
            "width": 595,
            "height": 842,
            "blocks": [],
            "ocr_blocks": [],
            "is_scanned": False,
            "image_count": 1,
        },
    ]

    records = extract_artworks(pages)
    assert len(records) == 2
    assert {record["extra_metadata"]["inventory_code"] for record in records} == {"PAR159", "PAR160"}


def test_matching_discards_records_without_embedded_artwork_images():
    from app.services.artwork_matching_service import attach_page_images

    artwork = {
        "artist_name": "Néstor Kirchner",
        "artwork_title": "Buenos Aires",
        "page_numbers": [33],
        "extra_metadata": {"region_bbox": None},
    }

    page_render = {
        "url": "/media/test/page-33-render.png",
        "page_number": 33,
        "kind": "page_render",
        "bbox": None,
    }

    assert attach_page_images([artwork], [page_render], [{"page_number": 33}]) == []


def test_matching_keeps_record_only_with_embedded_artwork_image():
    from app.services.artwork_matching_service import attach_page_images

    artwork = {
        "artist_name": "Néstor Kirchner",
        "artwork_title": "Buenos Aires",
        "page_numbers": [33],
        "extra_metadata": {"region_bbox": [10, 10, 100, 100]},
    }

    embedded = {
        "url": "/media/test/page-33-image.png",
        "page_number": 33,
        "kind": "embedded",
        "width": 500,
        "height": 700,
        "bbox": [10, 10, 100, 100],
    }

    matched = attach_page_images([artwork], [embedded], [{"page_number": 33}])
    assert len(matched) == 1
    assert matched[0]["primary_image"] == embedded["url"]


def test_anselm_kiefer_artist_layout():
    from app.services.artwork_extraction_service import _parse_region

    text = (
        "ANSELM KIEFER\n"
        "Des Malers Atelier, 2024\n"
        "Emulsion, oil, acrylic,\n"
        "shellac, gold leaf and\n"
        "sediment of electrolysis\n"
        "on canvas\n"
        "280 x 190 cm"
    )
    record = _parse_region(text, {"page_number": 7}, {"page_type": "artwork_candidate"})

    assert record is not None
    assert record["artist_name"] == "ANSELM KIEFER"
    assert record["artwork_title"] == "Des Malers Atelier"
    assert record["year_created"] == "2024"


def test_native_pdf_nested_text_blocks_create_artwork_region():
    from app.services.artwork_block_detection_service import detect_artwork_blocks

    page = {
        "page_number": 2,
        "width": 595,
        "height": 842,
        "text": "ANSELM KIEFER\nAm Rhein\n2026\nEmulsion on canvas\n280 x 190 cm",
        "blocks": [{
            "type": 0,
            "bbox": (300, 30, 500, 130),
            "lines": [
                {"bbox": (300, 30, 400, 42), "spans": [{"text": "ANSELM KIEFER"}]},
                {"bbox": (300, 48, 400, 60), "spans": [{"text": "Am Rhein"}]},
                {"bbox": (300, 66, 400, 78), "spans": [{"text": "2026"}]},
                {"bbox": (300, 84, 500, 96), "spans": [{"text": "Emulsion on canvas"}]},
                {"bbox": (300, 102, 500, 114), "spans": [{"text": "280 x 190 cm"}]},
            ],
        }],
        "ocr_blocks": [],
        "is_scanned": False,
        "image_count": 1,
    }

    blocks = detect_artwork_blocks(page)
    assert len(blocks) == 1
    assert "Am Rhein" in blocks[0]["text"]