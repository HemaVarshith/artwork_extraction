from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
import ast
import io
import json
import re

import fitz
import httpx
from PIL import Image, ImageOps

from ..core.config import UPLOAD_DIR, MAX_UPLOAD_MB
from ..utils.file_utils import safe_id, safe_filename

router = APIRouter(tags=["PDF upload"])


class URLUpload(BaseModel):
    url: str


_CARD_CONTAINER_CLASSES = {
    "entry",
    "artwork",
    "artwork-card",
    "artwork-item",
    "work-card",
    "work-item",
    "grid-item",
    "gallery-item",
}
_CAPTION_CONTAINER_CLASSES = {
    "thumbnail-caption",
    "caption",
    "artwork-caption",
    "work-caption",
    "artwork-details",
    "work-details",
    "artwork-info",
}
_INLINE_FORMAT_TAGS = {"em", "i", "strong", "b", "span", "u", "small"}
_BLOCK_BREAK_TAGS = {"br", "p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}
_IGNORED_CHROME_LABELS = {
    "inquire",
    "enquire",
    "view",
    "zoom",
    "close",
    "download",
    "share",
    "pricing and details",
    "more details",
    "view details",
    "learn more",
}
_IMAGE_IGNORE_RE = re.compile(r"(?:logo|icon|avatar|spinner|pixel|facebook\.com/tr)", re.I)
_SMALL_RESIZE_RE = re.compile(r"/w_(\d+)(?:,h_(\d+))?(?:,|/)", re.I)
_IMAGE_FILE_URL_RE = re.compile(r"\.(?:jpe?g|png|webp)(?:[?#].*)?$", re.I)
_PRICE_HINT_RE = re.compile(r"[$€£¥]\s*\d|\b(?:USD|EUR|GBP|CHF)\s*\d", re.I)
_STOCK_CODE_ATTR_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{1,30}$", re.I)
_CAPTION_YEAR_SEG_RE = re.compile(
    r"^(?:ca\.?\s*)?(?:18|19|20)\d{2}(?:\s*[-/]\s*(?:\d{2,4}))?$|^Undated$",
    re.I,
)
_CAPTION_META_BREAK_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?(?:\s+\d+/\d+)?\s*[x×]\s*\d|"
    r"\b(?:inches|inch|cm|mm|diameter)\b|"
    r"[$€£¥]\s*\d|\b(?:USD|EUR|GBP|SOLD|NFS|POR)\b|\bedition\b|"
    r"^\(?[A-Z]{1,5}[- ]\d+[A-Z0-9]*\)?$)",
    re.I,
)


def _split_single_line_artwork_caption(line: str) -> list[str]:
    """Split 'Artist, Title, Year, Medium, Dimensions[, SOLD]' strings into caption lines."""
    text = re.sub(r"\s+", " ", _normalise_pdf_text(line)).strip()
    if not text or "," not in text:
        return [text] if text else []

    parts = [part.strip() for part in text.split(",") if part.strip()]
    if len(parts) < 3:
        return [text]

    year_idx = None
    for idx, part in enumerate(parts):
        if idx >= 2 and _CAPTION_YEAR_SEG_RE.match(part):
            year_idx = idx
            break
    if year_idx is None:
        return [text]

    artist = parts[0]
    title_year = ", ".join(parts[1:year_idx + 1])
    tail = parts[year_idx + 1:]

    out = [artist, title_year]
    medium_parts: list[str] = []
    for seg in tail:
        if _CAPTION_META_BREAK_RE.search(seg):
            if medium_parts:
                out.append(", ".join(medium_parts))
                medium_parts = []
            out.append(seg)
        else:
            medium_parts.append(seg)
    if medium_parts:
        out.append(", ".join(medium_parts))
    return [item for item in out if item]


def _is_valid_artwork_image_url(candidate: str) -> bool:
    if not candidate.lower().startswith(("http://", "https://")):
        return False
    if _IMAGE_IGNORE_RE.search(candidate):
        return False
    match = _SMALL_RESIZE_RE.search(candidate)
    if match:
        w = int(match.group(1))
        h = int(match.group(2)) if match.group(2) else w
        if w < 120 or h < 120:
            return False
    return True


def _pick_responsive_src_url(raw_mapping: str, base_url: str) -> str:
    text = unescape((raw_mapping or "").strip())
    if not text or not text.startswith("{"):
        return ""
    try:
        parsed = ast.literal_eval(text)
    except Exception:
        return ""
    if not isinstance(parsed, dict):
        return ""

    best_url = ""
    best_width = -1
    for key, value in parsed.items():
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            width = int(str(key).strip())
        except ValueError:
            width = 0
        candidate = urljoin(base_url, value.strip())
        if _is_valid_artwork_image_url(candidate) and width >= best_width:
            best_width = width
            best_url = candidate
    return best_url


def _pick_image_url(attrs: dict[str, str | None], base_url: str) -> str:
    """Pick the highest-resolution image URL from img attributes."""
    for dim_key in ("width", "height"):
        raw_dim = (attrs.get(dim_key) or "").strip()
        if raw_dim.isdigit() and int(raw_dim) <= 10:
            return ""

    responsive = _pick_responsive_src_url(attrs.get("data-responsive-src") or "", base_url)
    if responsive:
        return responsive

    srcset = attrs.get("srcset") or attrs.get("data-srcset") or ""
    best_srcset_url = ""
    best_width = -1
    for candidate in srcset.split(","):
        parts = candidate.strip().split()
        if not parts:
            continue
        raw = parts[0]
        width = 0
        if len(parts) > 1 and parts[1].endswith(("w", "x")):
            try:
                width = int(float(parts[1][:-1]) * (1000 if parts[1].endswith("x") else 1))
            except ValueError:
                width = 0
        if width > best_width:
            best_width = width
            best_srcset_url = raw

    for attr_name in ("data-original", "data-lazy-src", "data-src", "src"):
        raw = (attrs.get(attr_name) or "").strip()
        if raw and not raw.startswith("data:"):
            candidate = urljoin(base_url, raw)
            if _is_valid_artwork_image_url(candidate):
                return candidate

    if best_srcset_url:
        candidate = urljoin(base_url, best_srcset_url)
        if _is_valid_artwork_image_url(candidate):
            return candidate
    return ""


def _normalise_pdf_text(value: str) -> str:
    """Normalise typography for WinAnsi PDF fonts like Helvetica."""
    text = unescape(str(value or ""))
    return (
        text.replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u00a0", " ")
    )


_NON_CATALOGUE_PDF_RE = re.compile(
    r"\b(?:press[-_ ]?release|cv|curriculum[-_ ]?vitae|resume|bio(?:graphy)?|artist[-_ ]?statement)\b",
    re.I,
)
_EXPLICIT_CATALOGUE_PDF_RE = re.compile(
    r"\b(?:catalog(?:ue)?|checklist|price[-_ ]?list|inventory|works[-_ ]?list|preview[-_ ]?pdf)\b",
    re.I,
)


class _WebContentParser(HTMLParser):
    def __init__(self, base_url: str = ""):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.hidden_depth = 0
        self.text_parts = []
        self.images = []
        self.links = []
        self.link_items = []
        self._active_href = ""
        self._active_link_buf = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden_depth += 1
        if tag == "a" and values.get("href"):
            self.links.append(values["href"])
            self._active_href = values["href"]
            self._active_link_buf = []
        if tag == "img":
            image_url = _pick_image_url(values, self.base_url) if self.base_url else (
                values.get("data-src") or values.get("src") or ""
            )
            if image_url:
                self.images.append(image_url)
        if tag in _BLOCK_BREAK_TAGS:
            self.text_parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self.hidden_depth:
            self.hidden_depth -= 1
        if tag == "a" and self._active_href:
            label = re.sub(r"\s+", " ", unescape("".join(self._active_link_buf))).strip()
            self.link_items.append((self._active_href, label))
            self._active_href = ""
            self._active_link_buf = []
        if tag in _BLOCK_BREAK_TAGS - {"br"}:
            self.text_parts.append("\n")

    def handle_data(self, data):
        if not self.hidden_depth:
            if self._active_href:
                self._active_link_buf.append(data)
            text = re.sub(r"\s+", " ", data)
            if text.strip():
                self.text_parts.append(text.strip())


