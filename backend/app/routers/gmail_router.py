from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..services.gmail_service import (
    GmailServiceError,
    connect_gmail,
    disconnect_gmail,
    get_gmail_status,
    import_pdf_attachment,
    search_emails,
)

router = APIRouter(prefix="/gmail", tags=["Gmail"])


class GmailSearchRequest(BaseModel):
    subject: str = Field(..., min_length=1, description="Email subject to search in Gmail.")
    max_results: Optional[int] = Field(default=20, ge=1, le=50)
    has_pdf_only: bool = False


class GmailImportRequest(BaseModel):
    message_id: str = Field(..., min_length=1)
    attachment_id: str = Field(..., min_length=1)
    filename: Optional[str] = None


@router.get("/status")
async def gmail_status():
    return await asyncio.to_thread(get_gmail_status)


@router.post("/connect")
async def gmail_connect():
    try:
        return await asyncio.to_thread(connect_gmail)
    except GmailServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("/disconnect")
async def gmail_disconnect():
    return await asyncio.to_thread(disconnect_gmail)


@router.post("/search")
async def gmail_search(payload: GmailSearchRequest):
    try:
        return await asyncio.to_thread(
            search_emails,
            payload.subject,
            payload.max_results,
            payload.has_pdf_only,
        )
    except GmailServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("/import-pdf")
async def gmail_import_pdf(payload: GmailImportRequest):
    try:
        return await asyncio.to_thread(
            import_pdf_attachment,
            payload.message_id,
            payload.attachment_id,
            payload.filename,
        )
    except GmailServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
