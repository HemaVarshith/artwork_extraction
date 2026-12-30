from io import BytesIO
from pathlib import Path

import fitz
from PIL import Image

from app.routers import upload_router


def _jpeg_bytes(width: int = 240, height: int = 180) -> bytes:
    im = Image.new("RGB", (width, height), (180, 120, 90))
    buf = BytesIO()
    im.save(buf, format="JPEG")
    return buf.getvalue()


def test_extract_structured_html_cards_parses_exhibit_e_entries():
    html = """
    <html>
      <body>
        <div class="entry">
          <a class="ajax" href="/fairs/demo/selected-works?view=slider#1">
            <div class="placeholder"><div class="image">
              <img alt="Ross Bleckner, Living in This World, 2026"
                   src="https://cdn.example.com/w_1600.jpeg"
                   srcset="https://cdn.example.com/w_800.jpeg 2x" />
            </div></div>
            <div class="thumbnail-caption">
              <p>Ross Bleckner</p>
              <p><em>Living in This World</em>, 2026</p>
              <p>Oil on linen</p>
              <p>60 x 84 in<br />152.4 x 213.4 cm</p>
              <p>(BR 26/015)</p>
            </div>
          </a>
          <a class="inquire" href="#">Inquire</a>
        </div>
        <div class="entry">
          <a class="ajax" href="/fairs/demo/selected-works?view=slider#2">
            <img alt="Maria Lassnig, Verspottung (Mockery), ca. 1993 &ndash; 2009"
                 data-src="/images/lassnig.jpeg" />
            <div class="thumbnail-caption">
              <p>Maria Lassnig</p>
              <p><em>Verspottung (Mockery)</em>, ca. 1993 &ndash; 2009</p>
              <p>Oil on canvas</p>
              <p>41 3/8 x 39 1/2 in</p>
            </div>
          </a>
          <a class="inquire" href="#">Inquire</a>
        </div>
      </body>
    </html>
    """
    rows = upload_router._extract_structured_html_cards(html, "https://www.petzel.com/fairs/abmb-2026")
    assert len(rows) == 2
    assert rows[0]["image_urls"] == ["https://cdn.example.com/w_1600.jpeg"]
    assert rows[0]["caption_lines"] == [
        "Ross Bleckner",
        "Living in This World, 2026",
        "Oil on linen",
        "60 x 84 in",
        "152.4 x 213.4 cm",
        "(BR 26/015)",
    ]
    assert rows[1]["image_urls"] == ["https://www.petzel.com/images/lassnig.jpeg"]
    assert rows[1]["caption_lines"][1] == "Verspottung (Mockery), ca. 1993 - 2009"


def test_extract_structured_html_cards_supports_figure_figcaption():
    html = """
    <html><body>
      <figure>
        <img src="https://gallery.example.com/work1.jpg" alt="Work 1" />
        <figcaption>
          <p>Artist One</p>
          <p>Work Title, 2025</p>
          <p>Bronze</p>
        </figcaption>
      </figure>
    </body></html>
    """
    rows = upload_router._extract_structured_html_cards(html, "https://gallery.example.com/show")
    assert len(rows) == 1
    assert rows[0]["caption_lines"] == ["Artist One", "Work Title, 2025", "Bronze"]
    assert rows[0]["image_urls"] == ["https://gallery.example.com/work1.jpg"]


def test_synthesise_webpage_pdf_generic_fallback_never_drops_text(tmp_path: Path, monkeypatch):
    img_bytes = _jpeg_bytes()

    class FakeResponse:
        def __init__(self, content: bytes):
            self.content = content

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, _url):
            return FakeResponse(img_bytes)

    monkeypatch.setattr(upload_router.httpx, "Client", FakeClient)

    long_prose = "Exhibition text line describing painting and sculpture details. " * 60
    html = f"""
    <html><body>
      <p>{long_prose}</p>
      <img src="https://gallery.example.com/artwork.jpg" />
    </body></html>
    """
    target = tmp_path / "generic.pdf"
    page_count = upload_router._synthesise_webpage_pdf(html, "https://gallery.example.com/", target)
    assert page_count == 1

    with fitz.open(target) as doc:
        text = (doc[0].get_text("text") or "").strip()
        assert len(text) > 100
        assert "Artwork 1" in text
        assert len(doc[0].get_images(full=True)) == 1


