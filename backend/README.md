# Backend

## Setup
Python 3.10+ is recommended.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

API docs: http://127.0.0.1:8000/docs

### OCR setup (optional but recommended for scanned PDFs)
Install the Tesseract executable separately:
- macOS: `brew install tesseract`
- Ubuntu/Debian: `sudo apt-get install tesseract-ocr`
- Windows: install the Tesseract OCR application and add it to PATH.

The API still handles text-based PDFs when Tesseract is unavailable. OCR failure is logged and reported as a warning.

## Pipeline notes
The engine analyzes every page, retains text and layout coordinates, classifies pages, extracts embedded images and uses a rendered-page fallback. Metadata is extracted from surrounding page text and labelled fields. Ambiguous records remain marked for review. PDF layouts vary substantially; validate output against source pages before relying on it for business-critical cataloguing.


# Artwork screenshot comparison updates

Copy these files into the matching locations in your project:

- backend/app/services/batch_screenshot_comparison_service.py
- backend/app/services/screenshot_comparison_service.py
- frontend/src/components/ScreenshotComparisonPanel.tsx
- backend/tests/test_screenshot_comparison_rules.py

Important behavior:
- An artwork is `matched` only when title, image, medium, size and year are all `matched`.
- Any different, possible, missing or unavailable field becomes `needs_review`.
- The percentage is only a ranking/display score and does not override field mismatches.
- The frontend hides only records with screenshot_comparison.status === "matched".

The backend endpoint must attach each entry from the `matches` dictionary to the corresponding artwork as `screenshot_comparison`. The existing frontend expects response.data.artworks.
