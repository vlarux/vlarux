import React, { useEffect, useRef } from "react";

// Pass 1: Full-screen WebGL2 3D Depth-Map Parallax + Volumetric Klein Light Shafts + Lens Chromatic Dispersion + Film Grain
const BG_VERT = `#version 300 es
in vec2 a_pos;
out vec2 v_uv;
void main() {
  v_uv = a_pos * 0.5 + 0.5;
  gl_Position = vec4(a_pos, 0.0, 1.0);
}`;

const BG_FRAG = `#version 300 es
precision highp float;
in vec2 v_uv;
out vec4 outColor;

uniform sampler2D u_photo;
uniform sampler2D u_depth;
uniform vec2 u_res;
uniform vec2 u_imgRes;
uniform vec2 u_cam;
uniform float u_time;
uniform float u_scroll;
uniform float u_chroma;

vec2 coverUv(vec2 uv) {
  float viewAspect = u_res.x / max(1.0, u_res.y);
  float imgAspect = u_imgRes.x / max(1.0, u_imgRes.y);
  vec2 scale = vec2(1.0);
  if (viewAspect > imgAspect) {
    scale.y = imgAspect / viewAspect;
  } else {
    scale.x = viewAspect / imgAspect;
  }
  // Keep ceramic robotic hand framed gracefully on narrow portrait viewports
  float anchorX = viewAspect < 1.0 ? 0.62 : 0.5;
  vec2 centered = (uv - vec2(anchorX, 0.5)) * scale + vec2(anchorX, 0.5);
  // Subtle scroll push-in zoom
  float zoom = 1.04 + u_scroll * 0.075;
  return (centered - 0.5) / zoom + 0.5;
}

float hash12(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}

void main() {
  vec2 baseUv = coverUv(vec2(v_uv.x, 1.0 - v_uv.y));
  float depth = texture(u_depth, clamp(baseUv, 0.002, 0.998)).r;

  // Bounded 3D depth parallax offset (silky cinema perspective glide with zero edge tearing)
  vec2 parallax = u_cam * (depth - 0.38) * vec2(0.026, 0.018);
  vec2 uv = clamp(baseUv + parallax, 0.004, 0.996);

  // Velocity-coupled physical camera lens chromatic dispersion (razor sharp at rest, blooms on motion)
  vec2 disp = vec2(0.0004 + u_chroma * 0.0046, u_chroma * 0.0016) * (0.35 + depth);
  float r = texture(u_photo, clamp(uv + disp, 0.002, 0.998)).r;
  float g = texture(u_photo, uv).g;
  float b = texture(u_photo, clamp(uv - disp, 0.002, 0.998)).b;
  vec3 col = vec3(r, g, b);

  // Diagonal architectural Yves Klein cobalt & warm champagne volumetric light shafts
  vec2 p = v_uv;
  float diag1 = p.x * 0.78 - p.y * 0.62;
  float drift1 = sin(u_time * 0.95) * 0.16 + u_cam.x * 0.05;
  float beam1 = exp(-pow((diag1 - (0.14 + drift1)) / 0.23, 2.0));
  float beam2 = exp(-pow((diag1 - (0.36 - drift1 * 0.85)) / 0.19, 2.0));
  float shimmer = 0.72 + 0.28 * sin(u_time * 1.45 + p.x * 4.5 - p.y * 2.8);

  vec3 cobaltBeam = vec3(0.11, 0.28, 0.94);
  vec3 champagneRim = vec3(0.92, 0.74, 0.45);

  // Volumetric shaft blooms softly behind/across background and rims foreground edges
  col += cobaltBeam * beam1 * (0.38 - depth * 0.10) * shimmer;
  col += champagneRim * beam2 * (0.09 + depth * 0.11) * (0.65 + 0.35 * cos(u_time * 1.1));

  // Deep shadow ultramarine left scrim keeps monumental typography effortlessly crisp
  float leftScrim = smoothstep(0.56, 0.06, p.x);
  vec3 shadowVoid = vec3(0.016, 0.039, 0.141);
  col = mix(col, shadowVoid, leftScrim * 0.58);

  // Soft cinematic optical vignette
  float dist = length((p - vec2(0.54, 0.5)) * vec2(1.15, 1.0));
  col *= 1.0 - smoothstep(0.48, 1.12, dist) * 0.42;

  // Fine 35mm cinema grain
  float grain = (hash12(gl_FragCoord.xy + fract(u_time * 13.0) * 97.0) - 0.5) * 0.018;
  col += grain;

  outColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}`;

