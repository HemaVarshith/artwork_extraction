import { useEffect, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";

/**
 * Icon button that copies an artwork title to the clipboard and briefly shows a checkmark.
 */
export default function CopyTitleButton({
  title,
}: {
  title: string | null | undefined;
}) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);
  const cleanTitle = title?.trim() || "";

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  if (!cleanTitle) return null;

  const handleCopy = async (e: React.MouseEvent<HTMLButtonElement>) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(cleanTitle);
      setCopied(true);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Ignore clipboard failures in restricted browser contexts.
    }
  };

  return (
    <button
      type="button"
      className="copy-title-btn"
      title="Copy artwork title"
      aria-label="Copy artwork title"
      onClick={handleCopy}
    >
      {copied ? <Check size={15} /> : <Copy size={15} />}
    </button>
  );
}
