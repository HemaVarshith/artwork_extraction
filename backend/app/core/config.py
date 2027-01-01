from pathlib import Path
import os

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR / ".env")

STORAGE_DIR = Path(os.getenv("STORAGE_DIR", BACKEND_DIR / "storage"))
UPLOAD_DIR = STORAGE_DIR / "uploads"
OUTPUT_DIR = STORAGE_DIR / "processed"
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "300"))
OCR_ENABLED = os.getenv("OCR_ENABLED", "true").lower() == "true"
OCR_LANG = os.getenv("OCR_LANG", "eng")
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")

# External Website API settings (kept strictly server-side)
WEBSITE_API_URL = os.getenv("WEBSITE_API_URL", "").strip()
WEBSITE_API_KEY = os.getenv("WEBSITE_API_KEY", "").strip()
WEBSITE_API_METHOD = os.getenv("WEBSITE_API_METHOD", "POST").strip().upper()
WEBSITE_API_AUTH_TYPE = os.getenv("WEBSITE_API_AUTH_TYPE", "bearer").strip()
WEBSITE_API_AUTH_HEADER = os.getenv("WEBSITE_API_AUTH_HEADER", "Authorization").strip()
WEBSITE_API_KEY_PREFIX = os.getenv("WEBSITE_API_KEY_PREFIX", "Bearer").strip()
WEBSITE_API_AUTH_PARAM = os.getenv("WEBSITE_API_AUTH_PARAM", "api_key").strip()
WEBSITE_API_EVENT_ID_PARAM = os.getenv("WEBSITE_API_EVENT_ID_PARAM", "event_id").strip()
WEBSITE_API_VENUE_ID_PARAM = os.getenv("WEBSITE_API_VENUE_ID_PARAM", "venue_ids").strip()
WEBSITE_API_VENUE_IDS_AS_LIST = os.getenv("WEBSITE_API_VENUE_IDS_AS_LIST", "true").lower() == "true"
WEBSITE_API_LIMIT_PARAM = os.getenv("WEBSITE_API_LIMIT_PARAM", "limit").strip()
WEBSITE_API_OFFSET_PARAM = os.getenv("WEBSITE_API_OFFSET_PARAM", "offset").strip()
WEBSITE_API_PAGE_SIZE = int(os.getenv("WEBSITE_API_PAGE_SIZE", "50"))
WEBSITE_API_NUMERIC_IDS = os.getenv("WEBSITE_API_NUMERIC_IDS", "false").lower() == "true"
WEBSITE_API_TIMEOUT = float(os.getenv("WEBSITE_API_TIMEOUT", "30"))

# Gmail API OAuth settings (keep credentials.json and token.json strictly local & gitignored)
GMAIL_CREDENTIALS_FILE = os.getenv("GMAIL_CREDENTIALS_FILE", "credentials.json").strip()
GMAIL_TOKEN_FILE = os.getenv("GMAIL_TOKEN_FILE", "token.json").strip()
GMAIL_SCOPES = [
    scope.strip()
    for scope in os.getenv(
        "GMAIL_SCOPES", "https://www.googleapis.com/auth/gmail.readonly"
    ).split(",")
    if scope.strip()
]
GMAIL_MAX_RESULTS = int(os.getenv("GMAIL_MAX_RESULTS", "20"))

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)