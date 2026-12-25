import { useCallback, useEffect, useState } from "react";
import { ChevronRight, Copy, Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Wait, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card } from "@/sec/card";
import { Dev, NEED, type Need } from "@/sec/entity";
import { hhmm } from "@/sec/time";

// 資安中心 →「家裡的裝置」→ 電腦和 Jetson（後端 sechub/machines.py）：每台自己回報，這裡沒有能登入它們的鑰匙

type Os = "windows" | "linux";
interface Ev { id: string; t: number; what: string; level: "high" | "mid" | "low"; text: string; ok?: boolean; gone?: number }
interface Facts {
  ver?: string | null; av?: { on: boolean | null; name: string | null; age: number | null } | null; fw?: { off: string[] } | null; rdp?: boolean | null;
  updates?: { last?: number | null; pending?: number; security?: number; reboot?: boolean } | null; ports?: string[] | null; admins?: string[] | null; users?: string[] | null; auto?: string[] | null;
  containers?: string[] | null; keys?: string[] | null; logins?: string[] | null; busy?: [string, string, number][] | null;
}
interface Tip { id: string; level: Ev["level"]; title: string; why: string; how: string; cmd: string | null; keep: boolean }
interface Machine { checkup: Tip[]; id: string; name: string; os: Os; at: number | null; late: boolean; events: Ev[]; facts: Facts }
interface Data { machines: Machine[] }
interface Added extends Data { file: string; text: string }

const isOpen = (e: Ev) => e.level !== "low" && !e.ok && !e.gone;
const needOf = (t: Tip): Need => (t.level === "high" ? "do" : t.level === "mid" ? "look" : "none");  // 健檢的三級，跟整個資安中心同一套說法
const cmd = (os: Os, what: string) => (os === "windows" ? `powershell -ExecutionPolicy Bypass -File "$HOME\\Downloads\\homesec.ps1" ${what}` : `python3 homesec.py ${what}`);

/** 一眼看的幾件事：[說法, 好不好]。沒讀到的不列。 */
function checks(m: Machine): [string, boolean][] {
  const f = m.facts, out: [string, boolean][] = [];
  if (f.av?.on != null) out.push([f.av.on ? "防毒開著" : "防毒沒有開", f.av.on]);
  if (f.fw) out.push(f.fw.off.length ? ["防火牆關著", false] : ["防火牆開著", true]);
  if (f.updates?.security != null) out.push(f.updates.security ? [`${f.updates.security} 個安全更新還沒裝`, false] : ["安全更新都裝了", true]);
  else if (f.updates?.last) out.push([`${hhmm(f.updates.last).split(" ")[0]} 裝過更新`, true]);
  if (f.updates?.reboot) out.push(["更新要重開機才生效", false]);
  if (f.rdp) out.push(["遠端桌面開著", m.checkup.some((t) => t.id === "rdp" && t.keep)]);
  return out;
}

const PORTY = ["winrm", "vnc", "telnet", "ftp", "docker", "db", "smb", "other"];  // 從樹莓派就看得出來關了沒；其他的要等電腦回報

function TipRow({ m, t, busy, post }: { m: Machine; t: Tip; busy: boolean; post: (path: string, body: object, ok: string) => void }) {
  const copy = () => { navigator.clipboard.writeText(t.cmd!).then(() => toast.success("複製好了")).catch(() => toast.error("複製不了，用選取的")); };
  return (
    <li>
      <details className="group/t">
        <summary className="flex cursor-pointer list-none items-center gap-2 py-2.5 pr-4 sm:pr-5 pl-10 text-sm hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
          <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open/t:rotate-90" aria-hidden />
          <span className={cn("min-w-0 flex-1 break-words", t.level !== "low" && "font-medium")}>{t.title}</span>
          <span className={cn("shrink-0 text-xs", t.level === "high" ? "font-semibold text-amber-800 dark:text-amber-300" : "text-muted-foreground")}>{NEED[needOf(t)]}</span>
        </summary>
        <div className="space-y-2 pr-4 sm:pr-5 pb-4 pl-16 text-sm leading-relaxed">
          <p className="text-muted-foreground">{t.why}</p>
          <p>{t.how}</p>
          {t.cmd && <div className="flex items-start gap-2"><code className="min-w-0 flex-1 rounded-md border bg-muted/40 px-3 py-2 text-[13px] break-all">{t.cmd}</code><Button size="icon" variant="outline" aria-label="複製指令" onClick={copy}><Copy /></Button></div>}
          <div className="flex flex-wrap gap-2 pt-1">
            {PORTY.includes(t.id) ? <Button size="sm" variant="outline" disabled={busy} onClick={() => post("/api/machines/recheck", { id: m.id }, "重新看過了")}>弄好了，再看一次</Button>
              : <span className="basis-full text-xs text-muted-foreground">弄好之後，等這台下次回報（{m.os === "windows" ? "一小時內" : "10 分鐘內"}）就會消失。</span>}
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => post("/api/machines/keep", { id: m.id, item: t.id, on: true }, "好，這項不再提")}>我要用，不要再提</Button>
          </div>
        </div>
      </details>
    </li>
  );
}

