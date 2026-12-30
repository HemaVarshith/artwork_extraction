from __future__ import annotations

import re
import uuid
from typing import Any

from ..utils.text_utils import clean_text
from .metadata_normalization_service import extract_metadata
from .page_classification_service import classify_page
from .artwork_block_detection_service import detect_artwork_blocks


# ---------------------------------------------------------------------
# REGULAR EXPRESSIONS AND CONSTANTS
# ---------------------------------------------------------------------

_YEAR = re.compile(
    r"^(?:(?:c\.|ca\.?|circa)\s+)?(?:18|19|20)\d{2}"
    r"(?:s|(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2})))?$",
    re.I,
)

_FIELD = re.compile(
    r"^(artist|title|artwork|work|medium|materials?|technique|support|"
    r"dimensions?|size|year|date|price|signed|signature)\s*[:：-]\s*(.*)$",
    re.I,
)

_BAD_TITLE = re.compile(
    r"\b(?:signed|signature|lower right|lower left|verso|recto|"
    r"installation view|detail|biography|artist statement|"
    r"curriculum vitae|please inquire|price upon request|contact gallery|"
    r"to request a link|click here|view this work)\b",
    re.I,
)

_GENERIC = {
    "artworks",
    "selected works",
    "artist",
    "exhibition",
    "gallery",
    "contents",
    "biography",
    "about the artist",
    "artist information",
    "installation view",
    "checklist",
    "circa",
}

_BIOGRAPHY_MARKERS = re.compile(
    r"\b(?:curriculum vitae|artist statement|biography|lives and works|"
    r"earned (?:an?|her|his)|received (?:an?|her|his)|studied at|"
    r"bfa|mfa|university|college|born in|born \d{4})\b",
    re.I,
)

_MEDIUM_PATTERN = re.compile(
    r"\b(?:oil|acrylic|watercolou?r|ink|bronze|woodcuts?|wood|canvas|linen|"
    r"paper|photograph(?:s|y)?|screenprints?|silkscreens?|lithographs?|"
    r"mixed media|pigment|gouache|charcoal|graphite|pastel|"
    r"tempera|resin|ceramic|earthenware|collage|plastic|silver gelatin|"
    r"fiberglass|japanese paper|chalk|composite|silk|panel|"
    r"prints?|printed|dyeprints?|dyes?|appliquee?|cloth|emulsion|shellac|"
    r"electrolysis|aluminum|aluminium|brass|steel|soapstone|alabaster|"
    r"calcite|plexiglass|pencil|stone|metal|adhesives?|glass|cotton|"
    r"bamboo|glue|photogram|gelatin|porcelain|stoneware|glaze|underglaze|"
    r"engobe|slip|terra\s+sigillata|oxides?|stains?|grog|tezontle|basalt|"
    r"enamel|epoxy|beeswax|thread|textiles?|embroidery|textile|wool|"
    r"copper|plaster|saltwater|linocuts?|monoprints?|etchings?|"
    r"aquatints?|engravings?|hydrophilic|condensation|"
    r"animation|lcd|screen|computer|crystalline|corten|onyx|murano|"
    r"tarpaulin|vinyl|lenox|plexiglas|dayglo|leather|spraypaint)\b",
    re.I,
)

_DIM_NUM = r"\d+(?:[.,]\d+)?(?:(?:\s+|-)\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?"
_DIM_UNIT = r"(?:cm|mm|inches|inch|in\.?|[\"″”]+)"
_DIMENSION_PATTERN = re.compile(
    rf"(?:[LHWD]\s*)?{_DIM_NUM}\s*(?:{_DIM_UNIT})?\s*(?:x|×)\s*(?:[LHWD]\s*)?{_DIM_NUM}"
    rf"(?:\s*(?:{_DIM_UNIT})?\s*(?:x|×)\s*(?:[LHWD]\s*)?{_DIM_NUM})?(?:\s*(?:diameter|diam\.?))?\s*{_DIM_UNIT}|"
    rf"{_DIM_NUM}\s*{_DIM_UNIT}\s*(?:tall|high|wide|long|deep|diameter|diam\.?|height|width|depth|h|w|d)\b|"
    rf"(?:height|width|depth|diameter|diam\.?|∅|ø)\s*[:=]?\s*{_DIM_NUM}\s*{_DIM_UNIT}|"
    r"\b(?:dimensions?\s*(?::|-)?\s*variable|variable\s+dimensions?|"
    r"(?:available\s+in\s+)?various\s+sizes(?:\s+available)?|sizes?\s+available\s+on\s+request)\b",
    re.I,
)

_YEAR_SUFFIX = re.compile(
    r"(?:[,;|]\s*(?:c\.|ca\.?|circa)|[,;|]?)\s*((?:18|19|20)\d{2}"
    r"(?:s|(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2})))?)\s*$",
    re.I,
)

_ARTWORK_CAPTION_RE = re.compile(
    r"^(.+?)\s*(?:[,;|]\s*(?:c\.|ca\.?|circa)|[,;|])\s*((?:18|19|20)\d{2}"
    r"(?:s|(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2})))?)\s*$",
    re.I,
)

_ARTIST_LIFE_PAREN_RE = re.compile(
    r"\(\s*(?:(?:b\.?|born)\s*(?:17|18|19|20)\d{2}|(?:17|18|19|20)\d{2}\s*(?:[,–—-]|\s+[–—-]))[^()]{0,120}\)\s*$",
    re.I,
)

_ARTIST_LIFE_LINE_RE = re.compile(
    r"^(?:\(\s*(?:(?:b\.?|born|d\.?|died)\b)?[^)]*(?:17|18|19|20)\d{2}[^)]*\)|"
    r"(?:b\.?|born|d\.?|died)\s*(?:17|18|19|20)\d{2}\b.*|"
    r"born\s+[A-Z][^.;\n]{1,50}(?:;\s*based\s+in\s+[^\n]+)?|"
    r"lives\s+and\s+works\s+in\s+[^\n]+)$",
    re.I,
)


def _strip_artist_life_dates(value: str | None) -> str:
    """Strip trailing biographical date/location parentheticals from artist names."""
    return _ARTIST_LIFE_PAREN_RE.sub("", (value or "")).strip(" .,:;|–—-")


# ---------------------------------------------------------------------
# TEXT NORMALIZATION
# ---------------------------------------------------------------------

def _clean_lines(text: str) -> list[str]:
    """Normalize extracted PDF text into clean individual lines."""
    result = []

    for line in clean_text(text or "").splitlines():
        line = re.sub(r"\s+", " ", line)
        line = line.strip(" •|")

        if line:
            result.append(line)

    return result


def _normalize_text(value: str | None) -> str:
    """Normalize text for comparisons and duplicate detection."""
    return re.sub(
        r"[\W_]+",
        "",
        (value or "").casefold(),
    )


def _strip_artist_prefix(value: str | None, artist: str | None = None) -> str:
    """Remove a detected artist heading (and optional life dates) from the beginning of a title."""
    value = (value or "").strip(" .,:;|–—-")

    if not value or not artist:
        return value

    prefix = re.match(
        rf"^{re.escape(artist)}(?:\s*\([^)]*(?:17|18|19|20)\d{{2}}[^)]*\))?\s*[.,:;-]?\s+(.+)$",
        value,
        re.I,
    )

    if prefix:
        return prefix.group(1).strip(" .,:;|–—-")

    return value


# ---------------------------------------------------------------------
# TITLE VALIDATION
# ---------------------------------------------------------------------

