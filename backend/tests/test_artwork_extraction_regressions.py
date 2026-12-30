"""Regression tests for catalogue titles, medium descriptions and fractional sizes."""
from app.services.artwork_extraction_service import _parse_region
from app.services.metadata_normalization_service import extract_metadata
from app.utils.text_utils import parse_dimensions


def parse(text):
    return _parse_region(text, {"page_number": 1}, {"page_type": "artwork_candidate"})


def test_artist_is_not_in_title_for_pedro():
    record = parse("Pedro S. de Movellán\nSEPTEMBER 2025 SERIES #2, 2025\nBrushed Aluminum and brass, Stainless Steel\n7 1/2 x 10 inches\n$6,000")
    assert record["artist_name"] == "Pedro S. de Movellán"
    assert record["artwork_title"] == "SEPTEMBER 2025 SERIES #2"


def test_artist_is_not_in_title_for_vanessa_wrapped_title():
    record = parse("Vanessa Marsh\nGrand Teton 16, from Big Springs Lookout,\nfrom the series The Sun Beneath the Sky,\n2025\nUnique silver gelatin lumen photogram\n20 x 16 inches\n$4,000")
    assert record["artist_name"] == "Vanessa Marsh"
    assert record["artwork_title"] == "Grand Teton 16, from Big Springs Lookout, from the series The Sun Beneath the Sky"


def test_jane_hammond_long_title_is_preserved():
    record = parse("Jane Hammond\nCampbell's Chicken Gumbo with Grape\nHyacinth, Petunia and Dragonfly, 2025\nUnique botanical collage using relief\nprinting, linocut, digital printing, colored\npencil, Sumi ink, watercolor and gouache,\nhand cut and assembled on collaged\nNepali papers over cotton rag\n18 x 14 1/2 inches\n$7,000")
    assert record["artist_name"] == "Jane Hammond"
    assert record["artwork_title"] == "Campbell's Chicken Gumbo with Grape Hyacinth, Petunia and Dragonfly"


def test_eastport_medium_and_fractional_dimensions():
    metadata = extract_metadata("Val Britton\nEastport #3, 2024\nAcrylic, ink, saltwater, linocut, monoprint, and collage on paper\n9 3/8 x 6 5/8 inches\n23.8 x 16.8 cm\nFramed: 13 1/4 x 10 1/4 inches\n$2,500")
    assert metadata["medium"] == "Acrylic, ink, saltwater, linocut, monoprint, and collage on paper"
    dimensions = parse_dimensions("9 3/8 x 6 5/8 inches")
    assert dimensions["original"] == "9 3/8 x 6 5/8 inches"
    assert dimensions["unit"] == "inches"


def test_artist_birth_year_not_used_as_artwork_year():
    record = parse("Vanessa Marsh\nb. 1978\nUpper Grand Teton 3, from Snowdrift Lake,\nfrom the series The Sun Beneath the Sky, 2024\nUnique silver gelatin lumen photogram\n16 x 20 inches\n$3,500")
    assert record["artist_name"] == "Vanessa Marsh"
    assert record["artwork_title"].startswith("Upper Grand Teton 3")
    assert record["year_created"] == "2024"


def test_wrapped_title_with_material_words_and_double_quote_dimensions():
    record = parse(
        "Meghann Riepenhoff\n"
        "Day 423.12 Waters of the Americas: EPA #IDN001002876 (Residual and Current\n"
        "Triumph Silver Mine Contamination, Freezing, Rushing Water, Big Wood River, Idaho,\n"
        "Mica, Mushroom Ink, Silver Iodide Seeded Precipitation), 2025\n"
        "Dynamic Cyanotype\n"
        "Approximately 63 3/4”” x 42” (162 x 106.5 cm)\n"
        "$ 28,000 framed with Optium"
    )
    assert record["artwork_title"] == (
        "Day 423.12 Waters of the Americas: EPA #IDN001002876 "
        "(Residual and Current Triumph Silver Mine Contamination, Freezing, Rushing Water, "
        "Big Wood River, Idaho, Mica, Mushroom Ink, Silver Iodide Seeded Precipitation)"
    )
    assert record["medium"] == "Dynamic Cyanotype"
    assert record["dimensions"]["original"] == "63 3/4” x 42”"
    assert record["year_created"] == "2025"


def test_dimension_label_line_does_not_leak_into_medium():
    record = parse(
        "Alison Rossiter\n"
        "Density 1928-1930, 2026\n"
        "Three Gelatin Silver Prints\n"
        "Dimensions, overall: 13 15/16” x 19”\n"
        "(35.5 x 48.5 cm)\n"
        "$ 16,000 framed with Optium"
    )
    assert record["medium"] == "Three Gelatin Silver Prints"
    assert record["dimensions"]["original"] == "13 15/16” x 19”"


def test_single_height_dimension_and_adjacent_year_spans():
    from app.services.artwork_block_detection_service import detect_artwork_blocks

    blocks = detect_artwork_blocks({
        "page_number": 21,
        "width": 600,
        "height": 800,
        "blocks": [
            {
                "type": 0,
                "bbox": (28, 249, 210, 325),
                "lines": [
                    {"bbox": (28, 249, 94, 260), "spans": [{"text": "Matthew Brandt", "bbox": (28, 249, 94, 260)}]},
                    {"bbox": (28, 260, 118, 270), "spans": [{"text": "Cu Mojave BCPT6, 2", "bbox": (28, 260, 102.7, 270)}, {"text": "026", "bbox": (102.7, 260, 118, 270)}]},
                    {"bbox": (28, 271, 207, 281), "spans": [{"text": "Copper on an Electroformed Mounted Photograph", "bbox": (28, 271, 207, 281)}]},
                    {"bbox": (28, 282, 195, 292), "spans": [{"text": "16 1/4” x 13 1/2” x 1 1/4”", "bbox": (28, 282, 195, 292)}]},
                    {"bbox": (28, 314, 64, 325), "spans": [{"text": "$ 12,000", "bbox": (28, 314, 64, 325)}]},
                ],
            }
        ],
    })
    record = parse(blocks[0]["text"])
    assert record["artwork_title"] == "Cu Mojave BCPT6"
    assert record["year_created"] == "2026"

    tall_record = parse("Shikeith\nOf Mere Being, 2026\nBronze\n30” tall (76 cm)\n$ 24,000")
    assert tall_record["dimensions"]["original"] == "30” tall"
    assert tall_record["dimensions"]["height"] == "30"


