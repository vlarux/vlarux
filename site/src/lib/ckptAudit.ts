export type AuditSeverity = "CRITICAL" | "WARNING" | "INFO";

export interface ContractFinding {
  id: string;
  rule: string;
  severity: AuditSeverity;
  title: string;
  detail: string;
}

export interface NormVector {
  mean?: number[];
  std?: number[];
  min?: number[];
  max?: number[];
}

export interface CheckpointContract {
  policy_type?: string;
  chunk_size?: number;
  n_action_steps?: number;
  norm_mode?: string;
  normalization_mapping?: Record<string, string>;
  norm_stats?: Record<string, NormVector>;
  source_file?: string;
  tensor_count?: number;
  header_bytes?: number;
}

export interface AuditPreset {
  id: string;
  label: string;
  cliCommand: string;
  runAJson: string;
  runBJson?: string;
}

export interface BinaryParseSummary {
  fileName: string;
  fileBytes: number;
  headerBytes: number;
  tensorCount: number;
  statTensorsExtracted: number;
  jsonText: string;
}

const MAX_HEADER_BYTES = 16 * 1024 * 1024;
const MAX_SINGLE_STAT_TENSOR_BYTES = 64 * 1024;

export const AUDIT_PRESETS: AuditPreset[] = [
  {
    id: "so100-regression",
    label: "Synthetic · mean shift",
    cliCommand: "vlarux ckpt-diff ./baseline ./candidate",
    runAJson: JSON.stringify(
      {
        policy_type: "act",
        chunk_size: 16,
        n_action_steps: 8,
        norm_mode: "MEAN_STD",
        norm_stats: {
          action: {
            mean: [0.012, -0.42, 0.81, 0.14, -0.05, 0.62],
            std: [0.21, 0.18, 0.14, 0.12, 0.09, 0.15],
          },
        },
      },
      null,
      2,
    ),
    runBJson: JSON.stringify(
      {
        policy_type: "act",
        chunk_size: 16,
        n_action_steps: 16,
        norm_mode: "MEAN_STD",
        norm_stats: {
          action: {
            mean: [0.015, -0.41, 1.364, 0.15, -0.04, 0.61],
            std: [0.21, 0.18, 0.14, 0.12, 0.09, 0.15],
          },
        },
      },
      null,
      2,
    ),
  },
  {
    id: "smolvla-libero",
    label: "Synthetic · 50 steps",
    cliCommand: "vlarux ckpt-diff ./baseline ./candidate",
    runAJson: JSON.stringify(
      {
        policy_type: "smolvla",
        chunk_size: 50,
        n_action_steps: 50,
        norm_mode: "MEAN_STD",
        norm_stats: {
          action: {
            mean: [0.004, -0.11, 0.24, 0.02, -0.01, 0.08, 0.49],
            std: [0.19, 0.22, 0.21, 0.11, 0.09, 0.14, 0.48],
          },
        },
      },
      null,
      2,
    ),
  },
  {
    id: "rby1-smolvla",
    label: "Synthetic · zero variance",
    cliCommand: "vlarux ckpt-diff ./baseline ./candidate",
    runAJson: JSON.stringify(
      {
        policy_type: "smolvla",
        chunk_size: 50,
        n_action_steps: 50,
        norm_mode: "MEAN_STD",
        norm_stats: {
          action: {
            mean: [0.0, 0.12, -0.35, 0.44, 0.0, 0.19, 0.0],
            std: [0.18, 0.21, 0.16, 0.25, 0.0, 0.14, 0.0],
          },
        },
      },
      null,
      2,
    ),
  },
];

function decodeFloat16(bits: number): number {
  const sign = (bits & 0x8000) !== 0 ? -1 : 1;
  const exp = (bits >> 10) & 0x1f;
  const frac = bits & 0x03ff;
  if (exp === 0) return sign * Math.pow(2, -14) * (frac / 1024);
  if (exp === 0x1f) return frac === 0 ? sign * Infinity : NaN;
  return sign * Math.pow(2, exp - 15) * (1 + frac / 1024);
}

