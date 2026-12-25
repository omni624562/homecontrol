import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { More, Wait, WhatIs } from "@/components/sec-ui";
import { SecFootprint } from "@/components/sec-footprint";
import { SecWatchView } from "@/components/sec-watch";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card, Fold } from "@/sec/card";
import { InsideView } from "@/sec/inside";
import { MachinesCard } from "@/sec/machines";
import { Dev } from "@/sec/entity";
import { hhmm } from "@/sec/time";

// 資安中心 →「家裡的裝置」：不尋常的連線（習慣）、跟設備有關的警告、家裡的誘餌、開的埠和韌體、連到哪裡

interface Machine { mac: string; name: string; kind: string; label: string; sites: string[]; orgs: string[]; up_day: number | null; learned: boolean }
interface Ev { id: string; t: number; what: "site" | "org" | "port" | "upload"; names: string[]; ok?: boolean; site?: string; org?: string; country?: string | null; ip?: string; port?: number; why?: string; n?: number; blocked?: boolean; mb?: number; usual?: number }
interface Habits { machines: Machine[]; off: { mac: string; name: string }[]; events: Ev[]; learn_until: number | null; learning: number }
interface Where { name: string; ver: string | null; state: "fixed" | "open" | "unknown" | "other"; need: string | null }
interface Host { name: string; model: string | null; text: string | null; src: "auto" | "typed" | null; t: number | null; mac: string | null; new: { text: string; n: number; hot: string[] } | null }
interface Vuln { id: string; gear: string; model: string | null; product: string; name: string; desc: string; added: string; ransom: boolean; done: boolean; where?: Where[] }
interface Kev { at: number | null; total: number; gear: Vuln[]; pc: Vuln[]; old: number; clear: number; hosts: Host[] }

const say = (e: Ev) => {
  const place = e.country ? `（${e.country}）` : "";
  if (e.what === "site") return `第一次連到 ${e.site}${place}${e.blocked ? "，AdGuard 擋下了" : ""}`;
  if (e.what === "org") return `第一次連到 ${e.org}${place}，${e.ip} 的 ${e.port} 埠`;
  if (e.what === "port") return `往外連 ${e.ip}${place}的 ${e.port} 埠：${e.why}`;
  return `一天往外傳了 ${e.mb} MB，平常最多 ${e.usual} MB`;
};

function HabitsCard() {
  const [d, setD] = useState<Habits | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Habits>("GET", "/api/habits").then(setD).catch(() => {}); }, []);
  if (!d) return <Wait className="h-32" />;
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
          <li key={e.id} className={cn("flex flex-wrap items-center gap-x-4 gap-y-2 px-4 sm:px-5 py-3", e.what === "port" && "bg-red-50 dark:bg-red-500/10")}>
            <div className="min-w-0 flex-1 basis-60">
              <p className="font-medium">{e.names.slice(0, 3).map((n, i) => <span key={n}>{i > 0 && "、"}<Dev name={n} /></span>)}{e.names.length > 3 && ` 等 ${e.names.length} 台`}<span className="ml-2 text-xs font-normal text-muted-foreground">{hhmm(e.t)}</span></p>
              <p className="text-sm break-words">{say(e)}</p>
            </div>
            <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={() => post("/api/habits/ok", { id: e.id }, "好，記成正常的")}>這是正常的</Button>
          </li>
        )} />
      ) : <p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">{d.learn_until ? "目前沒有要你看的。" : "沒有。每台機器都只連平常那幾個地方。"}</p>}
      {d.learn_until && <p className="border-t px-4 sm:px-5 py-3 text-sm text-muted-foreground">{d.machines.length} 台裡有 {d.learning} 台還在學它平常連哪裡，到 {hhmm(d.learn_until)}。這段時間連到新的地方只記在下面，不通知；挖礦、後門這類的埠，和封鎖清單上的位址，現在就會通知。</p>}
      <details className="group border-t">
        <summary className="flex cursor-pointer list-none items-center gap-2 px-4 sm:px-5 py-3 text-sm font-medium hover:bg-muted/60 [&::-webkit-details-marker]:hidden"><ChevronRight className="size-4 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />每台平常連哪裡</summary>
        <ul className="divide-y border-t">
          {d.machines.map((m) => (
            <li key={m.mac} className="flex items-start gap-3 px-4 sm:px-5 py-2.5 text-sm">
              <div className="min-w-0 flex-1">
                <p><Dev name={m.name} className="font-medium" /><span className="ml-2 text-xs text-muted-foreground">{m.label}{m.up_day != null && `・一天傳出約 ${m.up_day} MB`}</span></p>
                <p className="break-words text-muted-foreground">{m.sites.length ? m.sites.join("、") : m.orgs.length ? m.orgs.slice(0, 8).join("、") : "還沒看到它往外連"}</p>
              </div>
              <Button size="sm" variant="ghost" className="shrink-0 text-muted-foreground" disabled={busy} onClick={() => post("/api/habits/watch", { mac: m.mac, on: false }, `不看 ${m.name} 了，學到的也刪掉`)}>不要看</Button>
            </li>
          ))}
          {d.off.map((m) => <li key={m.mac} className="flex items-center gap-3 px-4 sm:px-5 py-2.5 text-sm text-muted-foreground"><span className="flex-1">{m.name}（沒有在看）</span><Button size="sm" variant="ghost" disabled={busy} onClick={() => post("/api/habits/watch", { mac: m.mac, on: true }, "好，重新開始學")}>恢復</Button></li>)}
        </ul>
      </details>
      <WhatIs>
        <p>插座、攝影機這類的機器平常只連固定幾個地方。突然連到新的地方，可能是廠商更新，也可能是中毒了，所以會提醒。</p>
        <p>手機、筆電、平板、電視、電子書都不看：家人上什麼網站是隱私。樹莓派自己由「安全巡查」另外看。</p>
      </WhatIs>
    </Card>
  );
}

