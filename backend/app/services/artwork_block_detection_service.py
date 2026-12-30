"""Coordinate-aware detection of individual artwork text regions.

The detector is deliberately layout-driven and PDF-agnostic. It does not contain
artist names, artwork titles, page numbers, or event-specific rules.
"""
from __future__ import annotations

import re
from typing import Any

_YEAR = re.compile(r"^(?:18|19|20)\d{2}(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2}))?$")
_FIELD = re.compile(
    r"^\s*(?:artist|title|artwork|work|medium|materials?|technique|support|"
    r"dimensions?|size|year|date|price|signed|signature)\s*[:：-]",
    re.I,
)
_METADATA = re.compile(
    r"(?:\b(?:medium|materials?|technique|support|dimensions?|size|price|"
    r"signed|signature)\b|(?:(?:US|USD|CA|AU|HK|NZ|SG|GBP|EUR|CHF)\s*)?[$€£¥]\s*\d|"
    r"\b(?:price\s+(?:on|upon)\s+request|p\.?\s*o\.?\s*r\.?)\b|\d+(?:\.\d+)?\s*[x×]\s*\d|"
    r"\b(?:(?:available\s+in\s+)?various\s+sizes(?:\s+available)?|sizes?\s+available\s+on\s+request|"
    r"variable\s+dimensions?|dimensions?\s*(?::|-)?\s*variable)\b)",
    re.I,
)
_PRICE_LINE_RE = re.compile(
    r"(?:(?:US|USD|CA|AU|HK|NZ|SG|GBP|EUR|CHF)\s*)?(?:[$€£¥]\s*\d[\d,.]*(?:\s?(?:k|m))?|\d[\d,.]*\s?(?:USD|EUR|GBP|CHF)\b)|"
    r"\b(?:USD|EUR|GBP|INR|CAD|AUD|CHF)\s+\d[\d,.]*(?:\s?(?:k|m))?\b|"
    r"\b(?:price\s+(?:on|upon)\s+request|p\.?\s*o\.?\s*r\.?|sold)\b",
    re.I,
)
_INV_CODE_LINE_RE = re.compile(r"^\((?:[A-Z]{2,}[A-Z0-9_-]*\d+[A-Z0-9_-]*|[A-Z]\d{3,}[A-Z0-9_-]*)\)$")
_PAGE_NUMBER_LINE_RE = re.compile(r"^page\s+\d+(?:\s+of\s+\d+)?$", re.I)
_HEADLESS_META_START_RE = re.compile(
    r"^(?:\d+(?:[.,]\d+)?(?:\s+\d+\s*[⁄/]\s*\d+|\s*[⁄/]\s*\d+)?\s*[x×]|"
    r"(?:oil|acrylic|watercolou?r|gouache|ink|pencil|charcoal|pastel|graphite|"
    r"bronze|marble|carved|wood|marquetry|flocked|ceramic|earthenware|"
    r"gelatin|silver|pigment|archival|(?:analoge?\s+)?photograph(?:y|s)?|photogram|"
    r"inkjet|screenprint|lithograph|etching|monoprint|mixed\s+media|collage|"
    r"copper|aluminum|aluminium|stainless|fiberglass|dyes?)\b)",
    re.I,
)
_DETAIL = re.compile(r"\b(?:detail|installation view|gallery view)\b", re.I)
_PROVENANCE_BLOCK_RE = re.compile(
    r"^(?:provenance|exhibited|exhibition\s+history|literature|bibliography|certificate|archives?)\b",
    re.I,
)


def _bbox(item: dict[str, Any]) -> tuple[float, float, float, float] | None:
    box = item.get("bbox")
    if not box or len(box) < 4:
        return None
    try:
        x0, y0, x1, y1 = map(float, box[:4])
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1, y1
    except (TypeError, ValueError):
        return None


def _join_spans(spans: list[Any]) -> str:
    """Join PDF spans on the same line without splitting touching glyph spans."""
    parts: list[str] = []
    prev_box: tuple[float, float, float, float] | None = None
    for span in spans:
        if not isinstance(span, dict):
            continue
        text = str(span.get("text") or "")
        if not text:
            continue
        span_box = _bbox({"bbox": span.get("bbox")})
        if parts:
            gap = (span_box[0] - prev_box[2]) if (prev_box and span_box) else None
            needs_space = (
                not parts[-1][-1].isspace()
                and not text[0].isspace()
                and (gap is None or gap > 1.0)
            )
            if needs_space:
                parts.append(" ")
        parts.append(text)
        if span_box:
            prev_box = span_box
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _text(item: dict[str, Any]) -> str:
    # PyMuPDF's `get_text("dict")` stores text under nested lines/spans.
    # Some callers/tests also provide a plain `text` field.
    direct = str(item.get("text") or "").strip()
    if direct:
        return re.sub(r"\s+", " ", direct).strip()

    flattened = []
    for line in item.get("lines") or []:
        if not isinstance(line, dict):
            continue
        line_text = _join_spans(line.get("spans") or [])
        if line_text:
            flattened.append(line_text)
    return " ".join(flattened).strip()


