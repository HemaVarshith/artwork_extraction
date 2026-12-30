from __future__ import annotations

from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
import re
import unicodedata
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from .artwork_extraction_service import (
    _get_inventory_code,
    _merge_duplicate_records,
)


def _dct_matrix(n: int) -> np.ndarray:
    k = np.arange(n)[:, None]
    i = np.arange(n)[None, :]
    return np.cos(np.pi * (2 * i + 1) * k / (2 * n))


_DCT32 = _dct_matrix(32)

# Empirically calibrated thresholds from catalogue artwork image tests:
# - True duplicates (including resized, JPEG-recompressed, and brightness-shifted
#   versions of the same artwork) achieve score >= 0.97, pHash >= 0.93, dHash >= 0.95,
#   ZNCC >= 0.99, and opponent-color correlation >= 0.99.
# - Distinct artworks from the same series ("El horizonte de una memoria") score
#   around 0.34–0.62 with pHash <= 0.75, dHash <= 0.67, and color_corr <= 0.01.
DUPLICATE_SCORE_THRESHOLD = 0.90
DUPLICATE_PHASH_THRESHOLD = 0.85
DUPLICATE_DHASH_THRESHOLD = 0.85
DUPLICATE_ZNCC_THRESHOLD = 0.90
DUPLICATE_COLOR_THRESHOLD = 0.70

UNCERTAIN_SCORE_THRESHOLD = 0.78
UNCERTAIN_PHASH_THRESHOLD = 0.75
UNCERTAIN_ZNCC_THRESHOLD = 0.80
UNCERTAIN_COLOR_THRESHOLD = 0.55

MAX_ASPECT_RATIO_DIFF = 0.25


def _normalize_metadata_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = re.sub(r"[^a-z0-9]+", " ", text.casefold())
    return re.sub(r"\s+", " ", text).strip()


def _normalize_year(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"[–—]", "-", text)
    text = re.sub(r"\bn\.?\s*d\.?\b", "nd", text)
    return re.sub(r"[^a-z0-9-]+", "", text).strip()


def _extract_dimensions_text(record: dict[str, Any]) -> str:
    dims = record.get("dimensions")
    if isinstance(dims, dict):
        original = dims.get("original")
        if original and str(original).strip():
            return str(original).strip()
        parts = [str(dims.get(k)).strip() for k in ("height", "width", "depth") if dims.get(k)]
        if parts:
            unit = str(dims.get("unit") or "").strip()
            return " x ".join(parts) + (f" {unit}" if unit else "")
        return ""
    return str(dims or "").strip()


def _normalize_dimensions(value: str) -> str:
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


def _extract_primary_numeric_signature(dim_text: str) -> str:
    norm = _normalize_dimensions(dim_text)
    if not norm:
        return ""
    match = re.search(
        r"(\d+(?:\.\d+)?(?:\s+\d+/\d+)?)\s*x\s*(\d+(?:\.\d+)?(?:\s+\d+/\d+)?)"
        r"(?:\s*x\s*(\d+(?:\.\d+)?(?:\s+\d+/\d+)?))?\s*(cm|mm|m|in)?",
        norm,
    )
    if not match:
        return norm
    parts = [re.sub(r"\s+", "", match.group(1)), re.sub(r"\s+", "", match.group(2))]
    if match.group(3):
        parts.append(re.sub(r"\s+", "", match.group(3)))
    unit = match.group(4) or ""
    return "x".join(parts) + unit


def _normalize_price(value: Any) -> tuple[str | None, str | None]:
    raw = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not raw:
        return None, None
    currency_match = re.search(r"(USD|EUR|GBP|INR|CAD|AUD|CHF|[$€£¥])", raw, re.I)
    currency_map = {"$": "usd", "€": "eur", "£": "gbp", "¥": "jpy"}
    currency = None
    if currency_match:
        tok = currency_match.group(1)
        currency = currency_map.get(tok, tok.casefold())
    num_match = re.search(r"(\d[\d,]*(?:\.\d+)?)", raw)
    number = None
    if num_match:
        number = num_match.group(1).replace(",", "")
        if "." in number:
            number = number.rstrip("0").rstrip(".")
    return currency, number


def _text_fields_match(a: str, b: str, threshold: float = 0.88) -> bool:
    if a == b:
        return True
    if not a or not b:
        return True
    if a in b or b in a:
        return True
    return SequenceMatcher(None, a, b).ratio() >= threshold


