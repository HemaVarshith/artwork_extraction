import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  LoaderCircle,
  LogOut,
  Mail,
  Search,
} from "lucide-react";

import {
  api,
  connectGmail,
  disconnectGmail,
  getGmailStatus,
  importGmailPdf,
  searchGmailEmails,
} from "../services/api";
import type {
  Extraction,
  GmailAttachment,
  GmailMessage,
  GmailSearchResponse,
  GmailStatus,
} from "../types";

function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function GmailPanel({
  onComplete,
}: {
  onComplete: (x: Extraction) => void;
}) {
  const [status, setStatus] = useState<GmailStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);

  const [subject, setSubject] = useState("");
  const [hasPdfOnly, setHasPdfOnly] = useState(true);
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] = useState<GmailSearchResponse | null>(
    null,
  );

  const [importingKey, setImportingKey] = useState("");
  const [step, setStep] = useState("");
  const [error, setError] = useState("");

  async function refreshStatus() {
    setLoadingStatus(true);
    try {
      const data = await getGmailStatus();
      setStatus(data);
      if (data.error && !data.connected) {
        setError(data.error);
      }
    } catch (e: any) {
      setError(
        e?.response?.data?.detail ||
          e.message ||
          "Could not check Gmail status.",
      );
    } finally {
      setLoadingStatus(false);
    }
  }

  useEffect(() => {
    refreshStatus();
  }, []);

  async function handleConnect() {
    setConnecting(true);
    setError("");
    setStep("Opening Google sign-in in your browser...");
    try {
      const data = await connectGmail();
      setStatus(data);
      if (!data.connected && data.error) {
        setError(data.error);
      }
    } catch (e: any) {
      setError(
        e?.response?.data?.detail ||
          e.message ||
          "Gmail authorization failed.",
      );
    } finally {
      setConnecting(false);
      setStep("");
    }
  }

  async function handleDisconnect() {
    setDisconnecting(true);
    setError("");
    try {
      await disconnectGmail();
      setSearchResult(null);
      await refreshStatus();
    } catch (e: any) {
      setError(
        e?.response?.data?.detail ||
          e.message ||
          "Could not disconnect Gmail.",
      );
    } finally {
      setDisconnecting(false);
    }
  }

  async function handleSearch() {
    const trimmed = subject.trim();
    if (!trimmed) {
      setError("Please enter an email subject to search.");
      return;
    }
    setSearching(true);
    setError("");
    setSearchResult(null);
    setStep("Searching Gmail...");
    try {
      const data = await searchGmailEmails({
        subject: trimmed,
        has_pdf_only: hasPdfOnly,
      });
      setSearchResult(data);
    } catch (e: any) {
      setError(
        e?.response?.data?.detail || e.message || "Gmail search failed.",
      );
    } finally {
      setSearching(false);
      setStep("");
    }
  }

  async function handleImport(
    message: GmailMessage,
    attachment: GmailAttachment,
  ) {
    const key = `${message.message_id}:${attachment.attachment_id}`;
    setImportingKey(key);
    setError("");
    setStep(`Downloading ${attachment.filename} from Gmail...`);

    try {
      const imported = await importGmailPdf({
        message_id: message.message_id,
        attachment_id: attachment.attachment_id,
        filename: attachment.filename,
      });

      setStep(
        `Analyzing ${imported.page_count} pages and extracting artwork data`,
      );
      const result = (
        await api.post(`/extract/${imported.pdf_id}`)
      ).data as Extraction;

      onComplete(result);
    } catch (e: any) {
      setError(
        e?.response?.data?.detail ||
          e.message ||
          "Could not import and extract the PDF attachment.",
      );
    } finally {
      setImportingKey("");
      setStep("");
    }
  }

  const busy = connecting || disconnecting || searching || Boolean(importingKey);

  return (
    <div className="gmail-panel">
      {/* CONNECTION STATUS */}
      <div className="gmail-status-bar">
        {loadingStatus ? (
          <div className="gmail-status-info">
            <LoaderCircle size={16} className="spin" />
            <span>Checking Gmail connection...</span>
          </div>
        ) : status?.connected ? (
          <>
            <div className="gmail-status-info connected">
              <CheckCircle2 size={16} />
              <span>
                Connected as <strong>{status.email_address || "Gmail"}</strong>
                <small className="gmail-scope-tag">Read-only</small>
              </span>
            </div>
            <button
              type="button"
              className="secondary gmail-mini-btn"
              disabled={busy}
              onClick={handleDisconnect}
            >
              <LogOut size={14} />
              Disconnect
            </button>
          </>
        ) : status?.credentials_configured ? (
          <>
            <div className="gmail-status-info">
              <Mail size={16} />
              <span>Gmail credentials found — click to authorize</span>
            </div>
            <button
              type="button"
              className="primary gmail-mini-btn"
              disabled={busy}
              onClick={handleConnect}
            >
              {connecting ? (
                <>
                  <LoaderCircle size={14} className="spin" />
                  Connecting...
                </>
              ) : (
                <>
                  <Mail size={14} />
                  Connect Gmail
                </>
              )}
            </button>
          </>
        ) : (
          <div className="gmail-status-info warning">
            <AlertTriangle size={16} />
            <span>
              <code>backend/credentials.json</code> not found. Add your Google
              Cloud Desktop OAuth JSON first.
            </span>
          </div>
        )}
      </div>

      {/* SEARCH FORM */}
      {status?.connected && (
        <div className="gmail-search-box">
          <div className="gmail-search-row">
            <input
              className="url-input"
              type="text"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !busy) {
                  e.preventDefault();
                  handleSearch();
                }
              }}
              placeholder="Email subject "
            />
            <button
              type="button"
              className="primary gmail-search-btn"
              disabled={!subject.trim() || busy}
              onClick={handleSearch}
            >
              {searching ? (
                <LoaderCircle size={15} className="spin" />
              ) : (
                <Search size={15} />
              )}
              Search
            </button>
          </div>

          <label className="gmail-checkbox">
            <input
              type="checkbox"
              checked={hasPdfOnly}
              onChange={(e) => setHasPdfOnly(e.target.checked)}
            />
            <span>Only show emails with PDF attachments</span>
          </label>
        </div>
      )}

      {error && <div className="error">{error}</div>}

      {step && (
        <div className="progress">
          <LoaderCircle className="spin" />
          <span>{step}</span>
        </div>
      )}

      {/* RESULTS */}
      {searchResult && (
        <div className="gmail-results">
          <div className="gmail-results-meta">
            <span>
              Found <strong>{searchResult.match_count}</strong>{" "}
              {searchResult.match_count === 1 ? "email" : "emails"}
            </span>
            {searchResult.is_duplicate && (
              <span className="gmail-dup-badge">
                <AlertTriangle size={12} />
                Duplicate subject match
              </span>
            )}
          </div>

          {searchResult.messages.length === 0 ? (
            <div className="gmail-empty">
              No matching emails found
              {hasPdfOnly ? " with PDF attachments" : ""}. Try unchecking the
              PDF filter or shortening the subject.
            </div>
          ) : (
            <div className="gmail-message-list">
              {searchResult.messages.map((msg) => (
                <div className="gmail-message-card" key={msg.message_id}>
                  <div className="gmail-message-head">
                    <strong>{msg.subject}</strong>
                    {msg.exact_subject_match && (
                      <span className="status good">Exact match</span>
                    )}
                  </div>
                  <div className="gmail-message-sub">
                    <span>{msg.from || "Unknown sender"}</span>
                    <span>{msg.date}</span>
                  </div>
                  {msg.snippet && (
                    <p className="gmail-snippet">{msg.snippet}</p>
                  )}

                  {msg.attachments.length === 0 ? (
                    <div className="gmail-no-pdf">No PDF attachment</div>
                  ) : (
                    <div className="gmail-attachments">
                      {msg.attachments.map((att) => {
                        const key = `${msg.message_id}:${att.attachment_id}`;
                        const isThisBusy = importingKey === key;
                        return (
                          <div className="gmail-attachment-row" key={key}>
                            <div className="gmail-attachment-info">
                              <FileText size={15} />
                              <span title={att.filename}>{att.filename}</span>
                              {att.size > 0 && (
                                <small>{formatFileSize(att.size)}</small>
                              )}
                            </div>
                            <button
                              type="button"
                              className="primary gmail-mini-btn"
                              disabled={busy}
                              onClick={() => handleImport(msg, att)}
                            >
                              {isThisBusy ? (
                                <>
                                  <LoaderCircle size={13} className="spin" />
                                  Extracting...
                                </>
                              ) : (
                                "Extract PDF"
                              )}
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
