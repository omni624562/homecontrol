// 訊號地圖：資料結構和計算（不含畫面）
import type { Plug, Room } from "@/lib/types";

// pts：不是長方形的區域（L 形、凹字形…），每個轉角一個點、牆都是水平或垂直；x、y、w、h 是外框
export type Pt = [number, number];
// label：自己拖過的名稱位置（離外框左上角多遠），沒有就自動找空位
export interface FpRoom { id: string; name: string; x: number; y: number; w: number; h: number; pts?: Pt[] | null; label?: Pt | null }

// 區域的轉角（長方形就是四個角，順時針）
export const roomPts = (r: FpRoom): Pt[] => (r.pts && r.pts.length >= 4 ? r.pts : [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h]]);

// 拿掉重複的點、和一直線上中間的點（推平的凹口會自動消失）
export function tidyPts(pts: Pt[]): Pt[] {
  let p = pts.map(([x, y]) => [Math.round(x), Math.round(y)] as Pt);
  for (let changed = true; changed && p.length > 4; ) {
    changed = false;
    for (let i = 0; i < p.length; i++) {
      const a = p[(i + p.length - 1) % p.length], b = p[i], c = p[(i + 1) % p.length];
      if ((a[0] === b[0] && b[0] === c[0]) || (a[1] === b[1] && b[1] === c[1]) || (b[0] === c[0] && b[1] === c[1])) {
        p = p.filter((_, j) => j !== i);
        changed = true;
        break;
      }
    }
  }
  return p;
}

