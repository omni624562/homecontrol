import { useEffect, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { More, WhatIs } from "@/components/sec-ui";
import { SecFootprint } from "@/components/sec-footprint";
import { SecWatchView } from "@/components/sec-watch";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { InsideView } from "@/sec/inside";
import { hhmm } from "@/sec/time";

// 資安中心 →「家裡的裝置」：不尋常的連線（習慣）、跟設備有關的警告、家裡的誘餌、開的埠和韌體、連到哪裡

interface Machine { mac: string; name: string; kind: string; label: string; sites: string[]; orgs: string[]; up_day: number | null; learned: boolean }
interface Ev { id: string; t: number; what: "site" | "org" | "port" | "upload"; names: string[]; ok?: boolean; site?: string; org?: string; country?: string | null; ip?: string; port?: number; why?: string; n?: number; blocked?: boolean; mb?: number; usual?: number }
interface Habits { machines: Machine[]; off: { mac: string; name: string }[]; events: Ev[]; learn_until: number | null }
interface Vuln { id: string; gear: string; model: string | null; product: string; name: string; desc: string; added: string; ransom: boolean; done: boolean }
interface Kev { at: number | null; total: number; gear: Vuln[]; pc: Vuln[]; old: number }

const say = (e: Ev) => {
  const place = e.country ? `（${e.country}）` : "";
  if (e.what === "site") return `第一次連到 ${e.site}${place}${e.blocked ? "，AdGuard 擋下了" : ""}`;
  if (e.what === "org") return `第一次連到 ${e.org}${place}，${e.ip} 的 ${e.port} 埠`;
  if (e.what === "port") return `往外連 ${e.ip}${place}的 ${e.port} 埠：${e.why}`;
  return `一天往外傳了 ${e.mb} MB，平常最多 ${e.usual} MB`;
};

export function Card({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="overflow-hidden rounded-xl border bg-card">
      <h2 className="border-b px-5 py-3 font-semibold">{title}{note && <span className="ml-2 text-sm font-normal text-muted-foreground">{note}</span>}</h2>
      {children}
    </section>
  );
}

function HabitsCard() {
  const [d, setD] = useState<Habits | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Habits>("GET", "/api/habits").then(setD).catch(() => {}); }, []);
  if (!d) return <div className="h-32 animate-pulse rounded-xl bg-muted" />;
  const post = async (path: string, body: object, ok: string) => {
    setBusy(true);
    try {
      setD(await api<Habits>("POST", path, body));
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const fresh = d.events.filter((e) => !e.ok);
  return (
    <Card title="不尋常的連線" note={`看 ${d.machines.length} 台機器`}>
      {fresh.length ? (
        <More items={fresh} n={5} what="筆" render={(e) => (
          <li key={e.id} className={cn("flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3", e.what === "port" && "bg-red-50 dark:bg-red-500/10")}>
            <div className="min-w-0 flex-1 basis-60">
              <p className="font-medium">{e.names.slice(0, 3).join("、")}{e.names.length > 3 && ` 等 ${e.names.length} 台`}<span className="ml-2 text-xs font-normal text-muted-foreground">{hhmm(e.t)}</span></p>
              <p className="text-sm break-words">{say(e)}</p>
            </div>
            <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={() => post("/api/habits/ok", { id: e.id }, "好，記成正常的")}>這是正常的</Button>
          </li>
        )} />
      ) : <p className="px-5 py-4 text-sm text-muted-foreground">沒有。每台機器都只連平常那幾個地方。</p>}
      {d.learn_until && <p className="border-t px-5 py-3 text-sm text-muted-foreground">查過的網址已經學會了；直接連哪裡、傳多少資料還在學，到 {hhmm(d.learn_until)}。挖礦、後門這類的埠現在就會通知。</p>}
      <details className="group border-t">
        <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3 text-sm font-medium hover:bg-muted/60 [&::-webkit-details-marker]:hidden"><ChevronRight className="size-4 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />每台平常連哪裡</summary>
        <ul className="divide-y border-t">
          {d.machines.map((m) => (
            <li key={m.mac} className="flex items-start gap-3 px-5 py-2.5 text-sm">
              <div className="min-w-0 flex-1">
                <p><span className="font-medium">{m.name}</span><span className="ml-2 text-xs text-muted-foreground">{m.label}{m.up_day != null && `・一天傳出約 ${m.up_day} MB`}</span></p>
                <p className="break-words text-muted-foreground">{m.sites.length ? m.sites.join("、") : m.orgs.length ? m.orgs.slice(0, 8).join("、") : "還沒看到它往外連"}</p>
              </div>
              <Button size="sm" variant="ghost" className="shrink-0 text-muted-foreground" disabled={busy} onClick={() => post("/api/habits/watch", { mac: m.mac, on: false }, `不看 ${m.name} 了，學到的也刪掉`)}>不要看</Button>
            </li>
          ))}
          {d.off.map((m) => <li key={m.mac} className="flex items-center gap-3 px-5 py-2.5 text-sm text-muted-foreground"><span className="flex-1">{m.name}（沒有在看）</span><Button size="sm" variant="ghost" disabled={busy} onClick={() => post("/api/habits/watch", { mac: m.mac, on: true }, "好，重新開始學")}>恢復</Button></li>)}
        </ul>
      </details>
      <WhatIs>
        <p>插座、攝影機這類的機器平常只連固定幾個地方。突然連到新的地方，可能是廠商更新，也可能是中毒了，所以會提醒。</p>
        <p>手機、筆電、平板、電視、電子書都不看：家人上什麼網站是隱私。樹莓派自己由「安全巡查」另外看。</p>
      </WhatIs>
    </Card>
  );
}

function KevCard() {
  const [d, setD] = useState<Kev | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Kev>("GET", "/api/kev").then(setD).catch(() => {}); }, []);
  if (!d) return <div className="h-32 animate-pulse rounded-xl bg-muted" />;
  const done = async (v: Vuln, on: boolean) => {
    setBusy(true);
    try { setD(await api<Kev>("POST", "/api/kev/done", { id: v.id, on })); } catch (e) { toast.error("沒有成功", { description: (e as Error).message }); } finally { setBusy(false); }
  };
  const by = (list: Vuln[]) => Object.entries(list.reduce<Record<string, Vuln[]>>((a, v) => { (a[v.gear] ||= []).push(v); return a; }, {}));
  const open = d.gear.filter((v) => !v.done), closed = d.gear.length - open.length;
  return (
    <Card title="跟你家設備有關的警告" note={d.at ? `${hhmm(d.at)} 查過` : "還沒查過"}>
      {open.length ? (
        <ul className="divide-y">
          {by(open).map(([gear, vs]) => (
            <li key={gear}>
              <details className="group" open={vs.some((v) => v.model)}>
                <summary className="flex cursor-pointer list-none items-center gap-3 px-5 py-3 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
                  <span className="min-w-0 flex-1"><span className="block font-medium">{gear}</span><span className="block text-sm text-muted-foreground">一年內 {vs.length} 個正在被攻擊的漏洞{vs.some((v) => v.model) ? `，有你家的型號 ${vs.find((v) => v.model)!.model}` : "，更新到最新版就好"}</span></span>
                </summary>
                <ul className="divide-y border-t bg-muted/30">
                  {vs.map((v) => (
                    <li key={v.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-5 py-3 text-sm">
                      <div className="min-w-0 flex-1 basis-60">
                        <p><a className="font-mono text-primary hover:underline" href={`https://nvd.nist.gov/vuln/detail/${v.id}`} target="_blank" rel="noreferrer">{v.id}</a><span className="ml-2 text-xs text-muted-foreground">{v.added} 列入{v.ransom && "・勒索軟體在用"}</span></p>
                        <p className="leading-relaxed text-muted-foreground">{v.desc}</p>
                      </div>
                      <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={() => done(v, true)}>處理好了</Button>
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          ))}
        </ul>
      ) : <p className="px-5 py-4 text-sm text-muted-foreground">{d.at ? "沒有需要處理的。" : "第一次查大約要等幾分鐘。"}</p>}
      {(d.pc.length > 0 || closed > 0) && (
        <p className="border-t px-5 py-3 text-sm text-muted-foreground">
          {d.pc.length > 0 && `最近 30 天：${by(d.pc).map(([g, v]) => `${g} ${v.length} 個`).join("、")}。這些開著自動更新就好，不會通知。`}{closed > 0 && `處理好的 ${closed} 個收起來了。`}
        </p>
      )}
      <WhatIs>
        <p>美國政府（CISA）整理的「真的有人在用來攻擊」的漏洞，現在有 {d.total.toLocaleString()} 個。每天對一次，只留你家有的設備；新的才通知，型號完全對上的是緊急。</p>
        <p>說明是英文原文。列出來不代表你家一定有問題：可能已經更新過了。</p>
      </WhatIs>
    </Card>
  );
}

export function Fold({ label, hint, children }: { label: string; hint: string; children: ReactNode }) {
  const [seen, setSeen] = useState(false);
  return (
    <details className="group overflow-hidden rounded-xl border bg-card" onToggle={(e) => { if ((e.target as HTMLDetailsElement).open) setSeen(true); }}>
      <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
        <span className="shrink-0 font-semibold">{label}</span><span className="min-w-0 truncate text-sm text-muted-foreground">{hint}</span>
      </summary>
      {seen && <div className="border-t bg-muted/40 p-3 sm:p-4">{children}</div>}
    </details>
  );
}

export function DevicesView() {
  return (
    <div className="space-y-5">
      <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0"><HabitsCard /><KevCard /></div>
      <InsideView />
      <Fold label="開的埠和韌體" hint="每台開了哪些埠、韌體版本、被擋上網的"><SecWatchView /></Fold>
      <Fold label="連到哪裡" hint="連線關係圖、每台的隱私標籤"><SecFootprint /></Fold>
    </div>
  );
}
