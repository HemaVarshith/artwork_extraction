import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpDown,
  CheckCircle,
  CheckCircle2,
  Database,
  Download,
  FileSpreadsheet,
  FileText,
  GitCompare,
  Globe,
  Image as ImageIcon,
  Link2,
  LoaderCircle,
  Search,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";

import {
  compareArtworksWithWebsite,
  fetchWebsiteArtworks,
  getWebsiteApiStatus,
  mediaUrl,
  testWebsiteApiConnection,
} from "../services/api";
import type {
  Artwork,
  Extraction,
  WebsiteApiStatus,
  WebsiteArtwork,
  WebsiteComparisonItem,
  WebsiteComparisonRecordStatus,
  WebsiteComparisonResponse,
} from "../types";
import ComparisonFieldTable from "./ComparisonFieldTable";
import CopyTitleButton from "./CopyTitleButton";

type StatusFilter = "all" | WebsiteComparisonRecordStatus;
type SortOption = "issues_first" | "default" | "score_desc" | "title_asc";

const statusLabel: Record<WebsiteComparisonRecordStatus, string> = {
  matched: "Matched",
  mismatched: "Mismatched",
  missing_from_website: "Missing from website",
  missing_from_pdf: "Missing from PDF",
};

const statusPriority: Record<WebsiteComparisonRecordStatus, number> = {
  mismatched: 0,
  missing_from_website: 1,
  missing_from_pdf: 2,
  matched: 3,
};

const displayValue = (value: string | null | undefined) =>
  value && value.trim() ? value.trim() : "Unavailable";