// 依轉角更新外框；剛好是長方形就不存 pts
export function withPts(r: FpRoom, pts: Pt[]): FpRoom {
  const xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  const box = { ...r, x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
  return { ...box, pts: pts.length === 4 ? null : pts };
}

// 轉角稍微圓一點的外框路徑（凹進去的角也適用）
export function roomPath(r: FpRoom, rad = 10): string {
  const p = roomPts(r);
  const n = p.length;
  let d = "";
  for (let i = 0; i < n; i++) {
    const a = p[(i + n - 1) % n], b = p[i], c = p[(i + 1) % n];
    const l1 = Math.hypot(b[0] - a[0], b[1] - a[1]), l2 = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const t = Math.min(rad, l1 / 2, l2 / 2);
    const s0: Pt = [b[0] + ((a[0] - b[0]) / (l1 || 1)) * t, b[1] + ((a[1] - b[1]) / (l1 || 1)) * t];
    const s1: Pt = [b[0] + ((c[0] - b[0]) / (l2 || 1)) * t, b[1] + ((c[1] - b[1]) / (l2 || 1)) * t];
    d += `${i ? "L" : "M"}${s0[0]},${s0[1]} Q${b[0]},${b[1]} ${s1[0]},${s1[1]} `;
  }
  return d + "Z";
}

// 最上面那道牆（放名稱、人的名牌）：左端、右端
export function topEdge(r: FpRoom): { y: number; left: number; right: number } {
  const p = roomPts(r);
  let best = { y: Infinity, left: 0, right: 0 };
  for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length];
    if (a[1] !== b[1]) continue;
    const left = Math.min(a[0], b[0]), right = Math.max(a[0], b[0]);
    if (a[1] < best.y || (a[1] === best.y && right - left > best.right - best.left)) best = { y: a[1], left, right };
  }
  return best.y === Infinity ? { y: r.y, left: r.x, right: r.x + r.w } : best;
}
// 實牆：一條線段；門：開在某道牆上，t = 門的中心在牆的哪裡（0～1），w = 門寬（地圖單位），flip = 開的方向（0～3：哪一側、鉸鏈在哪頭）
// h：這道牆多高（公尺），沒有 = 到天花板（陽台的女兒牆、半牆、吧台才要填）
// h：這道牆多高（公尺，沒有 = 到天花板）；th：多厚（公尺，沒有 = WALL_T）
export interface FpWall { id: string; x1: number; y1: number; x2: number; y2: number; h?: number | null; th?: number | null }
export const WALL_T = 0.1;
export const LOW_WALL = 1.0; // 比這個矮的牆（女兒牆、半牆）不擋訊號
// 這道牆擋訊號的份量：一般厚度 = 1，越厚擋越多（同樣材質大致跟厚度成正比；0.5～3），矮牆 = 0
export const wallWeight = (w: FpWall): number => (w.h != null && w.h < LOW_WALL ? 0 : Math.max(0.5, Math.min(3, (w.th ?? WALL_T) / WALL_T)));
// kind：win 一般窗、fwin 落地窗，沒有就是門
// 窗：z 窗台離地多高、h 窗本身多高（公尺）；沒填用 WIN_Z、WIN_H（落地窗離地 0、高 FWIN_H）
export interface FpDoor { id: string; wall: string; t: number; w: number; flip?: number; kind?: "win" | "fwin"; z?: number | null; h?: number | null }
export const WIN_Z = 0.9, WIN_H = 1.2, FWIN_H = 2.1, DOOR_H = 2.1, CEIL = 2.5; // 門高、天花板高度的預設
export interface FpAp { id: string; name: string; ssid?: string | null; node?: string | null; z?: number | null }
export interface FpItem { x: number; y: number; z?: number | null }
// 家具、物件：x,y 是中心（地圖單位）；w 寬、d 深、h 高（公尺）；rot 轉幾度；z 離地多高（公尺，釘在牆上的電視、吊櫃）
export interface FpObj { id: string; kind: string; name: string; x: number; y: number; w: number; d: number; h: number; rot: number; z?: number; plug?: string | null; manual?: boolean; watts?: number | null; cct?: "warm" | "neutral" | "cool" | null; cast?: string | null }
// 釘在牆上的電視：只有螢幕那一片
export const TV_WALL = { w: 1.25, d: 0.08, h: 0.72, z: 1.0 };
// 內建的種類：名稱、預設的寬／深／高（公尺）
export const OBJ_KINDS: Record<string, { name: string; w: number; d: number; h: number; z?: number }> = {
  sofa: { name: "沙發", w: 2, d: 0.9, h: 0.8 },
  bed: { name: "床", w: 1.5, d: 1.9, h: 0.5 },
  table: { name: "餐桌", w: 1.4, d: 0.8, h: 0.75 },
  desk: { name: "書桌", w: 1.2, d: 0.6, h: 0.75 },
  chair: { name: "椅子", w: 0.45, d: 0.45, h: 0.9 },
  tv: { name: "電視", w: 1.4, d: 0.4, h: 1.2 },
  cabinet: { name: "櫃子", w: 0.9, d: 0.45, h: 1.8 },
  fridge: { name: "冰箱", w: 0.7, d: 0.7, h: 1.8 },
  dishwasher: { name: "洗碗機", w: 0.6, d: 0.57, h: 0.82 },
  oven: { name: "烤箱", w: 1.0, d: 0.85, h: 1.5 }, // 層爐加發酵箱；尺寸是預設值，照實際的改
  lamp: { name: "立燈", w: 0.35, d: 0.35, h: 1.6 },
  uplamp: { name: "立燈（往上照）", w: 0.3, d: 0.3, h: 1.7 }, // 沒有燈罩、光往天花板打的立燈
  downlight: { name: "嵌燈", w: 0.15, d: 0.15, h: 0.05, z: 2.45 }, // 嵌在天花板裡的燈：寬度填開孔直徑，離地填天花板高度
  desklamp: { name: "檯燈", w: 0.2, d: 0.2, h: 0.45 },
  striplight: { name: "條燈", w: 1.0, d: 0.1, h: 0.05, z: 2.0 }, // 層板燈、燈管、燈條：細細一條，通常裝在高處（櫃子底下、天花板）；離地多高自己改
  monitor: { name: "電腦螢幕", w: 0.6, d: 0.2, h: 0.45, z: 0.75 }, // 底座加支架的桌上螢幕：預設放在桌上；寬度填螢幕寬
  display: { name: "智慧螢幕", w: 0.18, d: 0.1, h: 0.12, z: 0.75 }, // Nest Hub 這類：預設放在桌上
  fan: { name: "電風扇", w: 0.4, d: 0.4, h: 1.2 },
  water: { name: "澆水器", w: 0.3, d: 0.3, h: 0.35 }, // 水桶加抽水馬達、一根水管接灑水頭；開著時會噴水
  pillar: { name: "柱子", w: 0.6, d: 0.6, h: 2.8 }, // 結構柱：畫成跟牆一樣、頂到天花板；可以跟牆疊在一起
  box: { name: "其他", w: 0.6, d: 0.6, h: 0.6 },
};
export interface Floorplan {
  w: number;
  h: number;
  meters?: number;
  ceil?: number; // 天花板多高（公尺）
  rooms: FpRoom[] | null;
  walls?: FpWall[];
  doors?: FpDoor[];
  objs?: FpObj[];
  items: Record<string, FpItem>;
  aps: FpAp[];
  auto_nodes?: string[];
  image?: string | null;
}

