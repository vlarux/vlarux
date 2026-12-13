import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import * as THREE from "three";
import { VlaruxMark } from "../src/components/VlaruxMark";
import { VENDOR_MATRIX } from "../src/data/metrics";
import "./d1.css";

const STATIONS = 76;
const RADIAL = 6;
const FILAMENT_COUNT = 28;

interface FilamentState {
  mesh: THREE.Mesh;
  posAttr: THREE.BufferAttribute;
  normAttr: THREE.BufferAttribute;
  laneOffset: number;
  radialSpread: number;
  angle: number;
  baseRadius: number;
  isDiverging: boolean;
  phaseShift: number;
}

function createStudioEnvironment(renderer: THREE.WebGLRenderer): THREE.Texture {
  const pmrem = new THREE.PMREMGenerator(renderer);
  pmrem.compileEquirectangularShader();

  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color(0x0b0a09);

  // Soft warm ivory overhead softbox
  const topBox = new THREE.Mesh(
    new THREE.PlaneGeometry(18, 12),
    new THREE.MeshBasicMaterial({ color: 0xfff3e0, side: THREE.DoubleSide }),
  );
  topBox.position.set(0, 7, 2);
  topBox.rotation.x = Math.PI / 2;
  envScene.add(topBox);

  // Warm champagne-bronze side key strip
  const bronzeStrip = new THREE.Mesh(
    new THREE.PlaneGeometry(14, 7),
    new THREE.MeshBasicMaterial({ color: 0xe7b684, side: THREE.DoubleSide }),
  );
  bronzeStrip.position.set(7.5, 1.5, 4);
  bronzeStrip.lookAt(0, 0, 0);
  envScene.add(bronzeStrip);

  // Cool silver rim reflector for liquid mercury edges
  const coolRim = new THREE.Mesh(
    new THREE.PlaneGeometry(12, 8),
    new THREE.MeshBasicMaterial({ color: 0x99adc4, side: THREE.DoubleSide }),
  );
  coolRim.position.set(-7.5, 2.5, -3);
  coolRim.lookAt(0, 0, 0);
  envScene.add(coolRim);

  // Warm vermilion bounce panel below-right
  const warmBounce = new THREE.Mesh(
    new THREE.PlaneGeometry(10, 6),
    new THREE.MeshBasicMaterial({ color: 0xc9523b, side: THREE.DoubleSide }),
  );
  warmBounce.position.set(3.5, -6, 1);
  warmBounce.lookAt(0, 0, 0);
  envScene.add(warmBounce);

  const rt = pmrem.fromScene(envScene, 0.035);
  pmrem.dispose();
  return rt.texture;
}

function createBokehTexture(): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    const grad = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
    grad.addColorStop(0, "rgba(255, 232, 200, 0.95)");
    grad.addColorStop(0.35, "rgba(214, 169, 122, 0.45)");
    grad.addColorStop(1, "rgba(214, 169, 122, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 64, 64);
  }
  return new THREE.CanvasTexture(canvas);
}