def _valid_title(value: str | None, artist: str | None = None) -> bool:
    """Check whether a candidate is suitable as an artwork title."""
    if not value:
        return False

    value = value.strip(" .,:;|–—-")

    if not value:
        return False

    if value.casefold() in _GENERIC:
        return False

    if artist and value.casefold() == artist.casefold():
        return False

    if len(value) > 300 or len(value.split()) > 50:
        return False

    if _BAD_TITLE.search(value):
        return False

    if _FIELD.match(value):
        return False

    if re.search(
        r"(?:(?:US|USD|CA|AU|HK|NZ|SG)\s*)?[$€£¥]\s*\d|\b(?:USD|EUR|GBP|INR|CAD|AUD|CHF)\s+\d|\b(?:cm|mm|inches|inch)\b|"
        r"\d\s*[x×]\s*\d",
        value,
        re.I,
    ):
        return False

    if re.fullmatch(r"\(?[A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*\)?", value):
        return False

    if re.fullmatch(r"[\W_]+", value):
        return False

    if re.fullmatch(
        r"(?:sold|available|reserved|on\s+reserve|unavailable|inquire|p\.?\s*o\.?\s*r\.?)",
        value,
        re.I,
    ):
        return False

    return True


# ---------------------------------------------------------------------
# BIOGRAPHY AND PROSE DETECTION
# ---------------------------------------------------------------------

def _is_biography_or_prose(lines: list[str]) -> bool:
    """Identify biography pages and long descriptive text."""
    text = "\n".join(lines)

    if _BIOGRAPHY_MARKERS.search(text):
        return True

    if len(lines) <= 4 and (
        _DIMENSION_PATTERN.search(text)
        and re.search(r"(?:[$€£¥]\s*\d|\b(?:edition(?:\s+of)?|unique)\b)", text, re.I)
    ):
        return False

    long_lines = [
        line for line in lines
        if len(line.split()) >= 16
    ]

    return len(long_lines) >= 2


# ---------------------------------------------------------------------
# STANDARD CATALOGUE CAPTION DETECTION
# ---------------------------------------------------------------------

_WRAPPED_HEAD_TRAILING_RE = re.compile(
    r"(?:/|\b(?:e|and|or|of|the|for|from|with|in|on|at|to|de|da|do|dos|das|del|la|le))$",
    re.I,
)


def _looks_like_wrapped_title_head(
    first_line: str,
    following_lines: list[str] | None = None,
) -> bool:
    """Detect when an opening line is the start of a wrapped title rather than an artist."""
    head = (first_line or "").strip()
    if not head:
        return False
    if head.count("[") > head.count("]") or head.count("(") > head.count(")"):
        return True
    if _WRAPPED_HEAD_TRAILING_RE.search(head):
        return True
    next_line = next((line.strip() for line in (following_lines or []) if line and line.strip()), "")
    if next_line:
        if (
            (next_line.count("]") > next_line.count("[") or next_line.count(")") > next_line.count("("))
            and not head.isupper()
            and (next_line[0].islower() or next_line.startswith(("]", ")")))
        ):
            return True
        if head[0].islower() and next_line[0].islower():
            return True
    return False


def _extract_inline_comma_caption(
    lines: list[str],
    artist: str | None = None,
) -> dict[str, str]:
    """Fallback parser for wrapped comma-separated single-caption entries.

    Extracts title, year, and medium structurally from delimiters rather than a
    static medium word list:
        <Title>, <Year>, <Medium>, <Dimensions / Duration / Edition / Code / Price>
    """
    active = [
        re.sub(r"\s+", " ", line).strip()
        for line in lines
        if line
        and line.strip()
        and not _BAD_TITLE.search(line)
        and not (artist and _normalize_text(_strip_artist_life_dates(line)) == _normalize_text(artist))
    ]
    if not active or _is_biography_or_prose(active):
        return {}

    joined = re.sub(r"\s+", " ", " ".join(active)).strip()
    if not joined:
        return {}

    sep_re = re.compile(
        r"^\s*,\s*((?:c\.?\s*|ca\.?\s*|circa\s+)?(?:18|19|20)\d{2}"
        r"(?:s|(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2})))?)\s*,\s*(.+)$",
        re.I,
    )
    meta_marker_re = re.compile(
        r"(?:"
        r"[$€£¥]\s*\d|"
        r"(?:US|USD|CA|AU|HK|NZ|SG)\s*[$€£¥]\s*\d|"
        r"\b(?:edition(?:\s+of)?|unique|a\.?p\.?)\b|"
        r"\b\d+\s*(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\b|"
        r"\b[A-Z]{2,}[-_ ]?\d+\b"
        r")",
        re.I,
    )
    stop_seg_re = re.compile(
        r"^(?:"
        r"\d+(?:[.,]\d+)?(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]\s*\d|"
        r"\d+(?::\d+)+\b|"
        r"\d+\s*(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\b|"
        r"(?:edition(?:\s+of)?\b|ed\.?\s*\d|unique\b|\d+\s*(?:\+\s*\d+\s*a\.?p\.?|/\s*\d+)\b|a\.?p\.?\b)|"
        r"(?:#?[A-Z]{2,}[-_ ]?\d+|#\d+)\b|"
        r"(?:(?:US|USD|CA|AU|HK|NZ|SG)\s*)?[$€£¥]\s*\d|"
        r"(?:price|p\.?\s*o\.?\s*r\.?|sold|not\s+for\s+sale|"
        r"signed|unsigned|initialed|dated|stamped|numbered|to\s+request|click\s+here)\b"
        r")",
        re.I,
    )

    def _split_top_level_commas(value: str) -> list[str]:
        parts: list[str] = []
        seg_start = 0
        seg_depth = 0
        for pos, rch in enumerate(value):
            if rch in "([":
                seg_depth += 1
            elif rch in ")]" and seg_depth > 0:
                seg_depth -= 1
            elif rch == "," and seg_depth == 0:
                parts.append(value[seg_start:pos].strip())
                seg_start = pos + 1
        parts.append(value[seg_start:].strip())
        return parts

    leading_edition_or_code_re = re.compile(
        r"^(?:edition(?:\s+of)?\b|ed\.?\s*\d|unique\b|"
        r"\d+\s*(?:\+\s*\d+\s*a\.?p\.?|/\s*\d+)\b|a\.?p\.?\b|"
        r"#?[A-Z]{2,}[-_ ]?\d+\b)",
        re.I,
    )

    def _collect_medium(segs: list[str], allow_leading_skip: bool) -> str:
        medium_parts: list[str] = []
        for seg in segs:
            if not seg:
                continue
            if allow_leading_skip and not medium_parts and leading_edition_or_code_re.match(seg):
                continue
            if _DIMENSION_PATTERN.search(seg) or stop_seg_re.match(seg):
                break
            medium_parts.append(seg)
        return re.sub(r"\s+", " ", ", ".join(medium_parts)).strip(" ,;|–—-")

    depth = 0
    for idx, ch in enumerate(joined):
        if ch in "([":
            depth += 1
        elif ch in ")]" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            match = sep_re.match(joined[idx:])
            if not match:
                continue
            raw_title = joined[:idx].strip(" ,;|–—-")
            year = re.sub(r"\s+", " ", match.group(1)).strip()
            remainder = match.group(2).strip()
            if len(raw_title) > 250 or len(raw_title.split()) > 40:
                continue
            if re.search(r"\.\s+[A-Z][a-z]{3,}", raw_title):
                continue

            has_dim_or_meta = bool(
                _DIMENSION_PATTERN.search(remainder) or meta_marker_re.search(remainder)
            )
            is_compact_medium_only = bool(
                not has_dim_or_meta
                and len(active) <= 2
                and len(remainder) <= 120
                and len(remainder.split()) <= 16
                and not re.search(r"[.!?]\s+[A-Z]", remainder)
                and _MEDIUM_PATTERN.search(remainder)
            )
            if not (has_dim_or_meta or is_compact_medium_only):
                continue

            title = _strip_artist_prefix(raw_title, artist)
            if not _valid_title(title, artist):
                continue

            medium = _collect_medium(
                _split_top_level_commas(remainder),
                allow_leading_skip=True,
            )
            if is_compact_medium_only and not (medium and _MEDIUM_PATTERN.search(medium)):
                continue

            result: dict[str, Any] = {"title": title, "year": year}
            if medium:
                result["medium"] = medium
            if is_compact_medium_only:
                result["_year_medium_only"] = True
            return result

    # Fallback for year-less inline captions: "<Title>, <Medium>, <Dimension / Price / Edition>"
    top_segments = _split_top_level_commas(joined)
    if len(top_segments) >= 3:
        raw_title = top_segments[0].strip(" ,;|–—-")
        tail_segments = top_segments[1:]
        if (
            raw_title
            and len(raw_title) <= 250
            and len(raw_title.split()) <= 40
            and not re.search(r"\.\s+[A-Z][a-z]{3,}", raw_title)
            and any(_DIMENSION_PATTERN.search(s) or meta_marker_re.search(s) for s in tail_segments)
        ):
            title = _strip_artist_prefix(raw_title, artist)
            if _valid_title(title, artist):
                medium = _collect_medium(tail_segments, allow_leading_skip=False)
                if medium and _MEDIUM_PATTERN.search(medium):
                    return {"title": title, "medium": medium}

    return {}


