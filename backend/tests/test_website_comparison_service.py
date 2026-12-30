from app.services.website_comparison_service import (
    _compare_dimensions,
    compare_pdf_and_website_artworks,
)


def test_required_fields_missing_from_both_sides_and_optional_fields_match():
    pdf_artworks = [
        {
            "id": "pdf-1",
            "artist_name": None,
            "artwork_title": "Composition Blue",
            "medium": "Oil on canvas",
            "dimensions": {"original": "100 x 80 cm"},
            "year_created": "2024",
            "price": None,
            "signed": "Signed",
        }
    ]
    website_artworks = [
        {
            "id": "web-1",
            "artist_name": "Artist One",
            "artwork_title": "Composition Blue",
            "medium": "Oil on canvas",
            "dimensions": {"original": "100 x 80 cm"},
            "year_created": "2024",
            "price": None,
            "signed": "Unsigned",
        }
    ]

    result = compare_pdf_and_website_artworks(pdf_artworks, website_artworks)
    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["mismatched_count"] == 0
    comp = result["comparisons"][0]
    assert comp["status"] == "matched"
    assert "price" in comp["matched_fields"]
    assert "artist_name" in comp["matched_fields"]


def test_required_field_missing_from_only_one_side_is_mismatched():
    pdf_artworks = [
        {
            "id": "pdf-1",
            "artist_name": "Artist One",
            "artwork_title": "Composition Blue",
            "medium": "Oil on canvas",
            "dimensions": {"original": "100 x 80 cm"},
            "year_created": "2024",
            "price": "$12,000",
        }
    ]
    website_artworks = [
        {
            "id": "web-1",
            "artist_name": "Artist One",
            "artwork_title": "Composition Blue",
            "medium": "Oil on canvas",
            "dimensions": {"original": "100 x 80 cm"},
            "year_created": "2024",
            "price": None,
        }
    ]

    result = compare_pdf_and_website_artworks(pdf_artworks, website_artworks)
    assert result["summary"]["matched_count"] == 0
    assert result["summary"]["mismatched_count"] == 1
    comp = result["comparisons"][0]
    assert comp["status"] == "mismatched"
    assert comp["mismatched_fields"] == ["price"]


def test_dimension_comparison_unit_normalization_matches_cm_and_in():
    assert _compare_dimensions("50 × 70 cm", "19.69 × 27.56 in") == "matched"
    assert _compare_dimensions("50 × 70 cm", "50 × 70 cm") == "matched"
    assert _compare_dimensions("50 × 70 cm", "50 × 70") == "matched"
    assert _compare_dimensions("50 × 70 cm", "60 × 80 cm") == "different"
    assert _compare_dimensions("50 × 70 cm", "50 × 70 in") == "different"


def test_dimension_comparison_fractions_partial_and_end_to_end():
    assert _compare_dimensions('24" x 19"', "61 x 48.5 cm") == "matched"
    assert _compare_dimensions("50 × 70 × 5 cm", "19.69 × 27.56 in") == "matched"
    assert _compare_dimensions('30" tall', "76.2 cm") == "matched"
    assert _compare_dimensions("height: 50 cm, width: 70 cm", "19.69 x 27.56 in") == "matched"

    pdf_artworks = [
        {
            "id": "pdf-dim-1",
            "artist_name": "Artist One",
            "artwork_title": "Blue Field",
            "medium": "Oil on canvas",
            "dimensions": {"original": "50 × 70 cm"},
            "year_created": "2024",
            "price": "$10,000",
        }
    ]
    website_artworks = [
        {
            "id": "web-dim-1",
            "artist_name": "Artist One",
            "artwork_title": "Blue Field",
            "medium": "Oil on canvas",
            "dimensions": {"original": "19.69 × 27.56 in"},
            "year_created": "2024",
            "price": "$10,000",
        }
    ]
    result = compare_pdf_and_website_artworks(pdf_artworks, website_artworks)
    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["mismatched_count"] == 0
    assert result["comparisons"][0]["status"] == "matched"
    assert "dimensions" in result["comparisons"][0]["matched_fields"]


