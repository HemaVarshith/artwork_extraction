import { useMemo, useState } from "react";
import {
  Palette,
  RefreshCw,
  FileSearch,
  Layers3,
  ShieldCheck,
  Image,
  FileText,
  LayoutDashboard,
  Sparkles,
  ChevronRight,
  CircleCheck,
  AlertCircle,
  Globe,
} from "lucide-react";

import UploadPanel from "./components/UploadPanel";
import ArtworkGallery from "./components/ArtworkGallery";
import ArtworkDetails from "./components/ArtworkDetails";
import WebsiteComparisonPanel from "./components/WebsiteComparisonPanel";

import type { Artwork, Extraction } from "./types";

export default function App() {
  const [result, setResult] = useState<Extraction | null>(null);
  const [selected, setSelected] = useState<Artwork | null>(null);
  const [activeSection, setActiveSection] = useState<
    "overview" | "collection" | "pdf" | "comparison"
  >("overview");

  const summary = useMemo(() => {
    if (!result) return null;

    const extracted = result.artworks.filter((item) => {
      const status = item.verification_status?.toLowerCase();
      return status
        ? status === "extracted"
        : !item.missing_fields || item.missing_fields.length === 0;
    }).length;

    const review = result.artworks.length - extracted;

    return {
      total: result.artworks.length,
      verified: extracted,
      review,
      images: result.images.length,
      pages: result.pages.length,
    };
  }, [result]);

  const resetWorkspace = () => {
    setResult(null);
    setSelected(null);
    setActiveSection("overview");
  };

  return (
    <main className="app-shell">
      {/* HEADER */}
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Palette size={21} />
          </div>

          <div className="brand-info">
            <strong>
              ARTWORKS<span>.</span>
            </strong>
          </div>
        </div>

        <div className="header-right">
          <div className="system-status">
            <span className="status-dot" />
            Extraction workspace
          </div>

          {result && (
            <button className="secondary" onClick={resetWorkspace}>
              <RefreshCw size={15} />
              New catalogue
            </button>
          )}
        </div>
      </header>

      {!result ? (
        /* UPLOAD SCREEN */
        <section className="welcome-screen">
          <div className="welcome-content">
            <div className="welcome-label">
              <Sparkles size={14} />
              ARTWORK EXTRACTION
            </div>

            <h1>
              Art collection.
              <br />
              <em>Organized way.</em>
            </h1>

            <p className="welcome-description">
              Turn artworks PDFs into structured way. Extract artwork
              information, dimensions, mediums and images in one simple
              workspace.
            </p>

            <UploadPanel onComplete={setResult} />

            <div className="upload-assurance">
              <span>
                <ShieldCheck size={15} />
                Structured extraction
              </span>

              <span>
                <Image size={15} />
                Artwork image processing
              </span>

              <span>
                <FileSearch size={15} />
                Page-by-page analysis
              </span>
            </div>
          </div>

          <div className="workspace-features">
            <div className="feature-heading">
              <span>YOUR WORKSPACE</span>
              <span>01 — 03</span>
            </div>

            <div className="feature-item">
              <div className="feature-icon">
                <FileSearch size={21} />
              </div>

              <div>
                <strong>Intelligent extraction</strong>
                <p>Identify artwork information across PDF layouts.</p>
              </div>

              <ChevronRight size={17} />
            </div>

            <div className="feature-item">
              <div className="feature-icon">
                <Layers3 size={21} />
              </div>

              <div>
                <strong>Organized artwork records</strong>
                <p>Keep images and extracted metadata together.</p>
              </div>

              <ChevronRight size={17} />
            </div>

            <div className="feature-item">
              <div className="feature-icon">
                <ShieldCheck size={21} />
              </div>

              <div>
                <strong>Verification workspace</strong>
                <p>Compare extracted information against institution APIs.</p>
              </div>

              <ChevronRight size={17} />
            </div>
          </div>
        </section>
      ) : (
        /* RESULTS DASHBOARD */
        <section className="dashboard">
          <aside className="sidebar">
            <div className="sidebar-label">WORKSPACE</div>

            <button
              type="button"
              className={`sidebar-link ${activeSection === "overview" ? "active" : ""}`}
              onClick={() => setActiveSection("overview")}
            >
              <LayoutDashboard size={17} />
              Overview
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeSection === "collection" ? "active" : ""}`}
              onClick={() => setActiveSection("collection")}
            >
              <Palette size={17} />
              Artwork collection
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeSection === "pdf" ? "active" : ""}`}
              onClick={() => setActiveSection("pdf")}
            >
              <FileText size={17} />
              PDF analysis
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeSection === "comparison" ? "active" : ""}`}
              onClick={() => setActiveSection("comparison")}
            >
              <Globe size={17} />
              Website API comparison
            </button>
          </aside>

          <div className="dashboard-main">
            {/* PAGE TITLE */}
            <div className="dashboard-heading">
              <div>
                <div className="breadcrumb">
                  Workspace <ChevronRight size={13} />
                  {activeSection === "overview"
                    ? "Overview"
                    : activeSection === "collection"
                      ? "Artwork collection"
                      : activeSection === "pdf"
                        ? "PDF analysis"
                        : "Website API comparison"}
                </div>

                <h1>
                  {activeSection === "overview"
                    ? "Result overview"
                    : activeSection === "collection"
                      ? "Artwork collection"
                      : activeSection === "pdf"
                        ? "PDF analysis"
                        : "Website API comparison"}
                </h1>

                <p>
                  {activeSection === "overview"
                    ? "Review your extracted artworks information."
                    : activeSection === "collection"
                      ? "Browse and review every extracted artwork record."
                      : activeSection === "pdf"
                        ? "Review source pages and extraction coverage."
                        : "Compare extracted catalogue records with institution API artwork data."}
                </p>
              </div>

              <button className="secondary" onClick={resetWorkspace}>
                <RefreshCw size={15} />
                New upload
              </button>
            </div>

            {/* SUMMARY CARDS */}
            <div className="stats-grid">
              <div className="stat-card">
                <div className="stat-top">
                  <span>Total artworks</span>
                  <div className="stat-icon bronze">
                    <Palette size={18} />
                  </div>
                </div>

                <strong>{summary?.total ?? 0}</strong>
                <small>Extracted artwork records</small>
              </div>

              <div className="stat-card">
                <div className="stat-top">
                  <span>Extracted records</span>
                  <div className="stat-icon green">
                    <CircleCheck size={18} />
                  </div>
                </div>

                <strong>{summary?.verified ?? 0}</strong>
                <small>Artwork records extracted from the PDF</small>
              </div>

              <div className="stat-card">
                <div className="stat-top">
                  <span>Needs review</span>
                  <div className="stat-icon amber">
                    <AlertCircle size={18} />
                  </div>
                </div>

                <strong>{summary?.review ?? 0}</strong>
                <small>Other verification statuses</small>
              </div>

              <div className="stat-card">
                <div className="stat-top">
                  <span>Extracted images</span>
                  <div className="stat-icon blue">
                    <Image size={18} />
                  </div>
                </div>

                <strong>{summary?.images ?? 0}</strong>
                <small>Images found in the PDF</small>
              </div>
            </div>

            {activeSection === "collection" && (
              <ArtworkGallery
                items={result.artworks}
                onSelect={setSelected}
              />
            )}

            {/* PDF ANALYSIS */}
            {activeSection === "pdf" && (
              <section className="analysis-section">
                <div className="section-heading">
                  <div>
                    <span className="section-eyebrow">SOURCE DOCUMENT</span>
                    <h2>PDF page analysis</h2>
                    <p>Overview of the analyzed catalogue pages.</p>
                  </div>

                  <div className="analysis-total">{summary?.pages} Pages</div>
                </div>

                <div className="page-list">
                  {result.pages.map((page) => (
                    <div className="page-card" key={page.page_number}>
                      <div className="page-card-top">
                        <div className="page-number">
                          {String(page.page_number).padStart(2, "0")}
                        </div>

                        {page.is_scanned && (
                          <span className="scan-badge">Scanned</span>
                        )}
                      </div>

                      <strong>{page.page_type.replaceAll("_", " ")}</strong>

                      <div className="page-card-info">
                        <span>
                          <FileText size={12} />
                          {page.text_length} characters
                        </span>

                        <span>
                          <Image size={12} />
                          {page.image_count} images
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* WEBSITE API COMPARISON */}
            {activeSection === "comparison" && (
              <WebsiteComparisonPanel
                result={result}
                onCompared={(artworks) =>
                  setResult((current) =>
                    current ? { ...current, artworks } : current,
                  )
                }
              />
            )}

            <div className="dashboard-footer">
              <span>ARTWORKS ARCHIVE</span>
              <span>Catalogue extraction workspace</span>
            </div>
          </div>
        </section>
      )}

      {selected && result && (
        <ArtworkDetails
          pdfId={result.pdf_id}
          item={selected}
          onClose={() => setSelected(null)}
        />
      )}
    </main>
  );
}