def test_artlogic_us_dollar_price_split_header_and_multi_line_date_title():
    from app.services.artwork_block_detection_service import detect_artwork_blocks

    # US$ price and full wrapped date-in-title before final ", 2024" creation year
    reza = parse(
        "Reza Aramesh\n"
        "Action 408 PUL-E-CHARKHI Prison 8 October 2014\n"
        "Progression #161, 2024\n"
        "Carved and hand polished Bianco Michelangelo marble\n"
        "26.6 x 23.1 x 8.5 cm\n"
        "(REAR030707)\n"
        "US$ 9,500.00"
    )
    assert reza["artwork_title"] == "Action 408 PUL-E-CHARKHI Prison 8 October 2014 Progression #161"
    assert reza["year_created"] == "2024"
    assert reza["price"] == "US$ 9,500.00"

    # Inventory code cannot become title, and artist name cannot become medium
    bahman = parse(
        "BAHMAN JALALI\n"
        "Untitled\n"
        "60 x 40 cm\n"
        "Edition of 10 (#4/10)\n"
        "(BAJA050703)\n"
        "US$ 11,000.00"
    )
    assert bahman["artwork_title"] == "Untitled"
    assert bahman["medium"] is None
    assert bahman["price"] == "US$ 11,000.00"

    # Split top header (artist/title) + bottom headless metadata across an image
    blocks = detect_artwork_blocks({
        "page_number": 19,
        "width": 612,
        "height": 792,
        "blocks": [
            {
                "type": 0,
                "bbox": (48.5, 65.3, 126.3, 85.3),
                "lines": [
                    {"bbox": (48.5, 65.3, 126.3, 73.3), "spans": [{"text": "FARROKH MAHDAVI", "bbox": (48.5, 65.3, 126.3, 73.3)}]},
                    {"bbox": (48.5, 77.3, 97.9, 85.3), "spans": [{"text": "Untitled, 2026", "bbox": (48.5, 77.3, 97.9, 85.3)}]},
                ],
            },
            {
                "type": 0,
                "bbox": (48.5, 581.4, 110.8, 637.4),
                "lines": [
                    {"bbox": (48.5, 581.4, 110.8, 589.4), "spans": [{"text": "Acrylic on canvas", "bbox": (48.5, 581.4, 110.8, 589.4)}]},
                    {"bbox": (48.5, 593.4, 87.6, 601.4), "spans": [{"text": "40 x 35 cm", "bbox": (48.5, 593.4, 87.6, 601.4)}]},
                    {"bbox": (48.5, 629.4, 102.8, 637.4), "spans": [{"text": "(FAMA050801)", "bbox": (48.5, 629.4, 102.8, 637.4)}]},
                ],
            },
        ],
    })
    assert len(blocks) == 1
    parsed = parse(blocks[0]["text"])
    assert parsed["artist_name"] == "FARROKH MAHDAVI"
    assert parsed["artwork_title"] == "Untitled"
    assert parsed["year_created"] == "2026"
    assert parsed["medium"] == "Acrylic on canvas"
    assert parsed["dimensions"]["original"] == "40 x 35 cm"


def test_artist_life_dates_circa_years_and_variable_dimensions():
    ruscha = parse(
        "Ed Ruscha  (b. 1937, Omaha, NE)\n"
        "Drops of Joy, 2014\n"
        "acrylic on linen\n"
        "15 x 19 in | 38.1 x 48.3 cm\n"
        "price upon request"
    )
    assert ruscha["artist_name"] == "Ed Ruscha"
    assert ruscha["artwork_title"] == "Drops of Joy"
    assert ruscha["year_created"] == "2014"

    price = parse(
        "Ken Price  (1935, Los Angeles, CA – 2012, Arroyo Hondo, NM)\n"
        "Yellow, 1968\n"
        "fired and painted ceramic\n"
        "7 x 5¼ x 5¾ in | 17.5 x 13.3 x 14.6 cm\n"
        "$350,000"
    )
    assert price["artist_name"] == "Ken Price"
    assert price["artwork_title"] == "Yellow"
    assert price["year_created"] == "1968"

    goode = parse(
        "Joe Goode\n"
        "(1937, Oklahoma City, OK – 2025, Los Angeles, CA)\n"
        "Untitled (Vandalism Series), 1972-1973\n"
        "oil on canvas in wood and plexiglass frame\n"
        "48 x 48 in | 121.9 x 121.9 cm\n"
        "$65,000"
    )
    assert goode["artist_name"] == "Joe Goode"
    assert goode["artwork_title"] == "Untitled (Vandalism Series)"
    assert goode["year_created"] == "1972-1973"

    bell = parse(
        "Larry Bell (b. 1939, Chicago IL)\n"
        "Untitled, c. 1964\n"
        "glass and metal\n"
        "14 ⅜ x 14 ⅜ in | 37.5 x 36.5 cm\n"
        "$400,000"
    )
    assert bell["artist_name"] == "Larry Bell"
    assert bell["artwork_title"] == "Untitled"
    assert bell["year_created"] == "1964"

    hammons = parse(
        "David Hammons (b. 1943, Springfield, IL)\n"
        "Poem in a Bottle , 2019\n"
        "mixed media glass bottle, video performance of\n"
        "Kamau Daáood reading The Value of the Poem, 2018\n"
        "into a bottle, framed printed text of his poem\n"
        "variable dimensions based on installation\n"
        "on reserve"
    )
    assert hammons["artist_name"] == "David Hammons"
    assert hammons["artwork_title"] == "Poem in a Bottle"
    assert hammons["year_created"] == "2019"
    assert hammons["medium"] == (
        "mixed media glass bottle, video performance of "
        "Kamau Daáood reading The Value of the Poem, 2018 "
        "into a bottle, framed printed text of his poem"
    )
    assert hammons["dimensions"]["original"] == "variable dimensions based on installation"


