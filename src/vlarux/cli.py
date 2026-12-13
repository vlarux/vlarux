from __future__ import annotations

import asyncio
import json
import math
import socket
import threading
import time
import webbrowser
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from pydantic import BaseModel
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from websockets.exceptions import WebSocketException
from websockets.uri import parse_uri

from vlarux import __version__
from vlarux.adapters.base import safe_resolve_under
from vlarux.adapters.checkpoint import inspect_checkpoint
from vlarux.adapters.detect import load_run_auto
from vlarux.bundle.exporter import export_static_html_bundle
from vlarux.demo_gen import generate_builtin_demo
from vlarux.forensics.engine import _audit_checkpoint_contracts, build_comparison_report
from vlarux.ir.models import AlertSeverity, ComparisonReport, PairCategory
from vlarux.ir.trace_schema import VlaruxChunkLineV1, VlaruxTraceManifestV1
from vlarux.json_utils import sanitize_json_value
from vlarux.media.proxy import MediaProxyManager
from vlarux.probe.canary import ProbeConfig, run_live_server_probe
from vlarux.server.app import ComparisonSession, create_app
from vlarux.tap.codecs import get_wire_codec
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy


class WireCodecChoice(StrEnum):
    OPENPI_WS = "openpi_ws"
    ALLENAI_WS = "allenai_ws"


class SchemaTargetChoice(StrEnum):
    TRACE = "trace"
    CHUNK = "chunk"
    REPORT = "report"


app = typer.Typer(
    name="vlarux",
    help="Zero-instrumentation visual oscilloscope & paired regression git-diff for closed-loop robot policies.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"vlarux {__version__}")
        raise typer.Exit()


@app.callback()
def _root_options(
    _version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show vlarux version and exit.",
        ),
    ] = False,
) -> None:
    """Zero-instrumentation visual oscilloscope & paired regression git-diff for closed-loop robot policies."""


def _fail_cli(msg: str, code: int = 1) -> None:
    err_console.print(f"[bold red]Error:[/bold red] {escape(msg)}")
    raise typer.Exit(code=code)


def _check_port_available(host: str, port: int) -> None:
    if not (1 <= port <= 65535):
        _fail_cli(f"Port must be between 1 and 65535 (got {port}).")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError as exc:
            _fail_cli(f"Cannot bind {host}:{port} ({exc}). Pass `--port <other>` to pick another port.")


def format_markdown_pr_report(report: ComparisonReport) -> str:
    """Generate a crisp GitHub-flavored Markdown summary table ready for PRs, Slack, or CI logs."""
    st = report.stats
    is_unscored = st.run_a.n_scored == 0 and st.run_b.n_scored == 0
    lines = [
        f"## vlarux Regression Diff: `{st.run_a.label}` vs `{st.run_b.label}`",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
    ]
    if is_unscored:
        lines.extend(
            [
                f"| **Run A (`{st.run_a.label}`)** | Unscored ({st.run_a.n_total} episode(s), `{report.run_a.detected_format.value}`) |",
                f"| **Run B (`{st.run_b.label}`)** | Unscored ({st.run_b.n_total} episode(s), `{report.run_b.detected_format.value}`) |",
                f"| **Paired Episodes** | `{st.n_paired}` paired (`{st.n_unpaired_a}` unpaired A, `{st.n_unpaired_b}` unpaired B) |",
                f"| **Verdict** | **{st.verdict_label}** (`{report.effective_tier.value}`) |",
            ]
        )
    else:
        lines.extend(
            [
                f"| **Run A (`{st.run_a.label}`)** | **{st.run_a.success_rate * 100:.1f}%** ({st.run_a.n_success}/{st.run_a.n_scored}, 95% Wilson CI {st.run_a.wilson_ci_low * 100:.1f}–{st.run_a.wilson_ci_high * 100:.1f}%) |",
                f"| **Run B (`{st.run_b.label}`)** | **{st.run_b.success_rate * 100:.1f}%** ({st.run_b.n_success}/{st.run_b.n_scored}, 95% Wilson CI {st.run_b.wilson_ci_low * 100:.1f}–{st.run_b.wilson_ci_high * 100:.1f}%) |",
                f"| **Delta** | **{st.delta_pp:+.1f} pp** (`A✓B✓={st.a_pass_b_pass}`, `A✓B✗={st.a_pass_b_fail}`, `A✗B✓={st.a_fail_b_pass}`, `A✗B✗={st.a_fail_b_fail}`) |",
                f"| **Exact McNemar / Stratified p** | `p = {st.mcnemar_exact_p:.4g}` / `p_strat = {st.stratified_hypergeom_p:.4g}` |",
                f"| **Verdict** | **{st.verdict_label}** (`{report.effective_tier.value}`) |",
            ]
        )

    regs = [p for p in report.pairs if p.category == PairCategory.REGRESSION]
    if regs:
        lines.extend(
            [
                "",
                f"### Top `PASS→FAIL` Regressions ({len(regs)} total)",
                "| Episode | Task | First Divergence | Top Divergent DoF | Alerts |",
                "| :--- | :--- | :---: | :--- | :---: |",
            ]
        )
        for p in regs[:10]:
            div = f"`f{p.first_divergence_frame}` ({p.divergence_source})" if p.first_divergence_frame is not None else "—"
            dof = (
                f"`{p.top_divergent_dofs[0].name}` (Δ={p.top_divergent_dofs[0].max_abs_delta:.3f})"
                if p.top_divergent_dofs
                else "visual"
            )
            lines.append(f"| `ep_{p.episode_index:02d}` | {p.task_name} | {div} | {dof} | {len(p.alerts)} |")

    all_alerts = list(report.run_alerts) + [a for p in report.pairs for a in p.alerts]
    high_alerts = [a for a in all_alerts if a.severity in (AlertSeverity.CRITICAL, AlertSeverity.WARNING)]
    if high_alerts:
        lines.extend(["", f"### Inline Forensic Alerts ({len(high_alerts)} total)"])
        for a in high_alerts[:8]:
            loc = f" @ `f{a.frame_index}`" if a.frame_index is not None else ""
            lines.append(f"- **[{a.severity.value.upper()}]**{loc} {a.title}")
    lines.append("")
    return "\n".join(lines)