def test_pick_image_url_parses_data_responsive_src_and_skips_tiny_thumbs():
    attrs = {
        "src": "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7",
        "data-responsive-src": (
            "{'650': 'https://static-assets.artlogic.net/w_650,c_limit/sample.jpg', "
            "'1600': 'https://static-assets.artlogic.net/w_1600,c_limit/sample.jpg'}"
        ),
    }
    assert upload_router._pick_image_url(attrs, "https://www.cristintierney.com/art-fairs/55/works") == (
        "https://static-assets.artlogic.net/w_1600,c_limit/sample.jpg"
    )

    tiny_attrs = {
        "src": "https://static-assets.artlogic.net/w_50,h_50,c_fill/thumb.jpg",
    }
    assert upload_router._pick_image_url(tiny_attrs, "https://www.cristintierney.com/") == ""


def test_extract_detail_link_gallery_rows_follows_artwork_detail_pages(monkeypatch):
    listing_html = """
    <html><body>
      <nav>
        <a href="/art-fairs/55/overview/">Overview</a>
        <a href="/art-fairs/55/works/">Works</a>
      </nav>
      <ul>
        <li class="item" data-record-type="artworks">
          <a href="/art-fairs/55/works/artworks-101-alpha-work-2025/">
            <img src="data:image/gif;base64,R0lGODlhAQABAI=="
                 data-responsive-src="{'750': 'https://cdn.example.com/w_750,c_limit/a.jpg'}" />
          </a>
        </li>
        <li class="item" data-record-type="artworks">
          <a href="/art-fairs/55/works/artworks-102-beta-work-2026/">
            <img src="data:image/gif;base64,R0lGODlhAQABAI=="
                 data-responsive-src="{'1600': 'https://cdn.example.com/w_1600,c_limit/b.jpg'}" />
          </a>
        </li>
      </ul>
    </body></html>
    """
    detail_pages = {
        "https://gallery.example.com/art-fairs/55/works/artworks-101-alpha-work-2025/": """
        <html>
          <head><meta property="og:image" content="https://cdn.example.com/w_1800,h_1320/a.jpg" /></head>
          <body>
            <div class="artwork_details_wrapper">
              <h1 class="artist">
                <a href="/artists/1-malia/">Malia Jensen</a>
                <span id="artist_years"><span class="nationality">American, </span>b. 1966</span>
              </h1>
              <div class="subtitle"><span class="title">Blue Green Fox</span>, <span class="year">2024</span></div>
              <div class="detail_view_module_artwork_caption">
                <div class="medium">Patinaed bronze</div>
                <div class="dimensions">22 1/2 x 27 x 13 inches (57.1 x 68.6 x 33 cm)</div>
                <div class="edition_details">Edition of 3 plus 1 artist's proof</div>
                <div class="stock_number">CT-10882</div>
              </div>
            </div>
            <img src="https://cdn.example.com/w_50,h_50,c_fill/sidebar.jpg" />
          </body>
        </html>
        """,
        "https://gallery.example.com/art-fairs/55/works/artworks-102-beta-work-2026/": """
        <html>
          <head>
            <meta property="og:title" content="Joan Linder, Unboxed 4, 2026" />
            <meta property="og:description" content="Joan Linder Unboxed 4, 2026 Acrylic ink on paper" />
          </head>
          <body>
            <img data-src="https://cdn.example.com/w_1800,h_1320/b.jpg"
                 src="data:image/gif;base64,R0lGODlhAQABAI==" />
          </body>
        </html>
        """,
    }

    class FakeResp:
        def __init__(self, url: str, text: str):
            self.url = url
            self.text = text

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return FakeResp(url, detail_pages[url])

    monkeypatch.setattr(upload_router.httpx, "Client", FakeClient)

    rows = upload_router._extract_detail_link_gallery_rows(
        listing_html,
        "https://gallery.example.com/art-fairs/55/works",
    )
    assert len(rows) == 2
    assert rows[0]["caption_lines"] == [
        "Malia Jensen",
        "Blue Green Fox, 2024",
        "Patinaed bronze",
        "22 1/2 x 27 x 13 inches (57.1 x 68.6 x 33 cm)",
        "Edition of 3 plus 1 artist's proof",
        "(CT-10882)",
    ]
    assert rows[0]["image_urls"] == ["https://cdn.example.com/w_1800,h_1320/a.jpg"]
    assert rows[1]["caption_lines"] == ["Joan Linder Unboxed 4, 2026 Acrylic ink on paper"]
    assert rows[1]["image_urls"] == [
        "https://cdn.example.com/w_1800,h_1320/b.jpg",
        "https://cdn.example.com/w_1600,c_limit/b.jpg",
    ]