def test_right_aligned_wrapped_bilingual_titles_video_badge_and_decades():
    from app.services.artwork_block_detection_service import detect_artwork_blocks

    # Right-aligned wide lines & #code/price must stay in a single block while
    # a far-left "video" margin badge is excluded.
    blocks = detect_artwork_blocks({
        "page_number": 34,
        "width": 856,
        "height": 1253,
        "blocks": [
            {
                "type": 0,
                "bbox": (36.0, 1028.0, 826.6, 1219.3),
                "lines": [
                    {"bbox": (366.7, 1028.3, 826.6, 1060.9), "spans": [{"text": "pequeña vibración azul y negra [small blue", "bbox": (366.7, 1028.3, 826.6, 1060.9)}]},
                    {"bbox": (36.0, 1029.9, 80.7, 1053.1), "spans": [{"text": "video", "bbox": (36.0, 1029.9, 80.7, 1053.1)}]},
                    {"bbox": (543.8, 1061.9, 820.1, 1094.5), "spans": [{"text": "and black vibration], 2003", "bbox": (543.8, 1061.9, 820.1, 1094.5)}]},
                    {"bbox": (379.4, 1094.9, 824.6, 1117.9), "spans": [{"text": "screenprint in painted wood panel, painted metal elements,", "bbox": (379.4, 1094.9, 824.6, 1117.9)}]},
                    {"bbox": (696.4, 1119.9, 820.1, 1142.9), "spans": [{"text": "and nylon thread", "bbox": (696.4, 1119.9, 820.1, 1142.9)}]},
                    {"bbox": (550.1, 1144.9, 820.1, 1167.9), "spans": [{"text": "24,4 x 24,4 x 6,7 in | 62 x 62 x 17 cm", "bbox": (550.1, 1144.9, 820.1, 1167.9)}]},
                    {"bbox": (765.8, 1169.9, 820.1, 1192.9), "spans": [{"text": "#18221", "bbox": (765.8, 1169.9, 820.1, 1192.9)}]},
                    {"bbox": (726.5, 1196.3, 820.1, 1219.3), "spans": [{"text": "US$ 250,000", "bbox": (726.5, 1196.3, 820.1, 1219.3)}]},
                ],
            }
        ],
    })
    assert len(blocks) == 1
    parsed = parse(blocks[0]["text"])
    assert parsed["artwork_title"] == "pequeña vibración azul y negra [small blue and black vibration]"
    assert parsed["artist_name"] is None
    assert parsed["medium"] == "screenprint in painted wood panel, painted metal elements, and nylon thread"
    assert parsed["dimensions"]["original"] == "24,4 x 24,4 x 6,7 in"
    assert parsed["price"] == "US$ 250,000"

    right_aligned_code = detect_artwork_blocks({
        "page_number": 55,
        "width": 856,
        "height": 1253,
        "blocks": [
            {
                "type": 0,
                "bbox": (456.9, 1087.9, 820.1, 1219.3),
                "lines": [
                    {"bbox": (544.8, 1087.9, 820.1, 1120.5), "spans": [{"text": "sem título [untitled], 2009", "bbox": (544.8, 1087.9, 820.1, 1120.5)}]},
                    {"bbox": (456.9, 1120.8, 820.1, 1143.8), "spans": [{"text": "stainless steel, polycarbonate and industrial paint", "bbox": (456.9, 1120.8, 820.1, 1143.8)}]},
                    {"bbox": (527.5, 1145.8, 820.1, 1168.8), "spans": [{"text": "39,4 x 52,8 x 20,9 in | 100 x 134 x 53 cm", "bbox": (527.5, 1145.8, 820.1, 1168.8)}]},
                    {"bbox": (765.8, 1170.8, 820.1, 1193.8), "spans": [{"text": "#13185", "bbox": (765.8, 1170.8, 820.1, 1193.8)}]},
                    {"bbox": (735.6, 1196.3, 820.1, 1219.3), "spans": [{"text": "US$ 40,000", "bbox": (735.6, 1196.3, 820.1, 1219.3)}]},
                ],
            }
        ],
    })
    assert len(right_aligned_code) == 1
    parsed_55 = parse(right_aligned_code[0]["text"])
    assert parsed_55["artwork_title"] == "sem título [untitled]"
    assert parsed_55["price"] == "US$ 40,000"

    decade = parse(
        "sem título [untitled], 1960s\n"
        "painted wood relief\n"
        "11,8 x 11,8 x 3,1 in | 30 x 30 x 8 cm\n"
        "#11791\n"
        "US$ 90,000"
    )
    assert decade["artwork_title"] == "sem título [untitled]"
    assert decade["year_created"] == "1960s"
    assert decade["medium"] == "painted wood relief"

    three_line_wrapped = parse(
        "noturno/ estudo para formas côncavas e\n"
        "convexas 1 [study for concave and convex\n"
        "forms 1], 2026\n"
        "stainless steel, sand and matte automotive paint\n"
        "16,9 x 21,7 x 9,4 in | 43 x 55 x 24 cm\n"
        "#17967\n"
        "US$ 25,000"
    )
    assert three_line_wrapped["artwork_title"] == (
        "noturno/ estudo para formas côncavas e convexas 1 [study for concave and convex forms 1]"
    )
    assert three_line_wrapped["artist_name"] is None


def test_inline_comma_separated_captions_and_cta_exclusion():
    questioning = parse(
        "Questioning, 2026, Digital video, 58 minutes, 23 seconds, Edition of 3 + 1 AP, JUWE-0050, $18,000.00 USD\n"
        "To request a link to view this work, click here."
    )
    assert questioning["artwork_title"] == "Questioning"
    assert questioning["year_created"] == "2026"
    assert questioning["medium"] == "Digital video"
    assert questioning["price"] == "$18,000.00"

    curators = parse(
        "Curators Agree (Triple Canopy), 2025, Archival pigment print, 24 ¾ x 32 ¾ x 1 ½ inches;\n"
        "62.9 x 83.2 x 3.8 cm (framed), Edition of 3 + 1 AP, JUWE-0038, $8,000.00 USD"
    )
    assert curators["artwork_title"] == "Curators Agree (Triple Canopy)"
    assert curators["medium"] == "Archival pigment print"
    assert curators["dimensions"]["original"] == "24 3⁄4 x 32 3⁄4 x 1 1⁄2 inches"
    assert curators["year_created"] == "2025"

    newspaper = parse(
        "Albany Times Union (October 2, 2025), 2025, Newspaper,\n"
        "24 ½ x 23 ½ x 1 ½ inches, 62.2 x 59.7 x 3.8 cm (framed), JUWE-0044, $8,000.00 USD"
    )
    assert newspaper["artwork_title"] == "Albany Times Union (October 2, 2025)"
    assert newspaper["year_created"] == "2025"
    assert newspaper["medium"] == "Newspaper"
    assert newspaper["dimensions"]["original"] == "24 1⁄2 x 23 1⁄2 x 1 1⁄2 inches"
    assert newspaper["price"] == "$8,000.00"


