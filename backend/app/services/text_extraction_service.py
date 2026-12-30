import re

from ..utils.text_utils import clean_text


def _normalise_for_dedupe(value):
    return re.sub(r"\s+", " ", (value or "")).strip().casefold()


def _block_text(block):
    """Read either a PyMuPDF text block or an OCR word/line block."""
    if block.get("text"):
        return clean_text(block.get("text", ""))

    lines = []
    for line in block.get("lines", []):
        spans = line.get("spans", [])
        line_text = "".join(span.get("text", "") for span in spans).strip()
        if line_text:
            lines.append(line_text)
    return clean_text("\n".join(lines))


def extract_page_text(page):
    """Return combined native/OCR text while preserving readable line breaks."""
    text = page.get("text", "") or ""
    if text.strip():
        return clean_text(text)

    # Backward-compatible fallback for callers that provide blocks only.
    all_blocks = list(page.get("blocks", []) or []) + list(page.get("ocr_blocks", []) or [])
    return clean_text("\n".join(_block_text(block) for block in all_blocks if _block_text(block)))


def build_text_units(pages):
    """Build coordinate-aware text units from native PDF and OCR blocks.

    Native text blocks are retained. OCR blocks are added as well, with exact
    duplicate lines suppressed so OCR does not duplicate selectable PDF text.
    Both sources retain their bounding boxes for downstream layout matching.
    """
    units = []
    for page in pages:
        blocks = []
        seen_text = set()

        native_blocks = page.get("blocks", []) or []
        ocr_blocks = page.get("ocr_blocks", []) or []
        combined = [("native", block) for block in native_blocks]
        combined.extend(("ocr", block) for block in ocr_blocks)

        for block_index, (source, block) in enumerate(combined):
            if source == "native" and block.get("type", 0) != 0:
                continue
            text = _block_text(block)
            if not text:
                continue

            # OCR often repeats native text. Avoid adding exact duplicate lines
            # while keeping blocks whose text differs or adds missing details.
            key = _normalise_for_dedupe(text)
            if key in seen_text:
                continue
            seen_text.add(key)

            lines = text.splitlines()
            blocks.append({
                "block_index": block_index,
                "text": text,
                "bbox": block.get("bbox"),
                "lines": lines,
                "source": source,
                "confidence": block.get("confidence"),
            })

        blocks.sort(key=lambda item: (
            (item.get("bbox") or [0, 0, 0, 0])[1],
            (item.get("bbox") or [0, 0, 0, 0])[0],
        ))

        units.append({
            "page_number": page.get("page_number"),
            "width": page.get("width"),
            "height": page.get("height"),
            "text": extract_page_text(page),
            "blocks": blocks,
            "is_scanned": bool(page.get("is_scanned")),
            "ocr_performed": bool(page.get("ocr_performed")),
        })
    return units