class _GalleryCardParser(HTMLParser):
    """Extract repeated artwork card images and captions from HTML gallery pages."""

    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.stack: list[str] = []
        self.hidden_depth = 0
        self.ignore_action_depth = 0
        self.card_start_depth: int | None = None
        self.caption_start_depth: int | None = None
        self.current_card: dict | None = None
        self.cards: list[dict] = []

    def _finish_card(self) -> None:
        if not self.current_card:
            return
        caption_buf = self.current_card["explicit_caption"] or self.current_card["fallback_caption"]
        lines = []
        for raw_line in "".join(caption_buf).splitlines():
            cleaned = re.sub(r"\s+", " ", _normalise_pdf_text(raw_line)).strip()
            if cleaned and cleaned.casefold() not in _IGNORED_CHROME_LABELS:
                lines.append(cleaned)

        image_urls = self.current_card["lightbox_urls"] or self.current_card["image_urls"]
        if image_urls and (lines or self.current_card["attr_captions"] or self.current_card["alt_texts"]):
            if not lines:
                raw_attr = (
                    (self.current_card["attr_captions"] or [None])[0]
                    or (self.current_card["alt_texts"] or [None])[0]
                    or ""
                )
                if raw_attr and not re.match(r"^(?:image|photo|artwork)\s*\d*$", raw_attr, re.I):
                    lines = _split_single_line_artwork_caption(raw_attr)
            elif len(lines) == 1 and "," in lines[0] and not self.current_card["explicit_caption"]:
                lines = _split_single_line_artwork_caption(lines[0])
            if lines:
                self.cards.append({
                    "image_urls": image_urls,
                    "caption_lines": lines,
                    "has_explicit_caption": bool(self.current_card["explicit_caption"]),
                    "detail_url": self.current_card["detail_url"],
                })
        self.current_card = None
        self.card_start_depth = None
        self.caption_start_depth = None

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        values = dict(attrs)
        classes = {c.strip().lower() for c in (values.get("class") or "").split() if c.strip()}
        void_tag = tag_lower in {"br", "img", "hr", "meta", "link", "input"}

        if not void_tag:
            self.stack.append(tag_lower)
        depth = len(self.stack)

        if tag_lower in {"script", "style", "noscript", "svg"}:
            self.hidden_depth += 1
            return

        if self.card_start_depth is None:
            if tag_lower == "figure" or (classes & _CARD_CONTAINER_CLASSES):
                self.card_start_depth = depth
                self.current_card = {
                    "image_urls": [],
                    "lightbox_urls": [],
                    "attr_captions": [],
                    "alt_texts": [],
                    "explicit_caption": [],
                    "fallback_caption": [],
                    "detail_url": "",
                }

        if self.current_card is None or self.hidden_depth:
            return

        if tag_lower == "a":
            href = (values.get("href") or "").strip()
            abs_href = urljoin(self.base_url, href) if href else ""
            permalink = (values.get("data-permalink") or "").strip()
            if permalink and not self.current_card["detail_url"]:
                abs_perm = urljoin(self.base_url, permalink)
                if _is_artwork_detail_url(abs_perm, self.base_url, in_artwork_record=True):
                    self.current_card["detail_url"] = abs_perm
            if abs_href and _IMAGE_FILE_URL_RE.search(abs_href) and _is_valid_artwork_image_url(abs_href):
                if abs_href not in self.current_card["lightbox_urls"]:
                    self.current_card["lightbox_urls"].append(abs_href)
            elif (
                abs_href
                and not self.current_card["detail_url"]
                and (classes & {"lightbox-caption-link", "details-link"})
                and _is_artwork_detail_url(abs_href, self.base_url, in_artwork_record=True)
            ):
                self.current_card["detail_url"] = abs_href

            for attr_key in ("data-modaal-desc", "data-caption", "data-sub-html", "data-title"):
                raw_val = re.sub(r"\s+", " ", _normalise_pdf_text(values.get(attr_key) or "")).strip()
                if raw_val and raw_val.casefold() not in _IGNORED_CHROME_LABELS:
                    self.current_card["attr_captions"].append(raw_val)

        if tag_lower == "img":
            image_url = _pick_image_url(values, self.base_url)
            if image_url and image_url not in self.current_card["image_urls"]:
                self.current_card["image_urls"].append(image_url)
            alt = re.sub(r"\s+", " ", _normalise_pdf_text(values.get("alt") or "")).strip()
            if alt:
                self.current_card["alt_texts"].append(alt)
            return

        if self.caption_start_depth is None and (
            tag_lower == "figcaption" or (classes & _CAPTION_CONTAINER_CLASSES)
        ):
            self.caption_start_depth = depth

        if tag_lower in {"button"} or (
            tag_lower == "a" and (classes & {"inquire", "enquire", "btn", "button", "lightbox-caption-link", "details-link"})
        ):
            if not void_tag:
                self.ignore_action_depth += 1
            return

        if tag_lower in _BLOCK_BREAK_TAGS:
            target = (
                self.current_card["explicit_caption"]
                if self.caption_start_depth is not None
                else self.current_card["fallback_caption"]
            )
            target.append("\n")

    def handle_endtag(self, tag):
        tag_lower = tag.lower()
        if tag_lower in {"br", "img", "hr", "meta", "link", "input"}:
            return

        depth = len(self.stack)
        if tag_lower in {"script", "style", "noscript", "svg"} and self.hidden_depth:
            self.hidden_depth -= 1

        if self.ignore_action_depth and tag_lower in {"button", "a"}:
            self.ignore_action_depth -= 1

        if self.current_card is not None and tag_lower in _BLOCK_BREAK_TAGS - {"br"}:
            target = (
                self.current_card["explicit_caption"]
                if self.caption_start_depth is not None
                else self.current_card["fallback_caption"]
            )
            target.append("\n")

        if self.caption_start_depth is not None and depth <= self.caption_start_depth:
            self.caption_start_depth = None

        if self.card_start_depth is not None and depth <= self.card_start_depth:
            self._finish_card()

        if self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self.current_card is None or self.hidden_depth or self.ignore_action_depth:
            return
        if not data:
            return
        # Collapse whitespace while keeping single boundary space unless at line start.
        text = re.sub(r"\s+", " ", data)
        if not text.strip():
            return
        target = (
            self.current_card["explicit_caption"]
            if self.caption_start_depth is not None
            else self.current_card["fallback_caption"]
        )
        if target and not target[-1].endswith(("\n", " ")) and not text.startswith((" ", ",", ".", ";", ":", ")", "]")):
            target.append(" ")
        target.append(text.lstrip("\n") if not target or target[-1].endswith("\n") else text)


def _enrich_cards_from_detail_urls(rows: list[dict], max_fetches: int = 60) -> None:
    """Enrich HTML cards with price/details when cards link to individual detail pages."""
    targets = [
        (idx, row)
        for idx, row in enumerate(rows)
        if row.get("detail_url") and not any(_PRICE_HINT_RE.search(line) for line in row.get("caption_lines") or [])
    ][:max_fetches]
    if not targets:
        return

    with httpx.Client(
        timeout=20.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; ArtworkExtractor/1.0)"},
    ) as client:
        def fetch_detail(item: tuple[int, dict]) -> tuple[int, dict | None]:
            idx, row = item
            try:
                resp = client.get(row["detail_url"])
                resp.raise_for_status()
                return idx, _parse_artwork_detail_page(resp.text, str(resp.url))
            except Exception:
                return idx, None

        with ThreadPoolExecutor(max_workers=6) as pool:
            for idx, detail in pool.map(fetch_detail, targets):
                if not detail:
                    continue
                row = rows[idx]
                lines = list(row["caption_lines"])
                if detail.get("price") and not any(_PRICE_HINT_RE.search(l) for l in lines):
                    lines.append(detail["price"])
                    row["price"] = detail["price"]
                if detail.get("inventory_code"):
                    code_token = f"({detail['inventory_code']})"
                    if code_token not in lines:
                        lines.append(code_token)
                row["caption_lines"] = lines


def _extract_structured_html_cards(html: str, source_url: str, enrich_details: bool = True) -> list[dict]:
    """Extract artwork rows from HTML gallery card blocks (e.g., Exhibit-e / CollagePlatform / Lightbox)."""
    try:
        parser = _GalleryCardParser(source_url)
        parser.feed(html)
        parser.close()
    except Exception:
        return []

    cards = parser.cards
    if not cards:
        return []
    if len(cards) < 2 and not any(card["has_explicit_caption"] for card in cards):
        return []

    rows = []
    for card in cards:
        lines = card["caption_lines"]
        rows.append({
            "artist": lines[0] if lines else "",
            "title": lines[1] if len(lines) > 1 else (lines[0] if lines else ""),
            "caption_lines": lines,
            "image_urls": card["image_urls"],
            "detail_url": card.get("detail_url") or "",
        })
    if enrich_details:
        _enrich_cards_from_detail_urls(rows)
    return rows


_ARTWORK_DETAIL_HREF_RE = re.compile(
    r"(?:/artworks?-\d+(?:-[^/?#]+)?|/(?:artworks?|works)/(?:[^/?#]{6,}|\d+)/?|/content/feature/\d+/\d+/?|/(?:exhibition/[^/?#]+/exhibition_works|artists?/[^/?#]+/artist_works|exhibition_works|artist_works)/\d+/?)$",
    re.I,
)
_LISTING_NON_DETAIL_TAIL_RE = re.compile(
    r"(?:/(?:works|artworks|overview|press_release|press-release|installation_shots|installation_views|biography|cv|exhibitions|fairs|artists)"
    r"|/(?:artists|viewing-room|viewing-rooms|exhibitions|fairs)/[^/?#]+)/?$",
    re.I,
)


