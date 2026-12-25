import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { geoEquirectangular, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import land110 from "world-atlas/land-110m.json";
import { ZoomPan, type V } from "@/components/zoom-pan";
import { gmap } from "@/lib/gmap";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { WhatIs } from "@/components/sec-ui";

const StreetMap = lazy(() => import("@/components/street-map"));

// 安全頁：敲門的來源大概在世界哪裡（後端用樹莓派上的 DB-IP 離線資料庫查，IP 不送出去）

interface Pt { lat: number; lon: number; city: string | null; country: string | null; n: number; ips: number; orgs: string[]; tags: string[]; ip_list?: string[]; paths?: string[]; cats?: string[]; banned?: number; days?: Record<string, number>; last?: number | null; tries?: number }
interface MapData { ready: boolean; busy: boolean; error: string | null; points: Pt[]; hidden?: number }

// 平面的世界地圖（經緯度直接攤平）：寬 360 度，高只畫北緯 84 度到南緯 58 度（南極不畫）
const W = 960, LAT_TOP = 84, LAT_BOTTOM = -58, MAP_SCALE = (W - 8) / (2 * Math.PI), H = Math.round(8 + MAP_SCALE * ((LAT_TOP - LAT_BOTTOM) * Math.PI) / 180);
const HOME: [number, number] = [121.5, 25.05];
const DOT: Record<string, string> = { maybe_mine: "fill-amber-500", research: "fill-blue-500", scan: "fill-orange-500", cloud: "fill-zinc-500", knock: "fill-slate-500", decoy: "fill-violet-500", inside: "fill-red-600" };
const LINE: Record<string, string> = { maybe_mine: "stroke-amber-500", research: "stroke-blue-500", scan: "stroke-orange-500", cloud: "stroke-zinc-500", knock: "stroke-slate-500", decoy: "stroke-violet-500", inside: "stroke-red-600" };
const CHIP: Record<string, string> = { maybe_mine: "bg-amber-500", research: "bg-blue-500", scan: "bg-orange-500", cloud: "bg-zinc-500", knock: "bg-slate-500", decoy: "bg-violet-500", inside: "bg-red-600" };
// 圖層：照來源的種類分，可以一層一層關掉
const LAYERS: [string, string][] = [["scan", "自動掃描"], ["cloud", "雲端主機"], ["research", "研究掃描"], ["maybe_mine", "可能是自己人"]];
// 攻擊情報的地圖（誘餌、敲門）：跟真正 App 的分開，顏色也不一樣；算幾個 IP，不算次數
const INTEL_LAYERS: [string, string][] = [["inside", "進到誘餌裡面"], ["decoy", "碰了誘餌"], ["knock", "只敲門"]];
const INTEL_TAGS = new Set(INTEL_LAYERS.map(([t]) => t));
const RESULT: Record<string, string> = { inside: "只進到誘餌裡面", decoy: "只碰到誘餌", knock: "只敲了門" };
const LAYER_NAME = Object.fromEntries([...LAYERS, ...INTEL_LAYERS]);
const CAT: Record<string, string> = { file: "偷讀系統檔案", device: "路由器、VPN 漏洞", ai: "AI 工具連接口", web: "網站程式、設定檔", auth: "家裡的登入流程", look: "隨便看看" };
const p2 = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
const md = (s: string) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`;
const when = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${p2(d.getHours())}:${p2(d.getMinutes())}`; };
const keyOf = (p: Pt) => `${p.lat},${p.lon},${INTEL_TAGS.has(p.tags[0]) ? p.tags[0] : ""}`;

