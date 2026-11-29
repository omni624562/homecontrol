// 立體的家中地圖：用平面地圖的資料（區域、牆、門窗、家具、裝置、人）直接長出來，不用另外畫模型。
// three.js 很大，這個檔案只在切到「立體」時才載入（map.tsx 用 lazy）。
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { AP_Z, CEIL, DEV_Z, DOOR_H, FWIN_H, OBJ_KINDS, WALL_T, WIN_H, WIN_Z, inRoom, roomPts, type Floorplan, type FpObj, type MapDev, type MapLink } from "@/lib/map-model";
import { covColor, type CoverCell } from "@/lib/coverage";
import type { MapPerson } from "@/components/map-canvas";
import type { Plug } from "@/lib/types";
import { Segmented } from "@/components/schedule-bits";

const LOW = 1.0;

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
function screenTexture(on: boolean): THREE.CanvasTexture {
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
    g.fillRect(0, 150, 320, 30);
    g.fillStyle = "#fff";
    g.fillRect(14, 160, 120, 5);
    g.fillRect(14, 169, 70, 4);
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
function tvSet(w: number, h: number, d: number, on: boolean): THREE.Group {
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
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(w - bezel * 2, h - bezel * 2 - 0.012), new THREE.MeshBasicMaterial({ map: screenTexture(on), toneMapped: false }));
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
function furniture(o: FpObj, mat: THREE.Material, tvOn = false): THREE.Group {
  const g = new THREE.Group(), { w, d, h } = o;
  const box = (bw: number, bh: number, bd: number, x: number, y: number, z: number) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(bw, bh, bd), mat);
    m.position.set(x, y, z);
    g.add(m);
  };
  const legs = (top: number, t: number) => [[-1, -1], [1, -1], [-1, 1], [1, 1]].forEach(([a, b]) => box(t, top, t, a * (w / 2 - t), top / 2, b * (d / 2 - t)));
  if (o.kind === "sofa") {
    box(w, h * 0.5, d, 0, h * 0.25, 0);
    box(w, h, d * 0.22, 0, h / 2, -d * 0.39);
    box(w * 0.09, h * 0.75, d, -w * 0.455, h * 0.375, 0);
    box(w * 0.09, h * 0.75, d, w * 0.455, h * 0.375, 0);
  } else if (o.kind === "bed") {
    box(w, h, d, 0, h / 2, 0);
    box(w, h * 1.9, 0.07, 0, h * 0.95, -d / 2 + 0.035);
    box(w * 0.8, 0.12, d * 0.2, 0, h + 0.06, -d * 0.34);
  } else if (o.kind === "table" || o.kind === "desk") {
    box(w, 0.05, d, 0, h - 0.025, 0);
    legs(h - 0.05, 0.06);
  } else if (o.kind === "chair") {
    box(w, 0.05, d, 0, h * 0.5, 0);
    box(w, h * 0.5, 0.05, 0, h * 0.75, -d / 2 + 0.025);
    legs(h * 0.5, 0.04);
  } else if (o.kind === "tv" && o.z) {
    g.add(tvSet(w, h, d, tvOn)); // 釘在牆上：只有電視那一片（背面有壁掛架）
  } else if (o.kind === "tv") {
    // 放在電視櫃上：下面是櫃子，上面是電視（中間一支腳、一片底座）
    const cab = h * 0.38, tw = w * 0.85, th = Math.min(h * 0.55, (tw * 9) / 16), dark = new THREE.MeshLambertMaterial({ color: 0x15171c });
    box(w, cab, d, 0, cab / 2, 0);
    const base = new THREE.Mesh(new THREE.BoxGeometry(tw * 0.35, 0.015, Math.min(d * 0.6, 0.22)), dark);
    base.position.set(0, cab + 0.0075, 0);
    const neck = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.07, 0.03), dark);
    neck.position.set(0, cab + 0.05, 0);
    const set = tvSet(tw, th, 0.04, tvOn);
    set.position.set(0, cab + 0.08, 0);
    g.add(base, neck, set);
  } else box(w, h, d, 0, h / 2, 0);
  return g;
}