export interface NetNode { mac: string; model: string; ip?: string; main: boolean }
export interface NetClient { mac: string; name: string; online: boolean; rssi: number | null; ssid: string | null; node: string | null; map: boolean; plug: string | null }
export interface MapSense {
  enabled?: boolean;
  devices?: { key: string; name: string; now: number | null }[];
  net?: { nodes?: NetNode[]; clients?: NetClient[] } | null;
  rooms?: Record<string, { score: number; cover: number; hot: string[]; camera?: string[]; person?: boolean; pets?: string[] }>;
  cameras?: { id: string; name: string; room: string | null; person: boolean; ok: boolean | null }[];
}

// 動靜回放：每 bucket 秒一格
export interface MapReplay { start: number; bucket: number; n: number; devices: Record<string, (number | null)[]>; rooms: Record<string, (number | null)[]> }

export interface MapDev {
  key: string;
  name: string;
  full: string;
  plugs: Plug[];
  rssi: number | null;
  online: boolean;
  room: string | null;
  ssid: string | null;
  node: string | null;
  router?: boolean;
}

// walls：中間隔了幾道實牆（從門口穿過去的不算）；rooms：線經過的區域名稱（照順序）
export interface MapLink { dev: MapDev; ap: FpAp; x1: number; y1: number; x2: number; y2: number; L: number; band: number; walls: number; rooms: string[]; q: "good" | "ok" | "poor"; guess: boolean }

// 高度（公尺）
export const DEV_Z = 0.3;
export const AP_Z = 1.0;
export const BAND: [number, number] = [0.8, 1.6]; // 人的腰到胸
export const DEV_HEIGHTS: [number, string][] = [[0.3, "牆上的插座孔"], [0.75, "桌上"], [1.2, "櫃子上"], [1.8, "高處"], [2.5, "天花板"]];
export const AP_HEIGHTS: [number, string][] = [[0.3, "地上"], [0.75, "桌上"], [1, "矮櫃上"], [1.8, "高櫃上"], [2.5, "天花板"]];

export const sigQ = (v: number) => (v >= -55 ? "good" : v >= -70 ? "mid" : "weak");

// 名字太長就截短：中文字算 1、英數算 0.55
export function shortName(name: string, max: number) {
  let w = 0;
  let out = "";
  for (const ch of name) {
    w += ch.codePointAt(0)! <= 0x24f ? 0.55 : 1;
    if (w > max) return `${out.trimEnd()}…`;
    out += ch;
  }
  return out;
}

// 每台插座一個標記（排插算一台）；加上從路由器加到地圖的裝置（電視、電腦…）
export function mapDevices(plugs: Plug[], sense: MapSense | null): MapDev[] {
  const devs = new Map<string, MapDev>();
  for (const p of plugs) {
    const key = p.device || p.id;
    if (!devs.has(key)) devs.set(key, { key, plugs: [], rssi: p.rssi ?? null, online: p.online, room: p.room, name: "", full: "", ssid: null, node: null });
    const d = devs.get(key)!;
    d.plugs.push(p);
    d.online = d.online || p.online;
  }
  const net = sense?.net;
  const cl = Object.fromEntries((net?.clients || []).map((c) => [c.mac, c]));
  for (const d of devs.values()) {
    d.name = d.plugs.length > 1 ? `${d.plugs[0].name} +${d.plugs.length - 1}` : d.plugs[0].name;
    d.full = d.plugs.map((p) => p.name).join("、");
    d.ssid = d.plugs.find((p) => p.net?.ssid)?.net?.ssid || null;
    d.node = cl[d.key]?.online ? cl[d.key].node : null;
  }
  for (const c of net?.clients || []) {
    if (!c.map || c.plug || devs.has(c.mac)) continue;
    devs.set(c.mac, { key: c.mac, plugs: [], name: c.name, full: c.name, rssi: c.online ? c.rssi : null, online: c.online, room: null, ssid: c.ssid, node: c.online ? c.node : null, router: true });
  }
  return [...devs.values()];
}