def test_lightbox_cards_split_single_line_captions_and_enrich_price_and_ignore_press_release_pdfs(
    tmp_path: Path,
    monkeypatch,
):
    listing_html = """
    <html><body>
      <a href="https://gallery.example.com/wp-content/uploads/Press-Release.pdf">View Press Release</a>
      <a href="https://gallery.example.com/wp-content/uploads/Artist-CV.pdf">View Artist&#8217;s CV</a>
      <ul>
        <li>
          <figure class="tile tile-lightbox-img tktk">
            <a href="https://gallery.example.com/wp-content/uploads/CO-14682-1040x1189.jpg"
               data-group="gallery"
               data-modaal-desc="Katherine Bowling, Storm Line, 2024, Oil on spackle on wood panel, 32 x 28 inches"
               data-permalink="https://gallery.example.com/collection/co-14682/">
              <img src="https://gallery.example.com/wp-content/uploads/CO-14682-350x350.jpg"
                   alt="Katherine Bowling, Storm Line, 2024, Oil on spackle on wood panel, 32 x 28 inches" />
            </a>
            <a href="https://gallery.example.com/collection/co-14682/" class="lightbox-caption-link">Pricing and details</a>
          </figure>
        </li>
        <li>
          <figure class="tile tile-lightbox-img tktk">
            <a href="https://gallery.example.com/wp-content/uploads/Neighbors-1040x775.png"
               data-group="gallery"
               data-modaal-desc="Katherine Bowling, Neighbors, 2026, Oil on spackle on wood panel with collage, 36 x 48 inches, SOLD">
              <img src="https://gallery.example.com/wp-content/uploads/Neighbors-1024x763.png"
                   alt="Katherine Bowling, Neighbors, 2026, Oil on spackle on wood panel with collage, 36 x 48 inches, SOLD" />
            </a>
          </figure>
        </li>
      </ul>
    </body></html>
    """
    detail_html = """
    <html><body>
      <header class="section-header component">
        <h1 class="post-title">Storm Line, 2024</h1>
        <p class="artist-name"><span class="vh">Artist: </span>Katherine Bowling</p>
      </header>
      <ul class="single-work-details">
        <li><span>Size</span> 32 in. x 28 in.</li>
        <li><span>Price</span> $14000</li>
      </ul>
      <figure class="tile tile-lightbox-img">
        <a href="https://gallery.example.com/wp-content/uploads/CO-14682-1040x1189.jpg">
          <img src="https://gallery.example.com/wp-content/uploads/CO-14682-1040x1189.jpg" />
        </a>
      </figure>
    </body></html>
    """

    class FakeSyncResp:
        def __init__(self, url: str, text: str = "", content: bytes = b""):
            self.url = url
            self.text = text
            self.content = content

        def raise_for_status(self):
            return None

    class FakeSyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            if url == "https://gallery.example.com/collection/co-14682/":
                return FakeSyncResp(url, text=detail_html)
            return FakeSyncResp(url, content=_jpeg_bytes())

    monkeypatch.setattr(upload_router.httpx, "Client", FakeSyncClient)

    rows = upload_router._extract_structured_html_cards(
        listing_html,
        "https://gallery.example.com/exhibitions/forecast/",
    )
    assert len(rows) == 2
    assert rows[0]["image_urls"] == ["https://gallery.example.com/wp-content/uploads/CO-14682-1040x1189.jpg"]
    assert rows[0]["caption_lines"] == [
        "Katherine Bowling",
        "Storm Line, 2024",
        "Oil on spackle on wood panel",
        "32 x 28 inches",
        "$14000",
    ]
    assert rows[1]["caption_lines"] == [
        "Katherine Bowling",
        "Neighbors, 2026",
        "Oil on spackle on wood panel with collage",
        "36 x 48 inches",
        "SOLD",
    ]

    # Verify upload_url does not mistake "View Press Release" / "View Artist's CV" for a catalogue PDF.
    import asyncio

    class FakeAsyncResp:
        def __init__(self, url: str, text: str):
            self.url = url
            self.text = text
            self.content = text.encode()
            self.headers = {"content-type": "text/html; charset=utf-8"}

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **_kwargs):
            return FakeAsyncResp(url, listing_html)

    monkeypatch.setattr(upload_router.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(upload_router, "UPLOAD_DIR", tmp_path)

    res = asyncio.run(
        upload_router.upload_url(upload_router.URLUpload(url="https://gallery.example.com/exhibitions/forecast/"))
    )
    assert res["page_count"] == 2
    assert res["filename"] == "webpage-catalogue.pdf"
    with fitz.open(tmp_path / f"{res['pdf_id']}.pdf") as doc:
        p0_text = doc[0].get_text("text")
        assert "$14000" in p0_text
        assert "Katherine Bowling" in p0_text


def test_extract_detail_link_gallery_rows_collects_artlogic_feature_panels(monkeypatch):
    listing_html = """
    <html><body>
      <ul>
        <li class="panel panel_type_8 panel_content_autofill_type_artworks">
          <span class="image">
            <a href="/content/feature/254/17488/">
              <img src="data:image/gif;base64,R0lGODlhAQABAI=="
                   data-responsive-src="{'750': 'https://cdn.example.com/w_750/fdr.jpg'}" />
            </a>
          </span>
        </li>
        <li class="panel panel_type_8 panel_content_autofill_type_artworks">
          <span class="image">
            <a href="/content/feature/263/2273/">
              <img src="data:image/gif;base64,R0lGODlhAQABAI=="
                   data-responsive-src="{'750': 'https://cdn.example.com/w_750/arching.jpg'}" />
            </a>
          </span>
        </li>
      </ul>
    </body></html>
    """
    detail_pages = {
        "https://www.martosgallery.com/content/feature/254/17488/": """
        <html><body>
          <div class="artwork_details_wrapper">
            <h1 class="artist">Keith Haring</h1>
            <div class="subtitle"><span class="title">Untitled (FDR Drive #10 &amp; #11)</span>, <span class="year">1984</span></div>
            <div class="detail_view_module_artwork_caption">
              <div class="medium">Spray enamel on sheet metal</div>
              <div class="dimensions">48 x 205 1/2 in; 121.9 x 522 cm (Diptych)</div>
              <div class="stock_number">KH_377</div>
            </div>
          </div>
        </body></html>
        """,
        "https://www.martosgallery.com/content/feature/263/2273/": """
        <html><body>
          <div class="artwork_details_wrapper">
            <h1 class="artist">Keith Haring</h1>
            <div class="subtitle"><span class="title">Untitled (Red Arching Figure)</span>, <span class="year">1985</span></div>
            <div class="detail_view_module_artwork_caption">
              <div class="medium">steel and enamel</div>
              <div class="dimensions">L53 1/4 x W30 x H19 in</div>
              <div class="stock_number">KH_030</div>
            </div>
          </div>
        </body></html>
        """,
    }

    class FakeResp:
        def __init__(self, url: str, text: str):
            self.url = url
            self.text = text

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return FakeResp(url, detail_pages[url])

    monkeypatch.setattr(upload_router.httpx, "Client", FakeClient)

    rows = upload_router._extract_detail_link_gallery_rows(
        listing_html,
        "https://www.martosgallery.com/viewing-room/11-keith-haring-art-basel-miami-2026-booth-a7/",
    )
    assert len(rows) == 2
    assert rows[0]["title"] == "Untitled (FDR Drive #10 & #11)"
    assert rows[0]["inventory_code"] == "KH_377"
    assert rows[1]["title"] == "Untitled (Red Arching Figure)"
    assert rows[1]["dimensions"] == "L53 1/4 x W30 x H19 in"
    assert rows[1]["inventory_code"] == "KH_030"


def test_parse_artwork_detail_page_ignores_hero_heading_and_cookie_banner():
    detail_html = """
    <html>
      <head>
        <meta property="og:image" content="https://cdn.example.com/w_1600/array.jpg" />
      </head>
      <body>
        <img height="1" width="1" style="display:none" src="https://www.facebook.com/tr?id=123&ev=PageView" />
        <div id="hero_heading">
          <div class="title"><a href="/exhibitions/">Harold Cohen: Painting About Representation (1962-71)</a></div>
          <div class="subtitle">Solo Show, New York</div>
        </div>
        <div class="artwork_details_wrapper clearwithin">
          <h1 class="artist"><a href="/artists/214-harold-cohen/">Harold Cohen</a></h1>
          <div class="subtitle">
            <span class="title">Array</span><span class="comma">, </span><span class="year">1967</span>
          </div>
          <div class="detail_view_module detail_view_module_artwork_caption prose">
            <div class="medium">Acrylic paint on canvas, diptych</div>
            <div class="dimensions">Each Panel: 210.6 x 179.7 cm<br/>Overall: 210.6 x 359.4 cm</div>
          </div>
          <div class="enquire">
            <a href="javascript:void(0)" class="website_contact_form" data-contact-form-stock-number="HC0181">Inquire</a>
          </div>
        </div>
        <div class="related_works">
          <div class="title">Related Work Title</div>
        </div>
        <div id="cookie_notification_message" class="prose">
          <h6 class="cms_button title cms_gray">
            <span>This website uses cookies to offer you a better browsing experience.</span>
          </h6>
        </div>
      </body>
    </html>
    """
    row = upload_router._parse_artwork_detail_page(
        detail_html,
        "https://gazelliarthouse.com/exhibitions/219/works/artworks-9600-harold-cohen-array-1967/",
    )
    assert row is not None
    assert row["artist"] == "Harold Cohen"
    assert row["title"] == "Array"
    assert row["year"] == "1967"
    assert row["medium"] == "Acrylic paint on canvas, diptych"
    assert row["inventory_code"] == "HC0181"
    assert row["caption_lines"] == [
        "Harold Cohen",
        "Array, 1967",
        "Acrylic paint on canvas, diptych",
        "Each Panel: 210.6 x 179.7 cm Overall: 210.6 x 359.4 cm",
        "(HC0181)",
    ]


def test_extract_detail_link_gallery_rows_falls_back_to_listing_card_and_single_detail_url(
    tmp_path: Path,
    monkeypatch,
):
    listing_html = """
    <html><body>
      <ul>
        <li class="item" data-record-type="artworks">
          <a href="/exhibitions/219/works/artworks-9600-harold-cohen-array-1967/">
            <img src="data:image/gif;base64,R0lGODlhAQABAI=="
                 data-responsive-src="{'1600': 'https://cdn.example.com/w_1600/array.jpg'}"
                 alt="Harold Cohen Array, 1967" />
          </a>
          <div class="content">
            <a href="/exhibitions/219/works/artworks-9600-harold-cohen-array-1967/">
              <div class="artist">Harold Cohen</div>
              <div class="title_and_year"><span class="title_and_year_title">Array</span><span class="comma">, </span><span class="title_and_year_year">1967</span></div>
            </a>
            <div class="enquire_button_container">
              <a href="javascript:void(0)" data-contact-form-stock-number="HC0181">Inquire</a>
            </div>
          </div>
        </li>
      </ul>
    </body></html>
    """

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            raise RuntimeError("detail page blocked")

    monkeypatch.setattr(upload_router.httpx, "Client", FailingClient)
    rows = upload_router._extract_detail_link_gallery_rows(
        listing_html,
        "https://gazelliarthouse.com/exhibitions/219-harold-cohen/",
    )
    assert len(rows) == 1
    assert rows[0]["image_urls"] == ["https://cdn.example.com/w_1600/array.jpg"]
    assert rows[0]["inventory_code"] == "HC0181"
    assert rows[0]["caption_lines"] == ["Harold Cohen", "Array, 1967", "(HC0181)"]

    # Also verify a direct single-artwork detail URL works without falling back to generic text dump.
    import asyncio

    single_detail_html = """
    <html>
      <head><meta property="og:image" content="https://cdn.example.com/w_1600/edge.jpg" /></head>
      <body>
        <div id="hero_heading"><div class="title">Exhibition Name</div></div>
        <div class="artwork_details_wrapper">
          <h1 class="artist">Harold Cohen</h1>
          <div class="subtitle"><span class="title">Edge</span>, <span class="year">1967</span></div>
          <div class="detail_view_module_artwork_caption">
            <div class="medium">Acrylic on canvas</div>
            <div class="dimensions">236.8 x 236.8 cm</div>
          </div>
        </div>
      </body>
    </html>
    """

    class FakeSyncResp:
        def __init__(self, content: bytes):
            self.content = content

        def raise_for_status(self):
            return None

    class FakeSyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, _url):
            return FakeSyncResp(_jpeg_bytes())

    class FakeAsyncResp:
        def __init__(self, url: str, text: str):
            self.url = url
            self.text = text
            self.content = text.encode()
            self.headers = {"content-type": "text/html; charset=utf-8"}

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **_kwargs):
            return FakeAsyncResp(url, single_detail_html)

    monkeypatch.setattr(upload_router.httpx, "Client", FakeSyncClient)
    monkeypatch.setattr(upload_router.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(upload_router, "UPLOAD_DIR", tmp_path)

    res = asyncio.run(
        upload_router.upload_url(
            upload_router.URLUpload(
                url="https://gazelliarthouse.com/exhibitions/219/works/artworks-9047-harold-cohen-edge-1967/"
            )
        )
    )
    assert res["page_count"] == 1
    with fitz.open(tmp_path / f"{res['pdf_id']}.pdf") as doc:
        text = doc[0].get_text("text")
        assert "Edge, 1967" in text
        assert "Exhibition Name" not in text


def test_primer_gallery_spa_fallback_upload_url_extracts_artworks(monkeypatch, tmp_path):
    import asyncio
    import fitz
    from app.routers import upload_router
    from app.services.artwork_extraction_service import extract_artworks
    from app.services.pdf_analysis_service import analyze_pdf

    primer_payload = {
        "version": 2,
        "artworks": [
            {
                "id": "1",
                "detailDescription": (
                    "**Daniel Roibal**\\\n"
                    "*Two sandwiches, one bottle of wine and Central Park*, 2026\\\n"
                    "Oil on linen\\\n"
                    "98.5 x 75 in (250.2 x 190.5 cm)\\\n"
                    "R-1107\\\n"
                    "$22,000"
                ),
                "imagePaths": ["img-1.jpg"],
                "thumbnailPath": "img-1-thumb.jpg",
            },
            {
                "id": "2",
                "listDescription": (
                    "**Leo Orta**\\\n"
                    "*Angel Blush*, 2024\\\n"
                    "Unique\\\n"
                    "Eps, polyester reinforced fiber, acrylic paint. PU lacquer\\\n"
                    "32 x 24 x 21 in (81.3 x 61 x 53.3 cm)\\\n"
                    "R-0686\\\n"
                    "$14,750"
                ),
                "imagePaths": [],
                "thumbnailPath": "img-2-thumb.jpg",
            },
        ],
    }
    requested_urls: list[str] = []

    class FakeSyncResp:
        def __init__(self, *, json_data=None, content=b""):
            self._json = json_data
            self.content = content

        def raise_for_status(self):
            return None

        def json(self):
            return self._json

    class FakeSyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            requested_urls.append(url)
            if url.endswith("/gallery.json"):
                return FakeSyncResp(json_data=primer_payload)
            return FakeSyncResp(content=_jpeg_bytes())

    class FakeAsyncResp:
        def __init__(self, url: str, text: str):
            self.url = url
            self.text = text
            self.content = text.encode()
            self.headers = {"content-type": "text/html; charset=utf-8"}

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **_kwargs):
            return FakeAsyncResp(url, "<!DOCTYPE html><html><head><title>Viewing Room</title></head><body><div id='root'></div></body></html>")

    monkeypatch.setattr(upload_router.httpx, "Client", FakeSyncClient)
    monkeypatch.setattr(upload_router.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(upload_router, "UPLOAD_DIR", tmp_path)

    res = asyncio.run(
        upload_router.upload_url(upload_router.URLUpload(url="https://room57.primer.gallery/pcr11x3"))
    )
    assert res["page_count"] == 2
    assert "https://data.primer.gallery/room57/pcr11x3/gallery.json" in requested_urls
    assert "https://data.primer.gallery/room57/pcr11x3/img-1.jpg" in requested_urls
    assert "https://data.primer.gallery/room57/pcr11x3/img-2-thumb.jpg" in requested_urls

    pdf_path = str(tmp_path / f"{res['pdf_id']}.pdf")
    records = extract_artworks(analyze_pdf(pdf_path))
    assert len(records) == 2
    assert records[0]["artist_name"] == "Daniel Roibal"
    assert records[0]["artwork_title"] == "Two sandwiches, one bottle of wine and Central Park"
    assert records[0]["medium"] == "Oil on linen"
    assert records[0]["dimensions"]["original"] == "98.5 x 75 in"
    assert records[0]["year_created"] == "2026"
    assert records[0]["price"] == "$22,000"

    assert records[1]["artist_name"] == "Leo Orta"
    assert records[1]["artwork_title"] == "Angel Blush"
    assert records[1]["medium"] == "Eps, polyester reinforced fiber, acrylic paint. PU lacquer"
    assert records[1]["year_created"] == "2024"
    assert records[1]["price"] == "$14,750"

    # Also verify root primer.gallery URL mapping without subdomain
    requested_urls.clear()
    rows_root = upload_router._extract_primer_rows("https://primer.gallery/abc999")
    assert len(rows_root) == 2
    assert "https://data.primer.gallery/abc999/gallery.json" in requested_urls


def test_gitterman_viewer_carousel_fallback_upload_url_and_direct_viewer(monkeypatch, tmp_path):
    import asyncio
    from app.routers import upload_router
    from app.services.artwork_extraction_service import extract_artworks
    from app.services.pdf_analysis_service import analyze_pdf

    listing_html = """
    <html><body>
      <div class="grid">
        <a href="/exhibition/159/exhibition_works/2408" class="grid-item list-item">
          <div class="item-media"><img src="/images/19238_thumb.jpg" /></div>
          <div class="item-caption">Matériographie</div>
        </a>
        <a href="#preview-help" class="grid-item list-item">
          <div class="item-caption">Hover for a preview..</div>
        </a>
      </div>
    </body></html>
    """
    viewer_html = """
    <html><body>
      <div id="works-viewer" class="viewer">
        <div class="item carousel-item" id="work-2408" data-artist-display-name="Jean-Pierre Sudre" data-work-title="Matériographie">
          <div class="carousel-image-container">
            <a href="/images/19238_h2048w2048gt.5.jpg" class="carousel-image">
              <img class="lazyOwl work-viewer-image" data-src="/images/19238_h550w916gt.5.jpg" />
            </a>
          </div>
          <div class="viewer-meta wrapper">
            <div class="viewer-caption">
              <p><span class="viewer-caption-artist">Jean-Pierre Sudre</span>, <span class="viewer-caption-title"><i>Matériographie</i></span>, <span class="viewer-caption-year">c. 1965-1970</span></p>
              <p><span class="viewer-caption-media">Vintage toned gelatin silver print; Mordançage</span>, <span class="viewer-caption-dimensions">15 5/8 x 11 3/4 in. (39.7 x 29.9 cm)</span></p>
              <p><span class="viewer-caption-inventory">6674</span></p>
              <p><span class="viewer-caption-retail">$9,000</span></p>
              <p><span class="viewer-caption-aux"></span></p>
            </div>
          </div>
        </div>
        <div class="item carousel-item active" id="work-9999" data-artist-display-name="Jean-Pierre Sudre" data-work-title="Apocalypse, Révélation">
          <div class="carousel-image-container">
            <a href="/images/22874_h2048w2048gt.5.jpg" class="carousel-image">
              <img class="lazyOwl work-viewer-image" src="/images/22874_h550w916gt.5.jpg" />
            </a>
          </div>
          <div class="viewer-meta wrapper">
            <div class="viewer-multi wrapper"><div id="viewer-carousel-multi"></div></div>
            <div class="viewer-caption">
              <p><span class="viewer-caption-artist">Jean-Pierre Sudre</span>, <span class="viewer-caption-title"><i>Apocalypse, Révélation</i></span>, <span class="viewer-caption-year">1967</span></p>
              <p><span class="viewer-caption-media">Vintage gelatin silver print</span>, <span class="viewer-caption-dimensions">15 3/4 x 8 11/16 in. (40 x 22.1 cm)</span></p>
              <p><span class="viewer-caption-inventory">1968</span></p>
              <p><span class="viewer-caption-retail"></span></p>
            </div>
          </div>
        </div>
      </div>
    </body></html>
    """
    jpeg_bytes = _jpeg_bytes(420, 320)
    requested_urls: list[str] = []

    class FakeSyncResp:
        def __init__(self, url: str, *, text: str = "", content: bytes = b"", content_type: str = "text/html"):
            self.url = url
            self.text = text
            self.content = content
            self.headers = {"content-type": content_type}

        def raise_for_status(self):
            return None

    class FakeSyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, *args, **kwargs):
            requested_urls.append(url)
            if url.endswith("/exhibition_works/2408"):
                return FakeSyncResp(url, text=viewer_html)
            return FakeSyncResp(url, content=jpeg_bytes, content_type="image/jpeg")

    class FakeAsyncResp:
        def __init__(self, url: str, text: str):
            self.url = url
            self.text = text
            self.content = text.encode("utf-8")
            self.headers = {"content-type": "text/html; charset=utf-8"}

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, *args, **kwargs):
            requested_urls.append(url)
            return FakeAsyncResp(url, listing_html)

    monkeypatch.setattr(upload_router.httpx, "Client", FakeSyncClient)
    monkeypatch.setattr(upload_router.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(upload_router, "UPLOAD_DIR", tmp_path)

    res = asyncio.run(
        upload_router.upload_url(upload_router.URLUpload(url="https://gittermangallery.com/exhibition/159/"))
    )
    assert res["page_count"] == 2
    assert "https://gittermangallery.com/exhibition/159/exhibition_works/2408" in requested_urls
    assert "https://gittermangallery.com/images/19238_h2048w2048gt.5.jpg" in requested_urls
    assert "https://gittermangallery.com/images/22874_h2048w2048gt.5.jpg" in requested_urls

    pdf_path = str(tmp_path / f"{res['pdf_id']}.pdf")
    records = extract_artworks(analyze_pdf(pdf_path))
    assert len(records) == 2

    assert records[0]["artist_name"] == "Jean-Pierre Sudre"
    assert records[0]["artwork_title"] == "Matériographie"
    assert records[0]["year_created"] == "1965-1970"
    assert records[0]["medium"] == "Vintage toned gelatin silver print; Mordançage"
    assert records[0]["dimensions"]["original"] == "15 5/8 x 11 3/4 in"
    assert records[0]["price"] == "$9,000"

    # Inventory number like "1968" wrapped in parens must not override actual year "1967"
    assert records[1]["artist_name"] == "Jean-Pierre Sudre"
    assert records[1]["artwork_title"] == "Apocalypse, Révélation"
    assert records[1]["year_created"] == "1967"
    assert records[1]["medium"] == "Vintage gelatin silver print"
    assert records[1]["dimensions"]["original"] == "15 3/4 x 8 11/16 in"
    assert records[1]["price"] is None

    # Direct viewer URL extracts immediately without fetching additional pages
    requested_urls.clear()
    direct_rows = upload_router._extract_viewer_carousel_rows(
        viewer_html,
        "https://gittermangallery.com/exhibition/159/exhibition_works/2408",
    )
    assert len(direct_rows) == 2
    assert requested_urls == []