def _extract_standard_catalogue_caption(
    lines: list[str],
) -> dict[str, str]:
    """
    Extract artist, title, year and medium from a structured catalogue caption.

    Expected general structure:

        Artist Name
        Artwork title
        2025
        Oil and pigment on linen
        100 x 120 cm

    This function does not depend on particular artist names.
    """
    cleaned = [
        re.sub(r"\s+", " ", str(line)).strip()
        for line in lines
        if str(line).strip()
    ]

    if len(cleaned) < 4:
        return {}

    artist = _strip_artist_life_dates(cleaned[0])

    if _looks_like_wrapped_title_head(cleaned[0], cleaned[1:]):
        return {}

    if (
        not artist
        or len(artist.split()) > 10
        or len(artist) > 120
        or re.search(r"\d", artist)
        or _FIELD.match(artist)
        or _MEDIUM_PATTERN.search(artist)
        or re.search(
            r"\b(?:page|booth|presenting|contents|exhibition)\b",
            artist,
            re.I,
        )
    ):
        return {}

    medium_index = next(
        (
            index
            for index, value in enumerate(cleaned[1:], 1)
            if _MEDIUM_PATTERN.search(value)
        ),
        None,
    )

    dimension_index = next(
        (
            index
            for index, value in enumerate(cleaned[1:], 1)
            if _DIMENSION_PATTERN.search(value)
        ),
        None,
    )

    if medium_index is None or dimension_index is None:
        return {}

    year_index = next(
        (
            index
            for index, value in enumerate(cleaned[1:dimension_index], 1)
            if not re.match(r"^(?:b\.?|born)\s*(?:18|19|20)\d{2}\b", value, re.I)
            and _YEAR_SUFFIX.search(value)
        ),
        None,
    )
    if (
        (dimension_index <= medium_index or (year_index is not None and medium_index < year_index))
        and year_index is not None
    ):
        post_year_medium = next(
            (
                index
                for index, value in enumerate(cleaned[year_index + 1:dimension_index], year_index + 1)
                if _MEDIUM_PATTERN.search(value)
            ),
            None,
        )
        if post_year_medium is not None:
            medium_index = post_year_medium

    if dimension_index <= medium_index:
        return {}

    title_lines = cleaned[1:medium_index]

    if not title_lines or _is_biography_or_prose(title_lines):
        return {}

    if any(
        re.match(r"^[—–]\s*\S+", line.strip())
        or (len(line.split()) >= 4 and re.search(r"[a-z]{2,}[.!?]\s*$", line.strip()))
        for line in title_lines
    ):
        return {}

    title_parts = []
    year = None
    last_year_pos = max(
        (
            pos
            for pos, value in enumerate(title_lines)
            if not re.match(r"^(?:b\.?|born)\s*(?:18|19|20)\d{2}\b", value, re.I)
            and _YEAR_SUFFIX.search(value)
        ),
        default=None,
    )

    for pos, value in enumerate(title_lines):
        if _ARTIST_LIFE_LINE_RE.match(value.strip()):
            continue

        match = _YEAR_SUFFIX.search(value) if pos == last_year_pos else None

        if match:
            year = match.group(1).strip()
            if _YEAR.fullmatch(value.strip("()")):
                value = ""
            else:
                value = value[:match.start()].strip(" ,;|–—-")

        if value:
            title_parts.append(value)

        # Stop once the title/year line ends so subsequent lines cannot leak into title.
        if match and title_parts:
            break

    if not year:
        return {}

    title = re.sub(
        r"\s+",
        " ",
        " ".join(title_parts),
    ).strip(" ,;|–—-")

    title = _strip_artist_prefix(title, artist)

    if not _valid_title(title, artist):
        return {}

    medium_parts = []
    medium_stop = re.compile(
        r"^(?:signed|unsigned|initialed|numbered|dated(?:\s+and\s+signed)?|stamped|"
        r"incised|inscribed|the\s+work\s+bears|bears\s+(?:a|an|the)|"
        r"foundation\s+stamped|embroidered|edition(?:\s+of|\s*:)?\b|series\s+of\b|"
        r"unique\s+(?:piece|work)$|provenance\b|exhibited\b|literature\b|certificate\b|"
        r"variable\s+edition\b|from\s+a\s+series\b|published\s+by\b|"
        r"produced\s+by\b|ref\s*:|please\s+inquire\b|p\.?\s*o\.?\s*r\.?$)|"
        r"^[$€£¥]\s*\d|^(?:US|USD|CA|AU|HK|NZ|SG)\s*[$€£¥]\s*\d",
        re.I,
    )

    for offset, value in enumerate(cleaned[medium_index:dimension_index]):
        pos = medium_index + offset
        if _DIMENSION_PATTERN.search(value):
            break

        if (
            re.search(r"(?:18|19|20)\d{2}", value)
            and not _MEDIUM_PATTERN.search(value)
        ):
            has_more_medium = (
                medium_parts
                and pos + 1 < dimension_index
                and not medium_stop.match(cleaned[pos + 1].strip())
                and not _YEAR.fullmatch(value.strip("()"))
            )
            if not has_more_medium:
                break

        if medium_parts and medium_stop.match(value.strip()):
            break

        medium_parts.append(value)

    medium = re.sub(
        r"\s+",
        " ",
        " ".join(medium_parts),
    ).strip()

    if not medium or not _MEDIUM_PATTERN.search(medium):
        return {}

    return {
        "artist": artist,
        "title": title,
        "year": year,
        "medium": medium,
    }


# ---------------------------------------------------------------------
# ARTIST DETECTION
# ---------------------------------------------------------------------

