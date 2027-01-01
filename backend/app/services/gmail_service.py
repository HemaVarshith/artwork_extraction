from __future__ import annotations

import base64
import logging
import re
import threading
from pathlib import Path
from typing import Any

import fitz

from ..core.config import (
    BACKEND_DIR,
    GMAIL_CREDENTIALS_FILE,
    GMAIL_MAX_RESULTS,
    GMAIL_SCOPES,
    GMAIL_TOKEN_FILE,
    MAX_UPLOAD_MB,
    UPLOAD_DIR,
)
from ..utils.file_utils import safe_filename, safe_id

logger = logging.getLogger(__name__)

_TOKEN_LOCK = threading.Lock()
_PREFIX_RE = re.compile(r"^(?:(?:re|fw|fwd)\s*[:_\-\s]+)+", re.I)
_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_STOP_WORDS = {"a", "an", "the", "of", "in", "on", "at", "to", "for", "and", "or", "by", "from"}


class GmailServiceError(Exception):
    """Raised when Gmail API configuration, auth, or requests fail."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _resolve_config_path(raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return BACKEND_DIR / path


def get_credentials_path() -> Path:
    return _resolve_config_path(GMAIL_CREDENTIALS_FILE)


def get_token_path() -> Path:
    return _resolve_config_path(GMAIL_TOKEN_FILE)


def _import_google_libs():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
    except ImportError as exc:
        raise GmailServiceError(
            503,
            "Gmail API libraries are not installed. Run: pip install -r backend/requirements.txt",
        ) from exc
    return Request, Credentials, InstalledAppFlow, build, HttpError


def _load_credentials(allow_refresh: bool = True):
    token_path = get_token_path()
    if not token_path.exists():
        return None

    Request, Credentials, _, _, _ = _import_google_libs()
    try:
        creds = Credentials.from_authorized_user_file(str(token_path), GMAIL_SCOPES)
    except Exception as exc:
        logger.warning("Failed to parse Gmail token file: %s", exc)
        return None

    if creds and creds.valid:
        return creds

    if allow_refresh and creds and creds.expired and creds.refresh_token:
        try:
            with _TOKEN_LOCK:
                creds.refresh(Request())
                token_path.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception as exc:
            logger.warning("Failed to refresh Gmail token: %s", exc)
            return None

    return None


def _build_gmail_service(creds=None):
    _, _, _, build, _ = _import_google_libs()
    active_creds = creds or _load_credentials(allow_refresh=True)
    if not active_creds:
        raise GmailServiceError(
            401,
            "Gmail is not connected. Click 'Connect Gmail' first to authorize read-only access.",
        )
    return build("gmail", "v1", credentials=active_creds, cache_discovery=False)


def _header_value(headers: list[dict[str, Any]], name: str) -> str:
    target = name.casefold()
    for item in headers or []:
        if str(item.get("name", "")).casefold() == target:
            return str(item.get("value", "")).strip()
    return ""


def normalize_subject(raw: str, strip_prefixes: bool = True) -> str:
    """Normalize email subjects and underscore-formatted sheet names for matching."""
    text = str(raw or "").replace("_", " ").replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if strip_prefixes:
        text = _PREFIX_RE.sub("", text).strip()
    text = _NON_ALNUM_RE.sub(" ", text)
    text = text.replace("_", " ")
    return re.sub(r"\s+", " ", text).strip().casefold()


def _subject_tokens(raw: str) -> list[str]:
    normalized = normalize_subject(raw, strip_prefixes=True)
    tokens = [tok for tok in normalized.split() if len(tok) >= 2 and tok not in _STOP_WORDS]
    if not tokens:
        tokens = [tok for tok in normalized.split() if tok]
    # Preserve order while deduplicating
    seen: set[str] = set()
    unique: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            unique.append(tok)
    return unique


def build_gmail_subject_query(subject: str, has_pdf_only: bool = False) -> str:
    """Build a resilient Gmail search query from a raw or underscore-formatted subject."""
    cleaned = subject.strip()
    if not cleaned:
        raise GmailServiceError(400, "Please enter an email subject to search.")

    tokens = _subject_tokens(cleaned)
    query_parts: list[str] = []
    if tokens:
        selected = tokens[:8]
        query_parts.append(f"subject:({' '.join(selected)})")
    else:
        safe_phrase = cleaned.replace('"', "")
        query_parts.append(f'subject:"{safe_phrase}"')

    if has_pdf_only:
        query_parts.append("has:attachment filename:pdf")

    return " ".join(query_parts)


def score_subject_match(query_subject: str, candidate_subject: str) -> tuple[bool, float]:
    """Return (is_exact_normalized, token_overlap_ratio)."""
    q_norm = normalize_subject(query_subject, strip_prefixes=True)
    c_norm = normalize_subject(candidate_subject, strip_prefixes=True)
    if not q_norm or not c_norm:
        return False, 0.0
    if q_norm == c_norm:
        return True, 1.0

    q_tokens = _subject_tokens(query_subject)
    if not q_tokens:
        return False, 0.0

    c_token_set = set(_subject_tokens(candidate_subject))
    matched = sum(1 for tok in q_tokens if tok in c_token_set)
    ratio = matched / len(q_tokens)
    return False, round(ratio, 3)


def extract_pdf_attachments_from_payload(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Recursively collect PDF attachment metadata from a Gmail message payload."""
    attachments: list[dict[str, Any]] = []

    def walk(part: dict[str, Any]) -> None:
        if not isinstance(part, dict):
            return
        filename = str(part.get("filename") or "").strip()
        mime_type = str(part.get("mimeType") or "").strip().lower()
        body = part.get("body") or {}
        attachment_id = body.get("attachmentId")
        inline_data = body.get("data")
        size = int(body.get("size") or 0)

        is_pdf = (
            mime_type == "application/pdf"
            or filename.lower().endswith(".pdf")
        )
        if is_pdf and (attachment_id or inline_data):
            attachments.append(
                {
                    "attachment_id": attachment_id or f"inline:{part.get('partId', len(attachments))}",
                    "part_id": str(part.get("partId") or ""),
                    "filename": filename or f"attachment-{len(attachments) + 1}.pdf",
                    "mime_type": mime_type or "application/pdf",
                    "size": size,
                    "inline": not bool(attachment_id),
                }
            )

        for child in part.get("parts") or []:
            walk(child)

    if payload:
        walk(payload)
    return attachments


