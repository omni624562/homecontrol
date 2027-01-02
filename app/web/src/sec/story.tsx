import { useEffect, useState } from "react";
import { ChevronRight, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { LoadFail, More, Stale, WhatIs } from "@/components/sec-ui";
import { GuardAi } from "@/components/guard-rows";
import { banCount, decideCount, GuardAsk, GuardBans, useGuard } from "@/components/guard-stats";
import { SecEvents } from "@/components/sec-events";
import { SecWatchSettings } from "@/components/sec-watch";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";
import { Card, Fold } from "@/sec/card";
import { Dev, Ip, NEED, RiskChip, Stages, TechList, Why, type Need, type Risk, type Tech } from "@/sec/entity";
import { hhmm } from "@/sec/time";

// 資安中心 →「事件」：把誘餌、入口、路由器、安全巡查、機器習慣的紀錄串成一件一件的事（後端 sechub/story.py）

interface Step { t: number; end?: number; by: string; text: string; level: "high" | "mid" | "low"; done: boolean; act?: boolean; real?: boolean; detail?: string; ref?: { t: number; title: string }; ip?: string }
interface Analysis { stage: number; reached: boolean[]; goal: string; intent: string[]; own: string[]; tech: Tech[]; actor: { type: string; sure: string } | null; blocked: number; linked: string[]; research: boolean }
interface Incident {
  key: string; side: "in" | "out"; who: string; ips: string[]; n_ips?: number; t: number; last: number; open: boolean; closed: boolean; need?: Need; level: Step["level"]; title: string; result: string; steps: Step[];
  risk: Risk; an?: Analysis;
}
const NOT_DEV = new Set(["外面的人", "門口", "家裡", "絆線"]);  // 不是一台裝置的

function Timeline({ m }: { m: Incident }) {
  return (
    <ol className="space-y-3">
      {m.steps.map((s, i) => (
        <li key={`${s.t}-${i}`} className="relative flex gap-3 text-sm">
          {i < m.steps.length - 1 && <span className="absolute top-4 -bottom-3 left-[4.5px] w-px bg-border" aria-hidden />}
          <span className={cn("relative mt-1.5 size-2.5 shrink-0 rounded-full", s.act ? "bg-emerald-600" : s.done || s.level === "low" ? "bg-muted-foreground/40" : s.level === "high" ? "bg-red-600" : "bg-amber-600")} aria-hidden />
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

function H({ children }: { children: string }) {
  return <h4 className="mb-1.5 text-[13px] font-semibold text-muted-foreground">{children}</h4>;
}

/** 一件事的全部：結論、做到哪一步和手法（外面來的）、風險的理由、經過、相關的 IP 和裝置。 */
function Body({ m }: { m: Incident }) {
  const an = m.an;
  const ips = [...new Set([...m.ips, ...m.steps.map((s) => s.ip).filter((x): x is string => !!x)])];
  const dev = m.side === "in" && !NOT_DEV.has(m.who) ? m.who : null;
  return (
    <div className="space-y-4">
      <p className="text-sm font-medium">{m.result}</p>
      {an && an.tech.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div><H>做到哪一步</H><Stages reached={an.reached} /></div>
          <div><H>用了什麼手法</H><TechList tech={an.tech.slice(0, 5)} /></div>
        </div>
      )}
      {m.risk.why.length > 0 && <div><H>{`為什麼風險是「${m.risk.word}」${m.risk.score > 0 ? `（${m.risk.score} 分，滿分 100，越高越要注意）` : ""}`}</H><Why r={m.risk} /></div>}
      <div><H>經過</H><Timeline m={m} /></div>
      {(ips.length > 0 || dev || (an?.linked.length || 0) > 0) && (
        <div>
          <H>相關的（點了看全部）</H>
          <p className="flex flex-wrap items-baseline gap-x-3 gap-y-2 text-sm">
            {dev && <Dev name={dev} className="font-medium" />}
            {an?.linked.map((n) => <Dev key={n} name={n} className="font-medium text-red-700 dark:text-red-400" />)}
            {ips.slice(0, 8).map((ip) => <Ip key={ip} ip={ip} />)}
            {(m.n_ips || ips.length) > 8 && <span className="text-muted-foreground">等 {m.n_ips || ips.length} 個 IP</span>}
            {an && an.blocked > 0 && <span className="text-xs text-emerald-700 dark:text-emerald-400">{an.blocked >= (m.n_ips || 1) ? "路由器都封鎖了" : `路由器封鎖了 ${an.blocked} 個`}</span>}
          </p>
        </div>
      )}
    </div>
  );
}

function Row({ m, focus }: { m: Incident; focus: boolean }) {
  const [head, sub] = m.side === "out" ? [m.title, m.who] : [m.who, m.title];
  return (
    <li id={`s-${m.key}`} className="scroll-mt-28">
      <details className="group/s" open={focus || undefined}>
        <summary className="flex cursor-pointer list-none items-start gap-2 px-4 py-3 hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
          <ChevronRight className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-open/s:rotate-90" aria-hidden />
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2"><span className="min-w-0 flex-1 break-words font-medium">{head}</span>{(m.risk.level === "high" || m.risk.level === "mid") && <RiskChip word={m.risk.word} level={m.risk.level} />}<span className="shrink-0 text-xs tabular-nums text-muted-foreground">{hhmm(m.last)}</span></span>
            <span className="block break-words text-sm text-muted-foreground">{sub}</span>
          </span>
        </summary>
        <div className="px-4 pb-4 pl-10 sm:px-5 sm:pl-11"><Body m={m} /></div>
      </details>
    </li>
  );
}

/** 網址 #story/<代號>：從別的地方點過來，直接打開那一件。 */
function useFocus() {
  const read = () => { try { return decodeURIComponent(location.hash.split("/").slice(1).join("/")) || null; } catch { return null; } };
  const [k, setK] = useState(read);
  useEffect(() => {
    const on = () => setK(read());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return k;
}

export function StoryView() {
  const { d, set, err, retry } = useLoad<{ stories: Incident[]; days: number }>("/api/stories", 60000);
  const [busy, setBusy] = useState(false);
  const focus = useFocus();
  const guard = useGuard(30);
  const ready = !!d;
  useEffect(() => {
    if (ready && focus) setTimeout(() => document.getElementById(`s-${focus}`)?.scrollIntoView({ block: "start" }), 80);
  }, [ready, focus]);
  if (!d) return err ? <LoadFail retry={retry} /> : <div className="h-48 animate-pulse rounded-xl bg-muted" />;

  const run = async (f: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try {
      await f();
      toast.success(ok);
      set(await api<{ stories: Incident[]; days: number }>("GET", "/api/stories"));
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  // 安全巡查的那幾筆標成真的／誤報（家庭中控那邊的「待處理」也一起清掉）；沒有的就整件結案
  const refs = (m: Incident) => m.steps.filter((s) => s.ref && !s.done && !s.real && s.level !== "low").map((s) => s.ref!);
  const mark = (m: Incident, v: "real" | "false" | "mine") => run(async () => {
    for (const r of refs(m)) await api("POST", "/api/secwatch/mark", { ...r, v });
    if (m.side === "out") await api("POST", "/api/stories/close", { key: m.key, on: true });  // 外面來的：標過就是看過了，不用再按一次
  }, v === "mine" ? "好，記成你自己做的" : v === "real" ? "好，記成真的" : "好，記成誤報");
  // 標過「真的有事」的：還沒處理完，留在上面；後來發現弄錯了可以改
  const reals = (m: Incident) => m.steps.filter((s) => s.ref && s.real && !s.done).map((s) => s.ref!);
  const unreal = (m: Incident) => run(async () => {
    for (const r of reals(m)) await api("POST", "/api/secwatch/mark", { ...r, v: "false" });
  }, "好，改成誤報");
  // 三級說法：要處理（只有你能回答或動手）、看一下（沒有進來，有空看一眼）、不用處理（記錄用）
  const todo = d.stories.filter((m) => m.open && m.need !== "look"), look = d.stories.filter((m) => m.open && m.need === "look"), rest = d.stories.filter((m) => !m.open);
  const asks = decideCount(guard.s), bans = banCount(guard.s);
  const list = (side: Incident["side"], none: string) => {
    const l = rest.filter((m) => m.side === side);
    return l.length ? <More items={l} n={l.some((m) => m.key === focus) ? 99 : 8} what="件" render={(m) => <Row key={m.key} m={m} focus={m.key === focus} />} /> : <p className="px-4 py-4 text-sm text-muted-foreground sm:px-5">{none}</p>;
  };
  const full = (m: Incident) => (
    <li key={m.key} id={`s-${m.key}`} className="scroll-mt-28 space-y-4 px-4 py-4 sm:px-5">
      <h3 className="flex flex-wrap items-center gap-2 font-semibold"><RiskChip word={m.risk.word} level={m.risk.level} /><span className="min-w-0 break-words">{m.side === "out" ? <>{m.title}<span className="font-normal text-muted-foreground">・{m.who}</span></> : <>{m.who}：{m.title}</>}</span></h3>
      <Body m={m} />
      <div className="flex flex-wrap gap-2">
        {refs(m).length > 0 ? (
          <>{m.side === "in" && <Button size="sm" disabled={busy} onClick={() => mark(m, "mine")}>是我做的</Button>}<Button size="sm" variant="outline" disabled={busy} onClick={() => mark(m, "real")}>{m.side === "in" ? "不是我，真的有事" : "真的有這件事"}</Button><Button size="sm" variant="outline" disabled={busy} onClick={() => mark(m, "false")}>誤報</Button></>
        ) : <><Button size="sm" variant="outline" disabled={busy} onClick={() => run(() => api("POST", "/api/stories/close", { key: m.key, on: true }), "好，結案了")}>{m.need === "look" ? "看過了" : "處理好了"}</Button>{m.side === "in" && reals(m).length > 0 && <Button size="sm" variant="outline" disabled={busy} onClick={() => unreal(m)}>其實是誤報</Button>}</>}
      </div>
    </li>
  );

  return (
    <div className="space-y-5">
      <Stale err={err} retry={retry} />
      {asks + todo.length > 0 && (
        <Card title={NEED.do} note={`${asks + todo.length} 件`}>
          <ul className="divide-y"><GuardAsk g={guard} />{todo.map(full)}</ul>
        </Card>
      )}
      {look.length + bans > 0 && (
        <Card title={NEED.look} note={`${look.length + bans} 件・沒有進來，有空看一眼就好`}>
          <ul className="divide-y">{look.map(full)}<GuardBans g={guard} /></ul>
        </Card>
      )}
      {asks + todo.length + look.length + bans === 0 && !guard.s && <p className="rounded-xl border bg-card px-4 py-4 text-sm text-muted-foreground sm:px-5">{guard.err ? <>誰敲過家裡的 App 還沒讀到，所以不能說沒事。<button type="button" className="tap ml-1 text-primary hover:underline" onClick={() => { void guard.load(); }}>再試一次</button></> : "正在看有沒有事…"}</p>}
      {asks + todo.length + look.length + bans === 0 && guard.s && (
        <p className="flex items-center gap-2 rounded-xl border border-emerald-600/40 bg-emerald-50 px-4 py-4 font-semibold sm:px-5 dark:bg-emerald-500/10"><ShieldCheck className="size-5 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden />沒有{NEED.do}的事件</p>
      )}
      <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0">
        <Card title="外面來的" note={NEED.none}>
          {list("out", `${d.days} 天內沒有認真的攻擊。`)}
          <WhatIs>
            <p>這一頁只用三種說法。「要處理」：只有你能回答或動手的。「看一下」：沒有進來，有空看一眼就好。「不用處理」：記錄用。</p>
            <p>這裡都是外面的人在試：全部擋在門外，或只碰到誘餌，所以不用處理。要處理和看一下的，會放在這一頁最上面。</p>
            <p>同一個來源、或用同一套工具的幾個 IP 合成一件。試過你家真的入口的排前面；只猜密碼就走的合成一列；只敲門的不列，在「攻擊情報」看。看最近 {d.days} 天。</p>
            <p>風險分成高、中、低，高和中才會放到上面。看的是四件事：做到哪一步、是不是衝著你家、碰到的東西重不重要、擋下了沒。點開一件，每一條理由和分數都列在裡面。</p>
            <p>這裡的每一句都是照紀錄和固定的規則寫的，不是 AI 寫的。</p>
          </WhatIs>
        </Card>
        <Card title="家裡的" note={`${NEED.none}・處理過的、記錄用的`}>
          {list("in", `${d.days} 天內沒有。`)}
          <WhatIs><p>同一台裝置一天內的合成一件。每 5 分鐘也會比對一次：家裡任何一台（包括手機和電腦）主動連到攻擊過你家的 IP，馬上通知；只記對上的那一筆，其他連到哪裡不記。</p></WhatIs>
        </Card>
      </div>
      <Fold label="安全巡查的原始紀錄" hint="一筆一筆看，標真的或誤報"><SecEvents /></Fold>
      <Fold label="安全巡查的設定" hint="哪幾項要通知、要不要請 Claude 看"><SecWatchSettings extra={<GuardAi />} /></Fold>
    </div>
  );
}
