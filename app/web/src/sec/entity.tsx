import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { Ban, ChevronRight, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Drawer, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from "@/components/ui/drawer";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { hhmm } from "@/sec/time";

// 資安中心：在任何地方點 IP 或裝置名稱，都打開同一個面板，把跟它有關的東西放在一起（後端 /api/entity）。
// 風險的標籤、理由、「做到哪一步」的橫條也放這裡，事件、攻擊情報、總覽共用

export type Target = { ip: string } | { dev: string };
let cur: Target | null = null;
const subs = new Set<() => void>();
const set = (t: Target | null) => { cur = t; subs.forEach((f) => f()); };
const inHistory = () => !!(history.state as { ent?: Target } | null)?.ent;
/** 打開（或關掉）面板。打開時在瀏覽器的紀錄多記一筆：手機按「返回」就是關掉面板，不是跳到上一頁、面板還蓋在上面。
 * 面板裡再點另一個 IP：換掉那一筆，不往上疊（不然要按好幾次返回才出得去）。 */
export function openEntity(t: Target | null) {
  if (t) {
    if (inHistory()) history.replaceState({ ent: t }, "");
    else history.pushState({ ent: t }, "");
  } else if (inHistory()) history.back();  // 接著的 popstate 會再關一次，沒關係
  set(t);
}
if (typeof window !== "undefined") {
  if (inHistory()) history.replaceState(null, "");  // 重新整理之後面板沒開：那一筆記號拿掉
  addEventListener("popstate", (e) => set((e.state as { ent?: Target } | null)?.ent ?? null));
}
const useTarget = () => useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => cur, () => null);

export interface Risk { score: number; level: "high" | "mid" | "low" | "info"; word: string; why: { pts: number; text: string }[] }
export interface Tech { id: string; stage: number; text: string; n: number; eg?: string }
export interface StoryRef { key: string; who: string; title: string; open: boolean; need?: Need; last: number; word: string; score: number; n_ips?: number }

// 要不要你動手：整個資安中心只用這三句（後端 sechub/story.py 的 NEED）。
// 要處理＝只有你能回答或動手；看一下＝沒有進來，有空看一眼就好；不用處理＝記錄用
export type Need = "do" | "look" | "none";
export const NEED: Record<Need, string> = { do: "要處理", look: "看一下", none: "不用處理" };
const NEED_TONE: Record<Need, string> = {
  do: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200", look: "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200", none: "bg-muted text-muted-foreground",
};
export function NeedChip({ need }: { need: Need }) {
  return <span className={cn("shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap", NEED_TONE[need])}>{NEED[need]}</span>;
}

const RISK: Record<Risk["level"], string> = {
  high: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200", mid: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200",
  low: "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200", info: "bg-muted text-muted-foreground",
};
const LEVEL_OF: Record<string, Risk["level"]> = { 高: "high", 中: "mid", 低: "low" };

/** 風險的標籤：只寫高／中／低。分數放在點開之後的理由那裡（跟總覽的「安全分數」方向相反，並排會搞混）。 */
export function RiskChip({ word, level }: { word: string; level?: Risk["level"] }) {
  return <span className={cn("shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap", RISK[level || LEVEL_OF[word] || "info"])}>{word}</span>;
}

