import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { WhatIs } from "@/components/sec-ui";

// 安全頁「裝置足跡」分頁：連線關係圖（裝置 → 服務類別 → 國家）和每台裝置的隱私標籤。
// 資料是樹莓派上 AdGuard 的查詢紀錄（後端 plughub/dnsflow.py），次數是「查了幾次網址」

interface Dev {
  ip: string; name: string; grade: string; pts: number; n: number; per_day: number; blocked: number; sites: number;
  countries: [string, number][]; n_countries: number; companies: [string, number][]; n_companies: number;
  trackers: [string, number][]; n_trackers: number; cats: [string, number][]; tip: string;
}
interface Link { d: string; c: string; w: string; n: number }
interface Data { ready: boolean; error?: string | null; at?: number; since?: string; days?: number; devices: Dev[]; links: Link[] }

const BLOCKED = "廣告追蹤（已擋）";
const num = (n: number) => n.toLocaleString("en-US");
const GRADE: Record<string, string> = { A: "bg-emerald-600", B: "bg-teal-600", C: "bg-sky-700", D: "bg-amber-600", E: "bg-red-700", "?": "bg-zinc-500" };

export function SecFootprint() {
  const [d, setD] = useState<Data | null>(null);
  useEffect(() => { api<Data>("GET", "/api/dnsflow").then(setD).catch(() => {}); }, []);
  if (!d) return <div className="h-40 animate-pulse rounded-xl bg-muted" />;
  if (!d.ready) return <p className="rounded-xl border bg-card px-4 py-6 text-sm text-muted-foreground">{d.error ? `讀不到 AdGuard 的查詢紀錄：${d.error}` : "還沒有資料：樹莓派每小時整理一次 AdGuard 的查詢紀錄，等一下再來看。"}</p>;
  return (
    <div className="space-y-6">
      <Flow d={d} />
      <Labels devices={d.devices} days={d.days || 7} />
    </div>
  );
}

// ---- 連線關係圖 ----
const FW = 900, FH = 440, BAR = 10, GAP = 8, X = [170, 455, 740];
const top = (m: Map<string, number>, k: number, rest: string) => {
  const all = [...m.entries()].sort((a, b) => b[1] - a[1]);
  const keep = all.slice(0, k);
  const other = all.slice(k).reduce((a, [, n]) => a + n, 0);
  return { keep: new Set(keep.map(([s]) => s)), order: [...keep.map(([s]) => s), ...(other ? [rest] : [])] };
};

