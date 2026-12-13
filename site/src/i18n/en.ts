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
  locale: "en",
  meta: {
    homeTitle: "VLARUX · Split Trajectories at the Exact Seam",
    demoTitle: "VLARUX · Verified Embodiment Archive",
    standardTitle: "VLARUX · Open Trajectory Standard v1",
    brandTitle: "VLARUX · Brand Architecture & Design System",
  },
  nav: {
    home: "Kinetic",
    archive: "Archive",
    standard: "Standard",
    brand: "Brand",
    langToggle: "中文",
    langTarget: "/zh",
    cliLabel: "pip install vlarux",
    copied: "COPIED",
    copy: "COPY",
  },
  home: {
    heroKicker: "OPEN EMBODIED TRAJECTORY STANDARD · APACHE-2.0",
    heroLine1: "Split trajectories",
    heroLine2: "at the exact seam.",
    heroLead:
      "Zero PyTorch, zero code edits. Pair closed-loop robot policies, pinpoint the exact divergence frame across actuators, and catch silent checkpoint normalization drift in milliseconds.",
    heroCtaPrimary: "Launch Real Oscilloscope",
    heroCtaSecondary: "Audit a Checkpoint Now",
    telemetry: {
      shearLabel: "KINEMATIC PHASE",
      divergenceLabel: "DIVERGENCE PIN",
      tapLabel: "OPENPI WIRE-TAP",
      driftLabel: "ACTION MEAN DRIFT",
    },
    chronoKicker: "CLOSED-LOOP TRAJECTORY BIFURCATION",
    chronoTitle: "Every physical failure leaves a quiet seam frames earlier.",
    chronoBody:
      "Scrub the synchronized closed-loop sequence below. Long before an arm clips a cube or drops a grasp, action-chunk seams and normalization shifts pull baseline and candidate trajectories apart.",
    chronoRunA: "Run A · Baseline Policy (SO100-Clean)",
    chronoRunB: "Run B · Regressed Candidate (Open-Loop Chunk)",
    chronoPinNote: "Bifurcation threshold crossed at frame f37 — elbow divergence reaches +0.342 rad.",
    chronoAlt:
      "Chronophotography glass sculpture of an articulated robotic arm sweeping left to right and bifurcating midway into ice-white and cobalt trajectories",
    auditorKicker: "CLIENT-SIDE BINARY INSPECTOR · ZERO UPLOAD",
    auditorTitle: "Browser Checkpoint Contract Auditor",
    auditorLead:
      "Drop local HuggingFace config.json or .safetensors weight files straight into browser memory, or run verified real-world regressions below. Parses binary DataView headers up to 64 MB without uploading a single byte.",
    auditorDropTitle: "Drop .safetensors or config.json here",
    auditorDropHint: "Supports F32 / F16 / BF16 / F64 norm_stats tensors locally in browser RAM",
    auditorPickA: "Load File for Run A",
    auditorPickB: "Load File for Run B",
    auditorRunALabel: "RUN A · BASELINE CONTRACT / HEADER",
    auditorRunBLabel: "RUN B · CANDIDATE CONTRACT / HEADER (OPTIONAL)",
    auditorClearB: "Single Check Mode",
    auditorAddB: "Compare Against Run B",
    auditorCliLabel: "EQUIVALENT CLI COMMAND",
    auditorEmptyOk: "Contract clean — zero open-loop chunk traps, zero zero-std dims, and aligned normalization means.",
    auditorParsedPrefix: "Parsed local binary",
    archiveKicker: "VERIFIED EMBODIMENT ARCHIVE · 6 ECOSYSTEMS",
    archiveTitle: "Four real hardware datasets + two simulation suites.",
    archiveLead:
      "Inspect real physical robot rollouts and closed-loop MuJoCo regressions directly in WebCodecs without installing a backend.",
    archiveOpenAction: "Open Fullscreen",
    archiveInspectAction: "Inspect in Archive",
    proofKicker: "SINGLE-MACHINE CPU BENCHMARKS",
    proofTitle: "Measured on desktop hardware, never estimated.",
    proofCards: [
      {
        label: "1,000 Paired Rollouts",
        unit: "s",
        detail: "32-DoF episodes (100,000 step rows) indexed, aligned, and ranked directly on CPU.",
      },
      {
        label: "Zero-Copy Wire Tap",
        unit: "ms",
        detail: "Median OpenPI WebSocket proxy overhead across 900 concurrent camera frames with zero drops.",
      },
      {
        label: "Checkpoint Diff",
        unit: "ms",
        detail: "Byte-range safetensors norm_stats contract check flagging silent open-loop mismatches.",
      },
    ],
    tiersHeading: "Three-tier zero-code ingestion",
    benchKicker: "HARDWARE-AGNOSTIC ARCHITECTURE",
    benchTitle: "Designed to travel with any robot.",
    benchBody:
      "From desktop SO-ARM100 kits to 28-DoF dexterous humanoids, bind optical streams, joint trajectories, and latency telemetry into one open neutral artifact.",
    benchAlt:
      "Minimalist matte white porcelain articulated robotic arm wrapped in flowing translucent Yves Klein Blue aerodynamic silk streamlines",
    benchCtaCli: "CLI Quickstart",
    benchCtaSpec: "Read .vlarux v1 Spec",
    benchCtaBrand: "Explore Brand System",
    waitlistKicker: "HOSTED TEAM REGRESSION WALLS",
    waitlistTitle: "Private Studio Preview",
    waitlistLead:
      "Local CLI and oscilloscope remain Apache-2.0 open source forever. Leave your address for hosted GitHub PR regression walls and team archive hosting.",
    waitlistEmailPlaceholder: "research@robotics-studio.org",
    waitlistOrgPlaceholder: "Lab or robotics team (optional)",
    waitlistSubmit: "Join Studio List",
    waitlistSubmitting: "Saving...",
    waitlistSuccess: "Registered. You are on the early studio preview list.",
    waitlistUnconfigured:
      "Waitlist RPC is staged cleanly; cloud sync activates as soon as Supabase environment keys are bound.",
    waitlistError: "Unable to submit right now. Please verify your email address.",
    footerLeft: "VLARUX · Open Embodied Trajectory Standard",
    footerRight: "Apache-2.0 · hello@vlarux.com",
  },
  demo: {
    eyebrow: "OFFLINE WEBCODECS OSCILLOSCOPE",
    title: "Four real hardware datasets + two simulation suites.",
    lead:
      "Select any verified physical robot dataset or closed-loop regression below to launch its self-contained 60fps WebCodecs oscilloscope right inside this workspace or fullscreen.",
    loadBtn: "Load Live Oscilloscope Here",
    openFullTab: "Open Fullscreen Tab",
    sourceLabel: "Provenance",
    sourceBadges: {
      "real-hardware": "Real Hardware · Upstream Dataset",
      "sim-regression": "MuJoCo Closed-Loop · A/B Regression",
      "sim-benchmark": "Sim Benchmark · Upstream Dataset",
    },
    formatLabel: "Format",
    kinematicsLabel: "Kinematics",
    camerasLabel: "Optical Streams",
    codecLabel: "Codec Path",
    findingLabel: "Empirical Finding",
    sizeLabel: "Offline Bundle",
    loadedBanner: "Live 60fps WebCodecs inspector active below",
    idleHint: "Paused until launched so your GPU stays quiet while browsing.",
  },
  standard: {
    eyebrow: "OPEN SPECIFICATION · .VLARUX V1",
    title: "One neutral record for every physical stack.",
    lead:
      "VLARUX decouples embodied evaluation records from training frameworks so hardware, policy, and QA teams share one deterministic frame-level diff contract.",
    tiersTitle: "Three-Tier Adapter Pipeline",
    tiers: [
      {
        tier: "Tier 1 · Native Trace",
        formats: ".vlarux v1 directory",
        summary: "Short-GOP H.264 cameras aligned with Parquet kinematics and latency quantiles.",
      },
      {
        tier: "Tier 2 · Upstream Datasets",
        formats: "LeRobot v2.1 / v3.0 · GR00T · HDF5 · OpenPI Wire Tap",
        summary: "Reads modality metadata, concat MP4 shards, and parquet byte images directly without PyTorch.",
      },
      {
        tier: "Tier 3 · Raw MP4 Folders",
        formats: "Any synced front / wrist video pairs",
        summary: "Generates synchronized dual-pane frame diffs straight from raw camera recordings.",
      },
    ],
    layoutTitle: "Inside a .vlarux Archive",
    layoutFiles: [
      { file: "manifest.json", role: "Schema version, robot topology, camera clock origin, and git commit hash." },
      { file: "episodes.parquet", role: "Per-episode outcome, duration, latency quantiles, and divergence frame pins." },
      { file: "steps.parquet", role: "Timestamped joint states, policy actions, chunk seams, and roundtrip spikes." },
      { file: "media/*.mp4", role: "Frame-accurate Short-GOP H.264 streams scrubbed smoothly in browser WebCodecs." },
    ],
    benchHeading: "Verified Single-Machine Baselines",
    cliHeading: "Local Quickstart",
    cliButton: "Copy Commands",
  },
  brand: {
    eyebrow: "BRAND ARCHITECTURE · IDENTITY MANUAL V1",
    title: "Precision metrology in Midnight Klein.",
    lead:
      "Every proportion in VLARUX derives from one physical gesture: two closed-loop trajectories splitting along an 18-degree shear plane.",
    markHeading: "V-Split Vernier Monogram",
    markBody:
      "Constructed on a strict 64x64 architectural grid. The right lower bar shears 18 degrees from the datum spine, paired with a 6x2 vernier calibration bridge. Flat 2D vector geometry holds optical sharpness from 16px favicons to exhibition prints.",
    toggleGridOn: "Hide 64x64 Blueprint Grid",
    toggleGridOff: "Show 64x64 Blueprint Grid",
    downloadSvg: "Download SVG",
    lockupDark: "Midnight Klein Primary",
    lockupLight: "Alabaster Light",
    lockupKlein: "Archival Klein Poster",
    paletteHeading: "Single-Source Color Tokens",
    paletteLead: "All production surfaces compile directly from src/tokens/tokens.json. Click any token to copy its CSS variable.",
    typeHeading: "Typography & Tabular Discipline",
    typeLead:
      "Display headlines pair medium-weight Space Grotesk (400–600, tight negative tracking) with JetBrains Mono tabular numerals so live frame indices and joint deltas never jitter.",
    rulesHeading: "Visual Guardrails",
    dosTitle: "What Belongs in VLARUX",
    dontsTitle: "What We Explicitly Reject",
    dos: [
      "Flowing Yves Klein Blue sculptural forms evoking embodied kinematic motion chains.",
      "Exact 1px hairline rule grids, tabular telemetry numerals, and honest measured metrics.",
      "Flat geometric V-Split monogram on clean negative space with generous clear zones.",
      "High-contrast midnight indigo surfaces alternating cleanly with crisp architectural alabaster.",
    ],
    donts: [
      "Literal humanoid robot hands, anthropomorphic faces, or bolted industrial parts catalogs.",
      "Heavy 800–900 poster bold typefaces or generic glowing purple cyberpunk prisms.",
      "Decorative eyebrow plates, fake clocks, or unverified marketing superlatives.",
      "Dropping gradients, drop shadows, or distortion filters onto the V-Split monogram.",
    ],
  },
  modal: {
    title: "Run VLARUX Locally",
    subtitle: "Zero PyTorch dependencies. Inspect bundles or diff rollouts on CPU in seconds.",
    closeLabel: "Close",
    copyLabel: "Copy",
    copiedLabel: "Copied",
    commands: [
      { label: "Zero-install live browser demo", code: "uvx vlarux demo" },
      { label: "Install Python package", code: "pip install vlarux" },
      { label: "Diff baseline vs candidate", code: "vlarux diff ./baseline ./candidate --out report.html" },
      { label: "Checkpoint contract audit", code: "vlarux ckpt-diff ./ckpt_a ./ckpt_b" },
    ],
  },
} as const;

export type Dict = DeepString<typeof en>;
