import { useMemo, useState } from "react";
import { Search, ArrowUpDown, Image as ImageIcon, Copy, Check } from "lucide-react";
import type { Artwork } from "../types";
import { mediaUrl } from "../services/api";

const value = (v: string | null | undefined) => v?.trim() || "Not found";

export default function ArtworkGallery({
  items,
  onSelect,
}: {
  items: Artwork[];
  onSelect: (a: Artwork) => void;
}) {
  const [query, setQuery] = useState("");
  const [medium, setMedium] = useState("all");
  const [sort, setSort] = useState("page");
  const [brokenImages, setBrokenImages] = useState<Set<string>>(new Set());

  const mediums = useMemo(
    () => Array.from(new Set(items.map((x) => x.medium).filter(Boolean))) as string[],
    [items]
  );
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const copyTitle = async (a: Artwork) => {
    if (!a.artwork_title) return;

    await navigator.clipboard.writeText(a.artwork_title);
    setCopiedId(a.id);

    setTimeout(() => setCopiedId(null), 1500);
  };
  const filtered = useMemo(
    () =>
      items
        .filter(
          (a) =>
            `${a.artwork_title || ""} ${a.medium || ""}`
              .toLowerCase()
              .includes(query.toLowerCase()) &&
            (medium === "all" || a.medium === medium)
        )
        .sort((a, b) =>
          sort === "title"
            ? (a.artwork_title || "").localeCompare(b.artwork_title || "")
            : (a.page_numbers[0] || 0) - (b.page_numbers[0] || 0)
        ),
    [items, query, medium, sort]
  );

  return (
    <div>
      <div className="gallery-toolbar">
        <div>
          <h2>Extracted artworks</h2>
          <p className="muted">
            {filtered.length} of {items.length} artwork records
          </p>
        </div>

        <div className="filters">
          <label className="search">
            <Search size={17} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search artworks"
            />
          </label>

          <select
            value={medium}
            onChange={(e) => setMedium(e.target.value)}
          >
            <option value="all">All mediums</option>
            {mediums.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>

          <button
            className="secondary"
            onClick={() => setSort(sort === "page" ? "title" : "page")}
          >
            <ArrowUpDown size={16} />
            {sort === "page" ? "Page order" : "Title order"}
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="empty">No artwork records match your search.</div>
      ) : (
        <div className="art-grid">
          {filtered.map((a) => (
            <article
              className="art-card"
              key={a.id}
              onClick={() => onSelect(a)}
            >
              <div className="art-image">
                {a.primary_image && !brokenImages.has(a.primary_image) ? (
                  <img
                    src={mediaUrl(a.primary_image)}
                    alt={a.artwork_title || "Artwork"}
                    onError={() =>
                      setBrokenImages((current) => {
                        const next = new Set(current);
                        next.add(a.primary_image as string);
                        return next;
                      })
                    }
                  />
                ) : (
                  <div className="no-image">
                    <ImageIcon size={30} />
                    <span>Artwork image not found</span>
                  </div>
                )}
              </div>

              <div className="art-content">
                <div className="art-meta-top">
                  <span>PAGE {a.page_numbers.join(", ") || "—"}</span>
                  <span
                    className={
                      a.verification_status?.toLowerCase() === "needs_review" ||
                      (!a.verification_status && a.missing_fields.length)
                        ? "status review"
                        : "status good"
                    }
                  >
                    {a.verification_status?.toLowerCase() === "needs_review" ||
                    (!a.verification_status && a.missing_fields.length)
                      ? "Review required"
                      : "Extracted"}
                  </span>
                </div>

                <div className="art-title-row">
                  <h3>{value(a.artwork_title)}</h3>

                  <button
                    className="copy-title-btn"
                    title="Copy artwork title"
                    onClick={(e) => {
                      e.stopPropagation();
                      copyTitle(a);
                    }}
                  >
                    {copiedId === a.id ? <Check size={15} /> : <Copy size={15} />}
                  </button>
                </div>

                <dl className="card-fields">
                  <dt>Medium</dt>
                  <dd>{value(a.medium)}</dd>

                  <dt>Size</dt>
                  <dd>{value(a.dimensions?.original)}</dd>

                  <dt>Year Created</dt>
                  <dd>{value(a.year_created)}</dd>
                </dl>

                <div className="card-price">
                  <span>Price:</span>
                  <strong>{value(a.price)}</strong>
                </div>

                {a.api_comparison && (
                  <div
                    className={`card-screenshot-status ${
                      a.api_comparison.status === "matched"
                        ? "matched"
                        : a.api_comparison.status === "mismatched"
                          ? "needs_review"
                          : "not_matched"
                    }`}
                  >
                    {a.api_comparison.status === "matched"
                      ? `Website API matched · ${Math.round(a.api_comparison.match_score * 100)}%`
                      : a.api_comparison.status === "mismatched"
                        ? `Website API mismatch (${a.api_comparison.mismatched_fields.length} field${a.api_comparison.mismatched_fields.length === 1 ? "" : "s"})`
                        : "Missing from website API"}
                  </div>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}