function Versions({ hosts, onSaved }: { hosts: Host[]; onSaved: (d: Kev) => void }) {
  const [text, setText] = useState<Record<string, string>>({});
  const [edit, setEdit] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async (mac: string) => {
    setBusy(true);
    try { onSaved(await api<Kev>("POST", "/api/kev/version", { mac, text: text[mac] || "" })); setEdit(null); toast.success("好，記下來了"); } catch (e) { toast.error("沒有成功", { description: (e as Error).message }); } finally { setBusy(false); }
  };
  const fresh = hosts.filter((h) => h.new);
  const lost = hosts.filter((h) => !h.text);
  return (
    <details className="group border-t" open={fresh.length > 0 || lost.length > 0}>
      <summary className="flex cursor-pointer list-none items-center gap-2 px-4 sm:px-5 py-3 text-sm font-medium hover:bg-muted/60 [&::-webkit-details-marker]:hidden"><ChevronRight className="size-4 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />每台現在的版本{fresh.length > 0 && <span className="font-normal text-muted-foreground">{fresh.length} 台有新版</span>}</summary>
      <ul className="divide-y border-t">
        {hosts.map((h) => (
          <li key={h.mac || h.name} className="px-4 sm:px-5 py-2.5 text-sm">
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <p><Dev name={h.name} className="font-medium" />{h.model && h.model !== h.name && <span className="ml-2 text-xs text-muted-foreground">{h.model}</span>}</p>
                <p className="break-words text-muted-foreground">{h.text || "它不會自己說版本，要你填"}{h.src === "typed" && h.t && `（你 ${hhmm(h.t).split(" ")[0]} 填的，更新後要再填）`}</p>
                {h.new && <p className={cn("break-words", h.new.hot.length ? "font-medium text-red-700 dark:text-red-400" : "text-amber-800 dark:text-amber-300")}>有新版 {h.new.text}{h.new.n > 0 && `，補了 ${h.new.n} 個漏洞`}{h.new.hot.length > 0 && `，其中 ${h.new.hot.length} 個正在被攻擊（${h.new.hot.join("、")}）`}</p>}
              </div>
              {h.mac && h.src !== "auto" && edit !== h.mac && <Button size="sm" variant="outline" onClick={() => setEdit(h.mac)}>{h.text ? "改" : "填版本"}</Button>}
            </div>
            {h.mac && edit === h.mac && (
              <form className="mt-2 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void save(h.mac!); }}>
                <Input className="min-w-0 flex-1 basis-52" aria-label="DSM 版本" autoFocus value={text[h.mac] ?? ""} onChange={(e) => setText({ ...text, [h.mac!]: e.target.value })} placeholder="DSM 6.2.4-25556 Update 9" />
                <Button type="submit" size="sm" disabled={busy}>存</Button><Button type="button" size="sm" variant="ghost" onClick={() => setEdit(null)}>取消</Button>
                <p className="basis-full text-xs text-muted-foreground">在 NAS 的 控制台 → 資訊中心 看得到。</p>
              </form>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}

function KevCard() {
  const [d, setD] = useState<Kev | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Kev>("GET", "/api/kev").then(setD).catch(() => {}); }, []);
  if (!d) return <Wait className="h-32" />;
  const done = async (v: Vuln, on: boolean) => {
    setBusy(true);
    try {
      setD(await api<Kev>("POST", "/api/kev/done", { id: v.id, on }));
      // 按了那一筆就收起來、不再列：給一顆「復原」，按錯才救得回來
      if (on) toast.success(`好，${v.id} 收起來了`, { action: { label: "復原", onClick: () => { void done(v, false); } } });
      else toast.success(`${v.id} 放回來了`);
    } catch (e) { toast.error("沒有成功", { description: (e as Error).message }); } finally { setBusy(false); }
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
                <summary className="flex cursor-pointer list-none items-center gap-3 px-4 sm:px-5 py-3 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
                  <span className="min-w-0 flex-1"><span className="block font-medium">{gear}</span><span className="block text-sm text-muted-foreground">{vs.some((v) => v.where) ? `${vs.length} 個漏洞還要看：${[...new Set(vs.flatMap((v) => v.where || []).filter((w) => w.state === "open" || w.state === "unknown").map((w) => w.name))].join("、")}` : `一年內 ${vs.length} 個正在被攻擊的漏洞`}{vs.some((v) => v.where) ? "" : vs.some((v) => v.model) ? `，有你家的型號 ${vs.find((v) => v.model)!.model}` : "，更新到最新版就好"}</span></span>
                </summary>
                <ul className="divide-y border-t bg-muted/30">
                  {vs.map((v) => (
                    <li key={v.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 sm:px-5 py-3 text-sm">
                      <div className="min-w-0 flex-1 basis-60">
                        <p><a className="font-mono text-primary hover:underline" href={`https://nvd.nist.gov/vuln/detail/${v.id}`} target="_blank" rel="noreferrer">{v.id}</a><span className="ml-2 text-xs text-muted-foreground">{v.added} 列入{v.ransom && "・勒索軟體在用"}</span></p>
                        {v.where && <ul className="my-1 space-y-0.5">{v.where.map((w) => (
                          <li key={w.name} className={cn(w.state === "open" ? "font-medium text-amber-800 dark:text-amber-300" : "text-muted-foreground")}>
                            {w.name}：{w.state === "fixed" ? `修好了（${w.ver}）` : w.state === "other" ? "沒有列到這個型號" : w.state === "open" ? `還沒修，現在 ${w.ver}${w.need ? `，要 ${w.need} 以上` : "，這個系列還沒有修正"}` : `看不出來${w.ver ? `（${w.ver}）` : ""}，更新到最新版就好`}
                          </li>
                        ))}</ul>}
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
      ) : <p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">{d.at ? "沒有需要處理的。" : "第一次查大約要等幾分鐘。"}</p>}
      {(d.pc.length > 0 || closed > 0 || d.clear > 0) && (
        <p className="border-t px-4 sm:px-5 py-3 text-sm text-muted-foreground">
          {d.pc.length > 0 && `最近 30 天手機、電腦這類的新漏洞：${by(d.pc).map(([g, v]) => `${g} ${v.length} 個`).join("、")}。這些開著自動更新就好，不會通知。`}{d.clear > 0 && `另外有 ${d.clear} 個漏洞比對過版本，每台都修好了，沒有列出來。`}{closed > 0 && `你按過「處理好了」的 ${closed} 個漏洞收起來了。`}
        </p>
      )}
      {d.hosts.length > 0 && <Versions hosts={d.hosts} onSaved={setD} />}
      <WhatIs>
        <p>美國政府（CISA）整理的「真的有人在用來攻擊」的漏洞，現在有 {d.total.toLocaleString()} 個。每天對一次，只留你家有的設備；新的才通知，型號完全對上的是緊急。</p>
        <p>Linux、路由器、NAS 會自動比對：每台的版本對公開的「哪一版修好」，都修好的不列、也不通知。只看版本，看不出那個功能有沒有在用，所以列出來的不一定真的會中。攝影機、插座、交換器沒有比對。</p>
        <p>路由器裝的是 Asuswrt-Merlin，版本號碼跟原廠不一樣，所以看它的更新說明有沒有寫到那個漏洞；沒寫到就是「看不出來」。</p>
        <p>說明是英文原文。</p>
      </WhatIs>
    </Card>
  );
}

export function DevicesView() {
  return (
    <div className="space-y-5">
      <MachinesCard />
      <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0"><HabitsCard /><KevCard /></div>
      <InsideView />
      <Fold label="開的埠和韌體" hint="每台開了哪些埠、韌體版本、被擋上網的"><SecWatchView /></Fold>
      <Fold label="連到哪裡" hint="連線關係圖、每台的隱私標籤"><SecFootprint /></Fold>
    </div>
  );
}
