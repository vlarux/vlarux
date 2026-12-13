import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { VlaruxMark } from "../src/components/VlaruxMark";
import { VENDOR_MATRIX } from "../src/data/metrics";
import "./d2.css";

const VERT_SRC = `#version 300 es
in vec2 a_pos;
out vec2 v_uv;
void main() {
  v_uv = a_pos * 0.5 + 0.5;
  gl_Position = vec4(a_pos, 0.0, 1.0);
}`;

const FRAG_SRC = `#version 300 es
precision highp float;
in vec2 v_uv;
out vec4 outColor;

uniform vec2 u_res;
uniform float u_time;
uniform float u_scroll;

float silkHeight(vec2 p, float t) {
  float s = u_scroll * 1.4;
  vec2 q = p;
  q.x += sin(p.y * 1.35 - t * 0.34 + s) * 0.28;
  q.y += cos(p.x * 1.15 + t * 0.28) * 0.24;

  float f1 = sin(q.x * 1.75 - t * 0.42 + q.y * 1.10);
  float f2 = sin(q.x * 2.95 + q.y * 2.15 + t * 0.36 + f1 * 0.65) * 0.52;
  float f3 = cos(q.y * 4.10 - q.x * 1.65 - t * 0.31) * 0.26;
  return (f1 + f2 + f3) * 0.42;
}

float hash12(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}

void main() {
  vec2 aspect = vec2(u_res.x / max(1.0, u_res.y), 1.0);
  vec2 p = (v_uv - 0.5) * aspect;
  float t = u_time;

  float eps = 0.008;
  float h0 = silkHeight(p, t);
  float hx = silkHeight(p + vec2(eps, 0.0), t);
  float hy = silkHeight(p + vec2(0.0, eps), t);

  vec3 N = normalize(vec3((h0 - hx) * 2.35, (h0 - hy) * 2.35, 0.048));
  vec3 L = normalize(vec3(-0.62, 0.76, 0.48));
  vec3 V = vec3(0.0, 0.0, 1.0);
  vec3 H = normalize(L + V);

  float diff = clamp(dot(N, L), 0.0, 1.0);
  float spec = pow(clamp(dot(N, H), 0.0, 1.0), 18.0);
  float fres = pow(1.0 - clamp(dot(N, V), 0.0, 1.0), 2.2);

  // Warm museum palette: sculpted travertine trough -> limestone body -> luminous ivory crest
  vec3 trough = vec3(0.768, 0.724, 0.666);
  vec3 midLimestone = vec3(0.946, 0.928, 0.896);
  vec3 sunlitCrest = vec3(1.0, 0.992, 0.978);

  vec3 col = mix(trough, midLimestone, smoothstep(0.14, 0.82, diff));
  col = mix(col, sunlitCrest, clamp(spec * 0.88 + fres * 0.28, 0.0, 1.0));

  // Fine architectural bifurcation trajectory curves riding gently on the silk folds
  float foldLift = h0 * 0.055;
  float xPhase = p.x;
  float split = smoothstep(-0.12, 0.62, xPhase);
  float waveBase = -0.19 + sin(xPhase * 2.2 - t * 0.48) * 0.032 + foldLift;
  float waveDrift = waveBase + split * (0.14 + 0.045 * sin(t * 0.9 + xPhase * 3.0));

  float dPrimary = abs(p.y - waveBase);
  float dDrift = abs(p.y - waveDrift);
  float linePrimary = smoothstep(0.0045, 0.0012, dPrimary);
  float lineDrift = smoothstep(0.0052, 0.0014, dDrift);

  vec3 antiqueBronze = vec3(0.46, 0.37, 0.29);
  vec3 terracotta = vec3(0.722, 0.290, 0.224);

  col = mix(col, antiqueBronze, linePrimary * 0.65);
  col = mix(col, terracotta, lineDrift * (0.35 + 0.60 * split));

  // Subtle fine-art gallery paper grain
  float grain = (hash12(gl_FragCoord.xy + fract(t) * 19.0) - 0.5) * 0.014;
  col += grain;

  outColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}`;

