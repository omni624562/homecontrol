import { useState } from "react";
import { Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { LoadFail, Stale, Wait, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";
import { hhmm } from "@/sec/time";

// 證據保險箱（後端 sechub/vault.py）：加封條、複製到 NAS
interface Data {
  n: number; total: number; seal: string; wait: number; nas_at: number | null; nas_error: { t: number; why: string } | null;
  checked: { t: number; ok: boolean; days: number; bad: number; seal: boolean } | null; alarm: { t: number; name: string; why: string; seen?: number } | null;
  files: { day: string; name: string; size: number }[];
}
const size = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

export function VaultView() {
  const { d, set, err, retry } = useLoad<Data>("/api/vault", 60000);
  const [busy, setBusy] = useState(false);
  if (!d) return err ? <LoadFail retry={retry} /> : <Wait className="h-40" />;
  const check = async () => {
    setBusy(true);
    try {
      const r = await api<Data>("POST", "/api/vault/check");
      set(r);
      if (r.checked?.ok) toast.success("都對得起來，沒有被改過");
      else toast.error("有對不起來的，看下面的說明");
    } catch (e) {
      toast.error("沒有驗成", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const seen = async () => {
    setBusy(true);
    try {
      set(await api<Data>("POST", "/api/vault/seen"));
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const good = !d.nas_error && d.checked?.ok !== false;
  return (
    <div className="space-y-5">
      <Stale err={err} retry={retry} />
      <section className="overflow-hidden rounded-xl border bg-card">
        <div className="flex flex-wrap items-start gap-3 px-4 sm:px-5 py-4">
          <span className={cn("mt-2 size-2.5 shrink-0 rounded-full", good ? "bg-emerald-600" : "bg-amber-600")} aria-hidden />
          <div className="min-w-0 flex-1 basis-60">
            <h1 className="text-lg font-semibold">{d.total.toLocaleString()} 筆證據</h1>
            <p className="text-sm text-muted-foreground">{d.nas_at ? `${hhmm(d.nas_at)} 複製到 NAS` : "還沒複製過"}{d.wait > 0 ? `・還有 ${d.wait.toLocaleString()} 筆等著` : ""}{d.checked ? `・${hhmm(d.checked.t)} 驗過` : ""}</p>
            {d.nas_error && <p className="mt-1 text-sm text-amber-800 dark:text-amber-300">現在寫不進 NAS：{d.nas_error.why}。先存在樹莓派，恢復後會自動補。</p>}
            {d.alarm && <p className={cn("mt-1 text-sm", d.alarm.seen ? "text-muted-foreground" : "font-medium text-red-700 dark:text-red-400")}>{hhmm(d.alarm.t)} NAS 上的 {d.alarm.name} 被動過：{d.alarm.why}。已經另外寫一份完整的。{d.alarm.seen ? "（你看過了）" : <Button size="sm" variant="outline" className="ml-2 bg-background text-foreground" disabled={busy} onClick={seen}>我知道了</Button>}</p>}
          </div>
          <Button variant="outline" className="bg-background" disabled={busy} onClick={check}>{busy && <Loader2 className="animate-spin" />}現在檢查</Button>
        </div>
      </section>
      <section className="overflow-hidden rounded-xl border bg-card">
        <h2 className="border-b px-4 sm:px-5 py-3 font-semibold">NAS 上的檔案<span className="ml-2 text-sm font-normal text-muted-foreground">video／homecontrol-evidence</span></h2>
        {d.files.length ? (
          <ul className="divide-y">{d.files.map((f) => <li key={f.day} className="flex gap-3 px-4 sm:px-5 py-2.5 text-sm"><span className="min-w-0 flex-1 truncate font-mono text-[13px]">{f.name}</span><span className="shrink-0 tabular-nums text-muted-foreground">{size(f.size)}</span></li>)}</ul>
        ) : <p className="px-4 sm:px-5 py-4 text-sm text-muted-foreground">第一次複製大約要等 10 分鐘。</p>}
        <WhatIs>
          <p>入口的每一筆、安全巡查、兩個誘餌、你在這裡封鎖或解除什麼，都收在這裡，每 10 分鐘複製到 NAS。有人入侵樹莓派想刪掉紀錄時，NAS 上還有一份。</p>
          <p>每一筆都加了「封條」，而且跟上一筆扣在一起：改一筆，後面全部對不起來。每天清晨自動驗一次，也會比對 NAS 上最近 7 天的檔案，被改過或刪掉就馬上通知。</p>
          <p>樹莓派上留 90 天，NAS 上的不會自動刪。</p>
          <p className="break-all">現在的封條（報案時可以一起給）：<span className="font-mono text-xs">{d.seal}</span></p>
        </WhatIs>
      </section>
    </div>
  );
}
