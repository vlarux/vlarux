import { Command } from "./PortalModal";
import React, { useMemo, useRef, useState } from "react";
import type { Dict } from "../i18n/en";
import {
  AUDIT_PRESETS,
  parseLocalCheckpointFile,
  runCheckpointAudit,
  type BinaryParseSummary,
  type ContractFinding,
} from "../lib/ckptAudit";

interface CheckpointAuditorProps {
  dict: Dict;
}

function chineseFinding(f: ContractFinding) {
  const label = f.title.split(" · ")[0];
  const labels: Record<string, [string,string]> = {
    json_syntax:[f.id.slice(-1)+" 的 JSON 格式无效","请检查 JSON 语法，输入应为对象。"],
    invalid_count:[label+" 的步数无效","步数必须是正整数。"],
    horizon:[label+" 的执行步数超过动作块长度","请核对控制端的实际执行记录。"],
    zero_std:[f.title.split(" · ").slice(0,2).join(" · ")+" 标准差接近零","请检查原始数据与归一化配置。"],
    incomplete:[f.id==="single"?"当前只查看一份文件":label+" 的统计量无法配对",f.id==="single"?"加入第二份文件即可比较。":"请核对动作字段、均值和标准差的维度与取值。"],
    cadence:[f.title.replace("Configured steps","配置步数"),"请在客户端日志中确认实际执行步数。"],
    mode:["归一化方式不同","请检查运行时加载的归一化配置。"],
    mean:[f.title,"均值变化最大的维度，按基线标准差折算。"],
    scale:[f.title,"两份输入中标准差比值最大的维度。"],
  };
  const [title,detail]=labels[f.rule] ?? [f.title,f.detail];
  return {...f,title,detail};
}

export const CheckpointAuditor: React.FC<CheckpointAuditorProps> = ({ dict }) => {
  const [presetId, setPresetId] = useState(AUDIT_PRESETS[0].id);
  const [runA, setRunA] = useState(AUDIT_PRESETS[0].runAJson);
  const [runB, setRunB] = useState(AUDIT_PRESETS[0].runBJson ?? "");
  const [compareMode, setCompareMode] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [binaryMeta, setBinaryMeta] = useState<BinaryParseSummary | null>(null);
  const [parseErr, setParseErr] = useState<string | null>(null);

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
    () => {
      const result=runCheckpointAudit(runA,compareMode ? runB : undefined);
      return dict.locale==="zh"?result.map(chineseFinding):result;
    },
    [runA,runB,compareMode,dict.locale],
  );

  const cliCmd = AUDIT_PRESETS[0].cliCommand;


  return (
    <div className="vx-auditor">
      {/* Preset Bar + Mode Toggle */}
      <div className="vx-auditor-bar">
        <div className="vx-preset-group" role="group" aria-label={dict.locale==="zh"?"合成参数示例":"Checkpoint audit presets"}>
          {AUDIT_PRESETS.map((p,i) => (
            <button
              key={p.id}
              type="button"
              aria-pressed={presetId === p.id}
              className={presetId === p.id ? "vx-preset active" : "vx-preset"}
              onClick={() => selectPreset(p.id)}
            >
              {dict.locale==="zh"?["均值偏移","50 步动作","零方差"][i]:p.label}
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
            hidden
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
            hidden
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

      {parseErr && <div className="vx-parse-err" role="alert">{parseErr}</div>}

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
            <span className="vx-cli-label">{dict.home.auditorCliLabel}</span>
            <Command code={cliCmd} label={dict.modal.copyLabel} done={dict.modal.copiedLabel} fail={dict.modal.failedLabel}/>
          </div>

          {findings.length === 0 ? (
            <div className="vx-finding vx-sev-pass">
              <h3>{dict.home.auditorEmptyOk}</h3>
            </div>
          ) : (
            findings.map((f) => (
              <article
                key={f.id}
                className={`vx-finding vx-sev-${f.severity.toLowerCase()}`}
              >
                <div className="vx-finding-head">
                  <span className="vx-sev-badge">{dict.locale==="zh"?{CRITICAL:"严重",WARNING:"警告",INFO:"提示"}[f.severity]:f.severity}</span>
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