def _is_artist_candidate(value: str) -> bool:
    """Validate a possible artist name without using a fixed artist list."""
    raw_value = value.strip()
    value = value.strip(" .,:;|–—-")

    if not value:
        return False

    if re.match(r"^[·•—–]\s*", raw_value) or re.fullmatch(
        r"(?:sold|on\s+hold|hold|reserved|unavailable)", value, re.I
    ):
        return False

    words = value.split()
    if len(value) > 120 or len(words) > 10:
        return False

    if len(words) >= 3 and words[0][0].islower():
        return False

    if len(words) >= 4 and re.search(r"[.!?]\s*$", raw_value):
        return False

    if value.casefold() in _GENERIC or value.casefold() in {"untitled", "no title", "circa", "c.", "ca."} or _BAD_TITLE.search(value):
        return False

    if _FIELD.match(value):
        return False

    if _MEDIUM_PATTERN.search(value):
        return False

    if _DIMENSION_PATTERN.search(value):
        return False

    if (
        _ARTWORK_CAPTION_RE.match(value)
        or _YEAR_SUFFIX.search(value)
        or re.search(r"[,;|]\s*n\.?d\.?\s*$", value, re.I)
    ):
        return False

    if re.search(r"@|https?://|www\.|\|", value, re.I):
        return False

    if re.search(r"\d", value):
        return False

    if re.search(
        r"\b(?:born\s+(?:18|19|20)\d{2}|"
        r"b\.\s*(?:18|19|20)\d{2})\b",
        value,
        re.I,
    ):
        return False

    if re.fullmatch(r"[\d\s.,:/()\-]+", value):
        return False

    if re.search(
        r"\b(?:page|booth|presenting|contents|exhibition|gallery|checklist|group\s+exhibition|solo\s+exhibition)\b",
        value,
        re.I,
    ):
        return False

    if value.count("[") > value.count("]") or value.endswith("/"):
        return False

    return bool(
        re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]", value)
    )


def _extract_artist(lines: list[str], labelled: dict) -> str | None:
    """Detect artist names from common catalogue caption layouts."""
    artist = labelled.get("artist")

    if artist:
        return artist.strip()

    # Layout: Artist, Artwork title, Year
    for index, line in enumerate(lines):
        preceding_non_page = [
            value for value in lines[:index]
            if value.strip() and not re.match(r"^Page\b", value, re.I)
        ]
        if preceding_non_page:
            continue

        match = re.match(
            r"^(.+?),\s*(.+?),\s*((?:18|19|20)\d{2}"
            r"(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2}))?)\s*$",
            line,
        )

        if not match:
            continue

        possible_artist = match.group(1).strip()
        possible_title = match.group(2).strip()

        if (
            not re.match(r"^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}$", possible_title, re.I)
            and _is_artist_candidate(possible_artist)
            and _valid_title(possible_title, possible_artist)
        ):
            return possible_artist

    # Layout: Artist heading followed by title and year.
    for index, line in enumerate(lines):
        caption = _ARTWORK_CAPTION_RE.match(line)

        if not caption:
            continue

        preceding = [
            value
            for value in lines[max(0, index - 4):index]
            if value
            and not re.match(r"^Page\b", value, re.I)
            and not _ARTIST_LIFE_LINE_RE.match(value.strip())
        ]

        if preceding:
            life_dated = [
                item for item in reversed(preceding)
                if _strip_artist_life_dates(item) != item.strip()
            ]
            ordered = life_dated + (
                [preceding[0], preceding[-1]] if len(preceding) >= 2 else [preceding[-1]]
            )
            for possible_artist in ordered:
                if _looks_like_wrapped_title_head(possible_artist, lines[index:index + 2]):
                    continue
                possible_artist = _strip_artist_life_dates(possible_artist) or possible_artist.strip()
                if _is_artist_candidate(possible_artist):
                    return possible_artist

    # Layout: Artist heading repeated before the title.
    normalized = [
        _normalize_text(line)
        for line in lines
    ]

    for index in range(1, min(len(lines) - 1, 3)):
        candidate = lines[index].strip()

        if re.match(r'^["\'“‘]', candidate) or not _is_artist_candidate(candidate):
            continue

        if normalized.count(_normalize_text(candidate)) >= 2:
            return candidate

    # Layout: ARTIST NAME followed by title and metadata.
    if len(lines) >= 3:
        first = lines[0].strip()

        if (
            first.isupper()
            and _is_artist_candidate(first)
            and any(
                _YEAR.fullmatch(line.strip("()"))
                for line in lines[1:]
            )
            and any(
                _MEDIUM_PATTERN.search(line)
                for line in lines[1:]
            )
        ):
            return first

    # Layout: Artist. Artwork title
    if lines:
        match = re.match(
            r"^(.+?)\.\s+(.+)$",
            lines[0],
        )

        if match:
            possible_artist = match.group(1).strip()

            if (
                len(possible_artist) >= 3
                and possible_artist.count("(") == possible_artist.count(")")
                and not re.fullmatch(
                    r"(?:mr|mrs|ms|dr|st|no|fig|vol|ctlg|b|ca)",
                    possible_artist,
                    re.I,
                )
                and _is_artist_candidate(possible_artist)
            ):
                return possible_artist

    # Conservative first-line fallback.
    if len(lines) >= 3:
        if _looks_like_wrapped_title_head(lines[0], lines[1:]):
            return None
        second_line = lines[1].strip()
        if (
            _YEAR.fullmatch(second_line.strip("()"))
            or _DIMENSION_PATTERN.search(second_line)
            or _MEDIUM_PATTERN.search(second_line)
            or _FIELD.match(second_line)
        ):
            return None
        first = _strip_artist_life_dates(lines[0]) or lines[0].strip()

        if _is_artist_candidate(first):
            if (
                any(_MEDIUM_PATTERN.search(line) for line in lines[1:])
                or any(_DIMENSION_PATTERN.search(line) for line in lines[1:])
            ):
                return first

    return None


def _extract_page_artist(
    page: dict[str, Any],
    region_text: str,
    region_bbox: list[float] | tuple[float, ...] | None = None,
) -> str | None:
    """Recover a top-of-page or left-margin artist heading when the caption block excludes it."""
    blocks = page.get("blocks") or []
    width = float(page.get("width") or 0)
    height = float(page.get("height") or 0)

    if not blocks or width <= 0 or height <= 0:
        return None

    region_normalized = _normalize_text(region_text)
    has_box = bool(region_bbox and len(region_bbox) >= 4)
    rx0 = float(region_bbox[0]) if has_box else 0.0
    ry0 = float(region_bbox[1]) if has_box else 0.0
    ry1 = float(region_bbox[3]) if has_box else 0.0

    raw_items: list[tuple[float, float, float, float, str]] = []

    for block in blocks:
        if not isinstance(block, dict):
            continue
        nested_lines = block.get("lines") or []
        if nested_lines:
            for nested in nested_lines:
                if not isinstance(nested, dict):
                    continue
                bbox = nested.get("bbox")
                if not bbox or len(bbox) < 4:
                    continue
                x0, y0, x1, y1 = map(float, bbox[:4])
                in_top_left = x0 <= width * 0.45 and y0 <= height * 0.25
                in_left_margin = (
                    has_box
                    and x0 <= width * 0.35
                    and x1 <= rx0 - 15.0
                    and y1 >= ry0 - 40.0
                    and y0 <= ry1 + 40.0
                )
                if not (in_top_left or in_left_margin):
                    continue
                text = " ".join(
                    str(span.get("text") or "")
                    for span in (nested.get("spans") or [])
                    if isinstance(span, dict)
                )
                text = re.sub(r"\s+", " ", text).strip(" •|")
                if text and not _ARTIST_LIFE_LINE_RE.match(text):
                    raw_items.append((y0, x0, x1, y1, text))
        else:
            bbox = block.get("bbox")
            text = re.sub(r"\s+", " ", str(block.get("text") or "")).strip(" •|")
            if not bbox or len(bbox) < 4 or not text:
                continue
            x0, y0, x1, y1 = map(float, bbox[:4])
            in_top_left = x0 <= width * 0.45 and y0 <= height * 0.25
            in_left_margin = (
                has_box
                and x0 <= width * 0.35
                and x1 <= rx0 - 15.0
                and y1 >= ry0 - 40.0
                and y0 <= ry1 + 40.0
            )
            if (in_top_left or in_left_margin) and not _ARTIST_LIFE_LINE_RE.match(text):
                raw_items.append((y0, x0, x1, y1, text))

    if not raw_items:
        return None

    raw_items.sort(key=lambda item: (item[0], item[1]))

    # Group stacked multi-line artist names in the same left column (e.g. "PABLO\nPICASSO").
    grouped: list[tuple[float, float, str]] = []
    idx = 0
    while idx < len(raw_items):
        y0, x0, x1, y1, text = raw_items[idx]
        if not _is_artist_candidate(text):
            idx += 1
            continue
        parts = [text]
        cur_x0, cur_y1 = x0, y1
        while idx + 1 < len(raw_items) and len(parts) < 3:
            ny0, nx0, nx1, ny1, ntext = raw_items[idx + 1]
            same_col = abs(nx0 - cur_x0) <= 30.0 and -8.0 <= (ny0 - cur_y1) <= 25.0
            both_upper = parts[-1].isupper() and ntext.isupper()
            in_left_col = has_box and nx1 <= rx0 - 15.0
            if same_col and (both_upper or in_left_col) and _is_artist_candidate(ntext):
                parts.append(ntext)
                cur_y1 = ny1
                idx += 1
            else:
                break
        region_lines_norm = {_normalize_text(ln) for ln in region_text.splitlines() if ln.strip()}
        combined = re.sub(r"\s+", " ", " ".join(parts)).strip()
        if (
            combined
            and _normalize_text(combined) not in region_lines_norm
            and _is_artist_candidate(combined)
        ):
            grouped.append((y0, x0, combined))
        idx += 1

    if not grouped:
        return None

    grouped.sort(key=lambda item: (item[0], item[1]))
    return grouped[0][2]


