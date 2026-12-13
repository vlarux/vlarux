import React, { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

interface ModalProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}

export const PortalModal: React.FC<ModalProps> = ({ open, title, onClose, children }) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const prevActive = document.activeElement as HTMLElement | null;
    const dlg = dialogRef.current;
    // Move focus into dialog strictly on open transitions (never on parent re-renders!)
    if (dlg) {
      const firstFocusable = dlg.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      (firstFocusable ?? dlg).focus();
    }

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopImmediatePropagation();
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key === "Tab" && dlg) {
        const focusables = Array.from(dlg.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
        if (focusables.length === 0) {
          e.preventDefault();
          dlg.focus();
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey) {
          if (document.activeElement === first || !dlg.contains(document.activeElement)) {
            e.preventDefault();
            last.focus();
          }
        } else if (document.activeElement === last || !dlg.contains(document.activeElement)) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      if (prevActive && typeof prevActive.focus === "function") {
        prevActive.focus();
      }
    };
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div className="portal-backdrop" onClick={onClose}>
      <div
        ref={dialogRef}
        className="portal-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="portal-header">
          <span>{title}</span>
          <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Close modal">
            <X size={14} />
          </button>
        </div>
        <div className="portal-body">{children}</div>
      </div>
    </div>,
    document.body,
  );
};

interface PopoverProps {
  open: boolean;
  anchorRect: DOMRect | null;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}

export const PortalPopover: React.FC<PopoverProps> = ({
  open,
  anchorRect,
  title,
  onClose,
  children,
}) => {
  const popRef = useRef<HTMLDivElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopImmediatePropagation();
        e.stopPropagation();
        onCloseRef.current();
      }
    };
    const onResize = () => onCloseRef.current();
    const onScroll = (e: Event) => {
      // Ignore scrolling inside the popover body itself
      if (popRef.current && e.target instanceof Node && popRef.current.contains(e.target)) {
        return;
      }
      onCloseRef.current();
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("resize", onResize);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open]);

  if (!open || !anchorRect) return null;

  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const popW = Math.min(440, vw * 0.92);
  // Viewport-clamped left prevents mobile left-edge clipping (was -207px on 390px screens!)
  const left = Math.max(8, Math.min(anchorRect.right - popW, vw - popW - 8));

  const spaceBelow = vh - anchorRect.bottom - 14;
  const spaceAbove = anchorRect.top - 14;
  const flipAbove = spaceBelow < 240 && spaceAbove > spaceBelow;
  const maxHeight = Math.max(160, Math.min(vh * 0.7, flipAbove ? spaceAbove : spaceBelow));

  const posStyle: React.CSSProperties = flipAbove
    ? {
        left: `${left}px`,
        bottom: `${Math.max(8, vh - anchorRect.top + 6)}px`,
        width: `${popW}px`,
        maxHeight: `${maxHeight}px`,
      }
    : {
        left: `${left}px`,
        top: `${Math.max(8, anchorRect.bottom + 6)}px`,
        width: `${popW}px`,
        maxHeight: `${maxHeight}px`,
      };

  return createPortal(
    <>
      <div
        style={{ position: "fixed", inset: 0, zIndex: 9998 }}
        onClick={onClose}
      />
      <div
        ref={popRef}
        className="portal-popover"
        style={posStyle}
        role="dialog"
        aria-label={title}
      >
        <div className="portal-header">
          <span>{title}</span>
          <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Close popover">
            <X size={14} />
          </button>
        </div>
        <div className="portal-body">{children}</div>
      </div>
    </>,
    document.body,
  );
};
