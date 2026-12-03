import { useCallback, useEffect, useState, type ReactNode } from "react";
import { CheckCircle2, ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { WatchData } from "@/components/net-watch";
import { api } from "@/lib/api";
import { useHub } from "@/lib/hub";
import { isRawName, netName, type NetData } from "@/lib/net";
import { cn } from "@/lib/utils";

// 首頁「要你做的事」：全站需要你動手的事放在一起；沒事就一行「一切正常」
// 網路監測、插座常斷線、新裝置還沒取名字、LINE 送不出去、備份失敗、路由器連不上

interface Todo { key: string; tone: "bad" | "warn" | "info"; title: string; why: string; act: ReactNode }
interface PlugHealth { id: string; name: string; drops: number; level: string; tip?: string }

const Go = ({ href, children }: { href: string; children: ReactNode }) => (
  <Button size="sm" variant="outline" asChild className="shrink-0 bg-background"><a href={href}>{children}</a></Button>
);

export function TodoCard() {
  const { state } = useHub();
  const [w, setW] = useState<WatchData | null>(null);
  const [plugs, setPlugs] = useState<PlugHealth[]>([]);
  const [net, setNet] = useState<NetData | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const configured = !!state?.router?.configured;
  const load = useCallback(() => {
    api<WatchData>("GET", "/api/netwatch").then(setW).catch(() => {});
    api<{ plugs: PlugHealth[] }>("GET", "/api/net/plug-health").then((d) => setPlugs(d.plugs || [])).catch(() => {});
    if (configured) api<NetData>("GET", "/api/net").then(setNet).catch(() => {});
  }, [configured]);
  useEffect(() => {
    load();
    const t = setInterval(load, 5 * 60000);
    return () => clearInterval(t);
  }, [load]);
  if (!state) return null;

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

  const todo: Todo[] = [];
  if (state.router?.configured && !state.router.ok) todo.push({ key: "router", tone: "bad", title: "路由器連不上", why: state.router.error || "看不到誰在家、家裡有哪些裝置", act: <Go href="#net">看看</Go> });
  if (state.notify?.error) todo.push({ key: "line", tone: "bad", title: "LINE 通知送不出去", why: state.notify.error, act: <Go href="#settings/s-notify">去設定</Go> });
  if (state.backup?.ok === false) todo.push({ key: "backup", tone: "bad", title: "備份失敗", why: "最近一次備份沒有成功", act: <Go href="#settings/s-sys">看細節</Go> });
  for (const c of (w?.checks || []).filter((x) => x.status !== "ok" && x.status !== "unknown")) {
    const act = (c.kind === "drift" && c.status === "drift") || (c.kind === "failed" && c.status === "bad")
      ? <Button size="sm" variant="outline" className="shrink-0 bg-background" disabled={busy === c.id} onClick={() => accept(c.id)}>{c.kind === "failed" ? "知道了" : "這是我改的"}</Button>
      : <Go href="#settings/s-net">看細節</Go>;
    todo.push({ key: c.id, tone: c.status === "bad" || c.status === "drift" ? "bad" : c.status === "info" ? "info" : "warn", title: c.label, why: c.detail, act });
  }
  for (const p of plugs.filter((x) => x.level === "bad").slice(0, 3))
    todo.push({ key: `plug-${p.id}`, tone: "info", title: `${p.name} 最近常斷線`, why: `30 天斷了 ${p.drops} 次${p.tip ? `。${p.tip}` : ""}`, act: <Go href="#settings/s-plughealth">看建議</Go> });
  const fresh = (net?.clients || []).filter((c) => c.online && !c.plug && !c.label && isRawName(c.name) && c.first && net!.now - c.first < 86400);
  if (fresh.length) todo.push({ key: "fresh", tone: "info", title: `${fresh.length} 台新裝置還沒取名字`, why: `第一次連上家裡的網路：${fresh.slice(0, 3).map((c) => netName(c)).join("、")}`, act: <Go href="#net">取名字</Go> });

  if (!todo.length)
    return (
      <div className="mb-4 flex items-center gap-2 px-1 text-sm text-muted-foreground">
        <CheckCircle2 className="size-4 text-emerald-600" />沒有要你處理的事
      </div>
    );
  const order = { bad: 0, warn: 1, info: 2 };
  todo.sort((a, b) => order[a.tone] - order[b.tone]);
  return (
    <Card className={cn("mb-4 gap-0 overflow-hidden py-0", todo.some((x) => x.tone !== "info") && "border-amber-300 dark:border-amber-500/40")}>
      <div className="flex items-center gap-2 border-b bg-muted/60 px-4 py-2.5 dark:bg-muted/40">
        <h2 className="flex-1 font-bold">要你做的事</h2>
        <span className="rounded-full bg-background px-2 text-sm tabular-nums text-muted-foreground">{todo.length}</span>
      </div>
      <ul className="divide-y">
        {todo.slice(0, 5).map((x) => (
          <li key={x.key} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
            <span className={cn("size-2.5 shrink-0 rounded-full", x.tone === "bad" ? "bg-red-500" : x.tone === "warn" ? "bg-amber-500" : "bg-slate-400")} aria-hidden />
            <div className="min-w-0 flex-1 basis-48">
              <div className="font-medium">{x.title}</div>
              <div className="text-sm leading-relaxed text-muted-foreground">{x.why}</div>
            </div>
            {x.act}
          </li>
        ))}
      </ul>
      {todo.length > 5 && (
        <a href="#settings/system" className="flex items-center gap-1 border-t px-4 py-2.5 text-sm text-muted-foreground hover:bg-muted/60">
          還有 {todo.length - 5} 件<ChevronRight className="size-4" />
        </a>
      )}
    </Card>
  );
}