def _is_artwork_detail_url(candidate_url: str, source_url: str, in_artwork_record: bool) -> bool:
    parsed_src = urlparse(source_url)
    parsed_cand = urlparse(candidate_url)
    if parsed_cand.scheme not in {"http", "https"}:
        return False
    if parsed_cand.netloc.casefold() != parsed_src.netloc.casefold():
        return False
    src_path = parsed_src.path.rstrip("/")
    cand_path = parsed_cand.path.rstrip("/")
    if not cand_path or cand_path == src_path:
        return False
    if _LISTING_NON_DETAIL_TAIL_RE.search(parsed_cand.path):
        return False
    if in_artwork_record:
        return True
    return bool(_ARTWORK_DETAIL_HREF_RE.search(parsed_cand.path))


class _DetailLinkCollector(HTMLParser):
    """Collect links to per-artwork detail pages when listing cards omit full metadata."""

    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.source_parsed = urlparse(base_url)
        self.stack: list[str] = []
        self.record_depth: int | None = None
        self.record_links: list[str] = []
        self.record_images: list[str] = []
        self.record_alt: str = ""
        self.record_stock_number: str = ""
        self.record_caption_buf: list[str] = []
        self.record_ignore_depth: int | None = None
        self.active_anchor_url: str = ""
        self.active_anchor_depth: int | None = None
        self.seen_urls: dict[str, dict] = {}
        self.explicit_record_hits = 0

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        values = dict(attrs)
        void_tag = tag_lower in {"br", "img", "hr", "meta", "link", "input"}
        if not void_tag:
            self.stack.append(tag_lower)
        depth = len(self.stack)

        classes = {c.strip().lower() for c in (values.get("class") or "").split() if c.strip()}
        record_type = (values.get("data-record-type") or "").strip().lower()
        if self.record_depth is None and (
            record_type in {"artwork", "artworks", "work", "works"}
            or "panel_content_autofill_type_artworks" in classes
            or "panel_content_autofill_type_artwork" in classes
        ):
            self.record_depth = depth
            self.record_links = []
            self.record_images = []
            self.record_alt = ""
            self.record_stock_number = ""
            self.record_caption_buf = []
            self.record_ignore_depth = None

        if self.record_depth is not None:
            stock_attr = (values.get("data-contact-form-stock-number") or "").strip()
            if (
                stock_attr
                and not self.record_stock_number
                and _STOCK_CODE_ATTR_RE.match(stock_attr)
                and any(ch.isdigit() for ch in stock_attr)
            ):
                self.record_stock_number = stock_attr

            if self.record_ignore_depth is None and (
                classes & {"enquire_button_container", "hidden", "fancybox-caption"}
            ):
                if not void_tag:
                    self.record_ignore_depth = depth

            if self.record_ignore_depth is None and tag_lower in _BLOCK_BREAK_TAGS:
                self.record_caption_buf.append("\n")

        if tag_lower == "a" and values.get("href"):
            absolute = urljoin(self.base_url, values["href"].strip()).split("#", 1)[0]
            if _is_artwork_detail_url(absolute, self.base_url, self.record_depth is not None):
                self.seen_urls.setdefault(absolute, {
                    "url": absolute,
                    "fallback_image": "",
                    "fallback_caption_lines": [],
                    "fallback_stock_number": "",
                    "explicit": self.record_depth is not None,
                })
                if self.record_depth is not None:
                    self.explicit_record_hits += 1
                    self.record_links.append(absolute)
                if not void_tag:
                    self.active_anchor_url = absolute
                    self.active_anchor_depth = depth

        if tag_lower == "img":
            img_url = _pick_image_url(values, self.base_url)
            if img_url:
                if self.record_depth is not None:
                    self.record_images.append(img_url)
                if self.active_anchor_url and not self.seen_urls[self.active_anchor_url]["fallback_image"]:
                    self.seen_urls[self.active_anchor_url]["fallback_image"] = img_url
            if self.record_depth is not None and not self.record_alt:
                alt = re.sub(r"\s+", " ", _normalise_pdf_text(values.get("alt") or "")).strip()
                if alt:
                    self.record_alt = alt

    def handle_endtag(self, tag):
        tag_lower = tag.lower()
        if tag_lower in {"br", "img", "hr", "meta", "link", "input"}:
            return
        depth = len(self.stack)

        if self.active_anchor_depth is not None and depth <= self.active_anchor_depth:
            self.active_anchor_url = ""
            self.active_anchor_depth = None

        if self.record_depth is not None and self.record_ignore_depth is None and tag_lower in _BLOCK_BREAK_TAGS - {"br"}:
            self.record_caption_buf.append("\n")

        if self.record_ignore_depth is not None and depth <= self.record_ignore_depth:
            self.record_ignore_depth = None

        if self.record_depth is not None and depth <= self.record_depth:
            caption_lines = []
            for raw_line in "".join(self.record_caption_buf).splitlines():
                cleaned = re.sub(r"\s+", " ", _normalise_pdf_text(raw_line)).strip()
                cleaned = re.sub(r"\s+,", ",", cleaned)
                if cleaned and cleaned.casefold() not in _IGNORED_CHROME_LABELS:
                    caption_lines.append(cleaned)
            if not caption_lines and self.record_alt:
                caption_lines = _split_single_line_artwork_caption(self.record_alt)

            for link in self.record_links:
                meta = self.seen_urls[link]
                if self.record_images and not meta["fallback_image"]:
                    meta["fallback_image"] = self.record_images[0]
                if caption_lines and not meta["fallback_caption_lines"]:
                    meta["fallback_caption_lines"] = caption_lines
                if self.record_stock_number and not meta["fallback_stock_number"]:
                    meta["fallback_stock_number"] = self.record_stock_number
            self.record_depth = None
            self.record_links = []
            self.record_images = []
            self.record_alt = ""
            self.record_stock_number = ""
            self.record_caption_buf = []
            self.record_ignore_depth = None

        if self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self.record_depth is None or self.record_ignore_depth is not None or not data:
            return
        text = re.sub(r"\s+", " ", data)
        if not text.strip():
            return
        if (
            self.record_caption_buf
            and not self.record_caption_buf[-1].endswith(("\n", " "))
            and not text.startswith((" ", ",", ".", ";", ":", ")", "]"))
        ):
            self.record_caption_buf.append(" ")
        self.record_caption_buf.append(
            text.lstrip("\n") if not self.record_caption_buf or self.record_caption_buf[-1].endswith("\n") else text
        )


