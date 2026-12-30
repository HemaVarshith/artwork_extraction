import logging
import shutil
from typing import Any

log = logging.getLogger(__name__)

_TESSERACT_AVAILABLE: bool | None = None
_EASYOCR_READERS: dict[tuple[str, ...], Any] = {}


def has_fast_native_tesseract() -> bool:
    """Return True only when a native tesseract binary appears usable."""
    if _TESSERACT_AVAILABLE is not None:
        return _TESSERACT_AVAILABLE
    return bool(shutil.which("tesseract"))


def _map_easyocr_langs(language: str) -> list[str]:
    mapping = {
        "eng": "en",
        "fra": "fr",
        "fre": "fr",
        "deu": "de",
        "ger": "de",
        "spa": "es",
        "ita": "it",
        "por": "pt",
    }
    langs = []
    for part in str(language or "eng").replace(",", "+").split("+"):
        code = part.strip().casefold()
        if not code:
            continue
        mapped = mapping.get(code, code[:2] if len(code) >= 2 else "en")
        if mapped not in langs:
            langs.append(mapped)
    return langs or ["en"]


def _get_easyocr_reader(language: str):
    key = tuple(_map_easyocr_langs(language))
    if key in _EASYOCR_READERS:
        return _EASYOCR_READERS[key]
    import easyocr

    try:
        reader = easyocr.Reader(list(key), gpu=True, verbose=False)
    except Exception:
        reader = easyocr.Reader(list(key), gpu=False, verbose=False)
    _EASYOCR_READERS[key] = reader
    return reader


def _cluster_ocr_boxes(
    detections: list[tuple[Any, str, float]],
    sx: float,
    sy: float,
    min_confidence: float = 0.28,
) -> dict[str, Any]:
    """Group word/phrase detections on the same horizontal row into ordered lines."""
    items: list[dict[str, Any]] = []
    for box, raw_text, conf in detections:
        text = " ".join(str(raw_text or "").split()).strip()
        if not text:
            continue
        if conf is not None and float(conf) < min_confidence:
            continue
        try:
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
        except Exception:
            continue
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        items.append({
            "text": text,
            "x0": x0,
            "y0": y0,
            "x1": x1,
            "y1": y1,
            "ymid": (y0 + y1) / 2.0,
            "h": max(1.0, y1 - y0),
            "conf": float(conf) if conf is not None else 0.0,
        })

    if not items:
        return {"text": "", "blocks": []}

    items.sort(key=lambda item: (item["ymid"], item["x0"]))
    rows: list[list[dict[str, Any]]] = []
    for item in items:
        placed = False
        for row in reversed(rows):
            row_ymid = sum(r["ymid"] for r in row) / len(row)
            row_h = max(r["h"] for r in row)
            tol = max(6.0, min(row_h, item["h"]) * 0.65)
            if abs(item["ymid"] - row_ymid) <= tol:
                row.append(item)
                placed = True
                break
        if not placed:
            rows.append([item])

    rows.sort(key=lambda row: sum(r["ymid"] for r in row) / len(row))
    blocks: list[dict[str, Any]] = []
    lines_out: list[str] = []
    for row in rows:
        row.sort(key=lambda r: r["x0"])
        line_text = " ".join(r["text"] for r in row).strip()
        if not line_text:
            continue
        blocks.append({
            "text": line_text,
            "bbox": [
                min(r["x0"] for r in row) / sx,
                min(r["y0"] for r in row) / sy,
                max(r["x1"] for r in row) / sx,
                max(r["y1"] for r in row) / sy,
            ],
            "confidence": (sum(r["conf"] for r in row) / len(row)) * 100.0,
        })
        lines_out.append(line_text)
    return {"text": "\n".join(lines_out), "blocks": blocks}


def _ocr_with_easyocr(page, language="eng", scale=2.0, max_dim=1280) -> dict[str, Any]:
    import fitz
    import numpy as np

    reader = _get_easyocr_reader(language)
    longest_edge = max(float(page.rect.width or 0.0), float(page.rect.height or 0.0))
    effective_scale = min(scale, max_dim / longest_edge) if longest_edge > 0 else scale
    pix = page.get_pixmap(matrix=fitz.Matrix(effective_scale, effective_scale), alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    detections = reader.readtext(
        img,
        detail=1,
        paragraph=False,
        canvas_size=max_dim,
        batch_size=8,
    )
    sx = pix.width / page.rect.width if page.rect.width else effective_scale
    sy = pix.height / page.rect.height if page.rect.height else effective_scale
    return _cluster_ocr_boxes(detections, sx=sx, sy=sy)


def ocr_page_data(page, language="eng", scale=2.5):
    """Return OCR text plus word-level bounding boxes in PDF page coordinates."""
    global _TESSERACT_AVAILABLE

    if _TESSERACT_AVAILABLE is None:
        _TESSERACT_AVAILABLE = bool(shutil.which("tesseract"))

    if _TESSERACT_AVAILABLE:
        try:
            import fitz
            import pytesseract
            from PIL import Image
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            data = pytesseract.image_to_data(image, lang=language, config="--psm 3",
                                             output_type=pytesseract.Output.DICT)
            _TESSERACT_AVAILABLE = True
            words = {}
            for i, raw in enumerate(data.get("text", [])):
                word = (raw or "").strip()
                if not word:
                    continue
                try:
                    conf = float(data["conf"][i])
                except (ValueError, TypeError, KeyError):
                    conf = -1
                if conf >= 0 and conf < 20:
                    continue
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                words.setdefault(key, []).append((word, data["left"][i], data["top"][i],
                                                   data["width"][i], data["height"][i], conf))
            sx = pix.width / page.rect.width if page.rect.width else scale
            sy = pix.height / page.rect.height if page.rect.height else scale
            blocks = []
            lines_out = []
            for key, items in words.items():
                text = " ".join(x[0] for x in items)
                x0 = min(x[1] for x in items) / sx
                y0 = min(x[2] for x in items) / sy
                x1 = max(x[1] + x[3] for x in items) / sx
                y1 = max(x[2] + x[4] for x in items) / sy
                blocks.append({"text": text, "bbox": [x0, y0, x1, y1],
                               "confidence": sum(x[5] for x in items if x[5] >= 0) / max(1, sum(x[5] >= 0 for x in items))})
                lines_out.append(text)
            if lines_out:
                return {"text": "\n".join(lines_out), "blocks": blocks}
        except Exception as exc:
            _TESSERACT_AVAILABLE = False
            log.warning("Tesseract OCR unavailable or failed (%s); falling back to EasyOCR.", exc)

    try:
        return _ocr_with_easyocr(page, language=language, scale=2.0)
    except Exception as exc:
        log.warning("OCR fallback (EasyOCR) failed: %s", exc)
        return {"text": "", "blocks": []}


def ocr_page(page, language="eng") -> str:
    """Backward-compatible OCR text helper."""
    return ocr_page_data(page, language).get("text", "")
