import React, { useMemo, useRef, useState } from "react";
import type { Dict } from "../i18n/en";
import {
  AUDIT_PRESETS,
  parseLocalCheckpointFile,
  runCheckpointAudit,
  type BinaryParseSummary,
} from "../lib/ckptAudit";

interface CheckpointAuditorProps {
  dict: Dict;
}

export const CheckpointAuditor: React.FC<CheckpointAuditorProps> = ({ dict }) => {
  const [presetId, setPresetId] = useState(AUDIT_PRESETS[0].id);
  const [runA, setRunA] = useState(AUDIT_PRESETS[0].runAJson);
  const [runB, setRunB] = useState(AUDIT_PRESETS[0].runBJson ?? "");
  const [compareMode, setCompareMode] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [binaryMeta, setBinaryMeta] = useState<BinaryParseSummary | null>(null);
  const [parseErr, setParseErr] = useState<string | null>(null);
  const [copiedCli, setCopiedCli] = useState(false);

  const fileInputARef = useRef<HTMLInputElement | null>(null);
  const fileInputBRef = useRef<HTMLInputElement | null>(null);

  const loadId = useRef(0);

  const selectPreset = (id: string) => {
    const found = AUDIT_PRESETS.find((p) => p.id === id);
    if (!found) return;
    ++loadId.current;
    setPresetId(id);
    setRunA(found.runAJson);
    setRunB(found.runBJson ?? "");
    setCompareMode(Boolean(found.runBJson));
    setBinaryMeta(null);
    setParseErr(null);
  };

  const ingestFiles = async (files: File[], target: "A" | "B") => {
    if (!files.length) return;
    const id = ++loadId.current;
    setParseErr(null);
    setBinaryMeta(null);
    if (presetId) {
      setPresetId("");
      setRunA("");
      setRunB("");
    }
    if (target==="A") setRunA("");
    if (target==="B" || files.length>1) setRunB("");
    setCompareMode(target==="B" || files.length>1 || (!presetId && !!runB));
    try {
      const [first,second] = await Promise.all(files.slice(0,2).map(parseLocalCheckpointFile));
      if (id !== loadId.current) return;
      setBinaryMeta(second ?? first);
      if (target==="A") setRunA(first.jsonText);
      if (target==="B" || second) setRunB((second ?? first).jsonText);
    } catch (e) {
      if (id === loadId.current) setParseErr(e instanceof Error ? e.message : "Unable to read file.");
    }
  };

  const handleDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    await ingestFiles(Array.from(e.dataTransfer.files),"A");
  };

  const editInput = (target:"A"|"B", value:string) => {
    ++loadId.current;
    setParseErr(null);
    setBinaryMeta(null);
    if (presetId) {
      setPresetId("");
      setRunA("");
      setRunB("");
    }
    if (target==="A") setRunA(value);
    else setRunB(value);
  };

  const findings = useMemo(
    () => runCheckpointAudit(runA, compareMode ? runB : undefined),
    [runA, runB, compareMode],
  );

  const cliCmd = AUDIT_PRESETS[0].cliCommand;

  const copyCli = async () => {
    try {
      await navigator.clipboard.writeText(cliCmd);
      setCopiedCli(true);
      window.setTimeout(() => setCopiedCli(false), 1500);
    } catch {
      setCopiedCli(false);
    }
  };

  return (
    <div className="vx-auditor">
      {/* Preset Bar + Mode Toggle */}
      <div className="vx-auditor-bar">
        <div className="vx-preset-group" role="tablist" aria-label="Checkpoint audit presets">
          {AUDIT_PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              role="tab"
              aria-selected={presetId === p.id}
              className={presetId === p.id ? "vx-preset active" : "vx-preset"}
              onClick={() => selectPreset(p.id)}
            >
              {p.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          className="vx-btn-outline vx-btn-sm"
          onClick={() => setCompareMode((m) => !m)}
        >
          {compareMode ? dict.home.auditorClearB : dict.home.auditorAddB}
        </button>
      </div>

      {/* Zero-Upload Local Binary Dropzone */}
      <div
        className={dragging ? "vx-dropzone dragging" : "vx-dropzone"}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <div>
          <strong>{dict.home.auditorDropTitle}</strong>
          <p>{dict.home.auditorDropHint}</p>
        </div>
        <div className="vx-drop-actions">
          <input
            ref={fileInputARef}
            type="file"
            accept=".safetensors,.json"
            className="vx-sr-only"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void ingestFiles([f], "A");
              e.target.value = "";
            }}
          />
          <input
            ref={fileInputBRef}
            type="file"
            accept=".safetensors,.json"
            className="vx-sr-only"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void ingestFiles([f], "B");
              e.target.value = "";
            }}
          />
          <button type="button" className="vx-btn-outline vx-btn-sm" onClick={() => fileInputARef.current?.click()}>
            {dict.home.auditorPickA}
          </button>
          <button type="button" className="vx-btn-outline vx-btn-sm" onClick={() => fileInputBRef.current?.click()}>
            {dict.home.auditorPickB}
          </button>
        </div>
      </div>

      {binaryMeta && (
        <div className="vx-binary-pill">
          <span>
            {dict.home.auditorParsedPrefix}: <strong>{binaryMeta.fileName}</strong>
          </span>
          <span>
            {(binaryMeta.fileBytes / (1024 * 1024)).toFixed(2)} MB · header {binaryMeta.headerBytes.toLocaleString()} B ·{" "}
            {binaryMeta.tensorCount} tensors · {binaryMeta.statTensorsExtracted} norm_stats
          </span>
        </div>
      )}

      {parseErr && <div className="vx-parse-err">{parseErr}</div>}

      {/* Dual Split Editors + Live Diagnostic Findings */}
      <div className="vx-auditor-grid">
        <div className="vx-editor-col">
          <label className="vx-editor-block">
            <span>{dict.home.auditorRunALabel}</span>
            <textarea
              className="vx-json-input"
              spellCheck={false}
              value={runA}
              onChange={(e) => editInput("A", e.target.value)}
            />
          </label>

          {compareMode && (
            <label className="vx-editor-block">
              <span>{dict.home.auditorRunBLabel}</span>
              <textarea
                className="vx-json-input"
                spellCheck={false}
                value={runB}
                onChange={(e) => editInput("B", e.target.value)}
              />
            </label>
          )}
        </div>

        <div className="vx-findings-col" aria-live="polite">
          <div className="vx-cli-strip">
            <div>
              <span className="vx-cli-label">{dict.home.auditorCliLabel}</span>
              <code>{cliCmd}</code>
            </div>
            <button type="button" className="vx-btn-outline vx-btn-sm" onClick={copyCli}>
              {copiedCli ? dict.nav.copied : dict.nav.copy}
            </button>
          </div>

          {findings.length === 0 ? (
            <div className="vx-finding vx-sev-pass">
              <span className="vx-sev-badge">[PASS]</span>
              <h3>{dict.home.auditorEmptyOk}</h3>
            </div>
          ) : (
            findings.map((f) => (
              <article
                key={f.id}
                className={`vx-finding vx-sev-${f.severity.toLowerCase()}`}
              >
                <div className="vx-finding-head">
                  <span className="vx-sev-badge">[{f.severity}]</span>
                  <span className="vx-rule-tag">{f.rule}</span>
                </div>
                <h3>{f.title}</h3>
                <p>{f.detail}</p>
              </article>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