function decodeBFloat16(bits: number): number {
  const buf = new ArrayBuffer(4);
  const view = new DataView(buf);
  view.setUint32(0, bits << 16, true);
  return view.getFloat32(0, true);
}

function decodeTensorValues(dtype: string, bytes: ArrayBuffer): number[] {
  const view = new DataView(bytes);
  const out: number[] = [];
  if (dtype === "F32") {
    for (let i = 0; i + 4 <= view.byteLength; i += 4) out.push(Number(view.getFloat32(i, true).toFixed(5)));
  } else if (dtype === "F64") {
    for (let i = 0; i + 8 <= view.byteLength; i += 8) out.push(Number(view.getFloat64(i, true).toFixed(5)));
  } else if (dtype === "BF16") {
    for (let i = 0; i + 2 <= view.byteLength; i += 2) out.push(Number(decodeBFloat16(view.getUint16(i, true)).toFixed(5)));
  } else if (dtype === "F16") {
    for (let i = 0; i + 2 <= view.byteLength; i += 2) out.push(Number(decodeFloat16(view.getUint16(i, true)).toFixed(5)));
  }
  return out;
}

interface SafetensorEntry {
  dtype: string;
  shape: number[];
  data_offsets: [number, number];
}

function isStatTensorKey(key: string): { group: string; field: "mean" | "std" | "min" | "max" } | null {
  const lower = key.toLowerCase();
  let field: "mean" | "std" | "min" | "max" | null = null;
  if (lower.endsWith(".mean") || lower.endsWith("_mean") || lower === "mean") field = "mean";
  else if (lower.endsWith(".std") || lower.endsWith("_std") || lower === "std") field = "std";
  else if (lower.endsWith(".min") || lower.endsWith("_min") || lower === "min") field = "min";
  else if (lower.endsWith(".max") || lower.endsWith("_max") || lower === "max") field = "max";
  if (!field) return null;

  if (lower.includes("action")) return { group: "action", field };
  if (lower.includes("state")) return { group: "observation.state", field };
  if (lower.includes("norm") || lower.includes("stat")) return { group: key.replace(/[._](mean|std|min|max)$/i, "") || "stats", field };
  return null;
}

/**
 * Byte-range safetensors inspector running 100% inside browser RAM.
 * Reads only the 8-byte header size, JSON header metadata, and small norm_stats slices
 * so multi-GB checkpoints never exhaust browser memory or upload a single byte.
 */
