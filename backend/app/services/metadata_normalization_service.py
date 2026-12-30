import re
from typing import Any
from ..utils.text_utils import parse_dimensions

_LABELS = {
    "medium": re.compile(r"^\s*(?:medium|materials?|technique|support)\s*[:：-]\s*(.*?)\s*$", re.I),
    "year": re.compile(
        r"^\s*(?:year|year created|date created|created)\s*[:：-]\s*"
        r"((?:18|19|20)\d{2}(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2})|s)?)\s*$",
        re.I,
    ),
    "price": re.compile(r"^\s*(?:price|asking price)\s*[:：-]\s*(.+?)\s*$", re.I),
    "signed": re.compile(r"^\s*(?:signed|signature)\s*[:：-]\s*(.*?)\s*$", re.I),
}
_YEAR_RE = re.compile(
    r"(?<!\d)(?:18|19|20)\d{2}(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2})(?![\d-])|s)?(?!\d)"
)
_BIRTH_YEAR_RE = re.compile(
    r"(?:\(\s*(?:(?:b\.?|born|d\.?|died)\s*(?:17|18|19|20)\d{2}|(?:17|18|19|20)\d{2}\s*(?:[,–—-]|\s+[–—-]))[^()]{0,120}\)|"
    r"(?:\b[bd]\s*\.?\s*|\b(?:born|died)(?:\s+in)?\s+)(?:17|18|19|20)\d{2}\b)",
    re.I,
)
_PRICE_RE = re.compile(
    r"(?<![\w])(?:"
    r"(?:(?:US|USD|CA|AU|HK|NZ|SG|GBP|EUR|CHF)\s*)?[$€£¥]\s?\d[\d,.]*(?:\s?(?:k|m))?"
    r"|(?:USD|EUR|GBP|INR|CAD|AUD|CHF)\s+\d[\d,.]*(?:\s?(?:k|m))?"
    r"|\d[\d,.]*\s?(?:USD|EUR|GBP|CHF)"
    r")\b",
    re.I,
)
_POR_RE = re.compile(r"(?<!\w)(?:P\.?\s*O\.?\s*R\.?|Price\s+(?:on|upon)\s+request)(?!\w)", re.I)
_FIELD_START_RE = re.compile(r"^\s*(?:artist|title|artwork|medium|materials?|technique|support|dimensions?|size|year|date created|price|signed|signature|edition|provenance|exhibition|event)\s*[:：-]", re.I)
_NON_MEDIUM_META_RE = re.compile(
    r"^(?:signed|unsigned|initialed|numbered|dated(?:\s+and\s+signed)?|stamped|"
    r"incised|inscribed|the\s+work\s+bears|bears\s+(?:a|an|the)|"
    r"foundation\s+stamped|embroidered|edition(?:\s+of|\s*:)?|"
    r"unique\s+(?:piece|work)$|"
    r"variable\s+edition|series\s+of|from\s+a\s+series|"
    r"this\s+is\s+(?:a\s+unique|ap)|published\s+by|produced\s+by|"
    r"provenance\b|exhibited\b|literature\b|certificate\b|"
    r"ref\s*:|please\s+inquire|p\.?\s*o\.?\s*r\.?|"
    r"artist\s+full\s+name|artwork\s+title)\b",
    re.I,
)


def _lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", line).strip(" •|\t") for line in (text or "").splitlines() if line.strip()]


def _label_value(lines: list[str], pattern: re.Pattern) -> str | None:
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if not match:
            continue
        value = match.group(1).strip()
        if not value and index + 1 < len(lines) and not _FIELD_START_RE.match(lines[index + 1]):
            value = lines[index + 1].strip()
        # Join continuation lines until another explicit field or clear numeric metadata.
        if value:
            parts = [value]
            for following in lines[index + 1:index + 3]:
                if _FIELD_START_RE.match(following) or _PRICE_RE.search(following) or _YEAR_RE.fullmatch(following):
                    break
                if re.search(r"\d(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]\s*\d", following):
                    break
                if not match.group(1).strip() and following == value:
                    continue
                parts.append(following)
            return " ".join(parts).strip()
    return None


def _clean_medium_value(value: str | None) -> str | None:
    if not value:
        return value
    cleaned = re.sub(r"(?i)(?<=[a-z])\d+(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]\s*$", "", value).strip()
    cleaned = re.sub(r"(?i)\s+\d+(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]\s*$", "", cleaned).strip()
    cleaned = re.sub(
        r"(?i)\s*[,;|–—-]?\s*\b(?:(?:available\s+in\s+)?various\s+sizes(?:\s+available)?|sizes?\s+available\s+on\s+request)\b\s*$",
        "",
        cleaned,
    ).strip(" ,;|–—-")
    return cleaned or None


