import re
from ..utils.text_utils import parse_dimensions


def classify_page(page):
    text = page.get("text", "") or ""
    low = text.casefold()
    image_count = page.get("image_count", 0) or len(page.get("image_blocks", []))
    is_scanned = bool(page.get("is_scanned", False))
    text_length = len(text.strip())

    has_bio_heading = bool(re.search(
        r"\b(?:biography|artist statement|about the artist|curriculum vitae)\b",
        low,
    ))
    has_installation_heading = bool(re.search(
        r"\b(?:installation view|gallery view|exhibition view)\b", low
    ))
    has_metadata_label = bool(re.search(
        r"(?im)^\s*(?:medium|materials?|technique|support|dimensions?|size|year|"
        r"price|artist|title|artwork)\s*[:：-]\s*\S+", text
    ))
    has_dimension = bool((parse_dimensions(text) or {}).get("original")) or bool(
        re.search(r"\b\d+(?:[.,]\d+)?\s*[x×]\s*\d|∅\s*\d|\bdimensions?\s*[:：-]?\s*variable\b", text, re.I)
    )
    has_price = bool(re.search(r"[$€£¥]\s?\d", text))
    has_year = bool(re.search(r"\b(?:18|19|20)\d{2}\b", text))
    has_medium_cue = bool(re.search(
        r"(?im)^\s*(?:medium|materials?|technique|support)\s*[:：-]\s*\S+|"
        r"\b(?:oil|acrylic|watercolor|watercolour|ink|bronze|wood|canvas|"
        r"photograph|screenprint|silkscreen|lithograph|mixed media|"
        r"archival\s+(?:pigment\s+)?print|pigment\s+print|metallic\s+paper)\b",
        text,
    ))

    # Biography and installation pages take precedence unless they also contain
    # explicit, structured artwork metadata.
    strong_artwork_evidence = has_dimension or has_price or has_metadata_label
    if has_bio_heading and not strong_artwork_evidence:
        page_type = "artist_information"
    elif has_installation_heading and not strong_artwork_evidence:
        page_type = "installation"
    elif strong_artwork_evidence or (has_year and has_medium_cue):
        page_type = "artwork_candidate"
    elif re.search(r"\b(?:opening reception|visit us|contact|hours|fair information)\b", low):
        page_type = "exhibition_information"
    elif is_scanned and text_length < 20:
        page_type = "image_or_scanned"
    elif image_count and text_length < 20:
        page_type = "image_page"
    elif image_count:
        page_type = "image_page"
    else:
        page_type = "text_or_other"

    reasons = []
    if has_metadata_label: reasons.append("structured_metadata_label")
    if has_dimension: reasons.append("dimension_pattern")
    if has_price: reasons.append("price_pattern")
    if has_year: reasons.append("year_pattern")
    if has_bio_heading: reasons.append("biography_heading")
    if has_installation_heading: reasons.append("installation_heading")
    return {
        "page_type": page_type,
        "classification_reasons": reasons,
        "has_artwork_evidence": bool(strong_artwork_evidence or (has_year and has_medium_cue)),
    }