const NocturneMercury: React.FC = () => {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [plateZoom, setPlateZoom] = useState(1.0);
  const [email, setEmail] = useState("");
  const [joined, setJoined] = useState(false);

  // Scroll-scrubbed subtle exhibition scale on Screen 2 photograph
  useEffect(() => {
    const onScroll = () => {
      const h = window.innerHeight || 800;
      const p = Math.min(1, Math.max(0, (window.scrollY - h * 0.45) / (h * 0.9)));
      setPlateZoom(1.0 + p * 0.065);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Three.js E3 Engine: PBR Liquid-Mercury & Champagne-Vermilion Filament Sculpture
  useEffect(() => {
    const container = stageRef.current;
    if (!container) return;

    const w0 = container.clientWidth || 1280;
    const h0 = container.clientHeight || 800;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w0, h0);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.18;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const envTex = createStudioEnvironment(renderer);
    scene.environment = envTex;

    const camera = new THREE.PerspectiveCamera(37, w0 / h0, 0.1, 40);
    camera.position.set(0.1, 0.15, 6.2);
    camera.lookAt(0.35, 0.02, 0);

    // Subtle key & fill lights supplementing studio PMREM reflections
    scene.add(new THREE.AmbientLight(0xf6efe4, 0.25));
    const key = new THREE.DirectionalLight(0xfff1dc, 1.8);
    key.position.set(4.2, 5.0, 5.5);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xd6a97a, 1.3);
    rim.position.set(-4.5, -1.5, 3.0);
    scene.add(rim);

    const platinumMat = new THREE.MeshPhysicalMaterial({
      color: 0xe7e1d7,
      metalness: 0.97,
      roughness: 0.11,
      clearcoat: 1.0,
      clearcoatRoughness: 0.05,
      envMapIntensity: 2.3,
    });

    const vermilionBronzeMat = new THREE.MeshPhysicalMaterial({
      color: 0xd96b4e,
      emissive: 0x260904,
      metalness: 0.92,
      roughness: 0.14,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
      envMapIntensity: 2.35,
    });

    // Shared static triangle index topology for 76-station 6-sided metallic ribbons
    const indices: number[] = [];
    for (let i = 0; i < STATIONS - 1; i++) {
      for (let j = 0; j < RADIAL; j++) {
        const jNext = (j + 1) % RADIAL;
        const a = i * RADIAL + j;
        const b = (i + 1) * RADIAL + j;
        const c = (i + 1) * RADIAL + jNext;
        const d = i * RADIAL + jNext;
        indices.push(a, b, d, b, c, d);
      }
    }

    const sculptureGroup = new THREE.Group();
    scene.add(sculptureGroup);

    const filaments: FilamentState[] = [];
    for (let k = 0; k < FILAMENT_COUNT; k++) {
      const isDiverging = k >= 20;
      const vertCount = STATIONS * RADIAL;
      const positions = new Float32Array(vertCount * 3);
      const normals = new Float32Array(vertCount * 3);

      const geom = new THREE.BufferGeometry();
      const posAttr = new THREE.BufferAttribute(positions, 3);
      const normAttr = new THREE.BufferAttribute(normals, 3);
      posAttr.setUsage(THREE.DynamicDrawUsage);
      normAttr.setUsage(THREE.DynamicDrawUsage);
      geom.setAttribute("position", posAttr);
      geom.setAttribute("normal", normAttr);
      geom.setIndex(indices);

      const mesh = new THREE.Mesh(geom, isDiverging ? vermilionBronzeMat : platinumMat);
      mesh.frustumCulled = false;
      sculptureGroup.add(mesh);

      const angle = (k / FILAMENT_COUNT) * Math.PI * 2 + (k % 3) * 0.4;
      filaments.push({
        mesh,
        posAttr,
        normAttr,
        laneOffset: ((k % 7) - 3) * 0.085,
        radialSpread: 0.09 + (k % 5) * 0.048,
        angle,
        baseRadius: isDiverging ? 0.036 + (k % 3) * 0.008 : 0.042 + (k % 4) * 0.011,
        isDiverging,
        phaseShift: k * 0.29,
      });
    }

    // Subtle warm bokeh motes drifting behind the mercury ribbons
    const MOTE_COUNT = 72;
    const motePositions = new Float32Array(MOTE_COUNT * 3);
    const moteSeeds = new Float32Array(MOTE_COUNT * 2);
    for (let i = 0; i < MOTE_COUNT; i++) {
      motePositions[i * 3] = (Math.random() - 0.35) * 9.5;
      motePositions[i * 3 + 1] = (Math.random() - 0.5) * 4.8;
      motePositions[i * 3 + 2] = -2.8 + Math.random() * 4.2;
      moteSeeds[i * 2] = Math.random() * Math.PI * 2;
      moteSeeds[i * 2 + 1] = 0.2 + Math.random() * 0.5;
    }
    const moteGeo = new THREE.BufferGeometry();
    const motePosAttr = new THREE.BufferAttribute(motePositions, 3);
    moteGeo.setAttribute("position", motePosAttr);
    const bokehTex = createBokehTexture();
    const moteMat = new THREE.PointsMaterial({
      map: bokehTex,
      size: 0.16,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const motes = new THREE.Points(moteGeo, moteMat);
    scene.add(motes);

    // Pre-allocated math vectors so render loop performs zero heap allocations
    const spine = Array.from({ length: STATIONS }, () => new THREE.Vector3());
    const tangent = new THREE.Vector3();
    const normalVec = new THREE.Vector3();
    const binormVec = new THREE.Vector3();
    const upRef = new THREE.Vector3(0, 1, 0);
    const altUp = new THREE.Vector3(0, 0, 1);

    let rafId = 0;
    let alive = true;
    const t0 = performance.now();

    const updateFilament = (f: FilamentState, t: number, scrollP: number) => {
      const splitDrive = 0.88 + Math.sin(t * 0.68 + f.phaseShift * 0.12) * 0.28 + scrollP * 0.42;

      for (let i = 0; i < STATIONS; i++) {
        const s = i / (STATIONS - 1);
        // Sculptural rising S-curve flowing across center-right viewport (kept below top-right nav)
        const x = -3.4 + s * 7.8;
        const archY = Math.sin(s * Math.PI * 1.35 - 0.45) * 0.88 + (s - 0.35) * 0.42 - 0.16;
        const silkWaveY = Math.sin(s * 5.2 - t * 1.35 + f.phaseShift * 0.35) * 0.21 * Math.sin(s * Math.PI);
        const silkWaveZ = Math.cos(s * 4.4 - t * 1.05 + f.phaseShift * 0.4) * 0.48;

        const twist = f.angle + s * 3.8 - t * 0.45;
        let ox = Math.cos(twist) * f.radialSpread * 0.45 + f.laneOffset * 0.3;
        let oy = Math.sin(twist) * f.radialSpread + f.laneOffset;
        let oz = Math.cos(twist + 1.1) * f.radialSpread * 1.15;

        // Core champagne-vermilion stream gracefully splits & curls upward past s=0.42
        if (f.isDiverging && s > 0.40) {
          const d = (s - 0.40) / 0.60;
          const ease = d * d * (3 - 2 * d);
          const curl = Math.sin(d * Math.PI * 0.92);
          oy += ease * 0.92 * splitDrive + curl * 0.22;
          oz += ease * 0.92 * splitDrive;
          ox += curl * 0.22;
        }

        spine[i].set(
          x + ox,
          archY + silkWaveY + oy - 0.08,
          silkWaveZ + oz,
        );
      }

      const posArr = f.posAttr.array as Float32Array;
      const normArr = f.normAttr.array as Float32Array;

      for (let i = 0; i < STATIONS; i++) {
        const s = i / (STATIONS - 1);
        if (i === 0) {
          tangent.subVectors(spine[1], spine[0]);
        } else if (i === STATIONS - 1) {
          tangent.subVectors(spine[i], spine[i - 1]);
        } else {
          tangent.subVectors(spine[i + 1], spine[i - 1]);
        }
        tangent.normalize();

        const ref = Math.abs(tangent.dot(upRef)) > 0.92 ? altUp : upRef;
        normalVec.crossVectors(tangent, ref).normalize();
        binormVec.crossVectors(tangent, normalVec).normalize();

        const taper = Math.pow(Math.sin(Math.max(0.02, s * Math.PI * 0.98 + 0.03)), 0.42);
        const radius = f.baseRadius * taper;

        for (let j = 0; j < RADIAL; j++) {
          const theta = (j / RADIAL) * Math.PI * 2;
          const c = Math.cos(theta);
          const sn = Math.sin(theta);

          const nx = c * normalVec.x + sn * binormVec.x;
          const ny = c * normalVec.y + sn * binormVec.y;
          const nz = c * normalVec.z + sn * binormVec.z;

          const baseIdx = (i * RADIAL + j) * 3;
          posArr[baseIdx] = spine[i].x + nx * radius;
          posArr[baseIdx + 1] = spine[i].y + ny * radius;
          posArr[baseIdx + 2] = spine[i].z + nz * radius;

          normArr[baseIdx] = nx;
          normArr[baseIdx + 1] = ny;
          normArr[baseIdx + 2] = nz;
        }
      }

      f.posAttr.needsUpdate = true;
      f.normAttr.needsUpdate = true;
    };

    const animate = (now: number) => {
      if (!alive) return;
      const t = (now - t0) * 0.001;
      const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const scrollP = Math.min(1, window.scrollY / maxScroll);

      for (let k = 0; k < filaments.length; k++) {
        updateFilament(filaments[k], t, scrollP);
      }

      sculptureGroup.rotation.y = Math.sin(t * 0.24) * 0.11 - scrollP * 0.25;
      sculptureGroup.rotation.x = Math.cos(t * 0.19) * 0.05 + scrollP * 0.12;

      const mArr = motePosAttr.array as Float32Array;
      for (let i = 0; i < MOTE_COUNT; i++) {
        mArr[i * 3 + 1] += Math.sin(t * moteSeeds[i * 2 + 1] + moteSeeds[i * 2]) * 0.0016;
      }
      motePosAttr.needsUpdate = true;

      camera.position.x = 0.1 + Math.sin(t * 0.22) * 0.22;
      camera.position.y = 0.15 + Math.cos(t * 0.18) * 0.10;
      camera.lookAt(0.35, 0.02, 0);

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
      envTex.dispose();
      bokehTex.dispose();
      moteGeo.dispose();
      moteMat.dispose();
      platinumMat.dispose();
      vermilionBronzeMat.dispose();
      filaments.forEach((f) => f.mesh.geometry.dispose());
      renderer.dispose();
      if (renderer.domElement.parentNode) {
        renderer.domElement.parentNode.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div className="nm-root">
      {/* Whisper-quiet transparent navigation */}
      <header className="nm-nav">
        <a href="#top" className="nm-brand">
          <VlaruxMark size={20} stroke="#F5F2EC" accent="#D6A97A" />
          <span>VLARUX</span>
        </a>
        <nav className="nm-links" aria-label="Primary navigation">
          <a href="#vision">Vision</a>
          <a href="#archive">Archive</a>
          <a href="/demos/vlarux_so100_demo.html">Standard</a>
          <button type="button" className="nm-lang">EN / 中文</button>
        </nav>
      </header>

      {/* Screen 1: Full-bleed Liquid-Metal Filament Sculpture + Pure Editorial Hero */}
      <section id="top" className="nm-hero">
        <div ref={stageRef} className="nm-canvas-stage" aria-hidden="true" />
        <div className="nm-scrim" aria-hidden="true" />

        <div className="nm-hero-inner">
          <div className="nm-hero-copy">
            <h1>
              The moment motion
              <br />
              diverges.
            </h1>
            <p className="nm-lead">
              We illuminate the hidden inflection where physical intelligence breaks symmetry.
            </p>
            <a className="nm-cta" href="#archive">
              Explore Archive <span>→</span>
            </a>
          </div>
        </div>
      </section>

      {/* Screen 2: Full-bleed Leica Monochrome Hardware Exhibition */}
      <section id="vision" className="nm-plate-section">
        <div
          className="nm-plate-image"
          style={{ transform: `scale(${plateZoom.toFixed(4)})` }}
          aria-hidden="true"
        />
        <div className="nm-plate-vignette" aria-hidden="true" />
        <div className="nm-plate-copy">
          <h2>
            Silence before contact.
            <br />
            Clarity after.
          </h2>
          <p>
            Before an embodied model enters the physical world, every hesitation leaves a sculptural trace across vision and motion.
          </p>
        </div>
      </section>

      {/* Screen 3: 后见真章 — Quiet Unboxed 6-Vendor Real Archive + Waitlist */}
      <section id="archive" className="nm-archive-section">
        <div className="nm-archive-head">
          <h2>Verified Embodiment Archive</h2>
          <p>Direct real-world policy sequences rendered live in browser without backend lock-in.</p>
        </div>

        <div className="nm-archive-list">
          {VENDOR_MATRIX.map((item) => (
            <a key={item.id} href={item.demoHref} className="nm-archive-row">
              <span className="nm-row-vendor">{item.vendor}</span>
              <span className="nm-row-robot">{item.robot}</span>
              <span className="nm-row-action">Open Sequence →</span>
            </a>
          ))}
        </div>

        <div className="nm-waitlist-row">
          <div>
            <h3>Private Studio Preview</h3>
            <p>Open-standard format in Apache-2.0. Early access for robotics teams.</p>
          </div>
          <form
            className="nm-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (email.trim()) setJoined(true);
            }}
          >
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="studio@robotics.org"
              aria-label="Email address"
            />
            <button type="submit">{joined ? "Requested ✓" : "Join Waitlist"}</button>
          </form>
        </div>

        <footer className="nm-footer">
          <span>VLARUX · Embodied Trajectory Standard</span>
          <span>Apache-2.0 · pip install vlarux</span>
        </footer>
      </section>
    </div>
  );
};

createRoot(document.getElementById("root")!).render(<NocturneMercury />);