def _line_items(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Return line-level items, retaining source coordinates when available."""
    source = page.get("blocks") or []
    lines: list[dict[str, Any]] = []
    for block in source:
        if not isinstance(block, dict):
            continue
        raw = _text(block)
        box = _bbox(block)
        if not raw or not box:
            continue

        nested_lines = block.get("lines") or []
        if nested_lines:
            for nested in nested_lines:
                if not isinstance(nested, dict):
                    continue
                nested_text = _join_spans(nested.get("spans") or [])
                nested_box = _bbox({"bbox": nested.get("bbox")})
                if nested_text and nested_box:
                    lines.append({"text": nested_text, "bbox": nested_box})
            continue

        # Plain-text blocks may contain multiple lines without line-level boxes.
        parts = [p.strip() for p in str(block.get("text") or "").splitlines() if p.strip()]
        if len(parts) <= 1:
            lines.append({"text": raw, "bbox": box})
            continue
        x0, y0, x1, y1 = box
        step = (y1 - y0) / len(parts)
        for i, part in enumerate(parts):
            lines.append({
                "text": re.sub(r"\s+", " ", part).strip(),
                "bbox": (x0, y0 + i * step, x1, y0 + (i + 1) * step),
            })
    # OCR blocks supplement native text; deduplicate only against native lines
    # so repeated artist/medium lines across multiple stacked OCR entries remain distinct.
    native_keys = {x["text"].casefold() for x in lines}
    for block in page.get("ocr_blocks") or []:
        if not isinstance(block, dict):
            continue
        raw, box = _text(block), _bbox(block)
        if not raw or not box:
            continue
        key = raw.casefold()
        if key not in native_keys:
            lines.append({"text": raw, "bbox": box})
    raw_lines = sorted(lines, key=lambda x: (x["bbox"][1], x["bbox"][0]))
    page_height = float(page.get("height") or 0)
    if page_height > 0 and len(raw_lines) > 1:
        raw_lines = [
            ln for ln in raw_lines
            if not (
                re.fullmatch(r"\d{1,4}", ln["text"].strip())
                and (ln["bbox"][3] <= page_height * 0.05 or ln["bbox"][1] >= page_height * 0.95)
            )
        ]
    return raw_lines


def _split_columns(
    lines: list[dict[str, Any]],
    page_width: float,
    depth: int = 0,
) -> list[list[dict[str, Any]]]:
    """Separate clearly distinct columns; retain a single column for flowing layouts."""
    if len(lines) < 4:
        return [lines] if lines else []
    centers = sorted((x["bbox"][0] + x["bbox"][2]) / 2 for x in lines)
    # A large persistent horizontal gap is evidence of separate columns.
    threshold = max(42.0, page_width * 0.11)
    gaps = sorted(
        ((centers[i + 1] - centers[i], i) for i in range(len(centers) - 1)),
        reverse=True,
    )
    for gap_size, idx in gaps:
        if gap_size < threshold:
            break
        cut = (centers[idx] + centers[idx + 1]) / 2
        left, right = [], []
        for line in lines:
            cx = (line["bbox"][0] + line["bbox"][2]) / 2
            (left if cx < cut else right).append(line)
        if not left or not right:
            continue
        # A true column split has an actual horizontal gutter rather than
        # right-aligned or centered lines whose bounding boxes overlap horizontally.
        gutter = min(line["bbox"][0] for line in right) - max(line["bbox"][2] for line in left)
        min_x0_shift = min(line["bbox"][0] for line in right) - min(line["bbox"][0] for line in left)
        if page_width:
            if min(len(left), len(right)) == 1:
                if gutter < 8.0:
                    continue
            elif gutter < 4.0 or min_x0_shift < threshold:
                continue
        # Separate an isolated non-metadata margin badge (e.g. a far-left "video" tag)
        # sitting beside a distant caption column so it does not merge into title/medium.
        if min(len(left), len(right)) == 1:
            singleton = left[0] if len(left) == 1 else right[0]
            others = right if len(left) == 1 else left
            s_text = singleton["text"].strip()
            s_y0, s_y1 = singleton["bbox"][1], singleton["bbox"][3]
            overlaps_vertically = any(
                min(s_y1, o["bbox"][3]) > max(s_y0, o["bbox"][1]) - 4.0
                for o in others
            )
            if (
                overlaps_vertically
                and len(s_text) <= 20
                and len(s_text.split()) <= 2
                and not _METADATA.search(s_text)
                and gutter >= max(100.0, page_width * 0.15)
            ):
                if depth < 2:
                    return _split_columns(left, page_width, depth + 1) + _split_columns(right, page_width, depth + 1)
                return [left, right]
            continue
        # Only accept a split if both sides contain enough text evidence.
        if min(len(left), len(right)) >= 2:
            if depth < 2:
                return _split_columns(left, page_width, depth + 1) + _split_columns(right, page_width, depth + 1)
            return [left, right]
    return [lines]


def detect_artwork_blocks(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Detect candidate artwork text regions within a PDF page.

    Year/title anchors and vertical gaps split multiple records. Metadata-only
    regions are retained only when they contain enough catalogue evidence.
    """
    lines = _line_items(page)
    if not lines:
        return []

    width = float(page.get("width") or 0)
    columns = _split_columns(lines, width) if width else [lines]
    result: list[dict[str, Any]] = []

    for column in columns:
        column.sort(key=lambda x: (x["bbox"][1], x["bbox"][0]))
        current: list[dict[str, Any]] = []
        for line in column:
            txt = line["text"]
            y0 = line["bbox"][1]
            if current:
                prev = current[-1]
                prev_y1 = prev["bbox"][3]
                gap = y0 - prev_y1
                # A large vertical gap usually separates adjacent catalogue entries.
                if gap > max(34.0, float(page.get("height") or 800) * 0.045):
                    result.append(_make_block(current))
                    current = []
            current.append(line)
        if current:
            result.append(_make_block(current))

    # Split long text regions at end-of-entry markers, or fall back to standalone year anchors.
    refined: list[dict[str, Any]] = []
    for block in result:
        rows = [row for row in block["lines"] if not _PAGE_NUMBER_LINE_RE.fullmatch(row["text"].strip())]
        if not rows:
            continue
        split_blocks = _split_multi_entry_rows(rows)
        if split_blocks:
            refined.extend(split_blocks)
            continue
        anchors = [i for i, row in enumerate(rows) if _YEAR.fullmatch(row["text"].strip("() "))]
        if len(anchors) > 1:
            start = 0
            for anchor in anchors[1:]:
                # Keep the title/year pair together by splitting at the start of
                # the next caption only when a clear gap or new title-like line exists.
                if anchor - start >= 3:
                    refined.append(_make_block(rows[start:anchor]))
                    start = anchor - 1
            refined.append(_make_block(rows[start:]))
        else:
            refined.append(_make_block(rows))

    # Fallback: merge split header (artist/title above image) with headless metadata below image.
    merged_refined: list[dict[str, Any]] = []
    idx = 0
    while idx < len(refined):
        curr = refined[idx]
        if (
            idx + 1 < len(refined)
            and 1 <= len(curr["lines"]) <= 4
            and not _METADATA.search(curr["text"])
            and not _DETAIL.search(curr["text"])
            and len(curr["text"]) <= 180
        ):
            nxt = refined[idx + 1]
            nxt_first = nxt["lines"][0]["text"].strip() if nxt.get("lines") else ""
            same_column = abs(curr["bbox"][0] - nxt["bbox"][0]) < 50.0
            if _METADATA.search(nxt["text"]) and _HEADLESS_META_START_RE.match(nxt_first) and same_column:
                merged_refined.append(_make_block(curr["lines"] + nxt["lines"]))
                idx += 2
                continue
        merged_refined.append(curr)
        idx += 1

    valid = []
    for block in merged_refined:
        text = block["text"]
        low = text.casefold()
        if not text or _DETAIL.search(text):
            continue
        if len(text) < 12:
            continue
        if not (_METADATA.search(text) or any(_YEAR.fullmatch(x["text"]) for x in block["lines"])):
            continue
        # Exclude obvious web/footer and contact fragments.
        if "http://" in low or "https://" in low or "@" in low:
            continue
        first_line = block["lines"][0]["text"].strip() if block.get("lines") else ""
        if (
            _PROVENANCE_BLOCK_RE.match(first_line)
            and not _PRICE_LINE_RE.search(text)
            and not re.search(r"\d+(?:[.,]\d+)?\s*[x×]\s*\d", text)
        ):
            continue
        valid.append(block)
    return valid


_BANNER_HEADER_RE = re.compile(
    r"^(?:checklist|group\s+exhibition|solo\s+exhibition|price\s+list)\b",
    re.I,
)


def _trim_leading_prose_lines(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop leading press-release/banner prose before an indented artwork caption."""
    for idx in range(1, len(rows)):
        prev_x0 = rows[idx - 1]["bbox"][0]
        curr_x0 = rows[idx]["bbox"][0]
        if curr_x0 - prev_x0 > 60.0:
            prefix = " ".join(r["text"] for r in rows[:idx])
            if len(prefix) > 120 or re.search(r"\b(?:press\s+release|for\s+full\s+details|presents)\b", prefix, re.I):
                return rows[idx:]

    # Fallback: strip leading checklist / exhibition banner lines when artwork lines follow.
    trim_idx = 0
    while trim_idx < len(rows) - 1:
        txt = rows[trim_idx]["text"].strip()
        if (
            _BANNER_HEADER_RE.match(txt)
            and not _METADATA.search(txt)
            and not _YEAR.fullmatch(txt.strip("()"))
        ):
            trim_idx += 1
        else:
            break
    if trim_idx > 0 and _METADATA.search("\n".join(r["text"] for r in rows[trim_idx:])):
        return rows[trim_idx:]
    return rows


_STATUS_SUFFIX_RE = re.compile(
    r"^[·•\-–—]?\s*(?:sold|on\s+hold|hold|reserved|unavailable|not\s+for\s+sale|p\.?\s*o\.?\s*r\.?)$",
    re.I,
)


def _split_multi_entry_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split stacked artwork entries ending on price or standalone inventory code lines."""
    chunks: list[list[dict[str, Any]]] = []
    start = 0
    i = 0
    while i < len(rows):
        txt = rows[i]["text"].strip()
        is_price_end = bool(_PRICE_LINE_RE.search(txt))
        is_code_end = False
        if _INV_CODE_LINE_RE.fullmatch(txt):
            nxt_txt = rows[i + 1]["text"].strip() if i + 1 < len(rows) else ""
            if nxt_txt and not (
                _PRICE_LINE_RE.search(nxt_txt)
                or re.match(r"^(?:edition|unique)\b", nxt_txt, re.I)
                or re.search(r"\d+(?:\.\d+)?\s*[x×]\s*\d", nxt_txt)
            ):
                is_code_end = True
        if (is_price_end or is_code_end) and i > start:
            # Keep an inline/adjacent trailing status badge (e.g. "· Sold" beside "$1,200")
            # attached to its price line rather than orphaning it onto the next entry.
            while i + 1 < len(rows):
                nxt = rows[i + 1]
                if not _STATUS_SUFFIX_RE.match(nxt["text"].strip()):
                    break
                cur_y0, cur_y1 = rows[i]["bbox"][1], rows[i]["bbox"][3]
                nxt_y0, nxt_y1 = nxt["bbox"][1], nxt["bbox"][3]
                same_visual_row = min(cur_y1, nxt_y1) > max(cur_y0, nxt_y0) - 3.0
                close_below = 0.0 <= nxt_y0 - cur_y1 <= 8.0
                if same_visual_row or close_below:
                    i += 1
                else:
                    break
            chunks.append(rows[start:i + 1])
            start = i + 1
        i += 1
    if not chunks:
        return []
    if start < len(rows):
        tail = rows[start:]
        tail_text = "\n".join(r["text"] for r in tail)
        if _METADATA.search(tail_text):
            chunks.append(tail)
        else:
            chunks[-1].extend(tail)

    cleaned_chunks = [_trim_leading_prose_lines(c) for c in chunks if c]
    meta_chunks = [c for c in cleaned_chunks if _METADATA.search("\n".join(r["text"] for r in c))]
    if len(meta_chunks) < 2:
        return []
    return [_make_block(c) for c in meta_chunks]


def _make_block(lines: list[dict[str, Any]]) -> dict[str, Any]:
    x0 = min(x["bbox"][0] for x in lines)
    y0 = min(x["bbox"][1] for x in lines)
    x1 = max(x["bbox"][2] for x in lines)
    y1 = max(x["bbox"][3] for x in lines)
    return {
        "text": "\n".join(x["text"] for x in lines),
        "lines": lines,
        "bbox": [x0, y0, x1, y1],
    }