const AtelierLumiere: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [scrolled, setScrolled] = useState(false);
  const [plateOffset, setPlateOffset] = useState(0);
  const [email, setEmail] = useState("");
  const [joined, setJoined] = useState(false);

  useEffect(() => {
    const onScroll = () => {
      const y = window.scrollY;
      setScrolled(y > 32);
      const h = window.innerHeight || 800;
      const norm = Math.min(1, Math.max(0, (y - h * 0.4) / h));
      setPlateOffset(-24 + norm * 48);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // WebGL2 E4 Engine: Sunlit Architectural Silk & Sculptural Bifurcation Contour
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: false });
    if (!gl) return;

    const compile = (type: number, src: string) => {
      const sh = gl.createShader(type);
      if (!sh) return null;
      gl.shaderSource(sh, src);
      gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
        gl.deleteShader(sh);
        return null;
      }
      return sh;
    };

    const vs = compile(gl.VERTEX_SHADER, VERT_SRC);
    const fs = compile(gl.FRAGMENT_SHADER, FRAG_SRC);
    if (!vs || !fs) return;

    const prog = gl.createProgram();
    if (!prog) return;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;

    const vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);

    const locPos = gl.getAttribLocation(prog, "a_pos");
    const locRes = gl.getUniformLocation(prog, "u_res");
    const locTime = gl.getUniformLocation(prog, "u_time");
    const locScroll = gl.getUniformLocation(prog, "u_scroll");

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = canvas.clientWidth || 1280;
      const h = canvas.clientHeight || 800;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
    };
    resize();
    window.addEventListener("resize", resize);

    let rafId = 0;
    let alive = true;
    const t0 = performance.now();

    const draw = (now: number) => {
      if (!alive) return;
      const t = (now - t0) * 0.001;
      const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const scrollP = Math.min(1, window.scrollY / maxScroll);

      gl.useProgram(prog);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.enableVertexAttribArray(locPos);
      gl.vertexAttribPointer(locPos, 2, gl.FLOAT, false, 0, 0);

      gl.uniform2f(locRes, canvas.width, canvas.height);
      gl.uniform1f(locTime, t);
      gl.uniform1f(locScroll, scrollP);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

      rafId = requestAnimationFrame(draw);
    };
    rafId = requestAnimationFrame(draw);

    return () => {
      alive = false;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resize);
      gl.deleteBuffer(vbo);
      gl.deleteProgram(prog);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
    };
  }, []);

  return (
    <div className="al-root">
      {/* Centered Museum Masthead */}
      <header className={scrolled ? "al-nav scrolled" : "al-nav"}>
        <a href="#archive" className="al-nav-link">Archive</a>
        <a href="#top" className="al-brand">
          <VlaruxMark size={18} stroke="#181614" accent="#B84A39" />
          <span>VLARUX</span>
        </a>
        <button type="button" className="al-nav-lang">EN / 中文</button>
      </header>

      {/* Screen 1: Monumental Centered Gallery Canvas + Sunlit WebGL2 Silk Topography */}
      <section id="top" className="al-hero">
        <canvas ref={canvasRef} className="al-shader" aria-hidden="true" />
        <div className="al-center-halo" aria-hidden="true" />

        <div className="al-hero-center">
          <h1>
            Stillness reveals
            <br />
            the drift.
          </h1>
          <p className="al-lead">
            When physical intuition wavers, every frame leaves an architectural trace.
          </p>
          <a href="#archive" className="al-pill-cta">
            Enter the Archive
          </a>
        </div>
      </section>

      {/* Screen 2: Asymmetric Limestone Exhibition Diptych */}
      <section className="al-diptych">
        <div className="al-diptych-copy">
          <h2>
            Form remembers
            <br />
            what code overlooks.
          </h2>
          <p>
            Behind every graceful motion lives an unbroken dialogue between balance, weight, and sight. We isolate the exact breath where trained behavior parts ways with reality.
          </p>
        </div>
        <div className="al-diptych-frame">
          <img
            src="/assets/gallery_sculpture_daylight.png"
            alt="Architectural gallery plinth displaying minimalist ceramic robotic forearm"
            style={{ transform: `translate3d(0, ${plateOffset.toFixed(1)}px, 0) scale(1.06)` }}
          />
        </div>
      </section>

      {/* Screen 3: 后见真章 — Sunlit Monograph Ledger of Verified Real Vendor Archives */}
      <section id="archive" className="al-archive">
        <div className="al-archive-header">
          <h2>Verified Embodiment Monograph</h2>
          <p>Six real robotics ecosystems preserved offline in browser — open any sequence to inspect the underlying motion directly.</p>
        </div>

        <div className="al-ledger">
          {VENDOR_MATRIX.map((v, i) => (
            <a key={v.id} href={v.demoHref} className="al-ledger-row">
              <span className="al-idx">0{i + 1}</span>
              <span className="al-vendor">{v.vendor}</span>
              <span className="al-robot">{v.robot}</span>
              <span className="al-go">Inspect →</span>
            </a>
          ))}
        </div>

        <div className="al-invitation">
          <div>
            <h3>Join the Private Preview</h3>
            <p>Apache-2.0 open trajectory standard for embodied intelligence.</p>
          </div>
          <form
            className="al-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (email.trim()) setJoined(true);
            }}
          >
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="curator@robotics-lab.org"
              aria-label="Email address"
            />
            <button type="submit">{joined ? "Invited ✓" : "Request Access"}</button>
          </form>
        </div>

        <footer className="al-footer">
          <span>VLARUX · Atelier Edition</span>
          <span>Apache-2.0 · pip install vlarux</span>
        </footer>
      </section>
    </div>
  );
};

createRoot(document.getElementById("root")!).render(<AtelierLumiere />);