/** 為什麼是這個分數：一條理由一行，加幾分、減幾分。 */
export function Why({ r }: { r: Risk }) {
  if (!r.why.length) return null;
  return (
    <ul className="space-y-1 text-sm">
      {r.why.map((w) => (
        <li key={w.text} className="flex gap-2">
          <span className={cn("w-8 shrink-0 text-right tabular-nums", w.pts < 0 ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground")}>{w.pts > 0 ? `+${w.pts}` : `−${-w.pts}`}</span>
          <span className="min-w-0 break-words">{w.text}</span>
        </li>
      ))}
    </ul>
  );
}

export const STAGES = ["找門", "試門", "看環境", "動手", "留後門", "拿來用"];
const STAGE_COLOR = ["bg-sky-500", "bg-sky-500", "bg-amber-500", "bg-orange-500", "bg-red-500", "bg-red-500"];

/** 攻擊的六步：做過的那幾步上顏色。 */
export function Stages({ reached }: { reached: boolean[] }) {
  const last = reached.lastIndexOf(true);
  return (
    <ol className="grid grid-cols-6 gap-1" aria-label={last >= 0 ? `做到第 ${last + 1} 步：${STAGES[last]}` : "還沒開始"}>
      {STAGES.map((s, i) => (
        <li key={s} className="min-w-0 text-center">
          <span className={cn("block h-1.5 rounded-full", reached[i] ? STAGE_COLOR[i] : "bg-muted")} />
          <span className={cn("mt-1 block truncate text-xs", reached[i] ? "font-medium" : "text-muted-foreground")}>{s}</span>
        </li>
      ))}
    </ol>
  );
}

/** 手法：照做到哪一步排，後面的在前。 */
export function TechList({ tech, eg }: { tech: Tech[]; eg?: boolean }) {
  return (
    <ul className="space-y-1.5 text-sm">
      {tech.map((t) => (
        <li key={t.id} className="flex gap-2">
          <span className="w-12 shrink-0 text-xs leading-5 text-muted-foreground">{STAGES[t.stage]}</span>
          <span className="min-w-0 flex-1 break-words">{t.text}{eg && t.eg && <code className="mt-0.5 block truncate rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground" title={t.eg}>{t.eg}</code>}</span>
        </li>
      ))}
    </ul>
  );
}

// tap：手機上把可以點的範圍上下各加大一點（index.css），字本身不變
const LINK = "tap underline decoration-dotted underline-offset-4 hover:text-primary focus-visible:text-primary focus-visible:outline-none";
const stop = (e: React.MouseEvent, t: Target) => { e.preventDefault(); e.stopPropagation(); openEntity(t); };

/** 一個外面的 IP：點了看它做過的所有事。 */
export function Ip({ ip, className }: { ip: string; className?: string }) {
  return <button type="button" onClick={(e) => stop(e, { ip })} className={cn("font-mono text-[13px]", LINK, className)}>{ip}</button>;
}

/** 家裡的一台裝置：點了看跟它有關的所有事。 */
export function Dev({ name, className }: { name: string; className?: string }) {
  return <button type="button" onClick={(e) => stop(e, { dev: name })} className={cn("text-left", LINK, className)}>{name}</button>;
}

interface IpData {
  kind: "ip"; ip: string; manual?: string | null; country: string | null; city: string | null; org: string | null; tags: string[]; blocked: string | null; pending?: boolean; can_block: boolean; block_note?: string | null; research: boolean; tool?: boolean;
  actor: { type: string; sure: string; why: string[] } | null; days: number; last: number | null; an: { stage: number; reached: boolean[]; intent: string[]; tech: Tech[] };
  knock: number[]; pairs: string[]; door: { n: number; paths: string[] } | null; stories: StoryRef[]; peers: string[]; linked: string[];
}
interface DevData {
  kind: "dev"; name: string; aka: string[]; ip: string | null; vendor: string | null; type: string | null; personal: boolean; stories: StoryRef[]; weak: string[];
  machine: { at: number | null; late: boolean; os: string; ver: string | null; checkup: { title: string; level: string; keep: boolean }[] } | null;
  versions: { text: string | null; new: { text: string; n: number; hot: string[] } | null }[]; vulns: { id: string; name: string; state: string; need: string | null }[];
  habits: { sites: number; orgs: number; learning: boolean; up_day: number | null } | null; lure: { n: number; logins: number; last: number } | null; hits: { n: number; last: number } | null;
}
const ACTOR: Record<string, string> = { batch: "批次程式", person: "像真人在操作", agent: "像 AI 在操作", hybrid: "程式加 AI", unknown: "" };

function useWide() {
  const [w, setW] = useState(() => matchMedia("(min-width: 768px)").matches);
  useEffect(() => {
    const mq = matchMedia("(min-width: 768px)");
    const on = () => setW(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return w;
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return <section><h3 className="mb-1.5 text-[13px] font-semibold text-muted-foreground">{title}</h3>{children}</section>;
}

function Stories({ list, go }: { list: StoryRef[]; go: (hash: string) => void }) {
  if (!list.length) return <p className="text-sm text-muted-foreground">最近 14 天沒有。</p>;
  return (
    <ul className="divide-y overflow-hidden rounded-lg border">
      {list.map((s) => (
        <li key={s.key}>
          <button type="button" onClick={() => go(`#story/${encodeURIComponent(s.key)}`)} className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-sm hover:bg-muted/60">
            <RiskChip word={s.word} />
            <span className="min-w-0 flex-1"><span className="block break-words">{s.title}</span><span className="block text-xs text-muted-foreground">{hhmm(s.last)}・{NEED[s.need ?? (s.open ? "look" : "none")]}</span></span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          </button>
        </li>
      ))}
    </ul>
  );
}

function IpBody({ d, go, reload }: { d: IpData; go: (hash: string) => void; reload: () => void }) {
  const [busy, setBusy] = useState(false);
  const unblock = async () => {
    setBusy(true);
    try {
      const r = await api<{ pending?: string[] }>("POST", "/api/routerfw/unblock", { net: d.ip });
      toast.success(r.pending?.includes(d.ip) ? "記下來了，正在叫路由器解除" : "解除了");
      reload();
    } catch (e) {
      toast.error("沒有解除", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const block = async () => {
    setBusy(true);
    try {
      const r = await api<{ pending?: string[] }>("POST", "/api/routerfw/block", { net: d.ip, why: "在資安中心看過它做的事" });
      toast.success(r.pending?.includes(d.ip) ? "記下來了，正在送到路由器" : "好，路由器封鎖它了", { description: "不會到期。要解除：再點這個 IP，或到「自動防禦」。", action: { label: "復原", onClick: () => { void unblock(); } } });
      reload();
    } catch (e) {
      toast.error("沒有封成", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {  // 還在送到路由器：好了就更新這一塊
    if (!d.pending) return;
    const t = setTimeout(reload, 3000);
    return () => clearTimeout(t);
  });
  const evidence = () => {
    try { sessionStorage.setItem("evidence-ip", d.ip); } catch { /* 無痕模式 */ }
    go("#vault");
    window.dispatchEvent(new CustomEvent("evidence-ip", { detail: d.ip }));  // 已經在「證據」那一頁時，網址不會變：直接叫它查
  };
  const who = d.actor && ACTOR[d.actor.type];
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <p className="flex flex-wrap gap-1.5 text-xs">
          {d.research && <span className="rounded-full bg-blue-100 px-2 py-0.5 text-blue-800 dark:bg-blue-500/15 dark:text-blue-200">登記是研究單位</span>}
          {d.tool && <span className="rounded-full bg-muted px-2 py-0.5" title="它在瀏覽器名稱裡自己寫的，誰都能寫：只當參考，不拿來判斷是不是攻擊">自稱是掃描工具</span>}
          {who && <span className="rounded-full bg-muted px-2 py-0.5">{who}</span>}
          {d.an.intent.map((x) => <span key={x} className="rounded-full bg-muted px-2 py-0.5">{x}</span>)}
          {d.days > 1 && <span className="rounded-full bg-muted px-2 py-0.5">{d.days} 天都來過</span>}
        </p>
        {d.blocked ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <p className="flex min-w-0 flex-1 basis-56 items-start gap-2"><ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden /><span>{d.pending ? `已經記下要封鎖（${d.blocked}），正在送到路由器…` : `路由器已經封鎖它（${d.blocked}），它連不到你家。`}只有誘餌還讓它碰，才看得到它想做什麼。{d.manual && d.manual !== d.ip && `要解除整段 ${d.manual}，到「自動防禦」。`}</span></p>
            {d.manual === d.ip && <Button size="sm" variant="outline" disabled={busy} onClick={unblock}>解除</Button>}
          </div>
        )
          : d.can_block ? <div className="flex flex-wrap items-center gap-3 text-sm"><span className="min-w-0 flex-1 basis-40 text-muted-foreground">{d.pending ? "正在叫路由器解除封鎖…" : "路由器還沒封鎖它。"}</span><Button size="sm" variant="outline" disabled={busy} onClick={block}><Ban />封鎖這個 IP</Button></div>
            : <p className="text-sm text-muted-foreground">{d.block_note ? `路由器沒有封鎖它。${d.block_note}` : "路由器沒有封鎖它（這個位址不能從這裡封：是公共服務、家人用過的，或還沒設定路由器）。"}</p>}
      </div>
      <Part title="做到哪一步"><Stages reached={d.an.reached} /></Part>
      <Part title="用了什麼手法"><TechList tech={d.an.tech} eg /></Part>
      {d.actor && d.actor.why.length > 0 && who && <Part title={`為什麼說它是${who}`}><p className="text-sm leading-relaxed">{d.actor.why.join("；")}。這只是「比較像」，不是證據。</p></Part>}
      {(d.knock.length > 0 || d.pairs.length > 0 || d.door) && (
        <Part title="它碰過的東西">
          <ul className="space-y-1 text-sm">
            {d.knock.length > 0 && <li>敲過路由器的埠：<span className="tabular-nums">{d.knock.slice(0, 16).join("、")}</span>{d.knock.length > 16 && ` 等 ${d.knock.length} 個`}</li>}
            {d.pairs.length > 0 && <li className="break-words">最常試的帳號／密碼：<span className="font-mono text-[13px]">{d.pairs.join("、")}</span></li>}
            {d.door && <li className="break-words">你家真的入口：{d.door.n} 次，都擋在門外{d.door.paths.length > 0 && <>（<span className="font-mono text-[13px]">{d.door.paths.join("、")}</span>）</>}</li>}
          </ul>
        </Part>
      )}
      {d.linked.length > 0 && <Part title="家裡連過它的裝置"><p className="flex flex-wrap gap-x-3 gap-y-2 text-sm font-medium text-red-700 dark:text-red-400">{d.linked.map((n) => <Dev key={n} name={n} />)}</p></Part>}
      <Part title="跟它有關的事"><Stories list={d.stories} go={go} /></Part>
      {d.peers.length > 0 && <Part title="同一套工具的其他 IP"><p className="flex flex-wrap gap-x-3 gap-y-2">{d.peers.map((p) => <Ip key={p} ip={p} />)}</p></Part>}
      {d.tags.length > 0 && <Part title="公開的黑名單"><p className="text-sm">{d.tags.join("、")}</p></Part>}
      <Button size="sm" variant="outline" onClick={evidence}>看它在你家入口留下的每一筆證據</Button>
    </div>
  );
}

function DevBody({ d, go }: { d: DevData; go: (hash: string) => void }) {
  const todo = d.machine?.checkup.filter((t) => !t.keep) || [];
  return (
    <div className="space-y-5">
      {d.weak.length > 0 && <Part title="它本來就有的弱點（出事的時候比較危險）"><ul className="list-disc space-y-1 pl-5 text-sm">{d.weak.map((w) => <li key={w}>{w}</li>)}</ul></Part>}
      <Part title="跟它有關的事"><Stories list={d.stories} go={go} /></Part>
      {d.machine && (
        <Part title="它自己的回報">
          <p className="text-sm">{d.machine.at ? `${hhmm(d.machine.at)} 回報過` : "還沒回報過"}{d.machine.late && "，超過一小時沒有消息"}{d.machine.ver && `・${d.machine.ver}`}</p>
          {todo.length > 0 && <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm">{todo.map((t) => <li key={t.title} className={cn(t.level === "low" && "text-muted-foreground")}>{t.title}</li>)}</ul>}
        </Part>
      )}
      {(d.versions.length > 0 || d.vulns.length > 0) && (
        <Part title="版本和漏洞">
          <ul className="space-y-1 text-sm">
            {d.versions.map((v, i) => <li key={i}>{v.text || "不知道版本"}{v.new && <span className="text-amber-800 dark:text-amber-300">・有新版 {v.new.text}{v.new.n > 0 && `，補了 ${v.new.n} 個漏洞`}</span>}</li>)}
            {d.vulns.map((v) => <li key={v.id + v.name} className={cn(v.state === "open" && "font-medium text-amber-800 dark:text-amber-300")}>{v.id}：{v.state === "open" ? `還沒修${v.need ? `，要 ${v.need} 以上` : ""}` : "看不出來修了沒，更新到最新版就好"}</li>)}
            {!d.vulns.length && d.versions.some((v) => v.text) && <li className="text-muted-foreground">正在被攻擊的漏洞：沒有對到它。</li>}
          </ul>
        </Part>
      )}
      {(d.habits || d.lure || d.hits) && (
        <Part title="它在網路上做的事">
          <ul className="space-y-1 text-sm">
            {d.habits && <li>平常連 {d.habits.sites + d.habits.orgs} 個地方{d.habits.up_day != null && `，一天往外傳約 ${d.habits.up_day} MB`}{d.habits.learning ? "（還在學它的習慣，這段時間連到新的地方不通知）" : "；連到新的地方會通知"}</li>}
            {d.lure && <li className={cn(d.lure.logins > 0 && "font-medium text-red-700 dark:text-red-400")}>碰過家裡的假 NAS {d.lure.n} 次{d.lure.logins > 0 && `，想登入 ${d.lure.logins} 次`}（最近 {hhmm(d.lure.last)}）</li>}
            {d.hits && <li className="font-medium text-amber-800 dark:text-amber-300">想連封鎖清單上的位址，被路由器擋下 {d.hits.n} 次（最近 {hhmm(d.hits.last)}）</li>}
          </ul>
        </Part>
      )}
      {d.personal && <p className="text-sm text-muted-foreground">這是個人的裝置：不看它平常上什麼網站、連去哪裡（隱私）。只有三種情況會記下那一筆：連到攻擊過你家的 IP、想連封鎖清單上的位址、碰了家裡的誘餌。</p>}
      {!location.hash.startsWith("#inside") && <Button size="sm" variant="outline" onClick={() => go("#inside")}>到「家裡的裝置」看全部</Button>}
    </div>
  );
}

/** 放在最外層一次：IP 或裝置的面板（電腦是對話框，手機是從下面滑上來）。 */
export function EntitySheet() {
  const t = useTarget();
  const wide = useWide();
  const [d, setD] = useState<IpData | DevData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [n, setN] = useState(0);
  const q = t ? ("ip" in t ? `ip=${encodeURIComponent(t.ip)}` : `dev=${encodeURIComponent(t.dev)}`) : null;
  useEffect(() => {
    setErr(null);
    if (!q) return;
    let live = true;
    api<IpData | DevData>("GET", `/api/entity?${q}`).then((r) => { if (live) setD(r); }).catch((e: Error) => { if (live) setErr(e.message); });
    return () => { live = false; };
  }, [q, n]);
  const close = () => { openEntity(null); setD(null); };
  const go = (hash: string) => {
    setD(null);
    if (inHistory()) { set(null); location.replace(hash); } else { set(null); location.hash = hash; }
  };
  const name = t ? ("ip" in t ? t.ip : t.dev) : "";
  const fresh = d && (d.kind === "ip" ? d.ip : d.name) === name ? d : null;
  const sub = fresh ? (fresh.kind === "ip" ? [fresh.country, fresh.city, fresh.org].filter(Boolean).join("・") || "查不到它在哪裡"
    : [fresh.type || (fresh.machine ? "電腦" : null), fresh.ip, fresh.aka.length ? `也叫 ${fresh.aka.join("、")}` : null].filter(Boolean).join("・") || "家裡的裝置") : "讀取中";
  const body = err && !fresh ? <p className="py-6 text-center text-sm text-muted-foreground">{err}<button type="button" className="tap ml-2 text-primary hover:underline" onClick={() => setN((x) => x + 1)}>再試一次</button></p> : !fresh ? <div className="h-40 animate-pulse rounded-xl bg-muted" />
    : fresh.kind === "ip" ? <IpBody d={fresh} go={go} reload={() => setN((x) => x + 1)} /> : <DevBody d={fresh} go={go} />;
  if (wide)
    return (
      <Dialog open={!!t} onOpenChange={(v) => { if (!v) close(); }}>
        <DialogContent className="flex max-h-[88vh] flex-col gap-0 overflow-hidden rounded-2xl p-0 sm:max-w-2xl">
          <DialogHeader className="shrink-0 border-b bg-muted/60 px-6 py-3.5 pr-14 text-left dark:bg-muted/40">
            <DialogTitle className={cn("text-lg break-all", t && "ip" in t && "font-mono")}>{name}</DialogTitle>
            <DialogDescription className="break-words">{sub}</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 min-w-0 flex-1 overflow-y-auto px-6 pt-4 pb-6">{body}</div>
        </DialogContent>
      </Dialog>
    );
  return (
    <Drawer open={!!t} onOpenChange={(v) => { if (!v) close(); }}>
      <DrawerContent className="max-h-[92vh]">
        <DrawerHeader className="border-b pt-2 pb-3 text-left">
          <DrawerTitle className={cn("text-lg break-all", t && "ip" in t && "font-mono")}>{name}</DrawerTitle>
          <DrawerDescription className="break-words">{sub}</DrawerDescription>
        </DrawerHeader>
        <div className="min-h-0 overflow-y-auto px-4 pt-3 pb-[max(1.5rem,env(safe-area-inset-bottom))]">{body}</div>
      </DrawerContent>
    </Drawer>
  );
}