def test_invalid_dimensionless_and_status_scraps_are_rejected():
    assert parse("Please inquire\n$30,000") is None
    assert parse("On reserve\n$15,000") is None
    assert parse("Published on paper, 2025") is None
    assert parse("Random fragment\n10 x 12 cm") is None

    # Physical artwork with dimensions + medium (missing year/price) still parses.
    physical = parse("Jane Doe\nStudio Study\nOil on canvas\n10 x 12 cm")
    assert physical is not None
    assert physical["artist_name"] == "Jane Doe"
    assert physical["artwork_title"] == "Studio Study"
    assert physical["medium"] == "Oil on canvas"
    assert physical["dimensions"]["original"] == "10 x 12 cm"

    # Dimension-less time-based work with medium + year + price/edition still parses.
    video_only_edition = parse("Echoes, 2026, Digital video, 12 minutes, Edition of 5")
    assert video_only_edition is not None
    assert video_only_edition["artwork_title"] == "Echoes"
    assert video_only_edition["medium"] == "Digital video"
    assert video_only_edition["year_created"] == "2026"


def test_lorcan_price_cleanup_easyocr_clustering_and_stacked_ocr_entries():
    from app.services.artwork_block_detection_service import detect_artwork_blocks
    from app.services.ocr_service import _cluster_ocr_boxes

    # GBP € OCR glitch + trailing tax note should normalize cleanly, and ALL-CAPS artist
    # should not merge into an OCR title with a missing opening parenthesis.
    whiteread = parse(
        "RACHEL WHITEREAD\n"
        "Untitled Pale Violet) , 2025\n"
        "Resin\n"
        "126 x 70x 15.5 cm 49.6 x 27.6x 6.1 in\n"
        "(R005153)\n"
        "Price: USD $ 255,000 plus applicable taxes"
    )
    assert whiteread["artist_name"] == "RACHEL WHITEREAD"
    assert whiteread["artwork_title"] == "Untitled Pale Violet)"
    assert whiteread["price"] == "USD $ 255,000"

    emin = parse(
        "TRACEY EMIN\n"
        "Outside, 2009\n"
        "Monoprint drawing with ink and pencil on paper\n"
        "10 x 10 cm 3.9x 3.9 in\n"
        "(R001462)\n"
        "Price: GBP € 15,000 plus ' applicable taxes"
    )
    assert emin["price"] == "GBP £ 15,000"

    # Stacked OCR entries with identical artist/medium and single-letter ref code split cleanly.
    clustered = _cluster_ocr_boxes(
        [
            ([[500, 1400], [660, 1400], [660, 1420], [500, 1420]], "GIANNI POLITI", 0.96),
            ([[480, 1425], [680, 1425], [680, 1445], [480, 1445]], "La vita che resta, 2022", 0.85),
            ([[540, 1450], [600, 1450], [600, 1470], [540, 1470]], "Bronze", 0.99),
            ([[460, 1475], [580, 1475], [580, 1495], [460, 1495]], "15x 6x 14 cm", 0.80),
            ([[590, 1475], [700, 1475], [700, 1495], [590, 1495]], "5.9x 2.4x 5.5 in", 0.82),
            ([[530, 1500], [620, 1500], [620, 1520], [530, 1520]], "(R005350)", 0.91),
            ([[500, 1545], [660, 1545], [660, 1565], [500, 1565]], "GIANNI POLITI", 0.90),
            ([[470, 1570], [690, 1570], [690, 1590], [470, 1590]], "Desiderio impertinente, 2022", 0.84),
            ([[540, 1595], [600, 1595], [600, 1615], [540, 1615]], "Bronze", 0.99),
            ([[460, 1620], [700, 1620], [700, 1640], [460, 1640]], "15 x 7x 10 cm 5.9x 2.8 x 3.9 in", 0.83),
            ([[530, 1645], [620, 1645], [620, 1665], [530, 1665]], "(R005351)", 0.92),
        ],
        sx=2.0,
        sy=2.0,
    )
    blocks = detect_artwork_blocks({
        "page_number": 51,
        "width": 596,
        "height": 842,
        "blocks": [],
        "ocr_blocks": clustered["blocks"],
    })
    assert len(blocks) == 2
    assert parse(blocks[0]["text"])["artwork_title"] == "La vita che resta"
    assert parse(blocks[1]["text"])["artwork_title"] == "Desiderio impertinente"
    assert parse(blocks[1]["text"])["artist_name"] == "GIANNI POLITI"
    assert parse(blocks[1]["text"])["medium"] == "Bronze"


