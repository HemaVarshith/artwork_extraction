import { X, AlertCircle, Image as ImageIcon } from "lucide-react";
import { useEffect, useState } from "react";
import type { Artwork } from "../types";
import { mediaUrl } from "../services/api";
import ComparisonFieldTable from "./ComparisonFieldTable";
import CopyTitleButton from "./CopyTitleButton";

const value = (v: string | null | undefined) => v?.trim() || "Not found";

export default function ArtworkDetails({
  pdfId: _pdfId,
  item,
  onClose,
}: {
  pdfId: string;
  item: Artwork;
  onClose: () => void;
}) {
  const [imgError, setImgError] = useState(false);

  useEffect(() => {
    setImgError(false);
  }, [item.id, item.primary_image]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section
        className="details-modal"
        onClick={(e) => e.stopPropagation()}
      >
        <button className="close" onClick={onClose}>
          <X />
        </button>

        <div className="detail-layout">
          <div className="detail-visual">
            {item.primary_image && !imgError ? (
              <img
                src={mediaUrl(item.primary_image)}
                alt={item.artwork_title || "Artwork"}
                onError={() => setImgError(true)}
              />
            ) : (
              <div className="no-image">
                {imgError ? (
                  <ImageIcon />
                ) : (
                  "Artwork image not found"
                )}
              </div>
            )}

            {item.detail_images.map((x) => (
              <img
                key={x}
                src={mediaUrl(x)}
                alt="Artwork detail"
                onError={() => {}}
              />
            ))}
          </div>

          <div>
            <span className="eyebrow">
              ARTWORK RECORD · PAGE {item.page_numbers.join(", ") || "—"}
            </span>

            <div className="detail-title-row">
              <h2>{value(item.artwork_title)}</h2>
              <CopyTitleButton title={item.artwork_title} />
            </div>

            <dl className="detail-dl">
              {Object.entries({
                Artist: item.artist_name,
                Medium: item.medium,
                Dimensions: item.dimensions?.original,
                Height: item.dimensions?.height,
                Width: item.dimensions?.width,
                Depth: item.dimensions?.depth,
                "Year created": item.year_created,
                Price: item.price,
                Currency: item.currency,
                "PDF pages": item.page_numbers.join(", "),
                "Extraction confidence": `${Math.round(item.confidence * 100)}%`,
              }).map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{value(v)}</dd>
                </div>
              ))}
            </dl>

            {(item.verification_status?.toLowerCase() === "needs_review" ||
              (!item.verification_status && item.missing_fields.length > 0)) && (
              <div className="review-note">
                <AlertCircle size={17} />
                Verification needed for: {item.missing_fields.join(", ")}
              </div>
            )}

            {Boolean(item.extra_metadata?.duplicate_verified_by_image) && (
              <div className="comparison-result matched">
                <div>
                  <strong>Image-verified duplicate merged</strong>
                  <span>
                    Combined matching pages (
                    {item.page_numbers.join(", ") || "—"}) after image
                    comparison (
                    {typeof item.extra_metadata?.duplicate_image_confidence ===
                    "number"
                      ? `${Math.round(
                          Number(
                            item.extra_metadata.duplicate_image_confidence,
                          ) * 100,
                        )}% similarity`
                      : "verified"}
                    ).
                  </span>
                </div>
              </div>
            )}

            {Boolean(item.extra_metadata?.deduplication_review) &&
              typeof item.extra_metadata?.deduplication_note === "string" && (
                <div className="review-note">
                  <AlertCircle size={17} />
                  {String(item.extra_metadata.deduplication_note)}
                </div>
              )}

            {item.raw_text && (
              <details>
                <summary>Source text</summary>
                <pre>{item.raw_text}</pre>
              </details>
            )}

            {item.api_comparison && (
              <div className="detail-api-comparison">
                <div
                  className={`comparison-result ${
                    item.api_comparison.status === "matched"
                      ? "matched"
                      : item.api_comparison.status === "mismatched"
                        ? "needs_review"
                        : "not_matched"
                  }`}
                >
                  <div>
                    <strong>
                      {item.api_comparison.status === "matched"
                        ? "Website API matched"
                        : item.api_comparison.status === "mismatched"
                          ? "Website API mismatch"
                          : "Missing from website API"}
                    </strong>
                    <span>
                      {item.api_comparison.website_artwork_title
                        ? `Website title: ${item.api_comparison.website_artwork_title}`
                        : "No matching record found via website API"}
                      {item.api_comparison.match_score > 0
                        ? ` · ${Math.round(item.api_comparison.match_score * 100)}% match`
                        : ""}
                    </span>
                    {item.api_comparison.mismatched_fields.length > 0 && (
                      <span>
                        Mismatched fields: {item.api_comparison.mismatched_fields.join(", ")}
                      </span>
                    )}
                  </div>
                </div>

                {item.api_comparison.field_comparisons?.length > 0 && (
                  <ComparisonFieldTable
                    fields={item.api_comparison.field_comparisons}
                    hasPdf={true}
                    hasWebsite={item.api_comparison.status !== "missing_from_website"}
                    compact
                  />
                )}
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}