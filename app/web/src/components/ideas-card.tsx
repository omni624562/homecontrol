import { useEffect, useState } from "react";
import { Activity, CalendarClock, House, Lightbulb, Loader2, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { applyAction } from "@/lib/actions";
import { useLoad } from "@/lib/use-load";
import type { AskAction } from "@/lib/types";

type Idea = AskAction & { reason?: string; key: string };
interface IdeasInfo { configured: boolean; busy: boolean; t: number | null; items: Idea[]; error?: string | null }

const KIND: Record<string, [string, React.ElementType]> = { schedule: ["排程", CalendarClock], arrive: ["回家自動開", House], motion: ["動靜自動化", Activity] };

// 按了「重新看一次」的時候，上一次是什麼時候看的（null＝沒按）。放在外面：沒有建議時卡片會收起來，結果還是要講
const asked: { t: number | null } = { t: null };

// Claude 從習慣建議的自動化（每週日晚上更新）；有建議時取代原本的「建議的排程」
export function useIdeas() {
  const { d, set } = useLoad<IdeasInfo>("/api/ideas", (x) => (x?.busy ? 2500 : 0));
  useEffect(() => {
    if (!d || d.busy || asked.t === null) return;
    const before = asked.t;
    asked.t = null;
    if ((d.t || 0) === before) toast.error("沒有看完", { description: "可能剛好重新啟動，再按一次" });
    else if (d.error) toast.error("沒有成功", { description: d.error });
    else toast.success(d.items.length ? `看好了，有 ${d.items.length} 個建議` : "Claude 看過了，目前沒有明顯的規律可以自動化");
  }, [d]);
  return [d, set] as const;
}

export function IdeasCard({ info, setInfo, onCreated }: { info: IdeasInfo; setInfo: (i: IdeasInfo) => void; onCreated?: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const drop = async (x: Idea, what: "done" | "dismiss") => setInfo(await api<IdeasInfo>("POST", `/api/ideas/${encodeURIComponent(x.id)}/${what}`));
  const create = async (x: Idea) => {
    if (busy) return;
    setBusy(x.id);
    try {
      await applyAction(x);
      setInfo({ ...info, items: info.items.filter((y) => y.id !== x.id) }); // 已經建好了：下面那步沒成功也不要留著讓人再建一次
      await drop(x, "done").catch(() => undefined);
      toast.success("建立好了");
      onCreated?.();
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const dismiss = async (x: Idea) => {
    setBusy(x.id);
    try {
      await drop(x, "dismiss");
      toast.success("不會再建議這一條");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const refresh = async () => {
    setBusy("run");
    try {
      const r = await api<IdeasInfo>("POST", "/api/ideas/run");
      asked.t = info.t || 0;
      setInfo(r);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  return (
    <Card className="gap-0 overflow-hidden py-0">
      <div className="flex min-h-10 items-center gap-1.5 px-4 pt-3 pb-1 text-[13px] font-semibold text-muted-foreground sm:px-5">
        <Lightbulb className="size-[15px] shrink-0" aria-hidden="true" />
        <h2 className="min-w-0 flex-1">Claude 建議<span className="ml-1.5 font-normal">・每週日看過去 4 週的習慣</span></h2>
        <Badge variant="secondary">{info.items.length}</Badge>
      </div>
      <div className="divide-y px-4 sm:px-5">
        {info.items.map((x) => {
          const [kind, I] = KIND[x.kind] || ["", Lightbulb];
          return (
            <div key={x.id} className="flex flex-wrap items-center gap-3 py-3">
              <div className="min-w-0 flex-1 basis-56">
                <div className="flex items-center gap-1 text-xs text-muted-foreground"><I className="size-3.5" />{kind}</div>
                <div className="font-medium leading-relaxed">{x.label}</div>
                {x.reason && <div className="text-sm leading-relaxed text-muted-foreground">{x.reason}</div>}
              </div>
              <div className="flex gap-2">
                <Button variant="ghost" disabled={!!busy} onClick={() => dismiss(x)}>不要</Button>
                <Button disabled={!!busy} onClick={() => create(x)}>{busy === x.id && <Loader2 className="animate-spin" />}建立</Button>
              </div>
            </div>
          );
        })}
      </div>
      <p className="flex flex-wrap items-center gap-2 px-4 pt-1 pb-4 text-sm leading-relaxed text-muted-foreground sm:px-5">
        <span className="flex-1">按「不要」的同樣建議不會再出現。</span>
        <Button variant="ghost" size="sm" disabled={!!busy || info.busy} onClick={refresh}>
          {busy === "run" || info.busy ? <><Loader2 className="animate-spin" />Claude 正在看，大約半分鐘…</> : <><RefreshCw />重新看一次</>}
        </Button>
      </p>
    </Card>
  );
}