export default function Map3D({ fp, devs, people, isOn, overlay = "none", links = [], cover }: {
  fp: Floorplan; devs: MapDev[]; people: MapPerson[]; isOn: (p: Plug) => boolean;
  overlay?: "none" | "signal" | "coverage"; links?: MapLink[]; cover?: { cells: CoverCell[]; step: number } | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const three = useRef<{ renderer: THREE.WebGLRenderer; scene: THREE.Scene; cam: THREE.PerspectiveCamera; ctl: OrbitControls; root: THREE.Group; dirty: boolean } | null>(null);
  const [failed, setFailed] = useState(false);
  const [top, setTop] = useState(false);
  const [full, setFull] = useState(false);
  const [names, setNames] = useState(false);
  const [theme, setTheme] = useState(0);

  // 只有畫面上看得出差別的東西變了才重畫（開關狀態、人在哪）
  const plugs = useMemo(() => devs.flatMap((d) => d.plugs.map((p, i) => {
    const it = fp.items[`o:${p.id}`] || fp.items[d.key];
    return it ? { id: p.id, name: p.name, x: it.x + (fp.items[`o:${p.id}`] ? 0 : i * 10), y: it.y, z: it.z ?? DEV_Z, on: d.online && isOn(p), light: isLight(p) } : null;
  }).filter((x) => x != null)), [devs, fp.items, isOn]);
  const sig = JSON.stringify([fp.rooms, fp.walls, fp.doors, fp.objs, fp.aps, fp.w, fp.h, fp.meters, fp.ceil, plugs, people.map((p) => [p.id, p.name, p.room]), full, names, theme,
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
    scene.add(root, new THREE.AmbientLight(0xffffff, 1.7));
    const sun = new THREE.DirectionalLight(0xffffff, 1.0);
    sun.position.set(6, 12, 4);
    scene.add(sun);
    const ctl = new OrbitControls(cam, renderer.domElement);
    ctl.enableDamping = true;
    ctl.maxPolarAngle = Math.PI / 2 - 0.08;
    ctl.minDistance = 3;
    ctl.maxDistance = 80;
    const T = { renderer, scene, cam, ctl, root, dirty: true };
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
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    fit();
    // 換深色／淺色：顏色重讀
    const mo = new MutationObserver(() => setTheme((n) => n + 1));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
    let raf = 0;
    const loop = () => {
      ctl.update();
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
    T.renderer.setClearColor(cssColor("--muted"));
    const dark = cssColor("--card").getHSL({ h: 0, s: 0, l: 0 }).l < 0.2;
    const lam = (c: THREE.Color, extra: THREE.MeshLambertMaterialParameters = {}) => new THREE.MeshLambertMaterial({ color: c, ...extra });
    const rooms = fp.rooms || [];

    rooms.forEach((r, i) => {
      const pts = roomPts(r);
      const geo = new THREE.ShapeGeometry(new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(X(x), Z(y)))));
      geo.rotateX(Math.PI / 2);
      const lit = plugs.some((p) => p.on && p.light && inRoom(r, p.x, p.y));
      const m = new THREE.Mesh(geo, lam(lit ? col.floor.clone().lerp(col.lit, dark ? 0.3 : 0.4) : col.floor, { side: THREE.DoubleSide }));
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
    const FULL = fp.ceil || CEIL, H = full ? FULL : LOW, wallMat = lam(col.wall, { transparent: full, opacity: full ? 0.5 : 1 });
    const depthOnly = new THREE.MeshBasicMaterial({ colorWrite: false, transparent: true });
    const glass = new THREE.MeshBasicMaterial({ color: new THREE.Color(0.35, 0.65, 0.95), transparent: true, opacity: 0.35, depthWrite: false });
    // 轉角要接得乾淨：差一兩格的端點先當成同一點；兩道牆接成轉角時一道多伸半個牆厚、另一道縮半個牆厚
    // （各畫到對方的中線會缺一個角；兩道都伸出去又會疊在一起，半透明時疊的地方比較深）
    const src = fp.walls || [], th = (j: number) => src[j].th ?? WALL_T, ends: { x: number; y: number; n: number[] }[] = [];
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
      // 沒接到別道牆的那一頭多伸半個牆厚（跟平面圖的方頭一樣）：端點差一點沒對到的厚牆，看起來才會連在一起
      return (b >= 0 ? -th(b) : th(i)) / 2 / S;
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
      const gaps = (fp.doors || []).filter((d) => d.wall === w.id).map((d) => ({ a: Math.max(0, d.t * L - d.w / 2), b: Math.min(L, d.t * L + d.w / 2), win: !!d.kind, doorTop: Math.min(FULL, d.h ?? DOOR_H),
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
      const tvOn = o.kind === "tv" && plugs.some((p) => p.on && !p.light && /tv|電視/i.test(p.name) && Math.hypot(p.x - o.x, p.y - o.y) * S <= 1.5);
      const g = furniture(o, furnMat, tvOn);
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
    const thing = (x: number, y: number, z: number, mat: THREE.Material, geo: THREE.BufferGeometry, name: string) => {
      const m = new THREE.Mesh(geo, mat);
      m.position.set(X(x), z, Z(y));
      root.add(m);
      const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, z, 6), mat);
      stem.position.set(X(x), z / 2, Z(y));
      root.add(stem);
      if (names && name) {
        const l = label(name, 0.2, "rgba(18,24,34,0.8)");
        l.position.set(X(x), z + 0.28, Z(y));
        root.add(l);
      }
    };
    for (const p of plugs) thing(p.x, p.y, p.z, lam(p.on ? col.on : col.off, p.on ? { emissive: col.on, emissiveIntensity: 0.2 } : {}), new THREE.BoxGeometry(0.16, 0.16, 0.16), p.name);
    for (const a of fp.aps) {
      const it = fp.items[`ap:${a.id}`];
      if (it) thing(it.x, it.y, a.z ?? AP_Z, lam(col.ap), new THREE.CylinderGeometry(0.11, 0.11, 0.07, 20), a.name);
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
    T.dirty = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, failed]);

  return (
    <div className="space-y-3">
      <div ref={box} className="relative h-[min(62vh,36rem)] min-h-80 overflow-hidden rounded-xl border bg-muted" aria-label="立體的家中地圖，可以拖著轉">
        {failed && <p className="absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-muted-foreground">這個瀏覽器開不了立體畫面，請切回「平面」。</p>}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Segmented label="視角" value={top ? "top" : "side"} onChange={(v) => setTop(v === "top")} options={[["side", "斜著看"], ["top", "從上面看"]]} />
        <Segmented label="牆的高度" value={full ? "full" : "low"} onChange={(v) => setFull(v === "full")} options={[["low", "矮牆"], ["full", "全高"]]} />
        <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm"><input type="checkbox" className="size-5 accent-primary" checked={names} onChange={(e) => setNames(e.target.checked)} />顯示名稱</label>
        <span className="text-xs text-muted-foreground">
          {overlay === "coverage" ? "地板的顏色是預估的 Wi-Fi 訊號：深藍最強，越淡越普通，黃到橘是弱。照距離和隔幾道牆估的，不是實際量的。"
            : overlay === "signal" ? "每條線是一個裝置連到它用的基地台：藍的訊號強，淡的普通，橘的弱；半透明的是猜的或離線的。"
            : "拖著轉，兩指或滾輪縮放。亮橘色是開著的，地板變亮的房間有燈開著。"}
        </span>
      </div>
    </div>
  );
}
