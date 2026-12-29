import { lazy, Suspense, useCallback, useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { GuardRows } from "@/components/guard-rows";
import { LoadFail, More, WhatIs } from "@/components/sec-ui";
import { SecScore, type Score } from "@/components/sec-score";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";
import { Ip } from "@/sec/entity";

const GuardMap = lazy(() => import("@/components/guard-map"));

// 資安中心：敲家裡 App 的人（GuardAsk／GuardBans 在「事件」、GuardScore 在「總覽」、OutsideView 在「攻擊情報」、OutsideLog 在「證據保險箱」）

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
  maybe_mine: ["可能是家人", "bg-amber-200 text-amber-900 dark:bg-amber-500/25 dark:text-amber-100", "只在走家裡的登入流程：通常是家人手機的登入過期，或換了瀏覽器"],
  mine: ["家人", "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200", "你說過這是家人，不算進擋下的次數"],
};
const CAT_SHORT: Record<string, string> = { file: "偷讀系統檔案", device: "路由器、VPN 漏洞", ai: "AI 工具連接口", web: "網站程式、設定檔", auth: "家裡的登入流程", look: "隨便看看" };
const mins = (s: number) => (s >= 3600 ? `${Math.round(s / 3600)} 小時` : `${Math.max(1, Math.round(s / 60))} 分鐘`);

interface Daily { at?: number | null; unusual?: boolean | null; text?: string | null }

