from __future__ import annotations

import asyncio
from difflib import SequenceMatcher
from pathlib import Path
import re
import unicodedata
from typing import Any

import httpx
import numpy as np
from PIL import Image, ImageOps

from ..core.config import OUTPUT_DIR, STORAGE_DIR
from .artwork_deduplication_service import (
    _compute_dhash,
    _compute_phash,
    _load_normalized_image,
    load_normalized_image_from_bytes,
)

_COMPARED_FIELDS: list[tuple[str, str]] = [
    ("artwork_title", "Artwork Title"),
    ("artist_name", "Artist Name"),
    ("medium", "Medium"),
    ("dimensions", "Dimensions"),
    ("year_created", "Year Created"),
    ("price", "Price"),
    ("signed", "Signature"),
    ("inventory_code", "Inventory / Reference ID"),
    ("image", "Artwork Image"),
]

_REQUIRED_COMPARED_FIELDS: frozenset[str] = frozenset({
    "artwork_title",
    "medium",
    "dimensions",
    "year_created",
    "price",
})

_OPTIONAL_COMPARED_FIELDS: frozenset[str] = frozenset({
    "artist_name",
    "signed",
})

_GENERIC_TITLES = {
    "untitled",
    "artwork",
    "work",
    "composition",
    "study",
    "no title",
}