# ---------------------------------------------------------------------
# ARTWORK TITLE EXTRACTION
# ---------------------------------------------------------------------

def _extract_title(
    lines: list[str],
    artist: str | None = None,
) -> str | None:
    """Extract complete artwork titles, including wrapped PDF titles."""
    cleaned = [
        re.sub(r"\s+", " ", line).strip()
        for line in lines
        if line.strip()
        and not _ARTIST_LIFE_LINE_RE.match(line.strip())
    ]

    if not cleaned:
        return None

    if _is_biography_or_prose(cleaned):
        return None

    def normalize_candidate(value: str) -> str:
        return _strip_artist_prefix(
            value.strip(" .,:;|–—-"),
            artist,
        )

    # 1. Explicitly labelled title.
    for line in cleaned:
        match = _FIELD.match(line)

        if match and match.group(1).casefold() in {
            "title",
            "artwork",
            "work",
        }:
            candidate = normalize_candidate(match.group(2))

            if _valid_title(candidate, artist):
                return candidate

    metadata_start = re.compile(
        r"^(?:"
        r"oil\b|acrylic\b|watercolou?r\b|ink\b|bronze\b|wood\b|"
        r"canvas\b|linen\b|paper\b|photograph\b|screenprint\b|"
        r"silkscreen\b|lithograph\b|mixed media\b|pigment\b|"
        r"gouache\b|tempera\b|pastel\b|charcoal\b|graphite\b|"
        r"resin\b|ceramic\b|collage\b|"
        r"\d+(?:[.,]\d+)?\s*[x×]\s*\d+|"
        r"(?:medium|materials?|dimensions?|size|price|year|date|"
        r"signed|signature)\s*[:：-]"
        r")",
        re.I,
    )

    # 2. Multi-line title followed by a standalone year.
    for index, line in enumerate(cleaned):
        if not _YEAR.fullmatch(line.strip("()")):
            continue

        parts = []

        for previous in reversed(cleaned[max(0, index - 6):index]):
            if (
                _FIELD.match(previous)
                or _BAD_TITLE.search(previous)
                or metadata_start.match(previous)
                or _MEDIUM_PATTERN.search(previous)
                or _YEAR.fullmatch(previous.strip("()"))
                or re.match(r"^[—–]\s*\S+", previous)
                or _strip_artist_life_dates(previous) != previous.strip()
                or (len(previous.split()) >= 4 and bool(re.search(r"[a-z]{2,}[.!?]\s*$", previous.strip())))
                or (artist and previous.casefold() == artist.casefold())
            ):
                break

            candidate = normalize_candidate(previous)

            if not _valid_title(candidate, artist):
                break

            parts.insert(0, previous)

        if parts:
            candidate = normalize_candidate(" ".join(parts))

            if _valid_title(candidate, artist):
                return candidate

    # 3. Title and year on the same line, with wrapped title lines.
    for index, line in enumerate(cleaned):
        if re.match(r"^(?:(?:US|USD|CA|AU|HK|NZ|SG|GBP|EUR|CHF)\s*)?(?:[$€£¥]\s*\d|(?:USD|EUR|GBP|INR|CAD|AUD|CHF)\s+\d)", line.strip(), re.I):
            continue
        match = _YEAR_SUFFIX.search(line)

        if not match:
            continue

        parts = []

        for previous in reversed(cleaned[max(0, index - 5):index]):
            has_open_paren = "(" in " ".join(parts + [line]) and ")" not in " ".join(parts)
            if (
                _FIELD.match(previous)
                or _BAD_TITLE.search(previous)
                or metadata_start.match(previous)
                or (_MEDIUM_PATTERN.search(previous) and not has_open_paren)
                or re.match(r"^[—–]\s*\S+", previous)
                or _strip_artist_life_dates(previous) != previous.strip()
                or (len(previous.split()) >= 4 and bool(re.search(r"[a-z]{2,}[.!?]\s*$", previous.strip())))
                or (artist and previous.casefold() == artist.casefold())
            ):
                break

            if not _valid_title(
                normalize_candidate(previous),
                artist,
            ):
                break

            parts.insert(0, previous)

        current_title = line[:match.start()].strip(" ,;|–—-")
        current_title = re.sub(r"^(?:c\.|ca\.?|circa)$", "", current_title, flags=re.I).strip()

        if current_title:
            parts.append(current_title)

        candidate = normalize_candidate(" ".join(parts))

        if _valid_title(candidate, artist):
            return candidate

    # 4. Explicit title/year on one line.
    for line in cleaned:
        match = _ARTWORK_CAPTION_RE.match(line)

        if match:
            candidate = normalize_candidate(match.group(1))

            if _valid_title(candidate, artist):
                return candidate

    # 5. Title followed by n.d.
    for line in cleaned:
        match = re.match(
            r"^(.+?)\s*[,;|]\s*n\.?d\.?\s*$",
            line,
            re.I,
        )

        if match:
            candidate = normalize_candidate(match.group(1))

            if _valid_title(candidate, artist):
                return candidate

    # 6. Conservative fallback for a standalone year.
    for index, line in enumerate(cleaned):
        if not _YEAR.fullmatch(line.strip("()")):
            continue

        for previous in reversed(cleaned[max(0, index - 4):index]):
            if (
                _FIELD.match(previous)
                or _BAD_TITLE.search(previous)
                or metadata_start.match(previous)
                or _MEDIUM_PATTERN.search(previous)
            ):
                break

            candidate = normalize_candidate(previous)

            if _valid_title(candidate, artist):
                return candidate

            break

    # 7. Small blocks without a year.
    if len(cleaned) <= 4:
        candidates = []

        for line in cleaned:
            if (
                _FIELD.match(line)
                or _BAD_TITLE.search(line)
                or metadata_start.match(line)
                or (artist and line.casefold() == artist.casefold())
            ):
                continue

            candidate = normalize_candidate(line)

            if _valid_title(candidate, artist):
                candidates.append(candidate)

        if len(candidates) == 1:
            return candidates[0]

    return None


