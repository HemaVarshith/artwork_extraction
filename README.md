# Universal Artwork PDF Extractor

A full-stack starter application for extracting artwork catalogue records from varied PDF files.

## Features
- FastAPI backend organized into routers, schemas, services, core configuration, and utilities.
- React + TypeScript + Vite frontend.
- PDF page analysis with PyMuPDF and optional Tesseract OCR fallback.
- Page-local artwork candidates, embedded image extraction, and conservative page-to-image association.
- Artwork cards styled to match the supplied reference: image, artist, title, event, event dates, medium, size, year created, signed status, and price.
- Search, medium filter, page/title sorting, and artwork detail view.
- Unknown values are shown as `Not found`; uncertain records remain reviewable.

## Run the backend
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Backend: http://localhost:8000  
API docs: http://localhost:8000/docs

## Run the frontend
In another terminal:
```bash
cd frontend
npm install
npm run dev
```
Frontend: http://localhost:5173

## OCR (optional)
Install the Tesseract executable on the machine and configure `OCR_ENABLED=true` in the backend environment. The Python package alone is not enough; the Tesseract binary must also be installed.

## Important extraction behavior
The pipeline analyzes all pages and creates page-local candidates. It intentionally does not merge records just because their titles match; repeated headings previously caused unrelated pages to collapse into one record. Image association is page-based and remains a reviewable heuristic. Complex multi-artwork pages, image-only catalogues, unusual typography, and metadata split across pages may need further layout-aware extraction improvements. Test with multiple real catalogues and compare the results against their source PDFs before using the data as authoritative.

## API
- `POST /api/upload` — upload a PDF.
- `POST /api/extract/{pdf_id}` — analyze and extract artwork candidates.
- `GET /api/artworks/{pdf_id}` — list extracted artworks.
- `GET /api/artworks/{pdf_id}/{artwork_id}` — get one artwork.
- `GET /api/pdf/{pdf_id}/status` — processing status.
- `GET /api/pdf/{pdf_id}/pages` — page analysis.

Default upload limit: 300 MB. Configure using the backend environment settings.