def get_gmail_status() -> dict[str, Any]:
    """Return non-sensitive Gmail OAuth configuration and connection status."""
    creds_path = get_credentials_path()
    token_path = get_token_path()
    credentials_configured = creds_path.exists()
    token_exists = token_path.exists()

    if not token_exists:
        return {
            "credentials_configured": credentials_configured,
            "token_present": False,
            "connected": False,
            "email_address": None,
            "scopes": GMAIL_SCOPES,
            "error": None,
        }

    try:
        creds = _load_credentials(allow_refresh=True)
        if not creds:
            return {
                "credentials_configured": credentials_configured,
                "token_present": True,
                "connected": False,
                "email_address": None,
                "scopes": GMAIL_SCOPES,
                "error": "Saved Gmail authorization expired. Please click 'Connect Gmail' again.",
            }
        service = _build_gmail_service(creds)
        profile = service.users().getProfile(userId="me").execute()
        return {
            "credentials_configured": credentials_configured,
            "token_present": True,
            "connected": True,
            "email_address": profile.get("emailAddress"),
            "scopes": GMAIL_SCOPES,
            "error": None,
        }
    except GmailServiceError as exc:
        return {
            "credentials_configured": credentials_configured,
            "token_present": token_exists,
            "connected": False,
            "email_address": None,
            "scopes": GMAIL_SCOPES,
            "error": exc.detail,
        }
    except Exception as exc:
        logger.warning("Gmail status check failed: %s", exc)
        return {
            "credentials_configured": credentials_configured,
            "token_present": token_exists,
            "connected": False,
            "email_address": None,
            "scopes": GMAIL_SCOPES,
            "error": "Could not verify Gmail connection. Try reconnecting Gmail.",
        }


