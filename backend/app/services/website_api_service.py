from __future__ import annotations

import asyncio
import http.client
import json
import logging
import socket
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from ..core.config import (
    WEBSITE_API_AUTH_HEADER,
    WEBSITE_API_AUTH_PARAM,
    WEBSITE_API_AUTH_TYPE,
    WEBSITE_API_EVENT_ID_PARAM,
    WEBSITE_API_KEY,
    WEBSITE_API_KEY_PREFIX,
    WEBSITE_API_LIMIT_PARAM,
    WEBSITE_API_METHOD,
    WEBSITE_API_NUMERIC_IDS,
    WEBSITE_API_OFFSET_PARAM,
    WEBSITE_API_PAGE_SIZE,
    WEBSITE_API_TIMEOUT,
    WEBSITE_API_URL,
    WEBSITE_API_VENUE_IDS_AS_LIST,
    WEBSITE_API_VENUE_ID_PARAM,
)

logger = logging.getLogger(__name__)

MAX_API_PAGES = 50
MAX_REDIRECTS = 5


class WebsiteAPIError(Exception):
    """Raised when external website API configuration or requests fail."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def get_api_configuration_status() -> dict[str, Any]:
    """Return non-sensitive backend configuration status without exposing secrets."""
    api_url_configured = bool(WEBSITE_API_URL)
    api_key_configured = bool(WEBSITE_API_KEY)
    return {
        "configured": api_url_configured and api_key_configured,
        "api_url_configured": api_url_configured,
        "api_key_configured": api_key_configured,
        "auth_type": WEBSITE_API_AUTH_TYPE,
        "method": WEBSITE_API_METHOD,
    }


def _require_credentials() -> tuple[str, str]:
    if not WEBSITE_API_URL:
        raise WebsiteAPIError(
            503,
            "External website API URL is not configured. Set WEBSITE_API_URL in backend/.env.",
        )
    if WEBSITE_API_AUTH_TYPE.lower() != "none" and not WEBSITE_API_KEY:
        raise WebsiteAPIError(
            503,
            "External website API key is not configured. Set WEBSITE_API_KEY in backend/.env.",
        )
    return WEBSITE_API_URL.rstrip("/"), WEBSITE_API_KEY


def _coerce_id_value(value: str | None) -> str | int | None:
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    if WEBSITE_API_NUMERIC_IDS and cleaned.isdigit():
        return int(cleaned)
    return cleaned


def _coerce_id_list(value: str | None) -> list[str | int]:
    cleaned = (value or "").strip()
    if not cleaned:
        return []
    parts = [part.strip() for part in cleaned.split(",") if part.strip()]
    coerced = [_coerce_id_value(part) for part in parts]
    return [item for item in coerced if item is not None]


def _is_list_param(param_name: str, default_list_flag: bool = False) -> bool:
    return (
        default_list_flag
        or param_name.endswith("_ids")
        or param_name.endswith("Ids")
    )


def _build_auth_headers(api_key: str) -> dict[str, str]:
    headers: dict[str, str] = {"Accept": "application/json"}
    auth_type = WEBSITE_API_AUTH_TYPE.lower()

    if auth_type == "bearer":
        prefix = f"{WEBSITE_API_KEY_PREFIX} " if WEBSITE_API_KEY_PREFIX else ""
        headers[WEBSITE_API_AUTH_HEADER or "Authorization"] = f"{prefix}{api_key}"
    elif auth_type == "header":
        headers[WEBSITE_API_AUTH_HEADER or "X-API-Key"] = api_key

    return headers


def _build_auth_query_params(api_key: str) -> dict[str, str]:
    if WEBSITE_API_AUTH_TYPE.lower() == "query":
        return {WEBSITE_API_AUTH_PARAM or "api_key": api_key}
    return {}


def _build_request_payload(
    event_id: str | None = None,
    venue_id: str | None = None,
    limit: int = WEBSITE_API_PAGE_SIZE,
    offset: int = 0,
) -> dict[str, Any]:
    """Build API payload using limit, offset, event_id(s), and venue_id(s)."""
    payload: dict[str, Any] = {
        WEBSITE_API_LIMIT_PARAM: max(1, int(limit)),
        WEBSITE_API_OFFSET_PARAM: max(0, int(offset)),
    }

    if _is_list_param(WEBSITE_API_EVENT_ID_PARAM):
        event_list = _coerce_id_list(event_id)
        if event_list:
            payload[WEBSITE_API_EVENT_ID_PARAM] = event_list
    else:
        coerced_event = _coerce_id_value(event_id)
        if coerced_event is not None:
            payload[WEBSITE_API_EVENT_ID_PARAM] = coerced_event

    if _is_list_param(WEBSITE_API_VENUE_ID_PARAM, WEBSITE_API_VENUE_IDS_AS_LIST):
        venue_list = _coerce_id_list(venue_id)
        if venue_list:
            payload[WEBSITE_API_VENUE_ID_PARAM] = venue_list
    else:
        coerced_venue = _coerce_id_value(venue_id)
        if coerced_venue is not None:
            payload[WEBSITE_API_VENUE_ID_PARAM] = coerced_venue

    if WEBSITE_API_AUTH_TYPE.lower() == "body" and WEBSITE_API_KEY:
        payload[WEBSITE_API_AUTH_PARAM or "api_key"] = WEBSITE_API_KEY

    return payload


def _extract_error_message(raw_body: bytes, status_code: int) -> str:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if isinstance(payload, dict):
            for key in ("detail", "message", "error", "error_description"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    except Exception:
        pass
    return f"External API returned HTTP {status_code}."


def _build_target_path(base_path: str, existing_query: str, extra_params: dict[str, Any]) -> str:
    path = base_path or "/"
    query_pairs = parse_qsl(existing_query, keep_blank_values=True)
    for key, value in extra_params.items():
        if value is None:
            continue
        if isinstance(value, list):
            for item in value:
                query_pairs.append((str(key), str(item)))
        else:
            query_pairs.append((str(key), str(value)))
    if query_pairs:
        return f"{path}?{urlencode(query_pairs)}"
    return path


def _open_http_connection(scheme: str, hostname: str, port: int | None) -> http.client.HTTPConnection:
    if scheme == "https":
        return http.client.HTTPSConnection(
            hostname,
            port or 443,
            timeout=WEBSITE_API_TIMEOUT,
        )
    if scheme == "http":
        return http.client.HTTPConnection(
            hostname,
            port or 80,
            timeout=WEBSITE_API_TIMEOUT,
        )
    raise WebsiteAPIError(400, f"Unsupported URL scheme: {scheme}")


def _send_api_request_sync(
    url: str,
    headers: dict[str, str],
    payload_data: dict[str, Any],
    method: str,
) -> dict[str, Any] | list[Any]:
    current_url = url
    current_method = method.upper()
    current_payload = dict(payload_data)

    for _ in range(MAX_REDIRECTS + 1):
        parsed = urlsplit(current_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise WebsiteAPIError(400, "Invalid WEBSITE_API_URL configuration.")

        request_headers = dict(headers)
        query_auth = _build_auth_query_params(WEBSITE_API_KEY)

        if current_method in {"POST", "PUT", "PATCH"}:
            target_path = _build_target_path(parsed.path, parsed.query, query_auth)
            body: bytes | None = json.dumps(current_payload).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        else:
            merged_query = {**current_payload, **query_auth}
            target_path = _build_target_path(parsed.path, parsed.query, merged_query)
            body = None

        conn = _open_http_connection(parsed.scheme, parsed.hostname, parsed.port)
        try:
            conn.request(current_method, target_path, body=body, headers=request_headers)
            response = conn.getresponse()
            status_code = response.status
            raw_body = response.read()
            location = response.getheader("Location")
        except (TimeoutError, socket.timeout) as exc:
            logger.warning("Website API request timed out: %s", exc)
            raise WebsiteAPIError(504, "Connection to the external website API timed out.") from exc
        except (http.client.HTTPException, OSError) as exc:
            logger.warning("Website API network error: %s", exc)
            raise WebsiteAPIError(502, "Could not reach the external website API.") from exc
        finally:
            conn.close()

        if status_code in {301, 302, 303, 307, 308} and location:
            current_url = urljoin(current_url, location)
            if status_code == 303:
                current_method = "GET"
                current_payload = {}
            continue

        if status_code in {401, 403}:
            upstream_detail = _extract_error_message(raw_body, status_code)
            raise WebsiteAPIError(
                status_code,
                f"Authentication failed ({upstream_detail}). Verify WEBSITE_API_KEY and auth settings.",
            )
        if status_code == 404:
            raise WebsiteAPIError(404, "The requested event/venue or API endpoint was not found.")
        if status_code == 429:
            raise WebsiteAPIError(429, "External website API rate limit exceeded. Please try again later.")
        if status_code >= 400:
            raise WebsiteAPIError(502, _extract_error_message(raw_body, status_code))

        if not raw_body or not raw_body.strip():
            return {}

        try:
            return json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WebsiteAPIError(502, "External website API returned an invalid JSON response.") from exc

    raise WebsiteAPIError(502, "External website API exceeded maximum redirects.")


def _extract_items_and_total(
    payload: dict[str, Any] | list[Any],
) -> tuple[list[dict[str, Any]], int | None, bool | None]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)], None, None

    if not isinstance(payload, dict):
        raise WebsiteAPIError(502, "External website API returned an unexpected JSON structure.")

    wrapper_keys = (
        "artworks",
        "items",
        "results",
        "records",
        "data",
        "objects",
        "works",
        "rows",
        "list",
    )
    items: list[dict[str, Any]] = []
    for key in wrapper_keys:
        candidate = payload.get(key)
        if isinstance(candidate, list):
            items = [item for item in candidate if isinstance(item, dict)]
            break
        if isinstance(candidate, dict):
            for nested_key in wrapper_keys:
                nested = candidate.get(nested_key)
                if isinstance(nested, list):
                    items = [item for item in nested if isinstance(item, dict)]
                    break
            if items:
                break

    pagination = payload.get("pagination") if isinstance(payload.get("pagination"), dict) else payload
    total = pagination.get("total") or pagination.get("total_count") or pagination.get("count")
    total_int = int(total) if isinstance(total, (int, float)) else None
    has_more = pagination.get("has_more") if isinstance(pagination.get("has_more"), bool) else None
    return items, total_int, has_more


def _first_non_empty(raw: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = raw.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            parts = []
            for item in value:
                if isinstance(item, dict):
                    nested = (
                        item.get("name")
                        or item.get("full_name")
                        or item.get("label")
                        or item.get("title")
                        or item.get("value")
                    )
                    if nested is not None and str(nested).strip():
                        parts.append(str(nested).strip())
                elif item is not None and str(item).strip():
                    parts.append(str(item).strip())
            if parts:
                return ", ".join(parts)
            continue
        if isinstance(value, dict):
            nested = (
                value.get("name")
                or value.get("full_name")
                or value.get("label")
                or value.get("display")
                or value.get("title")
                or value.get("value")
            )
            if nested is not None and str(nested).strip():
                return str(nested).strip()
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _extract_image_url_from_item(item: Any) -> str | None:
    if isinstance(item, str):
        text = item.strip()
        return text or None
    if isinstance(item, dict):
        for key in (
            "large",
            "medium",
            "small",
            "original",
            "url",
            "src",
            "image_url",
            "primary_image",
            "largeImagePreviewUrl",
            "imagePreviewUrl",
            "thumbnail",
            "thumbnail_url",
        ):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _extract_image_url(raw: dict[str, Any]) -> str | None:
    for key in (
        "image_url",
        "primary_image",
        "largeImagePreviewUrl",
        "imagePreviewUrl",
        "thumbnail_url",
        "image",
        "images",
    ):
        value = raw.get(key)
        if value is None:
            continue
        if isinstance(value, list):
            for entry in value:
                extracted = _extract_image_url_from_item(entry)
                if extracted:
                    return extracted
            continue
        extracted = _extract_image_url_from_item(value)
        if extracted:
            return extracted
    return None


def _normalize_dimensions(raw: dict[str, Any]) -> dict[str, str | None]:
    raw_dim = raw.get("dimensions") or raw.get("size")
    if isinstance(raw_dim, dict):
        original = _first_non_empty(raw_dim, ("original", "formatted", "display", "text"))
        height = _first_non_empty(raw_dim, ("height", "h"))
        width = _first_non_empty(raw_dim, ("width", "w"))
        depth = _first_non_empty(raw_dim, ("depth", "d"))
        unit = _first_non_empty(raw_dim, ("unit", "units"))
        if not original and (height or width):
            parts = [part for part in (height, width, depth) if part]
            original = " x ".join(parts) + (f" {unit}" if unit else "")
        return {
            "original": original,
            "height": height,
            "width": width,
            "depth": depth,
            "unit": unit,
        }

    original = str(raw_dim).strip() if raw_dim else _first_non_empty(
        raw, ("dimensions_formatted", "dimension_text", "size_text")
    )
    height = _first_non_empty(raw, ("height",))
    width = _first_non_empty(raw, ("width",))
    depth = _first_non_empty(raw, ("depth",))
    unit = _first_non_empty(raw, ("dimension_unit", "unit", "units"))
    if not original and (height or width):
        parts = [part for part in (height, width, depth) if part]
        original = " x ".join(parts) + (f" {unit}" if unit else "")

    return {
        "original": original,
        "height": height,
        "width": width,
        "depth": depth,
        "unit": unit,
    }


def normalize_website_artwork(raw: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """Normalize one external website API artwork object into the internal schema."""
    if "dimensions" in raw and isinstance(raw.get("dimensions"), dict) and "artwork_title" in raw:
        updated = dict(raw)
        if not updated.get("year_created") and updated.get("work_year") is not None:
            updated["year_created"] = _first_non_empty(updated, ("work_year",))
        if not updated.get("image_url"):
            updated["image_url"] = _extract_image_url(updated)
        return updated

    external_id = _first_non_empty(raw, ("id", "artwork_id", "uuid", "object_id"))
    inventory_code = _first_non_empty(
        raw, ("inventory_code", "inventory_number", "accession_number", "catalog_number", "sku", "reference")
    )
    artist_name = _first_non_empty(
        raw, ("artist_name", "artist", "artists", "creator", "maker", "author")
    )
    artwork_title = _first_non_empty(
        raw, ("artwork_title", "title", "object_name", "name")
    )
    medium = _first_non_empty(
        raw, ("medium", "medium_detail", "materials", "technique", "support")
    )
    year_created = _first_non_empty(
        raw, ("work_year","year_created", "year", "date_created", "date", "creation_year")
    )
    price = _first_non_empty(
        raw, ("display_price", "price", "asking_price", "amount")
    )
    currency = _first_non_empty(raw, ("currency", "price_currency"))
    signed = _first_non_empty(raw, ("signed", "signature", "inscription"))
    image_url = _extract_image_url(raw)

    known_keys = {
        "id", "artwork_id", "uuid", "object_id", "inventory_code", "inventory_number",
        "accession_number", "catalog_number", "sku", "reference", "artist_name", "artist",
        "artists", "creator", "maker", "author", "artwork_title", "title", "object_name",
        "name", "medium", "medium_detail", "materials", "technique", "support", "dimensions",
        "size", "dimensions_formatted", "dimension_text", "size_text", "height", "width",
        "depth", "dimension_unit", "unit", "units", "work_year", "year_created", "year", "date_created", "date",
        "creation_year", "display_price", "price", "asking_price", "amount", "currency",
        "price_currency", "signed", "signature", "inscription", "image_url", "primary_image",
        "largeImagePreviewUrl", "imagePreviewUrl", "thumbnail_url", "image", "images",
    }
    extra_metadata = {
        key: value for key, value in raw.items()
        if key not in known_keys and value is not None and value != ""
    }

    return {
        "id": external_id or inventory_code or f"web-artwork-{index + 1}",
        "external_id": external_id,
        "inventory_code": inventory_code,
        "artist_name": artist_name,
        "artwork_title": artwork_title,
        "medium": medium,
        "dimensions": _normalize_dimensions(raw),
        "year_created": year_created,
        "price": price,
        "currency": currency,
        "signed": signed,
        "image_url": image_url,
        "extra_metadata": extra_metadata,
    }


async def test_api_connection(
    event_id: str | None = None,
    venue_id: str | None = None,
) -> dict[str, Any]:
    """Verify backend API configuration and test connectivity/authentication over HTTP."""
    api_url, api_key = _require_credentials()
    headers = _build_auth_headers(api_key)
    payload_data = _build_request_payload(
        event_id=event_id,
        venue_id=venue_id,
        limit=1,
        offset=0,
    )

    await asyncio.to_thread(
        _send_api_request_sync,
        api_url,
        headers,
        payload_data,
        WEBSITE_API_METHOD,
    )

    return {
        "connected": True,
        "status_code": 200,
        "message": "Successfully connected to the external website API.",
        "endpoint_configured": True,
        "api_key_configured": True,
    }


def _fetch_institution_artworks_sync(
    event_id: str | None = None,
    venue_id: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    if not (event_id and event_id.strip()) and not (venue_id and venue_id.strip()):
        raise WebsiteAPIError(400, "Please enter an Event ID or Venue ID.")

    api_url, api_key = _require_credentials()
    headers = _build_auth_headers(api_key)
    page_limit = max(1, int(limit if limit is not None else WEBSITE_API_PAGE_SIZE))
    current_offset = max(0, int(offset))

    all_raw_items: list[dict[str, Any]] = []
    pages_fetched = 0
    previous_items: list[dict[str, Any]] | None = None

    while pages_fetched < MAX_API_PAGES:
        payload_data = _build_request_payload(
            event_id=event_id,
            venue_id=venue_id,
            limit=page_limit,
            offset=current_offset,
        )
        response_json = _send_api_request_sync(
            url=api_url,
            headers=headers,
            payload_data=payload_data,
            method=WEBSITE_API_METHOD,
        )
        pages_fetched += 1

        items, total_count, has_more = _extract_items_and_total(response_json)
        if not items:
            break
        if previous_items is not None and items == previous_items:
            break

        all_raw_items.extend(items)
        previous_items = items
        current_offset += len(items)

        if has_more is False:
            break
        if total_count is not None and current_offset >= total_count:
            break
        if len(items) < page_limit:
            break

    normalized = [
        normalize_website_artwork(item, index=index)
        for index, item in enumerate(all_raw_items)
    ]

    return {
        "event_id": (event_id or "").strip() or None,
        "venue_id": (venue_id or "").strip() or None,
        "limit": page_limit,
        "offset": max(0, int(offset)),
        "total_fetched": len(normalized),
        "pages_fetched": pages_fetched,
        "artworks": normalized,
    }


async def fetch_institution_artworks(
    event_id: str | None = None,
    venue_id: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    """Retrieve and normalize paginated artwork records using limit/offset/event_id/venue_ids."""
    return await asyncio.to_thread(
        _fetch_institution_artworks_sync,
        event_id,
        venue_id,
        limit,
        offset,
    )