def test_external_id_does_not_block_matching_and_work_year_is_normalized():
    from app.services.website_api_service import normalize_website_artwork

    web_art = normalize_website_artwork({
        "id": 9421,
        "artist": "Ali Akbar Sadeghi",
        "title": "Dream",
        "medium": "Acrylic & ink on canvas",
        "dimensions": "78 1/2 x 59 in",
        "work_year": 2019,
        "price": "$250,000",
    })
    assert web_art["year_created"] == "2019"
    assert "work_year" not in web_art["extra_metadata"]

    pdf_art = {
        "id": "pdf-art-1",
        "artist_name": "Ali Akbar Sadeghi",
        "artwork_title": "Dream",
        "medium": "Acrylic & ink on canvas",
        "dimensions": {"original": "200 x 150 cm"},
        "year_created": "2019",
        "price": "US$ 250,000.00",
        "extra_metadata": {"inventory_code": "ALSA050801"},
    }

    result = compare_pdf_and_website_artworks([pdf_art], [web_art])
    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["missing_from_website_count"] == 0
    assert result["summary"]["missing_from_pdf_count"] == 0
    assert result["comparisons"][0]["status"] == "matched"


def test_possible_match_fields_are_treated_as_matched():
    pdf_artworks = [
        {
            "id": "pdf-pm-1",
            "artist_name": "JEREMY R. BROOKS",
            "artwork_title": "Knot Pot (#2529)",
            "medium": "Ceramics (colored porcelain, cone 5, oxidation) / textiles",
            "dimensions": {"original": "16.75 x 15 diameter inches"},
            "year_created": "2025",
            "price": "$ 400",
        }
    ]
    website_artworks = [
        {
            "id": "web-pm-1",
            "artist_name": "Jeremy Brooks",
            "artwork_title": "Knot Pot (#2529) - Ceramic",
            "medium": "Ceramics (colored porcelain, cone 5, oxidation)",
            "dimensions": {"original": "16.75 x 15 diameter inches"},
            "year_created": "2025-2026",
            "price": "400",
        }
    ]

    result = compare_pdf_and_website_artworks(pdf_artworks, website_artworks)
    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["mismatched_count"] == 0
    comp = result["comparisons"][0]
    assert comp["status"] == "matched"
    assert comp["mismatched_fields"] == []
    assert all(
        fc["status"] == "matched"
        for fc in comp["field_comparisons"]
        if fc["field"] in {"artwork_title", "artist_name", "medium", "dimensions", "year_created", "price"}
    )


def test_website_images_array_and_unframed_dimensions_normalize_and_compare(tmp_path):
    from io import BytesIO
    from PIL import Image, ImageDraw
    from app.services.website_api_service import normalize_website_artwork

    # Create a distinctive synthetic artwork image for the PDF and a JPEG-recompressed copy for the website.
    img_pdf = Image.new("RGB", (240, 320), (240, 236, 225))
    draw = ImageDraw.Draw(img_pdf)
    draw.rectangle([25, 30, 215, 290], fill=(38, 86, 134))
    draw.ellipse([70, 80, 170, 210], fill=(214, 152, 68))

    pdf_img_path = tmp_path / "pdf_art.png"
    img_pdf.save(pdf_img_path, format="PNG")

    web_buf = BytesIO()
    img_pdf.resize((180, 240)).save(web_buf, format="JPEG", quality=85)
    web_bytes = web_buf.getvalue()

    small_url = "https://images.arthuranalytics.com/example/pr:s/artwork.jpg"
    thumb_url = "https://images.arthuranalytics.com/example/pr:t/artwork.jpg"

    web_art = normalize_website_artwork({
        "id": "w-101",
        "artist": "Jane Doe",
        "title": "Sunlit Horizon",
        "medium": "Oil on canvas",
        "dimensions": "Unframed: 105 x 140 cm",
        "height": 105.0,
        "width": 140.0,
        "depth": None,
        "units": "cm",
        "work_year": 2023,
        "price": "$15,000",
        "images": [
            {
                "small": small_url,
                "thumbnail": thumb_url,
                "blurhash": "LZCG#ujIE1bF_Mt7IUWUoe%LRQNF",
            }
        ],
    })

    assert web_art["image_url"] == small_url
    assert web_art["dimensions"]["unit"] == "cm"
    assert web_art["dimensions"]["original"] == "Unframed: 105 x 140 cm"

    pdf_art = {
        "id": "pdf-101",
        "artist_name": "Jane Doe",
        "artwork_title": "Sunlit Horizon",
        "medium": "Oil on canvas",
        "dimensions": {"original": "105 × 140 cm"},
        "year_created": "2023",
        "price": "$15,000",
        "primary_image": str(pdf_img_path),
    }

    result = compare_pdf_and_website_artworks(
        [pdf_art],
        [web_art],
        downloaded_images={small_url: web_bytes},
    )
    assert result["summary"]["matched_count"] == 1
    comp = result["comparisons"][0]
    assert comp["status"] == "matched"
    image_field = next(fc for fc in comp["field_comparisons"] if fc["field"] == "image")
    assert image_field["status"] == "matched"
    assert "visual match" in (image_field["website_value"] or "")