const topo = land110 as unknown as Topology<{ land: GeometryCollection }>;
// 以台灣這一側為中心（台灣、日本課本的世界地圖）：中線放在東經 150 度，切開的地方在大西洋，各大陸都完整
const proj = geoEquirectangular().rotate([-150, 0]).scale(MAP_SCALE).translate([W / 2, 4 + MAP_SCALE * (LAT_TOP * Math.PI) / 180]);
const path = geoPath(proj);
const LAND = path(feature(topo, topo.objects.land)) || "";
const MAX_ZOOM = 60;
// 放大後換更細的海岸線：4 倍以上用 1:5000 萬（約 150 kB），15 倍以上用 1:1000 萬（約 900 kB），要用到才下載
const toPath = (m: { default: unknown }) => { const t = m.default as Topology<{ land: GeometryCollection }>; return path(feature(t, t.objects.land)) || ""; };
const FINE: [number, () => Promise<string>][] = [
  [15, () => import("world-atlas/land-10m.json").then(toPath)],
  [4, () => import("world-atlas/land-50m.json").then(toPath)],
];
// 點陣世界地圖：把陸地畫到看不見的畫布上，每隔幾格取一點，是陸地就放一顆小圓點。放大超過 DOT_MAX 倍換回海岸線（點陣放大會太稀）
const DOT_STEP = 7.5, DOT_R = 2.1, DOT_MAX = 2.5;
let dotCache: string | null = null;
function dotLand(): string {
  if (dotCache !== null) return dotCache;
  try {
    const c = document.createElement("canvas");
    c.width = W; c.height = H;
    const ctx = c.getContext("2d");
    if (!ctx) return (dotCache = "");
    ctx.fill(new Path2D(LAND));
    const px = ctx.getImageData(0, 0, W, H).data;
    let d = "";
    for (let y = DOT_STEP / 2; y < H; y += DOT_STEP) {
      for (let x = DOT_STEP / 2; x < W; x += DOT_STEP) {
        if (px[(Math.round(y) * W + Math.round(x)) * 4 + 3] > 127) d += `M${x - DOT_R},${y}a${DOT_R},${DOT_R} 0 1,0 ${DOT_R * 2},0a${DOT_R},${DOT_R} 0 1,0 ${-DOT_R * 2},0`;
      }
    }
    return (dotCache = d);
  } catch {
    return (dotCache = "");
  }
}
const tagOf = (p: Pt) => (INTEL_TAGS.has(p.tags[0]) ? p.tags[0] : p.tags.includes("maybe_mine") ? "maybe_mine" : p.tags.includes("research") && p.tags.length === 1 ? "research" : p.tags.includes("scan") ? "scan" : "cloud");
type Mode = "world" | "street";
const MODE_KEY = "guard-map-mode";
const readMode = (): Mode => { try { return localStorage.getItem(MODE_KEY) === "street" ? "street" : "world"; } catch { return "world"; } };