class _ArtworkDetailParser(HTMLParser):
    """Parse structured artwork fields and images from an artwork detail HTML page."""

    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.stack: list[str] = []
        self.hidden_depth = 0
        self.skip_depth: int | None = None
        self.seen_wrapper = False
        self.wrapper_depth: int | None = None
        self.kv_list_seen = False
        self.caption_seen = False

        self.artist_depth: int | None = None
        self.artist_captured = False
        self.skip_artist_years_depth: int | None = None
        self.subtitle_depth: int | None = None
        self.subtitle_captured = False
        self.title_depth: int | None = None
        self.title_captured = False
        self.year_depth: int | None = None
        self.year_captured = False
        self.caption_depth: int | None = None
        self.field_depth: int | None = None
        self.field_name: str = ""
        self.field_buf: list[str] = []
        self.kv_list_depth: int | None = None
        self.kv_item_depth: int | None = None
        self.kv_label_depth: int | None = None
        self.kv_label_buf: list[str] = []
        self.kv_val_buf: list[str] = []

        self.artist_buf: list[str] = []
        self.title_buf: list[str] = []
        self.year_buf: list[str] = []
        self.subtitle_buf: list[str] = []
        self.caption_lines: list[str] = []
        self.fields: dict[str, str] = {}
        self.og_meta: dict[str, str] = {}
        self.detail_images: list[str] = []

    def _clean(self, parts: list[str]) -> str:
        return re.sub(r"\s+", " ", _normalise_pdf_text("".join(parts))).strip()

    def _reset_fields_for_wrapper(self) -> None:
        self.artist_depth = None
        self.artist_captured = False
        self.skip_artist_years_depth = None
        self.subtitle_depth = None
        self.subtitle_captured = False
        self.title_depth = None
        self.title_captured = False
        self.year_depth = None
        self.year_captured = False
        self.caption_depth = None
        self.field_depth = None
        self.field_name = ""
        self.field_buf = []
        self.artist_buf = []
        self.title_buf = []
        self.year_buf = []
        self.subtitle_buf = []
        self.caption_lines = []
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        values = dict(attrs)
        classes = {c.strip().lower() for c in (values.get("class") or "").split() if c.strip()}
        elem_id = (values.get("id") or "").strip().lower()
        void_tag = tag_lower in {"br", "img", "hr", "meta", "link", "input"}

        if not void_tag:
            self.stack.append(tag_lower)
        depth = len(self.stack)

        if tag_lower == "meta":
            key = (values.get("property") or values.get("name") or "").strip().lower()
            content = (values.get("content") or "").strip()
            if key in {"og:title", "og:description", "og:image", "twitter:image"} and content:
                self.og_meta[key] = content
            return

        if tag_lower in {"script", "style", "noscript", "svg"}:
            self.hidden_depth += 1
            return

        if self.hidden_depth:
            return

        if self.skip_depth is not None:
            return

        if (
            tag_lower in {"nav", "footer"}
            or elem_id in {"hero_heading", "cookie_notification_message", "cookie_banner", "cookie-banner"}
            or elem_id.startswith("cookie_notification")
            or bool(classes & {
                "hidden",
                "cookie-banner",
                "cookie_notification",
                "cookie-consent",
                "cms_button",
                "enquire_link_simple_artwork_details",
            })
        ):
            if not void_tag:
                self.skip_depth = depth
            return

        if tag_lower == "img":
            img_url = _pick_image_url(values, self.base_url)
            if img_url and img_url not in self.detail_images:
                self.detail_images.append(img_url)
            return

        if not self.seen_wrapper and (
            classes & {"artwork_details_wrapper", "artwork-details", "artwork_details", "work-details"}
        ):
            self.seen_wrapper = True
            self.wrapper_depth = depth
            self._reset_fields_for_wrapper()

        # Once a primary artwork_details_wrapper has closed, ignore trailing sections (e.g. related works).
        outside_closed_wrapper = self.seen_wrapper and self.wrapper_depth is None
        if outside_closed_wrapper:
            return

        if tag_lower == "a" and "stock_number" not in self.fields:
            stock_attr = (values.get("data-contact-form-stock-number") or "").strip()
            if (
                stock_attr
                and _STOCK_CODE_ATTR_RE.match(stock_attr)
                and any(ch.isdigit() for ch in stock_attr)
            ):
                self.fields["stock_number"] = stock_attr

        if self.artist_depth is None and not self.artist_captured and (
            classes & {"artist", "artist_name", "artist-name", "artwork-artist"}
        ):
            self.artist_depth = depth
        if (
            self.skip_artist_years_depth is None
            and self.artist_depth is not None
            and (elem_id == "artist_years" or (classes & {"nationality", "artist_years", "vh"}))
        ):
            self.skip_artist_years_depth = depth

        if self.subtitle_depth is None and not self.subtitle_captured and (classes & {"subtitle", "title_and_year"}):
            self.subtitle_depth = depth
        if self.title_depth is None and not self.title_captured and (
            classes & {"title", "artwork_title", "title_and_year_title", "post-title"}
        ):
            self.title_depth = depth
        if self.year_depth is None and not self.year_captured and (classes & {"year", "date", "title_and_year_year"}):
            self.year_depth = depth

        if self.kv_list_depth is None and tag_lower == "ul" and (classes & {"single-work-details", "artwork-details-list"}):
            self.kv_list_depth = depth
            self.kv_list_seen = True
        elif self.kv_list_depth is not None and self.kv_item_depth is None and tag_lower == "li":
            self.kv_item_depth = depth
            self.kv_label_buf = []
            self.kv_val_buf = []
        elif self.kv_item_depth is not None and self.kv_label_depth is None and tag_lower == "span":
            self.kv_label_depth = depth

        if self.caption_depth is None and (
            classes & {"detail_view_module_artwork_caption", "artwork_caption", "work_caption"}
        ):
            self.caption_depth = depth
            self.caption_seen = True

        if self.caption_depth is not None and self.field_depth is None:
            for key in (
                "medium",
                "dimensions",
                "price",
                "artwork_price",
                "stock_number",
                "inventory_number",
                "edition_details",
                "edition",
            ):
                if key in classes:
                    self.field_depth = depth
                    self.field_name = key
                    self.field_buf = []
                    break

    def handle_endtag(self, tag):
        tag_lower = tag.lower()
        if tag_lower in {"br", "img", "hr", "meta", "link", "input"}:
            if tag_lower == "br" and self.field_depth is not None and not self.hidden_depth and self.skip_depth is None:
                self.field_buf.append(" ")
            return

        depth = len(self.stack)
        if tag_lower in {"script", "style", "noscript", "svg"} and self.hidden_depth:
            self.hidden_depth -= 1

        if self.skip_depth is not None and depth <= self.skip_depth:
            self.skip_depth = None

        if self.skip_artist_years_depth is not None and depth <= self.skip_artist_years_depth:
            self.skip_artist_years_depth = None
        if self.artist_depth is not None and depth <= self.artist_depth:
            if self._clean(self.artist_buf):
                self.artist_captured = True
            self.artist_depth = None
        if self.title_depth is not None and depth <= self.title_depth:
            if self._clean(self.title_buf):
                self.title_captured = True
            self.title_depth = None
        if self.year_depth is not None and depth <= self.year_depth:
            if self._clean(self.year_buf):
                self.year_captured = True
            self.year_depth = None
        if self.subtitle_depth is not None and depth <= self.subtitle_depth:
            if self._clean(self.subtitle_buf):
                self.subtitle_captured = True
            self.subtitle_depth = None

        if self.field_depth is not None and depth <= self.field_depth:
            val = self._clean(self.field_buf)
            if val and self.field_name not in self.fields:
                self.fields[self.field_name] = val
                self.caption_lines.append(val)
            self.field_depth = None
            self.field_name = ""
            self.field_buf = []

        if self.kv_label_depth is not None and depth <= self.kv_label_depth:
            self.kv_label_depth = None
        if self.kv_item_depth is not None and depth <= self.kv_item_depth:
            k = self._clean(self.kv_label_buf).casefold().rstrip(":")
            v = self._clean(self.kv_val_buf)
            if v:
                if k in {"price", "cost"} and "price" not in self.fields:
                    self.fields["price"] = v
                elif k in {"size", "dimensions"} and "dimensions" not in self.fields:
                    self.fields["dimensions"] = v
                elif k in {"medium", "materials", "technique"} and "medium" not in self.fields:
                    self.fields["medium"] = v
                elif k in {"edition"} and "edition_details" not in self.fields:
                    self.fields["edition_details"] = v
                elif k in {"inventory", "inventory number", "stock number"} and "stock_number" not in self.fields:
                    self.fields["stock_number"] = v
            self.kv_item_depth = None
            self.kv_label_buf = []
            self.kv_val_buf = []
        if self.kv_list_depth is not None and depth <= self.kv_list_depth:
            self.kv_list_depth = None

        if self.caption_depth is not None and depth <= self.caption_depth:
            self.caption_depth = None
        if self.wrapper_depth is not None and depth <= self.wrapper_depth:
            self.wrapper_depth = None

        if self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self.hidden_depth or self.skip_depth is not None or not data:
            return
        if self.artist_depth is not None and self.skip_artist_years_depth is None:
            self.artist_buf.append(data)
        if self.title_depth is not None:
            self.title_buf.append(data)
        if self.year_depth is not None:
            self.year_buf.append(data)
        if self.subtitle_depth is not None:
            self.subtitle_buf.append(data)
        if self.field_depth is not None:
            self.field_buf.append(data)
        if self.kv_label_depth is not None:
            self.kv_label_buf.append(data)
        elif self.kv_item_depth is not None:
            self.kv_val_buf.append(data)