// 用家庭中控的區域排出草圖，裝置放進各自的區域（reset：裝置也重新放，基地台保留）
export function autoLayout(fp: Floorplan, homeRooms: Room[], devs: MapDev[], reset: boolean): Floorplan {
  const rooms = homeRooms.length ? homeRooms : [{ id: "all", name: "家" }];
  const cols = rooms.length > 4 ? 3 : 2;
  const rowsN = Math.ceil(rooms.length / cols);
  const pad = 16;
  const cw = (fp.w - pad * (cols + 1)) / cols;
  const ch = (fp.h - pad * (rowsN + 1)) / rowsN;
  const out: Floorplan = {
    ...fp,
    rooms: rooms.map((r, i) => ({ id: r.id, name: r.name, x: pad + (i % cols) * (cw + pad), y: pad + Math.floor(i / cols) * (ch + pad), w: cw, h: ch })),
    items: reset ? Object.fromEntries(Object.entries(fp.items).filter(([k]) => k.startsWith("ap:"))) : { ...fp.items },
  };
  for (const room of out.rooms!) {
    const inRoom = devs.filter((d) => (d.room || "") === room.id || room.id === "all");
    inRoom.forEach((d, i) => {
      if (out.items[d.key]) return;
      const n = inRoom.length;
      const c = Math.ceil(Math.sqrt(n));
      const r = Math.ceil(n / c);
      out.items[d.key] = { x: room.x + ((i % c) + 0.5) * (room.w / c), y: room.y + 30 + (Math.floor(i / c) + 0.5) * ((room.h - 30) / r) };
    });
  }
  return out;
}

// 從路由器讀到的每一台（主路由器、節點）自動放上地圖；回傳 null 表示不用改
export function autoAps(fp: Floorplan, nodes: NetNode[], devs: MapDev[]): Floorplan | null {
  if (!fp.rooms || !nodes.length) return null;
  const done = new Set([...(fp.auto_nodes || []), ...fp.aps.map((a) => a.node).filter(Boolean) as string[]]);
  const todo = nodes.filter((n) => !done.has(n.mac));
  if (!todo.length) return null;
  const out: Floorplan = { ...fp, aps: fp.aps.map((a) => ({ ...a })), items: { ...fp.items } };
  // 已經自己擺了、還沒指定是哪一台的基地台：依序對上（主路由器先），不另外加
  const free = out.aps.filter((a) => !a.node && out.items[`ap:${a.id}`]);
  todo.sort((a, b) => Number(b.main) - Number(a.main));
  todo.forEach((n, i) => {
    const own = free.shift();
    if (own) {
      own.node = n.mac;
      if (/^Wi-Fi 基地台 \d+$/.test(own.name)) own.name = n.model;
      return;
    }
    const near = devs.filter((d) => d.node === n.mac && out.items[d.key]).map((d) => out.items[d.key]);
    const x = near.length ? near.reduce((t, it) => t + it.x, 0) / near.length : out.w * (0.3 + 0.4 * i);
    const y = near.length ? near.reduce((t, it) => t + it.y, 0) / near.length : out.h * 0.15;
    const id = `n${n.mac.replace(/:/g, "").slice(-6).toLowerCase()}`;
    out.aps.push({ id, name: n.model, node: n.mac, z: AP_Z });
    out.items[`ap:${id}`] = { x, y };
  });
  out.auto_nodes = [...done, ...todo.map((n) => n.mac)];
  return out;
}