export async function parseLocalCheckpointFile(file: File): Promise<BinaryParseSummary> {
  if (file.name.toLowerCase().endsWith(".json")) {
    if (file.size > MAX_HEADER_BYTES) throw new Error("JSON exceeds 16 MiB.");
    const text = await file.text();
    const parsed = JSON.parse(text) as Record<string, unknown>;
    return {
      fileName: file.name,
      fileBytes: file.size,
      headerBytes: file.size,
      tensorCount: 0,
      statTensorsExtracted: 0,
      jsonText: JSON.stringify(parsed, null, 2),
    };
  }

  if (file.size < 16) {
    throw new Error("File is too small to be a valid .safetensors header.");
  }

  const lenBuf = await file.slice(0, 8).arrayBuffer();
  const lenView = new DataView(lenBuf);
  const lo = lenView.getUint32(0, true);
  const hi = lenView.getUint32(4, true);
  const headerLen = hi * 4294967296 + lo;
  if (!Number.isSafeInteger(headerLen) || headerLen <= 0 || headerLen > MAX_HEADER_BYTES || 8 + headerLen > file.size) {
    throw new Error(`Invalid safetensors header length (${headerLen} bytes).`);
  }

  const headerBuf = await file.slice(8, 8 + headerLen).arrayBuffer();
  const headerText = new TextDecoder("utf-8").decode(headerBuf);
  const headerObj = JSON.parse(headerText) as Record<string, unknown>;

  const dataBase = 8 + headerLen;
  const normStats: Record<string, NormVector> = Object.create(null);
  let tensorCount = 0;
  let statTensorsExtracted = 0;

  for (const [k, rawVal] of Object.entries(headerObj)) {
    if (k === "__metadata__" || !rawVal || typeof rawVal !== "object") continue;
    tensorCount += 1;
    const entry = rawVal as Partial<SafetensorEntry>;
    if (!entry.dtype || !Array.isArray(entry.data_offsets) || entry.data_offsets.length !== 2) continue;

    const match = isStatTensorKey(k);
    if (!match) continue;

    const [start, end] = entry.data_offsets;
    const byteSpan = end - start;
    if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || byteSpan <= 0 || byteSpan > MAX_SINGLE_STAT_TENSOR_BYTES || dataBase + end > file.size)
      throw new Error("Invalid or oversized statistics tensor.");

    const sliceBuf = await file.slice(dataBase + start, dataBase + end).arrayBuffer();
    const values = decodeTensorValues(entry.dtype, sliceBuf);
    if (values.length === 0) continue;

    if (!normStats[match.group]) normStats[match.group] = {};
    normStats[match.group][match.field] = values;
    statTensorsExtracted += 1;
  }

  const meta =
    headerObj.__metadata__ && typeof headerObj.__metadata__ === "object"
      ? (headerObj.__metadata__ as Record<string, string>)
      : {};

  const contract: CheckpointContract = {
    source_file: file.name,
    policy_type: meta.policy_type ?? "safetensors-binary",
    norm_mode: Object.keys(normStats).length > 0 ? "MEAN_STD" : "UNSPECIFIED",
    tensor_count: tensorCount,
    header_bytes: headerLen,
    norm_stats: normStats,
  };

  return {
    fileName: file.name,
    fileBytes: file.size,
    headerBytes: headerLen,
    tensorCount,
    statTensorsExtracted,
    jsonText: JSON.stringify(contract, null, 2),
  };
}

function readNormMode(c: CheckpointContract): string | undefined {
  if (c.norm_mode) return c.norm_mode;
  if (c.normalization_mapping?.ACTION) return c.normalization_mapping.ACTION;
  return undefined;
}

function safeParseContract(raw: string, label: string): { data: CheckpointContract | null; err?: ContractFinding } {
  try {
    const obj = JSON.parse(raw) as unknown;
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
      return {
        data: null,
        err: {
          id: `parse-${label}`,
          rule: "json_syntax",
          severity: "CRITICAL",
          title: `${label}: expected a JSON object`,
          detail: "Provide a valid HuggingFace config.json object or drop a local .safetensors file.",
        },
      };
    }
    return { data: obj as CheckpointContract };
  } catch (e) {
    return {
      data: null,
      err: {
        id: `parse-${label}`,
        rule: "json_syntax",
        severity: "CRITICAL",
        title: `${label}: JSON syntax error`,
        detail: e instanceof Error ? e.message : "Could not parse contract JSON.",
      },
    };
  }
}