def test_dimensions_first_checklist_layout_artist_inheritance_and_banner_stripping():
    from app.services.artwork_block_detection_service import detect_artwork_blocks
    from app.services.artwork_extraction_service import extract_artworks
    from app.services.artwork_matching_service import attach_page_images

    # Dimensions with "diameter inches" and $ 2000 price must not corrupt year or dimensions.
    swirly = parse(
        "SEAN GERSTLEY\n"
        "Swirly Queen 2\n"
        "16.75 x 15 diameter inches / 43 x 38 diameter cm\n"
        "Glaze and engobe on stoneware\n"
        "2026\n"
        "$ 5000"
    )
    assert swirly["artist_name"] == "SEAN GERSTLEY"
    assert swirly["artwork_title"] == "Swirly Queen 2"
    assert swirly["medium"] == "Glaze and engobe on stoneware"
    assert swirly["dimensions"]["original"] == "16.75 x 15 diameter inches"
    assert swirly["year_created"] == "2026"
    assert swirly["price"] == "$ 5000"

    chartreuse = parse(
        "Chartreuse/Blue Drip Vase\n"
        "17 x 10 x 10 inches / 43 x 25 x 25 cm\n"
        "Stoneware, porcelain slip, glaze,\n"
        "2026\n"
        "$ 2000"
    )
    assert chartreuse["artist_name"] is None
    assert chartreuse["artwork_title"] == "Chartreuse/Blue Drip Vase"
    assert chartreuse["medium"] == "Stoneware, porcelain slip, glaze"
    assert chartreuse["year_created"] == "2026"
    assert chartreuse["price"] == "$ 2000"

    # Multi-page checklist: strip CHECKLIST banner, inherit artist across entries/pages,
    # and avoid attaching repeated header banner images.
    pages = [
        {
            "page_number": 1,
            "width": 612.0,
            "height": 792.0,
            "text": "CHECKLIST\nGROUP EXHIBITION: A Field of Small Wonders\nCLARE BURSON\nKa-Boom! Red/ Blue\n13.5 x 6 x 6 inches\nCeramics and Comic Book Fragments\n2024\n$ 2600\nKa-Boom! Black/ White/ Red\n13.5 x 6 x 6 inches\nCeramics and Comic Book Fragments\n2024\n$ 2600",
            "blocks": [
                {
                    "type": 0,
                    "bbox": (90.0, 163.0, 544.0, 370.0),
                    "lines": [
                        {"bbox": (90.0, 163.0, 165.0, 175.0), "spans": [{"text": "CHECKLIST", "bbox": (90.0, 163.0, 165.0, 175.0)}]},
                        {"bbox": (306.0, 163.0, 544.0, 175.0), "spans": [{"text": "GROUP EXHIBITION: A Field of Small Wonders", "bbox": (306.0, 163.0, 544.0, 175.0)}]},
                        {"bbox": (234.0, 202.0, 334.0, 215.0), "spans": [{"text": "CLARE BURSON", "bbox": (234.0, 202.0, 334.0, 215.0)}]},
                        {"bbox": (234.0, 216.0, 353.0, 229.0), "spans": [{"text": "Ka-Boom! Red/ Blue", "bbox": (234.0, 216.0, 353.0, 229.0)}]},
                        {"bbox": (234.0, 230.0, 432.0, 243.0), "spans": [{"text": "13.5 x 6 x 6 inches", "bbox": (234.0, 230.0, 432.0, 243.0)}]},
                        {"bbox": (234.0, 244.0, 440.0, 257.0), "spans": [{"text": "Ceramics and Comic Book Fragments", "bbox": (234.0, 244.0, 440.0, 257.0)}]},
                        {"bbox": (234.0, 258.0, 264.0, 271.0), "spans": [{"text": "2024", "bbox": (234.0, 258.0, 264.0, 271.0)}]},
                        {"bbox": (234.0, 272.0, 274.0, 285.0), "spans": [{"text": "$ 2600", "bbox": (234.0, 272.0, 274.0, 285.0)}]},
                        {"bbox": (234.0, 300.0, 390.0, 313.0), "spans": [{"text": "Ka-Boom! Black/ White/ Red", "bbox": (234.0, 300.0, 390.0, 313.0)}]},
                        {"bbox": (234.0, 314.0, 432.0, 327.0), "spans": [{"text": "13.5 x 6 x 6 inches", "bbox": (234.0, 314.0, 432.0, 327.0)}]},
                        {"bbox": (234.0, 328.0, 440.0, 341.0), "spans": [{"text": "Ceramics and Comic Book Fragments", "bbox": (234.0, 328.0, 440.0, 341.0)}]},
                        {"bbox": (234.0, 342.0, 264.0, 355.0), "spans": [{"text": "2024", "bbox": (234.0, 342.0, 264.0, 355.0)}]},
                        {"bbox": (234.0, 356.0, 274.0, 369.0), "spans": [{"text": "$ 2600", "bbox": (234.0, 356.0, 274.0, 369.0)}]},
                    ],
                }
            ],
            "ocr_blocks": [],
            "image_count": 3,
        },
        {
            "page_number": 2,
            "width": 612.0,
            "height": 792.0,
            "text": "Generated Love\n8 inches diameter\nPorcelain, AI-generated image\nEdition 1/1\n2025\n$ 200",
            "blocks": [
                {
                    "type": 0,
                    "bbox": (195.0, 152.0, 425.0, 235.0),
                    "lines": [
                        {"bbox": (195.0, 152.0, 310.0, 165.0), "spans": [{"text": "Generated Love", "bbox": (195.0, 152.0, 310.0, 165.0)}]},
                        {"bbox": (195.0, 166.0, 340.0, 179.0), "spans": [{"text": "8 inches diameter", "bbox": (195.0, 166.0, 340.0, 179.0)}]},
                        {"bbox": (195.0, 180.0, 380.0, 193.0), "spans": [{"text": "Porcelain, AI-generated image", "bbox": (195.0, 180.0, 380.0, 193.0)}]},
                        {"bbox": (195.0, 194.0, 280.0, 207.0), "spans": [{"text": "Edition 1/1", "bbox": (195.0, 194.0, 280.0, 207.0)}]},
                        {"bbox": (195.0, 208.0, 240.0, 221.0), "spans": [{"text": "2025", "bbox": (195.0, 208.0, 240.0, 221.0)}]},
                        {"bbox": (195.0, 222.0, 245.0, 235.0), "spans": [{"text": "$ 200", "bbox": (195.0, 222.0, 245.0, 235.0)}]},
                    ],
                }
            ],
            "ocr_blocks": [],
            "image_count": 1,
        },
    ]
    assert len(detect_artwork_blocks(pages[0])) == 2
    records = extract_artworks(pages)
    assert len(records) == 3
    assert records[0]["artist_name"] == "CLARE BURSON"
    assert records[0]["artwork_title"] == "Ka-Boom! Red/ Blue"
    assert records[1]["artist_name"] == "CLARE BURSON"
    assert records[1]["artwork_title"] == "Ka-Boom! Black/ White/ Red"
    assert records[2]["artist_name"] == "CLARE BURSON"
    assert records[2]["artwork_title"] == "Generated Love"
    assert records[2]["medium"] == "Porcelain, AI-generated image"

    images = [
        {"url": "/media/t/logo.png", "page_number": 1, "kind": "embedded", "width": 1015, "height": 228, "bbox": [54.0, 36.0, 558.0, 149.2], "is_repeated_chrome": True},
        {"url": "/media/t/art1.png", "page_number": 1, "kind": "embedded", "width": 146, "height": 231, "bbox": [89.2, 186.8, 161.8, 301.6]},
        {"url": "/media/t/art2.png", "page_number": 1, "kind": "embedded", "width": 120, "height": 227, "bbox": [101.8, 301.7, 160.9, 413.4]},
        {"url": "/media/t/art3.png", "page_number": 2, "kind": "embedded", "width": 205, "height": 205, "bbox": [86.2, 147.8, 183.8, 245.3]},
    ]
    matched = attach_page_images(records, images, pages)
    assert [m["primary_image"] for m in matched] == [
        "/media/t/art1.png",
        "/media/t/art2.png",
        "/media/t/art3.png",
    ]


