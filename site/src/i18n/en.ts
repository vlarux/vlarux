export type DeepString<T> = T extends string
  ? string
  : T extends readonly (infer U)[]
    ? T extends readonly [unknown, ...unknown[]]
      ? { [K in keyof T]: DeepString<T[K]> }
      : readonly DeepString<U>[]
    : T extends object
      ? { [K in keyof T]: DeepString<T[K]> }
      : T;

export const en = {
  "locale": "en",
  "meta": {
    "homeTitle": "VLARUX · Robot test review and retesting",
    "demoTitle": "Robot recordings · VLARUX",
    "standardTitle": "VLARUX · Trace format and input requirements",
    "brandTitle": "Brand assets · VLARUX"
  },
  "home": {
    "auditorKicker": "Files stay in your browser. Presets use synthetic data.",
    "auditorTitle": "Check normalization settings",
    "auditorLead": "Compare action means and scales in two files. The browser reads JSON or a safetensors header up to 16 MiB and selected small tensors. This check cannot verify weights or runtime behavior.",
    "auditorDropTitle": "Drop one or two local files",
    "auditorDropHint": "JSON with norm_stats or .safetensors · 64 KiB per selected tensor",
    "auditorPickA": "Load File for Run A",
    "auditorPickB": "Load File for Run B",
    "auditorRunALabel": "Baseline file A",
    "auditorRunBLabel": "Candidate file B",
    "auditorClearB": "Use A only",
    "auditorAddB": "Compare two files",
    "auditorCliLabel": "Compare two local folders",
    "auditorEmptyOk": "No threshold crossed in the supplied fields. Confirm preprocessing and rollout conditions separately.",
    "auditorParsedPrefix": "Local input"
  },
  "standard": {
    "title": "What can you compare?",
    "lead": "For paired statistics, supply a unique task and seed with a scored outcome on each side. Confirm the same initial conditions and scoring rules. Video alone supports replay.",
    "tiers": [
      {
        "tier": "Evaluation results",
        "formats": "LeRobot · eval_info.json",
        "summary": "Match scored episodes by task and seed. Missing or repeated seeds are excluded."
      },
      {
        "tier": "Recorded actions",
        "formats": "VLARUX trace · Parquet · JSONL",
        "summary": "Use recorded timestamps and execution counts. A predicted action chunk cannot prove which steps ran."
      },
      {
        "tier": "Video or dataset",
        "formats": "MP4 · LeRobot v2.1 / v3.0",
        "summary": "Inspect available cameras and channels. Row order alone does not establish comparable trials."
      }
    ],
    "layoutTitle": "Example trace directory",
    "layoutFiles": [
      {
        "file": "vlarux_manifest.json",
        "role": "Episode paths, labels, seeds and sampling settings."
      },
      {
        "file": "episodes/ep_0000/steps.parquet",
        "role": "Recorded timestamps, observations and any logged actions."
      },
      {
        "file": "episodes/ep_0000/chunks.jsonl",
        "role": "Optional predictions. Executed counts may be unknown."
      },
      {
        "file": "episodes/ep_0000/*.mp4",
        "role": "Optional camera recordings."
      }
    ]
  },
  "modal": {
    "title": "Run VLARUX Locally",
    "subtitle": "Use Python 3.11–3.13. Install the CLI, then compare two local evaluation directories.",
    "closeLabel": "Close",
    "copyLabel": "Copy",
    "copiedLabel": "Copied",
    "commands": [
      {
        "label": "Install the review CLI",
        "code": "python -m pip install vlarux"
      },
      {
        "label": "Compare scored runs",
        "code": "vlarux diff ./baseline ./candidate --summary-only --md-out review.md"
      },
      {
        "label": "Export offline HTML",
        "code": "vlarux bundle ./baseline ./candidate -o report.html"
      },
      {
        "label": "Compare checkpoint directories",
        "code": "vlarux ckpt-diff ./ckpt_a ./ckpt_b"
      }
    ],
    "failedLabel": "Copy the selected command manually"
  }
} as const;

export type Dict = DeepString<typeof en>;
