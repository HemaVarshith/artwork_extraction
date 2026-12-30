from pathlib import Path
import hashlib
import io
import logging

import fitz
import numpy as np
from PIL import Image


logger = logging.getLogger(__name__)


def _normalise_crop_rect(page, rect):
    """Clamp an image placement rectangle to the PDF page bounds."""
    x0 = max(page.rect.x0, float(rect.x0))
    y0 = max(page.rect.y0, float(rect.y0))
    x1 = min(page.rect.x1, float(rect.x1))
    y1 = min(page.rect.y1, float(rect.y1))

    if x1 <= x0 or y1 <= y0:
        return None

    return fitz.Rect(x0, y0, x1, y1)


def _image_render_correlation(page_im: Image.Image, src_im: Image.Image, rect: fitz.Rect) -> float:
    """Measure Pearson correlation between a rendered page crop and the source image."""
    crop = page_im.crop((rect.x0, rect.y0, rect.x1, rect.y1)).resize(
        (24, 24), Image.Resampling.BILINEAR
    )
    crop_arr = np.asarray(crop, dtype=np.float64).flatten()
    crop_arr -= crop_arr.mean()
    crop_norm = float(np.linalg.norm(crop_arr))
    if crop_norm <= 1e-3:
        return 0.0

    best_corr = 0.0
    for turns in range(4):
        oriented = src_im.rotate(turns * 90, expand=True) if turns else src_im
        src_arr = np.asarray(
            oriented.resize((24, 24), Image.Resampling.BILINEAR),
            dtype=np.float64,
        ).flatten()
        src_arr -= src_arr.mean()
        src_norm = float(np.linalg.norm(src_arr))
        if src_norm > 1e-3:
            corr = float(np.dot(src_arr, crop_arr) / (src_norm * crop_norm))
            if corr > best_corr:
                best_corr = corr
    return best_corr


def _filter_visible_rects(page, page_im_cache: list[Image.Image | None], src_im: Image.Image, rects: list[fitz.Rect]) -> list[fitz.Rect]:
    """Drop clipped or off-container ghost placements that are invisible on the rendered page."""
    if not rects:
        return rects
    if page_im_cache[0] is None:
        pix = page.get_pixmap(dpi=72, alpha=False)
        page_im_cache[0] = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    page_im = page_im_cache[0]
    visible = []
    for rect in rects:
        if rect.width < 12 or rect.height < 12:
            continue
        if _image_render_correlation(page_im, src_im, rect) >= 0.65:
            visible.append(rect)
    return visible


def _deduplicate_rects(rects):
    """Keep one placement for each position while retaining separate artworks."""
    unique = []

    for rect in rects:
        duplicate = False
        for existing in unique:
            if (
                abs(rect.x0 - existing.x0) < 1.0
                and abs(rect.y0 - existing.y0) < 1.0
                and abs(rect.x1 - existing.x1) < 1.0
                and abs(rect.y1 - existing.y1) < 1.0
            ):
                duplicate = True
                break

        if not duplicate:
            unique.append(rect)

    return unique