def are_metadata_candidates(existing: dict[str, Any], incoming: dict[str, Any]) -> tuple[bool, str]:
    """
    Stage 1: Identify whether two artwork records are potential duplicates
    based on normalized metadata. Never deletes or merges records on its own.
    """
    inv_a = _get_inventory_code(existing)
    inv_b = _get_inventory_code(incoming)
    if inv_a and inv_b and inv_a != inv_b:
        return False, "different_inventory_code"

    title_a = _normalize_metadata_text(existing.get("artwork_title"))
    title_b = _normalize_metadata_text(incoming.get("artwork_title"))
    if title_a and title_b:
        if title_a != title_b and SequenceMatcher(None, title_a, title_b).ratio() < 0.90:
            return False, "different_title"
    elif not (inv_a and inv_b and inv_a == inv_b):
        return False, "missing_title"

    artist_a = _normalize_metadata_text(existing.get("artist_name"))
    artist_b = _normalize_metadata_text(incoming.get("artist_name"))
    if artist_a and artist_b and not _text_fields_match(artist_a, artist_b, threshold=0.85):
        return False, "different_artist"

    medium_a = _normalize_metadata_text(existing.get("medium"))
    medium_b = _normalize_metadata_text(incoming.get("medium"))
    if medium_a and medium_b and not _text_fields_match(medium_a, medium_b, threshold=0.85):
        return False, "different_medium"

    year_a = _normalize_year(existing.get("year_created"))
    year_b = _normalize_year(incoming.get("year_created"))
    if year_a and year_b and year_a != year_b:
        return False, "different_year"

    dim_a = _extract_dimensions_text(existing)
    dim_b = _extract_dimensions_text(incoming)
    if dim_a and dim_b:
        norm_dim_a = _normalize_dimensions(dim_a)
        norm_dim_b = _normalize_dimensions(dim_b)
        sig_a = _extract_primary_numeric_signature(dim_a)
        sig_b = _extract_primary_numeric_signature(dim_b)
        if norm_dim_a != norm_dim_b and sig_a != sig_b and not (norm_dim_a in norm_dim_b or norm_dim_b in norm_dim_a):
            return False, "different_dimensions"

    curr_a, num_a = _normalize_price(existing.get("price"))
    curr_b, num_b = _normalize_price(incoming.get("price"))
    if num_a and num_b:
        if num_a != num_b:
            return False, "different_price"
        if curr_a and curr_b and curr_a != curr_b:
            return False, "different_currency"

    return True, "metadata_candidate"


def _resolve_artwork_image_path(artwork: dict[str, Any], image_dir: Path | None) -> Path | None:
    primary = artwork.get("primary_image")
    if not primary or not isinstance(primary, str):
        return None

    direct = Path(primary)
    if direct.is_file():
        return direct

    if image_dir is not None:
        candidate = image_dir / Path(primary).name
        if candidate.is_file():
            return candidate

    return None


def normalize_pil_image(raw: Image.Image) -> Image.Image:
    """Normalize EXIF orientation and transparency to an RGB PIL Image."""
    transposed = ImageOps.exif_transpose(raw)
    if transposed.mode in ("RGBA", "LA") or (
        transposed.mode == "P" and "transparency" in transposed.info
    ):
        rgba = transposed.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        return background
    return transposed.convert("RGB")


def _load_normalized_image(image_path: Path) -> Image.Image | None:
    """Load and normalize an image in memory without modifying the stored file."""
    try:
        with Image.open(image_path) as raw:
            return normalize_pil_image(raw)
    except Exception:
        return None


def load_normalized_image_from_bytes(data: bytes) -> Image.Image | None:
    """Load and normalize an image from raw bytes in memory."""
    if not data:
        return None
    try:
        with Image.open(BytesIO(data)) as raw:
            return normalize_pil_image(raw)
    except Exception:
        return None


def _compute_phash(image: Image.Image) -> np.ndarray:
    gray = np.asarray(
        image.convert("L").resize((32, 32), Image.Resampling.LANCZOS),
        dtype=np.float64,
    )
    dct = _DCT32 @ gray @ _DCT32.T
    low = dct[:8, :8].flatten()[1:]
    return low > np.median(low)


def _compute_dhash(image: Image.Image) -> np.ndarray:
    gray = np.asarray(
        image.convert("L").resize((9, 8), Image.Resampling.LANCZOS),
        dtype=np.float64,
    )
    return (gray[:, 1:] > gray[:, :-1]).flatten()


