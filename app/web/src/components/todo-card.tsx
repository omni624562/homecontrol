import { useCallback, useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, Bell, BellOff, CheckCircle2, ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/responsive-sheet";
import type { WatchData } from "@/components/net-watch";
import type { GuardStats } from "@/components/guard-stats";
import { api } from "@/lib/api";
import { useHub } from "@/lib/hub";
import { isRawName, netName, type NetData } from "@/lib/net";
import { cn } from "@/lib/utils";

// 首頁右上角的鈴鐺「要你做的事」：全站需要你動手的事放在一起
// 網路監測、插座常斷線、新裝置還沒取名字、LINE 送不出去、備份失敗、路由器連不上、外面的連線（通行證可能外流、同一個單位一直來）
// 紅色（真的出事）另外在首頁放一行橫幅；其他只在鈴鐺裡
// 「先不用提醒」：30 天內不算進數字；變嚴重（例如憑證剩不到 7 天）或數字變大（斷更多次）就再出現

type Tone = "bad" | "warn" | "info";
export interface Todo { key: string; tone: Tone; title: string; why: string; act: ReactNode; n?: number; snoozable?: boolean }
interface PlugHealth { id: string; name: string; drops: number; level: string; tip?: string }
interface Snooze { tone: Tone; n: number; until: number }

const RANK: Record<Tone, number> = { info: 0, warn: 1, bad: 2 };

const Go = ({ href, children }: { href: string; children: ReactNode }) => (
  <Button size="sm" variant="outline" asChild className="shrink-0 bg-background"><a href={href}>{children}</a></Button>
);

export function useTodos() {
  const { state } = useHub();
  const [w, setW] = useState<WatchData | null>(null);
  const [plugs, setPlugs] = useState<PlugHealth[]>([]);
  const [net, setNet] = useState<NetData | null>(null);
  const [snooze, setSnooze] = useState<Record<string, Snooze>>({});
  const [guard, setGuard] = useState<GuardStats["alerts"]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const configured = !!state?.router?.configured;
  const load = useCallback(() => {
    api<WatchData>("GET", "/api/netwatch").then(setW).catch(() => {});
    api<{ plugs: PlugHealth[] }>("GET", "/api/net/plug-health").then((d) => setPlugs(d.plugs || [])).catch(() => {});
    api<GuardStats>("GET", "/api/guard/stats?days=1").then((d) => setGuard(d.alerts || [])).catch(() => {});
    api<{ items: Record<string, Snooze> }>("GET", "/api/todo/snooze").then((d) => setSnooze(d.items || {})).catch(() => {});
    if (configured) api<NetData>("GET", "/api/net").then(setNet).catch(() => {});
  }, [configured]);
  useEffect(() => {
    load();
    const t = setInterval(load, 5 * 60000);
    return () => clearInterval(t);
  }, [load]);

  const accept = async (id: string) => {
    setBusy(id);
    try {
      setW(await api<WatchData>("POST", "/api/netwatch/accept", { id }));
      toast.success("好，以後用現在的設定為準");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const mute = async (x: Todo, clear = false) => {
    try {
      const d = await api<{ items: Record<string, Snooze> }>("POST", "/api/todo/snooze", clear ? { key: x.key, clear: true } : { key: x.key, tone: x.tone, n: x.n || 0, days: 30 });
      setSnooze(d.items || {});
      if (!clear) toast.success("好，30 天內先不提醒", { description: "變嚴重的話會再出現" });
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    }
  };

  const all: Todo[] = [];
  if (state) {
    if (state.router?.configured && !state.router.ok) all.push({ key: "router", tone: "bad", title: "路由器連不上", why: state.router.error || "看不到誰在家、家裡有哪些裝置", act: <Go href="#net">看看</Go> });
    if (state.notify?.error) all.push({ key: "line", tone: "bad", title: "LINE 通知送不出去", why: state.notify.error, act: <Go href="#settings/s-notify">去設定</Go> });
    if (state.backup?.ok === false) all.push({ key: "backup", tone: "bad", title: "備份失敗", why: "最近一次備份沒有成功", act: <Go href="#settings/s-sys">看細節</Go> });
    for (const c of (w?.checks || []).filter((x) => x.status !== "ok" && x.status !== "unknown")) {
      const own = (c.kind === "drift" && c.status === "drift") || (c.kind === "failed" && c.status === "bad");
      const act = own
        ? <Button size="sm" variant="outline" className="shrink-0 bg-background" disabled={busy === c.id} onClick={() => accept(c.id)}>{c.kind === "failed" ? "知道了" : "這是我改的"}</Button>
        : <Go href="#settings/s-net">看細節</Go>;
      const tone: Tone = c.status === "bad" || c.status === "drift" ? "bad" : c.status === "info" ? "info" : "warn";
      all.push({ key: `nw-${c.id}`, tone, title: c.label, why: c.detail, act, snoozable: !own && tone !== "bad" });
    }
    for (const a of guard)
      all.push({ key: a.key, tone: a.tone, title: a.title, why: a.why, snoozable: a.tone !== "bad", act: <Go href="#settings/s-guard">看分析</Go> });
    for (const p of plugs.filter((x) => x.level === "bad"))
      all.push({ key: `plug-${p.id}`, tone: "info", n: p.drops, snoozable: true, title: `${p.name} 最近常斷線`, why: `30 天斷了 ${p.drops} 次${p.tip ? `。${p.tip}` : ""}`, act: <Go href="#settings/s-plughealth">看建議</Go> });
    const fresh = (net?.clients || []).filter((c) => c.online && !c.plug && !c.label && isRawName(c.name) && c.first && net!.now - c.first < 86400);
    if (fresh.length) all.push({ key: "fresh", tone: "info", n: fresh.length, snoozable: true, title: `${fresh.length} 台新裝置還沒取名字`, why: `第一次連上家裡的網路：${fresh.slice(0, 3).map((c) => netName(c)).join("、")}`, act: <Go href="#net">取名字</Go> });
  }
  all.sort((a, b) => RANK[b.tone] - RANK[a.tone]);
  const quiet = (x: Todo) => {
    const s = snooze[x.key];
    return !!s && !!x.snoozable && RANK[x.tone] <= RANK[s.tone] && (x.n || 0) <= s.n;
  };
  const todo = all.filter((x) => !quiet(x));
  const muted = all.filter(quiet);
  return { ready: !!state, todo, muted, mute };
}

export type Todos = ReturnType<typeof useTodos>;

// 標題列的鈴鐺：紅點＋數字（有真的出事）、灰色數字（一般提醒）、沒事只有鈴鐺
export function TodoBell({ t, open, onOpenChange }: { t: Todos; open: boolean; onOpenChange: (v: boolean) => void }) {
  const n = t.todo.length;
  const bad = t.todo.some((x) => x.tone === "bad");
  return (
    <>
      <Button variant="outline" className="relative h-9 rounded-full bg-background px-2.5" onClick={() => onOpenChange(true)}
        title={n ? `要你做的事：${n} 件` : "沒有要你處理的事"} aria-label={n ? `要你做的事 ${n} 件` : "要你做的事：沒有"}>
        <Bell />
        {n > 0 && (
          <span className={cn("absolute -top-1.5 -right-1.5 flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-xs font-bold tabular-nums",
            bad ? "bg-red-600 text-white" : "bg-muted-foreground/80 text-background")}>{n}</span>
        )}
      </Button>
      <Sheet open={open} onOpenChange={onOpenChange} icon={<Bell />} title="要你做的事" wide
        description={n ? "處理好或按「先不用提醒」就會從這裡消失" : undefined}>
        {!n ? (
          <div className="flex items-center gap-2 py-6 text-muted-foreground"><CheckCircle2 className="size-5 text-emerald-600" />沒有要你處理的事</div>
        ) : (
          <ul className="-mx-4 divide-y sm:-mx-5">
            {t.todo.map((x) => (
              <li key={x.key} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-5">
                <span className={cn("size-2.5 shrink-0 rounded-full", x.tone === "bad" ? "bg-red-500" : x.tone === "warn" ? "bg-amber-500" : "bg-slate-400")} aria-hidden />
                <div className="min-w-0 flex-1 basis-48">
                  <div className="font-medium">{x.title}</div>
                  <div className="text-sm leading-relaxed text-muted-foreground">{x.why}</div>
                </div>
                <div className="flex shrink-0 items-center gap-1.5" onClick={(e) => { if ((e.target as HTMLElement).closest("a")) onOpenChange(false); }}>
                  {x.snoozable && <Button size="sm" variant="ghost" className="text-muted-foreground" onClick={() => t.mute(x)}><BellOff />先不用提醒</Button>}
                  {x.act}
                </div>
              </li>
            ))}
          </ul>
        )}
        {t.muted.length > 0 && (
          <details className="mt-4 text-sm text-muted-foreground">
            <summary className="cursor-pointer select-none">先不提醒的 {t.muted.length} 件</summary>
            <ul className="mt-2 space-y-1.5">
              {t.muted.map((x) => (
                <li key={x.key} className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate">{x.title}</span>
                  <Button size="sm" variant="ghost" onClick={() => t.mute(x, true)}>恢復提醒</Button>
                </li>
              ))}
            </ul>
          </details>
        )}
      </Sheet>
    </>
  );
}

// 首頁一行橫幅：只有真的出事（紅色）才出現
export function TodoBanner({ t, onOpen }: { t: Todos; onOpen: () => void }) {
  const bad = t.todo.filter((x) => x.tone === "bad");
  if (!bad.length) return null;
  return (
    <button onClick={onOpen}
      className="mb-4 flex w-full items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-4 py-2.5 text-left text-red-800 transition-colors hover:bg-red-100 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-200 dark:hover:bg-red-500/15">
      <AlertTriangle className="size-4 shrink-0" />
      <span className="min-w-0 flex-1 truncate font-medium">{bad[0].title}{bad.length > 1 && <span className="font-normal">，還有 {bad.length - 1} 件</span>}</span>
      <ChevronRight className="size-4 shrink-0" />
    </button>
  );
}