def _print_terminal_report(report: ComparisonReport) -> None:
    st = report.stats
    is_unscored = st.run_a.n_scored == 0 and st.run_b.n_scored == 0
    la_esc = escape(st.run_a.label)
    lb_esc = escape(st.run_b.label)
    verdict_esc = escape(st.verdict_label)

    if is_unscored:
        header_text = (
            f"[bold cyan]Run A[/bold cyan]: {la_esc} ({report.run_a.detected_format.value})  "
            f"[dim]Unscored ({st.run_a.n_total} episode(s))[/dim]\n"
            f"[bold yellow]Run B[/bold yellow]: {lb_esc} ({report.run_b.detected_format.value})  "
            f"[dim]Unscored ({st.run_b.n_total} episode(s))[/dim]\n"
            f"Paired: [bold]{st.n_paired}[/bold]  |  "
            f"Tier: [bold]{report.effective_tier.value}[/bold]  |  Verdict: [bold]{verdict_esc}[/bold]"
        )
    else:
        delta_color = "red" if st.delta_pp < -1.0 else ("green" if st.delta_pp > 1.0 else "yellow")
        header_text = (
            f"[bold cyan]Run A[/bold cyan]: {la_esc} ({report.run_a.detected_format.value})  "
            f"[bold]{st.run_a.success_rate * 100:.1f}%[/bold] "
            f"[dim]({st.run_a.n_success}/{st.run_a.n_scored}, 95% CI {st.run_a.wilson_ci_low * 100:.1f}–{st.run_a.wilson_ci_high * 100:.1f}%)[/dim]\n"
            f"[bold yellow]Run B[/bold yellow]: {lb_esc} ({report.run_b.detected_format.value})  "
            f"[bold]{st.run_b.success_rate * 100:.1f}%[/bold] "
            f"[dim]({st.run_b.n_success}/{st.run_b.n_scored}, 95% CI {st.run_b.wilson_ci_low * 100:.1f}–{st.run_b.wilson_ci_high * 100:.1f}%)[/dim]\n"
            f"Delta: [{delta_color}][bold]{st.delta_pp:+.1f} pp[/bold][/{delta_color}]  |  "
            f"Paired Contingency: [green]A✓B✓={st.a_pass_b_pass}[/green]  "
            f"[bold red]A✓B✗={st.a_pass_b_fail}[/bold red]  "
            f"[cyan]A✗B✓={st.a_fail_b_pass}[/cyan]  "
            f"[dim]A✗B✗={st.a_fail_b_fail}[/dim]\n"
            f"Exact McNemar p={st.mcnemar_exact_p:.4g}  |  Stratified Hypergeom p={st.stratified_hypergeom_p:.4g}  |  "
            f"Tier: [bold]{report.effective_tier.value}[/bold]  |  Verdict: [bold]{verdict_esc}[/bold]"
        )
    console.print(Panel(header_text, title=f"vlarux v{__version__} · Paired Regression Triage", border_style="cyan"))

    regressions = [p for p in report.pairs if p.category == PairCategory.REGRESSION]
    shown = regressions[:8] if regressions else report.pairs[:8]
    if shown:
        tbl = Table(title="Priority Triage Queue (PASS→FAIL Regressions First)", show_lines=False)
        tbl.add_column("Pair", style="bold")
        tbl.add_column("Task")
        tbl.add_column("Status")
        tbl.add_column("First Div (D)", justify="right")
        tbl.add_column("Top Divergent DoF")
        tbl.add_column("Alerts", justify="right")
        for p in shown:
            cat_str = {
                PairCategory.REGRESSION: "[bold red]PASS→FAIL[/bold red]",
                PairCategory.IMPROVEMENT: "[green]FAIL→PASS[/green]",
                PairCategory.BOTH_FAIL: "[yellow]FAIL→FAIL[/yellow]",
                PairCategory.BOTH_PASS: "[dim]PASS→PASS[/dim]",
                PairCategory.PARTIAL: "[dim]UNSCORED[/dim]",
            }[p.category]
            div_str = f"f{p.first_divergence_frame} ({p.divergence_source[:3]})" if p.first_divergence_frame is not None else "—"
            dof_str = (
                f"{escape(p.top_divergent_dofs[0].name)} (Δ={p.top_divergent_dofs[0].max_abs_delta:.3f})"
                if p.top_divergent_dofs
                else "visual"
            )
            alert_cnt = len(p.alerts)
            tbl.add_row(
                f"ep_{p.episode_index:02d}",
                escape(p.task_name[:34]),
                cat_str,
                div_str,
                dof_str,
                f"[red]{alert_cnt}[/red]" if alert_cnt else "0",
            )
        console.print(tbl)

    all_alerts = list(report.run_alerts)
    for p in report.pairs:
        all_alerts.extend(p.alerts)
    crit_or_warn = [a for a in all_alerts if a.severity in (AlertSeverity.CRITICAL, AlertSeverity.WARNING)]
    if crit_or_warn:
        console.print(f"\n[bold]Top Forensic Alerts ({len(crit_or_warn)} total):[/bold]")
        for a in crit_or_warn[:6]:
            tag = "[bold red]CRIT[/bold red]" if a.severity == AlertSeverity.CRITICAL else "[yellow]WARN[/yellow]"
            loc = f" @ f{a.frame_index}" if a.frame_index is not None else ""
            # Escape literal brackets so Rich never strips `[visual]` or `[1]` as markup tags!
            cat_escaped = escape(f"[{a.category.value}]")
            title_escaped = escape(a.title)
            console.print(f"  {tag} {cat_escaped}{loc} {title_escaped}")