def test_white_cube_separate_left_artist_title_before_year_and_eur_prefix_price():
    from app.services.artwork_block_detection_service import detect_artwork_blocks
    from app.services.artwork_extraction_service import extract_artworks

    page = {
        "page_number": 5,
        "width": 595.3,
        "height": 841.9,
        "text": (
            "ANSELM KIEFER\n"
            "Des Malers Atelier\n"
            "2024\n"
            "Emulsion, oil, acrylic, shellac, gold leaf and sediment of\n"
            "electrolysis on canvas\n"
            "280 × 190 cm | 110 1/4 × 74 3/4 in.\n"
            "EUR 1,150,000 plus applicable taxes"
        ),
        "blocks": [
            {
                "type": 0,
                "bbox": (39.7, 35.7, 155.5, 53.4),
                "lines": [
                    {"bbox": (39.7, 35.7, 155.5, 53.4), "spans": [{"text": "ANSELM KIEFER", "bbox": (39.7, 35.7, 155.5, 53.4)}]},
                ],
            },
            {
                "type": 0,
                "bbox": (307.6, 36.9, 511.9, 119.7),
                "lines": [
                    {"bbox": (307.6, 36.9, 376.0, 47.7), "spans": [{"text": "Des Malers Atelier", "bbox": (307.6, 36.9, 376.0, 47.7)}]},
                    {"bbox": (307.6, 48.9, 326.3, 59.7), "spans": [{"text": "2024", "bbox": (307.6, 48.9, 326.3, 59.7)}]},
                    {"bbox": (307.6, 60.9, 511.9, 71.7), "spans": [{"text": "Emulsion, oil, acrylic, shellac, gold leaf and sediment of", "bbox": (307.6, 60.9, 511.9, 71.7)}]},
                    {"bbox": (307.6, 72.9, 390.3, 83.7), "spans": [{"text": "electrolysis on canvas", "bbox": (307.6, 72.9, 390.3, 83.7)}]},
                    {"bbox": (307.6, 84.9, 420.8, 95.7), "spans": [{"text": "280 × 190 cm | 110 1/4 × 74 3/4 in.", "bbox": (307.6, 84.9, 420.8, 95.7)}]},
                    {"bbox": (307.6, 108.9, 442.3, 119.7), "spans": [{"text": "EUR 1,150,000 plus applicable taxes", "bbox": (307.6, 108.9, 442.3, 119.7)}]},
                ],
            },
        ],
        "ocr_blocks": [],
        "image_count": 1,
    }

    blocks = detect_artwork_blocks(page)
    assert len(blocks) == 1
    records = extract_artworks([page])
    assert len(records) == 1
    rec = records[0]
    assert rec["artist_name"] == "ANSELM KIEFER"
    assert rec["artwork_title"] == "Des Malers Atelier"
    assert rec["year_created"] == "2024"
    assert rec["medium"] == "Emulsion, oil, acrylic, shellac, gold leaf and sediment of electrolysis on canvas"
    assert rec["dimensions"]["original"] == "280 × 190 cm"
    assert rec["price"] == "EUR 1,150,000"


