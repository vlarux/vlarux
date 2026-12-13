import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import * as THREE from "three";
import { VlaruxMark } from "../src/components/VlaruxMark";
import { VENDOR_MATRIX } from "../src/data/metrics";
import "./d3.css";

const COLS = 60;
const ROWS = 40;
const TOTAL_INSTANCES = COLS * ROWS;

const KleinKinetic: React.FC = () => {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [plateParallax, setPlateParallax] = useState(0);
  const [onLightSection, setOnLightSection] = useState(false);
  const [email, setEmail] = useState("");
  const [joined, setJoined] = useState(false);
  const archiveRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const onScroll = () => {
      const h = window.innerHeight || 800;
      const p = Math.min(1, Math.max(0, (window.scrollY - h * 0.4) / h));
      setPlateParallax(-18 + p * 36);
      if (archiveRef.current) {
        const rect = archiveRef.current.getBoundingClientRect();
        setOnLightSection(rect.top < 72);
      }
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Three.js Kinetic Engine: 2,400-Instance Sculptural Wave & Champagne-Gold Bifurcation Crest
  useEffect(() => {
    const container = stageRef.current;
    if (!container) return;

    const w0 = container.clientWidth || 1280;
    const h0 = container.clientHeight || 800;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w0, h0);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, w0 / h0, 0.1, 40);
    camera.position.set(-1.35, 1.45, 6.35);
    camera.lookAt(0.55, 0.05, -0.2);

    scene.add(new THREE.AmbientLight(0x3a54c9, 0.9));
    const key = new THREE.DirectionalLight(0xfff5e4, 2.2);
    key.position.set(4.5, 6.2, 4.0);
    scene.add(key);
    const goldRim = new THREE.DirectionalLight(0xf0b96b, 1.45);
    goldRim.position.set(-4.0, 1.8, -3.5);
    scene.add(goldRim);

    const geom = new THREE.BoxGeometry(0.044, 0.64, 0.022);
    const mat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 0.24,
      metalness: 0.52,
    });

    const mesh = new THREE.InstancedMesh(geom, mat, TOTAL_INSTANCES);
    // Initialize instanceColor attribute cleanly before first render
    const initColor = new THREE.Color(0xf5f2eb);
    for (let i = 0; i < TOTAL_INSTANCES; i++) {
      mesh.setColorAt(i, initColor);
    }
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    scene.add(mesh);

    const dummy = new THREE.Object3D();
    const colorGesso = new THREE.Color(0xf5f2eb);
    const colorCobalt = new THREE.Color(0x7c9eff);
    const colorGold = new THREE.Color(0xf5bf72);
    const tmpColor = new THREE.Color();

    let rafId = 0;
    let alive = true;
    const t0 = performance.now();

    const animate = (now: number) => {
      if (!alive) return;
      const t = (now - t0) * 0.001;
      const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const scrollP = Math.min(1, window.scrollY / maxScroll);

      let idx = 0;
      for (let ix = 0; ix < COLS; ix++) {
        const u = ix / (COLS - 1); // 0..1 along x
        const xBase = -2.2 + u * 7.2;

        for (let iz = 0; iz < ROWS; iz++) {
          const v = iz / (ROWS - 1); // 0..1 across ribbon depth
          const zBase = -3.4 + v * 4.9;

          // Travelling wave envelope + graceful mid-air split crest
          const wave = Math.sin(u * 6.2 - t * 1.45 + Math.cos(v * 3.8 + t * 0.55) * 0.9);
          const arch = Math.sin(u * Math.PI) * 0.58 - (v - 0.5) * 0.25;

          const crestCenter = 0.44 + Math.sin(u * 3.6 - t * 0.65) * 0.16 + scrollP * 0.15;
          const distToCrest = Math.abs(v - crestCenter);
          const crestStrength = Math.exp(-distToCrest * distToCrest * 34.0) * smoothStep(0.18, 0.52, u);

          const y = arch + wave * 0.26 + crestStrength * 0.68;
          const x = xBase + Math.sin(v * Math.PI + t * 0.4) * 0.14;
          const z = zBase + crestStrength * (v > crestCenter ? 0.36 : -0.36);

          dummy.position.set(x, y, z);
          dummy.rotation.set(
            wave * 0.65 + crestStrength * 0.55,
            u * 1.4 + t * 0.35 + crestStrength * 0.9,
            (v - 0.5) * 0.65 + wave * 0.48 + crestStrength * 0.72,
          );
          const scaleY = 0.72 + Math.abs(wave) * 0.42 + crestStrength * 0.68;
          dummy.scale.set(1.0, scaleY, 1.0);
          dummy.updateMatrix();
          mesh.setMatrixAt(idx, dummy.matrix);

          // Blend bone gesso -> luminous cobalt tint -> radiant champagne gold along bifurcation ridge
          const skyMix = Math.max(0, 0.45 - wave * 0.45);
          tmpColor.copy(colorGesso).lerp(colorCobalt, skyMix * 0.55);
          if (crestStrength > 0.04) {
            tmpColor.lerp(colorGold, Math.min(1, crestStrength * 1.35));
          }
          mesh.setColorAt(idx, tmpColor);

          idx++;
        }
      }

      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;

      camera.position.x = -1.35 + Math.sin(t * 0.2) * 0.26;
      camera.position.y = 1.45 + scrollP * 0.35;
      camera.lookAt(0.55, 0.05, -0.2);

      renderer.render(scene, camera);
      rafId = requestAnimationFrame(animate);
    };
    rafId = requestAnimationFrame(animate);

    const onResize = () => {
      if (!container) return;
      const w = container.clientWidth || 1280;
      const h = container.clientHeight || 800;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener("resize", onResize);

    return () => {
      alive = false;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      geom.dispose();
      mat.dispose();
      mesh.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode) {
        renderer.domElement.parentNode.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div className="kk-root">
      {/* Minimal corner mark only — top horizon stays unobstructed for pure kinetic sculpture */}
      <a href="#top" className={onLightSection ? "kk-brand on-light" : "kk-brand"}>
        <VlaruxMark size={20} stroke={onLightSection ? "#0B228F" : "#F5F2EB"} accent="#F0B96B" />
        <span>VLARUX</span>
      </a>

      {/* Bottom-Floating Architectural Dock */}
      <nav className="kk-dock" aria-label="Primary navigation">
        <a href="#top">Kinetic</a>
        <a href="#monograph">Monograph</a>
        <a href="#archive">Archive</a>
        <button type="button" className="kk-lang">EN / 中文</button>
      </nav>

      {/* Screen 1: Deep Yves Klein Ultramarine + 2,400-Instance 3D Kinetic Wave */}
      <section id="top" className="kk-hero">
        <div ref={stageRef} className="kk-canvas-stage" aria-hidden="true" />
        <div className="kk-hero-scrim" aria-hidden="true" />

        <div className="kk-hero-content">
          <h1>
            Motion,
            <br />
            made visible.
          </h1>

          <div className="kk-hero-foot">
            <p>
              An intimate window into how embodied machines learn, drift, and recover.
            </p>
            <a href="#archive" className="kk-cta">
              Witness Real Rollouts <span>→</span>
            </a>
          </div>
        </div>
      </section>

      {/* Screen 2: Bold Ultramarine Monograph Exhibition */}
      <section id="monograph" className="kk-monograph">
        <div className="kk-mono-frame">
          <img
            src="/assets/avant_kinetic_cobalt.png"
            alt="Carbon and brushed brass robotic gimbal mechanism against deep ultramarine wall"
            style={{ transform: `translate3d(0, ${plateParallax.toFixed(1)}px, 0) scale(1.06)` }}
          />
        </div>
        <div className="kk-mono-copy">
          <h2>
            Truth lies inside
            <br />
            the trajectory.
          </h2>
          <p>
            Before intuition fails in the physical world, subtle asymmetries ripple through every joint and camera frame.
          </p>
        </div>
      </section>

      {/* Screen 3: 后见真章 — Architectural Shift to Chalk White + Real Archive */}
      <section id="archive" ref={archiveRef} className="kk-archive">
        <div className="kk-archive-head">
          <h2>Verified Embodiment Archive</h2>
          <p>Six real robotics stacks preserved offline in browser — open any trajectory sequence directly.</p>
        </div>

        <div className="kk-list">
          {VENDOR_MATRIX.map((v) => (
            <a key={v.id} href={v.demoHref} className="kk-row">
              <span className="kk-row-vendor">{v.vendor}</span>
              <span className="kk-row-robot">{v.robot}</span>
              <span className="kk-row-go">Open →</span>
            </a>
          ))}
        </div>

        <div className="kk-waitlist">
          <div>
            <h3>Private Studio Preview</h3>
            <p>Apache-2.0 open format. Built for embodied teams worldwide.</p>
          </div>
          <form
            className="kk-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (email.trim()) setJoined(true);
            }}
          >
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="research@robotics-studio.org"
              aria-label="Email address"
            />
            <button type="submit">{joined ? "Registered ✓" : "Join Waitlist"}</button>
          </form>
        </div>

        <footer className="kk-footer">
          <span>VLARUX · Klein Kinetic Edition</span>
          <span>Apache-2.0 · pip install vlarux</span>
        </footer>
      </section>
    </div>
  );
};

function smoothStep(edge0: number, edge1: number, x: number): number {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

createRoot(document.getElementById("root")!).render(<KleinKinetic />);