# ---------------------------------------------------------------------
# MERGED CATALOGUE CAPTION SPLITTING
# ---------------------------------------------------------------------

def _strip_template_placeholder_block(lines: list[str]) -> list[str]:
    """Drop hidden template placeholder captions when real artwork lines follow."""
    start_idx = next(
        (i for i, line in enumerate(lines) if re.fullmatch(r"artist\s+full\s+name", line.strip(), re.I)),
        None,
    )
    if start_idx is None:
        return lines

    if not any(
        re.match(r"^artwork\s+title(?:\s*[,;|]\s*(?:18|19|20)\d{2})?$", line.strip(), re.I)
        for line in lines[start_idx + 1:start_idx + 4]
    ):
        return lines

    inquire_idx = next(
        (
            i for i, line in enumerate(lines[start_idx + 1:], start_idx + 1)
            if re.fullmatch(r"please\s+inquire", line.strip(), re.I)
        ),
        None,
    )
    if inquire_idx is not None and inquire_idx + 1 < len(lines):
        return lines[:start_idx] + lines[inquire_idx + 1:]

    for i in range(start_idx + 2, len(lines) - 1):
        candidate = lines[i].strip()
        next_line = lines[i + 1].strip()
        if _is_artist_candidate(candidate) and _ARTWORK_CAPTION_RE.match(next_line):
            return lines[:start_idx] + lines[i:]

    return lines


def _split_catalogue_caption_regions(
    region_text: str,
) -> list[str]:
    """Split multiple merged artwork captions into separate regions."""
    lines = _strip_template_placeholder_block(_clean_lines(region_text))
    anchors = []

    for index, line in enumerate(lines):
        if not _ARTWORK_CAPTION_RE.match(line):
            continue

        following = "\n".join(
            lines[index + 1:index + 8]
        )

        if (
            _MEDIUM_PATTERN.search(following)
            or _DIMENSION_PATTERN.search(following)
        ):
            anchors.append(index)

    if len(anchors) < 2:
        return []

    regions = []

    for position, anchor in enumerate(anchors):
        start = max(0, anchor - 1)

        end = (
            anchors[position + 1]
            if position + 1 < len(anchors)
            else len(lines)
        )

        chunk = lines[start:end]

        if chunk:
            regions.append("\n".join(chunk))

    return regions


# ---------------------------------------------------------------------
# ARTWORK REGION PARSING
# ---------------------------------------------------------------------

def _extract_dimensions_first_caption(lines: list[str]) -> dict[str, Any]:
    """Fallback parser for checklist layouts where dimensions precede medium and year:

        [Artist Heading]
        Title
        Dimensions
        Medium
        [Edition / Notes]
        Year
        Price
    """
    cleaned = [
        re.sub(r"\s+", " ", str(line)).strip()
        for line in lines
        if str(line).strip()
    ]
    if len(cleaned) < 3:
        return {}

    dim_index = next(
        (i for i, val in enumerate(cleaned) if _DIMENSION_PATTERN.search(val)),
        None,
    )
    if dim_index is None or dim_index < 1:
        return {}

    header_lines = [
        val for val in cleaned[:dim_index]
        if not _ARTIST_LIFE_LINE_RE.match(val)
    ]
    if not header_lines:
        return {}

    if any(
        _ARTWORK_CAPTION_RE.match(val)
        or _YEAR.fullmatch(val.strip("()"))
        or _MEDIUM_PATTERN.search(val)
        or _FIELD.match(val)
        for val in header_lines
    ):
        return {}

    tail_lines = cleaned[dim_index + 1:]
    has_post_dim_year_or_price = any(
        _YEAR.fullmatch(val.strip("()"))
        or re.search(r"^(?:(?:US|USD|CA|AU|HK|NZ|SG|GBP|EUR|CHF)\s*)?[$€£¥]\s*\d", val, re.I)
        for val in tail_lines
    )
    if not has_post_dim_year_or_price:
        return {}

    artist: str | None = None
    title_lines = header_lines
    if len(header_lines) >= 2:
        first_candidate = _strip_artist_life_dates(header_lines[0]) or header_lines[0].strip()
        second_line = header_lines[1].strip()
        is_upper_artist = first_candidate.isupper() and bool(re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,}", first_candidate))
        is_titlecase_artist = (
            not _looks_like_wrapped_title_head(header_lines[0], header_lines[1:])
            and len(first_candidate.split()) <= 4
            and not second_line[:1].islower()
            and not re.search(r"[,:;–—-]$", first_candidate)
            and not re.search(r"[()]", first_candidate)
        )
        if _is_artist_candidate(first_candidate) and (is_upper_artist or is_titlecase_artist):
            artist = first_candidate
            title_lines = header_lines[1:]

    title = re.sub(r"\s+", " ", " ".join(title_lines)).strip(" .,:;|–—-")
    if artist:
        title = _strip_artist_prefix(title, artist)
    if not _valid_title(title, artist):
        return {}

    year = next(
        (val.strip("()") for val in tail_lines if _YEAR.fullmatch(val.strip("()"))),
        None,
    )

    return {
        "matched": True,
        "artist": artist,
        "title": title,
        "year": year,
    }