def _parse_artwork_detail_page(
    detail_html: str,
    detail_url: str,
    fallback_image_url: str = "",
    require_structured_markup: bool = False,
) -> dict | None:
    """Extract a structured artwork row from an individual artwork detail page."""
    embedded_rows = _extract_structured_artlogic_rows(detail_html)
    if embedded_rows:
        row = embedded_rows[0]
        if fallback_image_url and not row.get("image_urls"):
            row["image_urls"] = [fallback_image_url]
        return row

    try:
        parser = _ArtworkDetailParser(detail_url)
        parser.feed(detail_html)
        parser.close()
    except Exception:
        return None

    if require_structured_markup and not (
        parser.seen_wrapper
        or parser.kv_list_seen
        or parser.caption_seen
        or _ARTWORK_DETAIL_HREF_RE.search(urlparse(detail_url).path)
    ):
        return None

    artist = parser._clean(parser.artist_buf)
    title = parser._clean(parser.title_buf)
    year = parser._clean(parser.year_buf)
    subtitle = parser._clean(parser.subtitle_buf)

    medium = parser.fields.get("medium") or ""
    dimensions = parser.fields.get("dimensions") or ""
    price = parser.fields.get("price") or parser.fields.get("artwork_price") or ""
    inventory_code = parser.fields.get("stock_number") or parser.fields.get("inventory_number") or ""
    edition = parser.fields.get("edition_details") or parser.fields.get("edition") or ""

    title_line = f"{title}, {year}".strip(" ,") if title else (subtitle or year)

    caption_lines = [
        line for line in [
            artist,
            title_line,
            medium,
            dimensions,
            edition,
            price,
            f"({inventory_code})" if inventory_code else "",
        ]
        if line
    ]

    if not caption_lines:
        og_desc = _normalise_pdf_text(parser.og_meta.get("og:description") or "").strip()
        og_title = _normalise_pdf_text(parser.og_meta.get("og:title") or "").strip()
        if og_desc:
            caption_lines = [og_desc]
        elif og_title:
            caption_lines = [og_title]

    if not caption_lines:
        return None

    primary_meta_img = (
        parser.og_meta.get("og:image")
        or parser.og_meta.get("twitter:image")
        or ""
    ).strip()
    candidate_pool = (
        [primary_meta_img]
        if primary_meta_img and _is_valid_artwork_image_url(urljoin(detail_url, primary_meta_img))
        else [*parser.detail_images[:2], fallback_image_url]
    )

    image_urls = []
    for raw_url in candidate_pool:
        raw_url = (raw_url or "").strip()
        if not raw_url:
            continue
        abs_url = urljoin(detail_url, raw_url)
        if _is_valid_artwork_image_url(abs_url) and abs_url not in image_urls:
            image_urls.append(abs_url)

    return {
        "artist": artist,
        "title": title or subtitle,
        "year": year,
        "medium": medium,
        "dimensions": dimensions,
        "price": price,
        "inventory_code": inventory_code,
        "caption_lines": caption_lines,
        "image_urls": image_urls,
    }


def _fallback_row_from_listing_meta(meta: dict) -> dict | None:
    """Build a fallback row from listing card metadata when a detail page request fails."""
    image_url = (meta.get("fallback_image") or "").strip()
    lines = list(meta.get("fallback_caption_lines") or [])
    stock_number = (meta.get("fallback_stock_number") or "").strip()
    if not image_url or not lines:
        return None
    if stock_number and f"({stock_number})" not in lines:
        lines.append(f"({stock_number})")
    return {
        "artist": lines[0] if lines else "",
        "title": lines[1] if len(lines) > 1 else lines[0],
        "inventory_code": stock_number,
        "caption_lines": lines,
        "image_urls": [image_url],
    }


def _extract_detail_link_gallery_rows(html: str, source_url: str, max_items: int = 80) -> list[dict]:
    """Follow artwork detail links when listing pages hide full metadata behind click-through pages."""
    try:
        collector = _DetailLinkCollector(source_url)
        collector.feed(html)
        collector.close()
    except Exception:
        return []

    candidates = list(collector.seen_urls.values())
    if not candidates:
        return []
    if len(candidates) < 2 and collector.explicit_record_hits == 0:
        return []

    candidates = candidates[:max_items]
    rows_by_idx: dict[int, dict | None] = {}

    with httpx.Client(
        timeout=25.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; ArtworkExtractor/1.0)"},
    ) as client:
        def fetch_one(item: tuple[int, dict]) -> tuple[int, dict | None]:
            idx, meta = item
            parsed_row = None
            try:
                resp = client.get(meta["url"])
                resp.raise_for_status()
                parsed_row = _parse_artwork_detail_page(
                    resp.text,
                    str(resp.url),
                    fallback_image_url=meta.get("fallback_image") or "",
                )
            except Exception:
                parsed_row = None

            if parsed_row is None:
                parsed_row = _fallback_row_from_listing_meta(meta)
            elif meta.get("fallback_stock_number") and not parsed_row.get("inventory_code"):
                code = meta["fallback_stock_number"]
                parsed_row["inventory_code"] = code
                lines = list(parsed_row.get("caption_lines") or [])
                if f"({code})" not in lines:
                    lines.append(f"({code})")
                parsed_row["caption_lines"] = lines
            return idx, parsed_row

        with ThreadPoolExecutor(max_workers=6) as pool:
            for idx, parsed_row in pool.map(fetch_one, enumerate(candidates)):
                rows_by_idx[idx] = parsed_row

    return [rows_by_idx[i] for i in range(len(candidates)) if rows_by_idx.get(i)]


def _extract_single_artwork_detail_row(html: str, source_url: str) -> list[dict]:
    """Extract one structured artwork row when the supplied URL itself is an artwork detail page."""
    parsed_row = _parse_artwork_detail_page(html, source_url, require_structured_markup=True)
    if parsed_row and parsed_row.get("image_urls"):
        return [parsed_row]
    return []


_VIEWER_CAROUSEL_LINK_RE = re.compile(
    r"/(?:(?:exhibition|artists?)/[^/?#]+/)?(?:exhibition_works|artist_works)/\d+/?$",
    re.I,
)
_VIEWER_CAPTION_FIELDS = {
    "viewer-caption-artist": "artist",
    "viewer-caption-title": "title",
    "viewer-caption-year": "year",
    "viewer-caption-media": "medium",
    "viewer-caption-dimensions": "dimensions",
    "viewer-caption-inventory": "inventory_code",
    "viewer-caption-retail": "price",
    "viewer-caption-aux": "aux",
}


class _ViewerCarouselParser(HTMLParser):
    """Parse Exhibit-e / Cardinal CMS works-viewer carousel items and structured captions."""

    def __init__(self, source_url: str):
        super().__init__(convert_charrefs=True)
        self.source_url = source_url
        self.rows: list[dict] = []
        self._item_div_depth = 0
        self._caption_div_depth = 0
        self._field_span_depth = 0
        self._active_field = ""
        self._field_buf: list[str] = []
        self._current: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        classes = set(attr_map.get("class", "").split())

        if tag == "div":
            if self._item_div_depth == 0 and "carousel-item" in classes:
                self._item_div_depth = 1
                self._caption_div_depth = 0
                self._field_span_depth = 0
                self._active_field = ""
                self._field_buf = []
                self._current = {
                    "artist": _normalise_pdf_text(attr_map.get("data-artist-display-name", "")).strip(),
                    "title": _normalise_pdf_text(attr_map.get("data-work-title", "")).strip(),
                    "year": "",
                    "medium": "",
                    "dimensions": "",
                    "inventory_code": "",
                    "price": "",
                    "aux": "",
                    "full_images": [],
                    "fallback_images": [],
                    "seen_caption": False,
                }
                return
            if self._item_div_depth > 0:
                self._item_div_depth += 1
                if self._caption_div_depth == 0 and "viewer-caption" in classes and self._current is not None:
                    self._caption_div_depth = 1
                    self._current["seen_caption"] = True
                elif self._caption_div_depth > 0:
                    self._caption_div_depth += 1
                return

        if self._item_div_depth == 0 or self._current is None:
            return

        if tag == "a" and "carousel-image" in classes:
            href = (attr_map.get("href") or "").strip()
            if href:
                abs_url = urljoin(self.source_url, href)
                if _is_valid_artwork_image_url(abs_url) and abs_url not in self._current["full_images"]:
                    self._current["full_images"].append(abs_url)
        elif tag == "img" and "work-viewer-image" in classes:
            raw_src = (attr_map.get("src") or attr_map.get("data-src") or "").strip()
            if raw_src and not raw_src.startswith("data:"):
                abs_url = urljoin(self.source_url, raw_src)
                if _is_valid_artwork_image_url(abs_url) and abs_url not in self._current["fallback_images"]:
                    self._current["fallback_images"].append(abs_url)
        elif self._caption_div_depth > 0 and tag == "span":
            if self._field_span_depth > 0:
                self._field_span_depth += 1
            else:
                for cls in classes:
                    field = _VIEWER_CAPTION_FIELDS.get(cls)
                    if field:
                        self._active_field = field
                        self._field_span_depth = 1
                        self._field_buf = []
                        break

    def handle_data(self, data: str) -> None:
        if self._field_span_depth > 0 and self._active_field:
            self._field_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._item_div_depth == 0 or self._current is None:
            return

        if tag == "span" and self._field_span_depth > 0:
            self._field_span_depth -= 1
            if self._field_span_depth == 0 and self._active_field:
                val = re.sub(r"\s+", " ", _normalise_pdf_text("".join(self._field_buf))).strip(" ,;")
                if val:
                    self._current[self._active_field] = val
                self._active_field = ""
                self._field_buf = []
            return

        if tag == "div":
            if self._caption_div_depth > 0:
                self._caption_div_depth -= 1
            self._item_div_depth -= 1
            if self._item_div_depth == 0:
                self._finalize_item()

    def _finalize_item(self) -> None:
        item = self._current
        self._current = None
        if not item or not item.get("seen_caption"):
            return

        image_urls = item["full_images"] or item["fallback_images"]
        if not image_urls:
            return

        artist = item["artist"]
        title = item["title"]
        year = item["year"]
        medium = item["medium"]
        dimensions = item["dimensions"]
        aux = item["aux"]
        price = item["price"]
        inventory_code = item["inventory_code"]

        title_line = f"{title}, {year}".strip(" ,") if title else year
        caption_lines = [
            line
            for line in [
                artist,
                title_line,
                medium,
                dimensions,
                aux,
                price,
                f"({inventory_code})" if inventory_code else "",
            ]
            if line
        ]
        if not caption_lines:
            return

        self.rows.append(
            {
                "artist": artist,
                "title": title,
                "year": year,
                "medium": medium,
                "dimensions": dimensions,
                "price": price,
                "inventory_code": inventory_code,
                "caption_lines": caption_lines,
                "image_urls": image_urls[:2],
            }
        )


