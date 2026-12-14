import { useEffect, useState } from "react";
import { Cctv } from "lucide-react";
import { SCard, SRow } from "@/components/settings-rows";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

// Jetson 主機：影像辨識、錄影機連得上嗎
export function JetsonCard() {
  const [v, setV] = useState<{ configured: boolean; ok?: boolean; error?: string | null; avg_ms?: number | null } | null>(null);
  const [r, setR] = useState<{ configured: boolean; ok?: boolean; error?: string | null } | null>(null);
  const [err, setErr] = useState(""); // 讀不到（例如這台沒有看攝影機的權限）：說明原因，不要一直顯示讀取中
  useEffect(() => {
    api<typeof v>("GET", "/api/vision").then(setV).catch((e) => setErr((e as Error).message));
    api<typeof r>("GET", "/api/recorder").then(setR).catch((e) => setErr((e as Error).message));
  }, []);
  if (err)
    return (
      <SCard id="s-jetson" icon={Cctv} title="Jetson 主機（GPU、錄影）">
        <SRow label="這台裝置看不到" hint={`${err}。這裡的狀態跟攝影機有關，只有「可以看攝影機」的裝置看得到；在已經有權限的裝置到「管理 → 裝置與權限」，把這台的「看攝影機」打開。`} />
      </SCard>
    );
  const dot = (ok?: boolean) => <span className={cn("size-3 rounded-full", ok ? "bg-emerald-500" : "bg-amber-500")} aria-hidden />;
  return (
    <SCard id="s-jetson" icon={Cctv} title="Jetson 主機（GPU、錄影）">
      <SRow label="影像辨識" hint={!v ? "讀取中…" : !v.configured ? "沒設定：只用樹莓派自己的模型" : v.ok ? `正常${v.avg_ms ? `・平均 ${v.avg_ms} 毫秒` : ""}` : `連不上${v.error ? `：${v.error}` : ""}`}>{v?.configured && dot(v.ok)}</SRow>
      <SRow label="錄影機" hint={!r ? "讀取中…" : !r.configured ? "沒設定" : r.ok ? "正常（保留天數在設定 → 攝影機與錄影）" : `連不上${r.error ? `：${r.error}` : ""}`}>{r?.configured && dot(r.ok)}</SRow>
    </SCard>
  );
}
