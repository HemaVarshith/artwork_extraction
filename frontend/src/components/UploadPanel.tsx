import { useRef, useState } from "react";
import {
  FileUp,
  FileText,
  LoaderCircle,
  ArrowRight,
} from "lucide-react";

import { api } from "../services/api";
import type { Extraction } from "../types";
import GmailPanel from "./GmailPanel";

const MAX_UPLOAD_MB = 300;
const MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024;

export default function UploadPanel({
  onComplete,
}: {
  onComplete: (x: Extraction) => void;
}) {
  const input = useRef<HTMLInputElement>(null);

  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [step, setStep] = useState("");
  const [source, setSource] = useState<"file" | "url" | "gmail">("file");
  const [sourceUrl, setSourceUrl] = useState("");

  async function process() {
    if (source === "file" && !file) return;
    if (source === "url" && !sourceUrl.trim()) {
      setError("Please enter a PDF or webpage URL.");
      return;
    }

    setBusy(true);
    setError("");

    try {
      setStep("Fetching and preparing catalogue");

      let uploaded;
      if (source === "file") {
        const data = new FormData();
        data.append("file", file as File);
        uploaded = (await api.post("/upload", data)).data;
      } else {
        uploaded = (
          await api.post("/upload-url", { url: sourceUrl.trim() })
        ).data;
      }

      setStep(
        `Analyzing ${uploaded.page_count} pages and extracting artwork data`
      );

      const result = (
        await api.post(`/extract/${uploaded.pdf_id}`)
      ).data as Extraction;

      onComplete(result);
    } catch (e: any) {
      setError(
        e?.response?.data?.detail ||
          e.message ||
          "Processing failed."
      );
    } finally {
      setBusy(false);
      setStep("");
    }
  }

  function choose(f?: File) {
    if (!f) return;

    if (
      f.type !== "application/pdf" &&
      !f.name.toLowerCase().endsWith(".pdf")
    ) {
      setError("Please select a PDF file.");
      return;
    }

    if (f.size > MAX_UPLOAD_BYTES) {
      setError(`Maximum upload size is ${MAX_UPLOAD_MB} MB.`);
      return;
    }

    setFile(f);
    setError("");
  }

  return (
    <section className="upload-card">
      <div className="upload-icon">
        <FileUp size={28} />
      </div>

      <h2>Extract artwork catalogue</h2>

      <p className="muted">
        Upload a PDF, enter a link, or import a PDF directly from Gmail
      </p>

      <div className="source-tabs" role="tablist">
        <button
          type="button"
          className={source === "file" ? "active" : ""}
          onClick={() => {
            setSource("file");
            setError("");
          }}
        >
          Upload PDF
        </button>
        <button
          type="button"
          className={source === "url" ? "active" : ""}
          onClick={() => {
            setSource("url");
            setError("");
          }}
        >
          From link
        </button>
        <button
          type="button"
          className={source === "gmail" ? "active" : ""}
          onClick={() => {
            setSource("gmail");
            setError("");
          }}
        >
          From Gmail
        </button>
      </div>

      {source === "gmail" ? (
        <GmailPanel onComplete={onComplete} />
      ) : source === "url" ? (
        <div className="url-input-wrap">
          <input
            className="url-input"
            type="url"
            value={sourceUrl}
            onChange={(e) => setSourceUrl(e.target.value)}
            placeholder="https://example.com/catalogue.pdf or webpage"
          />
          <span>Direct PDF, webpage, or private Artlogic view</span>
        </div>
      ) : (
        <div
          className="dropzone"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            choose(e.dataTransfer.files[0]);
          }}
        >
          <FileText size={30} />

          <strong>
            {file
              ? file.name
              : "Drag and drop your PDF here"}
          </strong>

          <span>
            {file
              ? `${(file.size / 1024 / 1024).toFixed(2)} MB`
              : `PDF files up to ${MAX_UPLOAD_MB} MB`}
          </span>

          <button
            className="secondary"
            type="button"
            onClick={() => input.current?.click()}
          >
            Browse files
          </button>

          <input
            ref={input}
            hidden
            type="file"
            accept="application/pdf,.pdf"
            onChange={(e) => choose(e.target.files?.[0])}
          />
        </div>
      )}

      {source !== "gmail" && (
        <>
          {error && <div className="error">{error}</div>}

          {busy && (
            <div className="progress">
              <LoaderCircle className="spin" />
              <span>{step}</span>
            </div>
          )}

          <button
            className="primary wide"
            disabled={(source === "file" ? !file : !sourceUrl.trim()) || busy}
            onClick={process}
          >
            {busy
              ? "Processing catalogue..."
              : source === "url"
                ? "Analyze link"
                : "Analyze PDF"}

            <ArrowRight size={17} />
          </button>
        </>
      )}
    </section>
  );
}
