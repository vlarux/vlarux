# Contributing to `vlarux`

Thank you for helping improve open-source debugging infrastructure for closed-loop robot policies!

## Architecture at a Glance

- `src/vlarux/` — Zero-torch Python 3.11+ backend (FastAPI server, statistical tests, PyAV/FFmpeg proxy normalizer, format adapters, wire tap proxy, live server canary probe, static HTML bundler).
- `web/` — Prebuilt React 19 + TypeScript + Vite 60fps oscilloscope SPA (compiled into `src/vlarux/static/` so end-users install a single Python wheel with zero Node.js dependency).
- `tests/` — Self-contained `pytest` suite (zero external fixtures required).

## Local Development Setup

### 1. Python backend
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Frontend SPA (`web/`)
```bash
cd web
npm ci
npm run build   # typechecks (`tsc --noEmit`) and compiles into `src/vlarux/static/`
```

### 3. Quality Gates (Required Before PR)
```bash
ruff check src tests
mypy src/vlarux
pytest -v
```

## Adding a New Eval Format Adapter

1. Add a new module under `src/vlarux/adapters/` returning `(RunRecord, TelemetryLoader)`.
2. Enforce path containment with `safe_resolve_under()` for any untrusted metadata paths and preserve non-finite telemetry floats with `parse_telemetry_float()` so actuator health alerts fire accurately.
3. Register auto-detection in `src/vlarux/adapters/detect.py` without breaking existing Tier 1 -> Tier 0B -> Tier 0A precedence.
4. Add a self-contained unit test in `tests/` that builds a minimal fixture in `tmp_path` (no external downloads required).

## License

All contributions are licensed under the [Apache License 2.0](LICENSE).
