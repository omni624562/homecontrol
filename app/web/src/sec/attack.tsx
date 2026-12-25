import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { More, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card } from "@/sec/card";
import { Ip, STAGES } from "@/sec/entity";

// 攻擊分析（後端 sechub/tactics.py）：這幾天外面的來源做到哪一步、用了哪些手法、想做什麼。
// 總覽放精簡的（只有「做到哪一步」）；攻擊情報放完整的：每一步先列最多人用的 3 種手法，每個手法點開看是哪些 IP

interface Step { stage: number; name: string; hint: string; ips: number }
interface Tech { id: string; stage: number; name: string; ips: number; n: number; top: string[]; eg: string }
interface Data { days: number; sources: number; funnel: Step[]; tech: Tech[]; goal: { label: string; ips: number }[] }

// 六步用同一個顏色：後面幾步都發生在誘餌裡，畫成紅色會跟「現在沒事」打架。碰到真的入口那一列才換顏色
const BAR = ["bg-sky-600", "bg-sky-600", "bg-sky-600", "bg-sky-600", "bg-sky-600", "bg-sky-600", "bg-violet-600"];

export function AttackAnalysis({ compact }: { compact?: boolean }) {
  const [d, setD] = useState<Data | null>(null);
  const [err, setErr] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    let again: number | undefined;
    api<Data>("GET", "/api/analysis").then((v) => { if (live) { setD(v); setErr(""); } })
      .catch((e) => { if (live) { setErr((e as Error).message || "讀不到"); again = window.setTimeout(() => setN((x) => x + 1), 30000); } });
    return () => { live = false; window.clearTimeout(again); };
  }, [n]);
  if (!d && err) return <Card title="攻擊做到哪一步"><p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">現在讀不到（{err}），30 秒後自己再試一次。<button type="button" className="ml-2 text-primary hover:underline" onClick={() => setN((x) => x + 1)}>現在再試</button></p></Card>;
  if (!d) return <div className="h-48 animate-pulse rounded-xl bg-muted" />;
  const top = Math.log10(Math.max(10, ...d.funnel.map((f) => f.ips)) + 1);
  const width = (n: number) => (n ? `${Math.max(3, (Math.log10(n + 1) / top) * 100)}%` : "0%");  // 數字差幾千倍：用對數才看得到後面幾步
  const stages = [...new Set(d.tech.map((t) => t.stage))];
  return (
    <Card title="攻擊做到哪一步" note={`最近 ${d.days} 天`} action={compact ? <a href="#intel" className="text-sm text-primary hover:underline">看手法</a> : undefined}>
      <ol className="space-y-2.5 px-4 sm:px-5 py-4">
        {d.funnel.map((f) => (
          <li key={f.stage} className={cn("grid grid-cols-[4.5rem_1fr_auto] items-center gap-x-3", f.stage === 6 && "border-t pt-2.5")}>
            <span className="text-sm font-medium whitespace-nowrap">{f.stage < 6 ? `${f.stage + 1}. ${f.name}` : "真的入口"}</span>
            <span className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden><span className={cn("block h-full rounded-full", BAR[f.stage])} style={{ width: width(f.ips) }} /></span>
            <span className="w-20 text-right text-sm tabular-nums"><b>{f.ips.toLocaleString()}</b><span className="ml-1 text-xs text-muted-foreground">個 IP</span></span>
            {!compact && <span className="col-span-3 text-xs text-muted-foreground">{f.hint}</span>}
          </li>
        ))}
      </ol>
      <p className="border-t px-4 sm:px-5 py-3 text-sm text-muted-foreground">第 3 步之後都發生在誘餌裡，不是你家。「真的入口」是敲過家庭中控的，都擋在門外。數字差很多，長條不是照比例畫的。</p>
      {!compact && (
        <>
          <div className="border-t px-4 sm:px-5 py-4">
            <h3 className="mb-2 text-sm font-semibold">他們想做什麼</h3>
            <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm">{d.goal.map((g) => <span key={g.label}>{g.label} <b className="tabular-nums">{g.ips.toLocaleString()}</b> <span className="text-muted-foreground">個 IP</span></span>)}</p>
          </div>
          <div className="lg:grid lg:grid-cols-2 lg:[&>*:nth-child(odd)]:border-r">
          {stages.map((s) => (
            <div key={s} className="border-t">
              <h3 className="px-4 sm:px-5 pt-3 pb-1 text-sm font-semibold">{s + 1}. {STAGES[s]}</h3>
              <More items={d.tech.filter((t) => t.stage === s)} n={3} what="種" className="divide-y-0" render={(t) => (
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
            </div>
          ))}
          </div>
          <WhatIs>
            <p>把每個來源做過的事，對到攻擊的六個步驟。手法是照固定的規則認的，規則是看你家誘餌真的收到的指令和網址寫的；對不上的不會硬猜。</p>
            <p>點 IP 可以看它做過的所有事、封了沒、跟哪些事件有關。同一套工具換 IP 來的，在「事件」會合成一件。</p>
          </WhatIs>
        </>
      )}
    </Card>
  );
}
