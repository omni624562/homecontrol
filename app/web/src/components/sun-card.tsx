import { useEffect, useState } from "react";
import { Sun } from "lucide-react";
import { Sheet } from "@/components/responsive-sheet";
import { Segmented } from "@/components/schedule-bits";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

interface Pt { t: number; lit: number }
interface Cam { cam: string; name: string; points: Pt[]; first: number | null; last: number | null; minutes: number; peak: number; peak_t: number; now: Pt }
interface Out { t: number; sunny: boolean | null; uv: number | null; text: string | null }
interface Ir { on: boolean; t: number; before: boolean | null; changes: { t: number; on: boolean }[] }
interface Today { cams: Cam[]; lit: number; every: number; outside?: { station: string | null; points: Out[] }; ir?: Record<string, Ir>; sun: { az: number; el: number; sunrise: number | null; sunset: number | null } | null }

const hhmm = (t: number) => new Date(t * 1000).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
const mm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const pct = (x: number) => `${Math.round(x * 100)}%`;
const dur = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} 小時${m % 60 ? ` ${m % 60} 分` : ""}` : `${m} 分`);
const dir = (az: number) => ["北", "東北", "東", "東南", "南", "西南", "西", "西北"][Math.round(az / 45) % 8];

// 生活頁「日照」：室內攝影機看到的陽光（畫面被太陽直射的比例），今天每 5 分鐘一條
export function SunCard() {
  const [d, setD] = useState<Today | null>(null);
  const [err, setErr] = useState(false);
  const [pick, setPick] = useState<string | null>(null);
  useEffect(() => {
    const load = () => api<Today>("GET", "/api/sunlog/today").then((r) => { setD(r); setErr(false); }).catch(() => setErr(true));
    load();
    const t = window.setInterval(load, 300000);
    return () => window.clearInterval(t);
  }, []);

  const c = d?.cams.find((x) => x.cam === pick) || d?.cams[0];
  const S = d?.sun;
  const fresh = c && Date.now() / 1000 - c.now.t < 15 * 60; // 最後一筆在 15 分鐘內才算「現在」
  const up = S ? S.el > 2 : false;
  const nowLit = fresh && c ? c.now.lit : 0;
  const on = nowLit >= (d?.lit ?? 0.02);

  const O = d?.outside;
  const oLast = O?.points[O.points.length - 1];
  // 攝影機說有照到、氣象站卻說外面沒出太陽（30 分鐘內的資料）：不要講得那麼肯定
  const doubt = on && !!oLast && oLast.sunny === false && Date.now() / 1000 - oLast.t < 30 * 60;

  const big = !d ? (err ? "讀不到" : "讀取中…") : !c ? (up ? "還沒有紀錄" : "太陽還沒出來") : !up && !fresh ? "太陽下山了" : on ? (doubt ? "可能有陽光照進來" : "現在有陽光照進來") : "現在沒有直射";
  const day = !c ? "" : c.first ? `今天 ${hhmm(c.first)} 開始照到・共約 ${dur(c.minutes)}・最多照到畫面 ${pct(c.peak)}（${hhmm(c.peak_t)}）` : "今天還沒有陽光照進來";
  const small = !c ? (d && !S ? "要先在設定裡填家裡的位置，才算得出太陽在哪" : "太陽出來後每 5 分鐘看一次室內攝影機")
    : doubt ? `攝影機看到亮的條紋，但外面現在${oLast?.text || "沒出太陽"}，也可能是反光` : day;

  // 時間軸（沒有日出日落的話用 6～18 點）
  const day0 = new Date(); day0.setHours(0, 0, 0, 0);
  const t0 = day0.getTime() / 1000;
  // 日出前 1 小時到日落後 2 小時：看得到天黑後夜視燈什麼時候開
  const from = (S?.sunrise ?? 360) - 60, to = Math.min(1440, (S?.sunset ?? 1080) + 120);
  const span = to - from;
  const max = Math.max(0.15, ...(c?.points.map((p) => p.lit) || [0]));
  const ticks = [6, 9, 12, 15, 18, 21].map((h) => h * 60).filter((m) => m > from && m < to);
  const nowMin = (Date.now() / 1000 - t0) / 60;
  const xOf = (t: number) => `${(((t - t0) / 60 - from) / span) * 100}%`;
  const inDay = (t: number) => { const m = (t - t0) / 60; return m >= from && m <= to; };
  const sunnyMin = (O?.points.filter((p) => p.sunny).length ?? 0) * 10;
  const ir = c && d?.ir?.[c.cam];

  return (
    <Sheet inline open onOpenChange={() => {}} title="日照" icon={<Sun />}
      description={c ? `${c.name} 攝影機・畫面被太陽直射的比例` : "室內攝影機看到的陽光"}
      aside={S && up ? <span className="text-xs text-muted-foreground tabular-nums">太陽在{dir(S.az)}・高 {Math.round(S.el)}°</span> : undefined}>
      <div className="flex flex-col gap-3">
        {d && d.cams.length > 1 && <Segmented label="攝影機" value={c?.cam || ""} onChange={setPick} options={d.cams.map((x) => [x.cam, x.name])} />}
        <div className="flex h-[84px] shrink-0 items-center gap-4 rounded-xl bg-muted/60 px-4">
          <div className="min-w-0 flex-1">
            <div className={cn("truncate text-xl font-bold tracking-tight", on && "text-amber-700 dark:text-amber-400")}>{big}</div>
            <div className="line-clamp-2 text-sm leading-snug text-muted-foreground">{small}</div>
          </div>
          {fresh && c && <div className="shrink-0 text-right"><div className="text-2xl font-bold tabular-nums">{pct(nowLit)}</div><div className="text-xs text-muted-foreground">畫面照到・{hhmm(c.now.t)}</div></div>}
        </div>

        <div>
          <div className="relative h-36 border-b" role="img" aria-label={c ? `今天的日照：${day}` : "今天還沒有日照紀錄"}>
            {/* 2% 門檻線：超過才算照到 */}
            <div className="absolute inset-x-0 border-t border-dashed border-muted-foreground/30" style={{ bottom: `${((d?.lit ?? 0.02) / max) * 100}%` }} />
            {nowMin > from && nowMin < to && <div className="absolute inset-y-0 w-px bg-primary/50" style={{ left: `${((nowMin - from) / span) * 100}%` }} title="現在" />}
            {c?.points.map((p) => {
              const m = (p.t - t0) / 60;
              if (m < from || m > to) return null;
              return (
                <div key={p.t} title={`${hhmm(p.t)} 照到 ${pct(p.lit)}`}
                  className={cn("absolute bottom-0 rounded-t-sm", p.lit >= (d?.lit ?? 0.02) ? "bg-amber-400 dark:bg-amber-500" : "bg-muted-foreground/25")}
                  style={{ left: `${((m - from) / span) * 100}%`, width: `max(2px, ${(5 / span) * 100 * 0.8}%)`, height: `${Math.max(2, (p.lit / max) * 100)}%` }} />
              );
            })}
            {!c?.points.length && <div className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">{d ? "今天還沒有紀錄" : ""}</div>}
          </div>
          <div className="relative h-5 text-xs text-muted-foreground tabular-nums">
            {ticks.map((m) => <span key={m} className="absolute -translate-x-1/2" style={{ left: `${((m - from) / span) * 100}%` }}>{mm(m)}</span>)}
          </div>
          {/* 外面：氣象站這 10 分鐘有沒有出太陽 */}
          {O?.station && (
            <div className="mt-1.5">
              <div className="mb-0.5 text-xs text-muted-foreground">外面（{O.station}站有沒有出太陽）</div>
              <div className="relative h-2.5 overflow-hidden rounded-full bg-muted" role="img" aria-label={`${O.station}站今天出太陽約 ${dur(sunnyMin)}`}>
                {O.points.filter((p) => p.sunny != null && inDay(p.t - 600)).map((p) => (
                  <div key={p.t} title={`${hhmm(p.t - 600)}～${hhmm(p.t)} ${p.sunny ? "有出太陽" : "沒出太陽"}${p.text ? `・${p.text}` : ""}`}
                    className={cn("absolute inset-y-0", p.sunny ? "bg-amber-400 dark:bg-amber-500" : "bg-slate-400/60")}
                    style={{ left: xOf(p.t - 600), width: `${(10 / span) * 100}%` }} />
                ))}
              </div>
            </div>
          )}
          {/* 攝影機夜視燈：開著的時段 */}
          {ir && (
            <div className="mt-1.5">
              <div className="mb-0.5 text-xs text-muted-foreground">攝影機夜視燈</div>
              <div className="relative h-2.5 overflow-hidden rounded-full bg-muted" role="img" aria-label={`夜視燈現在${ir.on ? "開著" : "關著"}`}>
                {(() => {
                  // 開著的時段：從「開」到下一個「關」（或現在）
                  const segs: [number, number][] = [];
                  let start: number | null = ir.before ? t0 : null; // 0 點就開著的話從 0 點畫起；不知道的話不畫
                  for (const x of ir.changes) {
                    if (x.on && start == null) start = x.t;
                    if (!x.on && start != null) { segs.push([start, x.t]); start = null; }
                  }
                  if (start != null) segs.push([start, Date.now() / 1000]);
                  return segs.map(([a, b]) => {
                    const l = Math.max(from, (a - t0) / 60), rr = Math.min(to, (b - t0) / 60);
                    return rr > l ? <div key={a} className="absolute inset-y-0 bg-indigo-500/70" title={`${hhmm(a)}～${hhmm(b)} 夜視燈開著`} style={{ left: `${((l - from) / span) * 100}%`, width: `${((rr - l) / span) * 100}%` }} /> : null;
                  });
                })()}
              </div>
            </div>
          )}
        </div>

        {/* 平常只留一行；怎麼看收起來，想知道再點開 */}
        <div className="text-xs leading-relaxed text-muted-foreground">
          {c?.first != null && doubt && <p>{day}</p>}
          {S?.sunrise != null && S?.sunset != null && <p>日出 {mm(S.sunrise)}・日落 {mm(S.sunset)}{O?.station ? `・外面今天出太陽約 ${dur(sunnyMin)}` : ""}</p>}
          <details className="group mt-1">
            <summary className="flex min-h-8 cursor-pointer list-none items-center gap-1 font-medium text-primary [&::-webkit-details-marker]:hidden">
              這張圖怎麼看<span className="transition-transform group-open:rotate-90" aria-hidden="true">›</span>
            </summary>
            <ul className="mt-1 flex list-disc flex-col gap-1 pl-4">
              <li>橘色長條：攝影機看到陽光直射（畫面 2% 以上又亮、又有窗框影子那種明暗條紋；整面牆被照亮或開燈不算）。每 5 分鐘看一次亮度，只記數字、不存照片。</li>
              {O?.station && <li>「外面」是氣象署{O.station}站，橘色是那 10 分鐘有出太陽{oLast?.text ? `；現在${oLast.text}` : ""}{oLast?.uv != null ? `、紫外線 ${oLast.uv}` : ""}。</li>}
              {ir && <li>「夜視燈」是攝影機覺得太暗、打開紅外線的時段（現在{ir.on ? "開著" : "關著"}）。</li>}
              <li>下面這兩條先記下來對照，還不會拿來開關燈。</li>
            </ul>
          </details>
        </div>
      </div>
    </Sheet>
  );
}
