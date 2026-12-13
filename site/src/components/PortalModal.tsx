import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { Dict } from "../i18n/en";

interface PortalModalProps {
  open: boolean;
  onClose: () => void;
  copy: Dict["modal"];
}

export const PortalModal: React.FC<PortalModalProps> = ({ open, onClose, copy }) => {
  const [mounted, setMounted] = useState(false);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !mounted || typeof document === "undefined") {
    return null;
  }

  const handleCopy = async (code: string, idx: number) => {
    try {
      await navigator.clipboard.writeText(code);
      setCopiedIdx(idx);
      window.setTimeout(() => setCopiedIdx(null), 1600);
    } catch {
      setCopiedIdx(idx);
    }
  };

  return createPortal(
    <div
      className="vx-portal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={copy.title}
      onClick={onClose}
    >
      <div className="vx-portal-dialog" onClick={(e) => e.stopPropagation()}>
        <div className="vx-portal-head">
          <div>
            <h3>{copy.title}</h3>
            <p>{copy.subtitle}</p>
          </div>
          <button
            type="button"
            className="vx-portal-close"
            onClick={onClose}
            aria-label={copy.closeLabel}
          >
            ×
          </button>
        </div>

        <div className="vx-cmd-list">
          {copy.commands.map((item, idx) => (
            <div key={item.label} className="vx-cmd-row">
              <div className="vx-cmd-meta">
                <span className="vx-cmd-label">{item.label}</span>
                <code className="vx-cmd-code">{item.code}</code>
              </div>
              <button
                type="button"
                className="vx-btn-outline vx-btn-sm"
                onClick={() => handleCopy(item.code, idx)}
              >
                {copiedIdx === idx ? copy.copiedLabel : copy.copyLabel}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  );
};
