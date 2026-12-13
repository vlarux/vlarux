import React, { useEffect, useRef } from "react";

const VERT = `#version 300 es
in vec2 a_pos;
out vec2 v_uv;
void main() {
  v_uv = a_pos * 0.5 + 0.5;
  gl_Position = vec4(a_pos, 0.0, 1.0);
}`;

const FRAG = `#version 300 es
precision highp float;
in vec2 v_uv;
out vec4 outColor;

uniform sampler2D u_tex;
uniform vec2 u_res;
uniform vec2 u_imgRes;
uniform vec2 u_cam;
uniform float u_time;
uniform float u_scroll;
uniform float u_ready;

vec2 coverUV(vec2 uv, vec2 res, vec2 imgRes) {
  float ca = res.x / max(1.0, res.y);
  float ia = imgRes.x / max(1.0, imgRes.y);
  vec2 s = ca > ia ? vec2(1.0, ia / ca) : vec2(ca / ia, 1.0);
  return clamp((uv - 0.5) * s + vec2(0.485, 0.5), 0.002, 0.998);
}

float luma(vec3 c) {
  return dot(c, vec3(0.299, 0.587, 0.114));
}

void main() {
  vec3 baseBg = vec3(0.0235, 0.0353, 0.0784); // Midnight Klein Void
  if (u_ready < 0.5) {
    outColor = vec4(baseBg, 1.0);
    return;
  }

  vec2 uv0 = coverUV(v_uv, u_res, u_imgRes);
  vec3 raw = texture(u_tex, uv0).rgb;
  float lumC = luma(raw);
  float mask = smoothstep(0.045, 0.36, lumC);
  float blueMask = smoothstep(0.04, 0.28, raw.b - raw.r * 0.72);

  // Silky curl-like fluid flow travelling upward along the 3-DoF Klein-blue kinematic ribbon
  float w1 = sin(v_uv.y * 7.5 - u_time * 1.9 + v_uv.x * 4.2);
  float w2 = cos(v_uv.x * 6.5 + u_time * 1.45 - v_uv.y * 5.0);
  vec2 flow = vec2(w1 * 0.011 + w2 * 0.007, w2 * 0.009 - w1 * 0.005) * (0.28 * mask + 0.85 * blueMask);

  // Subtle 2.5D sculptural parallax + breathing
  vec2 parallax = vec2(
    sin(u_time * 0.78) * 0.012 + u_cam.x * 0.015,
    cos(u_time * 0.64) * 0.009 - u_cam.y * 0.011
  ) * mask;

  vec2 uv = clamp(uv0 - flow - parallax, 0.002, 0.998);
  vec3 col = texture(u_tex, uv).rgb;

  // Estimate pleated silk & silver gimbal normal for flowing luminous sheen
  vec2 texel = 1.6 / max(u_imgRes, vec2(1.0));
  float lL = luma(texture(u_tex, uv - vec2(texel.x, 0.0)).rgb);
  float lR = luma(texture(u_tex, uv + vec2(texel.x, 0.0)).rgb);
  float lD = luma(texture(u_tex, uv - vec2(0.0, texel.y)).rgb);
  float lU = luma(texture(u_tex, uv + vec2(0.0, texel.y)).rgb);
  vec3 norm = normalize(vec3((lL - lR) * 4.2, (lD - lU) * 4.2, 1.0));

  // Travelling fluid Klein-blue neural impulse gliding continuously up the kinematic chain
  float wavePos = fract(u_time * 0.26 + u_scroll * 0.35);
  float impulse = exp(-pow((v_uv.y - wavePos) * 3.8, 2.0));
  float impulse2 = exp(-pow((v_uv.y - fract(wavePos + 0.5)) * 4.6, 2.0)) * 0.55;
  float totalFlow = (impulse + impulse2) * mask;

  // Soft moving studio reflection across the brushed silver concentric rings
  vec2 lightPos = vec2(0.68 + sin(u_time * 1.05) * 0.22, 0.52 + cos(u_time * 0.85) * 0.24);
  float spec = pow(max(0.0, dot(norm, normalize(vec3(lightPos - v_uv, 0.45)))), 12.0);

  col += vec3(0.24, 0.48, 1.0) * totalFlow * 0.52;
  col += vec3(0.76, 0.86, 1.0) * spec * 0.42 * mask;

  // Match corner dark tone seamlessly into Midnight Klein void
  vec3 cornerBg = texture(u_tex, vec2(0.04, 0.94)).rgb;
  col = max(col - cornerBg + baseBg, vec3(0.0));
  float leftMask = smoothstep(0.18, 0.42, v_uv.x);
  col = mix(baseBg, col, 0.42 + 0.58 * leftMask);
  col = mix(col, baseBg, clamp(u_scroll * 1.65, 0.0, 0.92));

  outColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}`;

