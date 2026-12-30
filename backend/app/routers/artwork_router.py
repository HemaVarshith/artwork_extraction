from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .extraction_router import CACHE
from ..services.pipeline_service import compare_with_website_api
from ..services.website_api_service import (
    WebsiteAPIError,
    fetch_institution_artworks,
    get_api_configuration_status,
    normalize_website_artwork,
    test_api_connection,
)

router = APIRouter(tags=["Artworks"])


class WebsiteConnectionRequest(BaseModel):
    event_id: Optional[str] = None
    venue_id: Optional[str] = None


class WebsiteFetchRequest(BaseModel):
    event_id: Optional[str] = None
    venue_id: Optional[str] = None
    limit: Optional[int] = None
    offset: int = 0


class WebsiteCompareRequest(BaseModel):
    event_id: Optional[str] = None
    venue_id: Optional[str] = None
    limit: Optional[int] = None
    offset: int = 0
    website_artworks: Optional[list[dict[str, Any]]] = None


@router.get("/artworks/{pdf_id}")
def list_artworks(pdf_id: str):
    data = CACHE.get(pdf_id)
    if not data:
        raise HTTPException(404, "No extraction result found for this PDF.")
    return {"pdf_id": pdf_id, "count": len(data["artworks"]), "artworks": data["artworks"]}


@router.get("/artworks/{pdf_id}/{artwork_id}")
def get_artwork(pdf_id: str, artwork_id: str):
    data = CACHE.get(pdf_id)
    if not data:
        raise HTTPException(404, "No extraction result found for this PDF.")
    item = next((x for x in data["artworks"] if x["id"] == artwork_id), None)
    if not item:
        raise HTTPException(404, "Artwork not found.")
    return item


@router.get("/pdf/{pdf_id}/pages")
def get_pages(pdf_id: str):
    data = CACHE.get(pdf_id)
    if not data:
        raise HTTPException(404, "No extraction result found for this PDF.")
    return data["pages"]


@router.get("/website-api/status")
def website_api_status():
    return get_api_configuration_status()


@router.post("/website-api/test-connection")
async def test_website_api(payload: WebsiteConnectionRequest | None = None):
    try:
        return await test_api_connection(
            event_id=payload.event_id if payload else None,
            venue_id=payload.venue_id if payload else None,
        )
    except WebsiteAPIError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("/website-api/fetch-artworks")
async def fetch_website_artworks(payload: WebsiteFetchRequest):
    try:
        return await fetch_institution_artworks(
            event_id=payload.event_id,
            venue_id=payload.venue_id,
            limit=payload.limit,
            offset=payload.offset,
        )
    except WebsiteAPIError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("/artworks/{pdf_id}/compare-website")
async def compare_artwork_with_website(pdf_id: str, payload: WebsiteCompareRequest):
    data = CACHE.get(pdf_id)
    if not data:
        raise HTTPException(404, "No extraction result found for this PDF.")

    provided_artworks = None
    if payload.website_artworks is not None:
        provided_artworks = [
            normalize_website_artwork(item, index=index)
            for index, item in enumerate(payload.website_artworks)
        ]

    try:
        result = await compare_with_website_api(
            artworks=data["artworks"],
            event_id=payload.event_id,
            venue_id=payload.venue_id,
            limit=payload.limit,
            offset=payload.offset,
            website_artworks=provided_artworks,
        )
    except WebsiteAPIError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    for artwork in data["artworks"]:
        artwork_id = artwork.get("id")
        match = result["matches"].get(artwork_id)
        if match:
            artwork["api_comparison"] = match

    data["website_comparison"] = result

    return {
        "pdf_id": pdf_id,
        "event_id": payload.event_id,
        "venue_id": payload.venue_id,
        "summary": result["summary"],
        "comparisons": result["comparisons"],
        "website_artworks": result["website_artworks"],
        "artworks": data["artworks"],
    }