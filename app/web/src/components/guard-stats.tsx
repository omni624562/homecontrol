import { lazy, Suspense, useCallback, useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { GuardRows } from "@/components/guard-rows";
import { AttackNotes } from "@/components/attack-notes";
import { More, WhatIs } from "@/components/sec-ui";
import { SecScore, type Score } from "@/components/sec-score";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const GuardMap = lazy(() => import("@/components/guard-map"));

// 家裡狀況 → 安全：最上面只有一張卡（分數＋一句話＋扣分），下面四個分頁，一頁回答一個問題：
// 待處理（事件）、外面的人（這個檔案畫的）、家裡的裝置、紀錄（每一筆紀錄 GuardRows＋證據）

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
const mins = (s: number) => (s >= 3600 ? `${Math.round(s / 3600)} 小時` : `${Math.max(1, Math.round(s / 60))} 分鐘`);

// 這次打開頁面記住看哪一頁；重新打開時，有待處理就先開「待處理」，沒有就開「外面的人」
const TAB_KEY = "sec-tab";
const OLD_TAB: Record<string, string> = { trap: "out", footprint: "home", evidence: "log" }; // 舊分頁併進來了
const readTab = () => { try { const t = sessionStorage.getItem(TAB_KEY); return t ? OLD_TAB[t] || t : null; } catch { return null; } };

export interface SecTab { key: string; label: string; node: ReactNode }

/** 安全頁。tabs 裡 key 為 "out" 的那一頁，內容是這裡畫的「外面的人」，它的 node 接在最下面（陷阱、慢慢偵察）。 */
export function GuardStatsView({ tabs }: { tabs: SecTab[] }) {
  const [days, setDays] = useState(30); // 家人要預設看 30 天
  const [tab, setTab] = useState<string | null>(readTab);
  const pickTab = (k: string) => { setTab(k); try { sessionStorage.setItem(TAB_KEY, k); } catch { /* 無痕模式 */ } };
  const jump = (k: string) => { pickTab(k); document.getElementById("sec-tabs")?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  const [sec, setSec] = useState<{ score: Score; todo: number } | null>(null);
  useEffect(() => {
    const get = () => api<{ score: Score; findings: { mark?: unknown }[] }>("GET", "/api/secwatch")
      .then((d) => setSec({ score: d.score, todo: d.findings.filter((f) => !f.mark).length })).catch(() => {});
    get();
    const t = setInterval(get, 30000);
    return () => clearInterval(t);
  }, []);
  const [s, setS] = useState<GuardStats | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<GuardStats>("GET", `/api/guard/stats?days=${days}`).then(setS).catch(() => {}), [days]);
  useEffect(() => {
    load();
    const t = setTimeout(load, 15000); // 背景在查來源：等一下再拿一次，才分得出單位
    return () => clearTimeout(t);
  }, [load]);
  if (!s || !sec) return <div className="h-40 animate-pulse rounded-xl bg-muted" />;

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
  const maybe = s.sources.filter((g) => g.tag === "maybe_mine");
  const decide = s.alerts.length + maybe.length + s.active.length; // 要家人決定的件數
  const row = (g: Source) => <SourceRow key={g.key} g={g} busy={busy} onLookup={lookup} onMine={mine} />;
  const want = tab ?? (sec.todo ? "events" : "out");
  const cur = tabs.some((t) => t.key === want) ? want : "out";

  return (
    <div className="space-y-4">
      <SecScore s={sec.score} verdict={s.verdict} bad={s.tone === "bad"} go={(k) => (k === "net" ? (location.hash = "#status/net") : jump(k))} />

      <div id="sec-tabs" className="flex scroll-mt-4 gap-1 overflow-x-auto" role="tablist" aria-label="安全頁分頁">
        {tabs.map((t) => (
          <button key={t.key} type="button" role="tab" aria-selected={cur === t.key} onClick={() => pickTab(t.key)}
            className={cn("flex shrink-0 items-center gap-1.5 rounded-full px-3 py-2 text-sm sm:px-4", cur === t.key ? "bg-primary font-bold text-primary-foreground" : "bg-muted text-muted-foreground hover:text-foreground")}>
            {t.label}
            {t.key === "events" && sec.todo > 0 && <span className={cn("rounded-full px-1.5 text-xs font-bold tabular-nums", cur === t.key ? "bg-primary-foreground/25" : "bg-red-600 text-white")}>{sec.todo}</span>}
          </button>
        ))}
      </div>

      {cur !== "out" ? <div className="space-y-6">{tabs.find((t) => t.key === cur)?.node}</div> : (
        <div className="space-y-6">
          {/* 家人選的 S1：平常只看一句結論，要你決定的才拿出來，其他都收進「看詳細」 */}
          <div className="flex items-start gap-3 rounded-xl border bg-card px-4 py-3.5 sm:px-5">
            <span className={cn("mt-1.5 size-3 shrink-0 rounded-full", s.tone === "bad" ? "bg-red-600" : decide ? "bg-amber-500" : "bg-emerald-600")} aria-hidden />
            <div className="min-w-0">
              <div className="font-semibold">{s.tone === "bad" ? "要注意，看下面" : decide ? `沒人闖進來，有 ${decide} 件要你決定` : "沒人闖進來"}</div>
              <div className="text-sm text-muted-foreground">{span}擋下 {s.blocked} 次{s.blocked ? "，都擋下了" : ""}・{s.strong ? `有人拿通行證試 ${s.strong} 次` : "沒有人拿通行證試"}・{s.active.length ? `封鎖中 ${s.active.length} 個 IP` : "沒有封鎖中的 IP"}</div>
            </div>
          </div>
          {decide > 0 && (
            <Box title="要你決定">
              {s.alerts.length > 0 && (
                <ul className="divide-y">
                  {s.alerts.map((x) => (
                    <li key={x.key} className="px-4 py-3 sm:px-5">
                      <div className={cn("font-semibold", x.tone === "bad" ? "text-red-700 dark:text-red-400" : "text-amber-800 dark:text-amber-300")}>{x.title}</div>
                      <div className="text-sm text-muted-foreground">{x.why}</div>
                    </li>
                  ))}
                </ul>
              )}
              {maybe.length > 0 && <ul className={cn("divide-y", s.alerts.length > 0 && "border-t")}>{maybe.map(row)}</ul>}
              {s.active.length > 0 && (
                <div className={cn("px-4 py-3 sm:px-5", (s.alerts.length > 0 || maybe.length > 0) && "border-t")}>
              {s.active.length > 0 && (
                <p className="text-sm text-muted-foreground">封鎖中：{s.active.map((b) => `${b.ip}${b.org ? `（${b.org}）` : ""} 還有 ${mins(b.left)}`).join("、")}。要解除到<button type="button" className="text-primary underline underline-offset-2" onClick={() => jump("log")}>「紀錄」分頁</button>。</p>
              )}
                </div>
              )}
            </Box>
          )}
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-2 rounded-xl border bg-card px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
              <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
              <span>看詳細</span>
              <span className="min-w-0 truncate font-normal text-muted-foreground">數字、地圖、什麼時候來的、在找什麼、誰在敲門（{others.length} 個）、攻擊者筆記、陷阱</span>
            </summary>
            <div className="mt-4 space-y-6">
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
                <Tile label="有人拿通行證試" value={s.strong} tone={s.strong ? "bad" : "good"} sub={s.strong ? "到「紀錄」看是哪一台" : "已核准的裝置都沒驗證失敗"} />
                <Tile label="家人登入" value={s.login} sub={`${s.logins.length} 台裝置`} />
                <Tile label="擋下" value={s.blocked} tone={s.blocked ? "warn" : undefined} sub={s.blocked ? `${s.orgs} 個來源、${s.ips} 個 IP` : "沒有人來試"} />
                <Tile label="封鎖中" value={s.active.length} tone={s.active.length ? "bad" : undefined} sub={`${span}封過 ${s.bans} 次`} />
              </div>
              {/* 左：地圖＋地點排行；右：什麼時候來的、他們在找什麼、家人從外面登入（家人選的 D 版） */}
              <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[3fr_2fr] [&>*]:min-w-0">
              <section>
                <div className="mb-1.5 flex min-h-6 items-baseline gap-x-2 px-1 text-[13px] font-semibold text-muted-foreground"><h3>大概從哪裡來</h3></div>
                <Suspense fallback={<div className="h-48 animate-pulse rounded-xl bg-muted" />}><GuardMap days={days} onEvidence={tabs.some((t) => t.key === "log") ? (ip) => { try { sessionStorage.setItem("evidence-ip", ip); } catch { /* 無痕模式 */ } jump("log"); } : undefined} /></Suspense>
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
                  <p>從外面（不是家裡、不是 VPN）連進來的都記在這裡。統計留一年，每一筆也都存成證據（在「紀錄」分頁可以查）。</p>
                  {(Object.keys(TAG) as Tag[]).filter((t) => TAG[t][2]).map((t) => <p key={t}><b>{TAG[t][0]}</b>：{TAG[t][2]}</p>)}
                  <p><b>自動掃描</b>：不認識的單位，程式在網路上到處試。</p>
                </WhatIs>
              </Box>

              <AttackNotes />
              {tabs.find((t) => t.key === "out")?.node}
            </div>
          </details>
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

/** 「紀錄」分頁最上面：外面連進來的每一筆、封鎖中（可以解除）、Claude 判讀 */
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