// 每台裝置到它連的 Wi-Fi 基地台的連線：路徑有多長經過人的腰到胸（0.8～1.6 公尺），越長越適合偵測走動
export function mapLinks(fp: Floorplan, devs: MapDev[]): MapLink[] {
  const mpp = (fp.meters || 12) / fp.w;
  const aps = fp.aps.filter((a) => (a.ssid || a.node) && fp.items[`ap:${a.id}`]);
  const links: MapLink[] = [];
  for (const d of devs) {
    const it = fp.items[d.key];
    if (!it || (!d.ssid && !d.node)) continue;
    let cands = d.node ? aps.filter((a) => a.node === d.node) : [];
    if (!cands.length && d.ssid) cands = aps.filter((a) => !a.node && a.ssid === d.ssid);
    if (!cands.length) continue;
    const dist = (a: FpAp) => Math.hypot(fp.items[`ap:${a.id}`].x - it.x, fp.items[`ap:${a.id}`].y - it.y);
    const ap = cands.reduce((b, a) => (dist(a) < dist(b) ? a : b));
    const at = fp.items[`ap:${ap.id}`];
    const L = dist(ap) * mpp;
    const zp = it.z ?? DEV_Z;
    const za = ap.z ?? AP_Z;
    let f: number;
    if (Math.abs(za - zp) < 0.01) f = zp >= BAND[0] && zp <= BAND[1] ? 1 : 0;
    else {
      const t1 = (BAND[0] - zp) / (za - zp);
      const t2 = (BAND[1] - zp) / (za - zp);
      f = Math.max(0, Math.min(1, Math.max(t1, t2)) - Math.max(0, Math.min(t1, t2)));
    }
    const band = f * L;
    const walls = wallsCrossed(fp, it.x, it.y, at.x, at.y);
    // 每穿過兩道牆降一級：訊號被牆吃掉，人走過去的跳動比較不明顯，而且分不出是哪一間
    const lv = Math.max(0, (band >= 2 ? 2 : band >= 0.8 ? 1 : 0) - Math.floor(walls / 2));
    links.push({
      dev: d, ap, x1: it.x, y1: it.y, x2: at.x, y2: at.y, L, band, walls, rooms: roomsAlong(fp, it.x, it.y, at.x, at.y),
      q: (["poor", "ok", "good"] as const)[lv], guess: cands.length > 1,
    });
  }
  return links;
}

// 存到伺服器的內容（座標取整數）
export function fpPayload(fp: Floorplan) {
  const R = Math.round;
  return {
    w: fp.w,
    h: fp.h,
    meters: fp.meters || 12,
    ceil: fp.ceil ?? null,
    rooms: (fp.rooms || []).map((r) => ({ ...r, x: R(r.x), y: R(r.y), w: R(r.w), h: R(r.h), pts: r.pts ? r.pts.map(([x, y]) => [R(x), R(y)]) : null, label: r.label ? [R(r.label[0]), R(r.label[1])] : null })),
    items: Object.fromEntries(Object.entries(fp.items).map(([k, v]) => [k, { x: R(v.x), y: R(v.y), z: v.z ?? null }])),
    walls: (fp.walls || []).map((x) => ({ ...x, x1: R(x.x1), y1: R(x.y1), x2: R(x.x2), y2: R(x.y2) })),
    doors: (fp.doors || []).map((x) => ({ ...x, kind: x.kind || undefined, t: Math.round(x.t * 1000) / 1000, w: R(x.w), flip: x.flip || 0 })),
    aps: fp.aps,
    objs: (fp.objs || []).map((o) => ({ ...o, x: R(o.x), y: R(o.y) })),
    auto_nodes: fp.auto_nodes || [],
  };
}

// 門在畫面上的位置：開口兩端、鉸鏈、門板打開的那一端（畫門板和弧線用）
export function doorGeom(wall: FpWall, door: FpDoor) {
  const L = Math.hypot(wall.x2 - wall.x1, wall.y2 - wall.y1) || 1;
  const ux = (wall.x2 - wall.x1) / L, uy = (wall.y2 - wall.y1) / L;
  const half = Math.min(door.w, L) / 2;
  const c = Math.max(half, Math.min(L - half, door.t * L));
  const a: Pt = [wall.x1 + ux * (c - half), wall.y1 + uy * (c - half)];
  const b: Pt = [wall.x1 + ux * (c + half), wall.y1 + uy * (c + half)];
  const f = door.flip || 0;
  const side = f & 1 ? -1 : 1;
  const [hinge, shut] = f & 2 ? [b, a] : [a, b];
  const w = half * 2;
  const open: Pt = [hinge[0] - uy * side * w, hinge[1] + ux * side * w];
  const cross = (open[0] - hinge[0]) * (shut[1] - hinge[1]) - (open[1] - hinge[1]) * (shut[0] - hinge[0]);
  return { a, b, hinge, open, shut, w, sweep: cross > 0 ? 1 : 0 };
}

// 點到線段最近的地方：t（0～1）和距離
export function nearSeg(x: number, y: number, w: FpWall) {
  const dx = w.x2 - w.x1, dy = w.y2 - w.y1;
  const L2 = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((x - w.x1) * dx + (y - w.y1) * dy) / L2));
  return { t, d: Math.hypot(x - (w.x1 + dx * t), y - (w.y1 + dy * t)) };
}