def _normalize_text(value: Any) -> str:
    """Normalize capitalization, punctuation, and spacing for comparison."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"[^a-z0-9]+", " ", text.casefold())
    return re.sub(r"\s+", " ", text).strip()


_DIM_NUM_RE = r"\d+(?:[.,]\d+)?(?:\s+\d+\s*/\s*\d+|\s*/\s*\d+)?"
_DIM_UNIT_RE = r"(?:(?:centimeters?|cms?|millimeters?|mms?|meters?|inches|inch|cm|mm|m)\b|in\b\.?|[\"″”]+)"
_UNIT_TO_CM = {
    "cm": 1.0,
    "in": 2.54,
    "mm": 0.1,
    "m": 100.0,
}


def _normalize_dim_unit(raw_unit: str | None) -> str | None:
    if not raw_unit:
        return None
    token = unicodedata.normalize("NFKC", raw_unit).strip().casefold()
    if not token:
        return None
    if any(q in token for q in ('"', "″", "”")) or token.startswith("in"):
        return "in"
    if token.startswith("cm") or token.startswith("centimeter"):
        return "cm"
    if token.startswith("mm") or token.startswith("millimeter"):
        return "mm"
    if token == "m" or token.startswith("meter"):
        return "m"
    return None


def _parse_dim_number(raw_num: str) -> float | None:
    token = unicodedata.normalize("NFKC", raw_num).replace("\u2044", "/").strip()
    if not token:
        return None
    # Handle European decimal comma when used as a decimal separator (e.g. 19,69).
    if "," in token and "." not in token:
        token = token.replace(",", ".")
    parts = token.split()
    try:
        if len(parts) == 2 and "/" in parts[1]:
            num, den = parts[1].split("/", 1)
            denom = float(den)
            return float(parts[0]) + (float(num) / denom) if denom else None
        if "/" in token:
            num, den = token.split("/", 1)
            denom = float(den)
            return float(num) / denom if denom else None
        return float(token)
    except ValueError:
        return None


def _parse_dimension_group(chunk: str) -> tuple[dict[int, float], str | None] | None:
    text = unicodedata.normalize("NFKC", chunk or "").replace("\u2044", "/").replace("×", "x")
    seq = re.search(
        rf"(?<![\w.])(?:[lhwd]\s*)?(?P<a>{_DIM_NUM_RE})\s*(?P<ua>{_DIM_UNIT_RE})?(?:\s*[hwd]\b)?"
        rf"\s*[xX]\s*(?:[lhwd]\s*)?(?P<b>{_DIM_NUM_RE})(?:\s*(?:diameter|diam\.?))?\s*(?P<ub>{_DIM_UNIT_RE})?(?:\s*[hwd]\b)?"
        rf"(?:\s*[xX]\s*(?:[lhwd]\s*)?(?P<c>{_DIM_NUM_RE})(?:\s*(?:diameter|diam\.?))?\s*(?P<uc>{_DIM_UNIT_RE})?(?:\s*[hwd]\b)?)?",
        text,
        re.I,
    )
    if seq:
        groups = seq.groupdict()
        raw_units = [
            _normalize_dim_unit(groups.get("ua")),
            _normalize_dim_unit(groups.get("ub")),
            _normalize_dim_unit(groups.get("uc")),
        ]
        default_unit = next((u for u in reversed(raw_units) if u), None)
        raw_vals = [groups.get("a"), groups.get("b"), groups.get("c")]
        slots: dict[int, float] = {}
        for idx, (raw_val, explicit_u) in enumerate(zip(raw_vals, raw_units)):
            if not raw_val:
                continue
            num = _parse_dim_number(raw_val)
            if num is None:
                continue
            item_unit = explicit_u or default_unit
            # Scale into the group's default unit if mixed units appear within one group.
            if default_unit and item_unit and item_unit != default_unit:
                num = (num * _UNIT_TO_CM[item_unit]) / _UNIT_TO_CM[default_unit]
            slots[idx] = num
        if slots:
            return slots, default_unit

    # Fallback for axis-labelled or single-value dimensions (e.g. "height: 50 cm, width: 70 cm", "30\" tall").
    labelled_matches = list(
        re.finditer(
            rf"(?:(?P<axis>height|width|depth|diameter|diam\.?|h|w|d|∅|ø)\s*[:=]?\s*)?"
            rf"(?P<num>{_DIM_NUM_RE})\s*(?P<u>{_DIM_UNIT_RE})?"
            rf"(?:\s*(?P<suffix>tall|high|wide|long|deep|diameter|diam\.?|height|width|depth|h|w|d)\b)?",
            text,
            re.I,
        )
    )
    slots = {}
    detected_units: list[str] = []
    next_slot = 0
    for m in labelled_matches:
        num = _parse_dim_number(m.group("num"))
        if num is None:
            continue
        axis = (m.group("axis") or m.group("suffix") or "").casefold()
        u = _normalize_dim_unit(m.group("u"))
        if u:
            detected_units.append(u)
        if axis in {"width", "wide", "w"}:
            slot = 1
        elif axis in {"depth", "deep", "d"}:
            slot = 2
        elif axis in {"height", "tall", "high", "long", "h", "diameter", "diam", "diam.", "∅", "ø"}:
            slot = 0
        else:
            while next_slot in slots:
                next_slot += 1
            slot = next_slot
        if slot not in slots:
            slots[slot] = num
    if slots:
        return slots, (detected_units[-1] if detected_units else None)
    return None


def _extract_dimension_candidates(value: str | None) -> list[tuple[dict[int, float], str | None]]:
    if not value:
        return []
    text = unicodedata.normalize("NFKC", value).strip()
    if not text:
        return []
    # Keep parenthetical unit alternatives (e.g. "24\" x 19\" (61 x 48.5 cm)") as separate candidates.
    segments = [seg.strip(" ()[]") for seg in re.split(r"[;|\n]|(?:\((?=[^)]*\d))", text) if seg.strip(" ()[]")]
    candidates: list[tuple[dict[int, float], str | None]] = []
    for seg in segments or [text]:
        parsed = _parse_dimension_group(seg)
        if parsed:
            candidates.append(parsed)
    return candidates


def _dimension_groups_match(
    pdf_group: tuple[dict[int, float], str | None],
    web_group: tuple[dict[int, float], str | None],
) -> str:
    pdf_slots, pdf_unit = pdf_group
    web_slots, web_unit = web_group
    common_slots = sorted(set(pdf_slots) & set(web_slots))
    if not common_slots:
        return "unavailable"

    # If one side is missing a unit, evaluate its available values in the other side's unit.
    eff_pdf_unit = pdf_unit or web_unit
    eff_web_unit = web_unit or pdf_unit
    units_differ = bool(pdf_unit and web_unit and pdf_unit != web_unit)

    factor_pdf = _UNIT_TO_CM.get(eff_pdf_unit or "", 1.0)
    factor_web = _UNIT_TO_CM.get(eff_web_unit or "", 1.0)

    for slot in common_slots:
        pdf_cm = pdf_slots[slot] * factor_pdf
        web_cm = web_slots[slot] * factor_web
        tol = max(0.5, 0.01 * max(abs(pdf_cm), abs(web_cm))) if units_differ else 0.25
        if abs(pdf_cm - web_cm) > tol:
            return "different"
    return "matched"


def _format_dimensions(record: dict[str, Any]) -> str | None:
    dims = record.get("dimensions")
    if isinstance(dims, dict):
        original = dims.get("original")
        if original and str(original).strip():
            return str(original).strip()
        unit = str(dims.get("unit") or "").strip()
        if dims.get("height"):
            parts = [str(dims.get(k)).strip() for k in ("height", "width", "depth") if dims.get(k)]
            return " x ".join(parts) + (f" {unit}" if unit else "")
        labelled = [f"{k}: {str(dims.get(k)).strip()}" for k in ("width", "depth") if dims.get(k)]
        if labelled:
            return ", ".join(labelled) + (f" {unit}" if unit else "")
        return None
    if dims and str(dims).strip():
        return str(dims).strip()
    return None


def _normalize_dimensions(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value).casefold()
    text = text.replace("×", "x").replace('"', " in ").replace("″", " in ").replace("”", " in ")
    text = re.sub(r"\b(?:inches|inch|in\.?)\b", "in", text)
    text = re.sub(r"\b(?:centimeters?|cms?)\b", "cm", text)
    text = re.sub(r"\b(?:millimeters?|mms?)\b", "mm", text)
    text = re.sub(r"\b(?:h|w|d)\b", " ", text)
    text = re.sub(r"\s*x\s*", " x ", text)
    text = re.sub(r"[^a-z0-9.x/ ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _format_price(record: dict[str, Any]) -> str | None:
    price = record.get("price")
    currency = record.get("currency")
    if price is None or not str(price).strip():
        return None
    price_str = str(price).strip()
    if currency and str(currency).strip() and str(currency).strip().casefold() not in price_str.casefold():
        return f"{str(currency).strip()} {price_str}"
    return price_str


def _parse_price_parts(value: str | None) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    cleaned = unicodedata.normalize("NFKC", value).strip()
    currency_match = re.search(r"(USD|EUR|GBP|INR|CAD|AUD|CHF|[$€£¥])", cleaned, re.I)
    currency_map = {"$": "usd", "€": "eur", "£": "gbp", "¥": "jpy"}
    currency = None
    if currency_match:
        token = currency_match.group(1)
        currency = currency_map.get(token, token.casefold())

    num_match = re.search(r"(\d[\d,]*(?:\.\d+)?)", cleaned)
    number = None
    if num_match:
        raw_num = num_match.group(1).replace(",", "")
        if "." in raw_num:
            raw_num = raw_num.rstrip("0").rstrip(".")
        number = raw_num
    return currency, number


def _normalize_year(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = re.sub(r"[–—]", "-", text)
    text = re.sub(r"\bn\.?\s*d\.?\b", "nd", text)
    return re.sub(r"[^a-z0-9-]+", "", text).strip()


def _extract_identifier(record: dict[str, Any]) -> str | None:
    extra = record.get("extra_metadata") or {}
    for candidate in (
        record.get("inventory_code"),
        extra.get("inventory_code"),
        extra.get("accession_number"),
    ):
        if candidate and str(candidate).strip():
            return str(candidate).strip()
    return None


def _extract_field_value(record: dict[str, Any], field: str) -> str | None:
    if field == "dimensions":
        return _format_dimensions(record)
    if field == "price":
        return _format_price(record)
    if field == "inventory_code":
        return _extract_identifier(record)
    value = record.get(field)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _compare_text(pdf_val: str | None, web_val: str | None, *, allow_possible: bool = False) -> str:
    pdf_norm = _normalize_text(pdf_val)
    web_norm = _normalize_text(web_val)
    if not pdf_norm or not web_norm:
        return "unavailable"
    if pdf_norm == web_norm:
        return "matched"
    if pdf_norm in web_norm or web_norm in pdf_norm:
        return "possible_match" if allow_possible else "matched"
    if SequenceMatcher(None, pdf_norm, web_norm).ratio() >= 0.85:
        return "possible_match" if allow_possible else "matched"
    return "different"


def _compare_dimensions(pdf_val: str | None, web_val: str | None, *, allow_possible: bool = False) -> str:
    pdf_candidates = _extract_dimension_candidates(pdf_val)
    web_candidates = _extract_dimension_candidates(web_val)
    if pdf_candidates and web_candidates:
        statuses = [
            _dimension_groups_match(pdf_cand, web_cand)
            for pdf_cand in pdf_candidates
            for web_cand in web_candidates
        ]
        if "matched" in statuses:
            return "matched"
        if "different" in statuses:
            return "different"
        return "unavailable"

    pdf_norm = _normalize_dimensions(pdf_val)
    web_norm = _normalize_dimensions(web_val)
    if not pdf_norm or not web_norm:
        return "unavailable"
    if pdf_norm == web_norm:
        return "matched"
    if pdf_norm in web_norm or web_norm in pdf_norm:
        return "possible_match" if allow_possible else "matched"
    if SequenceMatcher(None, pdf_norm, web_norm).ratio() >= 0.88:
        return "possible_match" if allow_possible else "matched"
    return "different"


def _compare_year(pdf_val: str | None, web_val: str | None, *, allow_possible: bool = False) -> str:
    pdf_norm = _normalize_year(pdf_val)
    web_norm = _normalize_year(web_val)
    if not pdf_norm or not web_norm:
        return "unavailable"
    if pdf_norm == web_norm:
        return "matched"
    if pdf_norm in web_norm or web_norm in pdf_norm:
        return "possible_match" if allow_possible else "matched"
    return "different"


def _compare_price(pdf_val: str | None, web_val: str | None, *, allow_possible: bool = False) -> str:
    if not pdf_val or not web_val:
        return "unavailable"
    pdf_curr, pdf_num = _parse_price_parts(pdf_val)
    web_curr, web_num = _parse_price_parts(web_val)
    if pdf_num and web_num:
        if pdf_num != web_num:
            return "different"
        if pdf_curr and web_curr:
            return "matched" if pdf_curr == web_curr else "different"
        return "possible_match" if allow_possible else "matched"
    return _compare_text(pdf_val, web_val, allow_possible=allow_possible)


def compare_field(field: str, pdf_val: str | None, web_val: str | None, *, allow_possible: bool = False) -> str:
    """Compare one field across PDF and Website sources; missing values are unavailable, not mismatches."""
    if not pdf_val or not web_val:
        return "unavailable"
    if field == "dimensions":
        return _compare_dimensions(pdf_val, web_val, allow_possible=allow_possible)
    if field == "year_created":
        return _compare_year(pdf_val, web_val, allow_possible=allow_possible)
    if field == "price":
        return _compare_price(pdf_val, web_val, allow_possible=allow_possible)
    return _compare_text(pdf_val, web_val, allow_possible=allow_possible)


def _is_generic_title(title: str | None) -> bool:
    norm = _normalize_text(title)
    if not norm:
        return True
    if norm in _GENERIC_TITLES:
        return True
    if re.fullmatch(r"(?:untitled(?:\s+\d+)?|\d{1,4})", norm):
        return True
    return False


def _score_candidate_pair(pdf_artwork: dict[str, Any], web_artwork: dict[str, Any]) -> float | None:
    """
    Score whether a PDF record and Website API record represent the same artwork.
    Never matches solely on title; blocks conflicting identifiers or artists.
    """
    pdf_code = _normalize_text(_extract_identifier(pdf_artwork))
    web_code = _normalize_text(_extract_identifier(web_artwork))
    id_matched = False
    if pdf_code and web_code:
        if pdf_code != web_code:
            return None
        id_matched = True

    pdf_artist = _normalize_text(pdf_artwork.get("artist_name"))
    web_artist = _normalize_text(web_artwork.get("artist_name"))
    artist_status = "unavailable"
    if pdf_artist and web_artist:
        artist_ratio = SequenceMatcher(None, pdf_artist, web_artist).ratio()
        if pdf_artist == web_artist:
            artist_status = "matched"
        elif pdf_artist in web_artist or web_artist in pdf_artist or artist_ratio >= 0.72:
            artist_status = "possible_match"
        else:
            return None

    title_status = compare_field(
        "artwork_title",
        _extract_field_value(pdf_artwork, "artwork_title"),
        _extract_field_value(web_artwork, "artwork_title"),
        allow_possible=True,
    )
    medium_status = compare_field(
        "medium",
        _extract_field_value(pdf_artwork, "medium"),
        _extract_field_value(web_artwork, "medium"),
        allow_possible=True,
    )
    dim_status = compare_field(
        "dimensions",
        _extract_field_value(pdf_artwork, "dimensions"),
        _extract_field_value(web_artwork, "dimensions"),
        allow_possible=True,
    )
    year_status = compare_field(
        "year_created",
        _extract_field_value(pdf_artwork, "year_created"),
        _extract_field_value(web_artwork, "year_created"),
        allow_possible=True,
    )
    price_status = compare_field(
        "price",
        _extract_field_value(pdf_artwork, "price"),
        _extract_field_value(web_artwork, "price"),
        allow_possible=True,
    )

    corroborating_signals = sum(
        1
        for status in (medium_status, dim_status, year_status, price_status)
        if status in {"matched", "possible_match"}
    )

    # Safeguard: never match on title alone without identifier, artist, or metadata corroboration.
    if not id_matched:
        if title_status == "different":
            return None
        if title_status in {"matched", "possible_match"}:
            if _is_generic_title(pdf_artwork.get("artwork_title")):
                if artist_status == "unavailable" and corroborating_signals < 2:
                    return None
                if artist_status in {"matched", "possible_match"} and corroborating_signals == 0:
                    return None
            else:
                if artist_status == "unavailable" and corroborating_signals == 0:
                    return None
        else:
            # Title unavailable on one or both sides: require artist + strong metadata corroboration.
            if artist_status not in {"matched", "possible_match"} or corroborating_signals < 2:
                return None

    score = 0.0
    if id_matched:
        score += 0.45
    if artist_status == "matched":
        score += 0.22
    elif artist_status == "possible_match":
        score += 0.14

    if title_status == "matched":
        score += 0.28
    elif title_status == "possible_match":
        score += 0.18

    for meta_status, weight in (
        (medium_status, 0.08),
        (dim_status, 0.08),
        (year_status, 0.06),
        (price_status, 0.05),
    ):
        if meta_status == "matched":
            score += weight
        elif meta_status == "possible_match":
            score += weight * 0.6

    return round(min(1.0, score), 4)


def _extract_website_image_url(web_artwork: dict[str, Any] | None) -> str | None:
    if not web_artwork:
        return None
    direct = web_artwork.get("image_url")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    images = web_artwork.get("images")
    if isinstance(images, list):
        for entry in images:
            if isinstance(entry, dict):
                for key in ("large", "medium", "small", "original", "url", "thumbnail"):
                    val = entry.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            elif isinstance(entry, str) and entry.strip():
                return entry.strip()
    return None


def _resolve_pdf_image(pdf_artwork: dict[str, Any] | None) -> Image.Image | None:
    if not pdf_artwork:
        return None
    primary = pdf_artwork.get("primary_image")
    if not primary or not isinstance(primary, str):
        return None

    cleaned = primary.split("?", 1)[0].strip()
    if not cleaned:
        return None

    direct_path = Path(cleaned)
    if direct_path.is_file():
        return _load_normalized_image(direct_path)

    if "/media/" in cleaned:
        rel_part = cleaned.split("/media/", 1)[1].lstrip("/")
    else:
        rel_part = cleaned.lstrip("/")

    for base_dir in (OUTPUT_DIR, STORAGE_DIR):
        try:
            base_resolved = base_dir.resolve()
            candidate = (base_dir / rel_part).resolve()
            if candidate.is_relative_to(base_resolved) and candidate.is_file():
                return _load_normalized_image(candidate)
        except Exception:
            continue

    return None


def _resolve_website_image(
    web_artwork: dict[str, Any] | None,
    downloaded_images: dict[str, bytes] | None,
) -> Image.Image | None:
    url = _extract_website_image_url(web_artwork)
    if not url:
        return None
    if downloaded_images and url in downloaded_images:
        return load_normalized_image_from_bytes(downloaded_images[url])
    if not url.startswith(("http://", "https://")):
        local_path = Path(url.split("?", 1)[0])
        if local_path.is_file():
            return _load_normalized_image(local_path)
    return None


async def fetch_website_images(
    website_artworks: list[dict[str, Any]],
    *,
    timeout_seconds: float = 10.0,
    max_concurrency: int = 8,
) -> dict[str, bytes]:
    """Download website artwork images concurrently for visual comparison."""
    urls: list[str] = []
    seen: set[str] = set()
    for art in website_artworks:
        url = _extract_website_image_url(art)
        if url and url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            urls.append(url)

    if not urls:
        return {}

    semaphore = asyncio.Semaphore(max(1, max_concurrency))
    downloaded: dict[str, bytes] = {}

    async def _fetch_one(client: httpx.AsyncClient, url: str) -> None:
        async with semaphore:
            try:
                response = await client.get(url)
                if response.status_code == 200 and response.content:
                    downloaded[url] = response.content
            except Exception:
                return

    async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
        await asyncio.gather(*(_fetch_one(client, url) for url in urls))

    return downloaded


def _trim_uniform_borders(image: Image.Image) -> Image.Image:
    """Trim uniform white/light-gray or pure-black scanner margins up to 30% per side."""
    arr = np.asarray(image, dtype=np.float64)
    h, w, _ = arr.shape
    if h < 48 or w < 48:
        return image

    def _is_margin_strip(strip: np.ndarray, ref_color: np.ndarray) -> bool:
        mean_diff = float(np.mean(np.abs(strip - ref_color)))
        std_val = float(np.mean(np.std(strip, axis=0)))
        if mean_diff > 16.0 or std_val > 14.0:
            return False
        # Only treat low-saturation near-white/light-gray or near-black strips as page margins,
        # so dark sky or colored painting backgrounds are never trimmed off.
        mean_rgb = np.mean(strip, axis=0)
        brightness = float(np.mean(mean_rgb))
        chroma = float(np.max(mean_rgb) - np.min(mean_rgb))
        is_light_margin = brightness >= 215.0 and chroma <= 25.0
        is_black_margin = brightness <= 12.0 and chroma <= 12.0
        return is_light_margin or is_black_margin

    max_top = int(h * 0.30)
    max_bottom = int(h * 0.30)
    max_left = int(w * 0.30)
    max_right = int(w * 0.30)

    top = 0
    top_ref = np.median(arr[0, :, :], axis=0)
    while top < max_top and h - (top + 1) >= 32 and _is_margin_strip(arr[top, :, :], top_ref):
        top += 1

    bottom = h
    bot_ref = np.median(arr[h - 1, :, :], axis=0)
    while (h - bottom) < max_bottom and (bottom - 1) - top >= 32 and _is_margin_strip(arr[bottom - 1, :, :], bot_ref):
        bottom -= 1

    left = 0
    left_ref = np.median(arr[top:bottom, 0, :], axis=0)
    while left < max_left and w - (left + 1) >= 32 and _is_margin_strip(arr[top:bottom, left, :], left_ref):
        left += 1

    right = w
    right_ref = np.median(arr[top:bottom, w - 1, :], axis=0)
    while (w - right) < max_right and (right - 1) - left >= 32 and _is_margin_strip(arr[top:bottom, right - 1, :], right_ref):
        right -= 1

    if top == 0 and bottom == h and left == 0 and right == w:
        return image
    return image.crop((left, top, right, bottom))


def _inset_crop(image: Image.Image, keep_ratio: float) -> Image.Image:
    w, h = image.size
    dx = int(w * (1.0 - keep_ratio) / 2.0)
    dy = int(h * (1.0 - keep_ratio) / 2.0)
    if w - 2 * dx < 24 or h - 2 * dy < 24:
        return image
    return image.crop((dx, dy, w - dx, h - dy))


def _compute_spatial_rgb_similarity(image_a: Image.Image, image_b: Image.Image) -> float:
    """Compare coarse 8x8 RGB structure (brightness-centered correlation + color closeness)."""
    a = np.asarray(image_a.resize((8, 8), Image.Resampling.LANCZOS), dtype=np.float64).flatten()
    b = np.asarray(image_b.resize((8, 8), Image.Resampling.LANCZOS), dtype=np.float64).flatten()
    diff_sim = max(0.0, 1.0 - float(np.mean(np.abs(a - b))) / 128.0)

    a_zm = a - a.mean()
    b_zm = b - b.mean()
    norm_a, norm_b = float(np.linalg.norm(a_zm)), float(np.linalg.norm(b_zm))
    if norm_a < 1e-3 or norm_b < 1e-3:
        corr = diff_sim
    else:
        corr = max(0.0, min(1.0, float(np.dot(a_zm, b_zm) / (norm_a * norm_b))))
    return 0.65 * corr + 0.35 * diff_sim


def _compute_shift_tolerant_zncc(image_a: Image.Image, image_b: Image.Image, max_shift: int = 2) -> float:
    """Normalized grayscale correlation allowing small +/-2px shifts on a 24x24 grid."""
    size = 24
    a = np.asarray(image_a.convert("L").resize((size, size), Image.Resampling.LANCZOS), dtype=np.float64)
    b = np.asarray(image_b.convert("L").resize((size, size), Image.Resampling.LANCZOS), dtype=np.float64)

    best = 0.0
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            ay0 = max(0, dy)
            ay1 = size + min(0, dy)
            by0 = max(0, -dy)
            by1 = size + min(0, -dy)

            ax0 = max(0, dx)
            ax1 = size + min(0, dx)
            bx0 = max(0, -dx)
            bx1 = size + min(0, -dx)

            pa = a[ay0:ay1, ax0:ax1].flatten()
            pb = b[by0:by1, bx0:bx1].flatten()
            sa, sb = float(pa.std()), float(pb.std())
            if sa < 1e-3 or sb < 1e-3:
                sim = max(0.0, 1.0 - float(np.mean(np.abs(pa - pb)) / 255.0))
            else:
                sim = max(0.0, min(1.0, float(np.dot((pa - pa.mean()) / sa, (pb - pb.mean()) / sb) / len(pa))))
            if sim > best:
                best = sim
    return best


def _compute_hsv_histogram_similarity(image_a: Image.Image, image_b: Image.Image) -> float:
    """12x4x4 HSV color-palette cosine similarity (tolerant to cropping and borders)."""
    def _hist(im: Image.Image) -> np.ndarray:
        hsv = np.asarray(im.resize((64, 64), Image.Resampling.LANCZOS).convert("HSV"))
        h = np.minimum(11, (hsv[:, :, 0].astype(np.int32) * 12) // 256)
        s = np.minimum(3, hsv[:, :, 1].astype(np.int32) // 64)
        v = np.minimum(3, hsv[:, :, 2].astype(np.int32) // 64)
        idx = h * 16 + s * 4 + v
        counts = np.bincount(idx.flatten(), minlength=192).astype(np.float64)
        norm = float(np.linalg.norm(counts))
        return counts / norm if norm > 0 else counts

    return max(0.0, min(1.0, float(np.dot(_hist(image_a), _hist(image_b)))))


def _score_website_image_pair(pdf_img: Image.Image, web_img: Image.Image) -> dict[str, Any]:
    """Compare PDF and website artwork images while tolerating borders, frames, and slight shifts."""
    trimmed_a = _trim_uniform_borders(pdf_img)
    trimmed_b = _trim_uniform_borders(web_img)

    ar_a = trimmed_a.width / max(trimmed_a.height, 1)
    ar_b = trimmed_b.width / max(trimmed_b.height, 1)
    aspect_diff = abs(ar_a - ar_b) / max(ar_a, ar_b, 1e-6)
    if aspect_diff > 0.35:
        return {"score": 0.0, "hsv_hist": 0.0, "spatial_rgb": 0.0, "zncc": 0.0, "aspect_diff": aspect_diff}

    candidates: list[tuple[Image.Image, Image.Image]] = [
        (trimmed_a, trimmed_b),
        (_inset_crop(trimmed_a, 0.92), trimmed_b),
        (trimmed_a, _inset_crop(trimmed_b, 0.92)),
        (_inset_crop(trimmed_a, 0.90), _inset_crop(trimmed_b, 0.90)),
    ]
    if aspect_diff > 0.06:
        candidates.extend([
            (ImageOps.fit(trimmed_a, trimmed_b.size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)), trimmed_b),
            (trimmed_a, ImageOps.fit(trimmed_b, trimmed_a.size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))),
            (trimmed_a, ImageOps.fit(trimmed_b, trimmed_a.size, method=Image.Resampling.LANCZOS, centering=(0.0, 0.5))),
            (trimmed_a, ImageOps.fit(trimmed_b, trimmed_a.size, method=Image.Resampling.LANCZOS, centering=(1.0, 0.5))),
        ])

    best_result = {"score": 0.0, "hsv_hist": 0.0, "spatial_rgb": 0.0, "zncc": 0.0, "aspect_diff": aspect_diff}
    for ca, cb in candidates:
        phash_sim = 1.0 - float(np.mean(_compute_phash(ca) != _compute_phash(cb)))
        dhash_sim = 1.0 - float(np.mean(_compute_dhash(ca) != _compute_dhash(cb)))
        zncc_sim = _compute_shift_tolerant_zncc(ca, cb, max_shift=3)
        spatial_rgb = _compute_spatial_rgb_similarity(ca, cb)
        hsv_hist = _compute_hsv_histogram_similarity(ca, cb)

        score = (
            0.25 * hsv_hist
            + 0.30 * zncc_sim
            + 0.20 * spatial_rgb
            + 0.15 * phash_sim
            + 0.10 * dhash_sim
        )
        if score > best_result["score"]:
            best_result = {
                "score": score,
                "hsv_hist": hsv_hist,
                "spatial_rgb": spatial_rgb,
                "zncc": zncc_sim,
                "aspect_diff": aspect_diff,
            }

    return best_result


def _compare_images(
    pdf_artwork: dict[str, Any] | None,
    web_artwork: dict[str, Any] | None,
    downloaded_images: dict[str, bytes] | None,
) -> tuple[str, str | None, str | None]:
    has_pdf_img = bool(pdf_artwork and isinstance(pdf_artwork.get("primary_image"), str) and pdf_artwork.get("primary_image", "").strip())
    web_url = _extract_website_image_url(web_artwork)

    pdf_val = "PDF image extracted" if has_pdf_img else None
    web_val = "Website image available" if web_url else None

    if pdf_artwork is None or web_artwork is None:
        return "unavailable", pdf_val, web_val
    if not has_pdf_img and web_url:
        return "matched", pdf_val, web_val
    if not has_pdf_img or not web_url:
        return "unavailable", pdf_val, web_val

    pdf_img = _resolve_pdf_image(pdf_artwork)
    web_img = _resolve_website_image(web_artwork, downloaded_images)

    if pdf_img is None or web_img is None:
        if pdf_img is not None and web_img is None:
            web_val = "Website image unavailable (could not fetch)"
        return "unavailable", pdf_val, web_val

    metrics = _score_website_image_pair(pdf_img, web_img)
    score = float(metrics["score"])
    hsv_hist = float(metrics["hsv_hist"])
    spatial_rgb = float(metrics["spatial_rgb"])
    zncc = float(metrics["zncc"])
    pct = round(score * 100)

    if score >= 0.78 and zncc >= 0.68 and (hsv_hist >= 0.65 or spatial_rgb >= 0.75):
        status = "matched"
    elif score >= 0.68 and zncc >= 0.60 and (hsv_hist >= 0.60 or spatial_rgb >= 0.65):
        status = "possible_match"
    else:
        status = "different"

    return status, pdf_val, f"Website image ({pct}% visual match)"


def _build_field_comparisons(
    pdf_artwork: dict[str, Any] | None,
    web_artwork: dict[str, Any] | None,
    downloaded_images: dict[str, bytes] | None = None,
) -> tuple[list[dict[str, Any]], list[str], list[str], list[str]]:
    comparisons: list[dict[str, Any]] = []
    matched_fields: list[str] = []
    mismatched_fields: list[str] = []
    unavailable_fields: list[str] = []
    is_paired = pdf_artwork is not None and web_artwork is not None

    for field, label in _COMPARED_FIELDS:
        if field == "image":
            status, pdf_val, web_val = _compare_images(
                pdf_artwork, web_artwork, downloaded_images
            )
            if not is_paired:
                unavailable_fields.append(field)
            elif status in {"matched", "possible_match"}:
                matched_fields.append(field)
            elif status == "different":
                mismatched_fields.append(field)
            else:
                unavailable_fields.append(field)

            comparisons.append({
                "field": field,
                "label": label,
                "status": status,
                "pdf_value": pdf_val,
                "website_value": web_val,
            })
            continue

        pdf_val = _extract_field_value(pdf_artwork, field) if pdf_artwork else None
        web_val = _extract_field_value(web_artwork, field) if web_artwork else None

        if field == "inventory_code" and not pdf_val and not web_val:
            continue

        # When both paired records omit a field, or the PDF omits it while the website provides it, treat that field as matched.
        if is_paired and not pdf_val:
            status = "matched"
        else:
            status = compare_field(field, pdf_val, web_val)
            if status == "possible_match":
                status = "matched"

        if not is_paired:
            unavailable_fields.append(field)
        elif status == "matched":
            matched_fields.append(field)
        elif field in _REQUIRED_COMPARED_FIELDS:
            # Required fields must match from both sides (or be missing from both sides).
            mismatched_fields.append(field)
        elif field in _OPTIONAL_COMPARED_FIELDS:
            if status == "unavailable":
                unavailable_fields.append(field)
        elif status == "different":
            mismatched_fields.append(field)
        else:
            unavailable_fields.append(field)

        comparisons.append({
            "field": field,
            "label": label,
            "status": status,
            "pdf_value": pdf_val,
            "website_value": web_val,
        })

    return comparisons, matched_fields, mismatched_fields, unavailable_fields


def compare_pdf_and_website_artworks(
    pdf_artworks: list[dict[str, Any]],
    website_artworks: list[dict[str, Any]],
    downloaded_images: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Compare PDF-extracted artwork records against normalized website API records."""
    candidate_pairs: list[tuple[float, int, int]] = []
    for pdf_idx, pdf_art in enumerate(pdf_artworks):
        for web_idx, web_art in enumerate(website_artworks):
            score = _score_candidate_pair(pdf_art, web_art)
            if score is not None and score > 0:
                candidate_pairs.append((score, pdf_idx, web_idx))

    candidate_pairs.sort(key=lambda item: item[0], reverse=True)

    pdf_to_web: dict[int, tuple[int, float]] = {}
    used_web: set[int] = set()
    for score, pdf_idx, web_idx in candidate_pairs:
        if pdf_idx in pdf_to_web or web_idx in used_web:
            continue
        pdf_to_web[pdf_idx] = (web_idx, score)
        used_web.add(web_idx)

    comparisons: list[dict[str, Any]] = []
    matches_by_pdf_id: dict[str, dict[str, Any]] = {}

    matched_count = 0
    mismatched_count = 0
    missing_from_website_count = 0
    missing_from_pdf_count = 0

    for pdf_idx, pdf_art in enumerate(pdf_artworks):
        pdf_id = str(pdf_art.get("id") or f"pdf-{pdf_idx + 1}")
        paired = pdf_to_web.get(pdf_idx)

        if paired is None:
            field_comparisons, matched_fields, mismatched_fields, unavailable_fields = _build_field_comparisons(
                pdf_art, None, downloaded_images
            )
            missing_from_website_count += 1
            record_status = "missing_from_website"
            match_score = 0.0
            web_art = None
        else:
            web_idx, match_score = paired
            web_art = website_artworks[web_idx]
            field_comparisons, matched_fields, mismatched_fields, unavailable_fields = _build_field_comparisons(
                pdf_art, web_art, downloaded_images
            )
            if mismatched_fields:
                record_status = "mismatched"
                mismatched_count += 1
            else:
                record_status = "matched"
                matched_count += 1

        api_comparison_summary = {
            "status": record_status,
            "match_score": match_score,
            "website_artwork_id": web_art.get("id") if web_art else None,
            "website_artwork_title": web_art.get("artwork_title") if web_art else None,
            "website_artist_name": web_art.get("artist_name") if web_art else None,
            "matched_fields": matched_fields,
            "mismatched_fields": mismatched_fields,
            "unavailable_fields": unavailable_fields,
            "field_comparisons": field_comparisons,
        }
        matches_by_pdf_id[pdf_id] = api_comparison_summary

        comparisons.append({
            "comparison_id": f"cmp-{pdf_id}",
            "status": record_status,
            "match_score": match_score,
            "pdf_artwork_id": pdf_id,
            "website_artwork_id": web_art.get("id") if web_art else None,
            "pdf_artwork": pdf_art,
            "website_artwork": web_art,
            "matched_fields": matched_fields,
            "mismatched_fields": mismatched_fields,
            "unavailable_fields": unavailable_fields,
            "field_comparisons": field_comparisons,
        })

    for web_idx, web_art in enumerate(website_artworks):
        if web_idx in used_web:
            continue
        missing_from_pdf_count += 1
        web_id = str(web_art.get("id") or f"web-{web_idx + 1}")
        field_comparisons, matched_fields, mismatched_fields, unavailable_fields = _build_field_comparisons(
            None, web_art, downloaded_images
        )
        comparisons.append({
            "comparison_id": f"cmp-web-{web_id}",
            "status": "missing_from_pdf",
            "match_score": 0.0,
            "pdf_artwork_id": None,
            "website_artwork_id": web_id,
            "pdf_artwork": None,
            "website_artwork": web_art,
            "matched_fields": matched_fields,
            "mismatched_fields": mismatched_fields,
            "unavailable_fields": unavailable_fields,
            "field_comparisons": field_comparisons,
        })

    return {
        "summary": {
            "total_pdf_artworks": len(pdf_artworks),
            "total_website_artworks": len(website_artworks),
            "matched_count": matched_count,
            "mismatched_count": mismatched_count,
            "missing_from_website_count": missing_from_website_count,
            "missing_from_pdf_count": missing_from_pdf_count,
        },
        "matches": matches_by_pdf_id,
        "comparisons": comparisons,
    }