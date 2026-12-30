
import logging

from fastapi import APIRouter, HTTPException
from ..core.config import UPLOAD_DIR
from ..services.pipeline_service import run_pipeline

router = APIRouter(tags=["PDF extraction"])
CACHE = {}

logger = logging.getLogger(__name__)


@router.post("/extract/{pdf_id}")
def extract_pdf(pdf_id: str):
    path = UPLOAD_DIR / f"{pdf_id}.pdf"

    if not path.exists():
        raise HTTPException(404, "PDF not found. Upload it again.")

    try:
        result = run_pipeline(path, pdf_id)

        CACHE[pdf_id] = result

        return {
            "pdf_id": pdf_id,
            "status": "completed",
            "artwork_count": len(result["artworks"]),
            "artworks": result["artworks"],
            "pages": result["pages"],
            "images": result["images"],
            "warnings": result["warnings"],
        }

    except ValueError as exc:
        logger.exception("PDF validation/processing error for %s", pdf_id)
        raise HTTPException(400, str(exc)) from exc

    except Exception as exc:
        logger.exception("Unexpected PDF extraction error for %s", pdf_id)
        raise HTTPException(
            500,
            f"PDF processing failed: {str(exc)}"
        ) from exc


@router.get("/pdf/{pdf_id}/status")
def get_status(pdf_id: str):
    if pdf_id in CACHE:
        return {
            "pdf_id": pdf_id,
            "status": "completed",
            "artwork_count": len(CACHE[pdf_id]["artworks"]),
        }

    if (UPLOAD_DIR / f"{pdf_id}.pdf").exists():
        return {"pdf_id": pdf_id, "status": "uploaded"}

    raise HTTPException(404, "PDF not found.")