function Flow({ d }: { d: Data }) {
  const [dev, setDev] = useState<string | null>(null);
  const chips = useMemo(() => [...d.devices].sort((a, b) => b.n - a.n).slice(0, 8).map((x) => x.name), [d]);
  const g = useMemo(() => {
    const links = dev ? d.links.filter((l) => l.d === dev) : d.links;
    const sum = (key: (l: Link) => string) => { const m = new Map<string, number>(); for (const l of links) m.set(key(l), (m.get(key(l)) || 0) + l.n); return m; };
    const D = top(sum((l) => l.d), 7, "其他裝置"), C = top(sum((l) => l.c), 9, "其他類別"), Wd = top(sum((l) => l.w), 8, "其他國家");
    const dn = (s: string) => (D.keep.has(s) ? s : "其他裝置"), cn2 = (s: string) => (C.keep.has(s) ? s : "其他類別"), wn = (s: string) => (Wd.keep.has(s) ? s : "其他國家");
    const total = links.reduce((a, l) => a + l.n, 0) || 1;
    const cols = [D.order, C.order, Wd.order];
    const size = [new Map<string, number>(), new Map<string, number>(), new Map<string, number>()];
    const ab = new Map<string, number>(), bc = new Map<string, number>();
    for (const l of links) {
      const a = dn(l.d), b = cn2(l.c), c = wn(l.w);
      size[0].set(a, (size[0].get(a) || 0) + l.n); size[1].set(b, (size[1].get(b) || 0) + l.n); size[2].set(c, (size[2].get(c) || 0) + l.n);
      ab.set(`${a}\t${b}`, (ab.get(`${a}\t${b}`) || 0) + l.n); bc.set(`${b}\t${c}`, (bc.get(`${b}\t${c}`) || 0) + l.n);
    }
    const scale = (FH - GAP * (Math.max(...cols.map((c) => c.length)) - 1)) / total;
    const pos = cols.map((col, i) => { let y = 0; const m = new Map<string, { y: number; h: number }>(); for (const s of col) { const h = Math.max(2, (size[i].get(s) || 0) * scale); m.set(s, { y, h }); y += h + GAP; } return m; });
    // 帶子：在來源那一邊照目的地的順序疊，在目的地那一邊照來源的順序疊
    const ribbons = (m: Map<string, number>, i: number) => {
      const out = new Map<string, number>(), inn = new Map<string, number>();
      const list = [...m.entries()].map(([k, n]) => { const [a, b] = k.split("\t"); return { a, b, n }; });
      const res: { a: string; b: string; n: number; y0: number; y1: number; h: number }[] = [];
      for (const r of [...list].sort((p, q) => cols[i].indexOf(p.a) - cols[i].indexOf(q.a) || cols[i + 1].indexOf(p.b) - cols[i + 1].indexOf(q.b))) {
        const h = Math.max(0.6, r.n * scale), o = out.get(r.a) || 0;
        out.set(r.a, o + h);
        res.push({ ...r, h, y0: pos[i].get(r.a)!.y + o, y1: 0 });
      }
      for (const r of [...res].sort((p, q) => cols[i + 1].indexOf(p.b) - cols[i + 1].indexOf(q.b) || cols[i].indexOf(p.a) - cols[i].indexOf(q.a))) {
        const o = inn.get(r.b) || 0;
        inn.set(r.b, o + r.h);
        r.y1 = pos[i + 1].get(r.b)!.y + o;
      }
      return res;
    };
    return { cols, size, pos, r1: ribbons(ab, 0), r2: ribbons(bc, 1), total };
  }, [d, dev]);
  const band = (x0: number, x1: number, r: { y0: number; y1: number; h: number }) => {
    const m = (x0 + x1) / 2;
    return `M${x0},${r.y0}C${m},${r.y0} ${m},${r.y1} ${x1},${r.y1}L${x1},${r.y1 + r.h}C${m},${r.y1 + r.h} ${m},${r.y0 + r.h} ${x0},${r.y0 + r.h}Z`;
  };
  const tone = (cat: string) => (cat === BLOCKED ? "fill-indigo-500" : cat.startsWith("其他") ? "fill-zinc-400" : "fill-teal-600");
  const blockedShare = Math.round(((g.size[1].get(BLOCKED) || 0) / g.total) * 100);
  const topW = g.cols[2].find((w) => w !== "沒有連出去" && w !== "不知道" && w !== "家裡內網");
  return (
    <section className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 pt-4 sm:px-5">
        <h3 className="text-lg font-bold">連線關係圖</h3>
        <p className="text-sm text-muted-foreground">裝置 → 查哪一類服務 → 服務在哪個國家。帶子越粗，查的次數越多。</p>
        <span className="ml-auto text-sm tabular-nums text-muted-foreground">最近 {d.days} 天・共 {num(g.total)} 次查詢</span>
      </div>
      <div className="flex gap-1.5 overflow-x-auto px-4 py-3 sm:px-5" role="group" aria-label="看哪一台裝置">
        {[null, ...chips].map((c) => (
          <button key={c ?? "all"} type="button" aria-pressed={dev === c} onClick={() => setDev(c)}
            className={cn("shrink-0 rounded-full border px-3 py-1.5 text-sm", dev === c ? "border-primary bg-primary font-semibold text-primary-foreground" : "hover:bg-muted")}>{c ?? "全部裝置"}</button>
        ))}
      </div>
      <div className="overflow-x-auto px-2 pb-2">
        <svg viewBox={`0 -8 ${FW} ${FH + 16}`} className="block h-auto w-full min-w-[640px]" role="img" aria-label="連線關係圖：裝置連到哪一類服務、服務在哪個國家">
          {g.r1.map((r) => <path key={`a${r.a}${r.b}`} d={band(X[0] + BAR, X[1], r)} className={tone(r.b)} opacity={0.3}><title>{`${r.a} → ${r.b}：${num(r.n)} 次`}</title></path>)}
          {g.r2.map((r) => <path key={`b${r.a}${r.b}`} d={band(X[1] + BAR, X[2], r)} className={tone(r.a)} opacity={0.3}><title>{`${r.a} → ${r.b}：${num(r.n)} 次`}</title></path>)}
          {g.cols.map((col, i) => col.map((s) => {
            const p = g.pos[i].get(s)!;
            const n = g.size[i].get(s) || 0;
            return (
              <g key={`${i}${s}`}>
                <rect x={X[i]} y={p.y} width={BAR} height={p.h} rx={2} className={i === 1 ? tone(s) : "fill-foreground"} />
                {p.h >= 9 && (
                  <text x={i === 0 ? X[i] - 8 : X[i] + BAR + 8} y={p.y + p.h / 2} textAnchor={i === 0 ? "end" : "start"} dominantBaseline="central" className="fill-foreground text-[12px] font-medium">
                    {s.length > 12 ? `${s.slice(0, 11)}…` : s} <tspan className="fill-muted-foreground font-normal">{num(n)}</tspan>
                  </text>
                )}
              </g>
            );
          }))}
        </svg>
      </div>
      <p className="mx-4 mb-4 rounded-lg border bg-muted/40 px-3 py-2.5 text-sm leading-relaxed sm:mx-5">
        {dev ? `${dev}：` : ""}{blockedShare}% 的查詢是廣告或追蹤，全部擋下了，沒有連出去{topW ? `；其他的最常連到${topW}` : ""}。
      </p>
      <WhatIs>
        <p>資料是樹莓派上 AdGuard 的查詢紀錄：裝置要連一個網址之前會先問 AdGuard，所以看得到每台裝置想連去哪裡。次數是「問了幾次」，不是連了幾次，也不是傳了多少資料。</p>
        <p>服務類別和公司是自己整理的對照表，沒列到的算「其他」。國家是用解析到的位址查的（樹莓派上的離線資料庫），常常是最近的機房，不一定是公司所在地；「不知道」是沒有拿到位址的。</p>
        <p>手機用行動網路、或裝置自己用加密 DNS 繞過家裡的時候，這裡看不到。全部在樹莓派上算，不送出去，也不放進備份。</p>
      </WhatIs>
    </section>
  );
}

