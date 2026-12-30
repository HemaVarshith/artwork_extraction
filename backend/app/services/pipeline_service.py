from .pdf_analysis_service import analyze_pdf
from .artwork_extraction_service import extract_artworks
from .image_extraction_service import extract_page_images
from .artwork_matching_service import attach_page_images
from .page_classification_service import classify_page
from .artwork_deduplication_service import deduplicate_artworks
from .website_api_service import fetch_institution_artworks
from .website_comparison_service import (
    compare_pdf_and_website_artworks,
    fetch_website_images,
)
from ..core.config import OUTPUT_DIR


def run_pipeline(pdf_path, pdf_id):
    pages = analyze_pdf(pdf_path)
    for page in pages:
        page.update(classify_page(page))
    artworks = extract_artworks(pages)
    images = extract_page_images(pdf_path, pdf_id, OUTPUT_DIR)
    artworks = attach_page_images(artworks, images, pages)
    artworks = deduplicate_artworks(artworks, OUTPUT_DIR / pdf_id)

    # Determine the final status using the five priority catalogue fields.
    required_fields = [
        "artwork_title",
        "medium",
        "dimensions",
        "year_created",
        "price",
    ]
    for artwork in artworks:
        dimensions = artwork.get("dimensions")
        missing_fields = []

        for field in required_fields:
            if field == "dimensions":
                if not isinstance(dimensions, dict) or not dimensions.get("original"):
                    missing_fields.append(field)
            elif not artwork.get(field):
                missing_fields.append(field)

        artwork["missing_fields"] = missing_fields
        artwork["verification_status"] = (
            "needs_review" if missing_fields else "extracted"
        )

    public_pages = [{"page_number": page["page_number"], "width": page["width"],
                     "height": page["height"], "rotation": page["rotation"],
                     "text_length": len(page["text"]), "is_scanned": page["is_scanned"],
                     "page_type": page["page_type"], "image_count": page["image_count"],
                     "classification_reasons": page["classification_reasons"]} for page in pages]
    warnings = []
    if not artworks:
        warnings.append("No artwork records with identifiable details were found. Check page analysis and OCR availability.")
    if any(page["is_scanned"] for page in pages):
        warnings.append("One or more pages appear scanned. OCR requires Tesseract to be installed and enabled.")
    if any(not artwork.get("primary_image") for artwork in artworks):
        warnings.append("Some artwork records do not have a confidently associated image.")
    if any(not artwork.get("medium") for artwork in artworks):
        warnings.append("Medium was not identified for some artworks. Check raw page text and artwork text association.")
    return {"artworks": artworks, "pages": public_pages, "images": images, "warnings": warnings}


async def compare_with_website_api(
    artworks: list[dict],
    event_id: str | None = None,
    venue_id: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    website_artworks: list[dict] | None = None,
) -> dict:
    """Coordinate external website API retrieval and PDF-to-website comparison."""
    fetched_artworks = website_artworks
    if fetched_artworks is None:
        fetched = await fetch_institution_artworks(
            event_id=event_id,
            venue_id=venue_id,
            limit=limit,
            offset=offset,
        )
        fetched_artworks = fetched["artworks"]

    downloaded_images = await fetch_website_images(fetched_artworks)
    comparison = compare_pdf_and_website_artworks(
        artworks,
        fetched_artworks,
        downloaded_images=downloaded_images,
    )
    return {
        "website_artworks": fetched_artworks,
        **comparison,
    }