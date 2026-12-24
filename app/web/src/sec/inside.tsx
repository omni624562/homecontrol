import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Dev } from "@/sec/entity";
import { hhmm } from "@/sec/time";

// 家裡的誘餌（後端 sechub/inside.py、容器 lure）：假的 NAS，有人碰就知道是哪一台
interface Dev { who: string; name: string; ip: string; n: number; logins: number; ports: { port: number; label: string }[]; users: string[]; first: number; last: number; quiet: boolean }
interface Data { alive: boolean; since: number | null; learning: boolean; learn_until: number | null; devices: Dev[] }

export function InsideView() {
  const [d, setD] = useState<Data | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const load = () => api<Data>("GET", "/api/inside").then(setD).catch(() => {});
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);
  if (!d) return <div className="h-40 animate-pulse rounded-xl bg-muted" />;
  const quiet = async (x: Dev, on: boolean) => {
    setBusy(true);
    try {
      setD(await api<Data>("POST", "/api/inside/quiet", { who: x.who, on }));
      toast.success(on ? `好，${x.name} 只碰一下不再通知；想登入還是會` : "好，恢復通知");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-px overflow-hidden rounded-xl border bg-border [&>*]:rounded-none [&>*]:border-0">
      <section className="overflow-hidden rounded-xl border bg-card">
        <div className="flex items-start gap-3 px-5 py-4">
          <span className={cn("mt-2 size-2.5 shrink-0 rounded-full", d.alive ? "bg-emerald-600" : "bg-amber-500")} aria-hidden />
          <div>
            <h2 className="font-semibold">家裡的誘餌：{d.alive ? "假的 NAS 在等" : "假的 NAS 沒有回應"}</h2>
            <p className="text-sm text-muted-foreground">
              {!d.alive ? "可能停了。資安中心會繼續看，恢復就會接著記。" : d.learning ? `第一天先認識家裡的裝置（到 ${hhmm(d.learn_until)}）：只碰一下的只記錄，想登入或到處碰的馬上通知。` : "在家裡網路上叫 NAS-BACKUP（10.0.2.43）。平常沒有人該碰它，有人碰就馬上通知是哪一台。"}
            </p>
          </div>
        </div>
      </section>
      <section className="overflow-hidden rounded-xl border bg-card">
                {d.devices.length ? (
          <ul className="divide-y">
            {d.devices.map((x) => (
              <li key={x.who} className={cn("flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3", x.logins > 0 && "bg-red-50 dark:bg-red-500/10")}>
                <div className="min-w-0 flex-1 basis-60">
                  <p className="font-medium"><Dev name={x.name} />{x.name !== x.ip && <span className="ml-2 font-mono text-[13px] font-normal text-muted-foreground">{x.ip}</span>}</p>
                  <p className="text-sm text-muted-foreground">{x.ports.map((p) => `${p.label || "埠"} ${p.port}`).join("、")}・{x.n} 次・最近 {hhmm(x.last)}</p>
                  {x.logins > 0 && <p className="text-sm font-semibold text-red-700 dark:text-red-400">想登入 {x.logins} 次{x.users.some(Boolean) && `，帳號：${x.users.filter(Boolean).join("、")}`}</p>}
                </div>
                <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={() => quiet(x, !x.quiet)}>{x.quiet ? "恢復通知" : "這是正常的"}</Button>
              </li>
            ))}
          </ul>
        ) : <p className="px-5 py-4 text-sm text-muted-foreground">還沒有人碰過，這樣最好。</p>}
        <WhatIs>
          <p>家裡網路上有一台假的 NAS。沒有人會用到它，所以有裝置去碰它，多半是中毒的裝置在找下一個目標，或有人連進了你家的 Wi-Fi。</p>
          <p>有些 App（找投影、找印表機、掃描網路的工具）會把家裡每一台都碰一下。是你自己用的就按「這是正常的」。</p>
          <p>它只能回應、不能主動連線；密碼不會記下來，只記有沒有人輸入。</p>
        </WhatIs>
      </section>
    </div>
  );
}
