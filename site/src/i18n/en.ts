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
    "homeTitle": "VLARUX · Local robot policy review",
    "demoTitle": "VLARUX · Replay examples",
    "standardTitle": "VLARUX · Trace format and input requirements",
    "brandTitle": "VLARUX · Brand Architecture & Design System"
  },
  "nav": {
    "home": "Home",
    "archive": "Examples",
    "standard": "Inputs",
    "brand": "Brand",
    "langToggle": "中文",
    "langTarget": "/zh",
    "cliLabel": "vlarux demo",
    "copied": "COPIED",
    "copy": "COPY"
  },
  "home": {
    "heroKicker": "LOCAL POLICY REVIEW · LEROBOT + LIBERO",
    "heroLine1": "Which trials",
    "heroLine2": "now fail?",
    "heroLead": "Compare two robot policy evaluations on your own machine. Match tasks and seeds, replay new failures and see which trials need another run.",
    "heroCtaPrimary": "Discuss a paid pilot",
    "heroCtaSecondary": "Explore a sample report",
    "telemetry": {
      "shearLabel": "SO100 SIM · PAIRS",
      "divergenceLabel": "PASS → FAIL",
      "tapLabel": "EXACT McNEMAR p",
      "driftLabel": "REPLAY PAIRS"
    },
    "chronoKicker": "INJECTED EXAMPLE · MUJOCO · SEED 1001",
    "chronoTitle": "The baseline says eight steps. The log shows four.",
    "chronoBody": "Before blaming the new weights, check how often the client actually requested another action. Scrub this simulated example to compare the two action vectors. The background is an illustration.",
    "chronoRunA": "A · Baseline",
    "chronoRunB": "B · Injected changes",
    "chronoPinNote": "Absolute action differences in recorded units. The first sustained change is flagged at f32. Replay the surrounding frames to investigate the cause.",
    "chronoAlt": "Chronophotography glass sculpture of an articulated robotic arm sweeping left to right and bifurcating midway into ice-white and cobalt trajectories",
    "auditorKicker": "LOCAL FILES · SYNTHETIC PRESETS",
    "auditorTitle": "Check normalization settings",
    "auditorLead": "Compare action means and scales in two files. The browser reads JSON or a safetensors header up to 16 MiB and selected small tensors. This check cannot verify weights or runtime behavior.",
    "auditorDropTitle": "Drop one or two local files",
    "auditorDropHint": "JSON with norm_stats or .safetensors · 64 KiB per selected tensor",
    "auditorPickA": "Load File for Run A",
    "auditorPickB": "Load File for Run B",
    "auditorRunALabel": "RUN A · BASELINE CONTRACT / HEADER",
    "auditorRunBLabel": "RUN B · CANDIDATE CONTRACT / HEADER (OPTIONAL)",
    "auditorClearB": "Single Check Mode",
    "auditorAddB": "Compare Against Run B",
    "auditorCliLabel": "CLI EXAMPLE · TWO DIRECTORIES",
    "auditorEmptyOk": "No threshold crossed in the supplied fields. Confirm preprocessing and rollout conditions separately.",
    "auditorParsedPrefix": "Local input",
    "archiveKicker": "OFFLINE REPORTS",
    "archiveTitle": "One controlled comparison. Four replay examples.",
    "archiveLead": "SO100 shows deliberately injected changes in simulation. The other examples replay one upstream episode on both sides, with no success-rate inference.",
    "archiveOpenAction": "Open Fullscreen",
    "archiveInspectAction": "Inspect in Archive",
    "proofKicker": "SO100 · SIMULATION WITH INJECTED CHANGES",
    "proofTitle": "Five new failures deserve a closer look.",
    "proofCards": [
      {
        "label": "Matched trials",
        "unit": " pairs",
        "detail": "12 task and seed matches contribute scores. Six pairs include video and telemetry in this file."
      },
      {
        "label": "Paired change",
        "unit": " pp",
        "detail": "The baseline passed 12 of 12. The candidate passed 7 of 12. This example illustrates an injected change."
      },
      {
        "label": "Exact McNemar",
        "unit": "",
        "detail": "Five losses and no gains. The two-sided p-value exceeds 0.05. This sample cannot establish equivalence or identify a cause."
      }
    ],
    "tiersHeading": "What can you review?",
    "benchKicker": "RUN IT LOCALLY",
    "benchTitle": "Bring the evidence you have.",
    "benchBody": "Start with two evaluation folders. Add client logs if execution timing matters. Check the exported HTML for private video and metadata before sharing.",
    "benchAlt": "Minimalist matte white porcelain articulated robotic arm wrapped in flowing translucent Yves Klein Blue aerodynamic silk streamlines",
    "benchCtaCli": "CLI Quickstart",
    "benchCtaSpec": "Check input formats",
    "benchCtaBrand": "Explore Brand System",
    "waitlistKicker": "PAID PILOT · LOCAL REVIEW",
    "waitlistTitle": "Review your next policy change.",
    "waitlistLead": "For teams running LeRobot or LIBERO regularly. We review one historical comparison and one new comparison in your environment, deliver a report and agree on reruns. Send only your stack and evaluation frequency. We confirm scope and price before starting.",
    "footerLeft": "VLARUX · Local robot policy review",
    "footerRight": "CLI · Apache-2.0 · support@vlarux.com",
    "pilotSubject": "Local evaluation review pilot",
    "pilotMessage": "We use ... and compare policies ... times a week. The last release decision we struggled with was ...",
    "pilotAction": "Email the team",
    "pilotGithub": "Public questions on GitHub"
  },
  "demo": {
    "eyebrow": "LOCAL HTML REPORTS",
    "title": "One controlled comparison. Four replay examples.",
    "lead": "SO100 shows deliberately injected changes in simulation. The other examples replay one upstream episode on both sides, with no success-rate inference.",
    "loadBtn": "Load replay",
    "openFullTab": "Open report",
    "sourceLabel": "Provenance",
    "sourceBadges": {
      "real-hardware": "Hardware dataset · replay only",
      "sim-regression": "MuJoCo · injected differences",
      "sim-benchmark": "Simulation dataset · replay only"
    },
    "formatLabel": "Format",
    "kinematicsLabel": "Kinematics",
    "camerasLabel": "Optical Streams",
    "codecLabel": "Codec Path",
    "findingLabel": "Scope",
    "sizeLabel": "Offline Bundle",
    "loadedBanner": "Report loaded below",
    "idleHint": "Load the report or open it in a new tab."
  },
  "standard": {
    "eyebrow": "VLARUX PROJECT FORMAT · V1",
    "title": "What can you compare?",
    "lead": "For paired statistics, supply a unique task and seed with a scored outcome on each side. Confirm the same initial conditions and scoring rules. Video alone supports replay.",
    "tiersTitle": "What can you review?",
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
    ],
    "benchHeading": "SO100 · SIMULATION WITH INJECTED CHANGES",
    "cliHeading": "Local Quickstart",
    "cliButton": "Copy Commands"
  },
  "brand": {
    "eyebrow": "BRAND ARCHITECTURE · IDENTITY MANUAL V1",
    "title": "Precision metrology in Midnight Klein.",
    "lead": "Every proportion in VLARUX derives from one physical gesture: two closed-loop trajectories splitting along an 18-degree shear plane.",
    "markHeading": "V-Split Vernier Monogram",
    "markBody": "Constructed on a strict 64x64 architectural grid. The right lower bar shears 18 degrees from the datum spine, paired with a 6x2 vernier calibration bridge. Flat 2D vector geometry holds optical sharpness from 16px favicons to exhibition prints.",
    "toggleGridOn": "Hide 64x64 Blueprint Grid",
    "toggleGridOff": "Show 64x64 Blueprint Grid",
    "downloadSvg": "Download SVG",
    "lockupDark": "Midnight Klein Primary",
    "lockupLight": "Alabaster Light",
    "lockupKlein": "Archival Klein Poster",
    "paletteHeading": "Single-Source Color Tokens",
    "paletteLead": "All production surfaces compile directly from src/tokens/tokens.json. Click any token to copy its CSS variable.",
    "typeHeading": "Typography & Tabular Discipline",
    "typeLead": "Display headlines pair medium-weight Space Grotesk (400–600, tight negative tracking) with JetBrains Mono tabular numerals so live frame indices and joint deltas never jitter.",
    "rulesHeading": "Visual Guardrails",
    "dosTitle": "What Belongs in VLARUX",
    "dontsTitle": "What We Explicitly Reject",
    "dos": [
      "Flowing Yves Klein Blue sculptural forms evoking embodied kinematic motion chains.",
      "Exact 1px hairline rule grids, tabular telemetry numerals, and honest measured metrics.",
      "Flat geometric V-Split monogram on clean negative space with generous clear zones.",
      "High-contrast midnight indigo surfaces alternating cleanly with crisp architectural alabaster."
    ],
    "donts": [
      "Literal humanoid robot hands, anthropomorphic faces, or bolted industrial parts catalogs.",
      "Heavy 800–900 poster bold typefaces or generic glowing purple cyberpunk prisms.",
      "Decorative eyebrow plates, fake clocks, or unverified marketing superlatives.",
      "Dropping gradients, drop shadows, or distortion filters onto the V-Split monogram."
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
        "code": "python -m pip install \"vlarux>=0.2.0\""
      },
      {
        "label": "Synthetic demo",
        "code": "vlarux demo"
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
    ]
  }
} as const;

export type Dict = DeepString<typeof en>;