function Row({ m, busy, post }: { m: Machine; busy: boolean; post: (path: string, body: object, ok: string) => void }) {
  const f = m.facts, tips = m.checkup.filter((t) => !t.keep), kept = m.checkup.filter((t) => t.keep), open = m.events.filter(isOpen), old = m.events.filter((e) => !isOpen(e));
  const bad = !m.at || m.late || open.length > 0 || checks(m).some(([, ok]) => !ok);  // 那一列有黃色的字，點就不能是綠的
  const lists: [string, string[] | null | undefined][] = [["開的埠", f.ports?.map((p) => p.replace("tcp ", ""))], ["管理員", f.admins], ["能登入的帳號", f.users], ["SSH 登入過的", f.logins], ["免密碼登入的金鑰", f.keys], ["容器", f.containers],
    ["很忙的程式", f.busy?.map(([u, c, p]) => `${c}（${u}，${Math.round(p)}%）`)], ["會自己啟動的", f.auto]];
  return (
    <li>
      <details className="group/m">
        <summary className="flex cursor-pointer list-none items-start gap-3 px-4 sm:px-5 py-3 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
          <span className={cn("mt-2 size-2.5 shrink-0 rounded-full", bad ? "bg-amber-600" : "bg-emerald-600")} role="img" aria-label={bad ? NEED.look : "正常"} />
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2"><Dev name={m.name} className="min-w-0 truncate font-medium" /><span className="min-w-0 flex-1 truncate text-xs text-muted-foreground max-sm:invisible">{f.ver}</span><span className="shrink-0 text-xs tabular-nums text-muted-foreground">{m.at ? hhmm(m.at) : "還沒回報"}</span></span>
            <span className="block text-sm">
              {m.at ? checks(m).map(([t, ok], i) => <span key={t} className={ok ? "text-muted-foreground" : "font-medium text-amber-800 dark:text-amber-300"}>{i > 0 && "・"}{t}</span>) : <span className="text-muted-foreground">在那台電腦執行一次安裝指令，這裡就會出現。</span>}
            </span>
          </span>
          <ChevronRight className="mt-1 size-4 shrink-0 text-muted-foreground transition-transform group-open/m:rotate-90" aria-hidden />
        </summary>
        <div className="space-y-3 px-4 sm:px-5 pb-4 pl-10 text-sm">
          {old.length > 0 && <ul className="space-y-1 text-muted-foreground">{old.slice(0, 6).map((e) => <li key={e.id} className="break-words">{hhmm(e.t)} {e.text}{e.gone ? "（已經好了）" : e.ok ? "（處理好了）" : ""}</li>)}</ul>}
          {m.at && (
            <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[9rem_1fr]">
              {lists.filter(([, v]) => v?.length).map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="min-w-0 break-words max-sm:mb-1.5">{v!.slice(0, 30).join("、")}{v!.length > 30 && ` 等 ${v!.length} 個`}</dd></div>)}
            </dl>
          )}
          {kept.length > 0 && <ul className="space-y-1">{kept.map((t) => <li key={t.id} className="flex items-center gap-2 text-muted-foreground"><span className="min-w-0 flex-1">{t.title}（你說要用）</span><Button size="sm" variant="ghost" disabled={busy} onClick={() => post("/api/machines/keep", { id: m.id, item: t.id, on: false }, "好，再列出來")}>再列出來</Button></li>)}</ul>}
          <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => { const n = prompt("這台要叫什麼？", m.name)?.trim(); if (n && n !== m.name) post("/api/machines/rename", { id: m.id, name: n }, `好，改叫 ${n}`); }}>改名</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => { if (confirm(`不看 ${m.name} 了？記錄也會刪掉。那台電腦上的回報程式要另外拿掉（執行 remove）。`)) post("/api/machines/remove", { id: m.id }, "好，拿掉了"); }}>不看這台了</Button>
          </div>
        </div>
      </details>
      {open.length > 0 && (
        <ul className="divide-y border-t bg-amber-50 dark:bg-amber-500/10">
          {open.map((e) => (
            <li key={e.id} className={cn("flex flex-wrap items-center gap-x-4 gap-y-2 py-2.5 pr-4 sm:pr-5 pl-10 text-sm", e.level === "high" && "bg-red-50 dark:bg-red-500/10")}>
              <span className="min-w-0 flex-1 basis-60 break-words">{e.text}<span className="ml-2 text-xs text-muted-foreground">{hhmm(e.t)}</span></span>
              <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={() => post("/api/machines/ok", { id: m.id, event: e.id }, "好，記成處理好了")}>處理好了</Button>
            </li>
          ))}
        </ul>
      )}
      {tips.length > 0 && (
        <div className="border-t">
          <h3 className="pt-3 pr-4 sm:pr-5 pb-1 pl-10 text-sm font-semibold">健檢：{(["do", "look", "none"] as Need[]).map((k) => [k, tips.filter((t) => needOf(t) === k).length] as const).filter(([, n]) => n).map(([k, n]) => `${n} 件${NEED[k]}`).join("、")}</h3>
          <ul>{tips.map((t) => <TipRow key={t.id} m={m} t={t} busy={busy} post={post} />)}</ul>
        </div>
      )}
    </li>
  );
}