// Pass 2A: Synchronized True-3D Projected Optical Trajectory Ribbon & Machined Aperture Ring
const LINE_VERT = `#version 300 es
in vec3 a_pos;
in float a_t;
uniform mat4 u_mvp;
out float v_t;
out float v_depth;
void main() {
  v_t = a_t;
  vec4 clip = u_mvp * vec4(a_pos, 1.0);
  v_depth = clip.w;
  gl_Position = clip;
}`;

const LINE_FRAG = `#version 300 es
precision highp float;
in float v_t;
in float v_depth;
out vec4 outColor;

uniform vec3 u_color;
uniform float u_alpha;
uniform float u_time;
uniform float u_pulseSpeed;

void main() {
  float endFade = smoothstep(0.0, 0.10, v_t) * smoothstep(1.0, 0.88, v_t);
  float pulse = 0.58 + 0.42 * exp(-pow(fract(v_t - u_time * u_pulseSpeed) - 0.5, 2.0) * 26.0);
  float depthAtten = clamp(4.8 / max(1.0, v_depth), 0.35, 1.0);
  float a = u_alpha * endFade * pulse * depthAtten;
  outColor = vec4(u_color * (0.85 + 0.45 * pulse), a);
}`;

// Pass 2B: Synchronized 3D Depth-of-Field Bokeh Optical Particles
const PT_VERT = `#version 300 es
in vec3 a_pos;
in float a_seed;
uniform mat4 u_mvp;
uniform float u_time;
uniform float u_dpr;
out float v_alpha;
out float v_warm;
void main() {
  vec3 p = a_pos;
  p.y += sin(u_time * (0.45 + fract(a_seed * 7.1) * 0.55) + a_seed * 6.2831) * 0.12;
  p.x += cos(u_time * 0.35 + a_seed * 12.0) * 0.08;
  vec4 clip = u_mvp * vec4(p, 1.0);
  float d = max(0.8, clip.w);
  gl_Position = clip;
  gl_PointSize = clamp((20.0 + fract(a_seed * 3.7) * 28.0) * u_dpr / d, 2.5, 32.0);
  v_warm = step(0.55, fract(a_seed * 5.3));
  v_alpha = (0.24 + 0.42 * (0.5 + 0.5 * sin(u_time * 1.65 + a_seed * 19.0))) * clamp(4.6 / d, 0.3, 1.0);
}`;

const PT_FRAG = `#version 300 es
precision highp float;
in float v_alpha;
in float v_warm;
out vec4 outColor;
void main() {
  vec2 c = gl_PointCoord - 0.5;
  float r = length(c) * 2.0;
  if (r > 1.0) discard;
  float glow = pow(1.0 - r, 2.2);
  vec3 col = mix(vec3(0.45, 0.66, 1.0), vec3(0.94, 0.78, 0.52), v_warm);
  outColor = vec4(col, glow * v_alpha);
}`;

function compileProgram(gl: WebGL2RenderingContext, vsSrc: string, fsSrc: string): WebGLProgram | null {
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
  const vs = compile(gl.VERTEX_SHADER, vsSrc);
  const fs = compile(gl.FRAGMENT_SHADER, fsSrc);
  if (!vs || !fs) return null;
  const prog = gl.createProgram();
  if (!prog) return null;
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    gl.deleteProgram(prog);
    return null;
  }
  return prog;
}

function makePerspective(fovRad: number, aspect: number, near: number, far: number): Float32Array {
  const f = 1.0 / Math.tan(fovRad / 2);
  const nf = 1 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, 2 * far * near * nf, 0,
  ]);
}