interface FluidRibbonHeroProps {
  onTelemetry?: (deg: number, frame: number) => void;
}

export const FluidRibbonHero: React.FC<FluidRibbonHeroProps> = ({ onTelemetry }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const telRef = useRef(onTelemetry);
  telRef.current = onTelemetry;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", { antialias: false, alpha: false });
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
    const vs = compile(gl.VERTEX_SHADER, VERT);
    const fs = compile(gl.FRAGMENT_SHADER, FRAG);
    if (!vs || !fs) return;
    const prog = gl.createProgram();
    if (!prog) return;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "a_pos");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);

    let imgW = 1920;
    let imgH = 1080;
    let ready = 0;

    const uTex = gl.getUniformLocation(prog, "u_tex");
    const uRes = gl.getUniformLocation(prog, "u_res");
    const uImgRes = gl.getUniformLocation(prog, "u_imgRes");
    const uCam = gl.getUniformLocation(prog, "u_cam");
    const uTime = gl.getUniformLocation(prog, "u_time");
    const uScroll = gl.getUniformLocation(prog, "u_scroll");
    const uReady = gl.getUniformLocation(prog, "u_ready");

    let pointerX = 0;
    let pointerY = 0;
    const onMove = (e: PointerEvent) => {
      pointerX = (e.clientX / Math.max(1, window.innerWidth) - 0.5) * 2;
      pointerY = (e.clientY / Math.max(1, window.innerHeight) - 0.5) * 2;
    };
    window.addEventListener("pointermove", onMove, { passive: true });

    let w = 1;
    let h = 1;
    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(1, Math.floor(canvas.clientWidth * dpr));
      h = Math.max(1, Math.floor(canvas.clientHeight * dpr));
      canvas.width = w;
      canvas.height = h;
      gl.viewport(0, 0, w, h);
    };
    resize();
    window.addEventListener("resize", resize);

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let lastTick = 0;
    const t0 = performance.now();

    const drawFrame = (now: number) => {
      const t = reduceMotion ? 1.65 : (now - t0) * 0.001;
      const vh = Math.max(1, window.innerHeight);
      const scrollP = Math.min(1, Math.max(0, window.scrollY / (vh * 1.15)));

      gl.useProgram(prog);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.uniform1i(uTex, 0);
      gl.uniform2f(uRes, w, h);
      gl.uniform2f(uImgRes, imgW, imgH);
      gl.uniform2f(uCam, pointerX, pointerY);
      gl.uniform1f(uTime, t);
      gl.uniform1f(uScroll, scrollP);
      gl.uniform1f(uReady, ready);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

      if (!reduceMotion && now - lastTick > 160) {
        lastTick = now;
        const phase = (t * 0.24 + scrollP * 0.35) % 1;
        const deg = Math.round(14 + Math.abs(Math.sin(t * 0.9)) * 12);
        const frame = Math.round(phase * 95);
        telRef.current?.(deg, frame);
      }
    };

    const img = new Image();
    img.src = "/assets/hero/fluid-ribbon.jpg";
    img.onload = () => {
      imgW = img.naturalWidth || 1920;
      imgH = img.naturalHeight || 1080;
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, img);
      ready = 1;
      if (reduceMotion) drawFrame(performance.now());
    };

    const loop = (now: number) => {
      drawFrame(now);
      if (!reduceMotion) raf = requestAnimationFrame(loop);
    };

    const onScrollReduce = () => {
      if (reduceMotion) drawFrame(performance.now());
    };
    if (reduceMotion) {
      drawFrame(performance.now());
      window.addEventListener("scroll", onScrollReduce, { passive: true });
    } else {
      raf = requestAnimationFrame(loop);
    }

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("resize", resize);
      window.removeEventListener("scroll", onScrollReduce);
      gl.deleteTexture(tex);
      gl.deleteBuffer(buf);
      gl.deleteProgram(prog);
    };
  }, []);

  return <canvas ref={canvasRef} className="vx-hero-canvas" aria-hidden="true" />;
};
