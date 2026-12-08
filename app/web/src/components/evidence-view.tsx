import { useCallback, useEffect, useState } from "react";
import { Download, FileSearch } from "lucide-react";
import { SCard } from "@/components/settings-rows";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";

// 安全頁：證據（後端 plughub/evidence.py）。外面每一筆連線永久存在 evidence.db，可以依 IP、日期查，下載 CSV 報案用

interface Row { t: number; ip: string; kind: string; path?: string; device?: string; method?: string; ua?: string; fp?: string; host?: string; extra?: Record<string, unknown> }
interface Data { n: number; first: number | null; ips: number; size: number; rows: Row[]; limit: number }

const KIND: Record<string, string> = {
  bait: "踩誘餌", unknown: "沒通行證", probe: "亂猜網址", denied: "裝置沒核准", passkey: "指紋失敗", proof: "不是原本的瀏覽器", code: "驗證碼錯",
  link: "連結無效", ban: "封鎖", login: "家人登入", trap: "陷阱", cred: "試帳密", canary: "用假密碼", peek: "想拿內部程式", trip: "碰絆線",
};
const when = (t: number) => {
  const d = new Date(t * 1000);
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
};
const size = (b: number) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

export function EvidenceView() {
  const [ip, setIp] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [d, setD] = useState<Data | null>(null);
  const qs = useCallback(() => {
    const p = new URLSearchParams();
    if (ip.trim()) p.set("ip", ip.trim());
    if (from) p.set("from", from);
    if (to) p.set("to", to);
    return p.toString();
  }, [ip, from, to]);
  const load = useCallback(() => api<Data>("GET", `/api/evidence?${qs()}`).then(setD).catch(() => {}), [qs]);
  useEffect(() => {
    void load();
    // 只在第一次載入；之後按「查」才重查
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!d) return <div className="h-24 animate-pulse rounded-xl bg-muted" />;

  return (
    <SCard icon={FileSearch} title="證據（每一筆都留著）">
      <div className="px-4 py-3 text-sm sm:px-5">
        {d.n ? <>從 {d.first ? when(d.first).split(" ")[0] : "—"} 開始，一共 {d.n} 筆、{d.ips} 個 IP・{size(d.size)}</> : "還沒有紀錄。"}
      </div>
      <details className="border-t">
        <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">查紀錄、下載</summary>
        <form className="flex flex-wrap items-end gap-2 px-4 pb-3 sm:px-5" onSubmit={(e) => { e.preventDefault(); void load(); }}>
          <label className="grid min-w-36 flex-1 gap-1 text-xs text-muted-foreground">IP（可以寫 1.2.3.*）
            <Input value={ip} onChange={(e) => setIp(e.target.value)} placeholder="全部" inputMode="decimal" />
          </label>
          <label className="grid gap-1 text-xs text-muted-foreground">從
            <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label className="grid gap-1 text-xs text-muted-foreground">到
            <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
          <Button type="submit" variant="outline">查</Button>
          <Button asChild variant="outline">
            <a href={`/api/evidence.csv?${qs()}`} download="evidence.csv"><Download />CSV</a>
          </Button>
        </form>
        {d.rows.length ? (
          <ul className="divide-y border-t">
            {d.rows.map((r, i) => (
              <li key={`${r.t}-${i}`} className="px-4 py-1.5 text-xs sm:px-5">
                <div className="flex flex-wrap gap-x-2">
                  <span className="shrink-0 tabular-nums text-muted-foreground">{when(r.t)}</span>
                  <span className="tabular-nums">{r.ip}</span>
                  <span className="font-medium">{r.device || KIND[r.kind] || r.kind}</span>
                </div>
                {(r.path || r.ua || r.extra) && (
                  <div className="truncate text-muted-foreground" title={[r.method, r.path, r.ua, r.extra && JSON.stringify(r.extra)].filter(Boolean).join(" ")}>
                    {r.method && `${r.method} `}{r.path}{r.ua && `・${r.ua}`}{r.extra && `・${JSON.stringify(r.extra)}`}
                  </div>
                )}
              </li>
            ))}
          </ul>
        ) : <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">沒有符合的紀錄。</p>}
        {d.rows.length >= d.limit && <p className="border-t px-4 py-2 text-xs text-muted-foreground sm:px-5">只列最新 {d.limit} 筆，全部請下載 CSV。</p>}
      </details>
      <p className="border-t px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">
        從外面連進來的每一筆都永久存在樹莓派上（家裡和 VPN 的不記），每天跟著備份到 NAS。要報案或檢舉時，下載 CSV 交給警方或對方網路業者：時間是國際標準時間（UTC），有對方 IP、試了什麼網址、用什麼工具、在陷阱裡打的帳號密碼。
      </p>
    </SCard>
  );
}