/** 敲家裡 App 的人（後端 plughub/guard.py）。背景會去查來源的單位，15 秒後再拿一次才分得出來。 */
export function useGuard(days: number) {
  const [s, setS] = useState<GuardStats | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<GuardStats>("GET", `/api/guard/stats?days=${days}`).then((v) => { setS(v); setErr(""); }).catch((e) => setErr((e as Error).message || "讀不到")), [days]);
  useEffect(() => {
    load();
    const t = setTimeout(load, 15000);
    return () => clearTimeout(t);
  }, [load]);
  const mine = async (ip: string, on: boolean) => {
    setBusy(true);
    try {
      setS(await api<GuardStats>("POST", "/api/guard/mine", { ip, on, days }));
      // 只是改標籤（不算進擋下的次數），不會因此放行；按錯可以馬上改回來
      toast.success(on ? "好，這個來源算家人" : "好，不再當成家人", { description: on ? "只是記成家人，不會因此放行。" : undefined, action: { label: "復原", onClick: () => { void mine(ip, !on); } } });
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
  const unban = async (ip: string) => {
    setBusy(true);
    try {
      await api("DELETE", `/api/guard/bans/${encodeURIComponent(ip)}`);
      await load();
      toast.success("解除了");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return { s, err, load, busy, mine, lookup, unban };
}
export type Guard = ReturnType<typeof useGuard>;
/** 有幾件在等家人回答（可能是家人的來源、有人拿通行證在試）：總覽和事件頁最上面那句話要算進去。 */
export const decideCount = (s: GuardStats | null) => (s ? s.alerts.length + s.sources.filter((g) => g.tag === "maybe_mine").length : 0);
const Wait = <div className="h-40 animate-pulse rounded-xl bg-muted" />;

/** 封鎖中的來源有幾個（事件頁「看一下」那一塊要算進去）。 */
export const banCount = (s: GuardStats | null) => (s ? s.active.length : 0);

/** 「要處理」裡的幾列：有人拿通行證在試、可能是家人的來源。只有你能回答，所以放在要處理。沒有就不畫。 */
export function GuardAsk({ g }: { g: Guard }) {
  const { s, busy, mine } = g;
  if (!s) return null;
  return (
    <>
      {s.alerts.map((x) => (
        <li key={x.key} className="px-4 py-3 sm:px-5">
          <div className={cn("font-semibold", x.tone === "bad" ? "text-red-700 dark:text-red-400" : "text-amber-800 dark:text-amber-300")}>{x.title}</div>
          <div className="text-sm text-muted-foreground">{x.why}</div>
        </li>
      ))}
      {s.sources.filter((x) => x.tag === "maybe_mine").map((x) => <AskRow key={x.key} g={x} busy={busy} onMine={mine} />)}
    </>
  );
}

/** 「看一下」裡的幾列：家庭中控暫時封鎖的來源。已經擋下了，是家人的話才要解除。 */
export function GuardBans({ g }: { g: Guard }) {
  const { s, busy, unban } = g;
  if (!s) return null;
  return (
    <>
      {s.active.map((b) => (
        <li key={b.ip} className="flex items-center gap-3 px-4 py-3 text-sm sm:px-5">
          <span className="min-w-0 flex-1"><span className="block">試太多次，家庭中控暫時封鎖了 <Ip ip={b.ip} /></span><span className="block text-muted-foreground">{b.org ? `${b.org}・` : ""}還有 {mins(b.left)}自動解除。是家人的話可以先解除。</span></span>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => unban(b.ip)}>解除</Button>
        </li>
      ))}
    </>
  );
}

/** 安全分數、一句話結論、今天的總結（Claude 每天看一次）。 */
export function GuardScore({ g }: { g: Guard }) {
  const { s } = g;
  const { d: sec, err, retry } = useLoad<{ score: Score; daily?: Daily }>("/api/secwatch");
  if ((!s && g.err) || (!sec && err)) return <LoadFail retry={() => { void g.load(); retry(); }} />;
  if (!s || !sec) return Wait;
  return (
    <div className="space-y-3">
      <SecScore s={sec.score} verdict={s.verdict} bad={s.tone === "bad"} go={(k) => { location.hash = k === "net" ? "#net" : k === "home" ? "#inside" : "#story"; }} />
      {sec.daily?.text && (
        <p className="rounded-xl border bg-card px-4 py-3 text-sm leading-relaxed text-muted-foreground sm:px-5">
          <span className="block max-w-3xl"><span className={cn("mr-1.5 font-semibold", sec.daily.unusual ? "text-red-700 dark:text-red-400" : "text-foreground")}>{sec.daily.unusual ? "今天不尋常" : "今天的總結"}：</span>{sec.daily.text}</span>
        </p>
      )}
    </div>
  );
}

/** 敲家裡 App 的人：從哪裡來、什麼時候、在找什麼、是誰。 */
export function OutsideView() {
  const [days, setDays] = useState(30); // 家人要預設看 30 天
  const { s, busy, mine, lookup } = useGuard(days);
  if (!s) return Wait;
  const span = days === 1 ? "今天" : `${days} 天`;
  // 被試最多的網址：每個網址有幾個來源（單位）試過，可能是自己人的不算
  const topPaths = (() => {
    const m = new Map<string, number>();
    for (const g of s.sources) if (g.tag !== "maybe_mine") for (const p of new Set(g.paths.map((x) => (x.length > 1 ? x.replace(/\/+$/, "") : x)))) m.set(p, (m.get(p) || 0) + 1); // 結尾多一個 / 算同一個
    return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 5);
  })();
  const catMax = Math.max(1, ...s.cats.map((c) => c.n));
  const bars = s.hours ? s.hours.login.map((l, i) => ({ l, b: s.hours!.blocked[i], label: String(i) })) : (s.series || []).map((x) => ({ l: x.login, b: x.blocked, label: x.day.slice(5).replace("-", "/") }));
  const barMax = Math.max(1, ...bars.map((x) => x.l + x.b));

  const research = s.sources.filter((g) => g.tag === "research");
  const rank: Record<Tag, number> = { maybe_mine: 0, scan: 1, cloud: 2, mine: 3, research: 4 };
  const others = s.sources.filter((g) => g.tag !== "research").sort((a, b) => rank[a.tag] - rank[b.tag] || b.n - a.n);
  const row = (g: Source) => <SourceRow key={g.key} g={g} busy={busy} onLookup={lookup} onMine={mine} />;


  return (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="px-1 text-[13px] font-semibold text-muted-foreground">期間</h3>
                <div className="flex gap-1 rounded-full bg-muted p-1" role="group" aria-label="期間">
                  {[1, 7, 30].map((d) => (
                    <button key={d} type="button" aria-pressed={days === d} onClick={() => setDays(d)}
                      className={cn("rounded-full px-3.5 py-1.5 text-sm", days === d ? "bg-background font-bold shadow-xs" : "text-muted-foreground hover:text-foreground")}>
                      {d === 1 ? "今天" : `${d} 天`}
                    </button>
                  ))}
                </div>
              </div>
              <div className="-mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Tile label="有人拿通行證試" value={s.strong} tone={s.strong ? "bad" : "good"} sub={s.strong ? "到「證據保險箱」看是哪一台" : "已核准的裝置都沒驗證失敗"} />
                <Tile label="家人登入" value={s.login} sub={`${s.logins.length} 台裝置`} />
                <Tile label="擋下" value={s.blocked} tone={s.blocked ? "warn" : undefined} sub={s.blocked ? `${s.orgs} 個來源、${s.ips} 個 IP` : "沒有人來試"} />
                <Tile label="封鎖中" value={s.active.length} tone={s.active.length ? "bad" : undefined} sub={`${span}封過 ${s.bans} 次`} />
              </div>
              {/* 左：地圖＋地點排行；右：什麼時候來的、他們在找什麼、家人從外面登入（家人選的 D 版） */}
              <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[3fr_2fr] [&>*]:min-w-0">
              <section>
                <div className="mb-1.5 flex min-h-6 items-baseline gap-x-2 px-1 text-[13px] font-semibold text-muted-foreground"><h3>大概從哪裡來</h3></div>
                <Suspense fallback={<div className="h-48 animate-pulse rounded-xl bg-muted" />}><GuardMap days={days} onEvidence={(ip) => { try { sessionStorage.setItem("evidence-ip", ip); } catch { /* 無痕模式 */ } location.hash = "#vault"; }} /></Suspense>
              </section>
              <div className="min-w-0 space-y-6">
                <Box title="什麼時候來的" note={s.hours ? "今天，每格 1 小時" : `最近 ${days} 天，每格 1 天`} pad
                  end={<span className="flex gap-3 text-xs font-normal">
                    <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-blue-600" />家人登入</span>
                    <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-amber-600" />擋下</span>
                  </span>}>
                  <div className="flex h-28 items-end gap-[3px]" role="img" aria-label={`${s.hours ? "今天每小時" : "每天"}的家人登入和擋下次數`}>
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
                <Box title="被試最多的網址" note={`${span}・幾個來源試過`}>
                  {topPaths.length ? (
                    <ol className="divide-y">
                      {topPaths.map(([path, n]) => (
                        <li key={path} className="flex items-baseline gap-3 px-4 py-2 text-sm sm:px-5">
                          <span className="min-w-0 flex-1">
                            <span className="block truncate font-mono text-[13px]" title={path}>{path}</span>
                            <span className="block text-xs text-muted-foreground">{pathHint(path)}</span>
                          </span>
                          <span className="shrink-0 tabular-nums"><b>{n}</b> 個</span>
                        </li>
                      ))}
                    </ol>
                  ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">{span}沒有人來試。</p>}
                </Box>
              </div>
              </div>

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
                  <p>從外面（不是家裡、不是 VPN）連進來的都記在這裡。統計留一年，每一筆也都存成證據（在「證據保險箱」可以查）。</p>
                  {(Object.keys(TAG) as Tag[]).filter((t) => TAG[t][2]).map((t) => <p key={t}><b>{TAG[t][0]}</b>：{TAG[t][2]}</p>)}
                  <p><b>自動掃描</b>：不認識的單位，程式在網路上到處試。</p>
                </WhatIs>
              </Box>

            </div>
  );
}

/** 「要處理」裡的一題：先講問題，再講按了會怎樣；不是家人就不用按。 */
function AskRow({ g, busy, onMine }: { g: Source; busy: boolean; onMine: (ip: string, on: boolean) => void }) {
  const single = g.ips.length === 1 ? g.ips[0] : null;
  return (
    <li className="space-y-1.5 bg-amber-50 px-4 py-3 sm:px-5 dark:bg-amber-500/5">
      <div className="font-semibold">有人從外面試著登入 {g.n} 次，沒有成功。是家人嗎？</div>
      <div className="text-sm text-muted-foreground">{g.org ? `${g.org}・` : ""}{single ? <Ip ip={single} /> : `${g.ips.length} 個 IP`}{g.banned > 0 && `・封鎖過 ${g.banned} 次`}</div>
      <div className="text-sm text-amber-900 dark:text-amber-200">通常是家人手機的登入過期，或換了瀏覽器。不是家人就不用按：試太多次會自動封鎖。</div>
      {single && <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={() => onMine(single, true)}>是家人</Button>}
    </li>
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
          {g.org && single ? <><Ip ip={single} />・</> : g.ips.length > 1 ? `${g.ips.length} 個 IP・` : ""}在找：{finds || "—"}
        </div>
        {(g.paths.length > 0 || g.abuse) && (
          <div className="break-all text-xs text-muted-foreground">
            {g.paths.length > 0 && <>試了：{g.paths.join("、")}</>}
            {g.abuse && g.tag !== "maybe_mine" && g.tag !== "mine" && <>{g.paths.length > 0 && "・"}<a className="underline underline-offset-2" href={`mailto:${g.abuse}`}>寫信檢舉</a></>}
          </div>
        )}
        {g.tag === "maybe_mine" && <div className="mt-1 text-sm text-amber-900 dark:text-amber-200">{TAG.maybe_mine[2]}</div>}
        {!g.org && single && g.tag !== "mine" && <Button size="sm" variant="outline" className="mt-2 bg-background" disabled={busy} onClick={() => onLookup(single)}>查來源</Button>}
        {single && g.tag === "maybe_mine" && <Button size="sm" variant="outline" className="mt-2 bg-background" disabled={busy} onClick={() => onMine(single, true)}>是家人</Button>}
        {single && g.tag === "mine" && <Button size="sm" variant="outline" className="mt-2 bg-background" disabled={busy} onClick={() => onMine(single, false)}>不是家人</Button>}
      </div>
      <div className="w-20 shrink-0 text-right">
        <div className="font-semibold tabular-nums">{g.n.toLocaleString()} 次</div>
        <div className={cn("text-xs", g.banned ? "text-red-700 dark:text-red-300" : "text-muted-foreground")}>{g.banned ? `封鎖過 ${g.banned} 次` : "沒到要封鎖"}</div>
      </div>
    </li>
  );
}

/** 證據保險箱：外面連進來的每一筆、封鎖中（可以解除）、Claude 判讀 */
export function OutsideLog() {
  return <div className="overflow-hidden rounded-xl border bg-card"><GuardRows /></div>; // GuardRows 自己有標題列
}

// 跟其他頁同一個樣子：標題是卡片外一行小字
// 常見網址的白話說明：照順序比對，第一個對到的就用
const PATH_HINTS: [RegExp, string][] = [
  [/^\/?$/, "看首頁，確認這裡有沒有網站"],
  [/favicon\.ico/i, "拿網站的小圖示，確認有沒有網站、是哪一種"],
  [/robots\.txt/i, "看網站給搜尋引擎的規則"],
  [/security\.txt/i, "找公開的資安聯絡方式（研究單位常做）"],
  [/\.env|config\.(json|ya?ml|php)|\.aws|credentials/i, "想偷設定檔裡的密碼、金鑰"],
  [/\.git|\.svn/i, "想下載網站的原始碼"],
  [/mcp|\/sse\b/i, "找 AI 工具（MCP）的連接口"],
  [/\/v1\/(models|chat)|openai|ollama|\/api\/(tags|generate)/i, "找沒上鎖的 AI 模型服務"],
  [/api\/auth|passkey|login|signin/i, "試家裡的登入流程"],
  [/wp-|wordpress|xmlrpc/i, "找 WordPress 網站的漏洞"],
  [/php/i, "找 PHP 網站程式的漏洞"],
  [/cgi-bin|boaform|hnap|gponform|goform|\/sdk|webui|remote\/login|vpn|global-protect|dana-na/i, "找路由器、VPN 設備的漏洞"],
  [/etc\/passwd|win\.ini|\.\.\//i, "想偷讀主機上的系統檔案"],
  [/actuator|server-status|console|manager\/html|solr|jenkins/i, "找伺服器的管理頁面"],
];
const pathHint = (p: string) => PATH_HINTS.find(([r]) => r.test(p))?.[1] || "不常見的網址，多半是程式在亂試";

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
