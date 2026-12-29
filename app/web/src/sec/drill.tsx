import { useRef, useState } from "react";
import { Check, ChevronRight, Loader2, Minus, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { LoadFail, Wait, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";
import { Card } from "@/sec/card";
import { LESSONS, type Facts, type Lesson } from "@/sec/lessons";
import { hhmm } from "@/sec/time";

// 資安中心 →「練習」：每月演習（後端 sechub/drill.py，真的去碰每個偵測器）和一分鐘小課

interface Run { t: number; rows: { key: string; label: string; ok: boolean | null; text: string }[]; seen: boolean | null }
interface Data { busy: boolean; runs: Run[]; lessons: Record<string, number>; facts: Facts }

function Study({ l, facts, done, onDone }: { l: Lesson; facts: Facts; done: boolean; onDone: () => void }) {
  const [pick, setPick] = useState<number | null>(null);
  const real = l.real?.(facts);
  return (
    <div className="space-y-4 px-4 sm:px-5 py-4 text-[15px] leading-relaxed">
      {l.text.map((t) => <p key={t}>{t}</p>)}
      {real && <p className="rounded-lg bg-muted px-4 py-3">{real}</p>}
      <div><h4 className="mb-1 font-semibold">你可以做的</h4><ul className="list-disc space-y-1 pl-5">{l.do.map((t) => <li key={t}>{t}</li>)}</ul></div>
      <div>
        <h4 className="mb-2 font-semibold">{l.q}</h4>
        <div className="grid gap-2">
          {l.options.map((o, i) => {
            const right = pick !== null && i === l.answer, wrong = pick === i && i !== l.answer;
            return (
              <button key={o} type="button" aria-pressed={pick === i} onClick={() => { setPick(i); if (i === l.answer && !done) onDone(); }}
                className={cn("flex min-h-11 items-center gap-2 rounded-lg border px-4 py-2 text-left", right ? "border-emerald-600 bg-emerald-50 dark:bg-emerald-500/10" : wrong ? "border-red-600 bg-red-50 dark:bg-red-500/10" : "hover:bg-muted/60")}>
                <span className="flex-1">{o}</span>{right && <Check className="size-4 text-emerald-700 dark:text-emerald-400" aria-label="對" />}{wrong && <X className="size-4 text-red-700 dark:text-red-400" aria-label="不對" />}
              </button>
            );
          })}
        </div>
        {pick !== null && <p className="mt-2" role="status">{pick === l.answer ? "對。" : "再想一下："}{l.why}</p>}
      </div>
    </div>
  );
}

export function DrillView() {
  const { d, set: setD, err, retry } = useLoad<Data>("/api/drill");
  const [busy, setBusy] = useState(false);
  const [pick, setCur] = useState<string | null>(null);
  const first = useRef<string | null>(null);  // 答對之後留在同一課，不要馬上跳走
  if (!d) return err ? <LoadFail retry={retry} /> : <Wait className="h-48" />;
  first.current ??= (LESSONS.find((l) => !d.lessons[l.id]) || LESSONS[0]).id;
  const cur = pick ?? first.current;
  const post = async (path: string, body: object, ok?: string) => {
    setBusy(true);
    try {
      setD(await api<Data>("POST", path, body));
      if (ok) toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const run = d.runs[0];
  const lesson = LESSONS.find((l) => l.id === cur) || LESSONS[0];
  const n = LESSONS.filter((l) => d.lessons[l.id]).length;
  const sum = (r: Run) => { const bad = r.rows.filter((x) => x.ok === false).length; return bad ? `${bad} 項沒過` : r.seen === false ? "手機沒收到通知" : "都過了"; };
  return (
    <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0">
      <Card title="每月演習" note={run ? `${hhmm(run.t)}・${sum(run)}` : "還沒做過"}
        action={<Button size="sm" variant="outline" className="bg-background" disabled={busy || d.busy} onClick={() => post("/api/drill/run", {}, "演習做完了")}>{busy || d.busy ? <><Loader2 className="animate-spin" />演習中</> : "現在做一次"}</Button>}>
        {run ? (
          <ul className="divide-y">
            {run.rows.map((r) => (
              <li key={r.key} className="flex items-start gap-3 px-4 sm:px-5 py-3 text-sm">
                {r.ok ? <Check className="mt-0.5 size-4 shrink-0 text-emerald-700 dark:text-emerald-400" aria-label="過了" /> : r.ok === false ? <X className="mt-0.5 size-4 shrink-0 text-red-700 dark:text-red-400" aria-label="沒過" /> : <Minus className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-label="沒試" />}
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{r.label}</p>
                  <p className={cn("break-words", r.ok === false ? "text-red-700 dark:text-red-400" : "text-muted-foreground")}>{r.text}</p>
                  {r.key === "notify" && r.ok && (run.seen === null ? (
                    <div className="mt-2 flex flex-wrap items-center gap-2"><span>手機有收到「演習：這是測試通知」嗎？</span><Button size="sm" variant="outline" disabled={busy} onClick={() => post("/api/drill/seen", { t: run.t, ok: true }, "好，通知是通的")}>有收到</Button><Button size="sm" variant="outline" disabled={busy} onClick={() => post("/api/drill/seen", { t: run.t, ok: false })}>沒有</Button></div>
                  ) : <p>{run.seen ? "你說手機有收到。" : "你說手機沒收到：到家庭中控的「設定」看通知有沒有開。"}</p>)}
                </div>
              </li>
            ))}
          </ul>
        ) : <p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">按「現在做一次」，大約半分鐘。之後每個月 1 號晚上 8 點自己做。</p>}
        {d.runs.length > 1 && (
          <details className="group border-t">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 sm:px-5 py-3 text-sm font-medium hover:bg-muted/60 [&::-webkit-details-marker]:hidden"><ChevronRight className="size-4 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />以前的</summary>
            <ul className="divide-y border-t">{d.runs.slice(1).map((r) => <li key={r.t} className="flex gap-3 px-4 sm:px-5 py-2.5 text-sm"><span className="tabular-nums text-muted-foreground">{hhmm(r.t)}</span>{sum(r)}</li>)}</ul>
          </details>
        )}
        <WhatIs><p>真的去碰一下每個偵測器，看它有沒有反應，再發一則測試通知到手機。只碰自己家的東西，外面只連一次公共 DNS（1.1.1.1），不碰攻擊者。演習的紀錄不算事件。有一項沒過會通知。</p></WhatIs>
      </Card>
      <Card title="一分鐘小課" note={`學了 ${n}／${LESSONS.length}`}>
        <h3 className="px-4 sm:px-5 pt-4 text-lg font-bold">{lesson.title}</h3>
        <Study key={lesson.id} l={lesson} facts={d.facts} done={!!d.lessons[lesson.id]} onDone={() => post("/api/drill/lesson", { id: lesson.id, on: true })} />
        <ul className="divide-y border-t">
          {LESSONS.map((l) => (
            <li key={l.id}>
              <button type="button" aria-current={l.id === lesson.id} onClick={() => setCur(l.id)} className={cn("flex min-h-11 w-full items-center gap-3 px-4 sm:px-5 py-2 text-left text-sm hover:bg-muted/60", l.id === lesson.id && "bg-muted/70 font-semibold")}>
                <span className="flex-1">{l.title}</span>{d.lessons[l.id] && <Check className="size-4 text-emerald-700 dark:text-emerald-400" aria-label="學過了" />}
              </button>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
