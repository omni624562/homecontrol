import { lazy, Suspense, useCallback, useEffect, useState, type ReactNode } from "react";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { GuardRows } from "@/components/guard-rows";
import { More, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const GuardMap = lazy(() => import("@/components/guard-map"));

// 設定 → 安全 → 外面的連線：先一句話結論，再看誰在敲門（依單位）、在找什麼、家人登入、什麼時候來的
// 每一筆紀錄、封鎖中、Claude 判讀收在最下面（GuardRows）

type Tag = "research" | "cloud" | "scan" | "maybe_mine" | "mine";
interface Source { key: string; org?: string; country?: string; abuse?: string; tag: Tag; n: number; ips: string[]; c: Record<string, number>; paths: string[]; banned: number }
export interface GuardStats {
  days: number; verdict: string; tone: "ok" | "bad"; strong: number; login: number; blocked: number; bans: number; ips: number; orgs: number;
  logins: { name: string; n: number; last: number }[]; sources: Source[]; cats: { key: string; text: string; n: number }[];
  hours: { login: number[]; blocked: number[] } | null; series: { day: string; login: number; blocked: number }[] | null;
  active: { ip: string; left: number; org?: string }[]; alerts: { key: string; tone: "bad" | "warn"; title: string; why: string }[];
}

const TAG: Record<Tag, [string, string, string]> = {
  research: ["研究掃描", "bg-blue-100 text-blue-800 dark:bg-blue-500/15 dark:text-blue-200", "公開的資安組織，會把有漏洞的主機通報給業者，不用緊張"],
  scan: ["自動掃描", "bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-200", ""],
  cloud: ["雲端主機", "bg-muted text-foreground/80", "租來的雲端機器，多半是程式在亂掃"],
  maybe_mine: ["可能是自己人", "bg-amber-200 text-amber-900 dark:bg-amber-500/25 dark:text-amber-100", "只在走家裡的登入流程：通常是家人手機的登入過期，或換了瀏覽器"],
  mine: ["家人", "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200", "你說過這是家人，不算進擋下的次數"],
};
const CAT_SHORT: Record<string, string> = { file: "偷讀系統檔案", device: "路由器、VPN 漏洞", ai: "AI 工具連接口", web: "網站程式、設定檔", auth: "家裡的登入流程", look: "隨便看看" };
const hhmm = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const mins = (s: number) => (s >= 3600 ? `${Math.round(s / 3600)} 小時` : `${Math.max(1, Math.round(s / 60))} 分鐘`);

const TAB_KEY = "sec-tab";
const readTab = () => { try { return localStorage.getItem(TAB_KEY) || "out"; } catch { return "out"; } };

/** 安全頁：最上面一句話結論和 4 個數字，下面分頁（外面、再加上呼叫的人給的分頁）。 */
export function GuardStatsView({ tabs, head }: { tabs?: { key: string; label: string; node: ReactNode }[]; head?: (go: (tab: string) => void) => ReactNode }) {
  const [days, setDays] = useState(7);  // 跟家裡狀況總覽一樣看 7 天
  const [tab, setTab] = useState(readTab);
  const pickTab = (k: string) => { setTab(k); try { localStorage.setItem(TAB_KEY, k); } catch { /* 無痕模式 */ } };
  const [s, setS] = useState<GuardStats | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<GuardStats>("GET", `/api/guard/stats?days=${days}`).then(setS).catch(() => {}), [days]);
  useEffect(() => {
    load();
    const t = setTimeout(load, 15000); // 背景在查來源：等一下再拿一次，才分得出單位
    return () => clearTimeout(t);
  }, [load]);
  if (!s) return <div className="h-40 animate-pulse rounded-xl bg-muted" />;

  const mine = async (ip: string, on: boolean) => {
    setBusy(true);
    try {
      setS(await api<GuardStats>("POST", "/api/guard/mine", { ip, on, days }));
      toast.success(on ? "好，這個來源算家人" : "好，不再當成家人");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const lookup = async (ip: string) => {
    setBusy(true);
    try {
      await api("POST", `/api/guard/lookup/${encodeURIComponent(ip)}`);
      await load();
    } catch (e) {
      toast.error("查不到", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const span = days === 1 ? "今天" : `${days} 天`;
  const catMax = Math.max(1, ...s.cats.map((c) => c.n));
  const bars = s.hours ? s.hours.login.map((l, i) => ({ l, b: s.hours!.blocked[i], label: String(i) })) : (s.series || []).map((x) => ({ l: x.login, b: x.blocked, label: x.day.slice(5).replace("-", "/") }));
  const barMax = Math.max(1, ...bars.map((x) => x.l + x.b));

  const research = s.sources.filter((g) => g.tag === "research");
  const rank: Record<Tag, number> = { maybe_mine: 0, scan: 1, cloud: 2, mine: 3, research: 4 };
  const others = s.sources.filter((g) => g.tag !== "research").sort((a, b) => rank[a.tag] - rank[b.tag] || b.n - a.n);
  const row = (g: Source) => <SourceRow key={g.key} g={g} busy={busy} onLookup={lookup} onMine={mine} />;
  const tabList: { key: string; label: string; node: ReactNode }[] = [{ key: "out", label: "外面", node: null }, ...(tabs || [])];
  const cur = tabList.some((t) => t.key === tab) ? tab : "out";

  return (
    <div className="space-y-4">
      {head?.((k) => { pickTab(k); document.getElementById("sec-tabs")?.scrollIntoView({ behavior: "smooth", block: "start" }); })}
      <div className={cn("flex items-start gap-3 rounded-xl border p-4 sm:p-5",
        s.tone === "bad" ? "border-red-300 bg-red-50 text-red-900 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-100" : "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-100")}>
        {s.tone === "bad" ? <ShieldAlert className="mt-0.5 size-6 shrink-0" /> : <ShieldCheck className="mt-0.5 size-6 shrink-0" />}
        <p className="leading-relaxed sm:text-[15px]">{s.verdict}</p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="有人拿通行證試" value={s.strong} tone={s.strong ? "bad" : "good"} sub={s.strong ? "看下面的紀錄是哪一台" : "已核准的裝置都沒驗證失敗"} />
        <Tile label="家人登入" value={s.login} sub={`${s.logins.length} 台裝置`} />
        <Tile label="擋下" value={s.blocked} tone={s.blocked ? "warn" : undefined} sub={s.blocked ? `${s.orgs} 個來源、${s.ips} 個 IP` : "沒有人來試"} />
        <Tile label="封鎖中" value={s.active.length} tone={s.active.length ? "bad" : undefined} sub={`${span}封過 ${s.bans} 次`} />
      </div>

      <div id="sec-tabs" className="flex scroll-mt-4 flex-wrap items-center gap-x-3 gap-y-2">
        {tabList.length > 1 && (
          <div className="flex gap-1 overflow-x-auto" role="tablist" aria-label="安全頁分頁">
            {tabList.map((t) => (
              <button key={t.key} type="button" role="tab" aria-selected={cur === t.key} onClick={() => pickTab(t.key)}
                className={cn("shrink-0 rounded-full px-4 py-2 text-sm", cur === t.key ? "bg-primary font-bold text-primary-foreground" : "bg-muted text-muted-foreground hover:text-foreground")}>
                {t.label}
              </button>
            ))}
          </div>
        )}
        {cur === "out" && <div className="ml-auto">
        <div className="flex gap-1 rounded-full bg-muted p-1" role="group" aria-label="期間">
            {[1, 7, 30].map((d) => (
              <button key={d} type="button" aria-pressed={days === d} onClick={() => setDays(d)}
                className={cn("rounded-full px-3.5 py-1.5 text-sm", days === d ? "bg-background font-bold shadow-xs" : "text-muted-foreground hover:text-foreground")}>
                {d === 1 ? "今天" : `${d} 天`}
              </button>
            ))}
          </div>
        </div>}
      </div>

      {cur !== "out" ? <div className="space-y-6">{tabList.find((t) => t.key === cur)?.node}</div> : (
        <div className="space-y-6">
          <section>
            <div className="mb-1.5 flex min-h-6 items-baseline gap-x-2 px-1 text-[13px] font-semibold text-muted-foreground"><h3>大概從哪裡來</h3></div>
            <Suspense fallback={<div className="h-48 animate-pulse rounded-xl bg-muted" />}><GuardMap wide days={days} onEvidence={tabList.some((t) => t.key === "evidence") ? (ip) => { try { sessionStorage.setItem("evidence-ip", ip); } catch { /* 無痕模式 */ } pickTab("evidence"); } : undefined} /></Suspense>
          </section>
          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[3fr_2fr] [&>*]:min-w-0">
          <Box title="誰在敲門" note={`${span}・同一個單位的 IP 合在一起`}>
            {others.length ? <More items={others} render={row} /> : <p className="px-4 py-6 text-sm text-muted-foreground sm:px-5">{span}沒有人來試。</p>}
            {research.length > 0 && (
              <details className="border-t">
                <summary className="cursor-pointer px-4 py-3 text-sm text-muted-foreground hover:bg-muted/60 sm:px-5">
                  另外 {research.length} 個是公開的資安研究掃描（{research.slice(0, 2).map((g) => g.org || g.ips[0]).join("、")}{research.length > 2 ? "…" : ""}），不用理
                </summary>
                <ul className="divide-y border-t">{research.map(row)}</ul>
              </details>
            )}
            <WhatIs>
              <p>從外面（不是家裡、不是 VPN）連進來的都記在這裡。統計留一年，每一筆也都存成證據（在「證據」分頁可以查）。</p>
              {(Object.keys(TAG) as Tag[]).filter((t) => TAG[t][2]).map((t) => <p key={t}><b>{TAG[t][0]}</b>：{TAG[t][2]}</p>)}
              <p><b>自動掃描</b>：不認識的單位，程式在網路上到處試。</p>
            </WhatIs>
          </Box>

          <div className="min-w-0 space-y-6">

            <Box title="他們在找什麼" pad>
              {s.cats.length ? s.cats.map((c) => (
                <div key={c.key} className="space-y-1">
                  <div className="flex justify-between text-sm"><span>{c.text}</span><b className="tabular-nums">{c.n}</b></div>
                  <div className="h-2.5 rounded-full bg-muted"><div className={cn("h-2.5 rounded-full", c.key === "auth" ? "bg-blue-600" : c.key === "look" ? "bg-slate-400" : "bg-amber-600")} style={{ width: `${(c.n / catMax) * 100}%` }} /></div>
                </div>
              )) : <p className="text-sm text-muted-foreground">沒有。</p>}
              {s.cats.length > 0 && (
                <p className="text-xs leading-relaxed text-muted-foreground">
                  {s.cats.some((c) => c.key === "auth") ? "只有「家裡的登入流程」是衝著這個系統來的，其他都是對全世界亂掃。" : "都是對全世界亂掃，沒有衝著這個系統來的。"}
                </p>
              )}
            </Box>
            <Box title="家人從外面登入" pad>
              {s.logins.length ? s.logins.map((x) => (
                <div key={x.name} className="flex justify-between gap-3 text-sm"><span className="min-w-0 truncate">{x.name}</span><span className="shrink-0 tabular-nums"><b>{x.n}</b> 次・最後 {hhmm(x.last)}</span></div>
              )) : <p className="text-sm text-muted-foreground">{span}沒有。</p>}
            </Box>
          </div>
          </div>

          <Box title="什麼時候來的" note={s.hours ? "今天，每格 1 小時" : `最近 ${days} 天，每格 1 天`} pad
            end={<span className="flex gap-3 text-xs font-normal">
              <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-blue-600" />家人登入</span>
              <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-amber-600" />擋下</span>
            </span>}>
            <div className="flex h-20 items-end gap-[3px]" role="img" aria-label={`${s.hours ? "今天每小時" : "每天"}的家人登入和擋下次數`}>
              {bars.map((x, i) => (
                <div key={i} className="flex h-full min-w-0 flex-1 flex-col justify-end" title={`${x.label}${s.hours ? " 時" : ""}：家人登入 ${x.l}、擋下 ${x.b}`}>
                  {x.b > 0 && <div className="rounded-t-[3px] bg-amber-600" style={{ height: `${(x.b / barMax) * 100}%` }} />}
                  {x.l > 0 && <div className={cn("bg-blue-600", !x.b && "rounded-t-[3px]")} style={{ height: `${(x.l / barMax) * 100}%` }} />}
                  {!x.l && !x.b && <div className="h-1 rounded-sm bg-muted" />}
                </div>
              ))}
            </div>
            <div className="flex justify-between text-xs text-muted-foreground">
              <span>{bars[0]?.label}{s.hours && " 時"}</span><span>{bars[Math.floor(bars.length / 2)]?.label}{s.hours && " 時"}</span><span>{bars[bars.length - 1]?.label}{s.hours && " 時"}</span>
            </div>
          </Box>

          {s.active.length > 0 && (
            <p className="text-sm text-muted-foreground">封鎖中：{s.active.map((b) => `${b.ip}${b.org ? `（${b.org}）` : ""} 還有 ${mins(b.left)}`).join("、")}。要解除到下面的紀錄。</p>
          )}
          <Box title="每一筆紀錄、封鎖中、Claude 判讀"><GuardRows /></Box>
        </div>
      )}
    </div>
  );
}

function SourceRow({ g, busy, onLookup, onMine }: { g: Source; busy: boolean; onLookup: (ip: string) => void; onMine: (ip: string, on: boolean) => void }) {
  const [label, cls] = TAG[g.tag];
  const finds = Object.entries(g.c).sort((a, b) => b[1] - a[1]).map(([k]) => CAT_SHORT[k] || k).join("、");
  const single = g.ips.length === 1 ? g.ips[0] : null;
  return (
    <li className={cn("flex items-start gap-3 px-4 py-3 sm:px-5", g.tag === "maybe_mine" && "bg-amber-50 dark:bg-amber-500/5")}>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-semibold break-all">{g.org || single || "沒登記單位"}</span>
          <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold", cls)}>{label}</span>
        </div>
        <div className="text-sm text-muted-foreground">
          {g.org && single ? `${single}・` : g.ips.length > 1 ? `${g.ips.length} 個 IP・` : ""}在找：{finds || "—"}
        </div>
        {(g.paths.length > 0 || g.abuse) && (
          <div className="truncate text-xs text-muted-foreground" title={g.paths.join("、")}>
            {g.paths.length > 0 && <>試了：{g.paths.join("、")}</>}
            {g.abuse && <>{g.paths.length > 0 && "・"}<a className="underline underline-offset-2" href={`mailto:${g.abuse}`}>檢舉</a></>}
          </div>
        )}
        {g.tag === "maybe_mine" && <div className="mt-1 text-sm text-amber-900 dark:text-amber-200">{TAG.maybe_mine[2]}</div>}
        {!g.org && single && g.tag !== "mine" && <Button size="sm" variant="outline" className="mt-2 bg-background" disabled={busy} onClick={() => onLookup(single)}>查來源</Button>}
        {single && g.tag === "maybe_mine" && <Button size="sm" variant="outline" className="mt-2 bg-background" disabled={busy} onClick={() => onMine(single, true)}>是家人</Button>}
        {single && g.tag === "mine" && <Button size="sm" variant="outline" className="mt-2 bg-background" disabled={busy} onClick={() => onMine(single, false)}>不是家人</Button>}
      </div>
      <div className="w-14 shrink-0 text-right">
        <div className="text-xl font-extrabold tabular-nums">{g.n}</div>
        <div className={cn("text-xs", g.banned ? "text-red-700 dark:text-red-300" : "text-muted-foreground")}>{g.banned ? `封鎖 ${g.banned}` : "沒封"}</div>
      </div>
    </li>
  );
}

// 跟其他頁同一個樣子：標題是卡片外一行小字
function Box({ title, note, end, pad, children }: { title: string; note?: string; end?: ReactNode; pad?: boolean; children: ReactNode }) {
  return (
    <section>
      <div className="mb-1.5 flex min-h-6 flex-wrap items-baseline gap-x-2 px-1 text-[13px] font-semibold text-muted-foreground">
        <h3>{title}</h3>{note && <span className="font-normal">{note}</span>}{end && <span className="ml-auto">{end}</span>}
      </div>
      <div className={cn("overflow-hidden rounded-xl border bg-card", pad && "space-y-2 px-4 py-3.5 sm:px-5")}>{children}</div>
    </section>
  );
}

function Tile({ label, value, sub, tone }: { label: string; value: number; sub: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <div className="rounded-xl border bg-card px-4 py-3.5">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className={cn("text-3xl font-extrabold tabular-nums", tone === "good" && "text-emerald-700 dark:text-emerald-400", tone === "warn" && "text-amber-700 dark:text-amber-400", tone === "bad" && "text-red-700 dark:text-red-400")}>{value}</div>
      <div className="text-xs text-muted-foreground">{sub}</div>
    </div>
  );
}
