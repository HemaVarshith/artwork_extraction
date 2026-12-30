import {
  AlertTriangle,
  CheckCircle2,
  MinusCircle,
  XCircle,
} from "lucide-react";

import type { WebsiteFieldComparison, WebsiteFieldStatus } from "../types";

const fieldStatusMeta: Record<
  WebsiteFieldStatus,
  { label: string; Icon: typeof CheckCircle2 }
> = {
  matched: { label: "Matched", Icon: CheckCircle2 },
  possible_match: { label: "Possible match", Icon: AlertTriangle },
  different: { label: "Different", Icon: XCircle },
  unavailable: { label: "Unavailable", Icon: MinusCircle },
};

function renderFieldValue(
  value: string | null | undefined,
  missingSideLabel: string,
) {
  const trimmed = value?.trim();
  if (!trimmed) {
    return <span className="cmp-empty-val">{missingSideLabel}</span>;
  }
  return <span className="cmp-val-text">{trimmed}</span>;
}

export default function ComparisonFieldTable({
  fields,
  hasPdf = true,
  hasWebsite = true,
  compact = false,
}: {
  fields: WebsiteFieldComparison[];
  hasPdf?: boolean;
  hasWebsite?: boolean;
  compact?: boolean;
}) {
  if (!fields.length) return null;

  return (
    <div className={`cmp-table-wrap ${compact ? "compact" : ""}`}>
      <div className="cmp-table-head" role="row">
        <span>Field</span>
        <span>PDF Catalogue</span>
        <span>Website API</span>
        <span className="cmp-head-status">Status</span>
      </div>

      <div className="cmp-table-body">
        {fields.map((field) => {
          const meta =
            fieldStatusMeta[field.status] || fieldStatusMeta.unavailable;
          const StatusIcon = meta.Icon;

          return (
            <div
              className={`cmp-table-row ${field.status}`}
              key={field.field}
              role="row"
            >
              <div className="cmp-cell cmp-cell-label" data-label="Field">
                <span className="cmp-field-dot" aria-hidden="true" />
                <span>{field.label}</span>
              </div>

              <div
                className="cmp-cell cmp-cell-value"
                data-label="PDF Catalogue"
              >
                {renderFieldValue(
                  field.pdf_value,
                  hasPdf ? "Not provided" : "Not in PDF",
                )}
              </div>

              <div
                className="cmp-cell cmp-cell-value"
                data-label="Website API"
              >
                {renderFieldValue(
                  field.website_value,
                  hasWebsite ? "Not provided" : "Not on website",
                )}
              </div>

              <div className="cmp-cell cmp-cell-status" data-label="Status">
                <span className={`cmp-field-badge ${field.status}`}>
                  <StatusIcon size={13} />
                  <span>{meta.label}</span>
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