def connect_gmail() -> dict[str, Any]:
    """Run local OAuth 2.0 browser authorization and store token.json."""
    creds_path = get_credentials_path()
    if not creds_path.exists():
        raise GmailServiceError(
            503,
            "Gmail credentials.json was not found in backend/. Place your Google Cloud Desktop OAuth JSON at backend/credentials.json.",
        )

    _, _, InstalledAppFlow, _, _ = _import_google_libs()
    token_path = get_token_path()

    try:
        with _TOKEN_LOCK:
            flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), GMAIL_SCOPES)
            creds = flow.run_local_server(port=0, open_browser=True)
            token_path.write_text(creds.to_json(), encoding="utf-8")
    except GmailServiceError:
        raise
    except Exception as exc:
        logger.exception("Gmail OAuth authorization failed")
        raise GmailServiceError(
            500,
            f"Gmail authorization failed: {exc}",
        ) from exc

    return get_gmail_status()


def disconnect_gmail() -> dict[str, Any]:
    """Remove the saved Gmail token file without deleting credentials.json."""
    token_path = get_token_path()
    with _TOKEN_LOCK:
        token_path.unlink(missing_ok=True)
    return {
        "disconnected": True,
        "credentials_configured": get_credentials_path().exists(),
        "connected": False,
        "email_address": None,
    }


def search_emails(
    subject: str,
    max_results: int | None = None,
    has_pdf_only: bool = False,
) -> dict[str, Any]:
    """Search Gmail for emails matching a subject and return PDF attachment metadata."""
    cleaned_subject = (subject or "").strip()
    if not cleaned_subject:
        raise GmailServiceError(400, "Please enter an email subject to search.")

    limit = max(1, min(int(max_results or GMAIL_MAX_RESULTS), 50))
    query = build_gmail_subject_query(cleaned_subject, has_pdf_only=has_pdf_only)
    _, _, _, _, HttpError = _import_google_libs()
    service = _build_gmail_service()

    try:
        listing = (
            service.users()
            .messages()
            .list(userId="me", q=query, maxResults=limit)
            .execute()
        )
        refs = listing.get("messages") or []

        # Fallback: if tokenized subject query returns nothing, try loose keyword search
        if not refs:
            tokens = _subject_tokens(cleaned_subject)[:5]
            if tokens:
                fallback_q = " ".join(tokens)
                if has_pdf_only:
                    fallback_q += " has:attachment filename:pdf"
                listing = (
                    service.users()
                    .messages()
                    .list(userId="me", q=fallback_q, maxResults=limit)
                    .execute()
                )
                refs = listing.get("messages") or []
                if refs:
                    query = fallback_q

        messages: list[dict[str, Any]] = []
        for ref in refs:
            msg_id = ref.get("id")
            if not msg_id:
                continue
            detail = (
                service.users()
                .messages()
                .get(userId="me", id=msg_id, format="full")
                .execute()
            )
            payload = detail.get("payload") or {}
            headers = payload.get("headers") or []
            msg_subject = _header_value(headers, "Subject") or "(No subject)"
            attachments = extract_pdf_attachments_from_payload(payload)
            is_exact, score = score_subject_match(cleaned_subject, msg_subject)

            if has_pdf_only and not attachments:
                continue

            messages.append(
                {
                    "message_id": msg_id,
                    "thread_id": detail.get("threadId"),
                    "subject": msg_subject,
                    "from": _header_value(headers, "From"),
                    "date": _header_value(headers, "Date"),
                    "snippet": str(detail.get("snippet") or "").strip(),
                    "attachments": attachments,
                    "pdf_count": len(attachments),
                    "exact_subject_match": is_exact,
                    "match_score": score,
                }
            )
    except GmailServiceError:
        raise
    except HttpError as exc:
        status = getattr(getattr(exc, "resp", None), "status", 502) or 502
        logger.warning("Gmail API search failed (%s): %s", status, exc)
        raise GmailServiceError(
            int(status) if 400 <= int(status) < 600 else 502,
            f"Gmail search failed (HTTP {status}). Check permissions or reconnect Gmail.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected Gmail search error")
        raise GmailServiceError(502, f"Gmail search failed: {exc}") from exc

    messages.sort(key=lambda item: (item["exact_subject_match"], item["match_score"]), reverse=True)
    exact_matches = [item for item in messages if item["exact_subject_match"]]
    effective_count = len(exact_matches) if exact_matches else len(messages)

    return {
        "query": query,
        "searched_subject": cleaned_subject,
        "match_count": len(messages),
        "exact_match_count": len(exact_matches),
        "is_duplicate": effective_count > 1,
        "messages": messages,
    }