def extract_page_images(pdf_path, pdf_id, output_root):
    out = Path(output_root) / pdf_id
    out.mkdir(parents=True, exist_ok=True)

    results = []

    with fitz.open(pdf_path) as doc:
        for page_index, page in enumerate(doc):
            page_number = page_index + 1
            page_items = []
            raw_images = page.get_images(full=True)
            xref_counts: dict[int, int] = {}
            for img_info in raw_images:
                xref_counts[img_info[0]] = xref_counts.get(img_info[0], 0) + 1
            seen_xrefs: set[int] = set()
            page_im_cache: list[Image.Image | None] = [None]

            for image_index, info in enumerate(raw_images):
                xref = info[0]
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)

                try:
                    extracted = doc.extract_image(xref)
                    raw = extracted["image"]

                    with Image.open(io.BytesIO(raw)) as im:
                        im.load()

                        if (im.width < 80 and im.height < 80) or im.width < 40 or im.height < 40 or (im.width * im.height) < 5000:
                            continue

                        if im.mode not in ("RGB", "RGBA"):
                            im = im.convert("RGB")

                        src_rgb = im.convert("RGB") if im.mode != "RGB" else im.copy()
                        buffer = io.BytesIO()
                        im.save(buffer, format="PNG")
                        png_data = buffer.getvalue()
                        width, height = im.size

                    digest = hashlib.sha256(png_data).hexdigest()
                    base_filename = (
                        f"page-{page_number}-image-{image_index + 1}-"
                        f"{digest[:10]}"
                    )

                    raw_rects = page.get_image_rects(xref, transform=False)
                    placed_rects = []
                    for rect in raw_rects:
                        if isinstance(rect, tuple):
                            rect = fitz.Rect(*rect)
                        normalised = _normalise_crop_rect(page, rect)
                        if normalised:
                            placed_rects.append(normalised)

                    placed_rects = _deduplicate_rects(placed_rects)
                    had_placements = bool(raw_rects)
                    if had_placements and (len(placed_rects) > 1 or xref_counts.get(xref, 0) > 1):
                        placed_rects = _filter_visible_rects(page, page_im_cache, src_rgb, placed_rects)
                        if not placed_rects:
                            continue

                    if placed_rects:
                        for placement_index, rect in enumerate(placed_rects, start=1):
                            filename = f"{base_filename}-placement-{placement_index}.png"
                            target = out / filename

                            # Save the image resource only. Rendering page.get_pixmap()
                            # would also capture every caption/label inside the rectangle.
                            target.write_bytes(png_data)

                            item = {
                                "url": f"/media/{pdf_id}/{filename}",
                                "page_number": page_number,
                                "width": width,
                                "height": height,
                                "kind": "embedded",
                                "digest": digest[:16],
                                "page_height": float(page.rect.height),
                                "bbox": [
                                    float(rect.x0),
                                    float(rect.y0),
                                    float(rect.x1),
                                    float(rect.y1),
                                ],
                            }

                            page_items.append(item)
                            results.append(item)

                    else:
                        filename = f"{base_filename}.png"
                        target = out / filename
                        target.write_bytes(png_data)

                        item = {
                            "url": f"/media/{pdf_id}/{filename}",
                            "page_number": page_number,
                            "width": width,
                            "height": height,
                            "kind": "embedded",
                            "bbox": None,
                        }
                        page_items.append(item)
                        results.append(item)

                except Exception:
                    logger.exception(
                        "Error extracting image %d from page %d", image_index + 1, page_number
                    )

            # Render the complete page only when there are no embedded images.
            if not page_items:
                try:
                    pix = page.get_pixmap(
                        matrix=fitz.Matrix(2, 2),
                        alpha=False,
                    )

                    filename = f"page-{page_number}-render.png"
                    target = out / filename
                    pix.save(str(target))

                    item = {
                        "url": f"/media/{pdf_id}/{filename}",
                        "page_number": page_number,
                        "width": pix.width,
                        "height": pix.height,
                        "kind": "page_render",
                        "bbox": None,
                    }

                    results.append(item)

                except Exception as exc:
                    logger.warning(
                        "Could not render page %d: %s", page_number, exc
                    )

    # Mark repeated header/footer logos (e.g., gallery letterheads appearing at the
    # same position on multiple pages) so artwork matching does not attach them.
    chrome_pages: dict[tuple, set[int]] = {}
    for item in results:
        if item.get("kind") != "embedded" or not item.get("bbox") or not item.get("digest"):
            continue
        x0, y0, x1, y1 = item["bbox"]
        key = (
            item["digest"],
            round(x0 / 8.0),
            round(y0 / 8.0),
            round(x1 / 8.0),
            round(y1 / 8.0),
        )
        chrome_pages.setdefault(key, set()).add(item["page_number"])

    for item in results:
        if item.get("kind") != "embedded" or not item.get("bbox") or not item.get("digest"):
            continue
        x0, y0, x1, y1 = item["bbox"]
        page_h = float(item.get("page_height") or 0.0)
        key = (
            item["digest"],
            round(x0 / 8.0),
            round(y0 / 8.0),
            round(x1 / 8.0),
            round(y1 / 8.0),
        )
        page_count = len(chrome_pages.get(key, set()))
        in_margin = bool(page_h > 0 and (y1 <= page_h * 0.22 or y0 >= page_h * 0.85))
        if (page_count >= 2 and in_margin) or page_count >= 3:
            item["is_repeated_chrome"] = True

    return results