def _parse_viewer_carousel_rows(html: str, source_url: str) -> list[dict]:
    """Extract structured artwork rows from works-viewer carousel HTML."""
    if "viewer-caption" not in html or "carousel-item" not in html:
        return []
    try:
        parser = _ViewerCarouselParser(source_url)
        parser.feed(html)
        parser.close()
        return parser.rows
    except Exception:
        return []


def _extract_viewer_carousel_rows(html: str, source_url: str) -> list[dict]:
    """Extract carousel works directly from viewer pages or via their first listing detail link."""
    direct_rows = _parse_viewer_carousel_rows(html, source_url)
    if direct_rows:
        return direct_rows

    source_parsed = urlparse(source_url)
    candidate_links: list[str] = []
    for raw_href in re.findall(r'<a\b[^>]*\bhref=["\']([^"\']+)["\']', html, re.I):
        abs_url = urljoin(source_url, raw_href.strip())
        parsed_cand = urlparse(abs_url)
        if parsed_cand.scheme not in {"http", "https"}:
            continue
        if parsed_cand.netloc.casefold() != source_parsed.netloc.casefold():
            continue
        if not _VIEWER_CAROUSEL_LINK_RE.search(parsed_cand.path):
            continue
        if abs_url not in candidate_links:
            candidate_links.append(abs_url)
            if len(candidate_links) >= 2:
                break

    if not candidate_links:
        return []

    try:
        with httpx.Client(
            timeout=25.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ArtworkExtractor/1.0)"},
        ) as client:
            for detail_url in candidate_links:
                try:
                    resp = client.get(detail_url)
                    resp.raise_for_status()
                except Exception:
                    continue
                rows = _parse_viewer_carousel_rows(resp.text, str(resp.url))
                if rows:
                    return rows
    except Exception:
        return []

    return []


def _extract_structured_webpage_rows(html: str, source_url: str) -> list[dict]:
    return (
        _extract_arternal_rows(source_url)
        or _extract_primer_rows(source_url)
        or _extract_viewer_carousel_rows(html, source_url)
        or _extract_structured_artlogic_rows(html)
        or _extract_structured_html_cards(html, source_url)
        or _extract_detail_link_gallery_rows(html, source_url)
        or _extract_single_artwork_detail_row(html, source_url)
    )


def _clean_visible_text(value: str) -> str:
    lines = []
    for line in re.sub(r"\n+", "\n", value).splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _validate_pdf(target: Path) -> int:
    try:
        doc = fitz.open(target)
        if doc.is_encrypted:
            doc.close()
            raise HTTPException(400, "Password-protected PDFs are not supported.")
        count = doc.page_count
        doc.close()
        return count
    except HTTPException:
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(400, "The downloaded file is not a readable PDF.") from exc


def _save_download(response: httpx.Response, target: Path) -> None:
    if len(response.content) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"PDF exceeds the {MAX_UPLOAD_MB} MB upload limit.")
    target.write_bytes(response.content)


async def _download(client: httpx.AsyncClient, url: str) -> httpx.Response:
    try:
        response = await client.get(url, follow_redirects=True)
        response.raise_for_status()
        return response
    except httpx.HTTPError as exc:
        raise HTTPException(400, f"Could not open the supplied URL: {exc}") from exc


def _insert_text_fitting_rect(
    page,
    margin: float,
    top: float,
    right: float,
    max_bottom: float,
    text: str,
    start_fontsize: float = 12.0,
) -> float:
    """Insert text into the page without silent PyMuPDF overflow drops; return bottom y."""
    cleaned = _normalise_pdf_text(text).strip()
    if not cleaned:
        return top

    for box_bottom in (min(220.0, max_bottom), min(320.0, max_bottom), max_bottom):
        for fontsize in (start_fontsize, 10.5, 9.0, 8.0):
            if fontsize > start_fontsize:
                continue
            rc = page.insert_textbox(
                fitz.Rect(margin, top, right, box_bottom),
                cleaned,
                fontsize=fontsize,
                fontname="helv",
            )
            if rc >= 0:
                return min(box_bottom, top + max(36.0, box_bottom - top - rc + 6.0))

    # Last resort: trim lines until the preview fits cleanly rather than dropping all text.
    lines = cleaned.splitlines()
    while len(lines) > 1:
        lines.pop()
        rc = page.insert_textbox(
            fitz.Rect(margin, top, right, max_bottom),
            "\n".join(lines),
            fontsize=9.0,
            fontname="helv",
        )
        if rc >= 0:
            return max_bottom

    page.insert_textbox(
        fitz.Rect(margin, top, right, max_bottom),
        cleaned[:300],
        fontsize=8.0,
        fontname="helv",
    )
    return max_bottom


def _synthesise_webpage_pdf(html: str, source_url: str, target: Path) -> int:
    """Turn accessible webpages into a catalogue PDF for the existing pipeline."""
    structured_rows = _extract_structured_webpage_rows(html, source_url)
    if structured_rows:
        return _build_structured_rows_pdf(structured_rows, target)

    parser = _WebContentParser(base_url=source_url)
    parser.feed(html)
    visible_text = _clean_visible_text("\n".join(parser.text_parts))
    if not visible_text and not parser.images:
        raise HTTPException(400, "The webpage contains no readable text or downloadable artwork images.")

    image_urls = []
    for raw_url in parser.images:
        absolute = urljoin(source_url, raw_url)
        if absolute.lower().startswith(("http://", "https://")):
            if _IMAGE_IGNORE_RE.search(absolute):
                continue
            if absolute not in image_urls:
                image_urls.append(absolute)

    doc = fitz.open()
    page_count = 0

    if image_urls:
        with httpx.Client(
            timeout=30.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ArtworkExtractor/1.0)"},
        ) as client:
            for index, image_url in enumerate(image_urls, start=1):
                try:
                    response = client.get(image_url)
                    response.raise_for_status()
                    image = fitz.Pixmap(io.BytesIO(response.content))
                    if image.width < 120 or image.height < 120:
                        continue

                    page = doc.new_page(width=595, height=842)
                    margin = 36
                    text_bottom = _insert_text_fitting_rect(
                        page,
                        margin=margin,
                        top=margin,
                        right=559,
                        max_bottom=300,
                        text=f"Artwork {index}\n{visible_text[:1200]}",
                        start_fontsize=11.0,
                    )
                    page.insert_image(
                        fitz.Rect(margin, text_bottom + 14, 559, 806),
                        stream=io.BytesIO(response.content),
                        keep_proportion=True,
                    )
                    page_count += 1
                except Exception:
                    continue

    if page_count == 0:
        for offset in range(0, max(len(visible_text), 1), 3000):
            page = doc.new_page(width=595, height=842)
            _insert_text_fitting_rect(
                page,
                margin=36,
                top=36,
                right=559,
                max_bottom=806,
                text=visible_text[offset:offset + 3000] or "No readable artwork text found.",
                start_fontsize=11.0,
            )
            page_count += 1

    doc.save(target)
    doc.close()
    return page_count


