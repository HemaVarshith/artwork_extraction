from difflib import SequenceMatcher
from PIL import Image

def similarity(a, b):
    return SequenceMatcher(None, (a or "").lower(), (b or "").lower()).ratio()

def image_signature(path):
    try:
        image = Image.open(path).convert("L").resize((16, 16))
        pixels = list(image.getdata())
        avg = sum(pixels) / len(pixels)
        return tuple(1 if p >= avg else 0 for p in pixels)
    except Exception:
        return None

def hamming(a, b):
    if not a or not b:
        return 999
    return sum(x != y for x, y in zip(a, b))

def _image_match_score(image, artwork):
    """Rank placement-specific crops using caption proximity."""
    region_bbox = (artwork.get("extra_metadata") or {}).get("region_bbox")
    image_bbox = image.get("bbox")

    if not region_bbox or not image_bbox or len(region_bbox) < 4 or len(image_bbox) < 4:
        return (
            image.get("width", 0) * image.get("height", 0),
            0.0,
        )

    rx0, ry0, rx1, ry1 = map(float, region_bbox[:4])
    ix0, iy0, ix1, iy1 = map(float, image_bbox[:4])

    rcx = (rx0 + rx1) / 2.0
    rcy = (ry0 + ry1) / 2.0
    icx = (ix0 + ix1) / 2.0
    icy = (iy0 + iy1) / 2.0

    vertical_overlap = max(0.0, min(ry1, iy1) - max(ry0, iy0))
    horizontal_overlap = max(0.0, min(rx1, ix1) - max(rx0, ix0))

    v_iou = vertical_overlap / max(1.0, min(ry1 - ry0, iy1 - iy0))
    h_iou = horizontal_overlap / max(1.0, min(rx1 - rx0, ix1 - ix0))

    v_gap = max(0.0, max(ry0, iy0) - min(ry1, iy1))
    h_gap = max(0.0, max(rx0, ix0) - min(rx1, ix1))

    image_area = max(1.0, (ix1 - ix0) * (iy1 - iy0))

    spatial_score = (
        200.0 * v_iou
        + 100.0 * h_iou
        - 2.0 * v_gap
        - 0.5 * h_gap
        - abs(rcy - icy)
        - 0.25 * abs(rcx - icx)
    )
    return spatial_score, image_area


def attach_page_images(artworks, image_items, pages):
    """Attach real embedded images and discard records without one.

    A page render is a screenshot of the whole PDF page, not an artwork image.
    It must never be used to validate or extract an artwork record.
    """

    images_by_page = {}
    pages_by_number = {}

    # Only embedded PDF image resources are valid artwork images. Full-page
    # renders are layouts/screenshots and must not validate text extraction.
    for image in image_items:
        if image.get("kind") != "embedded":
            continue
        if image.get("is_repeated_chrome"):
            continue
        page_number = image.get("page_number")
        if page_number is not None:
            images_by_page.setdefault(page_number, []).append(image)

    for page in pages:
        page_number = page.get("page_number")
        if page_number is not None:
            pages_by_number[page_number] = page

    used_images = set()
    matched_artworks = []

    for artwork in artworks:
        page_numbers = artwork.get("page_numbers", [])
        candidates = []

        # First, look for images on the artwork's own page.
        for page_number in page_numbers:
            candidates.extend(images_by_page.get(page_number, []))

        # Only check the next page if the artwork page has no images.
        if not candidates:
            for page_number in page_numbers:
                next_page_number = page_number + 1
                next_page = pages_by_number.get(next_page_number)

                if not next_page:
                    continue

                next_page_type = next_page.get("page_type")

                if next_page_type in ("image_page", "image_or_scanned"):
                    candidates.extend(
                        images_by_page.get(next_page_number, [])
                    )

        # Remove images already assigned to another artwork.
        candidates = [
            image for image in candidates
            if image.get("url") not in used_images
        ]

        # Prefer the placement crop nearest to the artwork caption.
        candidates.sort(
            key=lambda image: _image_match_score(image, artwork),
            reverse=True,
        )

        if not candidates:
            # Keep the extracted artwork record even when no embedded image can
            # be confidently attached. Missing imagery must not delete metadata.
            matched_artworks.append(artwork)
            continue

        primary = candidates[0]
        artwork["primary_image"] = primary["url"]
        artwork["image_match_confidence"] = 0.65

        used_images.add(primary["url"])

        artwork["detail_images"] = [
            image["url"] for image in candidates[1:] 
        ]
        matched_artworks.append(artwork)

    return matched_artworks
