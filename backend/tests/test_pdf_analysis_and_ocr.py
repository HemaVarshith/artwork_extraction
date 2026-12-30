from io import BytesIO
from pathlib import Path

import fitz
from PIL import Image, ImageDraw

from app.services import ocr_service, pdf_analysis_service


def _png_bytes(width: int = 300, height: int = 200, color=(120, 140, 160)) -> bytes:
    im = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(im)
    draw.rectangle((20, 20, width - 20, height - 20), outline=(240, 220, 180), width=6)
    buf = BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_analyze_pdf_skips_ocr_for_native_catalog_plates_and_essays(tmp_path: Path, monkeypatch):
    pdf_path = tmp_path / "native_catalog.pdf"
    doc = fitz.open()
    img_bytes = _png_bytes(400, 300)

    # Page 1: Cover page with short native text and full-bleed background photo
    p1 = doc.new_page(width=842, height=595)
    p1.insert_image(p1.rect, stream=img_bytes)
    p1.insert_text((60, 80), "VERMELHO B-15 Art Basel Miami Beach 2026 Gallery Fair")

    # Pages 2 & 3: Native artwork caption pages with dimensions metadata and images
    for title in ("Untitled One", "Untitled Two"):
        p = doc.new_page(width=842, height=595)
        p.insert_image(fitz.Rect(60, 60, 420, 500), stream=img_bytes)
        p.insert_text((460, 120), f"ARTIST NAME\n{title}, 2026\nOil on canvas\n100 x 80 cm")

    # Page 4: Full-bleed single photographic plate with 0 native characters
    p4 = doc.new_page(width=842, height=595)
    p4.insert_image(p4.rect, stream=img_bytes)

    # Page 5: Long native essay with large image (>8% of page) and no dimensions
    p5 = doc.new_page(width=842, height=595)
    p5.insert_image(fitz.Rect(460, 60, 800, 520), stream=img_bytes)
    essay = "Exhibition essay paragraph describing sculptural materials and history. " * 10
    p5.insert_textbox(fitz.Rect(60, 60, 420, 520), essay)

    doc.save(pdf_path)
    doc.close()

    ocr_calls = []

    def fake_ocr(page, lang):
        ocr_calls.append(page.number + 1)
        return {"text": "", "blocks": []}

    monkeypatch.setattr(pdf_analysis_service, "ocr_page_data", fake_ocr)
    pages = pdf_analysis_service.analyze_pdf(pdf_path)

    assert len(pages) == 5
    assert ocr_calls == []
    assert [p["ocr_performed"] for p in pages] == [False] * 5
    assert pages[3]["is_scanned"] is True


def test_analyze_pdf_runs_ocr_on_scanned_and_minority_hybrid_pdfs(tmp_path: Path, monkeypatch):
    pdf_path = tmp_path / "scanned_hybrid.pdf"
    doc = fitz.open()
    img_bytes = _png_bytes(400, 300)

    # Page 1: Native metadata caption (25% of pages -> still a mostly scanned PDF)
    p1 = doc.new_page(width=595, height=842)
    p1.insert_image(fitz.Rect(50, 50, 540, 450), stream=img_bytes)
    p1.insert_text((50, 520), "TRACEY EMIN\nOutside, 2009\n10 x 10 cm")

    # Pages 2-4: Scanned pages with 0 native characters
    for _ in range(3):
        p = doc.new_page(width=595, height=842)
        p.insert_image(p.rect, stream=img_bytes)

    doc.save(pdf_path)
    doc.close()

    ocr_calls = []

    def fake_ocr(page, lang):
        ocr_calls.append(page.number + 1)
        return {"text": f"Scanned caption {page.number + 1}", "blocks": []}

    monkeypatch.setattr(pdf_analysis_service, "ocr_page_data", fake_ocr)
    pages = pdf_analysis_service.analyze_pdf(pdf_path)

    assert ocr_calls == [2, 3, 4]
    assert pages[0]["ocr_performed"] is False
    assert all(pages[i]["ocr_performed"] for i in (1, 2, 3))


def test_analyze_pdf_ocrs_multi_image_zero_text_page_in_native_catalog(tmp_path: Path, monkeypatch):
    pdf_path = tmp_path / "native_plus_multi_image_zero.pdf"
    doc = fitz.open()
    img_a = _png_bytes(300, 200, color=(100, 120, 140))
    img_b = _png_bytes(320, 140, color=(240, 240, 240))

    for idx in range(3):
        p = doc.new_page(width=842, height=595)
        p.insert_image(fitz.Rect(60, 60, 420, 500), stream=img_a)
        p.insert_text((460, 120), f"ARTIST\nWork {idx}, 2026\n50 x 40 cm")

    # Page 4: Zero native text, two separate images (e.g., artwork + caption screenshot)
    p4 = doc.new_page(width=842, height=595)
    p4.insert_image(fitz.Rect(60, 60, 420, 500), stream=img_a)
    p4.insert_image(fitz.Rect(460, 100, 780, 240), stream=img_b)

    doc.save(pdf_path)
    doc.close()

    ocr_calls = []

    def fake_ocr(page, lang):
        ocr_calls.append(page.number + 1)
        return {"text": "Title, 2026\n40 x 30 cm", "blocks": []}

    monkeypatch.setattr(pdf_analysis_service, "ocr_page_data", fake_ocr)
    pages = pdf_analysis_service.analyze_pdf(pdf_path)

    assert ocr_calls == [4]
    assert "40 x 30 cm" in pages[3]["text"]


def test_ocr_page_data_skips_tesseract_render_when_missing_and_caps_easyocr(tmp_path: Path, monkeypatch):
    pdf_path = tmp_path / "single.pdf"
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)
    page.insert_text((100, 100), "TEST")
    doc.save(pdf_path)
    doc.close()

    pixmap_scales = []
    readtext_calls = []

    class FakeReader:
        def readtext(self, img, **kwargs):
            readtext_calls.append((img.shape, kwargs))
            h, w = img.shape[:2]
            return [
                ([[w * 0.1, h * 0.2], [w * 0.5, h * 0.2], [w * 0.5, h * 0.3], [w * 0.1, h * 0.3]], "Title, 2026", 0.95)
            ]

    monkeypatch.setattr(ocr_service, "_TESSERACT_AVAILABLE", None)
    monkeypatch.setattr(ocr_service.shutil, "which", lambda _cmd: None)
    monkeypatch.setattr(ocr_service, "_get_easyocr_reader", lambda _lang: FakeReader())

    with fitz.open(pdf_path) as open_doc:
        target_page = open_doc[0]
        orig_get_pixmap = target_page.get_pixmap

        def spy_get_pixmap(*args, **kwargs):
            mat = kwargs.get("matrix")
            pixmap_scales.append((round(mat.a, 4), round(mat.d, 4)) if mat else None)
            return orig_get_pixmap(*args, **kwargs)

        monkeypatch.setattr(target_page, "get_pixmap", spy_get_pixmap)
        result = ocr_service.ocr_page_data(target_page, "eng")

    assert len(pixmap_scales) == 1
    assert ocr_service._TESSERACT_AVAILABLE is False
    shape, kwargs = readtext_calls[0]
    assert max(shape[0], shape[1]) <= 1280
    assert kwargs["canvas_size"] == 1280
    assert kwargs["batch_size"] == 8
    assert result["text"] == "Title, 2026"
    bbox = result["blocks"][0]["bbox"]
    assert 80.0 < bbox[0] < 90.0
    assert 115.0 < bbox[1] < 125.0