def test_three_column_art_fair_catalogue_with_provenance_circa_and_wrapped_signatures():
    from app.services.artwork_block_detection_service import detect_artwork_blocks
    from app.services.artwork_extraction_service import extract_artworks

    page_botero = {
        "page_number": 27,
        "width": 1080.0,
        "height": 1920.0,
        "text": (
            "27\nFERNANDO\nBOTERO\nb. 1932\nd. 2023\n"
            "Gatto\nCirca 1998-2000\nBronze\nEdition: 6/6\n"
            "Signed and numbered 'BoTero 6/6' on the side\nof the base\n"
            "14.2 x 18.9 x 9.1 in. | 36 x 48 x 23 cm\n"
            "PROVENANCE\nPrivate collection\nCERTIFICATE\nThe artist has confirmed."
        ),
        "blocks": [
            {
                "type": 0,
                "bbox": (50.0, 1667.0, 1030.0, 1866.0),
                "lines": [
                    {"bbox": (1006.0, 36.3, 1030.0, 48.5), "spans": [{"text": "27", "bbox": (1006.0, 36.3, 1030.0, 48.5)}]},
                    {"bbox": (50.0, 1667.4, 183.6, 1699.0), "spans": [{"text": "FERNANDO", "bbox": (50.0, 1667.4, 183.6, 1699.0)}]},
                    {"bbox": (50.0, 1696.2, 147.4, 1727.8), "spans": [{"text": "BOTERO", "bbox": (50.0, 1696.2, 147.4, 1727.8)}]},
                    {"bbox": (50.0, 1725.2, 122.1, 1756.5), "spans": [{"text": "b. 1932", "bbox": (50.0, 1725.2, 122.1, 1756.5)}]},
                    {"bbox": (50.0, 1754.0, 126.3, 1785.3), "spans": [{"text": "d. 2023", "bbox": (50.0, 1754.0, 126.3, 1785.3)}]},
                    {"bbox": (264.0, 1669.4, 306.7, 1692.9), "spans": [{"text": "Gatto", "bbox": (264.0, 1669.4, 306.7, 1692.9)}]},
                    {"bbox": (264.0, 1691.0, 391.8, 1714.5), "spans": [{"text": "Circa 1998-2000", "bbox": (264.0, 1691.0, 391.8, 1714.5)}]},
                    {"bbox": (264.0, 1734.3, 319.2, 1757.7), "spans": [{"text": "Bronze", "bbox": (264.0, 1734.3, 319.2, 1757.7)}]},
                    {"bbox": (264.0, 1755.9, 356.4, 1779.3), "spans": [{"text": "Edition: 6/6", "bbox": (264.0, 1755.9, 356.4, 1779.3)}]},
                    {"bbox": (264.0, 1777.5, 632.9, 1800.9), "spans": [{"text": "Signed and numbered 'BoTero 6/6' on the side", "bbox": (264.0, 1777.5, 632.9, 1800.9)}]},
                    {"bbox": (264.0, 1799.1, 351.1, 1822.5), "spans": [{"text": "of the base", "bbox": (264.0, 1799.1, 351.1, 1822.5)}]},
                    {"bbox": (264.0, 1842.3, 535.6, 1865.7), "spans": [{"text": "14.2 x 18.9 x 9.1 in. | 36 x 48 x 23 cm", "bbox": (264.0, 1842.3, 535.6, 1865.7)}]},
                    {"bbox": (652.0, 1671.3, 753.1, 1695.1), "spans": [{"text": "PROVENANCE", "bbox": (652.0, 1671.3, 753.1, 1695.1)}]},
                    {"bbox": (652.0, 1688.1, 749.1, 1711.9), "spans": [{"text": "Private collection", "bbox": (652.0, 1688.1, 749.1, 1711.9)}]},
                ],
            }
        ],
        "ocr_blocks": [],
        "image_count": 1,
    }
    assert len(detect_artwork_blocks(page_botero)) == 1
    records = extract_artworks([page_botero])
    assert len(records) == 1
    rec = records[0]
    assert rec["artist_name"] == "FERNANDO BOTERO"
    assert rec["artwork_title"] == "Gatto"
    assert rec["medium"] == "Bronze"
    assert rec["year_created"] == "1998-2000"
    assert rec["dimensions"]["original"] == "14.2 x 18.9 x 9.1 in"

    # Quoted title inside signature note & "Unique piece" must not corrupt artist or medium.
    pieter = parse(
        "Bright As Lightning\n"
        "2025\n"
        "Corten steel on wooden base\n"
        "Unique piece\n"
        "Signed\n"
        "63 x 31.5 x 25.6 in. | 160 x 80 x 65 cm"
    )
    assert pieter["artwork_title"] == "Bright As Lightning"
    assert pieter["medium"] == "Corten steel on wooden base"
    assert pieter["year_created"] == "2025"


def test_prefixed_lwh_dimensions_and_underscore_inventory_codes():
    rec = parse(
        "Keith Haring\n"
        "Untitled (Red Arching Figure), 1985\n"
        "steel and enamel\n"
        "L53 1/4 x W30 x H19 in\n"
        "(KH_030)"
    )
    assert rec is not None
    assert rec["artist_name"] == "Keith Haring"
    assert rec["artwork_title"] == "Untitled (Red Arching Figure)"
    assert rec["medium"] == "steel and enamel"
    assert rec["dimensions"]["original"] == "L53 1/4 x W30 x H19 in"
    assert rec["year_created"] == "1985"
    assert rec["extra_metadata"]["inventory_code"] == "KH_030"


def test_various_sizes_and_archival_print_inline_captions():
    from app.services.artwork_block_detection_service import detect_artwork_blocks
    from app.services.artwork_extraction_service import extract_artworks
    from app.services.page_classification_service import classify_page

    def _page(page_number: int, lines: list[str]) -> dict:
        blocks = [
            {
                "bbox": (40.0, 500.0 + idx * 18.0, 560.0, 514.0 + idx * 18.0),
                "text": line,
            }
            for idx, line in enumerate(lines)
        ]
        return {
            "page_number": page_number,
            "width": 612.0,
            "height": 792.0,
            "text": "\n".join(lines),
            "blocks": blocks,
            "ocr_blocks": [],
            "image_count": 1,
        }

    pages = [
        _page(1, ["Champagne Blast Off, 2020, Archival pigment print on metallic paper, Available in various sizes"]),
        _page(2, ["Christopher Boffoli", "Matcha Lawnmower, 2026", "Archival pigment ink print on metallic paper, Available in various sizes"]),
        _page(3, ["Christopher Boffoli", "Swiss Cheese Hole in One, 2018", "Archival pigment print on metallic paper, Various sizes available"]),
        _page(4, ["Macaron Production Team, 2012, Archival pigment print on metallic paper, Available in various", "sizes"]),
        _page(5, ["Ice Cream Snowboarder, 2021, Edition of 5, Archival pigment ink print on metallic paper, 30 x 30", "inches"]),
        _page(6, ["Doughnut Snowblower, Archival pigment ink print on metallic paper, Available in various sizes"]),
        _page(7, ["Champagne Scuba (Vertical), 2014, Archival pigment ink print on metallic paper"]),
        # Non-artwork installation / press notes must still be skipped.
        _page(8, ["Installation of 'Champagne Scuba' in a private residence"]),
        _page(9, ["Blackberry CSI in Embark Magazine, Fall 2016. Designed by Andrew Gath."]),
    ]

    for p in pages[:7]:
        assert classify_page(p)["page_type"] == "artwork_candidate"
    for p in pages[:6]:
        assert len(detect_artwork_blocks(p)) == 1

    extracted = extract_artworks(pages)
    assert [r["page_numbers"][0] for r in extracted] == [1, 2, 3, 4, 5, 6, 7]

    by_page = {r["page_numbers"][0]: r for r in extracted}
    assert by_page[1]["artwork_title"] == "Champagne Blast Off"
    assert by_page[1]["medium"] == "Archival pigment print on metallic paper"
    assert by_page[1]["dimensions"]["original"] == "Available in various sizes"
    assert by_page[1]["year_created"] == "2020"

    assert by_page[2]["artist_name"] == "Christopher Boffoli"
    assert by_page[2]["artwork_title"] == "Matcha Lawnmower"
    assert by_page[2]["medium"] == "Archival pigment ink print on metallic paper"
    assert by_page[2]["dimensions"]["original"] == "Available in various sizes"
    assert by_page[2]["year_created"] == "2026"

    assert by_page[3]["artist_name"] == "Christopher Boffoli"
    assert by_page[3]["artwork_title"] == "Swiss Cheese Hole in One"
    assert by_page[3]["dimensions"]["original"] == "Various sizes available"

    assert by_page[4]["artwork_title"] == "Macaron Production Team"
    assert by_page[4]["dimensions"]["original"] == "Available in various sizes"

    assert by_page[5]["artwork_title"] == "Ice Cream Snowboarder"
    assert by_page[5]["medium"] == "Archival pigment ink print on metallic paper"
    assert by_page[5]["dimensions"]["height"] == "30"
    assert by_page[5]["dimensions"]["width"] == "30"

    assert by_page[6]["artwork_title"] == "Doughnut Snowblower"
    assert by_page[6]["year_created"] is None
    assert by_page[6]["medium"] == "Archival pigment ink print on metallic paper"
    assert by_page[6]["dimensions"]["original"] == "Available in various sizes"

    assert by_page[7]["artwork_title"] == "Champagne Scuba (Vertical)"
    assert by_page[7]["year_created"] == "2014"
    assert by_page[7]["medium"] == "Archival pigment ink print on metallic paper"