def _parse_region(
    region_text: str,
    page: dict[str, Any],
    classification: dict[str, Any],
    region_bbox: list[float] | tuple[float, ...] | None = None,
) -> dict[str, Any] | None:
    """Parse one detected artwork text region into a structured record."""
    lines = _strip_template_placeholder_block(_clean_lines(region_text))

    if not lines:
        return None

    # Extract explicitly labelled metadata.
    labelled = {}

    for index, line in enumerate(lines):
        match = _FIELD.match(line)

        if not match:
            continue

        key = match.group(1).casefold()
        value = match.group(2).strip()

        if (
            not value
            and index + 1 < len(lines)
            and not _FIELD.match(lines[index + 1])
        ):
            value = lines[index + 1]

        if value:
            labelled[key] = value

    # Structured caption extraction.
    catalogue_fields = _extract_standard_catalogue_caption(lines)

    # Fallback for inline comma-separated captions when standard line-end
    # year markers are absent.
    has_line_year_anchor = any(
        _YEAR.fullmatch(line.strip("()")) or _YEAR_SUFFIX.search(line)
        for line in lines
    )

    # Fallback for checklist layouts where dimensions precede medium and year.
    dim_first_fields = (
        _extract_dimensions_first_caption(lines)
        if not catalogue_fields and not labelled.get("title")
        else {}
    )

    # Artist.
    if dim_first_fields.get("matched"):
        artist = dim_first_fields.get("artist")
    else:
        artist = (
            catalogue_fields.get("artist")
            or _extract_artist(lines, labelled)
            or _extract_page_artist(page, region_text, region_bbox=region_bbox)
        )

    inline_fields = (
        _extract_inline_comma_caption(lines, artist)
        if not catalogue_fields
        and not dim_first_fields.get("matched")
        and not labelled.get("title")
        and not has_line_year_anchor
        else {}
    )

    # Metadata extraction (used early so medium is never mistaken for title).
    metadata = extract_metadata("\n".join(lines)) or {}

    medium = (
        catalogue_fields.get("medium")
        or inline_fields.get("medium")
        or labelled.get("medium")
        or labelled.get("materials")
        or labelled.get("technique")
        or labelled.get("support")
        or metadata.get("medium")
    )

    if medium:
        medium = re.sub(r"\s+", " ", str(medium)).strip()
        medium = re.sub(r"(?i)(?<=[a-z])\d+(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]\s*$", "", medium).strip()
        medium = re.sub(r"(?i)\s+\d+(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]\s*$", "", medium).strip() or None

    # Title candidates.
    title_candidates = [
        catalogue_fields.get("title"),
        inline_fields.get("title"),
        dim_first_fields.get("title"),
        labelled.get("title"),
        labelled.get("artwork"),
        labelled.get("work"),
        None if (inline_fields.get("title") or dim_first_fields.get("title")) else _extract_title(lines, artist),
    ]

    # Repeated artist heading followed by title.
    if artist:
        normalized_artist = _normalize_text(artist)

        for index, line in enumerate(lines):
            if _normalize_text(_strip_artist_life_dates(line)) != normalized_artist and _normalize_text(line) != normalized_artist:
                continue

            if index + 1 >= len(lines):
                continue

            candidate = lines[index + 1].strip()
            if _ARTIST_LIFE_LINE_RE.match(candidate):
                continue
            candidate = _YEAR_SUFFIX.sub("", candidate).strip(" ,;|–—-")
            candidate = re.sub(r"\s*[,;|]\s*n\.?d\.?\s*$", "", candidate, flags=re.I).strip(" ,;|–—-")

            if (
                _valid_title(candidate, artist)
                and not _MEDIUM_PATTERN.search(candidate)
                and not _DIMENSION_PATTERN.search(candidate)
            ):
                title_candidates.append(candidate)

    # Artist heading followed by multiple title lines and then metadata.
    artist_index = None

    if artist:
        first_meta_idx = next(
            (
                index for index, line in enumerate(lines)
                if _DIMENSION_PATTERN.search(line)
                or _YEAR.fullmatch(line.strip("()"))
                or re.match(r"^(?:(?:US|USD|CA|AU|HK|NZ|SG)\s*)?[$€£¥]\s*\d", line.strip(), re.I)
            ),
            len(lines),
        )
        for index, line in enumerate(lines[:first_meta_idx]):
            if (
                _normalize_text(_strip_artist_life_dates(line)) == _normalize_text(artist)
                or _normalize_text(line) == _normalize_text(artist)
            ):
                artist_index = index

    if artist_index is not None:
        caption_parts = []
        stopped_at_year = False

        for idx, line in enumerate(lines[artist_index + 1:], artist_index + 1):
            if _ARTIST_LIFE_LINE_RE.match(line.strip()):
                continue

            joined_so_far = " ".join(caption_parts)
            in_open_paren = joined_so_far.count("(") > joined_so_far.count(")")
            if (
                _FIELD.match(line)
                or (_MEDIUM_PATTERN.search(line) and not _YEAR_SUFFIX.search(line) and not in_open_paren)
                or (medium and _normalize_text(line) == _normalize_text(medium))
                or _DIMENSION_PATTERN.search(line)
                or re.match(r"^[—–]\s*\S+", line.strip())
                or (len(line.split()) >= 4 and bool(re.search(r"[a-z]{2,}[.!?]\s*$", line.strip())))
                or re.match(r"^(?:(?:US|USD|CA|AU|HK|NZ|SG)\s*)?[$€£¥]\s*\d", line, re.I)
                or re.match(
                    r"^[A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*$",
                    line,
                )
            ):
                break

            year_match = _YEAR_SUFFIX.search(line)
            next_line = lines[idx + 1] if idx + 1 < len(lines) else ""
            has_comma_year = bool(re.search(r"[,;|]\s*(?:18|19|20)\d{2}", line))
            next_is_continued_year = (
                bool(next_line)
                and not has_comma_year
                and (bool(_YEAR_SUFFIX.search(next_line)) or bool(_YEAR.fullmatch(next_line.strip("()"))))
                and not _MEDIUM_PATTERN.search(next_line)
                and not _DIMENSION_PATTERN.search(next_line)
            )

            if year_match and not next_is_continued_year:
                value = line[:year_match.start()].strip(" ,;|–—-")

                if value:
                    caption_parts.append(value)

                stopped_at_year = True
                break

            if _YEAR.fullmatch(line.strip("()")):
                stopped_at_year = True
                break

            if not _valid_title(line, artist):
                break

            caption_parts.append(line)

            if len(" ".join(caption_parts).split()) > 35:
                caption_parts = []
                break

        if caption_parts and (stopped_at_year or not has_line_year_anchor):
            candidate = _strip_artist_prefix(
                " ".join(caption_parts),
                artist,
            )

            if _valid_title(candidate, artist):
                title_candidates.append(candidate)

    # Remove invalid candidates and choose the most complete candidate.
    valid_candidates = []
    normalized_medium = _normalize_text(medium) if medium else ""

    for candidate in title_candidates:
        if not candidate:
            continue

        candidate = _strip_artist_prefix(candidate, artist)

        if normalized_medium and _normalize_text(candidate) == normalized_medium:
            continue

        if _valid_title(candidate, artist):
            valid_candidates.append(candidate)

    # Prefer the longest complete candidate, rather than a short trailing
    # fragment extracted from an individual PDF line.
    title = (
        max(
            valid_candidates,
            key=lambda value: (
                len(value),
                len(value.split()),
            ),
        )
        if valid_candidates
        else None
    )

    if not title or not _valid_title(title, artist):
        return None

    # Prevent the title or artist name from being incorrectly assigned as medium.
    if (
        title
        and medium
        and title.casefold() == medium.casefold()
    ):
        medium = None
    if artist and medium and _normalize_text(artist) == _normalize_text(medium):
        medium = None

    dimensions = metadata.get("dimensions") or {}

    # Year extraction.
    year = (
        catalogue_fields.get("year")
        or inline_fields.get("year")
        or dim_first_fields.get("year")
        or labelled.get("year")
        or metadata.get("year_created")
    )

    if not year:
        for line in lines:
            match = _YEAR_SUFFIX.search(line)

            if match:
                year = match.group(1).strip()
                break

    # Price and signature.
    price = (
        labelled.get("price")
        or metadata.get("price")
    )
    if price:
        price = re.sub(
            r"(?i)\s*(?:,?\s*(?:plus|excl\.?|excluding|\+)\s+[^0-9]*\b(?:tax(?:es)?|vat)\b.*)$",
            "",
            str(price),
        ).strip()
        price = re.sub(r"(?i)\bGBP\s*€", "GBP £", price) or None

    signed = (
        labelled.get("signed")
        or labelled.get("signature")
        or metadata.get("signed")
    )

    # Do not accept unrelated biography or prose regions.
    if not (medium or dimensions.get("original") or price):
        if _is_biography_or_prose(lines):
            return None

    has_dimensions = bool(dimensions.get("original"))
    has_edition_or_duration = bool(
        re.search(
            r"\b(?:edition(?:\s+of)?\b|unique\b|\d+\s*(?:\+\s*\d+\s*a\.?p\.?|/\s*\d+)\b|"
            r"\d+\s*(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\b)",
            region_text,
            re.I,
        )
    )
    metadata_signals = sum(
        1
        for present in (
            has_dimensions,
            bool(medium),
            bool(year),
            bool(price),
            has_edition_or_duration,
        )
        if present
    )

    # Require physical dimensions with >= 2 metadata signals, or allow dimension-less
    # entries (e.g. digital/video) only when medium, year, and price/edition/duration exist
    # (or for compact single-image inline "Title, Year, Medium" captions).
    is_compact_inline_image = bool(
        inline_fields.get("_year_medium_only")
        and (page.get("image_count", 0) or len(page.get("image_blocks", []))) >= 1
    )
    if has_dimensions:
        if metadata_signals < 2:
            return None
    elif not (medium and year and (price or has_edition_or_duration or is_compact_inline_image)):
        return None

    # Inventory code.
    inventory_match = re.search(
        r"\(([A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*)\)",
        region_text,
        re.I,
    )

    inventory_code = (
        inventory_match.group(1).upper()
        if inventory_match
        else None
    )

    # Confidence scoring.
    confidence_fields = [
        artist,
        title,
        medium,
        dimensions.get("original"),
        year,
        price,
    ]

    confidence = min(
        0.95,
        0.38 + 0.15 * sum(
            bool(value)
            for value in confidence_fields
        ),
    )

    return {
        "id": uuid.uuid4().hex[:12],
        "artist_name": artist,
        "artwork_title": title,
        "exhibition_name": None,
        "exhibition_start_date": None,
        "exhibition_end_date": None,
        "medium": medium,
        "dimensions": dimensions,
        "year_created": year,
        "signed": signed,
        "price": price,
        "currency": None,
        "primary_image": None,
        "installation_images": [],
        "detail_images": [],
        "page_numbers": (
            [page.get("page_number")]
            if page.get("page_number") is not None
            else []
        ),
        "confidence": confidence,
        "verification_status": "needs_review",
        "missing_fields": [],
        "raw_text": region_text,
        "extra_metadata": {
            "page_type": classification.get("page_type"),
            "region_bbox": None,
            "inventory_code": inventory_code,
            **({"_dim_first": True} if dim_first_fields.get("matched") else {}),
        },
    }


