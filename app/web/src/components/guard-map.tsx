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

interface Pt { lat: number; lon: number; city: string | null; country: string | null; n: number; ips: number; orgs: string[]; tags: string[] }
interface MapData { ready: boolean; busy: boolean; error: string | null; points: Pt[] }

const W = 960, H = 470;
const HOME: [number, number] = [121.5, 25.05];
const DOT: Record<string, string> = { maybe_mine: "fill-amber-500", research: "fill-blue-500", scan: "fill-orange-500", cloud: "fill-zinc-500" };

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

export default function GuardMap({ days }: { days: number }) {
  const [d, setD] = useState<MapData | null>(null);
  const [sel, setSel] = useState<Pt | null>(null);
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
  const max = useMemo(() => Math.max(1, ...(d?.points || []).map((p) => p.n)), [d]);
  const home = proj(HOME);
  if (!d) return <div className="h-48 animate-pulse rounded-xl bg-muted" />;
  if (!d.ready) return <p className="rounded-xl border px-4 py-3 text-sm text-muted-foreground">{d.busy ? "正在下載 IP 位置資料庫（約 60 MB），好了地圖就會出現。" : d.error ? `IP 位置資料庫還沒下載好：${d.error}` : "IP 位置資料庫幾分鐘內會下載，好了地圖就會出現。"}</p>;

  const top = sel ? [sel] : d.points.slice(0, 5);
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <div className="flex items-center gap-1 border-b px-2 py-1.5" role="group" aria-label="地圖">
        {([["world", "世界（不連外）"], ["street", "街道（OpenStreetMap）"]] as [Mode, string][]).map(([m, t]) => (
          <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
            className={cn("rounded-full px-3 py-1 text-sm", mode === m ? "bg-muted font-semibold" : "text-muted-foreground hover:text-foreground")}>{t}</button>
        ))}
      </div>
      {mode === "street" ? (
        <Suspense fallback={<div className="aspect-[960/470] w-full animate-pulse bg-muted" />}><StreetMap points={d.points} tagOf={tagOf} /></Suspense>
      ) : (
      <ZoomPan className="aspect-[960/470] w-full" max={MAX_ZOOM} apply={false} onView={setView}>
      <svg viewBox={`${view.x * W} ${view.y * H} ${W / k} ${H / k}`} className="block h-auto w-full" role="img" aria-label="敲門的來源在世界地圖上的位置">
        <path d={SPHERE} className="fill-sky-50 dark:fill-sky-950/30" />
        <path d={landPath} className="fill-muted stroke-border" strokeWidth={0.5 / k} />
        {home && (
          <g transform={`translate(${home[0]},${home[1]}) scale(${1 / k})`}>
            <circle r={5} className="fill-emerald-600" />
            <circle r={9} className="fill-none stroke-emerald-600" strokeWidth={1.5} />
          </g>
        )}
        {d.points.map((p) => {
          const xy = proj([p.lon, p.lat]);
          if (!xy) return null;
          const r = (3 + 11 * Math.sqrt(p.n / max)) / Math.sqrt(k);
          const tag = tagOf(p);
          return (
            <circle key={`${p.lat},${p.lon}`} cx={xy[0]} cy={xy[1]} r={r} className={`${DOT[tag]} cursor-pointer opacity-75 hover:opacity-100`}
              stroke={sel === p ? "currentColor" : "white"} strokeWidth={(sel === p ? 2 : 0.8) / k} onClick={() => setSel(sel === p ? null : p)}>
              <title>{`${p.city || ""} ${p.country || ""}・${p.n} 次・${p.orgs.join("、")}`}</title>
            </circle>
          );
        })}
      </svg>
      </ZoomPan>
      )}
      <div className="border-t px-4 py-3 text-sm sm:px-5">
        {d.points.length ? (
          <ul className="space-y-1">
            {top.map((p) => (
              <li key={`${p.lat},${p.lon}`} className="flex gap-3">
                <span className="w-44 shrink-0 truncate font-medium">{[p.city, p.country].filter(Boolean).join("・") || "不知道"}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground">{p.orgs.join("、")}{p.ips > 1 ? `（${p.ips} 個 IP）` : ""}</span>
                <span className="tabular-nums">{p.n} 次</span>
                <a href={gmap(p)} target="_blank" rel="noreferrer" className="shrink-0 text-primary hover:underline">Google 地圖</a>
              </li>
            ))}
          </ul>
        ) : <p className="text-muted-foreground">這段時間沒有外面的來源。</p>}
      </div>
      <WhatIs label="綠點是家裡・怎麼看？">
        <p>點圓點看是誰。{mode === "world" ? "兩指、滑鼠滾輪或點兩下放大（最多 60 倍，放大後海岸線會變細），放大後拖曳移動。" : "街道地圖的圖片從 OpenStreetMap 下載，它會知道你在看哪一區和這個網站的位址（它規定要帶）。"}「Google 地圖」連結要點了才會打開。IP 位置只到城市（點在城市中心），放再大也不會更準；大多是租來的雲端主機，位置是機房，不是人在哪裡。IP 位置在樹莓派上查，不會送出去。</p>
      </WhatIs>
      {/* DB-IP 的授權要求標出處：一直顯示 */}
      <p className="px-4 pb-2.5 text-right text-[11px] text-muted-foreground sm:px-5"><a href="https://db-ip.com" target="_blank" rel="noreferrer" className="underline">IP Geolocation by DB-IP</a></p>
    </div>
  );
}