def _compute_zncc(image_a: Image.Image, image_b: Image.Image) -> float:
    a = np.asarray(
        image_a.convert("L").resize((64, 64), Image.Resampling.LANCZOS),
        dtype=np.float64,
    ).flatten()
    b = np.asarray(
        image_b.convert("L").resize((64, 64), Image.Resampling.LANCZOS),
        dtype=np.float64,
    ).flatten()
    std_a, std_b = float(a.std()), float(b.std())
    if std_a < 1e-3 or std_b < 1e-3:
        return max(0.0, 1.0 - float(np.mean(np.abs(a - b)) / 255.0))
    corr = float(np.dot((a - a.mean()) / std_a, (b - b.mean()) / std_b) / len(a))
    return max(0.0, min(1.0, corr))


def _compute_edge_similarity(image_a: Image.Image, image_b: Image.Image) -> float:
    a = np.asarray(
        image_a.convert("L").resize((64, 64), Image.Resampling.LANCZOS),
        dtype=np.float64,
    )
    b = np.asarray(
        image_b.convert("L").resize((64, 64), Image.Resampling.LANCZOS),
        dtype=np.float64,
    )
    grad_a = np.hypot(np.diff(a, axis=0)[:, :-1], np.diff(a, axis=1)[:-1, :]).flatten()
    grad_b = np.hypot(np.diff(b, axis=0)[:, :-1], np.diff(b, axis=1)[:-1, :]).flatten()
    norm_a, norm_b = float(np.linalg.norm(grad_a)), float(np.linalg.norm(grad_b))
    if norm_a < 1e-3 and norm_b < 1e-3:
        return 1.0
    if norm_a < 1e-3 or norm_b < 1e-3:
        return 0.0
    return max(0.0, min(1.0, float(np.dot(grad_a, grad_b) / (norm_a * norm_b))))


def _compute_color_similarity(image_a: Image.Image, image_b: Image.Image) -> float:
    """Brightness-invariant opponent-color cosine similarity."""
    def opponent(arr: np.ndarray) -> np.ndarray:
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        return np.stack([r - g, 0.5 * (r + g) - b], axis=-1).flatten()

    arr_a = np.asarray(image_a.resize((64, 64), Image.Resampling.LANCZOS), dtype=np.float64)
    arr_b = np.asarray(image_b.resize((64, 64), Image.Resampling.LANCZOS), dtype=np.float64)
    opp_a, opp_b = opponent(arr_a), opponent(arr_b)
    norm_a, norm_b = float(np.linalg.norm(opp_a)), float(np.linalg.norm(opp_b))
    if norm_a < 1e-3 and norm_b < 1e-3:
        return 1.0
    if norm_a < 1e-3 or norm_b < 1e-3:
        return 0.0
    return max(0.0, min(1.0, float(np.dot(opp_a, opp_b) / (norm_a * norm_b))))


def compare_pil_images(image_a: Image.Image | None, image_b: Image.Image | None) -> dict[str, Any]:
    """Compare two normalized PIL images and return similarity decision and metrics."""
    if image_a is None or image_b is None:
        return {"decision": "missing_image", "confidence": 0.0}

    ar_a = image_a.width / max(image_a.height, 1)
    ar_b = image_b.width / max(image_b.height, 1)
    aspect_diff = abs(ar_a - ar_b) / max(ar_a, ar_b, 1e-6)
    if aspect_diff > MAX_ASPECT_RATIO_DIFF:
        return {
            "decision": "different",
            "confidence": 0.0,
            "aspect_diff": round(aspect_diff, 4),
        }

    phash_sim = 1.0 - float(np.mean(_compute_phash(image_a) != _compute_phash(image_b)))
    dhash_sim = 1.0 - float(np.mean(_compute_dhash(image_a) != _compute_dhash(image_b)))
    zncc_sim = _compute_zncc(image_a, image_b)
    edge_sim = _compute_edge_similarity(image_a, image_b)
    color_sim = _compute_color_similarity(image_a, image_b)

    score = (
        0.25 * phash_sim
        + 0.25 * dhash_sim
        + 0.20 * zncc_sim
        + 0.15 * edge_sim
        + 0.15 * color_sim
    )

    if (
        score >= DUPLICATE_SCORE_THRESHOLD
        and phash_sim >= DUPLICATE_PHASH_THRESHOLD
        and dhash_sim >= DUPLICATE_DHASH_THRESHOLD
        and zncc_sim >= DUPLICATE_ZNCC_THRESHOLD
        and color_sim >= DUPLICATE_COLOR_THRESHOLD
    ):
        decision = "duplicate"
    elif (
        score >= UNCERTAIN_SCORE_THRESHOLD
        and phash_sim >= UNCERTAIN_PHASH_THRESHOLD
        and zncc_sim >= UNCERTAIN_ZNCC_THRESHOLD
        and color_sim >= UNCERTAIN_COLOR_THRESHOLD
    ):
        decision = "uncertain"
    else:
        decision = "different"

    return {
        "decision": decision,
        "confidence": round(score, 4),
        "phash_similarity": round(phash_sim, 4),
        "dhash_similarity": round(dhash_sim, 4),
        "zncc_similarity": round(zncc_sim, 4),
        "edge_similarity": round(edge_sim, 4),
        "color_similarity": round(color_sim, 4),
        "aspect_diff": round(aspect_diff, 4),
    }


