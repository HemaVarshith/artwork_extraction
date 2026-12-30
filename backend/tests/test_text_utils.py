from app.utils.text_utils import parse_dimensions, clean_text

def test_dimensions_inches():
    result = parse_dimensions("52 x 96 inches")
    assert result["height"] == "52"
    assert result["width"] == "96"

def test_dimensions_cm():
    result = parse_dimensions("132.08 x 243.84 cm")
    assert result["height"] == "132.08"
    assert result["width"] == "243.84"

def test_clean_text():
    assert clean_text("Oil   on canvas") == "Oil on canvas"

def test_mixed_fractional_inch_dimensions():
    result = parse_dimensions('21 ¼" x 9 ½ x 2 ¾"')
    assert result["original"] == '21 1⁄4" x 9 1⁄2 x 2 3⁄4"'
    assert result["height"] == "21 1⁄4"
    assert result["width"] == "9 1⁄2"
    assert result["depth"] == "2 3⁄4"
    assert result["unit"] == '"'


def test_mixed_fractional_inch_dimensions_with_partial_units():
    result = parse_dimensions('33 ¼" x 10 ½" x 3"')
    assert result["original"] == '33 1⁄4" x 10 1⁄2" x 3"'
    assert result["height"] == "33 1⁄4"
    assert result["width"] == "10 1⁄2"
    assert result["depth"] == "3"

def test_labelled_height_width_inch_dimensions():
    result = parse_dimensions('50” H x 36” W')
    assert result['height'] == '50'
    assert result['width'] == '36'


def test_labelled_height_width_depth_inch_dimensions():
    result = parse_dimensions('33”H x 25”W x 1.25”D')
    assert result['height'] == '33'
    assert result['width'] == '25'
    assert result['depth'] == '1.25'


def test_double_quote_typo_falls_back_cleanly_to_inches():
    result = parse_dimensions('Approximately 63 3/4”” x 42” (162 x 106.5 cm)')
    assert result['original'] == '63 3/4” x 42”'
    assert result['height'] == '63 3/4'
    assert result['width'] == '42'
    assert result['unit'] == '”'


def test_single_qualified_height_dimension():
    result = parse_dimensions('30” tall (76 cm)')
    assert result['original'] == '30” tall'
    assert result['height'] == '30'
    assert result['width'] is None
    assert result['unit'] == '”'


def test_hyphenated_fractional_and_variable_dimensions():
    hyph = parse_dimensions('20 x 9-½ x 4-½ in | 50.8 x 24.13 x 76.2 cm')
    assert hyph['original'] == '20 x 9-1⁄2 x 4-1⁄2 in'
    assert hyph['height'] == '20'
    assert hyph['width'] == '9-1⁄2'
    assert hyph['depth'] == '4-1⁄2'

    var = parse_dimensions('variable dimensions based on installation')
    assert var['original'] == 'variable dimensions based on installation'