// 線段 p1-p2 和 p3-p4 交叉的話，回傳交點在兩條線上的位置（0～1）
function segHit(x1: number, y1: number, x2: number, y2: number, x3: number, y3: number, x4: number, y4: number) {
  const d = (x2 - x1) * (y4 - y3) - (y2 - y1) * (x4 - x3);
  if (Math.abs(d) < 1e-9) return null;
  const s = ((x3 - x1) * (y4 - y3) - (y3 - y1) * (x4 - x3)) / d;
  const u = ((x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1)) / d;
  return s > 0 && s < 1 && u >= 0 && u <= 1 ? { s, u } : null;
}

// 家具不能卡在牆裡：放在 (x, y) 會壓到牆的話，往它那一側推到貼著牆面。回傳可以放的位置。
// 家具用轉過之後的外框算（斜放的會寬一點）；只看水平、垂直的牆（斜牆不管）
export function clearOfWalls(fp: Floorplan, o: Pick<FpObj, "w" | "d" | "rot"> & { kind?: string }, x: number, y: number): { x: number; y: number } {
  if (o.kind === "pillar") return { x: Math.round(Math.max(0, Math.min(fp.w, x))), y: Math.round(Math.max(0, Math.min(fp.h, y))) }; // 柱子本來就在牆裡、牆角
  const u = fp.w / (fp.meters || 12), r = (o.rot * Math.PI) / 180, c = Math.abs(Math.cos(r)), s = Math.abs(Math.sin(r));
  const hx = ((o.w * c + o.d * s) * u) / 2, hy = ((o.w * s + o.d * c) * u) / 2, EPS = 0.5;
  for (let pass = 0; pass < 4; pass++) {
    let moved = false;
    for (const w of fp.walls || []) {
      const vert = Math.abs(w.x1 - w.x2) < 1, horiz = Math.abs(w.y1 - w.y2) < 1;
      if (vert === horiz) continue; // 斜牆、沒有長度的牆
      const t = ((w.th ?? WALL_T) * u) / 2;
      const x1 = Math.min(w.x1, w.x2) - (vert ? t : 0), x2 = Math.max(w.x1, w.x2) + (vert ? t : 0);
      const y1 = Math.min(w.y1, w.y2) - (vert ? 0 : t), y2 = Math.max(w.y1, w.y2) + (vert ? 0 : t);
      if (Math.min(x + hx, x2) - Math.max(x - hx, x1) <= EPS || Math.min(y + hy, y2) - Math.max(y - hy, y1) <= EPS) continue;
      // 往牆的兩側推；家具的中心已經超出牆的一頭時，也可以順著牆推出去，挑近的
      const cand: [number, number][] = vert
        ? [[x >= w.x1 ? x2 + hx : x1 - hx, y], ...(y < y1 ? [[x, y1 - hy] as [number, number]] : y > y2 ? [[x, y2 + hy] as [number, number]] : [])]
        : [[x, y >= w.y1 ? y2 + hy : y1 - hy], ...(x < x1 ? [[x1 - hx, y] as [number, number]] : x > x2 ? [[x2 + hx, y] as [number, number]] : [])];
      const best = cand.reduce((a, b) => (Math.hypot(a[0] - x, a[1] - y) <= Math.hypot(b[0] - x, b[1] - y) ? a : b));
      x = best[0]; y = best[1]; moved = true;
    }
    if (!moved) break;
  }
  return { x: Math.round(Math.max(0, Math.min(fp.w, x))), y: Math.round(Math.max(0, Math.min(fp.h, y))) };
}

// 這道牆上的開口：自己的門窗，加上「疊在一起的另一道牆」的門窗（兩道牆畫在同一條線上、門只掛在其中一道：
// 平面圖上門口是整個挖空的，立體圖和算訊號也要當成開的）。回傳的 t 是在這道牆上的位置
export function wallDoors(fp: Floorplan, w: FpWall): FpDoor[] {
  const vx = w.x2 - w.x1, vy = w.y2 - w.y1, L2 = vx * vx + vy * vy || 1, L = Math.sqrt(L2), out: FpDoor[] = [];
  for (const d of fp.doors || []) {
    if (d.wall === w.id) {
      // 太靠近牆的一頭：往裡推到整扇門都在牆上（跟平面圖畫的 doorGeom 一樣，不然立體圖的開口會偏掉、門邊多一根小柱子）
      const half = Math.min(d.w, L) / 2;
      out.push({ ...d, t: Math.max(half, Math.min(L - half, d.t * L)) / L });
      continue;
    }
    const o = (fp.walls || []).find((x) => x.id === d.wall);
    if (!o) continue;
    const ox = o.x2 - o.x1, oy = o.y2 - o.y1, oL = Math.hypot(ox, oy) || 1;
    if (Math.abs(vx * oy - vy * ox) / (L * oL) > 0.05) continue; // 不平行
    const half = Math.min(d.w, oL) / 2, c = Math.max(half, Math.min(oL - half, d.t * oL));
    const cx = o.x1 + (ox / oL) * c, cy = o.y1 + (oy / oL) * c, t = ((cx - w.x1) * vx + (cy - w.y1) * vy) / L2;
    if (t <= 0 || t >= 1 || Math.hypot(w.x1 + vx * t - cx, w.y1 + vy * t - cy) > 6) continue;
    out.push({ ...d, wall: w.id, t });
  }
  return out;
}