// ---- 隱私標籤 ----
type Sort = "risk" | "n" | "name";
function Labels({ devices, days }: { devices: Dev[]; days: number }) {
  const [sort, setSort] = useState<Sort>("risk");
  const [all, setAll] = useState(false);
  const list = useMemo(() => [...devices].sort((a, b) => (sort === "risk" ? b.pts - a.pts || b.n - a.n : sort === "n" ? b.n - a.n : a.name.localeCompare(b.name, "zh-Hant"))), [devices, sort]);
  const shown = all ? list : list.slice(0, 9);
  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2 px-1">
        <h3 className="text-lg font-bold">隱私標籤</h3>
        <span className="text-sm text-muted-foreground">{devices.length} 台裝置・最近 {days} 天</span>
        <div className="ml-auto flex gap-1.5" role="group" aria-label="排序">
          {([["risk", "最需要注意"], ["n", "查最多"], ["name", "名稱"]] as [Sort, string][]).map(([k, t]) => (
            <button key={k} type="button" aria-pressed={sort === k} onClick={() => setSort(k)}
              className={cn("rounded-full border px-3 py-1.5 text-sm", sort === k ? "border-foreground bg-foreground font-semibold text-background" : "text-muted-foreground hover:bg-muted")}>{t}</button>
          ))}
        </div>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((x) => <Label key={x.ip} x={x} />)}
      </div>
      {list.length > 9 && (
        <button type="button" onClick={() => setAll(!all)} className="mt-3 w-full rounded-xl border bg-card px-4 py-2.5 text-sm font-medium text-primary hover:bg-muted/60">
          {all ? "收起來" : `看全部 ${list.length} 台`}
        </button>
      )}
      <p className="mt-3 px-1 text-xs leading-relaxed text-muted-foreground">隱私等級是自己訂的算法，只是參考：看被擋的追蹤佔多少、連到幾個國家、幾家公司。A 最少、E 最多；「?」是查詢還太少。看不到每台裝置傳了多少資料、有沒有加密。</p>
    </section>
  );
}

