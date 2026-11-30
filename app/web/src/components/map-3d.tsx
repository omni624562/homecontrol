// 立體的家中地圖：用平面地圖的資料（區域、牆、門窗、家具、裝置、人）直接長出來，不用另外畫模型。
// three.js 很大，這個檔案只在切到「立體」時才載入（map.tsx 用 lazy）。
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { AP_Z, CEIL, DEV_Z, DOOR_H, FWIN_H, OBJ_KINDS, WALL_T, objLit, WIN_H, WIN_Z, inRoom, roomPts, wallDoors, type Floorplan, type FpObj, type MapDev, type MapLink } from "@/lib/map-model";
import { covColor, type CoverCell } from "@/lib/coverage";
import type { MapPerson } from "@/components/map-canvas";
import { castActive, type CastDev, type Plug } from "@/lib/types";
import { Segmented } from "@/components/schedule-bits";

const LOW = 1.0;
const LAMP_KINDS = new Set(["lamp", "uplamp", "desklamp", "downlight", "striplight"]);
// 色溫：黃光、自然光、白光
const CCT: Record<string, number> = { warm: 0xffcf8a, neutral: 0xfff0d8, cool: 0xe4eeff };
const store = { get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* 私密視窗 */ } } };
const nowMin = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes(); };

// 主題色（Tailwind 的 oklch three.js 看不懂）：畫到畫布上再讀回 RGB
function cssColor(name: string, alpha = 1): THREE.Color {
  const c = document.createElement("canvas");
  c.width = c.height = 1;
  const g = c.getContext("2d")!;
  g.fillStyle = "#888";
  g.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
  g.globalAlpha = alpha;
  g.fillRect(0, 0, 1, 1);
  const [r, gg, b] = g.getImageData(0, 0, 1, 1).data;
  return new THREE.Color(r / 255, gg / 255, b / 255).convertSRGBToLinear();
}

const isLight = (p: Plug) => (p.icon ? /lamp|light|led|bulb/.test(p.icon) : /燈|lamp|light/i.test(p.name || ""));

function label(text: string, h: number, bg: string): THREE.Sprite {
  const c = document.createElement("canvas"), g = c.getContext("2d")!, fs = 44, pad = 20;
  const font = `500 ${fs}px system-ui, "Noto Sans TC", sans-serif`;
  g.font = font;
  c.width = Math.ceil(g.measureText(text).width) + pad * 2;
  c.height = fs + pad;
  g.font = font;
  g.fillStyle = bg;
  g.beginPath();
  g.roundRect(0, 0, c.width, c.height, 16);
  g.fill();
  g.fillStyle = "#fff";
  g.textBaseline = "middle";
  g.fillText(text, pad, c.height / 2 + 2);
  const t = new THREE.CanvasTexture(c);
  t.minFilter = THREE.LinearFilter;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, depthTest: false, transparent: true }));
  s.scale.set((h * c.width) / c.height, h, 1);
  s.renderOrder = 10;
  return s;
}

