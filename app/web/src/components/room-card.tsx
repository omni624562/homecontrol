import { useState } from "react";
import { GripVertical, Loader2, Power } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { mdiIcon } from "@/components/icons";
import { PlugRow } from "@/components/plug-row";
import { CollapseBtn } from "@/components/collapse-btn";
import { useCollapsed } from "@/lib/collapse";
import { BatchConfirm, type BatchAsk } from "@/components/batch-confirm";
import { api } from "@/lib/api";
import { UNDO, guardedHits } from "@/lib/batch";
import { useHub } from "@/lib/hub";
import type { Plug, Room } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface Group extends Room {
  plugs: Plug[];
}

// handle：首頁拖拉排列時，標題列當握把（dnd-kit 的 ref、屬性、事件）
export interface DragHandle { ref: (el: HTMLElement | null) => void; props: React.HTMLAttributes<HTMLElement> }

export function RoomCard({ g, onOpen, onToggle, handle, className }: { g: Group; onOpen: (p: Plug) => void; onToggle: (p: Plug) => void; handle?: DragHandle; className?: string }) {
  const { isOn } = useHub();
  const [busy, setBusy] = useState(false);
  const [shut, toggleShut] = useCollapsed(`room:${g.id || "_none"}`);
  const Icon = mdiIcon(g.icon);
  const on = g.plugs.filter((p) => p.online && isOn(p));
  const canOff = on.some((p) => !p.keep_on);
  const canOn = g.plugs.some((p) => p.online && !isOn(p));

  const [ask, setAsk] = useState<BatchAsk | null>(null);
  const all = async (turnOn: boolean) => {
    setBusy(true);
    try {
      const res = await api<{ count: number }>("POST", turnOn ? "/api/on" : "/api/off", { room: g.id });
      // 做了什麼要講，按錯可以復原（跟「全部關閉」一樣）
      if (!res.count) toast(turnOn ? "沒有可以打開的插座" : "沒有開著的插座");
      else toast.success(`${g.name}：${turnOn ? "打開" : "關閉"}了 ${res.count} 個`, UNDO);
    } catch (err) {
      toast.error("沒有成功", { description: (err as Error).message });
    } finally {
      // 按鈕做完會原地從「全關」變成「全開」：多鎖 1 秒，連按兩下才不會變成整間又打開
      setTimeout(() => setBusy(false), 1000);
    }
  };
  // 這間有設了「開關前確認」的插座會被動到：先問一次
  const press = () => {
    const turnOn = !canOff;
    const hits = guardedHits(g.plugs, isOn, (p) => (turnOn ? (p.max_on_s ? null : true) : false));
    if (hits.length) setAsk({ title: `${g.name}${turnOn ? "全開" : "全關"}？`, plugs: hits, verb: turnOn ? "全開" : "全關", go: () => all(turnOn) });
    else all(turnOn);
  };

  return (
    <Card className={cn("mb-4 gap-0 overflow-hidden py-0 break-inside-avoid", className)}>
      <div ref={handle?.ref} {...handle?.props}
        className={cn("group/head relative flex items-center gap-3 bg-muted/60 px-4 py-3 dark:bg-muted/40", (!shut || on.length > 0) && "border-b", handle && "cursor-grab touch-none select-none active:cursor-grabbing focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring")}>
        {handle && <GripVertical aria-hidden className="absolute top-1/2 left-0.5 size-4 -translate-y-1/2 text-muted-foreground opacity-0 transition-opacity group-hover/head:opacity-100" />}
        <div className="flex size-9 items-center justify-center rounded-lg border bg-background text-foreground/70">
          <Icon className="size-5" />
        </div>
        <h2 className="text-lg font-bold tracking-tight">{g.name}</h2>
        <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium tabular-nums", on.length ? "bg-background text-foreground" : "bg-background text-muted-foreground")}>
          {on.length}／{g.plugs.length} 開著
        </span>
        {g.id && (canOff || canOn) && (
          <Button variant="outline" size="sm" className="ml-auto bg-background" disabled={busy} onClick={press}
            onPointerDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
            {busy ? <Loader2 className="animate-spin" /> : <Power />}
            {canOff ? "全關" : "全開"}
          </Button>
        )}
        <span className={cn(!(g.id && (canOff || canOn)) && "ml-auto")}><CollapseBtn shut={shut} onToggle={toggleShut} label={g.name} /></span>
      </div>
      {shut ? (
        on.length > 0 && <p className="truncate px-4 py-2.5 text-sm text-muted-foreground">開著：{on.map((p) => p.name).join("、")}</p>
      ) : (
        <div className="plug-list divide-y">
          {g.plugs.map((p) => (
            <PlugRow key={p.id} plug={p} onOpen={() => onOpen(p)} onToggle={() => onToggle(p)} />
          ))}
        </div>
      )}
      <BatchConfirm ask={ask} onClose={() => setAsk(null)} />
    </Card>
  );
}
