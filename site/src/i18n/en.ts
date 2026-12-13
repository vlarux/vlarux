export type DeepString<T> = T extends string
  ? string
  : T extends readonly (infer U)[]
    ? T extends readonly [any, ...any[]]
      ? { [K in keyof T]: DeepString<T[K]> }
      : readonly DeepString<U>[]
    : T extends object
      ? { [K in keyof T]: DeepString<T[K]> }
      : T;

export const en = {
  locale: "en",
  meta: {
    homeTitle: "VLARUX · Motion, Made Visible",
    demoTitle: "VLARUX · Verified Embodiment Archive",
    standardTitle: "VLARUX · Trajectory Standard v1",
  },
  nav: {
    home: "Kinetic",
    archive: "Archive",
    standard: "Standard",
    langToggle: "中文",
    langTarget: "/zh",
  },
  home: {
    heroLine1: "Motion,",
    heroLine2: "made visible.",
    heroLead: "An intimate window into how embodied machines learn, hesitate, and recover.",
    heroCta: "Witness Real Rollouts",
    specimenTag: "REAL ARCHIVE · 06",
    specimenAction: "Open Oscilloscope",
    specimenAlt: "Unitree G1 bimanual dexterous humanoid hands in real dataset sequence",
    monographLine1: "Truth lives inside",
    monographLine2: "the trajectory.",
    monographBody:
      "Before a policy falters in physical space, subtle asymmetries ripple through every joint, torque boundary, and optical frame.",
    monographAlt:
      "Ceramic and brushed-titanium robotic hand paused millimeters above a brass cube on an ultramarine concrete plinth",
    archiveTitle: "Verified Embodiment Archive",
    archiveLead:
      "Four real physical robot datasets plus two simulation suites rendered natively in the browser without backend installation.",
    archiveOpenAction: "Inspect",
    archivePreviewAction: "Preview All",
    proofHeading: "Measured under CPU load",
    proofCards: [
      {
        label: "Paired Rollout Sweep",
        unit: "s",
        detail: "paired 32-DoF episodes (100,000 step rows) analyzed directly on desktop CPU.",
      },
      {
        label: "Zero-Copy Wire Tap",
        unit: "ms",
        detail: "median OpenPI WebSocket roundtrip overhead across concurrent camera frames with zero drops.",
      },
      {
        label: "Checkpoint Contract",
        unit: "ms",
        detail: "byte-range safetensors norm_stats verification catching silent open-loop mismatches.",
      },
    ],
    benchTitle: "Designed to travel with any robot.",
    benchBody:
      "From desktop single-arm kits to 28-DoF dexterous humanoids, keep the visual record and kinematics bound into one open format.",
    benchAlt:
      "Serene three-quarter profile of a matte ceramic dual-arm laboratory robot before a chalk plaster gallery wall",
    benchCtaCli: "Open CLI Quickstart",
    benchCtaSpec: "Read .vlarux v1 Standard",
    waitlistTitle: "Private Studio Preview",
    waitlistLead:
      "Local tooling remains Apache-2.0 open source. Leave your address for hosted team regression walls.",
    waitlistEmailPlaceholder: "research@robotics-studio.org",
    waitlistOrgPlaceholder: "Lab or team (optional)",
    waitlistSubmit: "Join Waitlist",
    waitlistSubmitting: "Saving...",
    waitlistSuccess: "Registered. You are on the early studio list.",
    waitlistUnconfigured:
      "Waitlist table SQL is staged cleanly; cloud sync activates as soon as Supabase env keys are bound.",
    waitlistError: "Unable to submit right now. Please verify your email format.",
    footerLeft: "VLARUX · Open Embodied Trajectory Standard",
    footerRight: "Apache-2.0 · pip install vlarux",
  },
  demo: {
    eyebrow: "Offline Browser Oscilloscope",
    title: "Four real hardware datasets + two simulation suites.",
    lead:
      "Select any physical robot dataset or simulation regression below to launch its compact offline WebCodecs inspector directly inside this frame or in a full window.",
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
    idleHint: "Paused until selected so your GPU stays quiet while browsing.",
  },
  standard: {
    eyebrow: "Specification & Tooling",
    title: "One neutral record for every physical stack.",
    lead:
      "VLARUX separates embodied observation cleanly from model frameworks so every team can archive, diff, and replay rollouts identically.",
    tiersTitle: "Three-Tier Adapter Pipeline",
    tiers: [
      {
        tier: "Tier 1 · Native Trace",
        formats: ".vlarux v1 directory",
        summary: "Short-GOP H.264 cameras aligned with Parquet kinematics and latency counters.",
      },
      {
        tier: "Tier 2 · Upstream Datasets",
        formats: "LeRobot v2.1 / v3.0 · GR00T · HDF5 · OpenPI Wire Tap",
        summary: "Reads modality metadata, concat MP4 shards, and parquet byte images directly without PyTorch.",
      },
      {
        tier: "Tier 3 · Raw MP4 Folders",
        formats: "Any synced front/wrist video pairs",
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
  modal: {
    title: "Run VLARUX Locally",
    subtitle: "Inspect offline bundles or diff rollout folders on CPU in seconds.",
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
