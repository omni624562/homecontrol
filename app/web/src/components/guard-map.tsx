import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { geoNaturalEarth1, geoPath } from "d3-geo";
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

interface Pt { lat: number; lon: number; city: string | null; country: string | null; n: number; ips: number; orgs: string[]; tags: string[]; ip_list?: string[]; paths?: string[]; cats?: string[]; banned?: number; days?: Record<string, number>; last?: number | null }
interface MapData { ready: boolean; busy: boolean; error: string | null; points: Pt[] }

const W = 960, H = 470;
const HOME: [number, number] = [121.5, 25.05];
const DOT: Record<string, string> = { maybe_mine: "fill-amber-500", research: "fill-blue-500", scan: "fill-orange-500", cloud: "fill-zinc-500" };
const LINE: Record<string, string> = { maybe_mine: "stroke-amber-500", research: "stroke-blue-500", scan: "stroke-orange-500", cloud: "stroke-zinc-500" };
const CHIP: Record<string, string> = { maybe_mine: "bg-amber-500", research: "bg-blue-500", scan: "bg-orange-500", cloud: "bg-zinc-500" };
// 圖層：照來源的種類分，可以一層一層關掉
const LAYERS: [string, string][] = [["scan", "自動掃描"], ["cloud", "雲端主機"], ["research", "研究掃描"], ["maybe_mine", "可能是自己人"]];
const LAYER_NAME = Object.fromEntries(LAYERS);
const CAT: Record<string, string> = { file: "偷讀系統檔案", device: "路由器、VPN 漏洞", ai: "AI 工具連接口", web: "網站程式、設定檔", auth: "家裡的登入流程", look: "隨便看看" };
const p2 = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
const md = (s: string) => `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}`;
const when = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${p2(d.getHours())}:${p2(d.getMinutes())}`; };
const keyOf = (p: Pt) => `${p.lat},${p.lon}`;

const topo = land110 as unknown as Topology<{ land: GeometryCollection }>;
// 以台灣這一側為中心（台灣、日本課本的世界地圖）：中線放在東經 150 度，切開的地方在大西洋，各大陸都完整
const proj = geoNaturalEarth1().rotate([-150, 0]).fitExtent([[4, 4], [W - 4, H - 4]], { type: "Sphere" });
const path = geoPath(proj);
const LAND = path(feature(topo, topo.objects.land)) || "";
const MAX_ZOOM = 60;
// 放大後換更細的海岸線：4 倍以上用 1:5000 萬（約 150 kB），15 倍以上用 1:1000 萬（約 900 kB），要用到才下載
const toPath = (m: { default: unknown }) => { const t = m.default as Topology<{ land: GeometryCollection }>; return path(feature(t, t.objects.land)) || ""; };
const FINE: [number, () => Promise<string>][] = [
  [15, () => import("world-atlas/land-10m.json").then(toPath)],
  [4, () => import("world-atlas/land-50m.json").then(toPath)],
];
const SPHERE = path({ type: "Sphere" }) || "";
const tagOf = (p: Pt) => (p.tags.includes("maybe_mine") ? "maybe_mine" : p.tags.includes("research") && p.tags.length === 1 ? "research" : p.tags.includes("scan") ? "scan" : "cloud");
type Mode = "world" | "street";
const MODE_KEY = "guard-map-mode";
const readMode = (): Mode => { try { return localStorage.getItem(MODE_KEY) === "street" ? "street" : "world"; } catch { return "world"; } };

export default function GuardMap({ days, onEvidence }: { days: number; onEvidence?: (ip: string) => void }) {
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
  useEffect(() => { api<MapData>("GET", `/api/guard/map?days=${days}`).then(setD).catch(() => {}); }, [days]);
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

  const top = shown.slice(0, 5);
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="flex items-center gap-1 border-b px-2 py-1.5" role="group" aria-label="地圖">
        {([["world", "世界（不連外）"], ["street", "街道（OpenStreetMap）"]] as [Mode, string][]).map(([m, t]) => (
          <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
            className={cn("rounded-full px-3 py-1 text-sm", mode === m ? "bg-muted font-semibold" : "text-muted-foreground hover:text-foreground")}>{t}</button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 border-b px-3 py-2" role="group" aria-label="圖層">
        {LAYERS.filter(([t]) => (d.points || []).some((p) => tagOf(p) === t)).map(([t, name]) => {
          const on = !off.includes(t);
          return (
            <button key={t} type="button" aria-pressed={on} onClick={() => setOff(on ? [...off, t] : off.filter((x) => x !== t))}
              className={cn("flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm", on ? "bg-background font-medium" : "text-muted-foreground line-through opacity-60")}>
              <span className={cn("size-2.5 rounded-full", CHIP[t])} aria-hidden />{name} {total(t)}
            </button>
          );
        })}
      </div>
      {hasDays && (
        <label className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2 text-sm sm:px-5">
          <span className="shrink-0 text-muted-foreground">時間回放</span>
          <input type="range" min={0} max={dayList.length} step={1} value={dayIdx} onChange={(e) => setDayIdx(Number(e.target.value))} className="min-w-32 flex-1 accent-primary" aria-label="時間回放：選某一天" />
          <span className="w-24 shrink-0 text-right font-medium tabular-nums">{day ? md(day) : `整段 ${days} 天`}</span>
        </label>
      )}
      {mode === "street" ? (
        <Suspense fallback={<div className="aspect-[960/470] w-full animate-pulse bg-muted" />}><StreetMap points={shown} tagOf={tagOf} /></Suspense>
      ) : (
      <ZoomPan className="aspect-[960/470] w-full" max={MAX_ZOOM} apply={false} onView={setView}>
      <svg viewBox={`${view.x * W} ${view.y * H} ${W / k} ${H / k}`} className="block h-auto w-full" role="img" aria-label="敲門的來源在世界地圖上的位置">
        <path d={SPHERE} className="fill-sky-50 dark:fill-sky-950/30" />
        <path d={landPath} className="fill-muted stroke-border" strokeWidth={0.5 / k} />
        {home && shown.map((p) => {
          const xy = proj([p.lon, p.lat]);
          if (!xy) return null;
          const dx = home[0] - xy[0], dy = home[1] - xy[1], len = Math.hypot(dx, dy);
          const on = sel !== null && keyOf(sel) === keyOf(p);
          return <path key={`a${keyOf(p)}`} d={`M${xy[0]},${xy[1]} Q${(xy[0] + home[0]) / 2},${(xy[1] + home[1]) / 2 - len * 0.22} ${home[0]},${home[1]}`}
            className={cn("fill-none", LINE[tagOf(p)])} opacity={on ? 0.95 : sel ? 0.12 : 0.35} strokeWidth={(0.7 + 2.3 * Math.sqrt(p.n / max)) / k} strokeLinecap="round" />;
        })}
        {home && (
          <g transform={`translate(${home[0]},${home[1]}) scale(${1 / k})`}>
            <circle r={5} className="fill-emerald-600" />
            <circle r={9} className="fill-none stroke-emerald-600" strokeWidth={1.5} />
          </g>
        )}
        {shown.map((p) => {
          const xy = proj([p.lon, p.lat]);
          if (!xy) return null;
          const r = (3 + 11 * Math.sqrt(p.n / max)) / Math.sqrt(k);
          const tag = tagOf(p);
          return (
            <circle key={keyOf(p)} cx={xy[0]} cy={xy[1]} r={r} className={`${DOT[tag]} cursor-pointer opacity-75 hover:opacity-100`}
              stroke={sel && keyOf(sel) === keyOf(p) ? "currentColor" : "white"} strokeWidth={(sel && keyOf(sel) === keyOf(p) ? 2 : 0.8) / k} onClick={() => setSel(sel && keyOf(sel) === keyOf(p) ? null : p)}>
              <title>{`${p.city || ""} ${p.country || ""}・${p.n} 次・${p.orgs.join("、")}`}</title>
            </circle>
          );
        })}
      </svg>
      </ZoomPan>
      )}
      {sel && (
        <div className="border-t px-4 py-3 sm:px-5">
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-base font-bold">{[sel.city, sel.country].filter(Boolean).join("・") || "不知道在哪裡"}</h4>
            <span className="flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs"><span className={cn("size-2 rounded-full", CHIP[tagOf(sel)])} aria-hidden />{LAYER_NAME[tagOf(sel)]}</span>
            <button type="button" onClick={() => setSel(null)} className="ml-auto text-sm text-muted-foreground hover:text-foreground">關掉</button>
          </div>
          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
            <div><dt className="text-xs text-muted-foreground">次數{day ? `（${md(day)}）` : ""}</dt><dd className="font-semibold tabular-nums">{sel.n} 次</dd></div>
            <div><dt className="text-xs text-muted-foreground">IP</dt><dd className="font-semibold tabular-nums">{sel.ips} 個</dd></div>
            <div><dt className="text-xs text-muted-foreground">最後一次</dt><dd className="font-semibold tabular-nums">{sel.last ? when(sel.last) : "—"}</dd></div>
            <div><dt className="text-xs text-muted-foreground">處理結果</dt><dd className="font-semibold">{sel.banned ? `都擋下・所屬單位被封鎖 ${sel.banned} 次` : "都擋下"}</dd></div>
          </dl>
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
            單位：{sel.orgs.join("、") || "不知道"}
            {!!sel.cats?.length && <>・在試：{sel.cats.map((c) => CAT[c] || c).join("、")}</>}
            {!!sel.paths?.length && <>・試過的網址：<span className="break-all">{sel.paths.join("、")}</span></>}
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
      <div className="border-t px-4 py-3 text-sm sm:px-5">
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
                  <span className="min-w-0 flex-1 truncate text-muted-foreground">{p.orgs.join("、")}{p.ips > 1 ? `（${p.ips} 個 IP）` : ""}</span>
                  <span className="shrink-0 tabular-nums">{p.n} 次</span>
                </button>
              </li>
            ))}
          </ol>
        ) : <p className="text-muted-foreground">{day ? "這一天沒有外面的來源。" : off.length ? "開著的圖層裡沒有來源。" : "這段時間沒有外面的來源。"}</p>}
      </div>
      <WhatIs label="綠點是家裡・怎麼看？">
        <p>線從來源連到家裡（綠點），越粗、點越大表示次數越多；全部都被擋下了，沒有進來。上面的圖層可以一層一層關掉，「時間回放」可以只看某一天。點圓點或排行看是誰、試了什麼。{mode === "world" ? "兩指、滑鼠滾輪或點兩下放大（最多 60 倍，放大後海岸線會變細），放大後拖曳移動。" : "街道地圖的圖片從 OpenStreetMap 下載，它會知道你在看哪一區和這個網站的位址（它規定要帶）。"}「Google 地圖」連結要點了才會打開。IP 位置只到城市（點在城市中心），放再大也不會更準；大多是租來的雲端主機，位置是機房，不是人在哪裡。IP 位置在樹莓派上查，不會送出去。</p>
      </WhatIs>
      {/* DB-IP 的授權要求標出處：一直顯示 */}
      <p className="px-4 pb-2.5 text-right text-[11px] text-muted-foreground sm:px-5"><a href="https://db-ip.com" target="_blank" rel="noreferrer" className="underline">IP Geolocation by DB-IP</a></p>
    </div>
  );
}