def _evaluate_ci_gate(report: ComparisonReport, max_regression_pp: float, fail_on_critical: bool) -> list[str]:
    reasons: list[str] = []
    if report.stats.delta_pp < -abs(max_regression_pp):
        reasons.append(
            f"Success rate regressed by {report.stats.delta_pp:+.1f}pp (exceeds max allowed -{abs(max_regression_pp):.1f}pp)."
        )
    if report.stats.mcnemar_exact_p < 0.05 and report.stats.a_pass_b_fail > report.stats.a_fail_b_pass:
        reasons.append(
            f"Statistically significant paired regression (exact McNemar p={report.stats.mcnemar_exact_p:.4g} < 0.05, "
            f"A✓B✗={report.stats.a_pass_b_fail} > A✗B✓={report.stats.a_fail_b_pass})."
        )
    if fail_on_critical:
        crits = [
            a
            for a in list(report.run_alerts) + [al for p in report.pairs for al in p.alerts]
            if a.severity == AlertSeverity.CRITICAL
        ]
        if crits:
            reasons.append(f"Detected {len(crits)} CRITICAL forensic alert(s), e.g. '{crits[0].title}'.")
    return reasons


@app.command("diff")
def cmd_diff(
    run_a: Annotated[Path, typer.Argument(help="Baseline run folder/file (MP4s, LeRobot eval/v3/v2.1, AllenAI SQLite, inspect-robots JSON, ACT/ALOHA/RoboMimic HDF5, or .vlarux trace)")],
    run_b: Annotated[Path, typer.Argument(help="Candidate run folder/file to compare against Run A")],
    ckpt_a: Annotated[Path | None, typer.Option("--ckpt-a", help="Optional Checkpoint A dir for contract & norm_stats forensics")] = None,
    ckpt_b: Annotated[Path | None, typer.Option("--ckpt-b", help="Optional Checkpoint B dir for contract & norm_stats forensics")] = None,
    label_a: Annotated[str | None, typer.Option("--label-a", help="Display label for Run A")] = None,
    label_b: Annotated[str | None, typer.Option("--label-b", help="Display label for Run B")] = None,
    host: Annotated[str, typer.Option("--host", help="HTTP bind host (use 0.0.0.0 for LAN / SSH port-forward)")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="HTTP port for local DevTools UI")] = 8765,
    deadline_ms: Annotated[float, typer.Option("--deadline-ms", min=0.1, help="Inference latency budget threshold (ms)")] = 100.0,
    nvenc: Annotated[bool, typer.Option("--nvenc", help="Use NVIDIA h264_nvenc for bulk proxy transcoding")] = False,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not automatically open browser tab")] = False,
    summary_only: Annotated[bool, typer.Option("--summary-only", help="Print terminal regression report and exit without starting server")] = False,
    ci_gate: Annotated[bool, typer.Option("--ci-gate", help="CI mode: print report and exit code 2 on regression or critical forensic alert")] = False,
    max_regression_pp: Annotated[float, typer.Option("--max-regression-pp", help="Max tolerated SR drop in pp for --ci-gate")] = 5.0,
    fail_on_critical: Annotated[bool, typer.Option("--fail-on-critical/--no-fail-on-critical", help="Fail --ci-gate on CRITICAL alerts")] = True,
    json_out: Annotated[Path | None, typer.Option("--json-out", help="Optional path to save full comparison JSON")] = None,
    md_out: Annotated[Path | None, typer.Option("--md-out", help="Optional path to save GitHub Markdown PR summary")] = None,
) -> None:
    """Compare Run A vs Run B with paired stats, inline runtime forensics, and 60fps browser oscilloscope."""
    t0 = time.perf_counter()
    try:
        loaded_a = load_run_auto(run_a, run_id="run_a", label=label_a, checkpoint_path=ckpt_a)
        loaded_b = load_run_auto(run_b, run_id="run_b", label=label_b, checkpoint_path=ckpt_b)
        media_mgr = MediaProxyManager(use_nvenc=nvenc)
        report, telemetry_cache = build_comparison_report(
            loaded_a,
            loaded_b,
            media_mgr=media_mgr,
            control_deadline_ms=deadline_ms,
        )
    except (FileNotFoundError, ValueError, OSError, RuntimeError) as exc:
        _fail_cli(str(exc))
        return

    dt = time.perf_counter() - t0
    _print_terminal_report(report)
    console.print(f"[dim]Analyzed {len(report.pairs)} episode pairs in {dt:.2f}s.[/dim]")

    if json_out is not None:
        try:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
            console.print(f"[green]Saved JSON report -> {escape(str(json_out))}[/green]")
        except OSError as exc:
            _fail_cli(f"Failed to write JSON report '{json_out}': {exc}")
            return

    if md_out is not None:
        try:
            md_out.parent.mkdir(parents=True, exist_ok=True)
            md_out.write_text(format_markdown_pr_report(report), encoding="utf-8")
            console.print(f"[green]Saved Markdown PR report -> {escape(str(md_out))}[/green]")
        except OSError as exc:
            _fail_cli(f"Failed to write Markdown report '{md_out}': {exc}")
            return

    if ci_gate:
        failures = _evaluate_ci_gate(report, max_regression_pp=max_regression_pp, fail_on_critical=fail_on_critical)
        if failures:
            console.print("\n[bold red]CI GATE FAILED:[/bold red]")
            for r in failures:
                console.print(f"  • {escape(r)}")
            raise typer.Exit(code=2)
        console.print("\n[bold green]CI GATE PASSED.[/bold green]")
        return

    if summary_only:
        return

    _check_port_available(host, port)
    session = ComparisonSession(report=report, telemetry_cache=telemetry_cache, media_mgr=media_mgr)
    fastapi_app = create_app(session)
    url = f"http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}"
    console.print(f"\n[bold green]vlarux oscilloscope live at[/bold green] [underline]{url}[/underline]  [dim](Ctrl+C to stop)[/dim]")

    if not no_open:
        timer = threading.Timer(0.6, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()

    uvicorn.run(fastapi_app, host=host, port=port, log_level="warning")


@app.command("bundle")
def cmd_bundle(
    run_a: Annotated[Path, typer.Argument(help="Baseline run folder/file")],
    run_b: Annotated[Path, typer.Argument(help="Candidate run folder/file")],
    output: Annotated[Path, typer.Option("-o", "--output", help="Output self-contained static HTML path")] = Path("vlarux_report.html"),
    ckpt_a: Annotated[Path | None, typer.Option("--ckpt-a", help="Optional Checkpoint A dir for contract & norm_stats forensics")] = None,
    ckpt_b: Annotated[Path | None, typer.Option("--ckpt-b", help="Optional Checkpoint B dir for contract & norm_stats forensics")] = None,
    label_a: Annotated[str | None, typer.Option("--label-a", help="Display label for Run A")] = None,
    label_b: Annotated[str | None, typer.Option("--label-b", help="Display label for Run B")] = None,
    deadline_ms: Annotated[float, typer.Option("--deadline-ms", min=0.1, help="Inference latency budget threshold (ms)")] = 100.0,
    max_episodes: Annotated[int, typer.Option("--max-episodes", min=1, max=100, help="Max priority episodes embedded")] = 6,
    max_width: Annotated[int, typer.Option("--max-width", min=64, max=1920, help="Compact proxy video width (px)")] = 480,
    crf: Annotated[int, typer.Option("--crf", min=0, max=51, help="H.264 CRF quality (lower=sharper, larger)")] = 26,
    max_mb: Annotated[float, typer.Option("--max-mb", min=0.5, max=200.0, help="Single-file HTML size guardrail (MB)")] = 25.0,
    keep_paths: Annotated[bool, typer.Option("--keep-paths", help="Keep full local filesystem paths inside bundle (default redacts to basenames)")] = False,
    nvenc: Annotated[bool, typer.Option("--nvenc", help="Use NVIDIA h264_nvenc for compact proxy transcoding")] = False,
) -> None:
    """Export a zero-install, file://-safe single-file HTML regression report for PRs, Slack, or GitHub Pages."""
    try:
        loaded_a = load_run_auto(run_a, run_id="run_a", label=label_a, checkpoint_path=ckpt_a)
        loaded_b = load_run_auto(run_b, run_id="run_b", label=label_b, checkpoint_path=ckpt_b)
        media_mgr = MediaProxyManager(use_nvenc=nvenc)
        report, telemetry_cache = build_comparison_report(
            loaded_a,
            loaded_b,
            media_mgr=media_mgr,
            control_deadline_ms=deadline_ms,
        )
        _print_terminal_report(report)

        res = export_static_html_bundle(
            report=report,
            telemetry_cache=telemetry_cache,
            media_mgr=media_mgr,
            output_path=output,
            max_episodes=max_episodes,
            max_width=max_width,
            crf=crf,
            max_size_mb=max_mb,
            redact_paths=not keep_paths,
        )
    except (FileNotFoundError, ValueError, OSError, RuntimeError) as exc:
        _fail_cli(str(exc))
        return

    for w in res.warnings:
        console.print(f"[yellow]WARN:[/yellow] {escape(w)}")
    console.print(
        f"[bold green]Exported self-contained HTML bundle:[/bold green] {escape(str(res.output_path))} "
        f"({res.size_bytes / (1024 * 1024):.2f} MB, {res.episodes_included} episodes, {res.videos_embedded} videos)"
    )


@app.command("tap")
def cmd_tap(
    target: Annotated[str, typer.Option("--target", help="Upstream WS URI (e.g. ws://127.0.0.1:8000)")],
    listen: Annotated[str, typer.Option("--listen", help="Local bind host:port or :port")] = "127.0.0.1:8001",
    output: Annotated[Path, typer.Option("-o", "--output", help="Output .vlarux trace bundle directory")] = Path("trace.vlarux"),
    codec: Annotated[WireCodecChoice, typer.Option("--codec", help="Wire protocol codec")] = WireCodecChoice.OPENPI_WS,
    hz: Annotated[float, typer.Option("--hz", min=0.1, help="Nominal control loop frequency (Hz)")] = 30.0,
    no_video: Annotated[bool, typer.Option("--no-video", help="Skip saving camera MP4 streams (telemetry/chunks only)")] = False,
) -> None:
    """Zero-code transparent raw-byte-first WebSocket wire tap capturing [H, A] Action Chunks & Latency."""
    try:
        parse_uri(target)
    except (WebSocketException, ValueError) as exc:
        _fail_cli(f"Invalid --target WebSocket URI '{target}': {exc}")
        return
    try:
        if listen.startswith(":"):
            l_host, l_port = "127.0.0.1", int(listen[1:])
        elif ":" in listen:
            l_host, port_s = listen.rsplit(":", 1)
            l_port = int(port_s)
        else:
            l_host, l_port = listen, 8001
        if not (1 <= l_port <= 65535):
            raise ValueError(f"Listen port must be between 1 and 65535 (got {l_port}).")
        get_wire_codec(codec.value)
    except ValueError as exc:
        _fail_cli(f"Invalid --listen or --codec argument: {exc}")
        return

    _check_port_available(l_host, l_port)

    cfg = TapProxyConfig(
        target_uri=target,
        listen_host=l_host,
        listen_port=l_port,
        output_dir=output,
        codec_name=codec.value,
        control_hz=hz,
        save_videos=not no_video,
    )
    console.print(
        Panel(
            f"Listening: [bold cyan]ws://{escape(l_host)}:{l_port}[/bold cyan]  ->  Target: [bold]{escape(target)}[/bold]\n"
            f"Output trace: [green]{escape(str(output))}[/green]  |  Codec: [bold]{codec.value}[/bold] (raw-byte-first <0.5ms)\n"
            "Point your eval client to the listen address; press [bold]Ctrl+C[/bold] to flush & save.",
            title="vlarux tap · Live Action-Chunk Wire Recorder",
            border_style="cyan",
        )
    )
    try:
        stats = asyncio.run(run_tap_proxy(cfg))
    except KeyboardInterrupt:
        console.print("\n[green]Tap stopped and trace flushed cleanly.[/green]")
        return
    except (OSError, ValueError, RuntimeError, WebSocketException) as exc:
        _fail_cli(str(exc))
        return
    console.print(
        f"[green]Captured {stats.exchanges_recorded} exchanges across {stats.episodes_saved} episodes "
        f"(dropped={stats.exchanges_dropped}).[/green]"
    )


@app.command("probe")
def cmd_probe(
    target: Annotated[str, typer.Option("--target", help="Live policy WebSocket URI (e.g. ws://127.0.0.1:8000)")],
    codec: Annotated[WireCodecChoice, typer.Option("--codec", help="Wire protocol codec")] = WireCodecChoice.OPENPI_WS,
    state_dim: Annotated[int, typer.Option("--state-dim", min=1, help="Proprioceptive state vector dimension")] = 7,
    width: Annotated[int, typer.Option("--width", min=16, help="Probe image width")] = 224,
    height: Annotated[int, typer.Option("--height", min=16, help="Probe image height")] = 224,
    prompt: Annotated[str, typer.Option("--prompt", help="Task language instruction")] = "pick up the red cube",
    deadline_ms: Annotated[float, typer.Option("--deadline-ms", min=0.1, help="Control-loop latency budget (ms)")] = 100.0,
    trials: Annotated[int, typer.Option("--trials", min=1, help="Latency benchmark call count")] = 10,
    timeout_s: Annotated[float, typer.Option("--timeout-s", min=1.0, help="Per-request WebSocket timeout (seconds)")] = 15.0,
    api_key: Annotated[str | None, typer.Option("--api-key", help="Optional OpenPI Api-Key header")] = None,
    save_preview: Annotated[Path | None, typer.Option("--save-preview", help="Optional path to save 2x2 contact-sheet PNG")] = None,
) -> None:
    """5-second zero-torch live policy server pre-flight canary (vision bypass, RGB/BGR, 180° flip, latency)."""
    try:
        parse_uri(target)
    except (WebSocketException, ValueError) as exc:
        _fail_cli(f"Invalid --target WebSocket URI '{target}': {exc}")
        return
    cfg = ProbeConfig(
        target_uri=target,
        codec_name=codec.value,
        image_width=width,
        image_height=height,
        state_dim=state_dim,
        prompt=prompt,
        deadline_ms=deadline_ms,
        latency_trials=trials,
        timeout_s=timeout_s,
        api_key=api_key,
        save_preview=save_preview,
    )
    try:
        report = asyncio.run(run_live_server_probe(cfg))
    except (OSError, ValueError, RuntimeError, TimeoutError, WebSocketException) as exc:
        _fail_cli(f"Probe failed against {target}: {exc}")
        return

    tbl = Table(title=f"vlarux probe · {escape(target)} ({codec.value})", show_lines=False)
    tbl.add_column("Status", width=6)
    tbl.add_column("Canary Check", style="bold")
    tbl.add_column("Evidence")
    for ch in report.checks:
        st = {
            "PASS": "[bold green]PASS[/bold green]",
            "WARN": "[bold yellow]WARN[/bold yellow]",
            "FAIL": "[bold red]FAIL[/bold red]",
        }[ch.status]
        tbl.add_row(st, escape(ch.title), escape(ch.detail))
    console.print(tbl)
    if report.preview_path:
        console.print(f"[cyan]Saved 2x2 Model's-Eye-View contact sheet -> {escape(report.preview_path)}[/cyan]")
    if not report.passed:
        raise typer.Exit(code=2)


@app.command("validate")
def cmd_validate(
    run_path: Annotated[Path, typer.Argument(help="Run folder/file to validate (any supported vlarux format)")],
    ckpt: Annotated[Path | None, typer.Option("--ckpt", help="Optional checkpoint directory to audit")] = None,
    strict: Annotated[bool, typer.Option("--strict", help="Exit with code 2 if any warnings or anomalies are detected")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit machine-readable validation summary as JSON")] = False,
) -> None:
    """Validate an evaluation run or `.vlarux` v1 trace bundle and report format/signal diagnostics."""
    try:
        loaded = load_run_auto(run_path, run_id="validate", checkpoint_path=ckpt)
    except (FileNotFoundError, ValueError, OSError, RuntimeError) as exc:
        _fail_cli(str(exc))
        return

    run = loaded.run
    errors: list[str] = []
    warnings: list[str] = list(run.warnings)
    if run.checkpoint is not None:
        warnings.extend(run.checkpoint.warnings)

    if len(run.episodes) == 0:
        errors.append("Run contains 0 episodes.")

    n_scored = sum(1 for ep in run.episodes if ep.success is not None)
    n_videos = sum(len(ep.cameras) for ep in run.episodes)
    n_with_actions = 0
    n_with_chunks = 0
    n_with_latency = 0
    nan_episodes = 0
    missing_videos = 0

    def _reject_nonstandard_json_constant(token: str) -> None:
        raise ValueError(f"Non-RFC-8259 JSON token '{token}' is not allowed in strict schema validation.")

    for ep in run.episodes:
        for cam in ep.cameras:
            if not Path(cam.video_path).is_file():
                missing_videos += 1
                errors.append(f"Episode '{ep.episode_uid}' camera '{cam.camera_key}' missing video file.")
        try:
            tel = loaded.telemetry(ep.episode_uid)
        except Exception as exc:
            errors.append(f"Episode '{ep.episode_uid}' failed to load telemetry: {exc}")
            continue
        ep_has_nonfinite = False
        if tel.actions:
            n_with_actions += 1
            if any(not math.isfinite(v) for row in tel.actions for v in row):
                ep_has_nonfinite = True
        if tel.states and any(not math.isfinite(v) for row in tel.states for v in row):
            ep_has_nonfinite = True
        if tel.chunks:
            n_with_chunks += 1
            if any(not math.isfinite(v) for ch in tel.chunks for row in ch.chunk for v in row):
                ep_has_nonfinite = True
        if ep_has_nonfinite:
            nan_episodes += 1
        if tel.latencies:
            n_with_latency += 1

    if nan_episodes > 0:
        warnings.append(f"{nan_episodes} episode(s) contain non-finite (NaN/Inf) telemetry values.")

    # Strict RFC 8259 + Pydantic schema validation when input is a `.vlarux` v1 trace bundle
    manifest_file = run_path / "vlarux_manifest.json"
    if manifest_file.is_file():
        try:
            raw_m = json.loads(
                manifest_file.read_text(encoding="utf-8"),
                parse_constant=_reject_nonstandard_json_constant,
            )
            parsed_manifest = VlaruxTraceManifestV1.model_validate(raw_m)
        except Exception as exc:
            errors.append(f"Manifest schema error in vlarux_manifest.json: {exc}")
            parsed_manifest = None

        if parsed_manifest is not None:
            for ep_entry in parsed_manifest.episodes:
                try:
                    ep_dir = safe_resolve_under(run_path, ep_entry.dir)
                except ValueError as exc:
                    errors.append(f"Manifest unsafe episode dir '{ep_entry.dir}': {exc}")
                    continue
                for ckey, rel_mp4 in ep_entry.cameras.items():
                    cam_ok = False
                    try:
                        if safe_resolve_under(ep_dir, rel_mp4).is_file():
                            cam_ok = True
                    except ValueError:
                        pass
                    if not cam_ok:
                        try:
                            if safe_resolve_under(run_path, rel_mp4).is_file():
                                cam_ok = True
                        except ValueError:
                            pass
                    if not cam_ok:
                        missing_videos += 1
                        errors.append(
                            f"Manifest episode '{ep_entry.dir}' camera '{ckey}' references missing or unsafe video '{rel_mp4}'."
                        )
                chunks_f = ep_dir / "chunks.jsonl"
                if chunks_f.is_file():
                    try:
                        chunk_lines = chunks_f.read_text(encoding="utf-8").splitlines()
                    except (OSError, UnicodeDecodeError) as exc:
                        errors.append(f"Failed reading '{ep_entry.dir}/chunks.jsonl': {exc}")
                        continue
                    for line_no, raw_ln in enumerate(chunk_lines, start=1):
                        if not raw_ln.strip():
                            continue
                        try:
                            parsed_ln = json.loads(raw_ln, parse_constant=_reject_nonstandard_json_constant)
                            VlaruxChunkLineV1.model_validate(parsed_ln)
                        except Exception as exc:
                            errors.append(f"Invalid chunk record in '{ep_entry.dir}/chunks.jsonl' line {line_no}: {exc}")
                            break
                elif ep_entry.has_chunks:
                    errors.append(f"Manifest sets has_chunks=true for '{ep_entry.dir}' but chunks.jsonl is missing.")

    passed = len(errors) == 0 and (not strict or len(warnings) == 0)
    summary = {
        "valid": passed,
        "format": run.detected_format.value,
        "tier": run.tier.value,
        "episodes": len(run.episodes),
        "scored_episodes": n_scored,
        "videos": n_videos,
        "missing_videos": missing_videos,
        "episodes_with_actions": n_with_actions,
        "episodes_with_chunks": n_with_chunks,
        "episodes_with_latency": n_with_latency,
        "checkpoint_ecosystem": run.checkpoint.ecosystem if run.checkpoint else None,
        "errors": errors,
        "warnings": warnings,
    }

    if json_output:
        typer.echo(json.dumps(summary, indent=2))
    else:
        status_tag = "[bold green]VALID[/bold green]" if passed else "[bold red]INVALID[/bold red]"
        panel_body = (
            f"Status: {status_tag}  |  Format: [bold cyan]{run.detected_format.value}[/bold cyan]  |  "
            f"Tier: [bold]{run.tier.value}[/bold]\n"
            f"Episodes: [bold]{len(run.episodes)}[/bold] (scored={n_scored}, videos={n_videos})  |  "
            f"Actions={n_with_actions}  |  Chunks={n_with_chunks}  |  Latency={n_with_latency}"
        )
        console.print(Panel(panel_body, title="vlarux validate · Open Trace Diagnostics", border_style="green" if passed else "red"))
        for err in errors:
            console.print(f"  [bold red]ERROR:[/bold red] {escape(err)}")
        for w in warnings:
            console.print(f"  [yellow]WARN:[/yellow] {escape(w)}")

    if not passed:
        raise typer.Exit(code=2)


@app.command("schema")
def cmd_schema(
    target: Annotated[
        SchemaTargetChoice,
        typer.Option("--target", help="Which JSON Schema to print: 'trace' (vlarux_manifest.json), 'chunk' (chunks.jsonl), or 'report' (ComparisonReport)"),
    ] = SchemaTargetChoice.TRACE,
    output: Annotated[Path | None, typer.Option("-o", "--output", help="Optional path to write the JSON Schema file")] = None,
) -> None:
    """Export machine-readable JSON Schema for the `.vlarux` v1 trace format or comparison report."""
    model_map: dict[SchemaTargetChoice, type[BaseModel]] = {
        SchemaTargetChoice.TRACE: VlaruxTraceManifestV1,
        SchemaTargetChoice.CHUNK: VlaruxChunkLineV1,
        SchemaTargetChoice.REPORT: ComparisonReport,
    }
    schema_obj = model_map[target].model_json_schema()
    text = json.dumps(schema_obj, indent=2) + "\n"
    if output is not None:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8")
            console.print(f"[green]Wrote JSON Schema ({target.value}) -> {escape(str(output))}[/green]")
        except OSError as exc:
            _fail_cli(f"Failed to write JSON Schema to '{output}': {exc}")
            return
    else:
        typer.echo(text, nl=False)


@app.command("ckpt-diff")
def cmd_ckpt_diff(
    ckpt_a: Annotated[Path, typer.Argument(help="Baseline checkpoint directory (LeRobot, OpenPI, or GR00T N1.7)")],
    ckpt_b: Annotated[Path, typer.Argument(help="Candidate checkpoint directory to audit against Checkpoint A")],
    label_a: Annotated[str, typer.Option("--label-a", help="Display label for Checkpoint A")] = "Checkpoint A",
    label_b: Annotated[str, typer.Option("--label-b", help="Display label for Checkpoint B")] = "Checkpoint B",
    ci_gate: Annotated[bool, typer.Option("--ci-gate", help="Exit with code 2 if any CRITICAL contract drift is detected")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Emit full machine-readable JSON contract diff")] = False,
) -> None:
    """Zero-torch (~1ms) pre-rollout checkpoint contract & `norm_stats` diff (LeRobot / OpenPI / GR00T)."""
    for p, tag in ((ckpt_a, "Checkpoint A"), (ckpt_b, "Checkpoint B")):
        if not p.exists():
            _fail_cli(f"{tag} path does not exist: {p}")
            return
        if not p.is_dir():
            _fail_cli(f"{tag} must be a checkpoint directory (got file): {p}")
            return
    try:
        ca = inspect_checkpoint(ckpt_a)
        cb = inspect_checkpoint(ckpt_b)
        alerts = _audit_checkpoint_contracts(ca, cb)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        _fail_cli(str(exc))
        return

    def _fmt_opt_int(val: int | None) -> str:
        return str(val) if val is not None else "—"

    crits = [a for a in alerts if a.severity == AlertSeverity.CRITICAL]
    if json_output:
        payload = {
            "label_a": label_a,
            "label_b": label_b,
            "checkpoint_a": ca.model_dump(mode="json"),
            "checkpoint_b": cb.model_dump(mode="json"),
            "alerts": [a.model_dump(mode="json") for a in alerts],
            "critical_count": len(crits),
        }
        typer.echo(json.dumps(sanitize_json_value(payload), indent=2, allow_nan=False))
    else:
        tbl = Table(title=f"vlarux ckpt-diff · {escape(label_a)} vs {escape(label_b)}", show_lines=False)
        tbl.add_column("Contract Field", style="bold")
        tbl.add_column(escape(label_a), style="cyan")
        tbl.add_column(escape(label_b), style="yellow")
        tbl.add_row(
            "ecosystem / policy",
            f"{escape(ca.ecosystem)} / {escape(ca.policy_type) if ca.policy_type else '—'}",
            f"{escape(cb.ecosystem)} / {escape(cb.policy_type) if cb.policy_type else '—'}",
        )
        tbl.add_row("chunk_size (horizon)", _fmt_opt_int(ca.chunk_size), _fmt_opt_int(cb.chunk_size))
        tbl.add_row("n_action_steps", _fmt_opt_int(ca.n_action_steps), _fmt_opt_int(cb.n_action_steps))
        tbl.add_row(
            "action_dim / state_dim",
            f"{_fmt_opt_int(ca.action_dim)} / {_fmt_opt_int(ca.state_dim)}",
            f"{_fmt_opt_int(cb.action_dim)} / {_fmt_opt_int(cb.state_dim)}",
        )
        tbl.add_row(
            "norm_stats keys",
            escape(", ".join(sorted(ca.norm_stats))) if ca.norm_stats else "—",
            escape(", ".join(sorted(cb.norm_stats))) if cb.norm_stats else "—",
        )
        console.print(tbl)

        ckpt_warnings = [f"A: {w}" for w in ca.warnings] + [f"B: {w}" for w in cb.warnings]
        if ckpt_warnings:
            console.print(f"\n[bold]Checkpoint Inspector Warnings ({len(ckpt_warnings)}):[/bold]")
            for w in ckpt_warnings:
                console.print(f"  [yellow]WARN[/yellow] {escape(w)}")

        if alerts:
            console.print(f"\n[bold]Contract Forensic Alerts ({len(alerts)} total):[/bold]")
            for a in alerts:
                tag = "[bold red]CRIT[/bold red]" if a.severity == AlertSeverity.CRITICAL else "[yellow]WARN[/yellow]"
                console.print(f"  {tag} {escape(a.title)} — {escape(a.detail)}")
                if a.remediation:
                    console.print(f"       [cyan]Fix:[/cyan] {escape(a.remediation)}")
        else:
            console.print("\n[bold green]No checkpoint contract or norm_stats drift detected.[/bold green]")

    if ci_gate and crits:
        raise typer.Exit(code=2)


@app.command("demo")
def cmd_demo(
    demo_dir: Annotated[
        Path | None,
        typer.Option("--dir", help="Directory to write demo `.vlarux` runs & checkpoints (defaults to ~/.cache/vlarux/demo_v1)"),
    ] = None,
    host: Annotated[str, typer.Option("--host", help="HTTP bind host")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="HTTP port for local DevTools UI")] = 8765,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not automatically open browser tab")] = False,
    summary_only: Annotated[bool, typer.Option("--summary-only", help="Print terminal regression report and exit")] = False,
    bundle_out: Annotated[Path | None, typer.Option("--bundle-out", help="Optional path to export offline single-file HTML demo")] = None,
    force: Annotated[bool, typer.Option("--force", help="Regenerate demo assets even if cached")] = False,
) -> None:
    """Zero-download 3-second interactive demo: synthesizes dual-cam Tier-1 `.vlarux` runs and launches the oscilloscope."""
    target_dir = demo_dir if demo_dir is not None else (Path.home() / ".cache" / "vlarux" / "demo_v1")
    t0 = time.perf_counter()
    try:
        paths = generate_builtin_demo(target_dir, force=force)
    except (OSError, ValueError, RuntimeError) as exc:
        _fail_cli(f"Failed to prepare demo workspace at '{target_dir}': {exc}")
        return
    console.print(
        f"[dim]Prepared built-in 6-episode Tier-1 demo workspace in {time.perf_counter() - t0:.2f}s -> {escape(str(paths.root))}[/dim]"
    )
    if bundle_out is not None:
        cmd_bundle(
            run_a=paths.run_a,
            run_b=paths.run_b,
            output=bundle_out,
            ckpt_a=paths.ckpt_a,
            ckpt_b=paths.ckpt_b,
            label_a="Demo-Baseline",
            label_b="Demo-Candidate-Regressed",
            max_episodes=6,
        )
        return
    cmd_diff(
        run_a=paths.run_a,
        run_b=paths.run_b,
        ckpt_a=paths.ckpt_a,
        ckpt_b=paths.ckpt_b,
        label_a="Demo-Baseline",
        label_b="Demo-Candidate-Regressed",
        host=host,
        port=port,
        deadline_ms=100.0,
        no_open=no_open,
        summary_only=summary_only,
    )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