// 電視螢幕的畫面：關著是黑的、帶一道斜斜的反光；開著是一張亮的畫面（天空、山、底下一條字幕列）
// 電腦螢幕的畫面：開著是桌面（桌布、兩個視窗、底下工作列），關著全黑
function desktopTexture(on: boolean): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 320;
  c.height = 180;
  const g = c.getContext("2d")!;
  g.fillStyle = "#07090c";
  g.fillRect(0, 0, 320, 180);
  if (on) {
    const bg = g.createLinearGradient(0, 0, 320, 180);
    bg.addColorStop(0, "#1d4e89");
    bg.addColorStop(1, "#4fa3c7");
    g.fillStyle = bg;
    g.fillRect(0, 0, 320, 180);
    const win = (x: number, y: number, w: number, h: number) => {
      g.fillStyle = "#f4f6f9";
      g.fillRect(x, y, w, h);
      g.fillStyle = "#c9d2de";
      g.fillRect(x, y, w, 10);
      g.fillStyle = "#9aa7b8";
      for (let k = 0; k < 4; k++) g.fillRect(x + 8, y + 20 + k * 12, w * (0.5 + 0.1 * (k % 3)), 4);
    };
    win(24, 22, 150, 100);
    win(150, 50, 140, 92);
    g.fillStyle = "rgba(10,14,22,0.75)";
    g.fillRect(0, 164, 320, 16);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function screenTexture(on: boolean, cast?: CastDev | null): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 320;
  c.height = 180;
  const g = c.getContext("2d")!;
  if (on) {
    const sky = g.createLinearGradient(0, 0, 0, 180);
    sky.addColorStop(0, "#2b6fd6");
    sky.addColorStop(0.6, "#9fd0ff");
    sky.addColorStop(1, "#ffe2b0");
    g.fillStyle = sky;
    g.fillRect(0, 0, 320, 180);
    g.fillStyle = "#fff6d8";
    g.beginPath();
    g.arc(236, 62, 18, 0, Math.PI * 2);
    g.fill();
    g.fillStyle = "#2f6b4f";
    g.beginPath();
    g.moveTo(0, 180); g.lineTo(0, 128); g.lineTo(70, 84); g.lineTo(130, 126); g.lineTo(190, 96); g.lineTo(260, 132); g.lineTo(320, 110); g.lineTo(320, 180);
    g.fill();
    g.fillStyle = "rgba(10,14,22,0.72)";
    if (cast?.app) {
      // 連到 Chromecast：下面一條寫正在播什麼（App、標題），左邊是播放／暫停
      g.fillRect(0, 118, 320, 62);
      g.fillStyle = "#fff";
      const paused = cast.state === "PAUSED";
      if (paused) { g.fillRect(14, 134, 7, 26); g.fillRect(26, 134, 7, 26); } else if (cast.state === "PLAYING" || cast.state === "BUFFERING") { g.beginPath(); g.moveTo(14, 132); g.lineTo(36, 147); g.lineTo(14, 162); g.fill(); }
      const cut = (t: string, max: number, font: string) => { g.font = font; let s = t; while (s.length > 1 && g.measureText(s).width > max) s = s.slice(0, -1); return s === t ? t : s + "…"; };
      g.font = "bold 22px sans-serif";
      g.fillText(cut(cast.title || cast.app, 260, "bold 22px sans-serif"), 48, 145);
      g.fillStyle = "rgba(255,255,255,0.75)";
      g.fillText(cut([cast.app, cast.sub].filter(Boolean).join("・"), 260, "16px sans-serif"), 48, 168);
    } else {
      g.fillRect(0, 150, 320, 30);
      g.fillStyle = "#fff";
      g.fillRect(14, 160, 120, 5);
      g.fillRect(14, 169, 70, 4);
    }
  } else {
    g.fillStyle = "#07090d";
    g.fillRect(0, 0, 320, 180);
    const sheen = g.createLinearGradient(0, 0, 320, 180);
    sheen.addColorStop(0.15, "rgba(255,255,255,0)");
    sheen.addColorStop(0.32, "rgba(255,255,255,0.10)");
    sheen.addColorStop(0.4, "rgba(255,255,255,0.02)");
    sheen.addColorStop(0.55, "rgba(255,255,255,0.06)");
    sheen.addColorStop(0.7, "rgba(255,255,255,0)");
    g.fillStyle = sheen;
    g.fillRect(0, 0, 320, 180);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

// 一台電視：黑色機身、細邊框、螢幕在正面（+Z）；右下角待機燈（關著紅、開著沒有）。底邊放在 y = 0
function tvSet(w: number, h: number, d: number, on: boolean, cast?: CastDev | null): THREE.Group {
  const g = new THREE.Group(), body = new THREE.MeshLambertMaterial({ color: 0x15171c }), bezel = Math.min(0.012, w * 0.012);
  const depth = Math.max(0.025, Math.min(d, 0.06)); // 現在的電視很薄；再深的部分當成壁掛架
  const panel = new THREE.Mesh(new THREE.BoxGeometry(w, h, depth), body);
  panel.position.set(0, h / 2, d / 2 - depth / 2);
  g.add(panel);
  if (d > depth + 0.01) {
    const arm = new THREE.Mesh(new THREE.BoxGeometry(w * 0.3, h * 0.4, d - depth), body);
    arm.position.set(0, h / 2, -depth / 2);
    g.add(arm);
  }
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(w - bezel * 2, h - bezel * 2 - 0.012), new THREE.MeshBasicMaterial({ map: screenTexture(on, cast), toneMapped: false }));
  scr.position.set(0, h / 2 + 0.006, d / 2 + 0.002);
  g.add(scr);
  if (!on) {
    const led = new THREE.Mesh(new THREE.CircleGeometry(0.006, 10), new THREE.MeshBasicMaterial({ color: 0xff3b30 }));
    led.position.set(w / 2 - 0.04, 0.009, d / 2 + 0.003);
    g.add(led);
  }
  return g;
}

// 家具：照寬 w、深 d、高 h 拼幾個方塊；正面朝 +Z（平面圖上畫粗的那一邊）
function furniture(o: FpObj, mat: THREE.Material, on = false, cast?: CastDev | null): THREE.Group {
  const g = new THREE.Group(), { w, d, h } = o;
  const M = (c: number) => new THREE.MeshLambertMaterial({ color: c });
  const box = (bw: number, bh: number, bd: number, x: number, y: number, z: number, m: THREE.Material = mat) => {
    if (bw <= 0 || bh <= 0 || bd <= 0) return;
    const b = new THREE.Mesh(new THREE.BoxGeometry(bw, bh, bd), m);
    b.position.set(x, y, z);
    g.add(b);
  };
  const legs = (top: number, t: number, m: THREE.Material = mat, inset = 0) => [[-1, -1], [1, -1], [-1, 1], [1, 1]].forEach(([a, b]) => box(t, top, t, a * (w / 2 - t / 2 - inset), top / 2, b * (d / 2 - t / 2 - inset), m));
  const dark = M(0x23262d), metal = M(0xa9afb8);
  if (o.kind === "sofa") {
    // 布沙發：底座、一格一格的坐墊和靠墊、兩邊扶手、短腳
    const fab = M(0x74808f), cush = M(0x8794a4), foot = 0.07, arm = Math.min(0.18, w * 0.1), seat = h * 0.5, back = d * 0.24;
    legs(foot, 0.05, dark, 0.03);
    box(w, seat - foot - 0.12, d, 0, foot + (seat - foot - 0.12) / 2, 0, fab);
    box(w, h - foot, back, 0, foot + (h - foot) / 2, -d / 2 + back / 2, fab);
    for (const sx of [-1, 1]) box(arm, h * 0.72 - foot, d, sx * (w / 2 - arm / 2), foot + (h * 0.72 - foot) / 2, 0, fab);
    const inner = w - arm * 2, n = Math.max(1, Math.round(inner / 0.7)), cw = inner / n;
    for (let k = 0; k < n; k++) {
      const x = -inner / 2 + cw * (k + 0.5);
      box(cw - 0.02, 0.13, d - back - 0.03, x, seat - 0.055, back / 2 + 0.015, cush);
      box(cw - 0.03, h * 0.42, 0.13, x, seat + h * 0.21, -d / 2 + back + 0.055, cush);
    }
  } else if (o.kind === "bed") {
    // 床：木頭床架和床頭板、白床墊、蓋到胸口的被子、枕頭（床頭在背面那一側）
    const frame = Math.min(0.28, h * 0.55), mt = Math.max(0.12, h - frame), head = 0.06;
    box(w, frame, d, 0, frame / 2, 0);
    box(w, h + 0.55, head, 0, (h + 0.55) / 2, -d / 2 + head / 2);
    box(w - 0.06, mt, d - head - 0.04, 0, frame + mt / 2, head / 2, M(0xf1efe9));
    box(w - 0.02, 0.07, (d - head) * 0.66, 0, frame + mt + 0.02, d / 2 - (d - head) * 0.33 - 0.01, M(0x8fa7c4));
    box(w - 0.02, 0.075, 0.16, 0, frame + mt + 0.022, d / 2 - (d - head) * 0.66 - 0.02, M(0xe6ecf4));
    const n = w >= 1.3 ? 2 : 1, pw = Math.min(0.62, (w - 0.2) / n);
    for (let k = 0; k < n; k++) box(pw - 0.06, 0.1, 0.36, (k - (n - 1) / 2) * pw, frame + mt + 0.05, -d / 2 + head + 0.26, M(0xfbfbf8));
  } else if (o.kind === "table") {
    box(w, 0.04, d, 0, h - 0.02, 0);
    box(w - 0.16, 0.07, d - 0.16, 0, h - 0.075, 0, M(0x6b4a2b));
    legs(h - 0.04, 0.06, mat, 0.05);
  } else if (o.kind === "desk") {
    // 書桌：桌面、一邊是抽屜櫃（三格、有把手）、另一邊是桌腳，後面一片擋板
    const dw = Math.min(0.42, w * 0.34), top = h - 0.03;
    box(w, 0.03, d, 0, h - 0.015, 0);
    box(dw, top, d - 0.04, w / 2 - dw / 2 - 0.01, top / 2, 0);
    box(0.04, top, d - 0.04, -w / 2 + 0.03, top / 2, 0);
    box(w - dw - 0.06, top * 0.45, 0.02, -dw / 2, top * 0.72, -d / 2 + 0.04);
    for (let k = 0; k < 3; k++) {
      const y = top * (0.17 + k * 0.33);
      box(dw - 0.03, top * 0.29, 0.012, w / 2 - dw / 2 - 0.01, y, d / 2 - 0.02 + 0.006, M(0x9a744a));
      box(dw * 0.35, 0.014, 0.02, w / 2 - dw / 2 - 0.01, y, d / 2 - 0.004, metal);
    }
  } else if (o.kind === "lamp" || o.kind === "desklamp") {
    // 立燈、檯燈：圓底座、細桿、布燈罩；開著時燈罩發亮，地上（桌上）一圈暖光
    const r = Math.min(w, d) / 2, sh = h * (o.kind === "lamp" ? 0.18 : 0.4);
    const cyl = (rt: number, rb: number, ch: number, y: number, m: THREE.Material) => { const c = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, ch, 24), m); c.position.y = y; g.add(c); return c; };
    cyl(r * 0.75, r * 0.8, 0.03, 0.015, dark);
    cyl(0.012, 0.012, h - sh, (h - sh) / 2, metal);
    const warm = new THREE.Color(1, 0.78, 0.36);
    cyl(r * 0.62, r, sh, h - sh / 2, new THREE.MeshLambertMaterial(on ? { color: warm, emissive: warm, emissiveIntensity: 0.9 } : { color: 0xe9e3d3 }));
    if (on) {
      const pool = new THREE.Mesh(new THREE.CircleGeometry(o.kind === "lamp" ? 0.9 : 0.35, 32), new THREE.MeshBasicMaterial({ color: warm, transparent: true, opacity: 0.32, depthWrite: false }));
      pool.rotation.x = -Math.PI / 2;
      pool.position.y = 0.015;
      g.add(pool);
    }
  } else if (o.kind === "uplamp") {
    // 往上照的立燈：圓底座、細桿、頂端一個朝上的小燈頭，沒有燈罩；開著時燈頭發亮、一束光往上散開
    const r = Math.min(w, d) / 2, warm = new THREE.Color(1, 0.82, 0.45);
    const cyl = (rt: number, rb: number, ch: number, y: number, m: THREE.Material, open = false) => { const c = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, ch, 24, 1, open), m); c.position.y = y; g.add(c); };
    cyl(r * 0.8, r * 0.85, 0.03, 0.015, dark);
    cyl(0.012, 0.012, h - 0.1, (h - 0.1) / 2, metal);
    cyl(r * 0.55, 0.03, 0.1, h - 0.05, dark);
    cyl(r * 0.5, r * 0.5, 0.012, h - 0.004, new THREE.MeshLambertMaterial(on ? { color: warm, emissive: warm, emissiveIntensity: 1 } : { color: 0xe9e3d3 }));
    if (on) {
      cyl(0.6, r * 0.5, 0.75, h + 0.375, new THREE.MeshBasicMaterial({ color: warm, transparent: true, opacity: 0.2, depthWrite: false, side: THREE.DoubleSide }), true);
      const pool = new THREE.Mesh(new THREE.CircleGeometry(0.7, 32), new THREE.MeshBasicMaterial({ color: warm, transparent: true, opacity: 0.16, depthWrite: false }));
      pool.rotation.x = -Math.PI / 2;
      pool.position.y = 0.015;
      g.add(pool);
    }
  } else if (o.kind === "downlight") {
    // 嵌燈：貼在天花板的一圈白框、中間是發光面；開著時一束光往下打到地上（越大顆光圈越大）
    const r = Math.min(w, d) / 2, warm = new THREE.Color(1, 0.86, 0.55), drop = (o.z || 0) + h, R = 0.5 + r * 6;
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, 28), M(0xf4f2ec));
    rim.position.y = h / 2;
    const face = new THREE.Mesh(new THREE.CircleGeometry(r * 0.8, 28), new THREE.MeshLambertMaterial(on ? { color: warm, emissive: warm, emissiveIntensity: 1 } : { color: 0xd9d6cc }));
    face.rotation.x = Math.PI / 2;
    face.position.y = -0.002;
    g.add(rim, face);
    if (on && drop > 0.3) {
      const beam = new THREE.Mesh(new THREE.CylinderGeometry(r, R, drop, 28, 1, true), new THREE.MeshBasicMaterial({ color: warm, transparent: true, opacity: 0.1, depthWrite: false, side: THREE.DoubleSide }));
      beam.position.y = h - drop / 2;
      const pool = new THREE.Mesh(new THREE.CircleGeometry(R, 32), new THREE.MeshBasicMaterial({ color: warm, transparent: true, opacity: 0.28, depthWrite: false }));
      pool.rotation.x = -Math.PI / 2;
      pool.position.y = 0.015 - (o.z || 0);
      g.add(beam, pool);
    }
  } else if (o.kind === "striplight") {
    // 條燈：一條外殼、底下一條發光面；開著時整條發亮，正下方一片暖光
    const warm = new THREE.Color(1, 0.86, 0.55);
    box(w, h * 0.5, d, 0, h * 0.75, 0, metal);
    box(w * 0.98, h * 0.5, d * 0.8, 0, h * 0.25, 0, new THREE.MeshLambertMaterial(on ? { color: warm, emissive: warm, emissiveIntensity: 1 } : { color: 0xf1efe9 }));
    if (on) {
      const pool = new THREE.Mesh(new THREE.PlaneGeometry(w + 0.5, 0.9), new THREE.MeshBasicMaterial({ color: warm, transparent: true, opacity: 0.3, depthWrite: false }));
      pool.rotation.x = -Math.PI / 2;
      pool.position.y = 0.015 - (o.z || 0);
      g.add(pool);
    }
  } else if (o.kind === "monitor") {
    // 電腦螢幕：扁扁的底座、支架、薄薄的面板；開著時顯示桌面
    const ph = Math.max(0.1, h * 0.72), py = h - ph, body = M(0x1b1e24);
    box(Math.min(w * 0.4, 0.25), 0.015, Math.min(d, 0.18), 0, 0.0075, 0, body);
    box(0.04, py + ph * 0.3, 0.02, 0, (py + ph * 0.3) / 2, -0.02, body);
    box(w, ph, 0.025, 0, py + ph / 2, 0.01, body);
    const bez = Math.min(0.01, w * 0.02);
    const scr = new THREE.Mesh(new THREE.PlaneGeometry(w - bez * 2, ph - bez * 2), new THREE.MeshBasicMaterial({ map: desktopTexture(on), toneMapped: false }));
    scr.position.set(0, py + ph / 2, 0.0235);
    g.add(scr);
  } else if (o.kind === "display") {
    // 智慧螢幕（Nest Hub）：圓圓的底座、往後仰的螢幕；在播東西時螢幕顯示內容
    const sw = w, sh = h * 0.8;
    const base = new THREE.Mesh(new THREE.CylinderGeometry(d * 0.45, d * 0.5, h * 0.35, 24), M(0xd9d6cc));
    base.scale.set(sw / d, 1, 1);
    base.position.set(0, h * 0.175, -d * 0.1);
    g.add(base);
    const set = tvSet(sw, sh, 0.012, on, cast);
    set.rotation.x = -0.25;
    set.position.set(0, h * 0.12, d * 0.15);
    g.add(set);
  } else if (o.kind === "fan") {
    // 立扇：圓底座、桿子、馬達、護網圈、三片扇葉（正面朝前）；開著時扇葉會轉
    const r = Math.min(w, d) / 2, R = Math.min(r * 1.1, h * 0.22), cy = h - R;
    const base = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.8, r * 0.85, 0.04, 24), dark);
    base.position.y = 0.02;
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.016, cy, 12), metal);
    pole.position.y = cy / 2;
    const motor = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.07, 0.14, 16), dark);
    motor.rotation.x = Math.PI / 2;
    motor.position.set(0, cy, -0.05);
    g.add(base, pole, motor);
    for (const z of [0.01, 0.075]) { const ring = new THREE.Mesh(new THREE.TorusGeometry(R, 0.008, 6, 40), metal); ring.position.set(0, cy, z); g.add(ring); }
    const spin = new THREE.Group();
    spin.position.set(0, cy, 0.045);
    const blade = new THREE.MeshLambertMaterial({ color: on ? 0x3aa0c8 : 0x8fa3b3 });
    for (let k = 0; k < 3; k++) {
      const bl = new THREE.Mesh(new THREE.BoxGeometry(R * 0.82, R * 0.34, 0.008), blade);
      bl.position.set((R * 0.5) * Math.cos((k * 2 * Math.PI) / 3), (R * 0.5) * Math.sin((k * 2 * Math.PI) / 3), 0);
      bl.rotation.z = (k * 2 * Math.PI) / 3;
      spin.add(bl);
    }
    spin.userData.spin = on;
    g.add(spin);
  } else if (o.kind === "water") {
    // 澆水器：水桶（看得到水面）、桶蓋上的抽水馬達、一根水管往上接灑水頭；開著時灑水頭轉著噴水，地上一圈濕
    const r = Math.min(w, d) / 2, tank = h * 0.62, blue = new THREE.Color(0x4aa8e0);
    const bucket = new THREE.Mesh(new THREE.CylinderGeometry(r, r * 0.85, tank, 24, 1, true), new THREE.MeshLambertMaterial({ color: 0x5f8fa8, side: THREE.DoubleSide }));
    bucket.position.y = tank / 2;
    const water = new THREE.Mesh(new THREE.CircleGeometry(r * 0.97, 24), new THREE.MeshLambertMaterial({ color: blue, transparent: true, opacity: 0.8 }));
    water.rotation.x = -Math.PI / 2;
    water.position.y = tank * 0.7;
    const pump = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.35, r * 0.4, 0.08, 16), dark);
    pump.position.set(r * 0.4, tank + 0.04, 0);
    const hose = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, h - tank, 8), new THREE.MeshLambertMaterial({ color: 0x2f7d4f }));
    hose.position.set(r * 0.4, tank + (h - tank) / 2, 0);
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.02, 12, 8), metal);
    head.position.set(r * 0.4, h, 0);
    g.add(bucket, water, pump, hose, head);
    if (on) {
      // 噴出去的水：四道弧線的小水滴，繞著灑水頭轉
      const spray = new THREE.Group(), drop = new THREE.MeshBasicMaterial({ color: blue, transparent: true, opacity: 0.85 });
      spray.rotation.x = -Math.PI / 2;
      spray.position.set(r * 0.4, h, 0);
      for (let a = 0; a < 4; a++) {
        const ang = (a * Math.PI) / 2;
        for (let k = 1; k <= 7; k++) {
          const t = k / 7, dist = 0.12 + t * 0.5, up = 0.18 * Math.sin(t * Math.PI) - t * t * h * 0.9;
          const dm = new THREE.Mesh(new THREE.SphereGeometry(0.012 + 0.004 * (1 - t), 6, 4), drop);
          dm.position.set(dist * Math.cos(ang + t * 0.6), dist * Math.sin(ang + t * 0.6), up);
          spray.add(dm);
        }
      }
      spray.userData.spin = true;
      const wet = new THREE.Mesh(new THREE.CircleGeometry(0.7, 32), new THREE.MeshBasicMaterial({ color: blue, transparent: true, opacity: 0.22, depthWrite: false }));
      wet.rotation.x = -Math.PI / 2;
      wet.position.y = 0.015 - (o.z || 0);
      g.add(spray, wet);
    }
  } else if (o.kind === "chair") {
    const seat = Math.min(0.46, h * 0.5);
    box(w, 0.05, d, 0, seat, 0, M(0x74808f));
    box(w, h - seat - 0.12, 0.04, 0, seat + 0.12 + (h - seat - 0.12) / 2, -d / 2 + 0.02, M(0x74808f));
    for (const sx of [-1, 1]) box(0.035, h - seat, 0.035, sx * (w / 2 - 0.0175), seat + (h - seat) / 2, -d / 2 + 0.0175);
    legs(seat - 0.025, 0.035);
  } else if (o.kind === "cabinet") {
    // 櫃子：踢腳、櫃體、一片一片的門（中間留縫）、把手；矮櫃是橫的抽屜
    const kick = Math.min(0.08, h * 0.08), door = M(0xa67c4f), gap = 0.008;
    box(w - 0.04, kick, d - 0.05, 0, kick / 2, -0.01, dark);
    box(w, h - kick, d - 0.02, 0, kick + (h - kick) / 2, -0.01);
    if (h < 1) {
      const rows = h < 0.55 ? 1 : 2, cols = Math.max(1, Math.round(w / 0.6)), cw = w / cols, rh = (h - kick) / rows;
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
        const x = -w / 2 + cw * (c + 0.5), y = kick + rh * (r + 0.5);
        box(cw - gap * 2, rh - gap * 2, 0.018, x, y, d / 2 - 0.011, door);
        box(Math.min(0.16, cw * 0.4), 0.014, 0.02, x, y + rh * 0.22, d / 2 + 0.006, metal);
      }
    } else {
      const cols = Math.max(1, Math.round(w / 0.5)), cw = w / cols, split = h > 1.5 ? kick + (h - kick) * 0.62 : 0;
      for (let c = 0; c < cols; c++) {
        const x = -w / 2 + cw * (c + 0.5), hx = x + (c % 2 ? -1 : 1) * (cw / 2 - 0.05) * (cols > 1 ? 1 : 0.8);
        const parts = split ? [[kick, split], [split, h]] : [[kick, h]];
        for (const [y0, y1] of parts) {
          box(cw - gap * 2, y1 - y0 - gap * 2, 0.018, x, (y0 + y1) / 2, d / 2 - 0.011, door);
          box(0.014, Math.min(0.22, (y1 - y0) * 0.3), 0.02, hx, y0 === kick ? Math.min(y1 - 0.2, 1.0) : y0 + 0.18, d / 2 + 0.006, metal);
        }
      }
    }
  } else if (o.kind === "fridge") {
    // 冰箱：銀白機身、上冷凍下冷藏兩片門（中間一道縫）、直的把手、底下一條通風格柵
    const body = M(0xd9dde2), door = M(0xeef0f3), split = h * 0.68, kick = 0.05;
    box(w, h - kick, d - 0.05, 0, kick + (h - kick) / 2, -0.025, body);
    box(w - 0.02, kick, d - 0.1, 0, kick / 2, -0.03, dark);
    box(w - 0.012, split - kick - 0.008, 0.045, 0, (kick + split) / 2, d / 2 - 0.0275, door);
    box(w - 0.012, h - split - 0.008, 0.045, 0, (split + h) / 2, d / 2 - 0.0275, door);
    box(0.022, (split - kick) * 0.45, 0.03, -w / 2 + 0.06, split - (split - kick) * 0.3, d / 2 + 0.01, metal);
    box(0.022, (h - split) * 0.55, 0.03, -w / 2 + 0.06, split + (h - split) * 0.45, d / 2 + 0.01, metal);
  } else if (o.kind === "dishwasher") {
    // 洗碗機：不鏽鋼機身、整片門板、上緣一條黑色面板、橫的把手、底下踢腳
    const body = M(0xc9cdd3), door = M(0xdfe2e6), kick = Math.min(0.1, h * 0.12), panel = Math.min(0.08, h * 0.1);
    box(w - 0.02, kick, d - 0.08, 0, kick / 2, -0.03, dark);
    box(w, h - kick, d - 0.03, 0, kick + (h - kick) / 2, -0.015, body);
    box(w - 0.012, h - kick - panel - 0.012, 0.03, 0, kick + (h - kick - panel) / 2, d / 2 - 0.015, door);
    box(w - 0.012, panel - 0.006, 0.03, 0, h - panel / 2, d / 2 - 0.015, dark);
    box(w * 0.7, 0.02, 0.03, 0, h - panel - 0.07, d / 2 + 0.015, metal);
  } else if (o.kind === "oven") {
    // 層爐烤箱加發酵箱：下面四支腳、發酵箱兩片玻璃門；上面是烤爐，一片下掀的門加橫把手，右邊一條控制面板
    const body = M(0xc9cdd3), glass = M(0x1d2228), leg = Math.min(0.12, h * 0.08), split = leg + (h - leg) * 0.58, ctl = Math.min(0.22, w * 0.2), dw = w - ctl;
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) box(0.05, leg, 0.05, sx * (w / 2 - 0.05), leg / 2, sz * (d / 2 - 0.05), dark);
    box(w, h - leg, d - 0.03, 0, leg + (h - leg) / 2, -0.015, body);
    for (const sx of [-1, 1]) { // 發酵箱的兩片門
      box(dw / 2 - 0.02, split - leg - 0.06, 0.02, -ctl / 2 + (sx * dw) / 4, (leg + split) / 2, d / 2 - 0.01, glass);
      box(0.016, (split - leg) * 0.35, 0.025, -ctl / 2 + sx * 0.035, (leg + split) / 2, d / 2 + 0.012, metal);
    }
    box(dw - 0.03, (h - split) * 0.55, 0.02, -ctl / 2, split + (h - split) * 0.42, d / 2 - 0.01, glass); // 烤爐的門
    box(dw * 0.75, 0.022, 0.035, -ctl / 2, split + (h - split) * 0.75, d / 2 + 0.02, metal);
    box(ctl - 0.03, h - leg - 0.06, 0.012, w / 2 - ctl / 2, leg + (h - leg) / 2, d / 2 - 0.006, dark); // 控制面板
    box(ctl * 0.45, 0.05, 0.01, w / 2 - ctl / 2, h - 0.14, d / 2 + 0.004, M(0x2f6f4f)); // 溫度顯示
  } else if (o.kind === "tv" && o.z) {
    g.add(tvSet(w, h, d, on, cast)); // 釘在牆上：只有電視那一片（背面有壁掛架）
  } else if (o.kind === "tv") {
    // 放在電視櫃上：下面是櫃子，上面是電視（中間一支腳、一片底座）
    const cab = h * 0.38, tw = w * 0.85, th = Math.min(h * 0.55, (tw * 9) / 16), dark = new THREE.MeshLambertMaterial({ color: 0x15171c });
    box(w, cab, d, 0, cab / 2, 0);
    const base = new THREE.Mesh(new THREE.BoxGeometry(tw * 0.35, 0.015, Math.min(d * 0.6, 0.22)), dark);
    base.position.set(0, cab + 0.0075, 0);
    const neck = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.07, 0.03), dark);
    neck.position.set(0, cab + 0.05, 0);
    const set = tvSet(tw, th, 0.04, on, cast);
    set.position.set(0, cab + 0.08, 0);
    g.add(base, neck, set);
  } else box(w, h, d, 0, h / 2, 0);
  return g;
}