def _find_inline_part_data(payload: dict[str, Any] | None, target_part_id: str) -> tuple[str | None, str | None]:
    def walk(part: dict[str, Any]) -> tuple[str | None, str | None]:
        if not isinstance(part, dict):
            return None, None
        body = part.get("body") or {}
        if str(part.get("partId") or "") == target_part_id and body.get("data"):
            return str(body.get("data")), str(part.get("filename") or "") or None
        for child in part.get("parts") or []:
            found_data, found_name = walk(child)
            if found_data:
                return found_data, found_name
        return None, None

    return walk(payload or {})


def _validate_saved_pdf(path: Path) -> int:
    try:
        doc = fitz.open(path)
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise GmailServiceError(400, "The selected email attachment is not a valid PDF.") from exc

    try:
        count = len(doc)
        if count < 1:
            raise GmailServiceError(400, "The selected PDF attachment has no pages.")
        return count
    finally:
        doc.close()


def import_pdf_attachment(
    message_id: str,
    attachment_id: str,
    filename: str | None = None,
) -> dict[str, Any]:
    """Download a PDF attachment from Gmail into UPLOAD_DIR for standard extraction."""
    msg_id = (message_id or "").strip()
    att_id = (attachment_id or "").strip()
    if not msg_id or not att_id:
        raise GmailServiceError(400, "Both message_id and attachment_id are required.")

    _, _, _, _, HttpError = _import_google_libs()
    service = _build_gmail_service()

    try:
        msg_detail = (
            service.users()
            .messages()
            .get(userId="me", id=msg_id, format="full")
            .execute()
        )
        headers = (msg_detail.get("payload") or {}).get("headers") or []
        subject = _header_value(headers, "Subject") or "(No subject)"

        if att_id.startswith("inline:"):
            part_id = att_id.split(":", 1)[1]
            encoded_data, found_name = _find_inline_part_data(msg_detail.get("payload"), part_id)
            if not encoded_data:
                raise GmailServiceError(404, "Inline PDF attachment was not found in that email.")
            if not filename and found_name:
                filename = found_name
        else:
            attachment = (
                service.users()
                .messages()
                .attachments()
                .get(userId="me", messageId=msg_id, id=att_id)
                .execute()
            )
            encoded_data = attachment.get("data")
            if not encoded_data:
                raise GmailServiceError(404, "Attachment data was empty or unavailable.")
            if not filename:
                for meta in extract_pdf_attachments_from_payload(msg_detail.get("payload")):
                    if meta["attachment_id"] == att_id:
                        filename = meta["filename"]
                        break

        raw_bytes = base64.urlsafe_b64decode(encoded_data.encode("utf-8"))
    except GmailServiceError:
        raise
    except HttpError as exc:
        status = getattr(getattr(exc, "resp", None), "status", 502) or 502
        logger.warning("Gmail API attachment download failed (%s): %s", status, exc)
        raise GmailServiceError(
            int(status) if 400 <= int(status) < 600 else 502,
            f"Could not download PDF attachment from Gmail (HTTP {status}).",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error downloading Gmail attachment")
        raise GmailServiceError(502, f"Could not download PDF attachment: {exc}") from exc

    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise GmailServiceError(413, f"PDF attachment exceeds the {MAX_UPLOAD_MB} MB upload limit.")

    if not raw_bytes.startswith(b"%PDF") and not (filename or "").lower().endswith(".pdf"):
        raise GmailServiceError(400, "The selected attachment is not a PDF file.")

    pdf_id = safe_id()
    cleaned_name = safe_filename(filename or "gmail-attachment.pdf")
    if not cleaned_name.lower().endswith(".pdf"):
        cleaned_name = f"{cleaned_name}.pdf"

    target = UPLOAD_DIR / f"{pdf_id}.pdf"
    try:
        target.write_bytes(raw_bytes)
        page_count = _validate_saved_pdf(target)
    except GmailServiceError:
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise GmailServiceError(500, "Could not save the downloaded PDF attachment.") from exc

    return {
        "pdf_id": pdf_id,
        "filename": cleaned_name,
        "page_count": page_count,
        "size": len(raw_bytes),
        "status": "uploaded",
        "source": "gmail",
        "message_id": msg_id,
        "subject": subject,
    }