export default function GuardMap({ days, onEvidence, wide, intel }: { days: number; onEvidence?: (ip: string) => void; wide?: boolean; intel?: boolean }) {
  const unit = intel ? "個 IP" : "次";
  const layers = intel ? INTEL_LAYERS : LAYERS;
  // 地圖在畫面上多寬：標籤、圓點照比例放大（地圖畫得小的時候字才不會太小）
  const wrap = useRef<HTMLDivElement>(null);
  const [u, setU] = useState(1.5);
  useEffect(() => {
    const el = wrap.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => { if (el.clientWidth > 0) setU(Math.min(2.4, Math.max(1, W / el.clientWidth))); });
    ro.observe(el);
    return () => ro.disconnect();
  });
  const [d, setD] = useState<MapData | null>(null);
  const [selKey, setSelKey] = useState<string | null>(null);
  const [off, setOff] = useState<string[]>([]); // 關掉的圖層
  const [dayIdx, setDayIdx] = useState(0); // 時間回放：0 = 整段，1.. = 某一天
  const [mode, setModeRaw] = useState<Mode>(readMode);
  const setMode = (m: Mode) => { setModeRaw(m); try { localStorage.setItem(MODE_KEY, m); } catch { /* 無痕模式 */ } };
  const [view, setView] = useState<V>({ s: 1, x: 0, y: 0 });
  const k = view.s; // 放大幾倍：圓點、線跟著縮小，放大後不會糊成一團
  const [land, setLand] = useState<Record<number, string>>({});
  const level = FINE.find(([z]) => k >= z)?.[0];
  useEffect(() => {
    if (level === undefined || land[level]) return;
    let live = true;
    FINE.find(([z]) => z === level)![1]().then((d) => { if (live) setLand((o) => ({ ...o, [level]: d })); }).catch(() => {});
    return () => { live = false; };
  }, [level, land]);
  const landPath = (level !== undefined && land[level]) || (level === 15 && land[4]) || LAND;
  const dots = useMemo(dotLand, []);
  const dotted = k <= DOT_MAX && dots !== "";
  useEffect(() => { api<MapData>("GET", `/api/${intel ? "intel" : "guard"}/map?days=${days}`).then(setD).catch(() => {}); }, [days, intel]);
  useEffect(() => { setDayIdx(0); }, [days]);
  // 時間回放的日期（舊到新）：這段時間的每一天
  const dayList = useMemo(() => Array.from({ length: Math.min(days, 31) }, (_, i) => ymd(new Date(Date.now() - (Math.min(days, 31) - 1 - i) * 86400000))), [days]);
  const day = dayIdx > 0 ? dayList[dayIdx - 1] : null;
  const hasDays = days > 1 && (d?.points || []).some((p) => p.days && Object.keys(p.days).length > 0);
  // 現在要畫的點：圖層開著、（選了某一天的話）那天有來
  const shown = useMemo(() => (d?.points || [])
    .map((p) => (day ? { ...p, n: p.days?.[day] || 0 } : p))
    .filter((p) => p.n > 0 && !off.includes(tagOf(p)))
    .sort((a, b) => b.n - a.n), [d, day, off]);
  const max = useMemo(() => Math.max(1, ...shown.map((p) => p.n)), [shown]);
  const sel = shown.find((p) => keyOf(p) === selKey) || null;
  const setSel = (p: Pt | null) => setSelKey(p ? keyOf(p) : null);
  const total = (tag: string) => (d?.points || []).filter((p) => tagOf(p) === tag).reduce((a, p) => a + (day ? p.days?.[day] || 0 : p.n), 0);
  const home = proj(HOME);
  if (!d) return <div className="h-48 animate-pulse rounded-xl bg-muted" />;
  if (!d.ready) return <p className="rounded-xl border px-4 py-3 text-sm text-muted-foreground">{d.busy ? "正在下載 IP 位置資料庫（約 60 MB），好了地圖就會出現。" : d.error ? `IP 位置資料庫還沒下載好：${d.error}` : "IP 位置資料庫幾分鐘內會下載，好了地圖就會出現。"}</p>;

  const top = shown.slice(0, wide && !sel ? 8 : 5);
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-1 gap-y-1.5 border-b px-2 py-1.5">
      <div className="flex items-center gap-1" role="group" aria-label="地圖">
        {([["world", "世界（不連外）"], ["street", "街道（OpenStreetMap）"]] as [Mode, string][]).map(([m, t]) => (
          <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
            className={cn("rounded-full px-3 py-1 text-sm", mode === m ? "bg-muted font-semibold" : "text-muted-foreground hover:text-foreground")}>{t}</button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 lg:ml-auto" role="group" aria-label="圖層">
        {layers.filter(([t]) => (d.points || []).some((p) => tagOf(p) === t)).map(([t, name]) => {
          const on = !off.includes(t);
          return (
            <button key={t} type="button" aria-pressed={on} onClick={() => setOff(on ? [...off, t] : off.filter((x) => x !== t))}
              className={cn("flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm", on ? "bg-background font-medium" : "text-muted-foreground line-through opacity-60")}>
              <span className={cn("h-[3px] w-5 rounded-full", CHIP[t])} aria-hidden />{name} <span className="font-normal text-muted-foreground">{total(t)} {unit}</span>
            </button>
          );
        })}
      </div>
      </div>
      {hasDays && (
        <label className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2 text-sm sm:px-5">
          <span className="shrink-0 text-muted-foreground">時間回放</span>
          <input type="range" min={0} max={dayList.length} step={1} value={dayIdx} onChange={(e) => setDayIdx(Number(e.target.value))} className="min-w-32 flex-1 accent-primary" aria-label="時間回放：選某一天" />
          <span className="w-24 shrink-0 text-right font-medium tabular-nums">{day ? md(day) : `整段 ${days} 天`}</span>
          <span className="flex w-full justify-between pl-[4.75rem] pr-[6.75rem] text-[11px] tabular-nums text-muted-foreground" aria-hidden>
            <span>整段</span><span>{md(dayList[0])}</span>{dayList.length > 4 && <span>{md(dayList[Math.floor(dayList.length / 2)])}</span>}<span>{md(dayList[dayList.length - 1])}</span>
          </span>
        </label>
      )}
      <div className={cn(wide && "lg:grid lg:grid-cols-2 lg:items-start")}>
      <div ref={wrap} className="min-w-0">
      {mode === "street" ? (
        <Suspense fallback={<div className="aspect-[960/384] w-full animate-pulse bg-muted" />}><StreetMap points={shown} tagOf={tagOf} unit={unit} /></Suspense>
      ) : (
      <ZoomPan className="aspect-[960/384] w-full" max={MAX_ZOOM} apply={false} onView={setView}>
      <svg viewBox={`${view.x * W} ${view.y * H} ${W / k} ${H / k}`} className="block h-auto w-full" role="img" aria-label="敲門的來源在世界地圖上的位置">
        <rect x={0} y={0} width={W} height={H} className={dotted ? "fill-muted/40" : "fill-sky-50 dark:fill-sky-950/30"} />
        {dotted ? <path d={dots} className="fill-foreground/20" /> : <path d={landPath} className="fill-muted stroke-border" strokeWidth={0.5 / k} />}
        {home && shown.map((p) => {
          const xy = proj([p.lon, p.lat]);
          if (!xy) return null;
          const dx = home[0] - xy[0], dy = home[1] - xy[1], len = Math.hypot(dx, dy);
          const on = sel !== null && keyOf(sel) === keyOf(p);
          return <path key={`a${keyOf(p)}`} d={`M${xy[0]},${xy[1]} Q${(xy[0] + home[0]) / 2},${(xy[1] + home[1]) / 2 - len * 0.22} ${home[0]},${home[1]}`}
            className={cn("fill-none", LINE[tagOf(p)])} opacity={on ? 0.95 : sel ? 0.12 : 0.35} strokeWidth={(0.7 + 2.3 * Math.sqrt(p.n / max)) / k} strokeLinecap="round" />;
        })}
        {home && (
          <g transform={`translate(${home[0]},${home[1]}) scale(${u / k})`}>
            <circle r={13} className="fill-emerald-600/15 stroke-emerald-600/50" strokeWidth={2} />
            <circle r={6.5} className="fill-emerald-600 stroke-white" strokeWidth={1.5} />
            <g transform="translate(18,-11)">
              <rect width={30} height={22} rx={6} className="fill-emerald-700" />
              <text x={15} y={11} textAnchor="middle" dominantBaseline="central" className="fill-white text-[13px] font-bold">家</text>
            </g>
          </g>
        )}
        {shown.map((p) => {
          const xy = proj([p.lon, p.lat]);
          if (!xy) return null;
          const r = (5 + 11 * Math.sqrt(p.n / max)) * Math.max(1, u * 0.7) / Math.sqrt(k);
          const tag = tagOf(p);
          return (
            <circle key={keyOf(p)} cx={xy[0]} cy={xy[1]} r={r} className={`${DOT[tag]} cursor-pointer opacity-90 hover:opacity-100`}
              stroke={sel && keyOf(sel) === keyOf(p) ? "currentColor" : "white"} strokeWidth={(sel && keyOf(sel) === keyOf(p) ? 2.5 : 1.5) / k} onClick={() => setSel(sel && keyOf(sel) === keyOf(p) ? null : p)}>
              <title>{`${p.city || ""} ${p.country || ""}・${p.n} ${unit}・${p.orgs.join("、")}`}</title>
            </circle>
          );
        })}
        {sel && (() => {
          const xy = proj([sel.lon, sel.lat]);
          if (!xy) return null;
          const text = `${sel.city || sel.country || "不知道"}・${intel ? `${sel.n} 個 IP` : `${sel.ips} 個 IP・${sel.n} 次`}`;
          const w = [...text].reduce((a, ch) => a + (ch.charCodeAt(0) > 255 ? 13 : 7.5), 0) + 20;
          const sc = u / k; // 標籤裡 1 單位 = 地圖上幾單位
          const r = ((5 + 11 * Math.sqrt(sel.n / max)) * Math.max(1, u * 0.7) / Math.sqrt(k)) / sc;
          // 貼著上緣或左右邊時往裡面靠，不要被切掉
          const below = (xy[1] - view.y * H) / sc < r + 40;
          const left = Math.min(Math.max(-w / 2, (view.x * W - xy[0]) / sc + 6), (view.x * W + W / k - xy[0]) / sc - w - 6);
          return (
            <g transform={`translate(${xy[0]},${xy[1]}) scale(${sc})`} pointerEvents="none">
              <g transform={`translate(${left},${below ? r + 8 : -r - 34})`}>
                <rect width={w} height={26} rx={7} className="fill-foreground" />
                <text x={w / 2} y={13} textAnchor="middle" dominantBaseline="central" className="fill-background text-[13px] font-semibold">{text}</text>
              </g>
            </g>
          );
        })()}
      </svg>
      </ZoomPan>
      )}
      </div>
      <div className={cn("min-w-0", wide && "lg:border-l")}>
      {sel && (
        <div className={cn("border-t px-4 py-3 sm:px-5", wide && "lg:border-t-0")}>
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-base font-bold">{[sel.city, sel.country].filter(Boolean).join("・") || "不知道在哪裡"}</h4>
            <span className="flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs"><span className={cn("size-2 rounded-full", CHIP[tagOf(sel)])} aria-hidden />{LAYER_NAME[tagOf(sel)]}</span>
            <button type="button" onClick={() => setSel(null)} className="ml-auto text-sm text-muted-foreground hover:text-foreground">關掉</button>
          </div>
          <dl className={cn("mt-2 grid grid-cols-2 gap-x-4 gap-y-2 text-sm", !wide && "sm:grid-cols-4")}>
            {!intel && <div><dt className="text-xs text-muted-foreground">次數{day ? `（${md(day)}）` : ""}</dt><dd className="font-semibold tabular-nums">{sel.n} 次</dd></div>}
            <div><dt className="text-xs text-muted-foreground">IP{intel && day ? `（${md(day)}）` : ""}</dt><dd className="font-semibold tabular-nums">{intel ? sel.n : sel.ips} 個</dd></div>
            {intel && tagOf(sel) !== "knock" && <div><dt className="text-xs text-muted-foreground">在誘餌試了</dt><dd className="font-semibold tabular-nums">{sel.tries || 0} 次</dd></div>}
            {(!intel || sel.last) && <div><dt className="text-xs text-muted-foreground">最後一次</dt><dd className="font-semibold tabular-nums">{sel.last ? when(sel.last) : "—"}</dd></div>}
            <div><dt className="text-xs text-muted-foreground">處理結果</dt><dd className="font-semibold">{intel ? RESULT[tagOf(sel)] : sel.banned ? `都擋下・所屬單位被封鎖 ${sel.banned} 次` : "都擋下"}</dd></div>
          </dl>
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
            單位：{sel.orgs.join("、") || "不知道"}
            {!!sel.cats?.length && <>・在試：{sel.cats.map((c) => CAT[c] || c).join("、")}</>}
            {!!sel.paths?.length && <>・{intel ? (tagOf(sel) === "knock" ? "敲的埠" : "碰了") : "試過的網址"}：<span className="break-all">{sel.paths.join("、")}</span></>}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-sm">
            {(sel.ip_list || []).map((ip) => (
              onEvidence
                ? <button key={ip} type="button" onClick={() => onEvidence(ip)} className="rounded-full border px-2.5 py-1 tabular-nums text-primary hover:bg-muted" title="看這個 IP 的證據">{ip}</button>
                : <span key={ip} className="tabular-nums">{ip}</span>
            ))}
            {sel.ips > (sel.ip_list || []).length && <span className="text-xs text-muted-foreground">等 {sel.ips} 個</span>}
            <a href={gmap(sel)} target="_blank" rel="noreferrer" className="ml-auto shrink-0 text-primary hover:underline">Google 地圖</a>
          </div>
          {onEvidence && !!sel.ip_list?.length && <p className="mt-1 text-xs text-muted-foreground">按 IP 看它的每一筆證據。</p>}
        </div>
      )}
      <div className={cn("border-t px-4 py-3 text-sm sm:px-5", wide && !sel && "lg:border-t-0")}>
        <div className="mb-1 text-xs font-semibold text-muted-foreground">地點排行{day ? `（${md(day)}）` : ""}</div>
        {shown.length ? (
          <ol className="-mx-2">
            {top.map((p, i) => (
              <li key={keyOf(p)}>
                <button type="button" onClick={() => setSel(sel && keyOf(sel) === keyOf(p) ? null : p)} aria-pressed={!!sel && keyOf(sel) === keyOf(p)}
                  className={cn("flex w-full items-center gap-3 rounded-md px-2 py-1.5 text-left hover:bg-muted/60", sel && keyOf(sel) === keyOf(p) && "bg-muted")}>
                  <span className="w-4 shrink-0 text-xs tabular-nums text-muted-foreground">{i + 1}</span>
                  <span className={cn("size-2.5 shrink-0 rounded-full", CHIP[tagOf(p)])} aria-hidden />
                  <span className="w-36 shrink-0 truncate font-medium sm:w-44">{[p.city, p.country].filter(Boolean).join("・") || "不知道"}</span>
                  <span className="min-w-0 flex-1 truncate text-muted-foreground">{p.orgs.join("、")}{!intel && p.ips > 1 ? `（${p.ips} 個 IP）` : ""}</span>
                  <span className="shrink-0 tabular-nums">{p.n} {unit}</span>
                </button>
              </li>
            ))}
          </ol>
        ) : <p className="text-muted-foreground">{day ? "這一天沒有外面的來源。" : off.length ? "開著的圖層裡沒有來源。" : "這段時間沒有外面的來源。"}</p>}
      </div>
      </div>
      </div>
      <WhatIs label="綠點是家裡・怎麼看？">
        <p>線從來源連到家裡（綠點），越粗、點越大表示{intel ? "IP" : "次數"}越多；{intel ? <>這裡是誘餌的訪客和敲路由器的人，不是碰到真正 App 的人（那張在下面「敲家裡 App 的人」）。紅色「進到誘餌裡面」進的是誘餌，不是家裡。{!!d.hidden && `點太多，IP 最少的 ${d.hidden} 個地點沒有畫。`}</> : "全部都被擋下了，沒有進來。"}上面的圖層可以一層一層關掉，「時間回放」可以只看某一天。點圓點或排行看是誰、試了什麼。{mode === "world" ? "兩指、滑鼠滾輪或點兩下放大（最多 60 倍；放大後點陣會換成海岸線，越放大越細），放大後拖曳移動。" : "街道地圖的圖片從 OpenStreetMap 下載，它會知道你在看哪一區和這個網站的位址（它規定要帶）。"}「Google 地圖」連結要點了才會打開。IP 位置只到城市（點在城市中心），放再大也不會更準；大多是租來的雲端主機，位置是機房，不是人在哪裡。IP 位置在樹莓派上查，不會送出去。</p>
      </WhatIs>
      {/* DB-IP 的授權要求標出處：一直顯示 */}
      <p className="px-4 pb-2.5 text-right text-[11px] text-muted-foreground sm:px-5"><a href="https://db-ip.com" target="_blank" rel="noreferrer" className="underline">IP Geolocation by DB-IP</a></p>
    </div>
  );
}
