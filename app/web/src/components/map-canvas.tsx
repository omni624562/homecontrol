import { useEffect, useRef, useState } from "react";
import { fmt } from "@/lib/format";
import { clearOfWalls, objLit, doorGeom, inRoom, mapShort, nearSeg, roomPath, roomPts, sigQ, shortName, tidyPts, topEdge, withPts, type Floorplan, type FpRoom, type FpWall, OBJ_KINDS, WALL_T, type MapDev, type MapLink, type Pt } from "@/lib/map-model";
import { deviceIcon } from "@/components/icons";
import { Plug as PlugIcon } from "lucide-react";
import { castActive, type CastDev, type Plug } from "@/lib/types";
import { cn } from "@/lib/utils";
import { covColor, type CoverCell } from "@/lib/coverage";

export type MapSel = { kind: "room" | "ap" | "dev" | "wall" | "door" | "obj"; id: string } | null;
// 編輯工具：選取／畫牆／放門
export type MapTool = "select" | "wall" | "door" | "window" | "place";
export type MapLayer = "signal" | "coverage" | "motion" | "activity";
// 建議的位置（虛線）：基地台搬到這裡、或在這裡加一個插座；to：連到哪裡（畫虛線）
export interface MapGhost { id: string; kind: "ap" | "plug"; x: number; y: number; label: string; to?: { x: number; y: number } }
// 地圖上的人：猜到在哪個區域（sure=false 是把握不夠，只是最可能的那間）
export type MapPerson = { id: string; name: string; room: string; roomName: string; sure: boolean; p: number; motion?: boolean };
// corner／edge：拖區域的第 i 個轉角、第 i 道牆（轉角 i 到 i+1）
type Drag = { kind: "item" | "room" | "corner" | "edge" | "wall" | "wallEnd" | "door" | "label" | "obj" | "objSize"; id: string; i?: number };

const STROKE: Record<string, string> = { good: "var(--primary)", mid: "color-mix(in srgb, var(--primary) 45%, var(--card))", weak: "var(--color-orange-500, #f97316)" };
const WARN = "var(--color-orange-500, #f97316)";
export const ROOM_ACTIVE = 0.4; // 跟伺服器 roommotion.ACTIVE 一樣
export const ROOM_STRONG = 1.0;

// 裝置名稱：太長就截短；多孔插座的本體寫「排插・幾孔」（每一孔另外有自己的點）
const devName = (d: MapDev) => (d.plugs.length > 1 ? `排插・${d.plugs.length} 孔` : shortName(d.name, 6));

// 多孔插座每一孔的點：地圖上的代碼「o:插座 ID」
const outletKey = (p: Plug) => `o:${p.id}`;
const OUT_R = 13; // 每孔圓點的半徑
const DOT_R = 13; // 裝置圓點的半徑（跟每孔的點一樣大：中間畫電器圖示，點一下開關）

type XY = { x: number; y: number };

// 兩條線段有沒有交叉（擺預設位置時，不要隔著牆）
function crosses(a: XY, b: XY, c: XY, d: XY) {
  const o = (p: XY, q: XY, r: XY) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
  return o(a, b, c) * o(a, b, d) < 0 && o(c, d, a) * o(c, d, b) < 0;
}

// 還沒擺過的孔：平均排在本體四周，避開牆和地圖邊緣（先選下方，再兩側，最後上方）
function outletRing(fp: Floorplan, at: XY, n: number): XY[] {
  const R = 76, M = 30;
  const order = [90, 45, 135, 0, 180, 315, 225, 270];
  const ok = (deg: number) => {
    const q = { x: at.x + Math.cos((deg * Math.PI) / 180) * R, y: at.y + Math.sin((deg * Math.PI) / 180) * R };
    if (q.x < M || q.y < M || q.x > fp.w - M || q.y > fp.h - M) return false;
    return !(fp.walls || []).some((w) => crosses(at, q, { x: w.x1, y: w.y1 }, { x: w.x2, y: w.y2 }));
  };
  const good = order.filter(ok);
  const pool = good.length >= n ? good : [...good, ...order.filter((d) => !good.includes(d))];
  const picked: number[] = [pool[0]];
  const gap = (a: number, b: number) => Math.min(Math.abs(a - b), 360 - Math.abs(a - b));
  while (picked.length < n) {
    let best = pool.find((d) => !picked.includes(d))!;
    for (const d of pool) if (!picked.includes(d) && Math.min(...picked.map((x) => gap(x, d))) > Math.min(...picked.map((x) => gap(x, best)))) best = d;
    picked.push(best);
  }
  return picked.sort((a, b) => a - b).map((deg) => ({ x: at.x + Math.cos((deg * Math.PI) / 180) * R, y: at.y + Math.sin((deg * Math.PI) / 180) * R }));
}