def test_bio_and_quote_prose_do_not_leak_into_title_or_artist():
    rec = parse(
        "Heide Fasnacht\n"
        "Born Cleveland; based in New York\n"
        "Heide Fasnacht has spent decades on sudden, unstable phenomena.\n"
        "The photograph, the painting, and the motion of bird migration are\n"
        "puzzled together into one highly textured hybrid.\n"
        "— Heide Fasnacht\n"
        "Heide Fasnacht (b. 1951)\n"
        "Animal Modernities, 2026\n"
        "Mixed media painting on wood panel\n"
        "72 x 48 inches\n"
        "$22,000"
    )
    assert rec is not None
    assert rec["artist_name"] == "Heide Fasnacht"
    assert rec["artwork_title"] == "Animal Modernities"
    assert rec["medium"] == "Mixed media painting on wood panel"
    assert rec["dimensions"]["original"] == "72 x 48 inches"
    assert rec["year_created"] == "2026"
    assert rec["price"] == "$22,000"


def test_stacked_checklist_inline_status_suffix_stays_with_price_entry():
    from app.services.artwork_block_detection_service import detect_artwork_blocks
    from app.services.artwork_extraction_service import extract_artworks

    blocks_data = [
        {"bbox": (153.1, 349.3, 250.5, 361.8), "text": "Joe Henry Baker (b. 1989)"},
        {"bbox": (153.1, 362.5, 250.5, 375.0), "text": "Fade In Fade Out 3, 2026"},
        {"bbox": (153.1, 376.0, 250.5, 388.5), "text": "Fabric dye and bleach on canvas"},
        {"bbox": (153.1, 390.0, 230.0, 402.5), "text": "12 x 16 inches"},
        {"bbox": (153.1, 426.7, 250.6, 439.3), "text": "12 ½ x 16 5⁄8 inches, framed"},
        {"bbox": (153.1, 442.5, 178.8, 455.0), "text": "$1,200"},
        {"bbox": (178.8, 445.3, 204.7, 454.9), "text": "· Sold"},
        {"bbox": (152.9, 472.3, 244.9, 484.9), "text": "Heide Fasnacht (b. 1951)"},
        {"bbox": (152.9, 485.1, 211.4, 497.6), "text": "Xcelerator, 2020"},
        {"bbox": (152.9, 498.5, 244.9, 511.0), "text": "Mixed media painting on wood panel"},
        {"bbox": (152.9, 512.0, 220.0, 524.5), "text": "18 x 24 inches"},
        {"bbox": (152.9, 526.0, 190.0, 538.5), "text": "$4,500"},
    ]
    page = {
        "page_number": 31,
        "width": 792.0,
        "height": 612.0,
        "image_count": 2,
        "ocr_blocks": [],
        "text": "\n".join(b["text"] for b in blocks_data),
        "blocks": blocks_data,
    }

    blocks = detect_artwork_blocks(page)
    assert len(blocks) == 2
    assert not blocks[1]["text"].startswith("· Sold")

    records = extract_artworks([page])
    assert len(records) == 2
    assert records[0]["artist_name"] == "Joe Henry Baker"
    assert records[0]["artwork_title"] == "Fade In Fade Out 3"
    assert records[1]["artist_name"] == "Heide Fasnacht"
    assert records[1]["artwork_title"] == "Xcelerator"


def test_image_extraction_filters_clipped_ghost_placements(tmp_path):
    import fitz
    import numpy as np
    from PIL import Image
    from app.services.image_extraction_service import extract_page_images

    # Create a distinct textured RGB image so render correlation distinguishes visible vs clipped rects.
    arr = np.zeros((100, 100, 3), dtype=np.uint8)
    for y in range(100):
        for x in range(100):
            arr[y, x] = ((x * 5) % 256, (y * 3) % 256, ((x + y) * 2) % 256)
    img_path = tmp_path / "sample.png"
    Image.fromarray(arr).save(img_path)

    pdf_path = tmp_path / "clipped.pdf"
    doc = fitz.open()
    page = doc.new_page(width=400, height=400)
    visible_rect = fitz.Rect(40, 40, 140, 140)
    page.insert_image(visible_rect, filename=str(img_path))
    xref = page.get_images(full=True)[0][0]
    im_name = page.get_images(full=True)[0][7]

    # Inject a clipped ghost copy of the exact same XObject outside a 1x1 clip box.
    ghost_stream = (
        f"q 0 0 1 1 re W n 100 0 0 100 220 40 cm /{im_name} Do Q\n"
    ).encode("ascii")
    page_xref = page.xref
    doc.update_stream(
        page_xref,
        page.read_contents() + b"\n" + ghost_stream,
    )
    doc.save(pdf_path)
    doc.close()

    extracted = extract_page_images(str(pdf_path), "clipped_test", tmp_path / "out")
    embedded = [item for item in extracted if item.get("kind") == "embedded"]
    assert len(embedded) == 1
    assert abs(embedded[0]["bbox"][0] - visible_rect.x0) < 2.0
    assert abs(embedded[0]["bbox"][1] - visible_rect.y0) < 2.0
