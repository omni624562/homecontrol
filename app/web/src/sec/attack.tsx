import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { More, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card } from "@/sec/card";
import { Ip } from "@/sec/entity";

// 攻擊分析（後端 sechub/tactics.py）：這幾天外面的來源做到哪一步、用了哪些手法、想做什麼。
// 總覽放精簡的（只有「做到哪一步」，14 天，跟「事件」同一段）；攻擊情報放完整的，天數跟著那一頁最上面的切換

interface Step { stage: number; name: string; hint: string; ips: number }
interface Tech { id: string; stage: number; name: string; ips: number; n: number; top: string[]; eg: string }
export interface Analysis { days: number; todo: number; sources: number; funnel: Step[]; tech: Tech[]; goal: { label: string; ips: number }[] }

// 每一步發生在哪裡：只寫字，不畫長條（數字差幾千倍，長條怎麼畫都會讓人看錯）
const OUT = "bg-muted text-muted-foreground";
const DECOY = "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-200";
const REAL = "bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-200";
const WHERE: [string, string][] = [["門外", OUT], ["門外", OUT], ["誘餌裡", DECOY], ["誘餌裡", DECOY], ["誘餌裡", DECOY], ["誘餌裡", DECOY], ["你家・擋下", REAL]];

/** 讀攻擊分析；讀不到每 30 秒自己再試。days 沒給就是後端的 14 天。 */
export function useAnalysis(days?: number) {
  const [d, setD] = useState<Analysis | null>(null);
  const [err, setErr] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    let again: number | undefined;
    api<Analysis>("GET", days ? `/api/analysis?days=${days}` : "/api/analysis").then((v) => { if (live) { setD(v); setErr(""); } })
      .catch((e) => { if (live) { setErr((e as Error).message || "讀不到"); again = window.setTimeout(() => setN((x) => x + 1), 30000); } });
    return () => { live = false; window.clearTimeout(again); };
  }, [n, days]);
  return { d, err, retry: () => setN((x) => x + 1) };
}

export function AttackFail({ err, retry }: { err: string; retry: () => void }) {
  return <Card title="攻擊做到哪一步"><p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">現在讀不到（{err}），30 秒後自己再試一次。<button type="button" className="ml-2 text-primary hover:underline" onClick={retry}>現在再試</button></p></Card>;
}

function Row({ f, compact, open }: { f: Step; compact?: boolean; open?: boolean }) {
  const [where, tone] = WHERE[f.stage];
  return (
    <span className="grid grid-cols-[1.25rem_1fr_auto_5.5rem] items-center gap-x-2 sm:grid-cols-[1.25rem_5rem_1fr_auto_5.5rem]">
      {open == null ? <span className="text-xs tabular-nums text-muted-foreground">{f.stage < 6 ? f.stage + 1 : ""}</span>
        : <ChevronRight className="size-4 text-muted-foreground transition-transform group-open/s:rotate-90" aria-hidden />}
      <span className="min-w-0 text-sm font-semibold">{f.stage < 6 ? (open == null ? f.name : `${f.stage + 1}. ${f.name}`) : "真的入口"}
        {!compact && <span className="block text-xs font-normal text-muted-foreground sm:hidden">{f.hint}</span>}</span>
      {!compact ? <span className="hidden min-w-0 text-sm text-muted-foreground sm:block">{f.hint}</span> : <span className="hidden sm:block" />}
      <span className="text-right text-sm tabular-nums"><b>{f.ips.toLocaleString()}</b><span className="ml-1 text-xs text-muted-foreground">個 IP</span></span>
      <span className="text-right"><span className={cn("inline-block rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap", tone)}>{where}</span></span>
    </span>
  );
}

/** 每一步各有幾個來源做過（不是越來越少的漏斗）。完整版每一步可以點開看手法和是哪些 IP。 */
export function AttackSteps({ d, compact }: { d: Analysis; compact?: boolean }) {
  return (
    <Card title="攻擊做到哪一步" note={d.days === 1 ? "24 小時" : `${d.days} 天`} action={compact ? <a href="#intel" className="text-sm text-primary hover:underline">看手法</a> : undefined}>
      <ol className="divide-y">
        {d.funnel.map((f) => {
          const tech = compact ? [] : d.tech.filter((t) => t.stage === f.stage);
          if (!tech.length) return <li key={f.stage} className="px-4 py-2.5 sm:px-5"><Row f={f} compact={compact} /></li>;
          return (
            <li key={f.stage}>
              <details className="group/s">
                <summary className="cursor-pointer list-none px-4 py-2.5 hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden"><Row f={f} open /></summary>
                <More items={tech} n={3} what="種" className="divide-y-0 border-t bg-muted/30" render={(t) => (
                  <li key={t.id}>
                    <details className="group/t">
                      <summary className="flex cursor-pointer list-none items-center gap-2 px-4 sm:px-5 py-2 text-sm hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
                        <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open/t:rotate-90" aria-hidden />
                        <span className="min-w-0 flex-1 break-words">{t.name}</span>
                        <span className="shrink-0 tabular-nums text-muted-foreground">{t.ips.toLocaleString()} 個 IP</span>
                      </summary>
                      <div className="space-y-1.5 pr-4 sm:pr-5 pb-3 pl-11 text-sm">
                        <p className="flex flex-wrap gap-x-3 gap-y-2">{t.top.map((ip) => <Ip key={ip} ip={ip} />)}{t.ips > t.top.length && <span className="text-muted-foreground">等 {t.ips} 個</span>}</p>
                        {t.eg && <code className="block truncate rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground" title={t.eg}>{t.eg}</code>}
                      </div>
                    </details>
                  </li>
                )} />
              </details>
            </li>
          );
        })}
      </ol>
      <p className="border-t px-4 sm:px-5 py-3 text-sm text-muted-foreground">每一步是「有幾個來源做過」，不是一步比一步少。第 3 步之後都發生在誘餌裡，不是你家。{!compact && "點一步看用了哪些手法。"}</p>
      {!compact && (
        <>
          <div className="border-t px-4 sm:px-5 py-4">
            <h3 className="mb-2 text-sm font-semibold">他們想做什麼</h3>
            <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm">{d.goal.map((g) => <span key={g.label}>{g.label} <b className="tabular-nums">{g.ips.toLocaleString()}</b> <span className="text-muted-foreground">個 IP</span></span>)}</p>
          </div>
          <WhatIs>
            <p>把每個來源做過的事，對到攻擊的六個步驟。手法是照固定的規則認的，規則是看你家誘餌真的收到的指令和網址寫的；對不上的不會硬猜。</p>
            <p>「找門」算的是敲過路由器的全部來源；後面幾步只算有留下看得懂的動作的那 {d.sources.toLocaleString()} 個。</p>
            <p>點 IP 可以看它做過的所有事、封了沒、跟哪些事件有關。同一套工具換 IP 來的，在「事件」會合成一件。</p>
          </WhatIs>
        </>
      )}
    </Card>
  );
}

export function AttackAnalysis({ compact }: { compact?: boolean }) {
  const { d, err, retry } = useAnalysis();
  if (!d && err) return <AttackFail err={err} retry={retry} />;
  if (!d) return <div className="h-48 animate-pulse rounded-xl bg-muted" />;
  return <AttackSteps d={d} compact={compact} />;
}
