import { lazy, Suspense, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { LoadFail, More, Stale, Wait, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";
import { AttackFail, AttackSteps, useAnalysis } from "@/sec/attack";
import { Fold } from "@/sec/card";
import { Ip, NeedChip } from "@/sec/entity";

// 安全頁 →「攻擊情報」：路由器的敲門紀錄＋誘餌（假的 SSH／Telnet／網頁），每週 Claude 寫一份報告（後端 plughub/intel.py）
const GuardMap = lazy(() => import("@/components/guard-map"));
type Pair = [string, number];
interface Report { t: number; headline: string; points: string[]; advice: string; twcert: string; ips: number; logins: number }
interface Stats {
  ips: number; knock_ips: number; decoy_ips: number; logins: number; exploit_ips: number;
  countries: Pair[]; orgs: Pair[]; ports: { port: string; ips: number; pkts: number }[]; services: Record<string, number>;
  users: Pair[]; passwords: Pair[]; pairs: Pair[]; paths: Pair[]; new_paths: string[];
  who: Who[]; shells: number; shell_ips: number; commands: Pair[]; urls: Pair[]; mcp: Pair[]; mcp_ips: number; relays: Pair[]; tools: Pair[]; uas: Pair[];
  clusters: { fp: string; ips: number }[]; taiwan: string[];
  top: { ip: string; who?: Who["type"] | null; n: number; country: string | null; org: string | null; tags: string[] }[];
}
interface Who { type: "batch" | "person" | "agent" | "hybrid" | "unknown"; label: string; ips: number; top: { ip: string; sure: "high" | "mid" | "low"; why: string[]; n: number; country: string | null; org: string | null }[] }
interface Item { key: string; what: string; svc: string; n: number; ips: number; path?: string; ver?: string; user?: string; pass?: string; body?: string; meaning: string; severity: "info" | "watch" | "home" }
interface Analysis { t: number; summary: string; notify: boolean; notify_text: string; items: Item[] }
interface Intel {
  knock_at: number | null; decoy_rows: number; knock_rows: number; decoy_live: boolean; reports: Report[];
  reported_7d: number; analyses: Analysis[]; ai_at: number | null; reported_today: number; error: string | null; abuse_on: boolean; days: number; stats: Stats;
}

const when = (t?: number | null) => {
  if (!t) return "還沒有";
  const d = new Date(t * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
const SVC: Record<string, string> = { ssh: "SSH", telnet: "Telnet", http: "網頁", mcp: "AI 工具" };
// 攻擊者像哪一種：[名稱, 一句話特徵, 顏色]
const WHO: Record<Who["type"], [string, string, string]> = {
  batch: ["批次", "固定清單，又快又規律，不看回應", "bg-slate-500"],
  person: ["人", "間隔不規律、會停下來、會打錯字", "bg-blue-600"],
  agent: ["AI agent", "看回應再決定，隔幾秒，指令工整", "bg-violet-500"],
  hybrid: ["批次＋agent", "先大量猜密碼，進來後變得會應變", "bg-red-600"],
  unknown: ["看不出來", "只連一下就走，或動作太少，不亂猜", "bg-muted-foreground/40"],
};
const SURE = { high: "很像", mid: "比較像", low: "" } as const;
const TAG: Record<string, string> = { blde: "blocklist.de", ipsum: "IPsum", claude: "Claude 封鎖" };

function Box({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <div className={cn("overflow-hidden rounded-xl border bg-card", className)}>
      <div className="px-4 py-3 font-semibold sm:px-5">{title}</div>
      <div className="border-t">{children}</div>
    </div>
  );
}

function Top({ items, empty = "還沒有資料" }: { items: Pair[]; empty?: string }) {
  if (!items.length) return <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">{empty}</p>;
  return (
    <More items={items} n={5} what="項" render={([k, n]) => (
      <li key={k} className="flex items-center gap-3 px-4 py-2 text-sm sm:px-5">
        <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{k || "（空的）"}</span>
        <span className="shrink-0 tabular-nums text-muted-foreground">{n}</span>
      </li>
    )} />
  );
}

/** 一邊的三個數字（你家真的入口／誘餌）。null＝還在讀 */
function Lane({ title, hint, tone, rows }: { title: string; hint: string; tone: string; rows: [string, number | null][] }) {
  return (
    <div className="rounded-xl border bg-card px-4 py-4 sm:px-5">
      <h3 className={cn("font-semibold", tone)}>{title}</h3>
      <p className="text-sm text-muted-foreground">{hint}</p>
      <dl className="mt-2 divide-y border-t">
        {rows.map(([k, n]) => (
          <div key={k} className="flex items-baseline justify-between gap-3 py-2">
            <dt className="text-sm">{k}</dt>
            <dd className="text-xl font-bold tabular-nums">{n == null ? <span className="text-muted-foreground">…</span> : n.toLocaleString()}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** 攻擊者像哪一種：一種一行（名稱、特徵、幾個 IP），點開看是哪些、為什麼這樣判斷 */
function WhoBox({ who }: { who: Who[] }) {
  const total = Math.max(1, who.reduce((a, w) => a + w.ips, 0));
  // 這段時間一個都沒有的種類收成一行，不要每種都佔一格寫「0 個」
  const seen = who.filter((w) => w.ips > 0);
  const none = who.filter((w) => !w.ips);
  return (
    <Box title="攻擊者像哪一種（碰過誘餌的）">
      {!seen.length && <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">這段時間沒有人碰誘餌。</p>}
      <ul className="divide-y">
        {seen.map((w) => {
          const [name, hint, color] = WHO[w.type];
          const head = (
            <span className="flex items-center gap-3">
              <span className={cn("size-2.5 shrink-0 rounded-full", color)} aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{name}</span>
                <span className="block text-sm text-muted-foreground">{hint}</span>
              </span>
              <span className="hidden h-2 w-28 shrink-0 overflow-hidden rounded-full bg-muted sm:block" aria-hidden><span className={cn("block h-full rounded-full", color)} style={{ width: `${(w.ips / total) * 100}%` }} /></span>
              <span className="w-20 shrink-0 text-right whitespace-nowrap tabular-nums"><b>{w.ips}</b> <span className="text-xs text-muted-foreground">個 IP</span></span>
            </span>
          );
          if (w.type === "unknown") return <li key={w.type} className="px-4 py-3 sm:px-5">{head}</li>;
          return (
            <li key={w.type}>
              <details>
                <summary className="cursor-pointer list-none px-4 py-3 hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">{head}<span className="ml-5.5 text-xs text-primary">看是哪些、為什麼</span></summary>
                <ul className="divide-y border-t bg-muted/30">
                  {w.top.map((t) => (
                    <li key={t.ip} className="px-4 py-2.5 text-sm sm:px-5">
                      <Ip ip={t.ip} />
                      <span className="ml-2 text-xs text-muted-foreground">{[SURE[t.sure] && `${SURE[t.sure]}${name}`, t.country, t.org].filter(Boolean).join("・")}</span>
                      <span className="block leading-relaxed">{t.why.join("；")}</span>
                    </li>
                  ))}
                  {w.ips > w.top.length && <li className="px-4 py-2 text-xs text-muted-foreground sm:px-5">只列前 {w.top.length} 個，共 {w.ips} 個。</li>}
                </ul>
              </details>
            </li>
          );
        })}
      </ul>
      {none.length > 0 && (
        <details className="border-t">
          <summary className="flex cursor-pointer list-none flex-wrap items-baseline gap-x-2 px-4 py-2.5 text-sm text-muted-foreground hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
            <span>這段時間沒看到：{none.map((w) => WHO[w.type][0]).join("、")}</span><span className="text-xs whitespace-nowrap text-primary">這些是什麼</span>
          </summary>
          <ul className="space-y-1 px-4 pb-3 text-sm text-muted-foreground sm:px-5">
            {none.map((w) => <li key={w.type}><span className="font-medium text-foreground">{WHO[w.type][0]}</span>：{WHO[w.type][1]}</li>)}
          </ul>
        </details>
      )}
      <p className="border-t px-4 py-2.5 text-xs leading-relaxed text-muted-foreground sm:px-5">看時間間隔、有沒有看回應再行動、打的字來判斷，只是「比較像」，不是證據；厲害的對手可以假裝。只敲門、沒碰誘餌的不列。</p>
    </Box>
  );
}

export function IntelView() {
  const [days, setDays] = useState(7);
  const { d: got, set, err, retry: again } = useLoad<Intel>(`/api/intel?days=${days}`, 300000);
  const keep = useRef<Intel | null>(null);  // 換天數、還在讀的時候：先留著原本那一份，淡一點，寫明是幾天的
  if (got) keep.current = got;
  const d = got ?? keep.current;
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState("");
  const { d: a0, err: aerr, retry } = useAnalysis(days);
  const a = a0?.days === days ? a0 : null;
  if (!d) return err ? <LoadFail retry={again} /> : <Wait className="h-32" />;
  const run = async (fn: () => Promise<Intel>, ok: string) => {
    setBusy(true);
    try {
      set(await fn());
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const s = d.stats;
  const rep = d.reports[0];
  const span = d.stats && (d.days ?? days) === 1 ? "24 小時" : `${d.days ?? days} 天`;
  const step = (n: number) => a?.funnel.find((f) => f.stage === n)?.ips ?? null;
  const sure = !!a;  // 有沒有要處理的還沒讀到：先不要說「不用處理」
  const real = step(6), kept = step(4), todo = a?.todo ?? 0;
  const notable = d.analyses[0]?.items.filter((i) => i.severity !== "info").length ?? 0;
  const svc = Object.entries(s.services).map(([k, n]) => `${SVC[k] || k} ${n.toLocaleString()} 次`).join("・") || "還沒有人碰";
  return (
    <div className={cn("space-y-5", !got && !err && "opacity-60 transition-opacity delay-150")} aria-busy={!got}>
      <Stale err={err} retry={again} />
      {/* 結論：先講有沒有事；整頁唯一的時間切換也在這裡 */}
      <section className={cn("flex flex-wrap items-center gap-x-5 gap-y-3 rounded-xl border px-4 py-4 sm:px-5", !sure ? "bg-card" : todo ? "border-amber-300 bg-amber-50 dark:border-amber-500/40 dark:bg-amber-500/10" : "border-emerald-200 bg-emerald-50 dark:border-emerald-500/30 dark:bg-emerald-500/10")}>
        <div className="min-w-0 flex-1 basis-64">
          {sure && <NeedChip need={todo ? "do" : "none"} />}
          <h2 className="mt-1.5 text-xl font-bold leading-snug sm:text-2xl">{!sure ? (aerr ? "現在讀不到有沒有要處理的。" : "正在看有沒有事…") : todo ? `有 ${todo} 件外面來的事在等你回答。` : `這 ${span}沒有看到有人進到你家。`}</h2>
          <p className="mt-0.5 text-sm sm:text-base">{todo ? <a href="#story" className="text-primary hover:underline">到「事件」看是什麼</a> : `來過的 ${s.ips.toLocaleString()} 個位址，都停在門外或誘餌裡。`}</p>
        </div>
        <div className="flex shrink-0 gap-2" role="group" aria-label="整頁看多久">
          {[1, 7, 30].map((n) => (
            <Button key={n} size="sm" variant={days === n ? "default" : "outline"} aria-pressed={days === n} onClick={() => setDays(n)}>{n === 1 ? "24 小時" : `${n} 天`}</Button>
          ))}
        </div>
      </section>

      {/* 你家和誘餌分兩邊講：後面幾步都發生在誘餌裡，混在一起會以為是你家 */}
      <div className="grid items-stretch gap-5 md:grid-cols-2 lg:grid-cols-3 [&>*]:min-w-0">
        <Lane title="你家真的入口" hint="家庭中控；不是誘餌" tone="text-violet-700 dark:text-violet-300"
          rows={[["敲過", real], ["擋在門外", real], ["在等你回答", a ? todo : null]]} />
        <Lane title="誘餌（假的）" hint="假的系統，裡面沒有你家的東西" tone="text-sky-700 dark:text-sky-300"
          rows={[["碰了", s.decoy_ips], ["進去", s.shell_ips], ["留了後門", kept]]} />
        <div className="flex flex-col rounded-xl border bg-card px-4 py-4 sm:px-5 md:col-span-2 lg:col-span-1">
          <div className="flex items-baseline justify-between gap-3"><h3 className="font-semibold">Claude 怎麼看</h3><span className="text-xs text-muted-foreground">{when(d.analyses[0]?.t ?? rep?.t)}</span></div>
          {d.analyses[0] ? (
            <>
              <p className="mt-2 text-sm leading-relaxed">{d.analyses[0].summary}</p>
              {d.analyses[0].notify && <p className="mt-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-900 dark:bg-red-500/15 dark:text-red-100">{d.analyses[0].notify_text}</p>}
            </>
          ) : <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{rep ? rep.headline : "誘餌有新東西時，Claude 每 3 小時看一次。"}</p>}
          <p className="mt-auto pt-3 text-xs text-muted-foreground">{notable ? `有 ${notable} 項要留意；` : ""}週報和每次的分析在下面「Claude 的報告」。</p>
        </div>
      </div>

      {/* 做到哪一步、從哪裡來 */}
      <div className="grid items-start gap-5 lg:grid-cols-3 [&>*]:min-w-0">
        <div className="lg:col-span-2">{a ? <AttackSteps d={a} /> : aerr ? <AttackFail err={aerr} retry={retry} /> : <Wait className="h-64" />}</div>
        <Box title={`從哪裡來・${span}`}>
          <Top items={s.countries} />
          <p className="border-t px-4 py-2.5 text-xs text-muted-foreground sm:px-5">地圖在下面；網路業者在「統計明細」。</p>
        </Box>
      </div>

      <Fold label="Claude 的報告" hint={rep ? `這週：${rep.headline}` : "每週一寫週報；誘餌有新東西每 3 小時看一次"} start={!!d.analyses[0]?.notify}>
      {/* Claude 怎麼看：週報和即時分析並排 */}
      <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0">
      {/* 週報 */}
      <Box title={rep ? `這週的攻擊情報（${when(rep.t)}）` : "攻擊情報週報"}>
        {rep ? (
          <div className="space-y-2 px-4 py-3 text-sm leading-relaxed sm:px-5">
            <p className="font-semibold">{rep.headline}</p>
            <ul className="list-disc space-y-1 pl-5">{rep.points.map((p, i) => <li key={i}>{p}</li>)}</ul>
            {rep.advice && <p className="text-muted-foreground">要做什麼：{rep.advice}</p>}
            {rep.twcert && (
              <details className="rounded-lg bg-muted/60 px-3 py-2">
                <summary className="cursor-pointer font-medium">可以寄給 TWCERT/CC 的說明</summary>
                <p className="mt-2 whitespace-pre-wrap">{rep.twcert}</p>
              </details>
            )}
          </div>
        ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">每週一早上 Claude 會整理一份，放在這裡（不推播）。</p>}
        <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">
          <span className="min-w-0 flex-1">{d.reports.length > 1 ? `以前的 ${d.reports.length - 1} 份在下面` : "每週一 9 點多寫"}</span>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Intel>("POST", `/api/intel/report?days=${days}`), "週報寫好了")}>現在寫一份</Button>
        </div>
        {d.reports.length > 1 && (
          <details className="border-t px-4 py-3 text-sm sm:px-5">
            <summary className="cursor-pointer font-medium">以前的週報</summary>
            <ul className="mt-2 space-y-2">{d.reports.slice(1).map((r) => <li key={r.t}><span className="text-muted-foreground">{when(r.t)}</span> {r.headline}</li>)}</ul>
          </details>
        )}
      </Box>

      {/* 即時分析 */}
      <Box title="Claude 的即時分析・每 3 小時">
        {d.analyses.length ? (
          <More items={d.analyses} n={1} what="次" render={(a) => {
            const notable = a.items.filter((i) => i.severity !== "info");
            return (
              <li key={a.t} className="space-y-1.5 px-4 py-3 text-sm sm:px-5">
                <p><span className="text-muted-foreground">{when(a.t)}</span> {a.summary}</p>
                {a.notify && <p className="rounded-lg bg-red-50 px-3 py-2 text-red-900 dark:bg-red-500/15 dark:text-red-100">{a.notify_text}</p>}
                {notable.map((i) => (
                  <p key={i.key} className={cn("rounded-lg px-3 py-2", i.severity === "home" ? "bg-red-50 dark:bg-red-500/10" : "bg-amber-50 dark:bg-amber-500/10")}>
                    <span className="font-mono text-[13px]">{i.path || i.ver || (i.user != null ? `${i.user} / ${i.pass}` : "") || i.body?.slice(0, 80)}</span>
                    <span className="text-muted-foreground">（{SVC[i.svc] || i.svc}・{i.ips} 個 IP）</span><br />{i.meaning}
                  </p>
                ))}
                {a.items.length > notable.length && (
                  <details><summary className="cursor-pointer text-muted-foreground">其他 {a.items.length - notable.length} 項（平常的普查、亂試）</summary>
                    <ul className="mt-1 space-y-1">{a.items.filter((i) => i.severity === "info").map((i) => (
                      <li key={i.key}><span className="font-mono text-[13px]">{i.path || i.ver || (i.user != null ? `${i.user} / ${i.pass}` : "") || i.body?.slice(0, 60)}</span>：{i.meaning}</li>
                    ))}</ul>
                  </details>
                )}
              </li>
            );
          }} />
        ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">誘餌有新東西時，Claude 每 3 小時看一次（沒有新東西就不問，不花錢）。衝著家裡有的設備才會推播。</p>}
        <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">
          <span className="min-w-0 flex-1">上次看：{when(d.ai_at)}</span>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Intel>("POST", `/api/intel/analyze?days=${days}`), "看完了")}>現在看</Button>
        </div>
      </Box>

      </div>
      </Fold>

      {/* 攻擊者像哪一種：有像人、像 AI 的才先打開 */}
      <Fold label="攻擊者像哪一種" hint={s.who.filter((w) => w.ips).map((w) => `${WHO[w.type][0]} ${w.ips}`).join("・") || "這段時間沒有人碰誘餌"} start={s.who.some((w) => w.type !== "batch" && w.type !== "unknown" && w.ips > 0)}>
        <WhoBox who={s.who} />
      </Fold>

      {/* 地圖：誘餌和敲門的（真正 App 的那張在下面「敲家裡 App 的人」） */}
      <Fold label="地圖" hint="誘餌和敲門的來源畫在地圖上">
        <Suspense fallback={<div className="h-48 animate-pulse rounded-xl bg-muted" />}><GuardMap days={days} intel wide /></Suspense>
      </Fold>

      <Fold label="統計明細" hint="最常被敲的埠、從哪裡來、試的帳號密碼、打的指令、要的網址、工具、最常來的來源">
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2 [&>*]:min-w-0">
        <Box title={`來了多少・${span}`} className="lg:col-span-2">
        <div className="space-y-1 px-4 py-3 text-sm sm:px-5">
          <p><b className="text-base tabular-nums">{s.ips.toLocaleString()}</b> 個 IP：敲門 {s.knock_ips.toLocaleString()} 個、碰誘餌 {s.decoy_ips.toLocaleString()} 個、帶攻擊內容 {s.exploit_ips.toLocaleString()} 個・試登入 {s.logins.toLocaleString()} 次</p>
          <p className="text-muted-foreground">誘餌被碰的次數：{svc}</p>
        </div>
        <WhatIs>
          <p>敲門紀錄：路由器記下外面每個連進來的新連線（來源、哪個埠），存在路由器的記憶體，App 每 30 分鐘讀一次。</p>
          <p>誘餌：外面的 22（SSH）、23（Telnet）、8080（網頁）轉到樹莓派上一個獨立的容器，它只回假的畫面、記下對方送來的東西，不執行任何指令。
            同一個來源試到第 3 次密碼會「登入成功」，進到誘餌的指令畫面，這樣才看得到他們進來之後想做什麼；/mcp 是誘餌的 AI 工具伺服器。都是寫好的假回應，不是家裡真的被登入。
            這個容器不能往外連、也連不到家裡的任何東西；真正的 App 還是只讓台灣連。</p>
          <p>家人的 IP 不算進來。原始資料留 90 天。{d.decoy_live ? "" : "（誘餌 24 小時內沒有紀錄：可能還沒開或停了）"}</p>
        </WhatIs>
        </Box>
        <Box title="最常被敲的埠">
          <Top items={s.ports.map((p) => [`${p.port}`, p.ips] as Pair)} empty={d.knock_at ? "沒有人敲" : "路由器的敲門紀錄還沒讀到"} />
        </Box>
        <Box title="從哪裡來（國家・網路業者）">
          <Top items={s.countries} />
          <div className="border-t" />
          <Top items={s.orgs} />
        </Box>
        <Box title="試的帳號密碼（誘餌）">
          <Top items={s.pairs} empty="還沒有人試" />
        </Box>
        <Box title={`在誘餌裡打的指令（進到裡面 ${s.shells.toLocaleString()} 次、${s.shell_ips.toLocaleString()} 個 IP）`}>
          <Top items={s.commands} empty="還沒有人進到誘餌的指令畫面" />
          {s.urls.length > 0 && <p className="break-all border-t px-4 py-3 text-sm sm:px-5"><span className="font-medium">想下載的（沒有下載，不要打開）：</span><span className="font-mono text-[13px]">{s.urls.slice(0, 6).map(([u]) => u).join("、")}</span></p>}
          {s.relays.length > 0 && <p className="break-all border-t px-4 py-3 text-sm sm:px-5"><span className="font-medium">想當跳板連到（都拒絕了）：</span><span className="font-mono text-[13px]">{s.relays.slice(0, 6).map(([u]) => u).join("、")}</span></p>}
        </Box>
        <Box title={`對誘餌的 AI 工具做的事（${s.mcp_ips.toLocaleString()} 個 IP）`}>
          <Top items={s.mcp} empty="還沒有人用誘餌的 AI 工具" />
        </Box>
        <Box title="要的網址（誘餌）">
          <Top items={s.paths} />
          {s.new_paths.length > 0 && <p className="border-t px-4 py-3 text-sm sm:px-5"><span className="font-medium">這段時間才出現的：</span><span className="font-mono text-[13px]">{s.new_paths.slice(0, 8).join("、")}</span></p>}
        </Box>
        <Box title="工具（SSH 版本、網頁工具自稱的名字）">
          <Top items={[...s.tools, ...s.uas].sort((a, b) => b[1] - a[1])} />
          {s.clusters.length > 0 && <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">同一支工具換 IP：{s.clusters.slice(0, 5).map((c) => `${c.fp}（${c.ips} 個 IP）`).join("、")}</p>}
        </Box>
        <Box title="最常來的來源">
          {s.top.length ? (
            <More items={s.top} n={5} what="個" render={(t) => (
              <li key={t.ip} className="flex items-center gap-3 px-4 py-2 text-sm sm:px-5">
                <span className="min-w-0 flex-1"><Ip ip={t.ip} className="block" />
                  <span className="block truncate text-xs text-muted-foreground">{[t.who && t.who !== "unknown" && `像${WHO[t.who][0]}`, t.country, t.org, ...t.tags.map((x) => TAG[x] || x)].filter(Boolean).join("・")}</span></span>
              </li>
            )} />
          ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">還沒有資料</p>}
          {s.taiwan.length > 0 && <p className="border-t px-4 py-3 text-sm sm:px-5">台灣的來源：<span className="inline-flex flex-wrap gap-x-3">{s.taiwan.slice(0, 6).map((ip) => <Ip key={ip} ip={ip} />)}</span></p>}
        </Box>
      </div>
      </Fold>

      {/* AbuseIPDB */}
      <Fold label="分享給 AbuseIPDB" start={!!d.error} hint={d.abuse_on ? `開著・今天回報 ${d.reported_today} 個` : "還沒開：把在誘餌試帳密的來源回報出去，幫別人擋"}>
        <div className="rounded-xl border bg-card">
        <div className="space-y-2 px-4 py-3 text-sm sm:px-5">
          {d.abuse_on ? (
            <>
              <p>開著：在誘餌試帳密、帶攻擊內容的來源，每個 7 天回報一次（今天 {d.reported_today} 個、7 天內 {d.reported_7d} 個）。只說對方做了什麼，不帶家裡的任何資料。</p>
              <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Intel>("PUT", "/api/intel/abuseipdb", { key: "" }), "關掉了")}>關掉</Button>
            </>
          ) : (
            <>
              <p className="text-muted-foreground">到 abuseipdb.com 註冊免費帳號，在 Account → API 建一把金鑰貼在這裡。回報能幫別人擋掉這些攻擊者，週報也會查最常來的來源的信譽。</p>
              <div className="flex gap-2">
                <Input value={key} onChange={(e) => setKey(e.target.value)} placeholder="AbuseIPDB 金鑰" type="password" autoComplete="off" />
                <Button disabled={busy || !key.trim()} onClick={() => run(() => api<Intel>("PUT", "/api/intel/abuseipdb", { key: key.trim() }), "開好了").then(() => setKey(""))}>開啟</Button>
              </div>
            </>
          )}
          {d.error && <p className="text-amber-700 dark:text-amber-300">{d.error}</p>}
        </div>
      </div>
      </Fold>
    </div>
  );
}