# ---------------------------------------------------------------------
# DUPLICATE DETECTION
# ---------------------------------------------------------------------

def _get_inventory_code(record: dict) -> str:
    """Return the normalized inventory code."""
    metadata = record.get("extra_metadata") or {}

    code = metadata.get("inventory_code")

    if code:
        return str(code).upper()

    match = re.search(
        r"\(([A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*)\)",
        record.get("raw_text") or "",
        re.I,
    )

    return match.group(1).upper() if match else ""


def _duplicate_key(record: dict) -> tuple:
    """Create a normalized key for duplicate artwork records."""
    return (
        _normalize_text(record.get("artist_name")),
        _normalize_text(record.get("artwork_title")),
        _normalize_text(record.get("medium")),
        re.sub(
            r"\s+",
            "",
            str(record.get("year_created") or "").casefold(),
        ),
        _get_inventory_code(record),
    )


def _merge_duplicate_records(
    existing: dict,
    incoming: dict,
) -> None:
    """Merge page references and missing metadata from duplicate records."""
    for page_number in incoming.get("page_numbers") or []:
        if page_number not in existing["page_numbers"]:
            existing["page_numbers"].append(page_number)

    # Preserve the most detailed raw text.
    if len(incoming.get("raw_text") or "") > len(
        existing.get("raw_text") or ""
    ):
        existing["raw_text"] = incoming["raw_text"]

    # Fill missing values.
    for field in (
        "artist_name",
        "artwork_title",
        "medium",
        "year_created",
        "price",
        "signed",
        "currency",
    ):
        if not existing.get(field) and incoming.get(field):
            existing[field] = incoming[field]

    # Merge dimensions.
    existing_dimensions = existing.get("dimensions") or {}
    incoming_dimensions = incoming.get("dimensions") or {}

    for key, value in incoming_dimensions.items():
        if not existing_dimensions.get(key) and value:
            existing_dimensions[key] = value

    existing["dimensions"] = existing_dimensions

    # Keep the highest confidence score.
    existing["confidence"] = max(
        existing.get("confidence") or 0,
        incoming.get("confidence") or 0,
    )

    # Merge image references if they are present.
    for field in (
        "installation_images",
        "detail_images",
    ):
        current = existing.setdefault(field, [])

        for image in incoming.get(field) or []:
            if image not in current:
                current.append(image)

    if not existing.get("primary_image"):
        existing["primary_image"] = incoming.get("primary_image")


# ---------------------------------------------------------------------
# FINAL ARTWORK VALIDATION
# ---------------------------------------------------------------------

def _finalize_records(records: list[dict]) -> None:
    """Calculate missing fields and verification status."""
    fields = [
        "artist_name",
        "artwork_title",
        "medium",
        "dimensions",
        "year_created",
        "price",
    ]

    for record in records:
        dimensions = record.get("dimensions") or {}

        missing_fields = []

        for field in fields:
            if field == "dimensions":
                if not dimensions.get("original"):
                    missing_fields.append(field)

            elif not record.get(field):
                missing_fields.append(field)

        record["missing_fields"] = missing_fields

        record["verification_status"] = (
            "needs_review"
            if missing_fields
            else "extracted"
        )


# ---------------------------------------------------------------------
# MAIN EXTRACTION FUNCTION
# ---------------------------------------------------------------------

def extract_artworks(
    pages: list[dict[str, Any]],
    deduplicate: bool = False,
) -> list[dict[str, Any]]:
    """
    Extract artwork records from all catalogue PDF pages.

    Supports:
    - Multiple artworks on one page.
    - Different catalogue caption layouts.
    - Wrapped artwork titles.
    - Labelled and unlabelled metadata.
    - Duplicate detection across pages.
    - Biography and exhibition-page filtering.
    """
    records = []
    last_artist: str | None = None

    for page in pages:
        classification = classify_page(page)

        page_type = classification.get("page_type")

        # Skip pages that are not intended to contain artwork captions.
        if page_type in {
            "artist_information",
            "exhibition_information",
            "installation",
            "image_page",
            "image_or_scanned",
        }:
            if page_type == "artist_information":
                last_artist = None
            continue

        page_text = page.get("text", "") or ""

        # Detect artwork regions.
        regions = detect_artwork_blocks(page)

        # Fallback: split merged catalogue captions.
        if not regions:
            split_regions = _split_catalogue_caption_regions(
                page_text
            )

            if split_regions:
                regions = [
                    {
                        "text": text,
                        "bbox": None,
                    }
                    for text in split_regions
                ]

        # Last fallback: use the full page only when artwork evidence exists.
        if (
            not regions
            and classification.get("has_artwork_evidence")
        ):
            regions = [
                {
                    "text": page_text,
                    "bbox": None,
                }
            ]

        # Parse each artwork region separately.
        for region in regions:
            record = _parse_region(
                region.get("text", ""),
                page,
                classification,
                region_bbox=region.get("bbox"),
            )

            if not record:
                continue

            record["extra_metadata"]["region_bbox"] = (
                region.get("bbox")
            )
            is_dim_first = bool(record["extra_metadata"].pop("_dim_first", False))
            if record.get("artist_name"):
                last_artist = record["artist_name"]
            elif is_dim_first:
                if last_artist:
                    record["artist_name"] = last_artist
                elif len(regions) == 1:
                    page_artist = _extract_page_artist(page, region.get("text", ""))
                    if page_artist:
                        record["artist_name"] = page_artist
                        last_artist = page_artist

            records.append(record)

    if not deduplicate:
        _finalize_records(records)
        return records

    # Optional legacy metadata-only deduplication when explicitly requested.
    unique_records = []
    seen = {}

    for record in records:
        key = _duplicate_key(record)

        if key in seen:
            existing = seen[key]

            _merge_duplicate_records(
                existing,
                record,
            )

            continue

        seen[key] = record
        unique_records.append(record)

    # Final field validation.
    _finalize_records(unique_records)

    return unique_records