export default function Map3D({ fp, devs, people, isOn, overlay = "none", links = [], cover, sun, casts = [] }: {
  fp: Floorplan; devs: MapDev[]; people: MapPerson[]; isOn: (p: Plug) => boolean; sun?: { sunrise: number | null; sunset: number | null } | null; casts?: CastDev[];
  overlay?: "none" | "signal" | "coverage"; links?: MapLink[]; cover?: { cells: CoverCell[]; step: number } | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const three = useRef<{ renderer: THREE.WebGLRenderer; scene: THREE.Scene; cam: THREE.PerspectiveCamera; ctl: OrbitControls; root: THREE.Group; dirty: boolean; spin: THREE.Object3D[]; amb: THREE.AmbientLight; sun: THREE.DirectionalLight } | null>(null);
  const [failed, setFailed] = useState(false);
  const [top, setTop] = useState(false);
  const [full, setFull] = useState(false);
  const [names, setNames] = useState(false);
  // 時段：白天、晚上（環境亮度自己拉）、跟著現在（照你家的日出日落）
  const [mode, setMode] = useState<"day" | "night" | "auto">(() => { const v = store.get("map3d.time"); return v === "night" || v === "auto" ? v : "day"; });
  const [dim, setDim] = useState(() => { const n = Number(store.get("map3d.dim") ?? "0.1"); return Number.isFinite(n) ? Math.max(0, Math.min(0.6, n)) : 0.1; });
  const [minute, setMinute] = useState(nowMin);
  useEffect(() => { store.set("map3d.time", mode); }, [mode]);
  useEffect(() => { store.set("map3d.dim", String(dim)); }, [dim]);
  useEffect(() => {
    if (mode !== "auto") return;
    const t = window.setInterval(() => setMinute(nowMin()), 60000);
    return () => window.clearInterval(t);
  }, [mode]);
  // 日出後、日落前半小時算白天；前後各半小時慢慢變暗
  const autoLevel = sun?.sunrise == null || sun?.sunset == null ? null : (() => {
    const d = Math.min(minute - sun.sunrise!, sun.sunset! - minute);
    return d >= 30 ? 1 : d <= -30 ? 0.08 : 0.08 + ((d + 30) / 60) * 0.62;
  })();
  const night = mode === "night" || (mode === "auto" && autoLevel != null && autoLevel < 0.7);
  const level = mode === "night" ? dim : autoLevel ?? 1;
  // 試燈：點燈只在畫面上開關，不動真的插座
  const [tryOn, setTryOn] = useState(false);
  const [sim, setSim] = useState<Record<string, boolean>>({});
  const simE = useMemo(() => (night ? sim : {}), [night, sim]);
  const tryRef = useRef(false);
  tryRef.current = night && tryOn;
  const [theme, setTheme] = useState(0);

  // 只有畫面上看得出差別的東西變了才重畫（開關狀態、人在哪）
  const plugs = useMemo(() => devs.flatMap((d) => d.plugs.map((p, i) => {
    const it = fp.items[`o:${p.id}`] || fp.items[d.key];
    // 拉出去的孔沒有自己的高度，跟本體一樣高
    return it ? { id: p.id, name: p.name, x: it.x + (fp.items[`o:${p.id}`] ? 0 : i * 10), y: it.y, z: it.z ?? fp.items[d.key]?.z ?? DEV_Z, on: d.online && isOn(p), light: isLight(p) } : null;
  }).filter((x) => x != null)), [devs, fp.items, isOn]);
  const plugState = useMemo(() => Object.fromEntries(devs.flatMap((d) => d.plugs.map((p) => [p.id, { on: d.online && isOn(p), power: p.power }]))) as Record<string, { on: boolean; power: number | null }>, [devs, isOn]);
  const cords = useMemo(() => devs.flatMap((d) => {
    const at = fp.items[d.key];
    return at ? d.plugs.flatMap((p) => {
      const o = fp.items[`o:${p.id}`];
      return o ? [{ id: p.id, x1: at.x, y1: at.y, z1: at.z ?? DEV_Z, x2: o.x, y2: o.y, z2: o.z ?? at.z ?? DEV_Z }] : [];
    }) : [];
  }), [devs, fp.items]);
  // 多孔插座的孔全都拉出去了，本體（收 Wi-Fi 的地方）原地就沒東西，要另外畫
  const bodies = useMemo(() => devs.filter((d) => fp.items[d.key] && d.plugs.length > 1 && d.plugs.every((p) => fp.items[`o:${p.id}`]))
    .map((d) => ({ name: d.name || d.full, x: fp.items[d.key].x, y: fp.items[d.key].y, z: fp.items[d.key].z ?? DEV_Z })), [devs, fp.items]);
  const sig = JSON.stringify([fp.rooms, fp.walls, fp.doors, fp.objs, fp.aps, fp.w, fp.h, fp.meters, fp.ceil, plugs, bodies, cords, plugState, people.map((p) => [p.id, p.name, p.room]), full, names, night, Math.round(level * 100), simE, casts, theme,
    overlay, overlay === "signal" ? links.map((l) => [l.dev.key, l.ap.id, l.q, l.guess]) : 0, overlay === "coverage" && cover ? [cover.step, cover.cells.length, cover.cells.reduce((a, c) => a + c.v, 0)] : 0]);

  // 開一次：畫布、鏡頭、可以轉的控制
  useEffect(() => {
    const el = box.current!;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch {
      setFailed(true);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    el.appendChild(renderer.domElement);
    renderer.domElement.style.cssText = "display:block;width:100%;height:100%;touch-action:none";
    const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(38, 1, 0.1, 300), root = new THREE.Group();
    const amb = new THREE.AmbientLight(0xffffff, 1.7);
    scene.add(root, amb);
    // 晚上模式的燈會照出影子；影子只在場景重蓋時算一次，轉視角不用重算
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;
    const sun = new THREE.DirectionalLight(0xffffff, 1.0);
    sun.position.set(6, 12, 4);
    scene.add(sun);
    const ctl = new OrbitControls(cam, renderer.domElement);
    ctl.enableDamping = true;
    ctl.maxPolarAngle = Math.PI / 2 - 0.08;
    ctl.minDistance = 3;
    ctl.maxDistance = 80;
    const T = { renderer, scene, cam, ctl, root, dirty: true, spin: [] as THREE.Object3D[], amb, sun };
    three.current = T;
    ctl.addEventListener("change", () => { T.dirty = true; });
    const fit = () => {
      const w = el.clientWidth, h = el.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      cam.aspect = w / h;
      cam.updateProjectionMatrix();
      T.dirty = true;
    };
    // 試燈：點一下（沒拖動）就切換點到的那盞燈，只改畫面
    let down: { x: number; y: number } | null = null;
    const ray = new THREE.Raycaster();
    ray.params.Line = { threshold: 0.02 };
    const pd = (e: PointerEvent) => { down = { x: e.clientX, y: e.clientY }; };
    const pu = (e: PointerEvent) => {
      const d0 = down;
      down = null;
      if (!d0 || !tryRef.current || Math.hypot(e.clientX - d0.x, e.clientY - d0.y) > 6) return;
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), cam);
      for (const h of ray.intersectObjects(root.children, true)) {
        let q: THREE.Object3D | null = h.object;
        while (q && !q.userData.sim) q = q.parent;
        if (q) { const k = q.userData.sim as string, on = !!q.userData.on; setSim((s) => ({ ...s, [k]: !on })); return; }
      }
    };
    renderer.domElement.addEventListener("pointerdown", pd);
    renderer.domElement.addEventListener("pointerup", pu);
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    fit();
    // 換深色／淺色：顏色重讀
    const mo = new MutationObserver(() => setTheme((n) => n + 1));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    let raf = 0;
    let spun = 0;
    const loop = (now = 0) => {
      ctl.update();
      // 開著的電風扇：扇葉轉。一秒只更新十幾次，沒有風扇開著就完全不重畫
      if (T.spin.length && now - spun > 70) { spun = now; for (const o of T.spin) o.rotation.z -= 0.9; T.dirty = true; }
      if (T.dirty) { T.dirty = false; renderer.render(scene, cam); }
      raf = requestAnimationFrame(loop);
    };
    loop();
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      mo.disconnect();
      ctl.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      three.current = null;
    };
  }, []);

  // 鏡頭：斜著看／從上面看；地圖大小變了也重新對好
  const span = (fp.meters || 12) * Math.max(1, (fp.h / fp.w) * 1.4);
  useEffect(() => {
    const T = three.current;
    if (!T) return;
    const k = (span / 12) * Math.max(1, 1.5 / (T.cam.aspect || 1));
    if (top) T.cam.position.set(0, 14 * k, 0.01);
    else T.cam.position.set(-1 * k, 9 * k, 8.5 * k);
    T.ctl.target.set(0, 0, 0);
    T.ctl.update();
    T.dirty = true;
  }, [top, span, failed]);

  // 場景：資料變了整個重蓋（東西不多，很快）
  useEffect(() => {
    const T = three.current;
    if (!T) return;
    const root = T.root;
    root.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      const mat = m.material as THREE.Material & { map?: THREE.Texture } | undefined;
      mat?.map?.dispose();
      mat?.dispose();
    });
    root.clear();
    const S = (fp.meters || 12) / fp.w, X = (x: number) => (x - fp.w / 2) * S, Z = (y: number) => (y - fp.h / 2) * S;
    const col = { floor: cssColor("--card"), lit: new THREE.Color(1, 0.62, 0.12), wall: cssColor("--muted-foreground"), furn: new THREE.Color(0.52, 0.36, 0.2), on: new THREE.Color(1, 0.33, 0.0), off: cssColor("--muted-foreground"), ap: cssColor("--primary"), person: cssColor("--primary") };
    // 晚上：環境光幾乎關掉，只剩一點偏藍的月光；開著的燈在後面加成真的光源
    T.renderer.setClearColor(night ? new THREE.Color(0x070b16).lerp(cssColor("--muted"), level * level * 0.6) : cssColor("--muted"));
    T.amb.intensity = night ? 0.05 + level * 1.2 : 1.7;
    T.amb.color.set(night ? 0x9fb4ff : 0xffffff);
    T.sun.intensity = night ? level * 0.6 : 1.0;
    const lamps: { x: number; y: number; z: number; spot: boolean; color: number; power: number }[] = [];
    const dark = cssColor("--card").getHSL({ h: 0, s: 0, l: 0 }).l < 0.2;
    // 淺色主題：牆用暖白、地板淺灰，灰色的沙發和家電才不會跟牆混在一起（深色主題維持原樣，暖色牆會跟木頭家具撞色）
    const hex = (h: number) => new THREE.Color(h).convertSRGBToLinear();
    if (!dark) { col.wall = hex(0xf6f2ea); col.floor = hex(0xd5dae2); }
    const edgeMat = new THREE.LineBasicMaterial({ color: dark ? 0x000000 : 0x2a2f38, transparent: true, opacity: 0.55 });
    const lam = (c: THREE.Color, extra: THREE.MeshLambertMaterialParameters = {}) => new THREE.MeshLambertMaterial({ color: c, ...extra });
    const rooms = fp.rooms || [];

    rooms.forEach((r, i) => {
      const pts = roomPts(r);
      const geo = new THREE.ShapeGeometry(new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(X(x), Z(y)))));
      geo.rotateX(Math.PI / 2);
      const lit = plugs.some((p) => p.on && p.light && inRoom(r, p.x, p.y));
      const m = new THREE.Mesh(geo, lam(lit && !night ? col.floor.clone().lerp(col.lit, dark ? 0.3 : 0.4) : col.floor, { side: THREE.DoubleSide }));
      m.position.y = 0.001 * i;
      root.add(m);
      const cx = pts.reduce((a, p) => a + p[0], 0) / pts.length, cy = pts.reduce((a, p) => a + p[1], 0) / pts.length;
      const l = label(r.name, 0.32, "rgba(18,24,34,0.8)");
      l.position.set(X(cx), 0.22, Z(cy));
      root.add(l);
    });

    // 預估覆蓋：地板上一格一格照訊號強弱上色（跟平面圖同一套顏色）
    if (overlay === "coverage" && cover?.cells.length) {
      const pos: number[] = [], rgb: number[] = [], h = (cover.step * S) / 2;
      for (const c of cover.cells) {
        const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(covColor(c.v));
        if (!m) continue;
        const k = new THREE.Color(+m[1] / 255, +m[2] / 255, +m[3] / 255).convertSRGBToLinear(), x = X(c.x), z = Z(c.y);
        pos.push(x - h, 0, z - h, x - h, 0, z + h, x + h, 0, z + h, x - h, 0, z - h, x + h, 0, z + h, x + h, 0, z - h);
        for (let i = 0; i < 6; i++) rgb.push(k.r, k.g, k.b);
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
      geo.setAttribute("color", new THREE.Float32BufferAttribute(rgb, 3));
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.8, side: THREE.DoubleSide, depthWrite: false }));
      m.position.y = 0.03;
      root.add(m);
    }
    // 訊號強度：每個裝置拉一條線到它連的基地台（照兩邊的高度），顏色是強弱
    if (overlay === "signal") {
      const tone = { good: cssColor("--primary"), ok: cssColor("--primary").lerp(cssColor("--card"), 0.5), poor: new THREE.Color(1, 0.33, 0) };
      for (const l of links) {
        const a = new THREE.Vector3(X(l.x1), fp.items[l.dev.key]?.z ?? DEV_Z, Z(l.y1)), b = new THREE.Vector3(X(l.x2), l.ap.z ?? AP_Z, Z(l.y2));
        const len = a.distanceTo(b);
        if (len < 0.05) continue;
        const m = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.018, len, 6), new THREE.MeshBasicMaterial({ color: tone[l.q], transparent: true, opacity: l.guess || !l.dev.online ? 0.35 : 0.9 }));
        m.position.copy(a).add(b).multiplyScalar(0.5);
        m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
        root.add(m);
      }
    }

    // 牆：門的地方留開口（全高時門上面有一段），窗的地方只有窗台（全高時上面也有一段）
    const FULL = fp.ceil || CEIL, H = full ? FULL : LOW, wallMat = lam(col.wall, { transparent: full, opacity: full ? (dark ? 0.5 : 0.3) : 1 });
    const depthOnly = new THREE.MeshBasicMaterial({ colorWrite: false, transparent: true });
    const glass = new THREE.MeshBasicMaterial({ color: night ? new THREE.Color(0.03, 0.05, 0.12) : new THREE.Color(0.35, 0.65, 0.95), transparent: true, opacity: 0.35, depthWrite: false });
    // 轉角要接得乾淨：差一兩格的端點先當成同一點；兩道牆接成轉角時一道多伸半個牆厚、另一道縮半個牆厚
    // （各畫到對方的中線會缺一個角；兩道都伸出去又會疊在一起，半透明時疊的地方比較深）
    const src = (fp.walls || []).filter((w) => Math.hypot(w.x2 - w.x1, w.y2 - w.y1) >= 1), th = (j: number) => src[j].th ?? WALL_T, ends: { x: number; y: number; n: number[] }[] = [];
    const knot = (x: number, y: number, i: number) => {
      let e = ends.find((q) => Math.hypot(q.x - x, q.y - y) <= 4);
      if (!e) ends.push(e = { x, y, n: [] });
      e.n.push(i);
      return e;
    };
    const tied = src.map((w, i) => ({ id: w.id, a: knot(w.x1, w.y1, i), b: knot(w.x2, w.y2, i) }));
    // 這個端點接在哪道牆的中段（T 字）：回傳那道牆的編號，沒有就 -1
    const onBody = (x: number, y: number, skip: number) => tied.findIndex((t, j) => {
      if (j === skip) return false;
      const vx = t.b.x - t.a.x, vy = t.b.y - t.a.y, L2 = vx * vx + vy * vy || 1, u = ((x - t.a.x) * vx + (y - t.a.y) * vy) / L2;
      return u > 0.02 && u < 0.98 && Math.hypot(t.a.x + vx * u - x, t.a.y + vy * u - y) <= 4;
    });
    // 轉角由最高的那道牆補滿（矮牆補的話，高牆那一頭上半截會缺一塊）
    const owner = (e: { n: number[] }) => e.n.reduce((b, j) => ((src[j].h ?? 99) > (src[b].h ?? 99) ? j : b));
    // 補滿轉角的那道多伸「別道牆的半個厚度」，其他的縮「補滿那道的半個厚度」；牆厚不一樣也接得起來
    const stretch = (e: { x: number; y: number; n: number[] }, i: number) => {
      if (e.n.length > 1) {
        const o = owner(e);
        return (o === i ? Math.max(...e.n.filter((j) => j !== i).map(th)) : -th(o)) / 2 / S;
      }
      const b = onBody(e.x, e.y, i);
      if (b < 0) {
        // 差一小段（25 公分以內）沒畫到前面那道牆：伸過去接起來，不然立體圖會留一條人過不去的細縫
        const t = tied[i], out = e === t.a ? -1 : 1, L = Math.hypot(t.b.x - t.a.x, t.b.y - t.a.y) || 1, ux = ((t.b.x - t.a.x) / L) * out, uy = ((t.b.y - t.a.y) / L) * out;
        for (let d = 1; d <= 0.25 / S; d++) {
          const px = e.x + ux * d, py = e.y + uy * d;
          const j = tied.findIndex((q, k) => {
            if (k === i) return false;
            const vx = q.b.x - q.a.x, vy = q.b.y - q.a.y, u = Math.max(0, Math.min(1, ((px - q.a.x) * vx + (py - q.a.y) * vy) / (vx * vx + vy * vy || 1)));
            return Math.abs(ux * vx + uy * vy) < 0.3 * Math.hypot(vx, vy) && Math.hypot(q.a.x + vx * u - px, q.a.y + vy * u - py) <= 1; // 只接橫在前面的牆，同方向的不算
          });
          if (j >= 0) return Math.max(d + 1 - th(j) / 2 / S, th(i) / 2 / S); // 伸到那道牆的牆面；本來就伸得到的（對面是厚牆）不變
        }
      }
      // 沒接到別道牆的那一頭多伸半個牆厚（跟平面圖的方頭一樣）：端點差一點沒對到的厚牆，看起來才會連在一起
      if (b >= 0) {
        // T 字：伸（或縮）到那道牆的牆面。端點差一兩格沒畫到中線也要貼齊，不然會留一條細縫
        const t = tied[i], q = tied[b], out = e === t.a ? -1 : 1, L = Math.hypot(t.b.x - t.a.x, t.b.y - t.a.y) || 1;
        const vx = q.b.x - q.a.x, vy = q.b.y - q.a.y, u = ((e.x - q.a.x) * vx + (e.y - q.a.y) * vy) / (vx * vx + vy * vy || 1);
        const off = ((q.a.x + vx * u - e.x) * (t.b.x - t.a.x) + (q.a.y + vy * u - e.y) * (t.b.y - t.a.y)) / L * out;
        return off - th(b) / 2 / S;
      }
      return th(i) / 2 / S;
    };
    for (const [i, t] of tied.entries()) {
      const w = { id: t.id, x1: t.a.x, y1: t.a.y, x2: t.b.x, y2: t.b.y }, s0 = stretch(t.a, i), s1 = stretch(t.b, i);
      const dx = w.x2 - w.x1, dy = w.y2 - w.y1, L = Math.hypot(dx, dy);
      if (L < 1) continue;
      const piece = (a: number, b: number, y0: number, y1: number, mat: THREE.Material = wallMat, thick = th(i)) => {
        if (b - a < 0.5 || y1 - y0 < 0.02) return;
        const m = new THREE.Mesh(new THREE.BoxGeometry((b - a) * S, y1 - y0, thick), mat), mid = (a + b) / 2 / L;
        m.renderOrder = mat === wallMat ? 0 : 1;
        if (full && mat === wallMat) {
          // 半透明的牆：先只寫深度、再上色，這樣只會畫到最前面那一層（不然看得到後面那道牆的切面，轉角會多一條深色）
          const pre = new THREE.Mesh(m.geometry, depthOnly);
          pre.renderOrder = -1;
          pre.position.set(X(w.x1 + dx * mid), (y0 + y1) / 2, Z(w.y1 + dy * mid));
          pre.rotation.y = -Math.atan2(dy, dx);
          root.add(pre);
        }
        m.position.set(X(w.x1 + dx * mid), (y0 + y1) / 2, Z(w.y1 + dy * mid));
        m.rotation.y = -Math.atan2(dy, dx);
        root.add(m);
      };
      const gaps = wallDoors(fp, src[i]).map((d) => ({ a: Math.max(0, d.t * L - d.w / 2), b: Math.min(L, d.t * L + d.w / 2), win: !!d.kind, doorTop: Math.min(FULL, d.h ?? DOOR_H),
        z: d.kind === "win" ? d.z ?? WIN_Z : 0, top: (d.kind === "win" ? d.z ?? WIN_Z : 0) + (d.h ?? (d.kind === "win" ? WIN_H : FWIN_H)) })).sort((p, q) => p.a - q.a);
      // 這道牆自己的高度（陽台的女兒牆、半牆）；矮牆模式整個照比例縮，還是看得出誰高誰低
      const k = full ? 1 : LOW / FULL, Hw = Math.min(H, (src[i].h ?? FULL) * k);
      let at = -s0;
      for (const g of gaps) {
        piece(at, g.a, 0, Hw);
        // 窗：下面是窗台、上面補到牆頂，中間一片玻璃
        if (g.win) {
          piece(g.a, g.b, 0, Math.min(Hw, g.z * k));
          piece(g.a, g.b, Math.min(Hw, g.z * k), Math.min(Hw, g.top * k), glass, 0.03);
          piece(g.a, g.b, Math.min(Hw, g.top * k), Hw);
        } else if (full) piece(g.a, g.b, Math.min(Hw, g.doorTop), Hw);
        at = Math.max(at, g.b);
      }
      piece(at, L + s1, 0, Hw);
    }

    // 家具
    const furnMat = lam(col.furn);
    for (const o of fp.objs || []) {
      // 電視開著嗎：旁邊 1.5 公尺內、名字有「電視／TV」的插座（不是燈）開著，螢幕就亮
      // 物件有指定插在哪個插座，就照那個插座的開關；電視沒指定的話，沿用「旁邊有叫電視的插座開著」
      const ps = o.plug ? plugState[o.plug] : undefined, linked = ps ? objLit(o, ps.on, ps.power) : undefined;
      // 連到 Chromecast 的物件（電視、Nest Hub）：照它真的有沒有在播
      const cast = o.cast ? casts.find((c) => c.id === o.cast) : undefined;
      const tvOn = simE[`o:${o.id}`] ?? (cast ? castActive(cast) : undefined) ?? linked ?? (o.kind === "tv" && plugs.some((p) => p.on && !p.light && /tv|電視/i.test(p.name) && Math.hypot(p.x - o.x, p.y - o.y) * S <= 1.5));
      if (o.kind === "pillar") {
        // 柱子：跟牆同一種材質、一樣高（矮牆模式跟著切矮），不照家具的高度
        const m = new THREE.Mesh(new THREE.BoxGeometry(o.w, H, o.d), wallMat);
        m.position.set(X(o.x), H / 2, Z(o.y));
        m.rotation.y = (-o.rot * Math.PI) / 180;
        root.add(m);
        continue;
      }
      const g = furniture(o, furnMat, tvOn, cast);
      g.userData.kind = o.kind;
      if (LAMP_KINDS.has(o.kind) || o.kind === "tv" || o.kind === "fan" || o.kind === "water" || o.kind === "display" || o.kind === "monitor") { g.userData.sim = `o:${o.id}`; g.userData.on = tvOn; }
      if (tvOn) {
        const b = o.z || 0, at = (y: number, spot: boolean, color: number, power: number) => lamps.push({ x: X(o.x), y, z: Z(o.y), spot, color, power });
        // 亮度跟著瓦數走（沒填就用這種燈常見的瓦數），顏色跟著色溫
        const c = CCT[o.cct || "warm"], wr = (def: number) => (o.watts || def) / def;
        if (o.kind === "downlight") at(b - 0.03, true, c, 1.6 * wr(12));
        else if (o.kind === "striplight") at(b - 0.03, true, c, (0.8 + o.w * 0.6) * wr(10));
        else if (o.kind === "uplamp") at(b + o.h + 0.25, false, c, 1.3 * wr(20));
        else if (o.kind === "lamp") at(b + o.h * 0.9, false, c, wr(10));
        else if (o.kind === "desklamp") at(b + o.h * 0.8, false, c, 0.35 * wr(6));
        else if (o.kind === "tv") at(b + o.h * 0.6, false, 0x9fc0ff, 0.3);
        else if (o.kind === "monitor") at(b + o.h * 0.65, false, 0xbcd4ff, 0.1 + o.w * 0.1);
        else if (o.kind === "display") at(b + o.h, false, 0x9fc0ff, 0.08);
      }
      // 每一塊描一圈深色細線，物件之間、物件和牆之間都分得出來
      g.traverse((c) => { if (c instanceof THREE.Mesh && c.geometry.type === "BoxGeometry") c.add(new THREE.LineSegments(new THREE.EdgesGeometry(c.geometry), edgeMat)); });
      g.position.set(X(o.x), o.z || 0, Z(o.y));
      let rot = o.rot;
      if (o.kind === "tv") {
        // 電視的背面要靠牆：正面那一側離牆比較近，就是擺反了（以前前後長一樣看不出來），自動轉過來
        const r = (o.rot * Math.PI) / 180, fx = -Math.sin(r), fy = Math.cos(r), step = 0.3 / S;
        const near = (px: number, py: number) => Math.min(...(fp.walls || []).map((w) => {
          const vx = w.x2 - w.x1, vy = w.y2 - w.y1, u = Math.max(0, Math.min(1, ((px - w.x1) * vx + (py - w.y1) * vy) / (vx * vx + vy * vy || 1)));
          return Math.hypot(w.x1 + vx * u - px, w.y1 + vy * u - py);
        }), 1e9);
        const front = near(o.x + fx * step, o.y + fy * step), back = near(o.x - fx * step, o.y - fy * step);
        if (front < back && Math.min(front, back) * S < 0.6) rot += 180;
      }
      g.rotation.y = (-rot * Math.PI) / 180;
      root.add(g);
      if (names && (o.name || OBJ_KINDS[o.kind])) {
        const l = label(o.name || OBJ_KINDS[o.kind].name, 0.2, "rgba(18,24,34,0.8)");
        l.position.set(X(o.x), (o.z || 0) + o.h + 0.25, Z(o.y));
        root.add(l);
      }
    }

    // 裝置：開著的亮橘色，關著的灰；細桿子連到地板（看得出高度）
    // 高度桿：淡淡的細虛線加地板上一個小圓影，看得出離地多高，又不會被當成連線
    const dash = (a: THREE.Vector3, b: THREE.Vector3, c: THREE.Color, opacity: number, size: number) => {
      const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), new THREE.LineDashedMaterial({ color: c, transparent: true, opacity, dashSize: size, gapSize: size }));
      l.computeLineDistances();
      root.add(l);
    };
    const thing = (x: number, y: number, z: number, mat: THREE.Material, geo: THREE.BufferGeometry, name: string) => {
      const m = new THREE.Mesh(geo, mat);
      m.position.set(X(x), z, Z(y));
      root.add(m);
      dash(new THREE.Vector3(X(x), 0.01, Z(y)), new THREE.Vector3(X(x), z, Z(y)), col.off, 0.75, 0.04);
      const spot = new THREE.Mesh(new THREE.CircleGeometry(0.07, 20), new THREE.MeshBasicMaterial({ color: col.off, transparent: true, opacity: 0.35, depthWrite: false }));
      spot.rotation.x = -Math.PI / 2;
      spot.position.set(X(x), 0.012, Z(y));
      root.add(spot);
      if (names && name) {
        const l = label(name, 0.2, "rgba(18,24,34,0.8)");
        l.position.set(X(x), z + 0.28, Z(y));
        root.add(l);
      }
      return m;
    };
    // 是燈的孔如果已經接了一個物件（嵌燈、立燈…），就由那個物件代表它，不再另外畫一顆燈泡
    const objOf: Record<string, FpObj> = {};
    for (const o of fp.objs || []) if (o.plug && !objOf[o.plug]) objOf[o.plug] = o;
    for (const p of plugs) {
      if (p.light && objOf[p.id]) continue;
      const on = p.light ? simE[`p:${p.id}`] ?? p.on : p.on;
      if (p.light && on) lamps.push({ x: X(p.x), y: p.z, z: Z(p.y), spot: false, color: CCT.warm, power: 0.8 });
      const mat = lam(on ? col.on : col.off, on ? { emissive: col.on, emissiveIntensity: p.light ? 0.6 : 0.2 } : {});
      const mk = thing(p.x, p.y, p.z, mat, p.light ? new THREE.SphereGeometry(0.1, 16, 12) : new THREE.BoxGeometry(0.16, 0.16, 0.16), p.name);
      if (p.light) { mk.userData.sim = `p:${p.id}`; mk.userData.on = on; }
      if (p.light) {
        // 燈：圓燈泡上面一個燈頭
        const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.055, 0.07, 12), lam(col.off));
        cap.position.set(X(p.x), p.z + 0.12, Z(p.y));
        root.add(cap);
      }
    }
    for (const b of bodies) thing(b.x, b.y, b.z, lam(col.off), new THREE.BoxGeometry(0.3, 0.06, 0.08), b.name);
    // 延長線：排插本體到拉出去的每一孔（跟平面圖的虛線是同一件事）
    // 物件的電源線：從它插的那個插座連到物件腳邊
    for (const o of fp.objs || []) {
      const p = o.plug ? plugs.find((x) => x.id === o.plug) : null;
      if (p && !(p.light && objOf[p.id])) dash(new THREE.Vector3(X(p.x), p.z, Z(p.y)), new THREE.Vector3(X(o.x), (o.z || 0) + 0.04, Z(o.y)), dark ? col.off : hex(0x2a2f38), 1, 0.09);
    }
    for (const c of cords) {
      // 那一孔由物件代表時，延長線直接拉到物件
      const p = plugs.find((x) => x.id === c.id), o = p?.light ? objOf[c.id] : null;
      dash(new THREE.Vector3(X(c.x1), c.z1, Z(c.y1)), o ? new THREE.Vector3(X(o.x), (o.z || 0) + o.h, Z(o.y)) : new THREE.Vector3(X(c.x2), c.z2, Z(c.y2)), dark ? col.off : hex(0x2a2f38), 1, 0.09);
    }
    for (const a of fp.aps) {
      const it = fp.items[`ap:${a.id}`];
      if (!it) continue;
      // 基地台：扁扁的機身、四支天線、前面一顆亮著的燈；顏色維持主色，在圖上才找得到
      const z = a.z ?? AP_Z;
      thing(it.x, it.y, z, lam(col.ap), new THREE.BoxGeometry(0.26, 0.05, 0.17), a.name);
      for (const [ax, az, tilt] of [[-0.11, -0.07, 0.22], [-0.04, -0.075, 0.07], [0.04, -0.075, -0.07], [0.11, -0.07, -0.22]]) {
        const ant = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.011, 0.17, 8), lam(col.ap));
        ant.position.set(X(it.x) + ax - Math.sin(tilt) * 0.085, z + 0.025 + 0.085, Z(it.y) + az);
        ant.rotation.z = tilt;
        root.add(ant);
      }
      const led = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.008, 0.004), new THREE.MeshBasicMaterial({ color: 0x7dffb0 }));
      led.position.set(X(it.x), z, Z(it.y) + 0.087);
      root.add(led);
    }

    // 人：站在所在區域的中間，同一間好幾個人就排開
    const seen: Record<string, number> = {};
    for (const p of people) {
      const r = rooms.find((x) => x.id === p.room);
      if (!r) continue;
      const pts = roomPts(r), n = seen[r.id] = (seen[r.id] ?? -1) + 1;
      const px = X(pts.reduce((a, q) => a + q[0], 0) / pts.length) + n * 0.5, pz = Z(pts.reduce((a, q) => a + q[1], 0) / pts.length) + 0.35;
      const mat = lam(col.person, p.sure ? {} : { transparent: true, opacity: 0.55 });
      const body = new THREE.Mesh(new THREE.CylinderGeometry(0.15, 0.19, 1.1, 20), mat), head = new THREE.Mesh(new THREE.SphereGeometry(0.16, 20, 16), mat);
      body.position.set(px, 0.55, pz);
      head.position.set(px, 1.28, pz);
      const l = label(p.sure ? p.name : `${p.name}？`, 0.32, "rgba(31,95,209,0.95)");
      l.position.set(px, 1.8, pz);
      root.add(body, head, l);
    }
    if (night) {
      // 開著的燈變成真的光源（最多 8 盞，手機才跑得動）；牆和家具會擋光
      for (const l of lamps.slice(0, 8)) {
        const light = l.spot ? new THREE.SpotLight(l.color, 26 * l.power, 0, 1.05, 0.75, 2) : new THREE.PointLight(l.color, 7 * l.power, 0, 2);
        light.position.set(l.x, l.y, l.z);
        if (light instanceof THREE.SpotLight) { light.target.position.set(l.x, 0, l.z); root.add(light.target); }
        light.castShadow = true;
        light.shadow.mapSize.set(512, 512);
        light.shadow.bias = -0.003;
        light.shadow.camera.near = 0.05;
        root.add(light);
      }
      root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh) return;
        let own = false; // 燈自己的外殼不擋自己的光
        for (let q: THREE.Object3D | null = m; q; q = q.parent) if (LAMP_KINDS.has(q.userData.kind)) own = true;
        const basic = m.material instanceof THREE.MeshBasicMaterial;
        if (own && basic) m.visible = false; // 白天用的假光圈、光束：晚上有真的光，不用了
        m.castShadow = !own && !basic;
        m.receiveShadow = !basic;
      });
    }
    T.renderer.shadowMap.needsUpdate = true;
    T.spin = [];
    root.traverse((o) => { if (o.userData.spin) T.spin.push(o); });
    T.dirty = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, failed]);

  return (
    <div className="space-y-3">
      {/* 按鈕放在圖的上面：圖會吃掉手指的拖動，放下面在手機上捲不到 */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Segmented label="視角" value={top ? "top" : "side"} onChange={(v) => setTop(v === "top")} options={[["side", "斜著看"], ["top", "從上面看"]]} />
        <Segmented label="時段" value={mode} onChange={(v) => { setMode(v); if (v === "day") { setSim({}); setTryOn(false); } }} options={[["day", "白天"], ["night", "晚上"], ["auto", "跟著現在"]]} />
        <Segmented label="牆的高度" value={full ? "full" : "low"} onChange={(v) => setFull(v === "full")} options={[["low", "矮牆"], ["full", "全高"]]} />
        <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm"><input type="checkbox" className="size-5 accent-primary" checked={names} onChange={(e) => setNames(e.target.checked)} />顯示名稱</label>
      </div>
      {(night || mode === "auto") && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {mode === "night" && (
            <label className="flex min-h-11 items-center gap-2 text-sm">環境亮度
              <input type="range" min={0} max={60} step={2} value={Math.round(dim * 100)} onChange={(e) => setDim(Number(e.target.value) / 100)} className="w-36 accent-primary" aria-label="環境亮度" />
            </label>
          )}
          {mode === "auto" && <span className="text-sm text-muted-foreground">{autoLevel == null ? "還不知道你家的日出日落時間，先當白天" : night ? "現在天黑了" : autoLevel < 1 ? "快天黑了" : "現在是白天，天黑後會自動變暗"}</span>}
          {night && <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm"><input type="checkbox" className="size-5 accent-primary" checked={tryOn} onChange={(e) => setTryOn(e.target.checked)} />試燈</label>}
          {night && Object.keys(sim).length > 0 && (
            <button type="button" className="min-h-9 rounded-md border px-3 text-sm hover:bg-accent" onClick={() => setSim({})}>還原成實際開關</button>
          )}
        </div>
      )}
      <div ref={box} className="relative h-[min(50vh,36rem)] min-h-72 sm:h-[min(62vh,36rem)] sm:min-h-80 overflow-hidden rounded-xl border bg-muted" aria-label="立體的家中地圖，可以拖著轉">
        {failed && <p className="absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-muted-foreground">這個瀏覽器開不了立體畫面，請切回「平面」。</p>}
      </div>
      <p className="text-xs text-muted-foreground">
          {overlay === "coverage" ? "地板的顏色是預估的 Wi-Fi 訊號：深藍最強，越淡越普通，黃到橘是弱。照距離和隔幾道牆估的，不是實際量的。"
            : overlay === "signal" ? "每條線是一個裝置連到它用的基地台：藍的訊號強，淡的普通，橘的弱；半透明的是猜的或離線的。"
            : night && tryOn ? "試燈中：點燈只在畫面上開關，不會真的切電；沒接插座的燈也能點。" : night ? "晚上：開著的燈會真的照亮四周，牆和家具會擋光；「全高」比較接近實際。拖著轉，兩指或滾輪縮放。" : "拖著轉，兩指或滾輪縮放。亮橘色是開著的，地板變亮的房間有燈開著。"}
      </p>
    </div>
  );
}