def _candidate_medium(lines: list[str], year: str | None, price: str | None) -> str | None:
    """Extract an unlabelled medium line or wrapped material phrase without confusing titles or birth years."""
    dimension_line_re = re.compile(
        r"(?:[LHWD]\s*)?\d(?:\s+\d+\s*[⁄/]\s*\d+|-\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*(?:cm|mm|inches|inch|in\.?|[\"″”]+)?\s*[x×]\s*(?:[LHWD]\s*)?\d|"
        r"\d(?:\s+\d+\s*[⁄/]\s*\d+|-\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*(?:(?:diameter|diam\.?)\s+)?(?:cm|mm|inches|inch|in\.?|[\"″”]+)\s*"
        r"(?:tall|high|wide|long|deep|diameter|diam\.?|height|width|depth|h|w|d)\b|"
        r"\b(?:cm|mm|inches|inch)\b|\b\d+\s*in\.?\b|"
        r"\bdimensions?\b|"
        r"^(?:overall|framed|unframed|each|\d+\s+panels?)\b|"
        r"^\s*(?:(?:available\s+in\s+)?various\s+sizes(?:\s+available)?|sizes?\s+available\s+on\s+request)\s*$",
        re.I,
    )
    caption_year_re = re.compile(
        r"(?:[,;|]\s*(?:c\.|ca\.?|circa)|[,;|])\s*(?:(?:18|19|20)\d{2}(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2}))?|n\.?d\.?)\s*$",
        re.I,
    )
    non_medium_re = re.compile(
        r"@|https?://|www\.|\|\s*\S+\.[a-z]{2,}|"
        r"\b(?:street|st\.|road|rd\.|avenue|ave\.|marrakesh|morocco|studio address|"
        r"gallery|booth|stand|hall|pavilion|biography|curriculum vitae|artist statement)\b",
        re.I,
    )
    material_terms_re = re.compile(
        r"\b(?:acrylic|oil|watercolou?r|gouache|ink|saltwater|linocuts?|monoprints?|"
        r"collage|bronze|aluminum|aluminium|stainless steel|woodcuts?|wood|canvas|linen|"
        r"paper|photograph|photogram|gelatin|pigment|graphite|charcoal|pastel|"
        r"tempera|resin|fiberglass|fibreglass|ceramic|earthenware|porcelain|stoneware|"
        r"glaze|underglaze|engobe|slip|terra\s+sigillata|oxides?|stains?|grog|"
        r"tezontle|basalt|enamel|epoxy|beeswax|thread|textiles?|"
        r"screenprints?|silkscreens?|lithographs?|etchings?|aquatints?|engravings?|"
        r"embroidery|textile|wool|dyeprints?|dyes?|appliquee?|cloth|"
        r"steel|copper|silver|plaster|stone|soapstone|alabaster|"
        r"calcite|plexiglass|plastic|glass|pencil|metal|adhesives?|bamboo|glue|"
        r"emulsion|shellac|electrolysis|mixed media|found object|digital print|"
        r"relief printing|panel|composite|animation|lcd|screen|computer|"
        r"crystalline|corten|onyx|murano|tarpaulin|vinyl|lenox|plexiglas|dayglo|leather|spraypaint)\b",
        re.I,
    )

    def _is_candidate_line(value: str) -> bool:
        value = value.strip()
        if not value or len(value) > 240 or _FIELD_START_RE.match(value):
            return False
        if value.casefold() in {"untitled", "artwork", "selected works", "installation view", "detail", "cv"}:
            return False
        if _NON_MEDIUM_META_RE.match(value):
            return False
        if dimension_line_re.search(value):
            return False
        if _YEAR_RE.fullmatch(value.strip("()")) or _BIRTH_YEAR_RE.search(value) or caption_year_re.search(value):
            return False
        if (year and value == year) or (price and value == price) or _PRICE_RE.search(value):
            return False
        if re.fullmatch(r"[\W\d_]+", value) or len(value.split()) > 16:
            return False
        if non_medium_re.search(value):
            return False
        if re.fullmatch(r"\(?[A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*\)?", value) or re.fullmatch(r"#\d+", value):
            return False
        if value.isupper() and re.search(r"\d", value):
            return False
        return True

    dimension_indices = [
        i for i, line in enumerate(lines)
        if dimension_line_re.search(line)
    ]
    price_indices = [
        i for i, line in enumerate(lines)
        if _PRICE_RE.search(line) or _POR_RE.search(line) or (price and line.strip() == price)
    ]
    dim_or_price_indices = sorted(set(dimension_indices + price_indices))
    first_marker = min(dim_or_price_indices) if dim_or_price_indices else len(lines)

    circa_year_re = re.compile(rf"^(?:(?:c\.|ca\.?|circa)\s+)?{_YEAR_RE.pattern}$", re.I)
    year_anchor_indices = [
        i for i, line in enumerate(lines)
        if not _BIRTH_YEAR_RE.search(line)
        and (circa_year_re.fullmatch(line.strip("()")) or caption_year_re.search(line.strip()))
    ]

    # Prefer material lines between the title/year anchor and dimensions/price
    # (or end of block when dimensions/price are absent).
    valid_year_anchors = [i for i in year_anchor_indices if i < first_marker]
    if valid_year_anchors:
        anchor = valid_year_anchors[-1]
        if (
            len(valid_year_anchors) >= 2
            and any(material_terms_re.search(lines[k]) for k in range(valid_year_anchors[0] + 1, valid_year_anchors[-1]))
        ):
            anchor = valid_year_anchors[0]
        between = []
        for idx in range(anchor + 1, first_marker):
            value = lines[idx].strip()
            if _is_candidate_line(value):
                between.append(value)
            elif (
                between
                and caption_year_re.search(value)
                and not _YEAR_RE.fullmatch(value.strip("()"))
                and not _BIRTH_YEAR_RE.search(value)
                and idx + 1 < first_marker
                and _is_candidate_line(lines[idx + 1].strip())
            ):
                # Keep wrapped medium phrases that quote an earlier date inside the description.
                between.append(value)
            elif between:
                break
        if between:
            combined = re.sub(r"\s+", " ", " ".join(between)).strip()
            if 0 < len(combined) <= 240:
                return combined

    # Fallback for layouts where dimensions precede medium and year/price:
    # Title -> Dimensions -> Medium -> [Edition] -> Year -> Price
    if not valid_year_anchors and dimension_indices:
        dim_start = dimension_indices[0]
        after_dim = dim_start + 1
        while after_dim < len(lines) and dimension_line_re.search(lines[after_dim]):
            after_dim += 1
        end_markers = [i for i in sorted(set(year_anchor_indices + price_indices)) if i >= after_dim]
        post_dim_end = end_markers[0] if end_markers else len(lines)
        between_dim_and_end = []
        for idx in range(after_dim, post_dim_end):
            value = lines[idx].strip()
            if _is_candidate_line(value):
                between_dim_and_end.append(value)
            elif between_dim_and_end:
                break
        if between_dim_and_end:
            combined = re.sub(r"\s+", " ", " ".join(between_dim_and_end)).strip(" ,;")
            if 0 < len(combined) <= 240:
                return combined

    # Fallback when no title/year precedes dimensions/price (or year appears after medium).
    candidates = [(index, line.strip()) for index, line in enumerate(lines) if _is_candidate_line(line)]
    if not candidates:
        return None

    marker_indices = sorted(set(dim_or_price_indices + year_anchor_indices))
    if not marker_indices:
        return None
    marker = min(marker_indices)
    # Do not walk above a Title, Year caption line that had no medium after it.
    if valid_year_anchors and caption_year_re.search(lines[valid_year_anchors[-1]].strip()):
        return None

    preceding = [(i, value) for i, value in candidates if 0 < marker - i <= 2]
    if len(preceding) == 1:
        return preceding[0][1]
    material_preceding = [value for _, value in preceding if material_terms_re.search(value)]
    if material_preceding:
        combined = re.sub(r"\s+", " ", " ".join(material_preceding)).strip()
        if 0 < len(combined) <= 240:
            return combined
    return None