def _extract_arternal_rows(source_url: str) -> list[dict]:
    """Fetch structured artwork rows from ARTERNAL Inventory viewing rooms."""
    parsed = urlparse(source_url)
    match = re.search(r"/(\d+)/([^/?]+)", parsed.path)
    if not match:
        return []

    room_id = int(match.group(1))
    slug = match.group(2)
    endpoint = "https://api.arternal.com/ovr/2.0/graphql"
    headers = {
        "Content-Type": "application/json",
        "Origin": f"{parsed.scheme}://{parsed.netloc}",
        "Referer": f"{parsed.scheme}://{parsed.netloc}/",
    }
    room_query = (
        "query getOvr($id: Int!, $slug: String!) {"
        " getOvrViewById(id: $id, slug: $slug) {"
        " id inventory_set_id organization { id } } }"
    )
    preview_query = (
        "query ovrPreview($id: Int!, $inventory_set_id: Int!, "
        "$organization_id: Int!, $fetchFonts: Boolean!) {"
        " gettArtworksByOvrId(id: $id, inventory_set_id: $inventory_set_id) {"
        " inventoryItems { id title price price_currency status type "
        " imagePreviewUrl largeImagePreviewUrl docUrl video_url formattedCaption }"
        " installationViews { id title type imagePreviewUrl largeImagePreviewUrl } }"
        " getGalleryFonts(organization_id: $organization_id) @include(if: $fetchFonts)"
        " { family style weight } }"
    )

    def clean_caption(value: str) -> list[str]:
        value = unescape(str(value or ""))
        value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
        value = re.sub(r"<div[^>]*>", "\n", value, flags=re.I)
        value = re.sub(r"</div>", "\n", value, flags=re.I)
        value = re.sub(r"<(?:strong|i|em)[^>]*>", "", value, flags=re.I)
        value = re.sub(r"</(?:strong|i|em)>", "", value, flags=re.I)
        value = re.sub(r"<[^>]+>", " ", value)
        return [re.sub(r"\s+", " ", line).strip()
                for line in value.splitlines() if line.strip()]

    try:
        with httpx.Client(timeout=45.0, follow_redirects=True) as client:
            room_response = client.post(endpoint, headers=headers, json={
                "operationName": "getOvr",
                "variables": {"id": room_id, "slug": slug},
                "query": room_query,
            })
            room_response.raise_for_status()
            room = (room_response.json().get("data") or {}).get("getOvrViewById") or {}
            inventory_set_id = room.get("inventory_set_id")
            organization_id = (room.get("organization") or {}).get("id")
            if not inventory_set_id:
                return []

            preview_response = client.post(endpoint, headers=headers, json={
                "operationName": "ovrPreview",
                "variables": {
                    "id": room_id,
                    "inventory_set_id": inventory_set_id,
                    "organization_id": organization_id,
                    "fetchFonts": True,
                },
                "query": preview_query,
            })
            preview_response.raise_for_status()
            payload = preview_response.json().get("data") or {}
            artwork_payload = payload.get("gettArtworksByOvrId") or {}

        rows = []
        for item in artwork_payload.get("inventoryItems") or []:
            lines = clean_caption(item.get("formattedCaption") or "")
            artist = lines[0] if lines else ""
            title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
            year = ""
            medium = ""
            dimensions = ""

            for line in lines[1:]:
                title_match = re.match(
                    r"^(.+?),\s*((?:18|19|20)\d{2}(?:\s*[/–—-]\s*(?:(?:18|19|20)\d{2}|\d{2}))?)\s*$",
                    line,
                )
                if title_match:
                    title = title_match.group(1).strip()
                    year = title_match.group(2).strip()
                elif re.search(r"\b(?:oil|acrylic|linen|canvas|paper|bronze|wood|glitter)\b", line, re.I):
                    medium = line
                elif re.search(r"\b\d+(?:\.\d+)?(?:\s*[x×]\s*\d+(?:\.\d+)?)\b", line, re.I):
                    dimensions = f"{dimensions} {line}".strip()

            image_urls = []
            for value in (item.get("largeImagePreviewUrl"), item.get("imagePreviewUrl")):
                if value and value not in image_urls:
                    image_urls.append(value)

            if title or artist:
                reference_sources = " ".join([
                    str(item.get("artwork_html_encoded") or ""),
                    str(item.get("_details_one_line") or ""),
                    str(item.get("_details_multiline") or ""),
                ])
                reference_match = re.search(r"\(([A-Z]{2,}[A-Z0-9]*\d+[A-Z0-9]*)\)", reference_sources, re.I)

                rows.append({
                    "artist": artist,
                    "title": title,
                    "year": year,
                    "medium": medium,
                    "dimensions": dimensions,
                    "price": str(item.get("price") or ""),
                    "inventory_code": reference_match.group(1).upper() if reference_match else "",
                    "image_urls": image_urls,
                })
        return rows
    except Exception:
        return []


def _clean_primer_description(text: str) -> list[str]:
    """Normalize Primer Viewing Room Markdown/HTML caption text into plain lines."""
    normalized = unescape(str(text or ""))
    normalized = re.sub(r"<br\s*/?>", "\n", normalized, flags=re.I)
    normalized = re.sub(r"<[^>]+>", " ", normalized)
    lines: list[str] = []
    for raw in normalized.splitlines():
        line = raw.strip().rstrip("\\").strip()
        if not line:
            continue
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"^\s{0,3}(?:#{1,6}|>)\s+", "", line)
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"__(.+?)__", r"\1", line)
        line = re.sub(r"(?<!\w)\*(.+?)\*(?!\w)", r"\1", line)
        line = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", line)
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    return lines


def _parse_primer_gallery_payload(payload: dict, gallery_base: str) -> list[dict]:
    """Convert a Primer Viewing Room gallery.json payload into structured PDF rows."""
    if not isinstance(payload, dict):
        return []
    base = gallery_base.rstrip("/")
    rows: list[dict] = []
    for item in payload.get("artworks") or []:
        if not isinstance(item, dict):
            continue
        raw_desc = (
            item.get("detailDescription")
            or item.get("listDescription")
            or item.get("emailDescription")
            or ""
        )
        caption_lines = _clean_primer_description(raw_desc)
        if not caption_lines:
            continue

        raw_images = item.get("imagePaths") or item.get("images") or []
        if isinstance(raw_images, str):
            raw_images = [raw_images]
        fallback_thumb = item.get("thumbnailPath") or item.get("thumbnail")
        if not raw_images and fallback_thumb:
            raw_images = [fallback_thumb]

        image_urls: list[str] = []
        for path in raw_images:
            if not path or not isinstance(path, str):
                continue
            clean_path = path.strip()
            if not clean_path:
                continue
            full_url = (
                clean_path
                if re.match(r"^https?://", clean_path, re.I)
                else f"{base}/{clean_path.lstrip('/')}"
            )
            if full_url not in image_urls:
                image_urls.append(full_url)

        rows.append({
            "caption_lines": caption_lines,
            "image_urls": image_urls,
        })
    return rows


def _extract_primer_rows(source_url: str) -> list[dict]:
    """Fetch structured artwork rows from Primer Viewing Room SPA pages."""
    parsed = urlparse(source_url)
    host = (parsed.netloc or "").split(":", 1)[0].casefold()
    if host != "primer.gallery" and not host.endswith(".primer.gallery"):
        return []

    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        return []
    gallery_id = segments[0]
    if host in {"primer.gallery", "www.primer.gallery"}:
        gallery_base = f"https://data.primer.gallery/{gallery_id}"
    else:
        subdomain = host.split(".")[0]
        gallery_base = f"https://data.primer.gallery/{subdomain}/{gallery_id}"

    try:
        with httpx.Client(timeout=45.0, follow_redirects=True) as client:
            response = client.get(f"{gallery_base}/gallery.json")
            response.raise_for_status()
            payload = response.json()
        return _parse_primer_gallery_payload(payload, gallery_base)
    except Exception:
        return []


def _extract_structured_artlogic_rows(html: str) -> list[dict]:
    try:
        key_match = re.search(r'["\']rows["\']\s*:\s*', html)
        if not key_match:
            return []

        array_start = html.find("[", key_match.end())
        if array_start < 0:
            return []

        raw_rows, _ = json.JSONDecoder().raw_decode(html[array_start:])

        def clean_html(value):
            value = unescape(str(value or ""))
            value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
            value = re.sub(r"<[^>]+>", " ", value)
            return re.sub(r"\s+", " ", value).strip()

        def detail_field(raw, field):
            details = str(raw.get("_details_multiline") or "")
            match = re.search(rf'<div\s+class=["\']{re.escape(field)}["\'][^>]*>(.*?)</div>', details, re.I | re.S)
            return clean_html(match.group(1)) if match else ""

        rows = []
        for raw in raw_rows:
            if not isinstance(raw, dict):
                continue

            artist = clean_html(raw.get("artist") or raw.get("artist_name") or "")
            title = clean_html(raw.get("title") or raw.get("object_name") or "")
            year = clean_html(raw.get("year") or raw.get("date") or "")
            medium = clean_html(raw.get("medium") or raw.get("medium_detail") or detail_field(raw, "medium") or "")
            dimensions = clean_html(raw.get("dimensions") or raw.get("dimensions_formatted") or detail_field(raw, "dimensions") or "")
            price = clean_html(raw.get("display_price") or raw.get("price") or detail_field(raw, "price") or "")

            if not title:
                details = clean_html(raw.get("_details_multiline") or raw.get("_details_one_line") or "")
                title_match = re.search(r"(.+?),\s*((?:18|19|20)\d{2})", details)
                if title_match:
                    title = title_match.group(1).strip()
                    year = year or title_match.group(2)

            rows.append({
                "artist": artist,
                "title": title,
                "year": year,
                "medium": medium,
                "dimensions": dimensions,
                "price": price,
                "image_urls": _artlogic_image_url_list(raw),
            })
        return [row for row in rows if row.get("title") or row.get("artist")]
    except Exception:
        return []


