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
    label: "SO100-Clean vs Regressed",
    cliCommand: "vlarux ckpt-diff ./so100_clean ./so100_regressed",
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
    label: "lerobot/smolvla_libero",
    cliCommand: "vlarux ckpt-diff lerobot/smolvla_libero",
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
    label: "jibaejeong/rby1-smolvla-50k",
    cliCommand: "vlarux ckpt-diff jibaejeong/rby1-smolvla-50k",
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
  const normStats: Record<string, NormVector> = {};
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
    if (byteSpan <= 0 || byteSpan > MAX_SINGLE_STAT_TENSOR_BYTES || dataBase + end > file.size) continue;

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

function inspectSingle(c: CheckpointContract, label: string, out: ContractFinding[]): void {
  if (typeof c.chunk_size === "number" && typeof c.n_action_steps === "number") {
    if (c.chunk_size > 1 && c.n_action_steps >= c.chunk_size) {
      out.push({
        id: `open-loop-${label}`,
        rule: "open_loop_chunk",
        severity: "WARNING",
        title: `${label}: n_action_steps == chunk_size (${c.n_action_steps}/${c.chunk_size})`,
        detail:
          "Executing the entire predicted action horizon open-loop without replanning produces documented -20pp to -55pp physical success drops.",
      });
    }
  }

  if (c.norm_stats) {
    for (const [group, vec] of Object.entries(c.norm_stats)) {
      if (!Array.isArray(vec.std)) continue;
      const zeroDims: number[] = [];
      vec.std.forEach((v, idx) => {
        if (typeof v === "number" && Math.abs(v) <= 1e-8) zeroDims.push(idx);
      });
      if (zeroDims.length > 0) {
        out.push({
          id: `zero-std-${label}-${group}`,
          rule: "zero_std",
          severity: "CRITICAL",
          title: `${label}: zero std in ${group} dim [${zeroDims.join(", ")}]`,
          detail:
            "Constant-joint zero standard deviation divides by zero during MEAN_STD normalization and produces silent NaN or clipped actuator commands.",
        });
      }
    }
  }
}

export function runCheckpointAudit(runARaw: string, runBRaw?: string): ContractFinding[] {
  const findings: ContractFinding[] = [];
  const parsedA = safeParseContract(runARaw, "Run A");
  if (parsedA.err) return [parsedA.err];
  const a = parsedA.data!;
  inspectSingle(a, "Run A", findings);

  if (runBRaw && runBRaw.trim().length > 0) {
    const parsedB = safeParseContract(runBRaw, "Run B");
    if (parsedB.err) {
      findings.push(parsedB.err);
      return findings;
    }
    const b = parsedB.data!;
    inspectSingle(b, "Run B", findings);

    if (
      typeof a.n_action_steps === "number" &&
      typeof b.n_action_steps === "number" &&
      a.n_action_steps !== b.n_action_steps
    ) {
      findings.push({
        id: "cadence-mismatch",
        rule: "n_action_steps_mismatch",
        severity: "WARNING",
        title: `Replanning cadence changed (Run A=${a.n_action_steps} vs Run B=${b.n_action_steps})`,
        detail:
          "Action chunk boundaries fire at different physical control frequencies across baseline and candidate runs.",
      });
    }

    const modeA = readNormMode(a);
    const modeB = readNormMode(b);
    if (modeA && modeB && modeA !== modeB) {
      findings.push({
        id: "norm-mode-mismatch",
        rule: "norm_mode_mismatch",
        severity: "CRITICAL",
        title: `Normalization mode mismatch (${modeA} vs ${modeB})`,
        detail:
          "Switching between MEAN_STD and MIN_MAX/QUANTILE without matching deployment preprocessors breaks physical joint scaling.",
      });
    }

    if (a.norm_stats && b.norm_stats) {
      for (const [group, vecA] of Object.entries(a.norm_stats)) {
        const vecB = b.norm_stats[group];
        if (!vecB || !Array.isArray(vecA.mean) || !Array.isArray(vecB.mean)) continue;
        const stdA = Array.isArray(vecA.std) ? vecA.std : [];
        const dims = Math.min(vecA.mean.length, vecB.mean.length);
        for (let i = 0; i < dims; i++) {
          const denom = Math.max(Math.abs(stdA[i] ?? 1), 1e-6);
          const z = Math.abs(vecB.mean[i] - vecA.mean[i]) / denom;
          if (z >= 0.35) {
            findings.push({
              id: `mean-drift-${group}-${i}`,
              rule: "norm_mean_drift",
              severity: z >= 0.75 ? "CRITICAL" : "WARNING",
              title: `norm_stats ${group} mean drift at dim ${i} (${z.toFixed(2)}σ)`,
              detail: `Candidate mean[${i}]=${vecB.mean[i].toFixed(3)} shifted ${z.toFixed(2)}σ relative to baseline ${vecA.mean[i].toFixed(3)} (std=${denom.toFixed(3)}).`,
            });
          }
        }
      }
    }
  }

  const rank: Record<AuditSeverity, number> = { CRITICAL: 0, WARNING: 1, INFO: 2 };
  findings.sort((x, y) => rank[x.severity] - rank[y.severity]);
  return findings;
}