function validate(c: CheckpointContract, label: string, out: ContractFinding[]) {
  const valid = new Map<string,{mean:number[];std:number[]}>();
  const note = (rule:string, title:string, critical=false) => out.push({
    id: `${label}-${out.length}`, rule, severity: critical ? "CRITICAL" : "INFO",
    title: `${label} · ${title}`, detail: "Check the input schema and the original normalizer before interpreting this result."
  });
  for (const count of [c.chunk_size, c.n_action_steps]) {
    if (count !== undefined && (!Number.isSafeInteger(count) || count <= 0)) note("invalid_count","Expected a positive integer step count",true);
  }
  if (c.chunk_size && c.n_action_steps && c.n_action_steps > c.chunk_size) {
    out.push({id:label+"-horizon",rule:"horizon",severity:"WARNING",title:label+" · Configured steps exceed chunk length",detail:"Check runtime execution records."});
  }
  const stats = c.norm_stats;
  if (stats && typeof stats === "object" && !Array.isArray(stats)) {
    for (const [key,v] of Object.entries(stats)) {
      const group = key === "actions" ? "action" : key === "observation.state" ? "state" : key;
      if (!Array.isArray(v?.std) || !Array.isArray(v?.mean) || !v.mean.length || v.mean.length !== v.std.length ||
          !v.mean.every(Number.isFinite) || !v.std.every(x=>Number.isFinite(x) && x>=0) || valid.has(group)) {
        note("incomplete",group+" · missing, ambiguous or invalid mean/std vectors",true);
        continue;
      }
      if (v.std.some(x=>x<1e-7)) note("zero_std",group+" · near-zero standard deviation",true);
      valid.set(group,{mean:v.mean,std:v.std});
    }
  }
  if (![...valid.keys()].some(k=>k.toLowerCase().includes("action"))) note("incomplete","No comparable action statistics");
  return valid;
}

export function runCheckpointAudit(runARaw: string, runBRaw?: string): ContractFinding[] {
  const findings: ContractFinding[] = [];
  const left = safeParseContract(runARaw,"A");
  if (!left.data) return [left.err!];
  const a = left.data;
  const va = validate(a,"A",findings);
  if (runBRaw === undefined) {
    return [...findings,{id:"single",rule:"incomplete",severity:"INFO",title:"Single file", detail:"Add a candidate to compare changes."}];
  }
  const right = safeParseContract(runBRaw,"B");
  if (!right.data) return [...findings,right.err!];
  const b = right.data;
  const vb = validate(b,"B",findings);
  if (a.n_action_steps && b.n_action_steps && a.n_action_steps!==b.n_action_steps)
    findings.push({id:"steps",rule:"cadence",severity:"WARNING",title:`Configured steps · ${a.n_action_steps} → ${b.n_action_steps}`,detail:"Confirm actual execution in the client log."});
  if (readNormMode(a) && readNormMode(b) && readNormMode(a)!==readNormMode(b))
    findings.push({id:"mode",rule:"mode",severity:"CRITICAL",title:"Normalization modes differ",detail:"Check which normalizer the runtime loads."});
  for (const key of new Set([...va.keys(), ...vb.keys()])) {
    const x=va.get(key), y=vb.get(key);
    if (!x || !y || x.mean.length!==y.mean.length) {
      findings.push({id:key+"-missing",rule:"incomplete",severity:"INFO",title:key+" · incompatible vectors",detail:"Compare matching features and dimensions."});
      continue;
    }
    let z=0, ratio=1, zi=0, ri=0;
    for (let i=0;i<x.mean.length;i++) {
      const change=Math.abs(x.mean[i]-y.mean[i])/Math.max(x.std[i],1e-3);
      const scale=Math.max(x.std[i],1e-6)/Math.max(y.std[i],1e-6);
      if (change>z) {z=change;zi=i;}
      if (Math.max(scale,1/scale)>ratio) {ratio=Math.max(scale,1/scale);ri=i;}
    }
    if (z>=0.35) findings.push({id:key+"-mean",rule:"mean",severity:z>=0.75?"CRITICAL":"WARNING",title:`${key}[${zi}] · ${z.toFixed(2)}σ`,detail:"Largest mean shift relative to baseline standard deviation."});
    if (ratio>=1.25) findings.push({id:key+"-std",rule:"scale",severity:ratio>=1.5?"CRITICAL":"WARNING",title:`${key}[${ri}] · ${ratio.toFixed(2)}×`,detail:"Largest standard deviation ratio between the two inputs."});
  }
  const rank: Record<AuditSeverity, number> = { CRITICAL: 0, WARNING: 1, INFO: 2 };
  findings.sort((x, y) => rank[x.severity] - rank[y.severity]);
  return findings;
}
