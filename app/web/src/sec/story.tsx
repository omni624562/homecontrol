import { useCallback, useEffect, useState } from "react";
import { ChevronRight, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { More, WhatIs } from "@/components/sec-ui";
import { GuardAi } from "@/components/guard-rows";
import { GuardDecide } from "@/components/guard-stats";
import { SecEvents } from "@/components/sec-events";
import { SecWatchSettings } from "@/components/sec-watch";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card, Fold } from "@/sec/card";
import { hhmm } from "@/sec/time";

// 資安中心 →「事件」：把誘餌、入口、路由器、安全巡查、機器習慣的紀錄串成一件一件的事（後端 sechub/story.py）

interface Step { t: number; end?: number; by: string; text: string; level: "high" | "mid" | "low"; done: boolean; act?: boolean; detail?: string; ref?: { t: number; title: string } }
interface Incident { key: string; side: "in" | "out"; who: string; ips: string[]; t: number; last: number; open: boolean; closed: boolean; level: Step["level"]; title: string; result: string; steps: Step[] }

function Timeline({ m }: { m: Incident }) {
  return (
    <ol className="space-y-3">
      {m.steps.map((s, i) => (
        <li key={`${s.t}-${i}`} className="relative flex gap-3 text-sm">
          {i < m.steps.length - 1 && <span className="absolute top-4 -bottom-3 left-[4.5px] w-px bg-border" aria-hidden />}
          <span className={cn("relative mt-1.5 size-2.5 shrink-0 rounded-full", s.act ? "bg-emerald-600" : s.done || s.level === "low" ? "bg-muted-foreground/40" : s.level === "high" ? "bg-red-600" : "bg-amber-500")} aria-hidden />
          <div className="min-w-0 flex-1">
            <p className="break-words">{s.text}</p>
            <p className="text-xs tabular-nums text-muted-foreground">{hhmm(s.t)}{s.end && ` 到 ${hhmm(s.end)}`}・{s.by}</p>
            {s.detail && !s.done && s.level !== "low" && <p className="mt-1 break-words leading-relaxed text-muted-foreground">{s.detail}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

function Row({ m }: { m: Incident }) {
  return (
    <li>
      <details className="group/s">
        <summary className="flex cursor-pointer list-none items-start gap-2 px-5 py-3 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
          <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-open/s:rotate-90" aria-hidden />
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2"><span className="min-w-0 flex-1 truncate font-medium">{m.who}</span><span className="shrink-0 text-xs tabular-nums text-muted-foreground">{hhmm(m.last)}</span></span>
            <span className="block break-words text-sm text-muted-foreground">{m.title}</span>
          </span>
        </summary>
        <div className="space-y-3 px-5 pb-4 pl-11">
          <p className="text-sm font-medium">{m.result}</p>
          <Timeline m={m} />
        </div>
      </details>
    </li>
  );
}

export function StoryView() {
  const [d, setD] = useState<{ stories: Incident[]; days: number } | null>(null);
  const [err, setErr] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<{ stories: Incident[]; days: number }>("GET", "/api/stories").then((r) => { setD(r); setErr(false); }).catch(() => setErr(true)), []);
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, [load]);
  if (!d) return err ? <p className="text-muted-foreground">讀不到資料，等一下會再試。</p> : <div className="h-48 animate-pulse rounded-xl bg-muted" />;

  const run = async (f: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try {
      await f();
      await load();
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  // 安全巡查的那幾筆標成真的／誤報（家庭中控那邊的「待處理」也一起清掉）；沒有的就整件結案
  const refs = (m: Incident) => m.steps.filter((s) => s.ref && !s.done && s.level !== "low").map((s) => s.ref!);
  const mark = (m: Incident, v: "real" | "false" | "mine") => run(async () => {
    for (const r of refs(m)) await api("POST", "/api/secwatch/mark", { ...r, v });
  }, v === "mine" ? "好，記成你自己做的" : v === "real" ? "好，記成真的" : "好，記成誤報");
  const open = d.stories.filter((m) => m.open), rest = d.stories.filter((m) => !m.open);
  const list = (side: Incident["side"], none: string) => {
    const l = rest.filter((m) => m.side === side);
    return l.length ? <More items={l} n={8} what="件" render={(m) => <Row key={m.key} m={m} />} /> : <p className="px-5 py-4 text-sm text-muted-foreground">{none}</p>;
  };

  return (
    <div className="space-y-5">
      <GuardDecide />
      {open.length ? (
        <Card title="要看一下的" note={`${open.length} 件`}>
          <ul className="divide-y">
            {open.map((m) => (
              <li key={m.key} className="space-y-4 px-5 py-4">
                <div>
                  <h3 className="flex flex-wrap items-center gap-2 font-semibold"><span className="min-w-0 break-words">{m.who}：{m.title}</span>{m.level === "high" && <span className="rounded-full bg-red-100 px-2 py-0.5 text-xs text-red-800 dark:bg-red-950 dark:text-red-200">重要</span>}</h3>
                  <p className="mt-0.5 text-sm">{m.result}</p>
                </div>
                <Timeline m={m} />
                <div className="flex flex-wrap gap-2">
                  {refs(m).length > 0 ? (
                    <>{m.side === "in" && <Button size="sm" disabled={busy} onClick={() => mark(m, "mine")}>是我做的</Button>}<Button size="sm" variant="outline" disabled={busy} onClick={() => mark(m, "real")}>{m.side === "in" ? "不是我，真的有事" : "真的有這件事"}</Button><Button size="sm" variant="outline" disabled={busy} onClick={() => mark(m, "false")}>誤報</Button></>
                  ) : <Button size="sm" variant="outline" disabled={busy} onClick={() => run(() => api("POST", "/api/stories/close", { key: m.key, on: true }), "好，結案了")}>處理好了</Button>}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      ) : (
        <p className="flex items-center gap-2 rounded-xl border border-emerald-600/40 bg-emerald-50 px-5 py-4 font-semibold dark:bg-emerald-500/10"><ShieldCheck className="size-5 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden />沒有要處理的事件</p>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0">
        <Card title="外面來的" note="不用處理">
          {list("out", `${d.days} 天內沒有認真的攻擊。`)}
          <WhatIs>
            <p>同一個來源的紀錄合成一件：先敲了哪裡、在誘餌做了什麼、有沒有試家裡的 App、被什麼擋下。只猜密碼、敲門就走的太多了，不列在這裡，在「攻擊情報」看。</p>
            <p>每一句都是照紀錄和固定的規則寫的，不是 AI 寫的。看最近 {d.days} 天。</p>
          </WhatIs>
        </Card>
        <Card title="家裡的" note="處理過的、記錄用的">
          {list("in", `${d.days} 天內沒有。`)}
          <WhatIs><p>同一台裝置一天內的合成一件。每 5 分鐘也會比對一次：家裡任何一台（包括手機和電腦）主動連到攻擊過你家的 IP，馬上通知；只記對上的那一筆，其他連到哪裡不記。</p></WhatIs>
        </Card>
      </div>
      <Fold label="安全巡查的原始紀錄" hint="一筆一筆看，標真的或誤報"><SecEvents /></Fold>
      <Fold label="安全巡查的設定" hint="哪幾項要通知、要不要請 Claude 看"><SecWatchSettings extra={<GuardAi />} /></Fold>
    </div>
  );
}