def extract_metadata(text: str | list[str] | None) -> dict[str, Any]:
    lines = _lines("\n".join(text) if isinstance(text, list) else (text or ""))
    joined = "\n".join(lines)
    dimensions = parse_dimensions(joined)
    year = _label_value(lines, _LABELS["year"])
    if not year:
        # Avoid promoting years embedded in event date ranges when possible.
        year_candidates = []
        for line in lines:
            # Birth/life dates describe the artist, not the artwork.
            cleaned_line = _BIRTH_YEAR_RE.sub("", line)
            if not cleaned_line.strip():
                continue
            if re.search(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\b", cleaned_line, re.I):
                continue
            cleaned_no_price = _PRICE_RE.sub("", cleaned_line)
            year_candidates.extend(m.group(0) for m in _YEAR_RE.finditer(cleaned_no_price))
        year = year_candidates[-1] if year_candidates else None
    price = _label_value(lines, _LABELS["price"])
    if not price:
        match = _PRICE_RE.search(joined)
        price = match.group(0).strip() if match else None
    if not price:
        por_match = _POR_RE.search(joined)
        if por_match:
            raw_por = re.sub(r"\s+", " ", por_match.group(0)).strip()
            price = "P.O.R." if re.fullmatch(r"p\.?\s*o\.?\s*r\.?", raw_por, re.I) else raw_por
    if price:
        price = re.sub(r"(?i)\s*(?:,?\s*(?:plus|excl\.?|excluding|\+)\s+[^0-9]*\b(?:tax(?:es)?|vat)\b.*)$", "", price).strip()
        price = re.sub(r"(?i)\bGBP\s*€", "GBP £", price)
    signed = _label_value(lines, _LABELS["signed"])
    if signed is None:
        if re.search(r"\bunsigned\b", joined, re.I):
            signed = "Unsigned"
        elif re.search(r"\bsigned\b", joined, re.I):
            signed = "Signed"
    medium = _label_value(lines, _LABELS["medium"])
    if not medium:
        filtered = [ln for ln in lines if not _NON_MEDIUM_META_RE.match(ln)]
        medium = _candidate_medium(lines, year, price) or _candidate_medium(filtered, year, price)
    medium = _clean_medium_value(medium)
    return {"medium": medium, "dimensions": dimensions, "year_created": year,
            "price": price, "signed": signed}