def test_different_website_image_flags_mismatch(tmp_path):
    from io import BytesIO
    from PIL import Image, ImageDraw
    from app.services.website_api_service import normalize_website_artwork

    img_pdf = Image.new("RGB", (240, 320), (245, 240, 230))
    draw_a = ImageDraw.Draw(img_pdf)
    draw_a.rectangle([20, 20, 220, 300], fill=(20, 60, 120))
    pdf_img_path = tmp_path / "pdf_art_a.png"
    img_pdf.save(pdf_img_path, format="PNG")

    # Completely different landscape green/red composition
    img_other = Image.new("RGB", (320, 200), (30, 120, 50))
    draw_b = ImageDraw.Draw(img_other)
    draw_b.ellipse([40, 30, 280, 170], fill=(190, 45, 35))
    other_buf = BytesIO()
    img_other.save(other_buf, format="JPEG", quality=85)

    thumb_url = "https://images.arthuranalytics.com/example/pr:t/other.jpg"
    web_art = normalize_website_artwork({
        "id": "w-202",
        "artist": "Jane Doe",
        "title": "Sunlit Horizon",
        "medium": "Oil on canvas",
        "dimensions": "105 x 140 cm",
        "work_year": 2023,
        "price": "$15,000",
        "images": [{"thumbnail": thumb_url}],
    })
    assert web_art["image_url"] == thumb_url

    pdf_art = {
        "id": "pdf-202",
        "artist_name": "Jane Doe",
        "artwork_title": "Sunlit Horizon",
        "medium": "Oil on canvas",
        "dimensions": {"original": "105 x 140 cm"},
        "year_created": "2023",
        "price": "$15,000",
        "primary_image": str(pdf_img_path),
    }

    result = compare_pdf_and_website_artworks(
        [pdf_art],
        [web_art],
        downloaded_images={thumb_url: other_buf.getvalue()},
    )
    assert result["summary"]["mismatched_count"] == 1
    comp = result["comparisons"][0]
    assert comp["status"] == "mismatched"
    assert "image" in comp["mismatched_fields"]
    image_field = next(fc for fc in comp["field_comparisons"] if fc["field"] == "image")
    assert image_field["status"] == "different"