function csvCell(value: string | number | null | undefined): string {
  const str = String(value ?? "").replace(/"/g, '""');
  return `"${str}"`;
}

function ThumbnailBox({
  src,
  alt,
  sourceLabel,
  onZoom,
}: {
  src: string | null | undefined;
  alt: string;
  sourceLabel: string;
  onZoom: (url: string, label: string) => void;
}) {
  const [broken, setBroken] = useState(false);

  useEffect(() => {
    setBroken(false);
  }, [src]);

  return (
    <div className="cmp-thumb-box">
      <span className="cmp-thumb-tag">{sourceLabel}</span>
      {src && !broken ? (
        <button
          type="button"
          className="cmp-thumb-btn"
          title={`View ${sourceLabel} image`}
          onClick={() => onZoom(src, `${alt} — ${sourceLabel}`)}
        >
          <img
            src={src}
            alt={`${alt} (${sourceLabel})`}
            onError={() => setBroken(true)}
          />
        </button>
      ) : (
        <div className="cmp-thumb-empty">
          <ImageIcon size={16} />
          <span>No image</span>
        </div>
      )}
    </div>
  );
}

export default function WebsiteComparisonPanel({
  result,
  onCompared,
}: {
  result: Extraction;
  onCompared: (artworks: Artwork[]) => void;
}) {
  const [eventId, setEventId] = useState("");
  const [venueId, setVenueId] = useState("");
  const [limit, setLimit] = useState("50");
  const [offset, setOffset] = useState("0");
  const [apiStatus, setApiStatus] = useState<WebsiteApiStatus | null>(null);
  const [connectionState, setConnectionState] = useState<
    "idle" | "connected" | "error"
  >("idle");
  const [busyAction, setBusyAction] = useState<
    "" | "test" | "fetch" | "compare"
  >("");
  const [successMessage, setSuccessMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [websiteArtworks, setWebsiteArtworks] = useState<WebsiteArtwork[]>([]);
  const [comparison, setComparison] =
    useState<WebsiteComparisonResponse | null>(null);
  const [filterStatus, setFilterStatus] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortOption>("issues_first");
  const [zoomedImage, setZoomedImage] = useState<{
    url: string;
    label: string;
  } | null>(null);

  useEffect(() => {
    let active = true;
    getWebsiteApiStatus()
      .then((status) => {
        if (active) setApiStatus(status);
      })
      .catch(() => {
        if (active) setApiStatus(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const filteredComparisons = useMemo(() => {
    if (!comparison) return [];
    const needle = searchQuery.trim().toLowerCase();

    const list = comparison.comparisons.filter((item) => {
      if (filterStatus !== "all" && item.status !== filterStatus) {
        return false;
      }
      if (!needle) return true;

      const searchable = [
        item.pdf_artwork?.artwork_title,
        item.website_artwork?.artwork_title,
        item.pdf_artwork?.artist_name,
        item.website_artwork?.artist_name,
        item.pdf_artwork?.medium,
        item.website_artwork?.medium,
        item.website_artwork?.inventory_code,
        item.website_artwork?.id,
        ...item.field_comparisons.flatMap((f) => [
          f.pdf_value,
          f.website_value,
        ]),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();

      return searchable.includes(needle);
    });

    if (sortBy === "default") return list;

    return [...list].sort((a, b) => {
      if (sortBy === "issues_first") {
        const diff = statusPriority[a.status] - statusPriority[b.status];
        if (diff !== 0) return diff;
        return b.mismatched_fields.length - a.mismatched_fields.length;
      }
      if (sortBy === "score_desc") {
        return b.match_score - a.match_score;
      }
      const titleA =
        a.pdf_artwork?.artwork_title ||
        a.website_artwork?.artwork_title ||
        "Untitled";
      const titleB =
        b.pdf_artwork?.artwork_title ||
        b.website_artwork?.artwork_title ||
        "Untitled";
      return titleA.localeCompare(titleB);
    });
  }, [comparison, filterStatus, searchQuery, sortBy]);

  const summaryBreakdown = useMemo(() => {
    if (!comparison) return null;
    const total = comparison.comparisons.length || 1;
    const {
      matched_count,
      mismatched_count,
      missing_from_website_count,
      missing_from_pdf_count,
    } = comparison.summary;
    const matchRate = Math.round((matched_count / total) * 100);
    return {
      total: comparison.comparisons.length,
      matchRate,
      matchedPct: (matched_count / total) * 100,
      mismatchedPct: (mismatched_count / total) * 100,
      missingWebPct: (missing_from_website_count / total) * 100,
      missingPdfPct: (missing_from_pdf_count / total) * 100,
    };
  }, [comparison]);

  const parsedLimit = Math.max(1, Number(limit) || 50);
  const parsedOffset = Math.max(0, Number(offset) || 0);
  const hasIdentifiers = Boolean(eventId.trim() || venueId.trim());

  const invalidateFetchedResults = () => {
    setWebsiteArtworks([]);
    setComparison(null);
    setSuccessMessage("");
    setErrorMessage("");
  };

  function toggleStatusCard(target: WebsiteComparisonRecordStatus) {
    setFilterStatus((current) => (current === target ? "all" : target));
  }

  function handleExportCsv() {
    if (!comparison) return;
    const headers = [
      "Record Status",
      "Match Score (%)",
      "Artwork Title",
      "Artist Name",
      "PDF Pages",
      "Website ID",
      "Field",
      "PDF Value",
      "Website Value",
      "Field Status",
    ];
    const rows: string[] = [headers.map(csvCell).join(",")];

    comparison.comparisons.forEach((item: WebsiteComparisonItem) => {
      const title =
        item.pdf_artwork?.artwork_title ||
        item.website_artwork?.artwork_title ||
        "Untitled";
      const artist =
        item.pdf_artwork?.artist_name ||
        item.website_artwork?.artist_name ||
        "";
      const pages = item.pdf_artwork?.page_numbers.join("; ") || "";
      const webId =
        item.website_artwork?.inventory_code ||
        item.website_artwork?.id ||
        "";
      const scorePct =
        item.match_score > 0 ? Math.round(item.match_score * 100) : 0;

      item.field_comparisons.forEach((field) => {
        rows.push(
          [
            statusLabel[item.status],
            scorePct,
            title,
            artist,
            pages,
            webId,
            field.label,
            field.pdf_value || "",
            field.website_value || "",
            field.status,
          ]
            .map(csvCell)
            .join(","),
        );
      });
    });

    const blob = new Blob([rows.join("\n")], {
      type: "text/csv;charset=utf-8;",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `artwork-comparison-${result.pdf_id}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  async function handleTestConnection() {
    setBusyAction("test");
    setErrorMessage("");
    setSuccessMessage("");

    try {
      const response = await testWebsiteApiConnection({
        event_id: eventId,
        venue_id: venueId,
      });
      setConnectionState(response.connected ? "connected" : "error");
      setSuccessMessage(response.message);
      const latestStatus = await getWebsiteApiStatus();
      setApiStatus(latestStatus);
    } catch (error: any) {
      setConnectionState("error");
      setErrorMessage(
        error?.response?.data?.detail ||
          error.message ||
          "Could not connect to the external website API.",
      );
    } finally {
      setBusyAction("");
    }
  }

  async function handleFetchArtworks() {
    if (!hasIdentifiers) {
      setErrorMessage("Please enter an Event ID or Venue ID.");
      return;
    }

    setBusyAction("fetch");
    setErrorMessage("");
    setSuccessMessage("");

    try {
      const response = await fetchWebsiteArtworks({
        event_id: eventId,
        venue_id: venueId,
        limit: parsedLimit,
        offset: parsedOffset,
      });
      setWebsiteArtworks(response.artworks || []);
      setComparison(null);
      setConnectionState("connected");
      setSuccessMessage(
        `Retrieved ${response.total_fetched} artwork records from the website API (${response.pages_fetched} page${response.pages_fetched === 1 ? "" : "s"}).`,
      );
    } catch (error: any) {
      setErrorMessage(
        error?.response?.data?.detail ||
          error.message ||
          "Failed to fetch artwork records from the website API.",
      );
    } finally {
      setBusyAction("");
    }
  }

  async function handleCompare() {
    if (!hasIdentifiers && websiteArtworks.length === 0) {
      setErrorMessage(
        "Enter an Event ID / Venue ID or fetch website artwork data first.",
      );
      return;
    }

    setBusyAction("compare");
    setErrorMessage("");
    setSuccessMessage("");

    try {
      const response = await compareArtworksWithWebsite(result.pdf_id, {
        event_id: eventId.trim() || undefined,
        venue_id: venueId.trim() || undefined,
        limit: parsedLimit,
        offset: parsedOffset,
        website_artworks:
          websiteArtworks.length > 0 ? websiteArtworks : undefined,
      });

      setWebsiteArtworks(response.website_artworks || []);
      setComparison(response);
      setFilterStatus("all");
      setSearchQuery("");
      onCompared(response.artworks || []);
      setSuccessMessage(
        `Comparison complete: ${response.summary.matched_count} matched, ${response.summary.mismatched_count} mismatched, ${response.summary.missing_from_website_count} missing from website, ${response.summary.missing_from_pdf_count} missing from PDF.`,
      );
    } catch (error: any) {
      setErrorMessage(
        error?.response?.data?.detail ||
          error.message ||
          "Comparison with website API data failed.",
      );
    } finally {
      setBusyAction("");
    }
  }

  return (
    <section className="batch-comparison-panel">
      <div className="batch-comparison-heading">
        <div>
          <span className="section-eyebrow">WEBSITE API VERIFICATION</span>
          <h2>Compare against website API</h2>
          <p>
            Enter the Event ID and Venue ID for the external API configured on
            the backend, fetch artwork records, and compare them against the
            extracted PDF catalogue.
          </p>
        </div>

        <div className="batch-count">
          {result.artworks.length} PDF artworks
        </div>
      </div>

      {/* API CONFIGURATION */}
      <div className="api-config-card">
        <div className="api-config-top">
          <div className="api-config-title">
            <Globe size={16} />
            <strong>Website API Parameters</strong>
          </div>

          <div
            className={`api-status-pill ${
              connectionState === "connected"
                ? "connected"
                : connectionState === "error"
                  ? "error"
                  : apiStatus?.configured
                    ? "ready"
                    : "unconfigured"
            }`}
          >
            <ShieldCheck size={14} />
            <span>
              {connectionState === "connected"
                ? "API connected"
                : connectionState === "error"
                  ? "Connection failed"
                  : apiStatus?.configured
                    ? "Credentials configured on backend"
                    : "Backend API credentials not configured"}
            </span>
          </div>
        </div>

        <div className="api-sources-grid">
          <div className="api-input-row">
            <label className="api-field-label" htmlFor="event-id-input">
              Event ID
            </label>
            <div className="api-input-wrap">
              <Link2 size={16} />
              <input
                id="event-id-input"
                type="text"
                value={eventId}
                onChange={(event) => {
                  setEventId(event.target.value);
                  invalidateFetchedResults();
                }}
                placeholder="e.g. 12345"
                disabled={Boolean(busyAction)}
              />
            </div>
          </div>

          <div className="api-input-row">
            <label className="api-field-label" htmlFor="venue-id-input">
              Venue ID
            </label>
            <div className="api-input-wrap">
              <Link2 size={16} />
              <input
                id="venue-id-input"
                type="text"
                value={venueId}
                onChange={(event) => {
                  setVenueId(event.target.value);
                  invalidateFetchedResults();
                }}
                placeholder="e.g. 6789"
                disabled={Boolean(busyAction)}
              />
            </div>
          </div>
        </div>

        <div className="api-sources-grid">
          <div className="api-input-row">
            <label className="api-field-label" htmlFor="limit-input">
              Limit
            </label>
            <div className="api-input-wrap">
              <input
                id="limit-input"
                type="number"
                min={1}
                value={limit}
                onChange={(event) => {
                  setLimit(event.target.value);
                  invalidateFetchedResults();
                }}
                disabled={Boolean(busyAction)}
              />
            </div>
          </div>

          <div className="api-input-row">
            <label className="api-field-label" htmlFor="offset-input">
              Offset
            </label>
            <div className="api-input-wrap">
              <input
                id="offset-input"
                type="number"
                min={0}
                value={offset}
                onChange={(event) => {
                  setOffset(event.target.value);
                  invalidateFetchedResults();
                }}
                disabled={Boolean(busyAction)}
              />
            </div>
          </div>
        </div>

        <small className="api-hint">
          API key and HTTP method are stored securely on the backend (.env) and
          are never entered or exposed in the browser.
        </small>

        <div className="batch-upload-row">
          <button
            type="button"
            className="secondary"
            onClick={handleTestConnection}
            disabled={Boolean(busyAction)}
          >
            {busyAction === "test" ? (
              <LoaderCircle size={15} className="spin" />
            ) : (
              <ShieldCheck size={15} />
            )}
            {busyAction === "test"
              ? "Testing connection..."
              : "Test API Connection"}
          </button>

          <button
            type="button"
            className="secondary"
            onClick={handleFetchArtworks}
            disabled={Boolean(busyAction) || !hasIdentifiers}
          >
            {busyAction === "fetch" ? (
              <LoaderCircle size={15} className="spin" />
            ) : (
              <Download size={15} />
            )}
            {busyAction === "fetch"
              ? "Fetching artworks..."
              : "Fetch Website Artwork Data"}
          </button>

          <button
            type="button"
            className="primary batch-compare-button"
            onClick={handleCompare}
            disabled={
              Boolean(busyAction) ||
              (!hasIdentifiers && websiteArtworks.length === 0)
            }
          >
            {busyAction === "compare" ? (
              <LoaderCircle size={15} className="spin" />
            ) : (
              <GitCompare size={15} />
            )}
            {busyAction === "compare"
              ? "Comparing artwork data..."
              : "Compare Artwork Data"}
          </button>
        </div>

        {successMessage && (
          <div className="api-feedback success">
            <CheckCircle size={15} />
            <span>{successMessage}</span>
          </div>
        )}

        {errorMessage && (
          <div className="api-feedback error">
            <AlertCircle size={15} />
            <span>{errorMessage}</span>
          </div>
        )}
      </div>

      {/* SOURCE OVERVIEW */}
      <div className="api-sources-grid">
        <div className="api-source-box">
          <div className="api-source-head">
            <FileText size={16} />
            <strong>Uploaded Catalogue PDF</strong>
            <span>{result.artworks.length} records</span>
          </div>
          <p className="muted">
            {result.pages.length} pages analyzed · {result.images.length} extracted images
          </p>
        </div>

        <div className="api-source-box">
          <div className="api-source-head">
            <Database size={16} />
            <strong>Website API Data</strong>
            <span>{websiteArtworks.length} records</span>
          </div>
          <p className="muted">
            {websiteArtworks.length > 0
              ? `Ready to compare (${websiteArtworks.length} normalized records retrieved).`
              : "Fetch website artwork data to preview records before comparing."}
          </p>
        </div>
      </div>

      {/* PREVIEW BEFORE COMPARISON */}
      {websiteArtworks.length > 0 && !comparison && (
        <div className="api-preview-list">
          <div className="review-column-heading">
            Retrieved Website Artworks ({websiteArtworks.length})
          </div>
          <div className="api-preview-grid">
            {websiteArtworks.slice(0, 12).map((item) => (
              <article className="api-preview-card" key={item.id}>
                <div className="api-preview-title-row">
                  <strong>{displayValue(item.artwork_title)}</strong>
                  <CopyTitleButton title={item.artwork_title} />
                </div>
                <span>{displayValue(item.artist_name)}</span>
                <small>
                  {[item.medium, item.dimensions?.original, item.year_created]
                    .filter(Boolean)
                    .join(" · ") || "No additional metadata"}
                </small>
              </article>
            ))}
          </div>
        </div>
      )}

      {/* COMPARISON RESULTS */}
      {comparison && summaryBreakdown && (
        <div className="cmp-results-shell">
          <div className="cmp-results-header">
            <div>
              <span className="section-eyebrow">VERIFICATION REPORT</span>
              <h3>Comparison results</h3>
              <p className="muted">
                Comparing {comparison.summary.total_pdf_artworks} PDF catalogue{" "}
                {comparison.summary.total_pdf_artworks === 1
                  ? "record"
                  : "records"}{" "}
                with {comparison.summary.total_website_artworks} website API{" "}
                {comparison.summary.total_website_artworks === 1
                  ? "record"
                  : "records"}
                .
              </p>
            </div>

            <div className="cmp-header-actions">
              <div className="cmp-match-pill">
                <strong>{summaryBreakdown.matchRate}%</strong>
                <span>exact match rate</span>
              </div>

              <button
                type="button"
                className="secondary cmp-export-btn"
                onClick={handleExportCsv}
              >
                <FileSpreadsheet size={15} />
                Export CSV
              </button>
            </div>
          </div>

          {/* PROPORTIONAL BREAKDOWN BAR */}
          {summaryBreakdown.total > 0 && (
            <div
              className="cmp-progress-bar"
              aria-label="Comparison status distribution"
            >
              {summaryBreakdown.matchedPct > 0 && (
                <div
                  className="cmp-progress-seg matched"
                  style={{ width: `${summaryBreakdown.matchedPct}%` }}
                  title={`${comparison.summary.matched_count} matched`}
                />
              )}
              {summaryBreakdown.mismatchedPct > 0 && (
                <div
                  className="cmp-progress-seg mismatched"
                  style={{ width: `${summaryBreakdown.mismatchedPct}%` }}
                  title={`${comparison.summary.mismatched_count} mismatched`}
                />
              )}
              {summaryBreakdown.missingWebPct > 0 && (
                <div
                  className="cmp-progress-seg missing_from_website"
                  style={{ width: `${summaryBreakdown.missingWebPct}%` }}
                  title={`${comparison.summary.missing_from_website_count} missing from website`}
                />
              )}
              {summaryBreakdown.missingPdfPct > 0 && (
                <div
                  className="cmp-progress-seg missing_from_pdf"
                  style={{ width: `${summaryBreakdown.missingPdfPct}%` }}
                  title={`${comparison.summary.missing_from_pdf_count} missing from PDF`}
                />
              )}
            </div>
          )}

          {/* CLICKABLE KPI CARDS */}
          <div className="cmp-kpi-grid">
            <button
              type="button"
              className={`cmp-kpi-card matched ${filterStatus === "matched" ? "active" : ""}`}
              onClick={() => toggleStatusCard("matched")}
            >
              <div className="cmp-kpi-top">
                <span>Matched</span>
                <CheckCircle2 size={17} />
              </div>
              <strong>{comparison.summary.matched_count}</strong>
              <small>All required fields align</small>
            </button>

            <button
              type="button"
              className={`cmp-kpi-card mismatched ${filterStatus === "mismatched" ? "active" : ""}`}
              onClick={() => toggleStatusCard("mismatched")}
            >
              <div className="cmp-kpi-top">
                <span>Mismatched</span>
                <AlertTriangle size={17} />
              </div>
              <strong>{comparison.summary.mismatched_count}</strong>
              <small>Records with differing fields</small>
            </button>

            <button
              type="button"
              className={`cmp-kpi-card missing_from_website ${filterStatus === "missing_from_website" ? "active" : ""}`}
              onClick={() => toggleStatusCard("missing_from_website")}
            >
              <div className="cmp-kpi-top">
                <span>Missing from website</span>
                <XCircle size={17} />
              </div>
              <strong>{comparison.summary.missing_from_website_count}</strong>
              <small>In PDF, not found in API</small>
            </button>

            <button
              type="button"
              className={`cmp-kpi-card missing_from_pdf ${filterStatus === "missing_from_pdf" ? "active" : ""}`}
              onClick={() => toggleStatusCard("missing_from_pdf")}
            >
              <div className="cmp-kpi-top">
                <span>Missing from PDF</span>
                <Database size={17} />
              </div>
              <strong>{comparison.summary.missing_from_pdf_count}</strong>
              <small>In API, not found in PDF</small>
            </button>
          </div>

          {/* TOOLBAR: FILTER TABS + SEARCH + SORT */}
          <div className="cmp-toolbar">
            <div className="api-filter-tabs">
              {(
                [
                  ["all", `All (${comparison.comparisons.length})`],
                  ["matched", `Matched (${comparison.summary.matched_count})`],
                  [
                    "mismatched",
                    `Mismatched (${comparison.summary.mismatched_count})`,
                  ],
                  [
                    "missing_from_website",
                    `Missing from Website (${comparison.summary.missing_from_website_count})`,
                  ],
                  [
                    "missing_from_pdf",
                    `Missing from PDF (${comparison.summary.missing_from_pdf_count})`,
                  ],
                ] as [StatusFilter, string][]
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={filterStatus === key ? "active" : ""}
                  onClick={() => setFilterStatus(key)}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="cmp-toolbar-controls">
              <label className="cmp-search-box">
                <Search size={15} />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search title, artist, medium, ID..."
                />
                {searchQuery && (
                  <button
                    type="button"
                    className="cmp-search-clear"
                    onClick={() => setSearchQuery("")}
                    aria-label="Clear search"
                  >
                    <X size={13} />
                  </button>
                )}
              </label>

              <label className="cmp-sort-box">
                <ArrowUpDown size={14} />
                <select
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as SortOption)}
                  aria-label="Sort comparison results"
                >
                  <option value="issues_first">Issues first</option>
                  <option value="default">Original order</option>
                  <option value="score_desc">Highest match score</option>
                  <option value="title_asc">Title (A–Z)</option>
                </select>
              </label>
            </div>
          </div>

          <div className="cmp-results-count">
            Showing {filteredComparisons.length} of{" "}
            {comparison.comparisons.length} comparison{" "}
            {comparison.comparisons.length === 1 ? "record" : "records"}
          </div>

          {filteredComparisons.length === 0 ? (
            <div className="empty">
              No artworks match your current filter or search query.
            </div>
          ) : (
            <div className="api-comparison-list">
              {filteredComparisons.map((item, idx) => {
                const rawTitle =
                  item.pdf_artwork?.artwork_title?.trim() ||
                  item.website_artwork?.artwork_title?.trim() ||
                  "";
                const title = rawTitle || "Untitled";
                const artist =
                  item.pdf_artwork?.artist_name ||
                  item.website_artwork?.artist_name ||
                  "Artist unavailable";

                const pdfImg = item.pdf_artwork?.primary_image
                  ? mediaUrl(item.pdf_artwork.primary_image)
                  : null;
                const webImg = item.website_artwork?.image_url || null;

                const matchedFieldCount = item.field_comparisons.filter(
                  (f) => f.status === "matched" || f.status === "possible_match",
                ).length;
                const differentFieldCount = item.field_comparisons.filter(
                  (f) => f.status === "different",
                ).length;

                const mismatchedLabels = item.field_comparisons
                  .filter(
                    (f) =>
                      f.status === "different" ||
                      item.mismatched_fields.includes(f.field),
                  )
                  .map((f) => f.label);

                return (
                  <article
                    className={`api-comparison-card ${item.status}`}
                    key={item.comparison_id}
                  >
                    <div className="cmp-card-top">
                      <div className="cmp-card-visuals">
                        <ThumbnailBox
                          src={pdfImg}
                          alt={title}
                          sourceLabel="PDF"
                          onZoom={(url, label) =>
                            setZoomedImage({ url, label })
                          }
                        />
                        <ThumbnailBox
                          src={webImg}
                          alt={title}
                          sourceLabel="Website"
                          onZoom={(url, label) =>
                            setZoomedImage({ url, label })
                          }
                        />
                      </div>

                      <div className="cmp-card-summary">
                        <div className="cmp-card-title-row">
                          <div className="cmp-card-headings">
                            <span className="cmp-record-index">
                              #{String(idx + 1).padStart(2, "0")}
                            </span>
                            <div>
                              <div className="cmp-title-copy-row">
                                <h4>{title}</h4>
                                <CopyTitleButton title={rawTitle} />
                              </div>
                              <p className="cmp-card-artist">{artist}</p>
                            </div>
                          </div>

                          <span className={`api-record-badge ${item.status}`}>
                            {item.status === "matched" && (
                              <CheckCircle2 size={13} />
                            )}
                            {item.status === "mismatched" && (
                              <AlertTriangle size={13} />
                            )}
                            {(item.status === "missing_from_website" ||
                              item.status === "missing_from_pdf") && (
                              <XCircle size={13} />
                            )}
                            <span>{statusLabel[item.status]}</span>
                          </span>
                        </div>

                        <div className="cmp-meta-pills">
                          <span className="cmp-meta-pill">
                            <FileText size={12} />
                            {item.pdf_artwork
                              ? `PDF Page ${item.pdf_artwork.page_numbers.join(", ") || "—"}`
                              : "Not in PDF"}
                          </span>

                          <span className="cmp-meta-pill">
                            <Globe size={12} />
                            {item.website_artwork
                              ? `Website ID: ${item.website_artwork.inventory_code || item.website_artwork.id}`
                              : "Not on Website"}
                          </span>

                          {item.match_score > 0 && (
                            <span className="cmp-meta-pill score">
                              <ShieldCheck size={12} />
                              {Math.round(item.match_score * 100)}% match
                              confidence
                            </span>
                          )}

                          {item.pdf_artwork && item.website_artwork && (
                            <span className="cmp-meta-pill">
                              {matchedFieldCount} of{" "}
                              {item.field_comparisons.length} fields matched
                              {differentFieldCount > 0
                                ? ` · ${differentFieldCount} diff`
                                : ""}
                            </span>
                          )}
                        </div>

                        {item.status === "mismatched" &&
                          mismatchedLabels.length > 0 && (
                            <div className="cmp-callout warning">
                              <AlertTriangle size={14} />
                              <span>
                                <strong>Needs attention:</strong>{" "}
                                {mismatchedLabels.join(", ")}{" "}
                                {mismatchedLabels.length === 1
                                  ? "differs or is missing"
                                  : "differ or are missing"}{" "}
                                between the PDF and Website records.
                              </span>
                            </div>
                          )}

                        {item.status === "missing_from_website" && (
                          <div className="cmp-callout danger">
                            <AlertCircle size={14} />
                            <span>
                              Extracted from PDF page{" "}
                              {item.pdf_artwork?.page_numbers.join(", ") || "—"}
                              , but no matching artwork was found in the Website
                              API results.
                            </span>
                          </div>
                        )}

                        {item.status === "missing_from_pdf" && (
                          <div className="cmp-callout danger">
                            <AlertCircle size={14} />
                            <span>
                              Found on the Website API, but no matching record
                              was extracted from the uploaded PDF catalogue.
                            </span>
                          </div>
                        )}
                      </div>
                    </div>

                    <ComparisonFieldTable
                      fields={item.field_comparisons}
                      hasPdf={Boolean(item.pdf_artwork)}
                      hasWebsite={Boolean(item.website_artwork)}
                    />
                  </article>
                );
              })}
            </div>
          )}
        </div>
      )}

      {zoomedImage && (
        <div
          className="modal-backdrop"
          onClick={() => setZoomedImage(null)}
          role="dialog"
          aria-modal="true"
        >
          <div
            className="cmp-lightbox"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="cmp-lightbox-head">
              <strong>{zoomedImage.label}</strong>
              <button
                type="button"
                className="close"
                onClick={() => setZoomedImage(null)}
                aria-label="Close image preview"
              >
                <X size={16} />
              </button>
            </div>
            <img src={zoomedImage.url} alt={zoomedImage.label} />
          </div>
        </div>
      )}
    </section>
  );
}