def compare_artwork_images(image_a_path: Path | None, image_b_path: Path | None) -> dict[str, Any]:
    """
    Stage 2: Compare two artwork images using perceptual hashing, normalized
    structural correlation, gradient edges, and brightness-invariant color.
    Returns a decision ('duplicate', 'different', 'uncertain', or 'missing_image')
    and confidence score without modifying the original image files.
    """
    if image_a_path is None or image_b_path is None:
        return {"decision": "missing_image", "confidence": 0.0}

    try:
        if image_a_path.resolve() == image_b_path.resolve():
            return {
                "decision": "duplicate",
                "confidence": 1.0,
                "phash_similarity": 1.0,
                "dhash_similarity": 1.0,
                "zncc_similarity": 1.0,
                "edge_similarity": 1.0,
                "color_similarity": 1.0,
                "aspect_diff": 0.0,
            }
    except Exception:
        pass

    image_a = _load_normalized_image(image_a_path)
    image_b = _load_normalized_image(image_b_path)
    return compare_pil_images(image_a, image_b)


def _flag_review(record: dict[str, Any], note: str, confidence: float | None = None) -> None:
    extra = record.setdefault("extra_metadata", {})
    extra["deduplication_review"] = True
    extra["deduplication_note"] = note
    if confidence is not None:
        extra["deduplication_image_confidence"] = confidence


def deduplicate_artworks(
    artworks: list[dict[str, Any]],
    image_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Two-stage deduplication:
    1. Identify metadata candidates.
    2. Compare actual artwork images before merging.
    Retains both records whenever images differ, are missing, or are uncertain.
    """
    retained: list[dict[str, Any]] = []

    for incoming in artworks:
        merged = False

        for existing in retained:
            is_candidate, _ = are_metadata_candidates(existing, incoming)
            if not is_candidate:
                continue

            path_existing = _resolve_artwork_image_path(existing, image_dir)
            path_incoming = _resolve_artwork_image_path(incoming, image_dir)

            # Case 4: Missing artwork image -> never discard or merge.
            if path_existing is None or path_incoming is None:
                _flag_review(
                    existing,
                    "Metadata matches another record; retained because an artwork image is missing.",
                )
                _flag_review(
                    incoming,
                    "Metadata matches another record; retained because an artwork image is missing.",
                )
                continue

            comparison = compare_artwork_images(path_existing, path_incoming)
            decision = comparison["decision"]

            # Case 1: Same metadata + same artwork image -> merge duplicate.
            if decision == "duplicate":
                _merge_duplicate_records(existing, incoming)
                extra = existing.setdefault("extra_metadata", {})
                extra["duplicate_verified_by_image"] = True
                extra["duplicate_image_confidence"] = comparison["confidence"]
                merged = True
                break

            # Case 5: Uncertain image similarity -> retain both and flag for review.
            if decision == "uncertain":
                note = (
                    f"Metadata matches another record and image similarity was inconclusive "
                    f"({round(comparison['confidence'] * 100)}%); both records retained for review."
                )
                _flag_review(existing, note, comparison["confidence"])
                _flag_review(incoming, note, comparison["confidence"])
                continue

            # Case 2: Same metadata + different artwork image -> retain both.
            if decision == "different":
                continue

            # Missing/unreadable fallback -> retain both.
            if decision == "missing_image":
                _flag_review(
                    existing,
                    "Metadata matches another record; retained because an artwork image could not be read.",
                )
                _flag_review(
                    incoming,
                    "Metadata matches another record; retained because an artwork image could not be read.",
                )

        if not merged:
            retained.append(incoming)

    return retained