// 兩點之間隔了幾道實牆；剛好從門口或窗戶穿過去的不算，矮牆（女兒牆）也不算
// weighted：照牆厚算份量（估訊號用）——厚一倍的牆算兩道
export function wallsCrossed(fp: Floorplan, x1: number, y1: number, x2: number, y2: number, weighted = false): number {
  let n = 0;
  for (const w of fp.walls || []) {
    const wt = wallWeight(w);
    if (!wt) continue;
    const hit = segHit(x1, y1, x2, y2, w.x1, w.y1, w.x2, w.y2);
    if (!hit) continue;
    const L = Math.hypot(w.x2 - w.x1, w.y2 - w.y1) || 1;
    const at = hit.u * L;
    const open = wallDoors(fp, w).some((dr) => {
      const half = Math.min(dr.w, L) / 2;
      const c = Math.max(half, Math.min(L - half, dr.t * L));
      return at >= c - half && at <= c + half;
    });
    if (!open) n += weighted ? wt : 1;
  }
  return n;
}

// 點在不在區域裡（區域可以是 L 形）
export function inRoom(r: FpRoom, x: number, y: number): boolean {
  if (x < r.x || x > r.x + r.w || y < r.y || y > r.y + r.h) return false;
  const p = roomPts(r);
  let inside = false;
  for (let i = 0, j = p.length - 1; i < p.length; j = i++) {
    const [xi, yi] = p[i], [xj, yj] = p[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// 線經過哪些區域（從起點到終點的順序）
export function roomsAlong(fp: Floorplan, x1: number, y1: number, x2: number, y2: number): string[] {
  const out: string[] = [];
  const steps = Math.max(2, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / 8));
  for (let i = 0; i <= steps; i++) {
    const x = x1 + ((x2 - x1) * i) / steps, y = y1 + ((y2 - y1) * i) / steps;
    const r = (fp.rooms || []).find((q) => inRoom(q, x, y));
    if (r && !out.includes(r.name)) out.push(r.name);
  }
  return out;
}

// 地圖上用的短名稱：自己取的優先；沒取就從名稱猜（Standing Lamp → 立燈、Screen Socket → 螢幕）
const SHORT: [RegExp, string][] = [
  [/standing\s*lamp|floor\s*lamp/i, "立燈"], [/desk\s*lamp|table\s*lamp/i, "檯燈"], [/lamp|light/i, "燈"],
  [/screen|monitor|display/i, "螢幕"], [/laptop|notebook/i, "筆電"], [/\bpc\b|computer|desktop/i, "電腦"],
  [/\btv\b|television/i, "電視"], [/fan/i, "電扇"], [/heater/i, "暖氣"], [/router|wifi/i, "路由器"],
  [/kettle/i, "熱水壺"], [/charger/i, "充電"], [/speaker|audio/i, "音響"], [/printer/i, "印表機"],
];
export function suggestShort(name: string): string {
  const n = name.trim();
  for (const [re, word] of SHORT) if (re.test(n)) return word;
  const zh = n.replace(/[（(].*?[)）]/g, "").replace(/電源|插座|socket|plug/gi, "").trim();
  return shortName(zh || n, 4);
}
export const mapShort = (p: { name: string; short?: string | null }) => p.short || suggestShort(p.name);

// 接了插座的物件現在有沒有在動（燈亮、風扇轉）。電子式開關的（manual）插座有電也不一定開著：
// 插座會量用電就看實際瓦數，不會量就當作不知道（不亮）
export const objLit = (o: Pick<FpObj, "manual">, on: boolean, power?: number | null) => on && (!o.manual || (power ?? 0) >= 2);