export function MachinesCard() {
  const [d, setD] = useState<Data | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState(false);
  const [name, setName] = useState("");
  const [os, setOs] = useState<Os>("windows");
  const [got, setGot] = useState<{ name: string; os: Os } | null>(null);
  const load = useCallback(() => api<Data>("GET", "/api/machines").then(setD).catch(() => {}), []);
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [load]);
  if (!d) return <Wait className="h-32" />;
  const act = async (f: () => Promise<void>) => {
    setBusy(true);
    try { await f(); } catch (e) { toast.error("沒有成功", { description: (e as Error).message }); } finally { setBusy(false); }
  };
  const post = (path: string, body: object, ok: string) => { void act(async () => { setD(await api<Data>("POST", path, body)); toast.success(ok); }); };
  const add = () => act(async () => {
    const r = await api<Added>("POST", "/api/machines/add", { name, os });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([r.text], { type: "application/octet-stream" }));
    a.download = r.file;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    setD(r);
    setGot({ name, os });
    setName("");
    setForm(false);
  });
  return (
    <Card title="電腦和 Jetson" note={d.machines.length ? `${d.machines.length} 台` : undefined} action={<Button size="sm" variant="outline" className="bg-background" aria-expanded={form} onClick={() => { setForm(!form); setGot(null); }}><Plus />加一台</Button>}>
      {form && (
        <form className="flex flex-wrap items-end gap-3 border-b px-4 sm:px-5 py-4" onSubmit={(e) => { e.preventDefault(); void add(); }}>
          <label className="grid min-w-0 flex-1 basis-48 gap-1 text-sm">這台叫什麼<Input value={name} maxLength={30} onChange={(e) => setName(e.target.value)} placeholder="例如 ERIC 筆電" /></label>
          <div className="flex rounded-lg border p-0.5" role="group" aria-label="哪一種">
            {([["windows", "Windows"], ["linux", "Linux"]] as [Os, string][]).map(([k, t]) => <button key={k} type="button" aria-pressed={os === k} onClick={() => setOs(k)} className={cn("rounded-md px-3 py-1.5 text-sm", os === k ? "bg-foreground font-semibold text-background" : "text-muted-foreground")}>{t}</button>)}
          </div>
          <Button type="submit" disabled={busy || !name.trim()}><Download />下載回報程式</Button>
          <p className="basis-full text-sm text-muted-foreground">在要看的那台電腦上打開這一頁再下載最方便。每台要各自下載一份。</p>
        </form>
      )}
      {got && (
        <div className="space-y-2 border-b bg-muted/40 px-4 sm:px-5 py-4 text-sm">
          <p className="font-medium">下載好了。在「{got.name}」上{got.os === "windows" ? "打開 PowerShell（不用系統管理員）" : "打開終端機，到下載的資料夾"}，貼上這行：</p>
          <code className="block overflow-x-auto rounded-md border bg-background px-3 py-2 text-[13px] whitespace-nowrap">{cmd(got.os, "install")}</code>
          <p className="text-muted-foreground">想先看會送什麼，把最後的 install 換成 show；以後要拿掉就換成 remove。檔案裡有這台專用的密碼，裝好就把它刪掉，不要傳給別人。</p>
        </div>
      )}
      {d.machines.length ? <ul className="divide-y">{d.machines.map((m) => <Row key={m.id} m={m} busy={busy} post={post} />)}</ul>
        : <p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">還沒有。按「加一台」，它就會自己回報防毒、更新、開了哪些埠。</p>}
      <WhatIs>
        <p>每台電腦自己把狀況送過來：Linux 每 10 分鐘，Windows 每小時。這裡沒有能登入那些電腦的鑰匙，也不能叫它們做事，所以資安中心就算被闖進來，也進不了家裡的電腦。</p>
        <p>會送：防毒、防火牆、更新、開的埠、帳號名稱、會自己啟動的程式名稱、防毒抓到的病毒名稱。不會送：檔案、瀏覽紀錄、螢幕、密碼；Windows 也不送正在用什麼程式。</p>
        <p>健檢：看本來就開著的危險東西。埠會從樹莓派真的連連看，別台連得到才列；弄好就自己消失。</p>
        <p>其他的，第一次回報當成平常的樣子，之後多出來的才提醒。限制：如果電腦已經被人完全控制，它也可以說謊，所以路由器那邊的檢查照樣在做。</p>
      </WhatIs>
    </Card>
  );
}
