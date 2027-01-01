from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import MagicMock, patch

import fitz
import pytest

from app.services import gmail_service


def _make_sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Sample Artwork Catalogue")
    data = doc.tobytes()
    doc.close()
    return data


def test_normalize_subject_handles_underscores_and_prefixes():
    sheet_name = "Fwd__Preview__Gagosian_at_Art_Basel_Miami"
    real_subject = "Fwd: Preview: Gagosian at Art Basel Miami"
    assert gmail_service.normalize_subject(sheet_name) == gmail_service.normalize_subject(real_subject)
    assert gmail_service.normalize_subject(sheet_name) == "preview gagosian at art basel miami"


def test_build_gmail_subject_query_with_and_without_pdf_filter():
    q = gmail_service.build_gmail_subject_query("FW__Preview__Gagosian_at_Art_Basel_Miami", has_pdf_only=True)
    assert q.startswith("subject:(")
    assert "preview" in q
    assert "gagosian" in q
    assert "has:attachment filename:pdf" in q

    q_plain = gmail_service.build_gmail_subject_query("Happy_New_Year_from_CJG!", has_pdf_only=False)
    assert "has:attachment" not in q_plain
    assert "happy" in q_plain
    assert "year" in q_plain


def test_score_subject_match_exact_and_partial():
    exact, score = gmail_service.score_subject_match(
        "Fwd__Preview__Gagosian_at_Art_Basel_Miami",
        "Preview: Gagosian at Art Basel Miami",
    )
    assert exact is True
    assert score == 1.0

    exact2, score2 = gmail_service.score_subject_match(
        "Preview Gagosian Art Basel Miami",
        "Preview Gagosian Paris 2026",
    )
    assert exact2 is False
    assert 0.0 < score2 < 1.0


def test_extract_pdf_attachments_nested_mime_parts():
    payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {"partId": "0", "mimeType": "text/plain", "body": {"size": 100}},
            {
                "partId": "1",
                "mimeType": "multipart/related",
                "parts": [
                    {
                        "partId": "1.0",
                        "filename": "logo.png",
                        "mimeType": "image/png",
                        "body": {"attachmentId": "att-img", "size": 500},
                    },
                    {
                        "partId": "1.1",
                        "filename": "Catalogue_2026.pdf",
                        "mimeType": "application/pdf",
                        "body": {"attachmentId": "att-pdf-1", "size": 12345},
                    },
                    {
                        "partId": "1.2",
                        "filename": "Checklist.PDF",
                        "mimeType": "application/octet-stream",
                        "body": {"data": "JVBERi0xLjQK", "size": 250},
                    },
                ],
            },
        ],
    }

    found = gmail_service.extract_pdf_attachments_from_payload(payload)
    assert len(found) == 2
    assert found[0]["attachment_id"] == "att-pdf-1"
    assert found[0]["filename"] == "Catalogue_2026.pdf"
    assert found[0]["inline"] is False
    assert found[1]["attachment_id"] == "inline:1.2"
    assert found[1]["filename"] == "Checklist.PDF"
    assert found[1]["inline"] is True


def test_search_emails_detects_duplicate_subjects():
    fake_service = MagicMock()
    fake_service.users().messages().list().execute.return_value = {
        "messages": [{"id": "m1"}, {"id": "m2"}]
    }

    def get_message(userId, id, format):
        req = MagicMock()
        req.execute.return_value = {
            "id": id,
            "threadId": f"t-{id}",
            "snippet": f"Snippet for {id}",
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Fwd: Preview: Gagosian at Art Basel Miami"},
                    {"name": "From", "value": "gallery@example.com"},
                    {"name": "Date", "value": "Mon, 29 Dec 2026 10:00:00 +0000"},
                ],
                "parts": [
                    {
                        "partId": "1",
                        "filename": f"{id}.pdf",
                        "mimeType": "application/pdf",
                        "body": {"attachmentId": f"att-{id}", "size": 1000},
                    }
                ],
            },
        }
        return req

    fake_service.users().messages().get.side_effect = get_message

    with patch.object(gmail_service, "_build_gmail_service", return_value=fake_service):
        result = gmail_service.search_emails(
            "Fwd__Preview__Gagosian_at_Art_Basel_Miami",
            has_pdf_only=True,
        )

    assert result["match_count"] == 2
    assert result["exact_match_count"] == 2
    assert result["is_duplicate"] is True
    assert all(m["pdf_count"] == 1 for m in result["messages"])


def test_import_pdf_attachment_saves_and_validates_pdf(tmp_path: Path):
    pdf_bytes = _make_sample_pdf_bytes()
    encoded = base64.urlsafe_b64encode(pdf_bytes).decode("utf-8")

    fake_service = MagicMock()
    fake_service.users().messages().get().execute.return_value = {
        "id": "m1",
        "payload": {
            "headers": [{"name": "Subject", "value": "Gagosian Preview"}],
            "parts": [
                {
                    "partId": "1",
                    "filename": "Preview Catalogue.pdf",
                    "mimeType": "application/pdf",
                    "body": {"attachmentId": "att-1", "size": len(pdf_bytes)},
                }
            ],
        },
    }
    fake_service.users().messages().attachments().get().execute.return_value = {
        "data": encoded
    }

    with (
        patch.object(gmail_service, "_build_gmail_service", return_value=fake_service),
        patch.object(gmail_service, "UPLOAD_DIR", tmp_path),
    ):
        result = gmail_service.import_pdf_attachment("m1", "att-1")

    assert result["status"] == "uploaded"
    assert result["source"] == "gmail"
    assert result["page_count"] == 1
    assert result["filename"].endswith(".pdf")
    saved_file = tmp_path / f"{result['pdf_id']}.pdf"
    assert saved_file.exists()


def test_import_pdf_attachment_rejects_invalid_bytes(tmp_path: Path):
    encoded = base64.urlsafe_b64encode(b"not a real pdf").decode("utf-8")
    fake_service = MagicMock()
    fake_service.users().messages().get().execute.return_value = {
        "id": "m1",
        "payload": {"headers": [{"name": "Subject", "value": "Broken"}]},
    }
    fake_service.users().messages().attachments().get().execute.return_value = {
        "data": encoded
    }

    with (
        patch.object(gmail_service, "_build_gmail_service", return_value=fake_service),
        patch.object(gmail_service, "UPLOAD_DIR", tmp_path),
    ):
        with pytest.raises(gmail_service.GmailServiceError) as exc_info:
            gmail_service.import_pdf_attachment("m1", "att-1", "broken.pdf")

    assert exc_info.value.status_code == 400
    assert list(tmp_path.glob("*.pdf")) == []


def test_get_gmail_status_without_token_or_secrets(tmp_path: Path):
    creds_file = tmp_path / "credentials.json"
    creds_file.write_text('{"installed":{"client_id":"secret"}}', encoding="utf-8")
    token_file = tmp_path / "token.json"

    with (
        patch.object(gmail_service, "get_credentials_path", return_value=creds_file),
        patch.object(gmail_service, "get_token_path", return_value=token_file),
    ):
        status = gmail_service.get_gmail_status()

    assert status["credentials_configured"] is True
    assert status["token_present"] is False
    assert status["connected"] is False
    assert status["email_address"] is None
    assert "secret" not in str(status)