def _artlogic_image_url_list(raw):
    urls = []

    main = raw.get("_main_image_urls") or {}
    if isinstance(main, dict):
        urls.append(str(main.get("large") or main.get("medium") or main.get("thumb") or ""))
    if not urls or not urls[0]:
        urls = [str(raw.get("_preview_image") or "")]

    secondary = raw.get("_secondary_image_urls") or []
    if isinstance(secondary, list):
        for item in secondary:
            if not isinstance(item, dict):
                continue
            urls.append(str(item.get("large") or item.get("medium") or item.get("thumb") or ""))

    unique = []
    seen = set()
    for url in urls:
        url = url.strip()
        if url and url not in seen:
            seen.add(url)
            unique.append(url)
    return unique


def _download_row_image_bytes(client, image_url: str) -> bytes | None:
    try:
        response = client.get(image_url)
        response.raise_for_status()
        with Image.open(io.BytesIO(response.content)) as source:
            source = ImageOps.exif_transpose(source)
            if source.width < 120 or source.height < 120:
                return None
            output = io.BytesIO()
            if source.mode in {"RGBA", "LA"} or (source.mode == "P" and "transparency" in source.info):
                source.convert("RGBA").save(output, format="PNG")
            else:
                if source.mode != "RGB":
                    source = source.convert("RGB")
                source.save(output, format="JPEG", quality=92)
            return output.getvalue()
    except Exception:
        return None


def _build_structured_rows_pdf(structured_rows: list[dict], target: Path) -> int:
    """Prefetch structured-row images concurrently and assemble one catalogue page per row."""
    with httpx.Client(
        timeout=30.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; ArtworkExtractor/1.0)"},
    ) as client:
        def fetch_row_images(item: tuple[int, dict]) -> tuple[int, list[bytes]]:
            idx, row = item
            downloaded = []
            for image_url in (row.get("image_urls") or [])[:4]:
                data = _download_row_image_bytes(client, image_url)
                if data:
                    downloaded.append(data)
            return idx, downloaded

        with ThreadPoolExecutor(max_workers=8) as pool:
            for idx, downloaded in pool.map(fetch_row_images, enumerate(structured_rows)):
                structured_rows[idx]["_prefetched_images"] = downloaded

        doc = fitz.open()
        for row in structured_rows:
            _insert_artlogic_row_page(doc, client, row)
        page_count = doc.page_count
        doc.save(target)
        doc.close()
        return page_count


def _insert_artlogic_row_page(doc, client, row):
    if row.get("caption_lines"):
        detail_text = "\n".join(part for part in row["caption_lines"] if part)
    else:
        detail_text = "\n".join(part for part in [
            row.get("artist") or "",
            f"{row.get('title') or 'Untitled artwork'}, {row.get('year') or ''}".strip(" ,"),
            row.get("medium") or "",
            row.get("dimensions") or "",
            row.get("price") or "",
            f"({row.get('inventory_code')})" if row.get("inventory_code") else "",
        ] if part)

    page = doc.new_page(width=595, height=842)
    margin = 36
    text_bottom = _insert_text_fitting_rect(
        page,
        margin=margin,
        top=margin,
        right=559,
        max_bottom=280,
        text=detail_text,
        start_fontsize=12.0,
    )
    image_top = max(230.0, text_bottom + 14.0)

    if "_prefetched_images" in row:
        downloaded = list(row.get("_prefetched_images") or [])
    else:
        downloaded = []
        for image_url in row.get("image_urls") or []:
            data = _download_row_image_bytes(client, image_url)
            if data:
                downloaded.append(data)

    if not downloaded:
        return

    if len(downloaded) == 1:
        page.insert_image(
            fitz.Rect(margin, image_top, 559, 806),
            stream=downloaded[0],
            keep_proportion=True,
        )
        return

    primary = downloaded[0]
    page.insert_image(
        fitz.Rect(margin, image_top, 390, 806),
        stream=primary,
        keep_proportion=True,
    )

    detail_slots = [
        fitz.Rect(404, image_top, 559, image_top + 186),
        fitz.Rect(404, image_top + 200, 559, image_top + 386),
        fitz.Rect(404, image_top + 400, 559, 806),
    ]
    for stream, rect in zip(downloaded[1:4], detail_slots):
        try:
            page.insert_image(rect, stream=stream, keep_proportion=True)
        except Exception:
            continue


@router.post("/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Please upload a PDF file.")
    pdf_id = safe_id()
    filename = safe_filename(file.filename)
    target = UPLOAD_DIR / f"{pdf_id}.pdf"
    total = 0
    try:
        with target.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD_MB * 1024 * 1024:
                    out.close()
                    target.unlink(missing_ok=True)
                    raise HTTPException(413, f"PDF exceeds the {MAX_UPLOAD_MB} MB upload limit.")
                out.write(chunk)
        count = _validate_pdf(target)
        return {"pdf_id": pdf_id, "filename": filename, "page_count": count, "status": "uploaded"}
    except HTTPException:
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(500, "Could not save the uploaded PDF.") from exc


@router.post("/upload-url")
async def upload_url(payload: URLUpload):
    raw_url = payload.url.strip()
    if not raw_url:
        raise HTTPException(400, "Please provide a PDF or webpage URL.")

    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(400, "Please provide a valid http or https URL.")

    pdf_id = safe_id()
    target = UPLOAD_DIR / f"{pdf_id}.pdf"

    async with httpx.AsyncClient(timeout=45.0, follow_redirects=True, headers={
        "User-Agent": "Mozilla/5.0 (compatible; ArtworkExtractor/1.0)",
    }) as client:
        response = await _download(client, raw_url)
        content_type = response.headers.get("content-type", "").lower()

        if "pdf" in content_type or response.content[:4] == b"%PDF":
            _save_download(response, target)
            count = _validate_pdf(target)
            filename = Path(urlparse(str(response.url)).path).name or "catalogue.pdf"
            return {"pdf_id": pdf_id, "filename": filename, "page_count": count, "status": "uploaded"}

        html = response.text
        parser = _WebContentParser(base_url=str(response.url))
        parser.feed(html)

        base_url = str(response.url)
        explicit_catalogue_pdfs = []
        other_catalogue_pdfs = []
        for href, label in parser.link_items or [(h, "") for h in parser.links]:
            absolute = urljoin(base_url, href)
            if not absolute.lower().split("?", 1)[0].endswith(".pdf"):
                continue
            combined_hint = f"{label} {Path(urlparse(absolute).path).name}"
            if _NON_CATALOGUE_PDF_RE.search(combined_hint):
                continue
            if _EXPLICIT_CATALOGUE_PDF_RE.search(combined_hint):
                explicit_catalogue_pdfs.append(absolute)
            else:
                other_catalogue_pdfs.append(absolute)

        async def try_download_pdf_links(urls: list[str]):
            for pdf_url in urls:
                pdf_response = await _download(client, pdf_url)
                if "pdf" in pdf_response.headers.get("content-type", "").lower() or pdf_response.content[:4] == b"%PDF":
                    _save_download(pdf_response, target)
                    count = _validate_pdf(target)
                    filename = Path(urlparse(pdf_url).path).name or "catalogue.pdf"
                    return {"pdf_id": pdf_id, "filename": filename, "page_count": count, "status": "uploaded"}
            return None

        # Prefer explicit structured rows from SPA viewing rooms (ARTERNAL / Primer) before linked PDFs.
        spa_rows = _extract_arternal_rows(base_url) or _extract_primer_rows(base_url)
        if spa_rows:
            _build_structured_rows_pdf(spa_rows, target)
            count = _validate_pdf(target)
            return {
                "pdf_id": pdf_id,
                "filename": "webpage-catalogue.pdf",
                "page_count": count,
                "status": "uploaded",
            }

        if explicit_catalogue_pdfs:
            downloaded = await try_download_pdf_links(explicit_catalogue_pdfs)
            if downloaded:
                return downloaded

        structured_rows = (
            _extract_viewer_carousel_rows(html, base_url)
            or _extract_structured_artlogic_rows(html)
            or _extract_structured_html_cards(html, base_url)
            or _extract_detail_link_gallery_rows(html, base_url)
            or _extract_single_artwork_detail_row(html, base_url)
        )
        if structured_rows:
            _build_structured_rows_pdf(structured_rows, target)
            count = _validate_pdf(target)
            return {
                "pdf_id": pdf_id,
                "filename": "webpage-catalogue.pdf",
                "page_count": count,
                "status": "uploaded",
            }

        if other_catalogue_pdfs:
            downloaded = await try_download_pdf_links(other_catalogue_pdfs)
            if downloaded:
                return downloaded

        _synthesise_webpage_pdf(html, base_url, target)
        count = _validate_pdf(target)
        return {
            "pdf_id": pdf_id,
            "filename": "webpage-catalogue.pdf",
            "page_count": count,
            "status": "uploaded",
        }