function Label({ x }: { x: Dev }) {
  const Row = ({ k, v, sub, warn }: { k: string; v: string; sub?: string; warn?: boolean }) => (
    <div className="flex items-baseline justify-between gap-3 border-b py-2 last:border-b-0">
      <dt className="shrink-0 text-sm">{k}</dt>
      <dd className={cn("min-w-0 text-right text-sm font-semibold", warn && "text-red-700 dark:text-red-400")}>
        {v}{sub && <span className="block truncate text-xs font-normal text-muted-foreground" title={sub}>{sub}</span>}
      </dd>
    </div>
  );
  return (
    <article className="rounded-xl border-2 border-foreground/80 bg-card p-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-xs text-muted-foreground">隱私標籤</div>
          <h4 className="truncate text-lg font-bold leading-tight" title={x.name}>{x.name}</h4>
          <div className="text-xs tabular-nums text-muted-foreground">{x.ip}</div>
        </div>
        <div className="shrink-0 text-center">
          <div className={cn("grid size-11 place-items-center rounded-lg text-xl font-extrabold text-white", GRADE[x.grade] || GRADE["?"])} aria-label={`隱私等級 ${x.grade === "?" ? "還在觀察" : x.grade}`}>{x.grade}</div>
          <div className="mt-0.5 text-[11px] text-muted-foreground">隱私等級</div>
        </div>
      </div>
      <div className="mt-3 flex items-baseline justify-between border-y-4 border-foreground/80 py-2">
        <span className="text-sm">每天查詢</span>
        <span className="text-xl font-extrabold tabular-nums">{x.grade === "?" ? "觀察中" : `${num(x.per_day)} 次`}</span>
      </div>
      <dl>
        <Row k="連到的國家" v={`${x.n_countries} 國`} sub={x.countries.map(([c]) => c).join("、")} warn={x.n_countries > 8} />
        <Row k="連到的公司" v={`${x.n_companies} 家`} sub={x.companies.slice(0, 4).map(([c]) => c).join("、")} />
        <Row k="追蹤器" v={x.n_trackers ? `${x.n_trackers} 個（擋了 ${num(x.blocked)} 次）` : "沒有發現"} sub={x.trackers.slice(0, 2).map(([c]) => c).join("、")} warn={x.blocked / Math.max(1, x.n) > 0.3} />
      </dl>
      {x.cats.length > 0 && (
        <div className="mt-2">
          <div className="text-xs font-semibold">最常查的服務</div>
          <div className="mt-1 flex flex-wrap gap-1.5">{x.cats.map(([c]) => <span key={c} className="rounded-full bg-muted px-2.5 py-0.5 text-xs">{c}</span>)}</div>
        </div>
      )}
      <p className="mt-3 border-t-4 border-foreground/80 pt-2 text-xs leading-relaxed text-muted-foreground">{x.tip}</p>
    </article>
  );
}