function makeLookAt(eye: [number, number, number], target: [number, number, number]): Float32Array {
  let zx = eye[0] - target[0];
  let zy = eye[1] - target[1];
  let zz = eye[2] - target[2];
  const zLen = Math.hypot(zx, zy, zz) || 1;
  zx /= zLen; zy /= zLen; zz /= zLen;

  // up = (0, 1, 0)
  let xx = zz;
  let xy = 0;
  let xz = -zx;
  const xLen = Math.hypot(xx, xy, xz) || 1;
  xx /= xLen; xy /= xLen; xz /= xLen;

  const yx = zy * xz - zz * xy;
  const yy = zz * xx - zx * xz;
  const yz = zx * xy - zy * xx;

  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
    1,
  ]);
}

function multiplyMat4(a: Float32Array, b: Float32Array): Float32Array {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      out[col * 4 + row] =
        a[0 * 4 + row] * b[col * 4 + 0] +
        a[1 * 4 + row] * b[col * 4 + 1] +
        a[2 * 4 + row] * b[col * 4 + 2] +
        a[3 * 4 + row] * b[col * 4 + 3];
    }
  }
  return out;
}

function smoothStep(edge0: number, edge1: number, x: number): number {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

const ARC_SAMPLES = 72;
const RING_SAMPLES = 64;
const PARTICLE_COUNT = 92;

/**
 * Unified WebGL2 Cinema Hero:
 * - Layer 0 SSR poster guarantees instant visual completeness with zero opacity:0.
 * - Pass 1 renders 3D depth-map parallax, volumetric Klein light shafts, lens dispersion & film grain.
 * - Pass 2 renders a synchronized true-3D kinematic trajectory bifurcation arc, 1 delicate optical focal ring,
 *   and 92 depth-of-field 3D bokeh particles sharing the exact same 3D camera.
 */
export const CinemaHeroCanvas: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, powerPreference: "high-performance" });
    if (!gl) return;

    const bgProg = compileProgram(gl, BG_VERT, BG_FRAG);
    const lineProg = compileProgram(gl, LINE_VERT, LINE_FRAG);
    const ptProg = compileProgram(gl, PT_VERT, PT_FRAG);
    if (!bgProg || !lineProg || !ptProg) return;

    // Quad VBO for Pass 1
    const quadVbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, quadVbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);

    // Dynamic 3D ribbon VBOs for Pass 2 (x, y, z, t per vertex)
    const arcAVbo = gl.createBuffer();
    const arcBVbo = gl.createBuffer();
    const ringVbo = gl.createBuffer();
    const arcAData = new Float32Array(ARC_SAMPLES * 2 * 4);
    const arcBData = new Float32Array(ARC_SAMPLES * 2 * 4);
    const ringData = new Float32Array((RING_SAMPLES + 1) * 2 * 4);

    // Static 3D bokeh particles (x, y, z, seed)
    const ptData = new Float32Array(PARTICLE_COUNT * 4);
    for (let i = 0; i < PARTICLE_COUNT; i++) {
      const u = (i * 0.6180339887) % 1;
      const v = ((i * 0.3819660113) + 0.17) % 1;
      const w = ((i * 0.7548776662) + 0.31) % 1;
      ptData[i * 4 + 0] = -2.8 + u * 6.2;
      ptData[i * 4 + 1] = -1.6 + v * 3.4;
      ptData[i * 4 + 2] = -2.2 + w * 3.2;
      ptData[i * 4 + 3] = (i + 1) / PARTICLE_COUNT;
    }
    const ptVbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, ptVbo);
    gl.bufferData(gl.ARRAY_BUFFER, ptData, gl.STATIC_DRAW);

    const createTex = () => {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      // 1x1 deep ultramarine placeholder before decode completes
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([4, 10, 36, 255]));
      return tex;
    };

    const photoTex = createTex();
    const depthTex = createTex();
    let imgW = 1344;
    let imgH = 756;
    let loadedCount = 0;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let alive = true;
    let rafId = 0;

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.75);
      const w = canvas.clientWidth || 1280;
      const h = canvas.clientHeight || 800;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
    };
    resize();
    window.addEventListener("resize", resize);

    let targetMX = 0;
    let targetMY = 0;
    let smoothMX = 0;
    let smoothMY = 0;
    let chromaVel = 0;
    let lastScrollY = window.scrollY;

    const onMove = (e: MouseEvent) => {
      const w = window.innerWidth || 1280;
      const h = window.innerHeight || 800;
      const nx = (e.clientX / w - 0.5) * 2;
      const ny = (e.clientY / h - 0.5) * 2;
      chromaVel = Math.min(1.0, chromaVel + Math.hypot(nx - targetMX, ny - targetMY) * 0.9);
      targetMX = nx;
      targetMY = ny;
    };
    window.addEventListener("mousemove", onMove, { passive: true });

    const bgLoc = {
      pos: gl.getAttribLocation(bgProg, "a_pos"),
      photo: gl.getUniformLocation(bgProg, "u_photo"),
      depth: gl.getUniformLocation(bgProg, "u_depth"),
      res: gl.getUniformLocation(bgProg, "u_res"),
      imgRes: gl.getUniformLocation(bgProg, "u_imgRes"),
      cam: gl.getUniformLocation(bgProg, "u_cam"),
      time: gl.getUniformLocation(bgProg, "u_time"),
      scroll: gl.getUniformLocation(bgProg, "u_scroll"),
      chroma: gl.getUniformLocation(bgProg, "u_chroma"),
    };

    const lineLoc = {
      pos: gl.getAttribLocation(lineProg, "a_pos"),
      t: gl.getAttribLocation(lineProg, "a_t"),
      mvp: gl.getUniformLocation(lineProg, "u_mvp"),
      color: gl.getUniformLocation(lineProg, "u_color"),
      alpha: gl.getUniformLocation(lineProg, "u_alpha"),
      time: gl.getUniformLocation(lineProg, "u_time"),
      speed: gl.getUniformLocation(lineProg, "u_pulseSpeed"),
    };

    const ptLoc = {
      pos: gl.getAttribLocation(ptProg, "a_pos"),
      seed: gl.getAttribLocation(ptProg, "a_seed"),
      mvp: gl.getUniformLocation(ptProg, "u_mvp"),
      time: gl.getUniformLocation(ptProg, "u_time"),
      dpr: gl.getUniformLocation(ptProg, "u_dpr"),
    };

    const fillRibbon = (
      out: Float32Array,
      count: number,
      width: number,
      evalPt: (s: number) => [number, number, number],
    ) => {
      for (let i = 0; i < count; i++) {
        const s = i / (count - 1);
        const [x, y, z] = evalPt(s);
        const halfW = width * (0.45 + 0.55 * Math.sin(s * Math.PI));
        const base = i * 8;
        out[base + 0] = x;
        out[base + 1] = y - halfW;
        out[base + 2] = z;
        out[base + 3] = s;
        out[base + 4] = x;
        out[base + 5] = y + halfW;
        out[base + 6] = z;
        out[base + 7] = s;
      }
    };

    const drawRibbon = (vbo: WebGLBuffer | null, data: Float32Array, mvp: Float32Array, rgb: [number, number, number], alpha: number, t: number, speed: number) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
      gl.enableVertexAttribArray(lineLoc.pos);
      gl.vertexAttribPointer(lineLoc.pos, 3, gl.FLOAT, false, 16, 0);
      gl.enableVertexAttribArray(lineLoc.t);
      gl.vertexAttribPointer(lineLoc.t, 1, gl.FLOAT, false, 16, 12);
      gl.uniformMatrix4fv(lineLoc.mvp, false, mvp);
      gl.uniform3f(lineLoc.color, rgb[0], rgb[1], rgb[2]);
      gl.uniform1f(lineLoc.alpha, alpha);
      gl.uniform1f(lineLoc.time, t);
      gl.uniform1f(lineLoc.speed, speed);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, data.length / 4);
    };

    const renderFrame = (t: number) => {
      const h = window.innerHeight || 800;
      const scrollNorm = Math.min(1, Math.max(0, window.scrollY / h));
      const scrollDelta = Math.abs(window.scrollY - lastScrollY) / 140;
      lastScrollY = window.scrollY;
      chromaVel = Math.min(1.0, chromaVel * 0.90 + scrollDelta * 0.35);

      smoothMX += (targetMX - smoothMX) * 0.06;
      smoothMY += (targetMY - smoothMY) * 0.06;

      // Smooth autonomous cinema camera breathing layered with mouse parallax
      const camX = smoothMX * 0.65 + Math.sin(t * 0.88) * 0.66;
      const camY = -smoothMY * 0.48 + Math.cos(t * 0.70) * 0.44;

      gl.disable(gl.DEPTH_TEST);
      gl.disable(gl.BLEND);

      // PASS 1: 3D Depth-Map Parallax + Volumetric Klein Light Shafts + Lens Dispersion
      gl.useProgram(bgProg);
      gl.bindBuffer(gl.ARRAY_BUFFER, quadVbo);
      gl.enableVertexAttribArray(bgLoc.pos);
      gl.vertexAttribPointer(bgLoc.pos, 2, gl.FLOAT, false, 0, 0);

      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, photoTex);
      gl.uniform1i(bgLoc.photo, 0);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, depthTex);
      gl.uniform1i(bgLoc.depth, 1);

      gl.uniform2f(bgLoc.res, canvas.width, canvas.height);
      gl.uniform2f(bgLoc.imgRes, imgW, imgH);
      gl.uniform2f(bgLoc.cam, camX, camY);
      gl.uniform1f(bgLoc.time, t);
      gl.uniform1f(bgLoc.scroll, scrollNorm);
      gl.uniform1f(bgLoc.chroma, chromaVel);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

      // PASS 2: Synchronized True-3D Spatial Optical Trajectory Arc + Delicate Optical Focal Ring + 3D Bokeh
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);

      const aspect = canvas.width / Math.max(1, canvas.height);
      const proj = makePerspective((38 * Math.PI) / 180, aspect, 0.1, 30);
      const eye: [number, number, number] = [camX * 0.42, camY * 0.28, 4.4 - scrollNorm * 0.55];
      const view = makeLookAt(eye, [0.1, 0.05, 0]);
      const mvp = multiplyMat4(proj, view);

      const splitDrive = 0.85 + Math.sin(t * 1.15) * 0.32 + scrollNorm * 0.45;

      // Primary satin-platinum kinematic reach arc emerging gracefully from the robotic hand fingertips
      fillRibbon(arcAData, ARC_SAMPLES, 0.011, (s) => {
        const x = 0.85 - s * 2.15;
        const y = -0.18 + Math.sin(s * Math.PI * 0.92 + 0.12) * 0.62 + Math.sin(s * 5.0 - t * 1.15) * 0.045;
        const z = 0.35 - s * 0.95 + Math.cos(s * 3.4 - t * 0.8) * 0.18;
        return [x, y, z];
      });

      // Champagne-gold diverging bifurcation trajectory peeling away cleanly past mid-reach
      fillRibbon(arcBData, ARC_SAMPLES, 0.0095, (s) => {
        const x = 0.85 - s * 2.15;
        const baseY = -0.18 + Math.sin(s * Math.PI * 0.92 + 0.12) * 0.62 + Math.sin(s * 5.0 - t * 1.15) * 0.045;
        const baseZ = 0.35 - s * 0.95 + Math.cos(s * 3.4 - t * 0.8) * 0.18;
        const d = s > 0.34 ? (s - 0.34) / 0.66 : 0;
        const ease = smoothStep(0, 1, d);
        return [x - ease * 0.16, baseY + ease * 0.46 * splitDrive, baseZ + ease * 0.42 * splitDrive];
      });

      // Single perspective-tilted 3D optical calibration focal ring orbiting around the grasp inflection point
      const cx = 0.08;
      const cy = 0.34 + Math.sin(t * 0.65) * 0.03;
      const cz = 0.05;
      const ringR = 0.24;
      const tiltA = 0.55 + Math.sin(t * 0.42) * 0.14;
      const spin = t * 0.28;
      for (let i = 0; i <= RING_SAMPLES; i++) {
        const s = i / RING_SAMPLES;
        const ang = s * Math.PI * 2 + spin;
        const rx = Math.cos(ang) * ringR;
        const ry = Math.sin(ang) * ringR;
        const py = ry * Math.cos(tiltA);
        const pz = ry * Math.sin(tiltA);
        const thick = 0.0045;
        const base = i * 8;
        ringData[base + 0] = cx + rx * (1 - thick * 4);
        ringData[base + 1] = cy + py * (1 - thick * 4);
        ringData[base + 2] = cz + pz;
        ringData[base + 3] = s;
        ringData[base + 4] = cx + rx * (1 + thick * 4);
        ringData[base + 5] = cy + py * (1 + thick * 4);
        ringData[base + 6] = cz + pz;
        ringData[base + 7] = s;
      }

      gl.useProgram(lineProg);
      drawRibbon(arcAVbo, arcAData, mvp, [0.95, 0.94, 0.91], 0.72, t, 0.26);
      drawRibbon(arcBVbo, arcBData, mvp, [0.94, 0.75, 0.46], 0.85, t, 0.34);
      drawRibbon(ringVbo, ringData, mvp, [0.91, 0.72, 0.45], 0.56, t, 0.16);

      // 3D Depth-of-Field Bokeh Optical Particles
      gl.useProgram(ptProg);
      gl.bindBuffer(gl.ARRAY_BUFFER, ptVbo);
      gl.enableVertexAttribArray(ptLoc.pos);
      gl.vertexAttribPointer(ptLoc.pos, 3, gl.FLOAT, false, 16, 0);
      gl.enableVertexAttribArray(ptLoc.seed);
      gl.vertexAttribPointer(ptLoc.seed, 1, gl.FLOAT, false, 16, 12);
      gl.uniformMatrix4fv(ptLoc.mvp, false, mvp);
      gl.uniform1f(ptLoc.time, t);
      gl.uniform1f(ptLoc.dpr, Math.min(window.devicePixelRatio || 1, 1.75));
      gl.drawArrays(gl.POINTS, 0, PARTICLE_COUNT);
    };

    const t0 = performance.now();
    const startLoopIfReady = () => {
      if (!alive || loadedCount < 2) return;
      if (reduceMotion) {
        renderFrame(1.2);
      } else {
        const tick = (now: number) => {
          if (!alive) return;
          renderFrame((now - t0) * 0.001);
          rafId = requestAnimationFrame(tick);
        };
        rafId = requestAnimationFrame(tick);
      }
    };

    const loadTex = (url: string, tex: WebGLTexture | null, isPhoto: boolean) => {
      const img = new Image();
      img.decoding = "async";
      img.onload = () => {
        if (!alive || !tex) return;
        if (isPhoto) {
          imgW = img.naturalWidth || 1344;
          imgH = img.naturalHeight || 756;
        }
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
        loadedCount++;
        startLoopIfReady();
      };
      img.src = url;
    };

    loadTex("/assets/hero_klein_cinema.png", photoTex, true);
    loadTex("/assets/hero_klein_depth.png", depthTex, false);

    return () => {
      alive = false;
      cancelAnimationFrame(rafId);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("resize", resize);
      gl.deleteBuffer(quadVbo);
      gl.deleteBuffer(arcAVbo);
      gl.deleteBuffer(arcBVbo);
      gl.deleteBuffer(ringVbo);
      gl.deleteBuffer(ptVbo);
      gl.deleteTexture(photoTex);
      gl.deleteTexture(depthTex);
      gl.deleteProgram(bgProg);
      gl.deleteProgram(lineProg);
      gl.deleteProgram(ptProg);
    };
  }, []);

  return (
    <div className="kk-cinema-stage" aria-hidden="true">
      <img src="/assets/hero_klein_cinema.png" alt="" className="kk-hero-poster" />
      <canvas ref={canvasRef} className="kk-hero-webgl" />
    </div>
  );
};