// 地圖本體：區域、訊號光暈、連線、基地台、裝置；編輯時可以拖曳
export function MapCanvas({
  fp, devs, links, layer, edit, sel, motion, roomHeat = {}, activity = {}, cover, ghosts = [], people = [], tool = "select", onPlace, onChange, onDragEnd, onPick, onTip, powerOf, onPower, casts = [],
}: {
  casts?: CastDev[];
  fp: Floorplan;
  devs: MapDev[];
  links: MapLink[];
  layer: MapLayer;
  edit: boolean;
  sel: MapSel;
  motion: Record<string, number | null>;
  roomHeat?: Record<string, number | null>;
  activity?: Record<string, { v: number; label: string; tone?: "up" | "down" }>; // 活動圖層：0～1 的深淺和顯示的字
  cover?: { cells: CoverCell[]; step: number } | null;
  ghosts?: MapGhost[];
  people?: MapPerson[];
  tool?: MapTool;
  onPlace?: (x: number, y: number) => void; // 放新東西：點了地圖哪裡
  onChange: (fp: Floorplan) => void;
  onDragEnd: () => void;
  onPick: (s: MapSel) => void;
  onTip: (t: string | null) => void;
  // 地圖上直接開關插座：裝置圓點右上角的小電源鈕（看的時候才有）
  powerOf?: (p: Plug) => boolean;
  onPower?: (p: Plug) => void;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const [px, setPx] = useState(900);
  const fpRef = useRef(fp);
  fpRef.current = fp;
  const [zoom, setZoom] = useState<{ s: number; cx?: number; cy?: number }>({ s: 1 });
  const touches = useRef(new Map<number, { x: number; y: number }>());
  const downAt = useRef<{ x: number; y: number } | null>(null); // 按下區域的位置：放開時沒移動才算「點」（有移動是在拖畫面）
  const gesture = useRef<{ d0: number; s0: number; cx: number; cy: number; px0: number; py0: number } | null>(null);

  // 標記大小跟著畫面寬度：手機上地圖縮得很小，標記要放大才看得到
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setPx(el.clientWidth || 900));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const W = fp.w;
  const H = fp.h;
  // 看的時候只顯示有畫東西的範圍（牆、區域、裝置），旁邊留一點邊；編輯時整張畫布都在，才能往空白處畫
  const vb = (() => {
    const xs: number[] = [], ys: number[] = [];
    for (const w of fp.walls || []) { xs.push(w.x1, w.x2); ys.push(w.y1, w.y2); }
    for (const r of fp.rooms || []) for (const [x, y] of roomPts(r)) { xs.push(x); ys.push(y); }
    for (const it of Object.values(fp.items)) { xs.push(it.x); ys.push(it.y); }
    if (edit && !fp.image) { const p = W * 0.015; return { x: -p, y: -p, w: W + 2 * p, h: H + 2 * p }; } // 編輯時四周多露一點，貼邊的牆不會被切一半
    if (edit || fp.image || xs.length < 2) return { x: 0, y: 0, w: W, h: H };
    const pad = Math.max(24, W * 0.03) + DOT_R * 2.6; // 多留一個圓點（最大的時候）的大小，邊邊的不會被切到
    const x0 = Math.max(0, Math.min(...xs) - pad), y0 = Math.max(0, Math.min(...ys) - pad);
    const x1 = Math.min(W, Math.max(...xs) + pad), y1 = Math.min(H, Math.max(...ys) + pad * 1.8);
    return x1 - x0 < W * 0.3 || y1 - y0 < H * 0.3 ? { x: 0, y: 0, w: W, h: H } : { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  })();
  // 放大縮小：zoom.s 倍、以 (cx, cy) 為中心；看的時候兩指縮放、放大後單指拖曳，也可以按 ＋／－
  const zs = Math.max(1, Math.min(5, zoom.s));
  const zw = vb.w / zs, zh = vb.h / zs;
  const zx = Math.max(vb.x, Math.min(vb.x + vb.w - zw, (zoom.cx ?? vb.x + vb.w / 2) - zw / 2));
  const zy = Math.max(vb.y, Math.min(vb.y + vb.h - zh, (zoom.cy ?? vb.y + vb.h / 2) - zh / 2));
  const view = { x: zx, y: zy, w: zw, h: zh };
  // 標記的字在畫面上大約 12px：k = 地圖單位／畫面像素 × 1.1（放大時字不會跟著變大，點之間的距離變大）
  const k = Math.max(1, Math.min(2.6, (vb.w / px) * 1.1)) / zs;
  const showNames = k < 2.3; // 手機上整張縮小時只畫圖示，放大一點就出現名字
  const rooms = fp.rooms || [];
  const placed = devs.filter((d) => fp.items[d.key]);

  // 看的時候（不是編輯）：疊在一起的裝置稍微推開，數字才看得清楚；Wi-Fi 基地台不動。實際位置不變
  const pos: Record<string, { x: number; y: number }> = {};
  for (const d of placed) pos[d.key] = { x: fp.items[d.key].x, y: fp.items[d.key].y };
  // 多孔插座的每一孔（本體擺上去了才畫）
  const outlets = placed.filter((d) => d.plugs.length > 1).flatMap((d) => {
    const ring = outletRing(fp, fp.items[d.key], d.plugs.length);
    return d.plugs.map((p, i) => {
      const key = outletKey(p);
      const at = fp.items[key] || ring[i];
      return { key, p, d, x: at.x, y: at.y };
    });
  });
  // 看的時候每一孔也一起參加「疊在一起就推開」
  if (!edit) for (const o of outlets) pos[o.key] = { x: o.x, y: o.y };
  // 每個插座（單顆的、排插的每一孔）畫在哪：物件的電源線要連到這裡
  const plugAt: Record<string, { x: number; y: number; p: Plug }> = {};
  for (const d of placed) for (const p of d.plugs) plugAt[p.id] = { ...(pos[outletKey(p)] || outlets.find((o) => o.key === outletKey(p)) || pos[d.key]), p };
  const keepIn = () => {
    const m = DOT_R * k + 2;
    for (const v of Object.values(pos)) { v.x = Math.max(m, Math.min(W - m, v.x)); v.y = Math.max(m, Math.min(H - m, v.y)); }
  };
  if (!edit) {
    // 每個裝置連同下面的名字當成一個方框（中心在圓圈下方一點），重疊就往重疊比較少的方向推開
    const bw = (showNames ? 66 : 34) * k, bh = (showNames ? 48 : 34) * k, cy = (showNames ? 9 : 0) * k;
    const fixed = fp.aps.map((a) => fp.items[`ap:${a.id}`]).filter(Boolean);
    const keys = Object.keys(pos);
    for (let it = 0; it < 200; it++) {
      let moved = false;
      for (let i = 0; i < keys.length; i++) {
        const a = pos[keys[i]];
        for (let j = i + 1; j < keys.length; j++) {
          const b = pos[keys[j]];
          const dx = b.x - a.x, dy = b.y - a.y;
          const ox = bw - Math.abs(dx), oy = bh - Math.abs(dy);
          if (ox <= 0 || oy <= 0) continue;
          // 沿著兩個裝置的連線方向推開（一直線排隊的會散開成一圈，比較不會卡住）
          let ux = dx, uy = dy;
          const len = Math.hypot(ux, uy);
          if (len < 0.01) { ux = j % 2 ? 1 : -1; uy = 0.6; } else { ux /= len; uy /= len; }
          const p = Math.min(ox, oy) / 2 + 0.5;
          a.x -= ux * p; a.y -= uy * p; b.x += ux * p; b.y += uy * p;
          moved = true;
        }
        for (const f of fixed) {
          const dx = a.x - f.x, dy = (a.y + cy) - (f.y + 8 * k);
          const ox = (bw + 80 * k) / 2 - Math.abs(dx), oy = (bh + 54 * k) / 2 - Math.abs(dy);
          if (ox <= 0 || oy <= 0) continue;
          if (ox < oy) a.x += (ox + 0.5) * (dx >= 0 ? 1 : -1);
          else a.y += (oy + 0.5) * (dy >= 0 ? 1 : -1);
          moved = true;
        }
        a.x = Math.max(bw / 2, Math.min(W - bw / 2, a.x));
        a.y = Math.max(16 * k, Math.min(H - bh + 16 * k, a.y));
      }
      if (!moved) break;
    }
  }
  const glowR = Math.max(60, Math.min(220, 2.2 / ((fp.meters || 12) / W)));

  // ---- 字的位置：房間名稱、家人名牌、裝置名稱都先試幾個地方，挑不會蓋到圓點、基地台或別的字的 ----
  type Box = { x0: number; y0: number; x1: number; y1: number };
  const overlap = (a: Box, b: Box) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
  const textW = (t: string, size: number) => [...t].reduce((a, c) => a + (c.charCodeAt(0) < 256 ? 0.6 : 1.02), 0) * size;
  const taken: Box[] = [];
  const disc = (x: number, y: number, r: number): Box => ({ x0: x - r, y0: y - r, x1: x + r, y1: y + r });
  for (const d of placed) taken.push(disc(pos[d.key].x, pos[d.key].y, 17 * k));
  for (const a of fp.aps) {
    const it = fp.items[`ap:${a.id}`];
    if (!it) continue;
    taken.push(disc(it.x, it.y, 21 * k));
    if (showNames) {
      const w = textW(shortName(a.name, 9), 11.5 * k);
      taken.push({ x0: it.x - w / 2, y0: it.y + 22 * k, x1: it.x + w / 2, y1: it.y + 38 * k });
    }
  }
  const free = (b: Box) => !taken.some((t) => overlap(t, b));
  const inside = (r: FpRoom, b: Box) => inRoom(r, b.x0, b.y0) && inRoom(r, b.x1, b.y0) && inRoom(r, b.x0, b.y1) && inRoom(r, b.x1, b.y1);
  // 先找區域裡的空位；沒有就試區域外面的備案；都不行才疊在區域裡第一個位置
  const pickBox = (r: FpRoom, cands: Box[], outside: Box[] = []) =>
    cands.find((b) => inside(r, b) && free(b)) ?? outside.find((b) => free(b) && b.x0 >= 0 && b.y0 >= 0 && b.x1 <= W && b.y1 <= H) ?? cands.find((b) => inside(r, b)) ?? cands[0];

  const roomLabel: Record<string, { x: number; y: number }> = {};
  for (const r of rooms) {
    const w = textW(r.name, 15 * k), hh = 19 * k;
    const extra = layer === "motion" && !edit && (roomHeat[r.id] ?? 0) >= ROOM_ACTIVE ? 18 * k : 0;
    const top = topEdge(r), m = 12 * k;
    const at = (x: number, y: number): Box => ({ x0: x - 2 * k, y0: y, x1: x + w + 2 * k, y1: y + hh + extra });
    const b = r.label
      ? at(r.x + r.label[0], r.y + r.label[1])
      : pickBox(r, [
          at(top.left + m, top.y + 8 * k), at(top.right - m - w, top.y + 8 * k),
          at(r.x + m, r.y + r.h - m - hh - extra), at(r.x + r.w - m - w, r.y + r.h - m - hh - extra),
          at(r.x + r.w / 2 - w / 2, r.y + r.h / 2 - hh / 2),
        ]);
    roomLabel[r.id] = { x: b.x0 + 2 * k, y: b.y0 };
    taken.push(b);
  }

  const badgeAt: Record<string, { x: number; y: number }> = {};
  const badgeOut = new Set<string>(); // 名牌放不進房間、擺在外面的房間
  const badgeText = (p: MapPerson, out: boolean) => `${p.name}${p.sure ? "" : "?"}${out ? `・${p.roomName}` : ""}`;
  if (!edit) {
    for (const r of rooms) {
      const here = people.filter((p) => p.room === r.id);
      if (!here.length) continue;
      const hh = 22 * k, m = 8 * k, top = topEdge(r);
      let ws = here.map((p) => textW(badgeText(p, false), 12 * k) + 24 * k);
      let total = ws.reduce((a, b) => a + b, 0) + 6 * k * (ws.length - 1);
      const at = (x: number, y: number): Box => ({ x0: x, y0: y, x1: x + total, y1: y + hh });
      const outside = () => [at(top.right - total, top.y - hh - 4 * k), at(top.left, top.y - hh - 4 * k), at(r.x + r.w / 2 - total / 2, r.y + r.h + 4 * k)];
      let b = pickBox(
        r,
        [at(top.right - m - total, top.y + m), at(top.left + m, top.y + m), at(r.x + r.w - m - total, r.y + r.h - m - hh), at(r.x + m, r.y + r.h - m - hh), at(r.x + r.w / 2 - total / 2, r.y + r.h / 2 - hh / 2)],
        outside(),
      );
      if (b.y1 <= top.y || b.y0 >= r.y + r.h) {
        // 房間太小放不下、名牌被擠到隔壁房間的位置：寫上是哪一間，才不會看成他在隔壁
        badgeOut.add(r.id);
        ws = here.map((p) => textW(badgeText(p, true), 12 * k) + 24 * k);
        total = ws.reduce((a, b) => a + b, 0) + 6 * k * (ws.length - 1);
        const [first, ...rest] = outside();
        b = pickBox(r, [first], rest);
      }
      taken.push(b);
      let x = b.x0;
      here.forEach((p, i) => {
        badgeAt[p.id] = { x, y: b.y0 };
        x += ws[i] + 6 * k;
      });
    }
  }

  keepIn(); // 推開之後，圓點都留在地圖範圍內（邊邊的不會被切一半）
  type DevLabel = { dx: number; dy: number; anchor: "middle" | "start" | "end" };
  const devLabel: Record<string, DevLabel> = {};
  // 名字放在圓點的下、上、右、左，挑第一個不會跟別的字、人名標籤疊到的位置
  function placeLabel(c: { x: number; y: number }, text: string): DevLabel {
    const w = textW(text, 11.5 * k), h = 15 * k, r = (DOT_R + 4) * k;
    const opts: (DevLabel & { b: Box })[] = [
      { dx: 0, dy: DOT_R + 15, anchor: "middle", b: { x0: c.x - w / 2, y0: c.y + r, x1: c.x + w / 2, y1: c.y + r + h } },
      { dx: 0, dy: -DOT_R - 7, anchor: "middle", b: { x0: c.x - w / 2, y0: c.y - r - h, x1: c.x + w / 2, y1: c.y - r } },
      { dx: DOT_R + 5, dy: 4, anchor: "start", b: { x0: c.x + r, y0: c.y - 7 * k, x1: c.x + r + w, y1: c.y + 8 * k } },
      { dx: -DOT_R - 5, dy: 4, anchor: "end", b: { x0: c.x - r - w, y0: c.y - 7 * k, x1: c.x - r, y1: c.y + 8 * k } },
    ];
    const o = showNames && !edit ? opts.find((x) => free(x.b) && x.b.x0 >= 0 && x.b.x1 <= W && x.b.y1 <= H) ?? opts[0] : opts[0];
    if (showNames) taken.push(o.b);
    return o;
  }
  for (const d of placed) {
    const c = pos[d.key];
    devLabel[d.key] = placeLabel(c, devName(d));
  }
  for (const o of outlets) devLabel[o.key] = placeLabel(pos[o.key] || o, mapShort(o.p));

  // 長按（0.5 秒）看詳細；短按交給 onClick（開關）
  const pressed = useRef<string | null>(null);
  const pressTimer = useRef<number | undefined>(undefined);
  const pressStart = (key: string) => {
    pressed.current = null;
    window.clearTimeout(pressTimer.current);
    pressTimer.current = window.setTimeout(() => { pressed.current = "long"; onPick({ kind: "dev", id: key }); }, 500);
  };
  const pressEnd = () => window.clearTimeout(pressTimer.current);

  const point = (e: { clientX: number; clientY: number }) => {
    const el = svg.current!;
    const pt = el.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    return pt.matrixTransform(el.getScreenCTM()!.inverse());
  };

  // 對齊：靠近別的轉角的 x／y 就吸過去（牆才對得齊），不然取整數格（一格約 1 公分；以前取 5 格，移不了小距離）
  const snapper = (f: Floorplan, skip: string) => {
    const xs: number[] = [], ys: number[] = [];
    for (const r of f.rooms || []) if (r.id !== skip) for (const [x, y] of roomPts(r)) { xs.push(x); ys.push(y); }
    for (const w of f.walls || []) if (w.id !== skip) { xs.push(w.x1, w.x2); ys.push(w.y1, w.y2); }
    const near = (v: number, list: number[]) => {
      let best = Math.round(v), gap = 6 * k;
      for (const c of list) if (Math.abs(c - v) < gap) { gap = Math.abs(c - v); best = c; }
      return best;
    };
    return { x: (v: number) => near(v, xs), y: (v: number) => near(v, ys) };
  };

  const startDrag = (e: React.PointerEvent, d: Drag) => {
    if (!edit) return;
    e.preventDefault();
    e.stopPropagation();
    const f0 = fpRef.current;
    const start = point(e);
    if (d.kind === "wall" || d.kind === "wallEnd" || d.kind === "door") return dragWall(d, f0, start);
    if (d.kind === "objSize") {
      // 拉家具的邊改大小：對面那一邊不動，以 5 公分為一格；拉到牆就停
      const o = (f0.objs || []).find((x) => x.id === d.id);
      if (!o) return;
      const u = f0.w / (f0.meters || 12), r = (o.rot * Math.PI) / 180, i = d.i || 0, wide = i < 2, sign = i % 2 ? -1 : 1;
      const ax = (wide ? Math.cos(r) : -Math.sin(r)) * sign, ay = (wide ? Math.sin(r) : Math.cos(r)) * sign, half = ((wide ? o.w : o.d) * u) / 2;
      const fx = o.x - ax * half, fy = o.y - ay * half; // 不動的那一邊的中點
      const mv = (ev: PointerEvent) => {
        const pt = point(ev), f = fpRef.current;
        const len = Math.max(0.1, Math.min(10, Math.round((((pt.x - fx) * ax + (pt.y - fy) * ay) / u) * 20) / 20));
        const n = { ...o, [wide ? "w" : "d"]: len, x: fx + (ax * len * u) / 2, y: fy + (ay * len * u) / 2 };
        const ok = clearOfWalls(f, n, n.x, n.y);
        if (Math.hypot(ok.x - n.x, ok.y - n.y) > 1.5) return; // 會壓到牆：不再變大
        onChange({ ...f, objs: (f.objs || []).map((q) => (q.id === d.id ? { ...q, w: n.w, d: n.d, x: Math.round(n.x * 10) / 10, y: Math.round(n.y * 10) / 10 } : q)) });
      };
      const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); onDragEnd?.(); };
      window.addEventListener("pointermove", mv);
      window.addEventListener("pointerup", up);
      return;
    }
    if (d.kind === "obj") {
      // 家具：整件拖著走
      const o = (f0.objs || []).find((x) => x.id === d.id);
      if (!o) return;
      onPick({ kind: "obj", id: d.id });
      const mv = (ev: PointerEvent) => {
        const pt = point(ev), f = fpRef.current;
        // 家具不能卡在牆裡：壓到牆就停在牆面（會順著牆滑）
        const { x, y } = clearOfWalls(f, o, Math.max(0, Math.min(f.w, o.x + pt.x - start.x)), Math.max(0, Math.min(f.h, o.y + pt.y - start.y)));
        onChange({ ...f, objs: (f.objs || []).map((q) => (q.id === d.id ? { ...q, x, y } : q)) });
      };
      const up = () => { window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); onDragEnd?.(); };
      window.addEventListener("pointermove", mv);
      window.addEventListener("pointerup", up);
      return;
    }
    const origItem = d.kind === "item" ? { ...(f0.items[d.id] || outlets.find((o) => o.key === d.id) || { x: 0, y: 0 }) } : null;
    const origRoom = d.kind === "item" ? null : f0.rooms!.find((r) => r.id === d.id)!;
    const P = origRoom ? roomPts(origRoom) : [];
    const snap = snapper(f0, d.id);
    const parent = d.id.startsWith("o:") ? outlets.find((o) => o.key === d.id)?.d.key : null;
    onPick(d.kind === "item" ? (d.id.startsWith("ap:") ? { kind: "ap", id: d.id.slice(3) } : { kind: "dev", id: parent || d.id }) : { kind: "room", id: d.id });
    const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
    const setRoom = (f: Floorplan, fn: (r: FpRoom) => FpRoom) => onChange({ ...f, rooms: f.rooms!.map((r) => (r.id === d.id ? fn(r) : r)) });
    const move = (ev: PointerEvent) => {
      const pt = point(ev);
      const dx = pt.x - start.x;
      const dy = pt.y - start.y;
      const f = fpRef.current;
      if (origItem) {
        // 插座、基地台不會在牆裡面：拖進牆就停在牆面（牆上的插座就是貼著牆面）
        const at = clearOfWalls(f, { w: 0, d: 0, rot: 0 }, clamp(origItem.x + dx, 0, f.w), clamp(origItem.y + dy, 0, f.h));
        onChange({ ...f, items: { ...f.items, [d.id]: { ...(f.items[d.id] || {}), x: at.x, y: at.y } } });
        return;
      }
      const o = origRoom!;
      if (d.kind === "label") {
        const base = o.label || [roomLabel[o.id].x - o.x, roomLabel[o.id].y - o.y];
        setRoom(f, (r) => ({ ...r, label: [clamp(base[0] + dx, 0, r.w), clamp(base[1] + dy, 0, r.h)] }));
        return;
      }
      if (d.kind === "room") {
        const mx = clamp(dx, -o.x, f.w - o.x - o.w), my = clamp(dy, -o.y, f.h - o.y - o.h);
        setRoom(f, (r) => ({ ...r, x: o.x + mx, y: o.y + my, w: o.w, h: o.h, pts: o.pts ? o.pts.map(([x, y]) => [x + mx, y + my] as Pt) : null }));
        return;
      }
      const n = P.length, i = d.i!;
      const Q = P.map((q) => [...q] as Pt);
      if (d.kind === "corner") {
        // 拖轉角：相鄰的兩道牆跟著移，牆保持水平、垂直（長方形就是改大小）
        const nx = clamp(snap.x(P[i][0] + dx), 0, f.w), ny = clamp(snap.y(P[i][1] + dy), 0, f.h);
        for (const j of [(i + n - 1) % n, (i + 1) % n]) {
          if (P[j][0] === P[i][0]) Q[j][0] = nx;
          else if (P[j][1] === P[i][1]) Q[j][1] = ny;
        }
        Q[i] = [nx, ny];
      } else {
        // 拖牆：整道牆往垂直方向推、拉
        const j = (i + 1) % n;
        if (P[i][0] === P[j][0]) Q[i][0] = Q[j][0] = clamp(snap.x(P[i][0] + dx), 0, f.w);
        else Q[i][1] = Q[j][1] = clamp(snap.y(P[i][1] + dy), 0, f.h);
      }
      setRoom(f, (r) => withPts(r, Q));
    };
    const end = () => {
      removeEventListener("pointermove", move);
      removeEventListener("pointerup", end);
      removeEventListener("pointercancel", end);
      if (d.kind === "corner" || d.kind === "edge") {
        const f = fpRef.current;
        const r = f.rooms!.find((x) => x.id === d.id);
        if (r) setRoom(f, (x) => withPts(x, tidyPts(roomPts(r))));
      }
      onDragEnd();
    };
    addEventListener("pointermove", move);
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
  };

  // 拖牆（整道移動）、拖牆的端點、拖門（沿著牆滑）
  const dragWall = (d: Drag, f0: Floorplan, start: { x: number; y: number }) => {
    const snap = snapper(f0, d.id);
    const door = d.kind === "door" ? (f0.doors || []).find((x) => x.id === d.id) : null;
    const w0 = (f0.walls || []).find((x) => x.id === (door ? door.wall : d.id));
    if (!w0) return;
    onPick({ kind: door ? "door" : "wall", id: d.id });
    const move = (ev: PointerEvent) => {
      const pt = point(ev);
      const f = fpRef.current;
      if (door) {
        const t = nearSeg(pt.x, pt.y, w0).t;
        onChange({ ...f, doors: (f.doors || []).map((x) => (x.id === door.id ? { ...x, t } : x)) });
        return;
      }
      let nw: FpWall;
      if (d.kind === "wall") {
        // 整道牆留在畫布裡（手指拖出地圖外也一樣）：不然存檔時兩端被壓到邊上，牆就縮成一個點、再也點不到
        const lim = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
        const dx = lim(snap.x(w0.x1 + pt.x - start.x) - w0.x1, -Math.min(w0.x1, w0.x2), f.w - Math.max(w0.x1, w0.x2));
        const dy = lim(snap.y(w0.y1 + pt.y - start.y) - w0.y1, -Math.min(w0.y1, w0.y2), f.h - Math.max(w0.y1, w0.y2));
        nw = { ...w0, x1: w0.x1 + dx, y1: w0.y1 + dy, x2: w0.x2 + dx, y2: w0.y2 + dy };
      } else {
        // 端點：另一端不動；接近水平、垂直就拉直（按住 Shift 可以斜的）
        const [ox, oy] = d.i ? [w0.x1, w0.y1] : [w0.x2, w0.y2];
        let x = Math.max(0, Math.min(f.w, snap.x(pt.x))), y = Math.max(0, Math.min(f.h, snap.y(pt.y)));
        if (!ev.shiftKey) { if (Math.abs(x - ox) >= Math.abs(y - oy)) y = oy; else x = ox; }
        if (Math.hypot(x - ox, y - oy) < 5) return; // 兩端疊在一起就不動，牆不會縮成一個點
        nw = d.i ? { ...w0, x2: x, y2: y } : { ...w0, x1: x, y1: y };
      }
      onChange({ ...f, walls: (f.walls || []).map((x) => (x.id === w0.id ? nw : x)) });
    };
    const end = () => {
      removeEventListener("pointermove", move);
      removeEventListener("pointerup", end);
      removeEventListener("pointercancel", end);
      onDragEnd();
    };
    addEventListener("pointermove", move);
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
  };

  // 畫牆：按下去拖到另一端放開（會對齊別的牆和轉角；水平、垂直，按住 Shift 可以斜的）
  const [draft, setDraft] = useState<FpWall | null>(null);
  const meterU = W / (fp.meters || 12); // 一公尺是幾個地圖單位
  const toolDown = (e: React.PointerEvent) => {
    if (tool === "place") {
      // 放新東西是「點」：按下去不攔，拖曳照樣是移動畫面；放開時沒移動才放
      downAt.current = { x: e.clientX, y: e.clientY };
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    const f0 = fpRef.current;
    const p0 = point(e);
    if (tool === "door" || tool === "window") {
      // 放門窗：點在牆上（或牆附近）
      let best: { w: FpWall; t: number; d: number } | null = null;
      for (const w of f0.walls || []) {
        const n = nearSeg(p0.x, p0.y, w);
        if (n.d < 16 * k && (!best || n.d < best.d)) best = { w, t: n.t, d: n.d };
      }
      const win = tool === "window";
      if (!best) return onTip(win ? "窗要放在牆上：點一道牆" : "門要放在牆上：點一道牆");
      const id = `d${Date.now().toString(36)}`;
      const nd = win ? { id, wall: best.w.id, t: best.t, w: Math.round(1.2 * meterU), flip: 0, kind: "win" as const } : { id, wall: best.w.id, t: best.t, w: Math.round(0.9 * meterU), flip: 0 };
      onChange({ ...f0, doors: [...(f0.doors || []), nd] });
      onPick({ kind: "door", id });
      onDragEnd();
      return;
    }
    const snap = snapper(f0, "");
    const x1 = snap.x(p0.x), y1 = snap.y(p0.y);
    const id = `w${Date.now().toString(36)}`;
    let cur: FpWall = { id, x1, y1, x2: x1, y2: y1 };
    setDraft(cur);
    const move = (ev: PointerEvent) => {
      const pt = point(ev);
      let x = snap.x(pt.x), y = snap.y(pt.y);
      if (!ev.shiftKey) { if (Math.abs(x - x1) >= Math.abs(y - y1)) y = y1; else x = x1; }
      cur = { ...cur, x2: x, y2: y };
      setDraft(cur);
    };
    const end = () => {
      removeEventListener("pointermove", move);
      removeEventListener("pointerup", end);
      removeEventListener("pointercancel", end);
      setDraft(null);
      if (Math.hypot(cur.x2 - cur.x1, cur.y2 - cur.y1) < 10) return;
      const f = fpRef.current;
      onChange({ ...f, walls: [...(f.walls || []), cur] });
      onPick({ kind: "wall", id: cur.id });
      onDragEnd();
    };
    addEventListener("pointermove", move);
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
  };

  // 在轉角按兩下：切掉這個角（三分之一見方），變成 L 形；再拖新的轉角調整缺口
  const cutCorner = (id: string, i: number) => {
    const f = fpRef.current;
    const r = f.rooms!.find((x) => x.id === id);
    if (!r) return;
    const P = roomPts(r);
    if (P.length >= 22) return;
    const n = P.length, a = P[(i + n - 1) % n], b = P[i], c = P[(i + 1) % n];
    const p1: Pt = [Math.round(b[0] + (a[0] - b[0]) / 3), Math.round(b[1] + (a[1] - b[1]) / 3)];
    const p3: Pt = [Math.round(b[0] + (c[0] - b[0]) / 3), Math.round(b[1] + (c[1] - b[1]) / 3)];
    const p2: Pt = [p1[0] + p3[0] - b[0], p1[1] + p3[1] - b[1]];
    const Q = [...P.slice(0, i), p1, p2, p3, ...P.slice(i + 1)];
    onChange({ ...f, rooms: f.rooms!.map((x) => (x.id === id ? withPts(x, tidyPts(Q)) : x)) });
    onDragEnd();
  };

  // 在牆的中點按兩下：這道牆多兩個轉角，中間那段就能拉出凹口、凸出去（做成 L 形、凹字形）
  const splitEdge = (id: string, i: number) => {
    const f = fpRef.current;
    const r = f.rooms!.find((x) => x.id === id);
    if (!r) return;
    const P = roomPts(r);
    if (P.length >= 24) return;
    const a = P[i], b = P[(i + 1) % P.length];
    const at = (t: number): Pt => [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t)];
    const Q = [...P.slice(0, i + 1), at(1 / 3), at(2 / 3), ...P.slice(i + 1)];
    onChange({ ...f, rooms: f.rooms!.map((x) => (x.id === id ? { ...withPts(x, Q), pts: Q } : x)) });
    onDragEnd();
  };

  const showLinks = edit || layer === "motion";

  // 看的時候：兩指縮放、放大後單指拖曳（沒放大時單指留給頁面上下捲）
  const zoomTo = (s: number, cx?: number, cy?: number) => setZoom((z) => (s <= 1.02 ? { s: 1 } : { s: Math.min(5, s), cx: cx ?? z.cx ?? view.x + view.w / 2, cy: cy ?? z.cy ?? view.y + view.h / 2 }));
  const gStart = () => {
    const pts = [...touches.current.values()];
    const c = pts.length === 2 ? { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 } : pts[0];
    const m = point({ clientX: c.x, clientY: c.y });
    gesture.current = { d0: pts.length === 2 ? Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) : 0, s0: zs, cx: view.x + view.w / 2, cy: view.y + view.h / 2, px0: c.x, py0: c.y };
    return m;
  };
  const onDown = (e: React.PointerEvent) => {
    // 編輯時也可以移動畫面：按在空白的地方（沒按到牆、區域、裝置）拖曳；按到東西是拖那個東西（它們自己攔下來了）
    if (e.pointerType === "mouse" && zs <= 1) return;
    touches.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (touches.current.size === 2 || zs > 1) gStart();
  };
  const onMove = (e: React.PointerEvent) => {
    if (!touches.current.has(e.pointerId)) return;
    touches.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const g = gesture.current;
    if (!g) return;
    const pts = [...touches.current.values()];
    const upp = view.w / Math.max(1, px); // 地圖單位／畫面像素
    if (pts.length === 2 && g.d0) {
      const d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      const c = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
      setZoom({ s: Math.max(1, Math.min(5, (g.s0 * d) / g.d0)), cx: g.cx - (c.x - g.px0) * upp, cy: g.cy - (c.y - g.py0) * upp });
    } else if (pts.length === 1 && zs > 1) {
      setZoom({ s: zs, cx: g.cx - (pts[0].x - g.px0) * upp, cy: g.cy - (pts[0].y - g.py0) * upp });
    }
  };
  const onUp = (e: React.PointerEvent) => {
    touches.current.delete(e.pointerId);
    gesture.current = null;
    if (touches.current.size) gStart();
    if (zoom.s < 1.05 && zoom.s !== 1) setZoom({ s: 1 });
  };

  // 滾輪：按住 Ctrl 是縮放；放大之後直接滾是移動畫面（Shift 或觸控板左右滑 = 左右移），編輯中也一樣
  // 要自己掛（不能用 onWheel）：React 的滾輪事件是 passive，擋不住整頁跟著捲
  const wheel = useRef<(e: WheelEvent) => void>(() => {});
  wheel.current = (e) => {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      const m = point(e);
      zoomTo(zs * (e.deltaY < 0 ? 1.15 : 1 / 1.15), m.x, m.y);
      return;
    }
    if (zs <= 1) return;
    e.preventDefault();
    const upp = view.w / Math.max(1, px), line = e.deltaMode === 1 ? 32 : 1;
    const dx = (e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX) * line, dy = (e.shiftKey && !e.deltaX ? 0 : e.deltaY) * line;
    setZoom({ s: zs, cx: view.x + view.w / 2 + dx * upp, cy: view.y + view.h / 2 + dy * upp });
  };
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const h = (e: WheelEvent) => wheel.current(e);
    el.addEventListener("wheel", h, { passive: false });
    return () => el.removeEventListener("wheel", h);
  }, []);

  return (
    <div className="relative">
    <svg
      ref={svg}
      viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
      role="img"
      aria-label="訊號地圖"
      className={cn("block h-auto w-full rounded-xl bg-muted select-none", edit || zs > 1 ? "touch-none" : "touch-pan-y")}
      onClick={(e) => e.target === e.currentTarget && !edit && onPick(null)}
      onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}
    >
      <defs>
        <filter id="map-cov-blur" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation={(cover?.step || 20) * 0.6} /></filter>
        <clipPath id="map-rooms">{rooms.map((r) => <path key={r.id} d={roomPath(r)} />)}</clipPath>
        {(["good", "mid", "weak"] as const).map((q) => (
          <radialGradient key={q} id={`map-g-${q}`}>
            <stop offset="0" stopColor={STROKE[q]} stopOpacity={0.22} />
            <stop offset="1" stopColor={STROKE[q]} stopOpacity={0} />
          </radialGradient>
        ))}
      </defs>
      {edit && <rect x={0} y={0} width={W} height={H} fill="none" className="pointer-events-none stroke-muted-foreground/50" strokeWidth={1.2 * k} strokeDasharray={`${6 * k} ${5 * k}`}><title>畫布邊界：上面的「加大範圍」可以往外加</title></rect>}
      {fp.image && <image href={`/api/floorplan/image?v=${encodeURIComponent(fp.image)}`} x={0} y={0} width={W} height={H} preserveAspectRatio="xMidYMid meet" opacity={0.55} />}
      <g>{rooms.map((r) => <path key={r.id} d={roomPath(r)} className="fill-card" />)}</g>
      {layer === "signal" && (
        <g clipPath="url(#map-rooms)">
          {placed.filter((d) => d.online && d.rssi != null).map((d) => (
            <circle key={d.key} cx={fp.items[d.key].x} cy={fp.items[d.key].y} r={glowR.toFixed(0)} fill={`url(#map-g-${sigQ(d.rssi!)})`} />
          ))}
        </g>
      )}
      {layer === "coverage" && !edit && cover && (
        <g clipPath="url(#map-rooms)" filter="url(#map-cov-blur)" className="pointer-events-none">
          {cover.cells.map((c, i) => {
            return <rect key={i} x={c.x - cover.step / 2 - 0.5} y={c.y - cover.step / 2 - 0.5} width={cover.step + 1} height={cover.step + 1} fill={covColor(c.v)} />;
          })}
        </g>
      )}
      {layer === "motion" && !edit && rooms.map((r) => {
        // 房間的動靜：整間染成橘色，越熱越深
        const h = roomHeat[r.id];
        return h != null && h >= 0.25 ? <path key={`heat-${r.id}`} d={roomPath(r)} fill={WARN} fillOpacity={Math.min(0.4, 0.04 + h * 0.2)} className="pointer-events-none" /> : null;
      })}
      {layer === "activity" && !edit && rooms.map((r) => {
        // 活動：攝影機看到人的時間，整間染成藍色，越常有人越深
        const a = activity[r.id];
        return a && a.v > 0 ? <path key={`act-${r.id}`} d={roomPath(r)} fill="var(--primary)" fillOpacity={0.06 + a.v * 0.45} className="pointer-events-none" /> : null;
      })}
      {rooms.map((r) => {
        const isSel = edit && sel?.kind === "room" && sel.id === r.id;
        const h = layer === "motion" && !edit ? roomHeat[r.id] : null;
        const lb = roomLabel[r.id];
        return (
          <g key={r.id}>
            <path
              d={roomPath(r)}
              fill="transparent"
              className={cn(isSel ? "stroke-primary" : "stroke-border", edit && "cursor-move")}
              strokeWidth={isSel ? 3 : 1.5}
              // 編輯時區域要先點一下選起來才拖得動；沒選的區域按住拖是移動整張圖（區域常常鋪滿整個家，不然沒地方可以拖畫面）
              onPointerDown={(e) => { if (!edit || isSel) startDrag(e, { kind: "room", id: r.id }); else downAt.current = { x: e.clientX, y: e.clientY }; }}
              onClick={edit && !isSel ? (e) => { const d = downAt.current; if (!d || Math.hypot(e.clientX - d.x, e.clientY - d.y) < 8) onPick({ kind: "room", id: r.id }); } : undefined}
            />
            <text x={lb.x} y={lb.y + 16 * k} className={cn("fill-muted-foreground font-semibold select-none", edit ? "cursor-move" : "pointer-events-none")} style={{ fontSize: 15 * k }}
              onPointerDown={(e) => startDrag(e, { kind: "label", id: r.id })}>{edit && <title>拖曳可以移動名稱</title>}{r.name}</text>
            {layer === "activity" && !edit && activity[r.id] && (
              <text x={lb.x} y={lb.y + 34 * k} className="pointer-events-none font-semibold" fill={activity[r.id].tone === "up" ? WARN : "var(--primary)"} style={{ fontSize: 12 * k }}>{activity[r.id].label}</text>
            )}
            {h != null && h >= ROOM_ACTIVE && (
              <text x={lb.x} y={lb.y + 34 * k} className="pointer-events-none font-semibold" fill={WARN} style={{ fontSize: 12 * k }}>{h >= ROOM_STRONG ? "有人走動" : "有動靜"}</text>
            )}
          </g>
        );
      })}
      {(fp.objs || []).map((o) => {
        // 物件的電源線：從它插的那個插座連過來
        const at = o.plug ? plugAt[o.plug] : null;
        return at ? <line key={`cord-${o.id}`} x1={at.x} y1={at.y} x2={o.x} y2={o.y} stroke="var(--muted-foreground)" strokeOpacity={0.6} strokeWidth={1.2 * k} strokeDasharray={`${3 * k} ${3 * k}`} className="pointer-events-none" /> : null;
      })}
      {[...(fp.objs || [])].sort((a, b) => (a.z || 0) - (b.z || 0)).map((o) => {
        // 家具：照實際大小畫成一塊（放得高的後畫，例如櫃子上的電視疊在櫃子上面），正面那一邊畫粗（看得出朝哪）
        const u = fp.w / (fp.meters || 12), w = o.w * u, d = o.d * u;
        const isSel = edit && sel?.kind === "obj" && sel.id === o.id;
        const label = o.name || OBJ_KINDS[o.kind]?.name || "";
        // 有接插座的物件：開著變亮色（燈多一圈光）；看的時候點它就是開關那個插座
        const plug = o.plug ? plugAt[o.plug]?.p : null;
        // 連到 Chromecast 的電視、智慧螢幕：照它在不在播
        const cast = o.cast ? casts.find((c) => c.id === o.cast) : undefined, casting = castActive(cast);
        const live = !!plug && !!powerOf?.(plug), on = objLit(o, live, plug?.power) || casting;
        const canFlip = !edit && !!plug && plug.online && !!onPower;
        const tip = [plug ? `${label}（插在${plug.name}）：${!plug.online ? "連不上" : on ? "開著" : live ? "插座有電，它自己的開關沒開或不知道" : "關著"}` : "",
          cast ? `${plug ? "" : label + "："}${cast.name} ${casting ? `${cast.state === "PAUSED" ? "暫停在" : "在播"}「${cast.title || cast.app}」（${cast.app}）` : cast.online ? "沒在播" : "連不上"}` : ""].filter(Boolean).join("；");
        return (
          <g key={o.id} transform={`translate(${o.x} ${o.y})`} className={edit ? "cursor-move" : canFlip ? "cursor-pointer" : "pointer-events-none"}
            role={canFlip ? "button" : undefined} aria-label={canFlip ? `${tip}，點一下${live ? "關掉" : "打開"}插座` : undefined}
            onPointerDown={(e) => startDrag(e, { kind: "obj", id: o.id })}
            onClick={(e) => { if (!canFlip) return; e.stopPropagation(); onPower!(plug!); }}
            onMouseEnter={tip ? () => onTip(tip) : undefined} onMouseLeave={tip ? () => onTip(null) : undefined}>
            {on && (o.kind === "lamp" || o.kind === "uplamp" || o.kind === "desklamp" || o.kind === "downlight") && <circle r={(o.kind === "desklamp" ? 0.35 : o.kind === "downlight" ? 0.5 + Math.min(o.w, o.d) * 3 : 0.9) * u} className="pointer-events-none fill-amber-400" fillOpacity={0.22} />}
            {on && o.kind === "water" && <circle r={0.7 * u} className="pointer-events-none fill-sky-400" fillOpacity={0.25} />}
            {on && o.kind === "striplight" && <rect x={-(w + 0.5 * u) / 2} y={-0.45 * u} width={w + 0.5 * u} height={0.9 * u} rx={0.2 * u} transform={`rotate(${o.rot})`} className="pointer-events-none fill-amber-400" fillOpacity={0.22} />}
            {canFlip && Math.min(w, d) < 30 * k && <circle r={15 * k} fill="transparent" />}
            <g transform={`rotate(${o.rot})`}>
              <rect x={-w / 2} y={-d / 2} width={w} height={d} rx={Math.min(4, w / 6, d / 6)}
                className={cn(o.kind === "pillar" ? "fill-foreground" : on ? (o.kind === "water" ? "fill-sky-300 dark:fill-sky-600" : "fill-amber-300 dark:fill-amber-500") : "fill-muted", isSel ? "stroke-primary" : o.kind === "pillar" ? "stroke-foreground" : "stroke-muted-foreground/60")} fillOpacity={o.kind === "pillar" ? 0.75 : 1} strokeWidth={isSel ? 2.5 : 1.2} />
              {o.kind !== "pillar" && <line x1={-w / 2 + 2} y1={d / 2 - 1.5} x2={w / 2 - 2} y2={d / 2 - 1.5} className={isSel ? "stroke-primary" : "stroke-muted-foreground/60"} strokeWidth={3} strokeLinecap="round" />}
            </g>
            {Math.min(w, d) > 14 * k && (o.kind !== "pillar" || o.name) && <text textAnchor="middle" y={4 * k} className={cn("pointer-events-none select-none", o.kind === "pillar" ? "fill-background" : "fill-muted-foreground")} style={{ fontSize: 11 * k }}>{label}</text>}
            {casting && cast?.app && (() => {
              // 正在播：物件下面一個小標籤寫 App（暫停時是 ❚❚）
              const t = `${cast.state === "PAUSED" ? "❚❚" : "▶"} ${cast.app}`, bw = textW(t, 11 * k) + 14 * k;
              return (
                <g className="pointer-events-none" transform={`translate(${-bw / 2} ${Math.max(w, d) / 2 + 4 * k})`}>
                  <rect width={bw} height={18 * k} rx={9 * k} className="fill-primary" />
                  <text x={7 * k} y={13 * k} className="fill-primary-foreground font-semibold" style={{ fontSize: 11 * k }}>{t}</text>
                </g>
              );
            })()}
          </g>
        );
      })}
      {!edit && rooms.map((r) => {
        // 人：名牌放在上面算好的空位（預設區域右上角），同一間有好幾個人就排成一列
        const here = people.filter((p) => p.room === r.id);
        return here.map((p) => {
          const label = badgeText(p, badgeOut.has(r.id));
          const w = textW(label, 12 * k) + 24 * k, h = 22 * k;
          const { x, y: by } = badgeAt[p.id];
          const top = { y: by - 8 * k };
          const tip = (p.sure ? `${p.name} 大概在${p.roomName}（${Math.round(p.p * 100)}% 把握）` : `${p.name} 可能在${p.roomName}（${Math.round(p.p * 100)}%，不確定）`) + (p.motion ? "・那間剛有動靜" : "");
          return (
            <g key={p.id} opacity={p.sure ? 1 : 0.6} onMouseEnter={() => onTip(tip)} onMouseLeave={() => onTip(null)}>
              <title>{tip}</title>
              <rect x={x} y={top.y + 8 * k} width={w} height={h} rx={h / 2} className={p.sure ? "fill-foreground" : "fill-card stroke-foreground"}
                strokeWidth={1.5 * k} strokeDasharray={p.sure ? undefined : `${3 * k} ${3 * k}`} />
              <circle cx={x + 11 * k} cy={top.y + 8 * k + h / 2} r={3.5 * k} className="fill-emerald-500" />
              <text x={x + 18 * k} y={top.y + 8 * k + h / 2 + 4.3 * k} className={cn("font-semibold", p.sure ? "fill-background" : "fill-foreground")} style={{ fontSize: 12 * k }}>{label}</text>
            </g>
          );
        });
      })}
      {(() => {
        // 實牆（門的地方挖空）和門
        const walls = (fp.walls || []).filter((w) => Math.hypot(w.x2 - w.x1, w.y2 - w.y1) >= 1); // 沒有長度的牆不畫：只會留一個點不到的黑點
        const doors = (fp.doors || []).map((dr) => ({ dr, w: walls.find((x) => x.id === dr.wall) })).filter((x) => x.w);
        // 牆照實際厚度畫（跟立體圖、家具貼牆的位置一致）；太細看不到，最少留一點寬度
        const ww = (w: FpWall) => Math.max((w.th ?? WALL_T) * meterU, 2.5 * k);
        const all = draft ? [...walls, draft] : walls;
        if (!all.length) return null;
        return (
          <g>
            <mask id="map-door-gaps" maskUnits="userSpaceOnUse" x={0} y={0} width={W} height={H}>
              <rect x={0} y={0} width={W} height={H} fill="white" />
              {doors.map(({ dr, w }) => { const g = doorGeom(w!, dr); return <line key={dr.id} x1={g.a[0]} y1={g.a[1]} x2={g.b[0]} y2={g.b[1]} stroke="black" strokeWidth={ww(w!) + 4} />; })}
            </mask>
            {/* 整組一起變淡：一道一道各自半透明的話，牆接在一起的地方會疊成比較深的方塊 */}
            <g mask="url(#map-door-gaps)" opacity={0.75}>
              {all.map((w) => {
                const isSel = edit && sel?.kind === "wall" && sel.id === w.id;
                return (
                  <line key={w.id} x1={w.x1} y1={w.y1} x2={w.x2} y2={w.y2} strokeLinecap="square" strokeWidth={ww(w)}
                    className={cn(isSel ? "stroke-primary" : "stroke-foreground", w === draft && "opacity-60")} />
                );
              })}
            </g>
            {doors.map(({ dr, w }) => {
              const g = doorGeom(w!, dr);
              const isSel = edit && sel?.kind === "door" && sel.id === dr.id;
              if (dr.kind) {
                // 窗：牆上的細框＋中間一條玻璃；落地窗再加兩片錯開的拉門
                const L = Math.hypot(g.b[0] - g.a[0], g.b[1] - g.a[1]) || 1;
                const nx = -(g.b[1] - g.a[1]) / L, ny = (g.b[0] - g.a[0]) / L;
                const o = ww(w!) / 2;
                const ln = (s0: number, s1: number, off: number, sw: number, key: string) => (
                  <line key={key} x1={g.a[0] + (g.b[0] - g.a[0]) * s0 + nx * off} y1={g.a[1] + (g.b[1] - g.a[1]) * s0 + ny * off}
                    x2={g.a[0] + (g.b[0] - g.a[0]) * s1 + nx * off} y2={g.a[1] + (g.b[1] - g.a[1]) * s1 + ny * off} strokeWidth={sw} />
                );
                const thin = Math.max(1.2, 0.7 * k);
                return (
                  <g key={dr.id} fill="none" strokeLinecap="butt">
                    <g className={isSel ? "stroke-primary" : "stroke-foreground/70"}>
                      {ln(0, 1, o, thin, "o1")}
                      {ln(0, 1, -o, thin, "o2")}
                      <line x1={g.a[0] + nx * o} y1={g.a[1] + ny * o} x2={g.a[0] - nx * o} y2={g.a[1] - ny * o} strokeWidth={thin} />
                      <line x1={g.b[0] + nx * o} y1={g.b[1] + ny * o} x2={g.b[0] - nx * o} y2={g.b[1] - ny * o} strokeWidth={thin} />
                    </g>
                    <g className={isSel ? "stroke-primary" : "stroke-sky-500"}>
                      {dr.kind === "fwin" ? (
                        <>
                          {ln(0, 0.55, o * 0.35, Math.max(2, 1.2 * k), "p1")}
                          {ln(0.45, 1, -o * 0.35, Math.max(2, 1.2 * k), "p2")}
                        </>
                      ) : ln(0, 1, 0, Math.max(1.5, 0.9 * k), "g")}
                    </g>
                  </g>
                );
              }
              return (
                <g key={dr.id} className={isSel ? "stroke-primary" : "stroke-foreground/60"} fill="none">
                  <line x1={g.hinge[0]} y1={g.hinge[1]} x2={g.open[0]} y2={g.open[1]} strokeWidth={Math.max(2.5, 1.4 * k)} strokeLinecap="round" />
                  <path d={`M${g.open[0]},${g.open[1]} A${g.w},${g.w} 0 0 ${g.sweep} ${g.shut[0]},${g.shut[1]}`} strokeWidth={Math.max(1.2, 0.8 * k)} strokeDasharray={`${4 * k} ${3 * k}`} />
                </g>
              );
            })}
            {edit && tool === "select" && walls.map((w) => (
              <line key={`hit-${w.id}`} x1={w.x1} y1={w.y1} x2={w.x2} y2={w.y2} stroke="transparent" strokeWidth={16 * k} className="cursor-move"
                onPointerDown={(e) => startDrag(e, { kind: "wall", id: w.id })}><title>牆：拖曳移動</title></line>
            ))}
            {edit && tool === "select" && doors.map(({ dr, w }) => {
              const g = doorGeom(w!, dr);
              return (
                // 點得到的範圍只有開口那一段牆（加寬一點好點）。以前是一個跟門窗一樣寬的圓，寬的窗會蓋住旁邊的家具，點家具變成選到窗
                <line key={`hit-${dr.id}`} x1={g.a[0]} y1={g.a[1]} x2={g.b[0]} y2={g.b[1]} stroke="transparent" strokeWidth={Math.max(ww(w!) + 8 * k, 20 * k)}
                  className={Math.abs(w!.x1 - w!.x2) > Math.abs(w!.y1 - w!.y2) ? "cursor-ew-resize" : "cursor-ns-resize"}
                  onPointerDown={(e) => startDrag(e, { kind: "door", id: dr.id })}><title>{dr.kind ? "窗" : "門"}：沿著牆拖曳</title></line>
              );
            })}
            {/* 很薄的東西（掛在牆上的電視）整個在牆的點選範圍裡，會點不到：在最上面再補一塊它自己的 */}
            {edit && tool === "select" && (fp.objs || []).filter((o) => Math.min(o.w, o.d) * meterU < 16 * k).map((o) => (
              <rect key={`hit-${o.id}`} transform={`translate(${o.x} ${o.y}) rotate(${o.rot})`} x={(-o.w * meterU) / 2} y={(-o.d * meterU) / 2} width={o.w * meterU} height={o.d * meterU}
                fill="transparent" className="cursor-move" onPointerDown={(e) => startDrag(e, { kind: "obj", id: o.id })} />
            ))}
            {/* 選到的家具：四邊各一個把手，拉它改寬、改深 */}
            {edit && tool === "select" && sel?.kind === "obj" && (fp.objs || []).filter((o) => o.id === sel.id).map((o) => {
              const hw = (o.w * meterU) / 2, hd = (o.d * meterU) / 2, s = 5 * k;
              return (
                <g key={`size-${o.id}`} transform={`translate(${o.x} ${o.y}) rotate(${o.rot})`}>
                  {([[hw, 0], [-hw, 0], [0, hd], [0, -hd]] as const).map(([x, y], i) => (
                    <g key={i} className={(i < 2) === (Math.round(o.rot / 90) % 2 === 0) ? "cursor-ew-resize" : "cursor-ns-resize"} onPointerDown={(e) => startDrag(e, { kind: "objSize", id: o.id, i })}>
                      <circle cx={x} cy={y} r={s * 2.4} fill="transparent" />
                      <rect x={x - s} y={y - s} width={s * 2} height={s * 2} rx={s * 0.4} className="fill-card stroke-primary" strokeWidth={1.8 * k} />
                      <title>{i < 2 ? "拉這裡改寬" : "拉這裡改深"}</title>
                    </g>
                  ))}
                </g>
              );
            })}
          </g>
        );
      })()}
      {showLinks && (
        <g>
          {links.map((l) => {
            const m = motion[l.dev.key];
            const hot = layer === "motion" && !edit && m != null && m > 0.15;
            return (
              <line
                key={l.dev.key}
                x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2}
                strokeLinecap="round"
                stroke={hot ? WARN : "var(--muted-foreground)"}
                strokeWidth={((hot ? 3 + Math.min(m!, 3) * 1.5 : 2.5) * k).toFixed(1)}
                strokeDasharray={hot ? undefined : l.q === "ok" ? "10 8" : l.q === "poor" ? "3 9" : undefined}
                opacity={hot ? Math.min(1, 0.35 + m! / 3) : l.q === "good" ? 0.6 : l.q === "ok" ? 0.45 : 0.3}
              />
            );
          })}
        </g>
      )}
      {!edit && ghosts.map((g) => (
        <g key={g.id} className="pointer-events-none">
          {g.to && <line x1={g.to.x} y1={g.to.y} x2={g.x} y2={g.y} className={g.kind === "ap" ? "stroke-primary" : "stroke-emerald-600"} strokeWidth={2 * k} strokeDasharray={`${6 * k} ${5 * k}`} opacity={0.8} />}
          <g transform={`translate(${g.x} ${g.y}) scale(${k.toFixed(2)})`}>
            <circle r={g.kind === "ap" ? 18 : 15} className={cn("fill-card", g.kind === "ap" ? "stroke-primary" : "stroke-emerald-600")} strokeWidth={2.5} strokeDasharray="5 4" fillOpacity={0.85} />
            {g.kind === "ap" ? (
              <path d="M-9,-1 Q0,-10 9,-1 M-5,3 Q0,-2 5,3" fill="none" className="stroke-primary" strokeWidth={2.2} strokeLinecap="round" />
            ) : (
              <path d="M-6,0 H6 M0,-6 V6" className="stroke-emerald-600" strokeWidth={2.5} strokeLinecap="round" />
            )}
            <text y={g.kind === "ap" ? 34 : 30} textAnchor="middle" className={cn("font-semibold", g.kind === "ap" ? "fill-primary" : "fill-emerald-700 dark:fill-emerald-400")}
              style={{ fontSize: 11.5, paintOrder: "stroke", stroke: "var(--card)", strokeWidth: 3, strokeLinejoin: "round" }}>{g.label}</text>
          </g>
        </g>
      ))}
      {fp.aps.filter((a) => fp.items[`ap:${a.id}`]).map((a) => {
        const it = fp.items[`ap:${a.id}`];
        const isSel = sel?.kind === "ap" && sel.id === a.id;
        return (
          <g
            key={a.id}
            transform={`translate(${it.x} ${it.y}) scale(${k.toFixed(2)})`}
            className={edit ? "cursor-grab" : "cursor-pointer"}
            onPointerDown={(e) => startDrag(e, { kind: "item", id: `ap:${a.id}` })}
            onClick={() => !edit && onPick({ kind: "ap", id: a.id })}
            onMouseEnter={() => onTip(a.name)}
            onMouseLeave={() => onTip(null)}
          >
            <circle r={18} className="fill-primary stroke-card" strokeWidth={isSel ? 6 : 3} style={{ filter: "drop-shadow(0 2px 4px rgb(37 99 235 / .35))" }} />
            <path d="M-9,-1 Q0,-10 9,-1 M-5,3 Q0,-2 5,3" fill="none" className="stroke-card" strokeWidth={2.2} strokeLinecap="round" />
            <circle cy={7} r={2.3} className="fill-card" />
            {(showNames || isSel) && (
              <text y={34} textAnchor="middle" className="fill-primary font-semibold" style={{ fontSize: 11.5, paintOrder: "stroke", stroke: "var(--card)", strokeWidth: 3, strokeLinejoin: "round" }}>{shortName(a.name, 9)}</text>
            )}
          </g>
        );
      })}
      {outlets.map((o) => {
        const at = pos[o.d.key];
        const me = pos[o.key] || o;
        const on = !!powerOf?.(o.p);
        const Icon = deviceIcon(o.p);
        const tip = `${o.p.name}（${devName(o.d)}的一孔）：${!o.p.online ? "連不上" : on ? "開著" : "關著"}`;
        return (
          <g key={o.key}>
            <line x1={at.x} y1={at.y} x2={me.x} y2={me.y} stroke="var(--muted-foreground)" strokeOpacity={0.45} strokeWidth={1.2 * k} strokeDasharray={`${3 * k} ${3 * k}`} />
            <g transform={`translate(${me.x} ${me.y}) scale(${k.toFixed(2)})`} className={edit ? "cursor-grab" : "cursor-pointer"}
              role={edit ? undefined : "button"} aria-label={edit ? undefined : `${tip}，點一下${on ? "關閉" : "打開"}`}
              onPointerDown={(e) => startDrag(e, { kind: "item", id: o.key })}
              onClick={(e) => { if (edit || !onPower || !o.p.online) return; e.stopPropagation(); onPower(o.p); }}
              onMouseEnter={() => onTip(tip)} onMouseLeave={() => onTip(null)}>
              <title>{tip}</title>
              <circle r={OUT_R + 7} fill="transparent" />
              <circle r={OUT_R} className={on ? "fill-primary" : "fill-card"} stroke={on ? "var(--card)" : "var(--muted-foreground)"} strokeWidth={on ? 2 : 1.5}
                strokeDasharray={o.p.online ? undefined : "3 2"} style={{ filter: "drop-shadow(0 1px 2px rgb(15 23 42 / .22))" }} />
              <Icon x={-8} y={-8} width={16} height={16} strokeWidth={2.2} color={on ? "var(--primary-foreground)" : "var(--muted-foreground)"} aria-hidden />
              {showNames && devLabel[o.key] && (
                <text x={devLabel[o.key].dx} y={devLabel[o.key].dy} textAnchor={devLabel[o.key].anchor} className="fill-foreground font-semibold" style={{ fontSize: 11, paintOrder: "stroke", stroke: "var(--card)", strokeWidth: 3, strokeLinejoin: "round" }}>{mapShort(o.p)}</text>
              )}
            </g>
          </g>
        );
      })}
      {placed.map((d) => {
        const it = pos[d.key];
        const m = motion[d.key];
        const q = d.online && d.rssi != null ? sigQ(d.rssi) : null;
        const isSel = sel?.kind === "dev" && sel.id === d.key;
        const hot = layer === "motion" && m != null && m > 0.15;
        const single = d.plugs.length === 1 ? d.plugs[0] : null;
        const pw = !!single && !!powerOf?.(single);
        const Icon = single ? deviceIcon(single) : d.plugs.length ? PlugIcon : deviceIcon(d.name);
        // 數字（訊號或擾動）平常不顯示：選取時、或訊號弱、或動靜層擾動明顯時才出現
        const showNum = isSel || (layer !== "motion" && q === "weak") || (layer === "motion" && hot);
        const canFlip = !edit && !!single && d.online && !!onPower;
        const tip = `${d.full}：${single ? `${pw ? "開著" : "關著"}・` : ""}${d.online ? `訊號 ${d.rssi ?? "—"} dBm` : "離線"}${m != null ? `・擾動 ${fmt(m, 1)}` : ""}${canFlip ? "（點一下開關，長按看詳細）" : ""}`;
        return (
          <g
            key={d.key}
            transform={`translate(${it.x} ${it.y}) scale(${k.toFixed(2)})`}
            className={edit ? "cursor-grab" : "cursor-pointer"}
            role={edit ? undefined : "button"}
            aria-label={tip}
            onPointerDown={(e) => { startDrag(e, { kind: "item", id: d.key }); if (!edit) pressStart(d.key); }}
            onPointerUp={pressEnd}
            onPointerLeave={pressEnd}
            onContextMenu={(e) => { if (edit) return; e.preventDefault(); onPick({ kind: "dev", id: d.key }); }}
            onClick={() => {
              if (edit) return;
              if (pressed.current === "long") { pressed.current = null; return; }
              if (canFlip) onPower!(single!); else onPick({ kind: "dev", id: d.key });
            }}
            onMouseEnter={() => onTip(tip)}
            onMouseLeave={() => onTip(null)}
          >
            <title>{tip}</title>
            {hot && <circle r={DOT_R + 4 + Math.min(m!, 3) * 5} fill={WARN} fillOpacity={Math.min(1, m! / 3) * 0.3 + 0.12} />}
            <circle r={DOT_R + 7} fill="transparent" />
            <circle
              r={DOT_R}
              className={pw ? "fill-primary" : "fill-card"}
              stroke={!d.online ? "var(--muted-foreground)" : q ? STROKE[q] : "var(--primary)"}
              strokeDasharray={d.online ? undefined : "3 3"}
              strokeWidth={isSel || hot ? 4 : 3}
              style={{ filter: "drop-shadow(0 1px 2px rgb(15 23 42 / .2))" }}
            />
            <Icon x={-8} y={-8} width={16} height={16} strokeWidth={2.2} color={pw ? "var(--primary-foreground)" : "var(--muted-foreground)"} aria-hidden />
            {showNum && (
              <g transform={`translate(${DOT_R - 1} ${-DOT_R + 1})`}>
                <rect x={-2} y={-8} width={26} height={14} rx={7} className="fill-card" stroke={q ? STROKE[q] : "var(--muted-foreground)"} strokeWidth={1.5} />
                <text x={11} y={2.6} textAnchor="middle" className={cn("font-bold tabular-nums", q === "weak" ? "fill-orange-600" : "fill-foreground")} style={{ fontSize: 9.5 }}>
                  {layer === "motion" ? (m == null ? "·" : fmt(m, 1)) : d.rssi ?? "—"}
                </text>
              </g>
            )}
            {(showNames || isSel) && (
              <text x={devLabel[d.key].dx} y={devLabel[d.key].dy} textAnchor={devLabel[d.key].anchor} className="fill-muted-foreground font-medium" style={{ fontSize: 11.5, paintOrder: "stroke", stroke: "var(--card)", strokeWidth: 3, strokeLinejoin: "round" }}>{devName(d)}</text>
            )}
          </g>
        );
      })}
      {edit && sel?.kind === "room" && (() => {
        // 選取的區域：轉角（圓點）和每道牆的中點（短條）可以拖
        const r = rooms.find((x) => x.id === sel.id);
        if (!r) return null;
        const P = roomPts(r);
        return (
          <g>
            {P.map((a, i) => {
              const b = P[(i + 1) % P.length];
              const vert = a[0] === b[0];
              const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
              if (len < 24 * k) return null;
              const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
              const lw = 22 * k, th = 8 * k;
              return (
                <rect key={`e${i}`} x={mx - (vert ? th : lw) / 2} y={my - (vert ? lw : th) / 2} width={vert ? th : lw} height={vert ? lw : th} rx={th / 2}
                  className={cn("fill-card stroke-primary", vert ? "cursor-ew-resize" : "cursor-ns-resize")} strokeWidth={2 * k}
                  onPointerDown={(e) => startDrag(e, { kind: "edge", id: r.id, i })} onDoubleClick={() => splitEdge(r.id, i)}>
                  <title>拖這道牆推、拉；按兩下多兩個轉角（做 L 形）</title>
                </rect>
              );
            })}
            {P.map(([x, y], i) => (
              <circle key={`c${i}`} cx={x} cy={y} r={7 * k} className="cursor-move fill-primary stroke-card" strokeWidth={2.5 * k}
                onPointerDown={(e) => startDrag(e, { kind: "corner", id: r.id, i })} onDoubleClick={() => cutCorner(r.id, i)}>
                <title>拖轉角改形狀、大小；按兩下切掉這個角（變 L 形）</title>
              </circle>
            ))}
          </g>
        );
      })()}
      {edit && tool === "select" && sel?.kind === "wall" && (() => {
        const w = (fp.walls || []).find((x) => x.id === sel.id);
        if (!w) return null;
        return [[w.x1, w.y1], [w.x2, w.y2]].map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r={7 * k} className="cursor-move fill-primary stroke-card" strokeWidth={2.5 * k}
            onPointerDown={(e) => startDrag(e, { kind: "wallEnd", id: w.id, i })}><title>拖端點改長度</title></circle>
        ));
      })()}
      {edit && tool !== "select" && (
        <rect x={0} y={0} width={W} height={H} fill="transparent" className="cursor-crosshair" onPointerDown={toolDown}
          onClick={tool === "place" ? (e) => { const d = downAt.current; if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 8) { const p = point(e); onPlace?.(Math.max(0, Math.min(W, p.x)), Math.max(0, Math.min(H, p.y))); } } : undefined} />
      )}
    </svg>
    {/* 放大縮小（手機也可以兩指縮放；電腦按住 Ctrl 滾輪） */}
    <div className="absolute right-2 bottom-2 flex flex-col overflow-hidden rounded-lg border bg-background/90 shadow-sm backdrop-blur">
      <button type="button" aria-label="放大地圖" title="放大" onClick={() => zoomTo(zs * 1.5)} className="flex size-9 items-center justify-center text-lg font-semibold hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">＋</button>
      <button type="button" aria-label="縮小地圖" title="縮小" disabled={zs <= 1} onClick={() => zoomTo(zs / 1.5)} className="flex size-9 items-center justify-center border-t text-lg font-semibold hover:bg-muted disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">－</button>
      {zs > 1 && <button type="button" aria-label="看全部" title="看全部" onClick={() => setZoom({ s: 1 })} className="flex h-8 items-center justify-center border-t px-1 text-[11px] hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">全部</button>}
    </div>
    </div>
  );
}