def test_same_painting_with_pdf_margins_and_slight_crop_matches(tmp_path):
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageEnhance
    from app.services.website_api_service import normalize_website_artwork

    # Build a detailed painting similar to "The Pink Building" (dark sky, pink middle, green bottom)
    painting = Image.new("RGB", (220, 260), (42, 42, 46))
    draw = ImageDraw.Draw(painting)
    draw.rectangle([45, 70, 175, 195], fill=(168, 122, 118))
    draw.rectangle([0, 185, 220, 260], fill=(48, 122, 74))
    draw.ellipse([135, 130, 200, 195], fill=(195, 175, 58))

    # PDF version has an off-white page margin on the right & bottom and is slightly darker
    pdf_with_margin = Image.new("RGB", (275, 285), (242, 240, 236))
    pdf_with_margin.paste(ImageEnhance.Brightness(painting).enhance(0.90), (0, 0))
    pdf_path = tmp_path / "pink_building_pdf.png"
    pdf_with_margin.save(pdf_path, format="PNG")

    # Website version is tightly cropped with slightly brighter lighting
    web_buf = BytesIO()
    ImageEnhance.Brightness(painting).enhance(1.06).resize((200, 236)).save(
        web_buf, format="JPEG", quality=85
    )

    url = "https://images.arthuranalytics.com/example/pr:s/pink.jpg"
    web_art = normalize_website_artwork({
        "id": "w-pink",
        "artist": "Chen Tianyi",
        "title": "The Pink Building",
        "medium": "Mineral Pigments",
        "dimensions": "61 x 73 cm",
        "work_year": 2026,
        "images": [{"small": url}],
    })
    pdf_art = {
        "id": "pdf-pink",
        "artist_name": "Chen Tianyi",
        "artwork_title": "The Pink Building",
        "medium": "Mineral Pigments",
        "dimensions": {"original": "61 x 73 cm"},
        "year_created": "2026",
        "primary_image": str(pdf_path),
    }

    result = compare_pdf_and_website_artworks(
        [pdf_art],
        [web_art],
        downloaded_images={url: web_buf.getvalue()},
    )
    comp = result["comparisons"][0]
    image_field = next(fc for fc in comp["field_comparisons"] if fc["field"] == "image")
    assert image_field["status"] in {"matched", "possible_match"}
    assert comp["status"] == "matched"


def test_missing_pdf_details_present_on_website_are_matched():
    pdf_artworks = [
        {
            "id": "pdf-missing-1",
            "artist_name": None,
            "artwork_title": "Sunlit Horizon",
            "medium": None,
            "dimensions": None,
            "year_created": None,
            "price": None,
            "signed": None,
            "primary_image": None,
        }
    ]
    website_artworks = [
        {
            "id": "web-present-1",
            "artist_name": "Jane Doe",
            "artwork_title": "Sunlit Horizon",
            "medium": "Oil on canvas",
            "dimensions": {"original": "105 x 140 cm"},
            "year_created": "2023",
            "price": "$15,000",
            "signed": "Signed",
            "inventory_code": "INV-101",
            "image_url": "https://example.com/art.jpg",
        }
    ]
    # Pair via inventory_code when PDF also has matching inventory_code, or via title + artist;
    # here add inventory_code to PDF? Actually test both:
    # 1) PDF has title + medium/artist to pair, and misses year_created, price, dimensions, signed, image.
    pdf_artworks[0]["artist_name"] = "Jane Doe"
    pdf_artworks[0]["medium"] = "Oil on canvas"

    result = compare_pdf_and_website_artworks(pdf_artworks, website_artworks)
    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["mismatched_count"] == 0
    comp = result["comparisons"][0]
    assert comp["status"] == "matched"
    assert comp["mismatched_fields"] == []
    for field_name in ("dimensions", "year_created", "price", "signed", "inventory_code", "image"):
        assert field_name in comp["matched_fields"]
        fc = next(item for item in comp["field_comparisons"] if item["field"] == field_name)
        assert fc["status"] == "matched"


def test_missing_pdf_required_fields_paired_by_inventory_code_are_matched():
    pdf_artworks = [
        {
            "id": "pdf-inv-1",
            "inventory_code": "INV-202",
            "artist_name": None,
            "artwork_title": None,
            "medium": None,
            "dimensions": None,
            "year_created": None,
            "price": None,
            "signed": None,
            "primary_image": None,
        }
    ]
    website_artworks = [
        {
            "id": "web-inv-1",
            "inventory_code": "INV-202",
            "artist_name": "Jane Doe",
            "artwork_title": "Blue Horizon",
            "medium": "Oil on canvas",
            "dimensions": {"original": "80 x 60 cm"},
            "year_created": "2024",
            "price": "$9,000",
            "signed": "Signed",
            "image_url": "https://example.com/blue.jpg",
        }
    ]

    result = compare_pdf_and_website_artworks(pdf_artworks, website_artworks)
    assert result["summary"]["matched_count"] == 1
    assert result["summary"]["mismatched_count"] == 0
    comp = result["comparisons"][0]
    assert comp["status"] == "matched"
    assert comp["mismatched_fields"] == []
    assert comp["unavailable_fields"] == []
    assert all(fc["status"] == "matched" for fc in comp["field_comparisons"])

