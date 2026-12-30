import logging
import re

import fitz

from .ocr_service import ocr_page_data
from ..core.config import OCR_ENABLED, OCR_LANG

_NATIVE_META_RE = re.compile(
    r"(?:\d+(?:[.,]\d+)?\s*[x×]\s*\d+|(?:US|USD|CA|AU|HK|NZ|SG|GBP|EUR|CHF)?\s*[$€£¥]\s*\d)",
    re.I,
)


logger = logging.getLogger(__name__)


def _normalise_line(value):
    """Normalise a line only for duplicate comparison."""
    return re.sub(r"\s+", " ", (value or "")).strip().casefold()


def _unique_combined_text(native_text, ocr_text):
    """Keep native text and append OCR lines not already present."""
    native_lines = [
        line.strip()
        for line in (native_text or "").splitlines()
        if line.strip()
    ]

    seen = {_normalise_line(line) for line in native_lines}
    merged = list(native_lines)

    for line in (ocr_text or "").splitlines():
        line = line.strip()
        key = _normalise_line(line)

        if key and key not in seen:
            merged.append(line)
            seen.add(key)

    return "\n".join(merged)


def _image_area_ratio(page, image_blocks):
    """Estimate the area occupied by raster images."""
    page_area = float(page.rect.width * page.rect.height)

    if page_area <= 0:
        return 0.0

    total = 0.0

    for block in image_blocks:
        bbox = block.get("bbox") or []

        if len(bbox) < 4:
            continue

        width = max(0.0, float(bbox[2]) - float(bbox[0]))
        height = max(0.0, float(bbox[3]) - float(bbox[1]))

        total += width * height

    return min(1.0, total / page_area)


def _should_run_ocr(page_info: dict, is_digital_native_catalog: bool) -> bool:
    """Decide whether a PDF page needs OCR based on page and catalog signals."""
    if not OCR_ENABLED or page_info["has_native_meta"]:
        return False

    if is_digital_native_catalog:
        if not page_info["scanned"]:
            return False
        # Single full-bleed photographic plates in native catalogs do not hold text captions.
        if page_info["image_count"] == 1 and page_info["image_ratio"] >= 0.85:
            return False
        return True

    image_heavy = (
        (page_info["image_ratio"] >= 0.08 and page_info["native_char_count"] < 400)
        or (page_info["has_image_blocks"] and page_info["native_char_count"] < 250)
    )
    return bool(
        page_info["scanned"]
        or image_heavy
        or page_info["native_char_count"] < 120
    )


def analyze_pdf(path):
    """
    Extract native PDF text and OCR text.

    OCR is skipped for pages that already expose native artwork metadata or
    belong to digital-native catalogs where zero-text pages are full-bleed plates.
    """
    doc = fitz.open(path)

    if doc.is_encrypted:
        doc.close()
        raise ValueError(
            "The PDF is password-protected. Please upload an unlocked PDF."
        )

    raw_pages = []
    pages = []

    try:
        for index, page in enumerate(doc):
            native_text = page.get_text("text") or ""
            raw_blocks = page.get_text("dict").get("blocks", [])

            text_blocks = [
                block
                for block in raw_blocks
                if block.get("type", 0) == 0
                and block.get("lines")
            ]

            image_blocks = [
                block
                for block in raw_blocks
                if block.get("type") == 1
            ]

            images = page.get_images(full=True)
            image_ratio = _image_area_ratio(page, image_blocks)
            native_char_count = len(native_text.strip())
            scanned = (
                native_char_count < 35
                and bool(images or image_blocks)
            )

            raw_pages.append({
                "index": index,
                "width": float(page.rect.width),
                "height": float(page.rect.height),
                "rotation": int(page.rotation),
                "native_text": native_text,
                "text_blocks": text_blocks,
                "image_blocks": image_blocks,
                "has_image_blocks": bool(image_blocks),
                "image_count": len(images),
                "image_ratio": image_ratio,
                "native_char_count": native_char_count,
                "has_native_meta": bool(_NATIVE_META_RE.search(native_text)),
                "scanned": scanned,
            })

        total_pages = len(raw_pages)
        native_meta_pages = sum(1 for item in raw_pages if item["has_native_meta"])
        native_text_pages = sum(1 for item in raw_pages if item["native_char_count"] >= 35)
        is_digital_native_catalog = (
            native_meta_pages >= 2
            and native_text_pages >= 3
            and (native_text_pages / max(1, total_pages)) >= 0.35
        )

        for item in raw_pages:
            index = item["index"]
            should_ocr = _should_run_ocr(item, is_digital_native_catalog)

            ocr_result = {
                "text": "",
                "blocks": [],
            }

            if should_ocr:
                try:
                    result = ocr_page_data(
                        doc[index],
                        OCR_LANG,
                    )

                    if isinstance(result, dict):
                        ocr_result = {
                            "text": result.get("text", "") or "",
                            "blocks": result.get("blocks", []) or [],
                        }
                    elif isinstance(result, str):
                        ocr_result = {
                            "text": result,
                            "blocks": [],
                        }

                except Exception as exc:
                    logger.warning(
                        "OCR failed on page %d: %s",
                        index + 1,
                        exc,
                    )

            ocr_text = ocr_result["text"]
            ocr_blocks = ocr_result["blocks"]

            combined_text = _unique_combined_text(
                item["native_text"],
                ocr_text,
            )

            pages.append({
                "page_number": index + 1,
                "width": item["width"],
                "height": item["height"],
                "rotation": item["rotation"],

                "text": combined_text,
                "native_text": item["native_text"],
                "ocr_text": ocr_text,

                "blocks": item["text_blocks"],
                "ocr_blocks": ocr_blocks,

                "image_blocks": item["image_blocks"],
                "image_count": item["image_count"],
                "image_area_ratio": item["image_ratio"],

                "is_scanned": item["scanned"],
                "ocr_performed": bool(should_ocr),
            })

    finally:
        doc.close()

    return pages
