import { useCallback, useEffect, useRef, useState } from "react";
import { Download, FileSearch, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { SCard } from "@/components/settings-rows";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { Ip } from "@/sec/entity";
import { LoadFail, More, Wait, WhatIs } from "@/components/sec-ui";
import { EVIDENCE_KIND as KIND, whenFull as when } from "@/lib/sec-kinds";

// 安全頁：證據（後端 plughub/evidence.py）。外面每一筆連線永久存在 evidence.db，可以依 IP、日期查，下載 CSV 報案用

interface Row { t: number; ip: string; kind: string; path?: string; device?: string; method?: string; ua?: string; fp?: string; host?: string; extra?: Record<string, unknown> }
interface Data { n: number; first: number | null; ips: number; size: number; rows: Row[]; limit: number }

const size = (b: number) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

export function EvidenceView() {
  // 從地圖按某個 IP 過來：先帶好那個 IP
  const [ip, setIp] = useState(() => { try { const v = sessionStorage.getItem("evidence-ip") || ""; sessionStorage.removeItem("evidence-ip"); return v; } catch { return ""; } });
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [d, setD] = useState<Data | null>(null);
  const [asked, setAsked] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(false);
  const qs = useCallback(() => {
    const p = new URLSearchParams();
    if (ip.trim()) p.set("ip", ip.trim());
    if (from) p.set("from", from);
    if (to) p.set("to", to);
    return p.toString();
  }, [ip, from, to]);
  const seq = useRef(0);
  const load = useCallback(async () => {
    const my = ++seq.current;
    setBusy(true);
    try {
      const r = await api<Data>("GET", `/api/evidence?${qs()}`);
      if (my === seq.current) { setD(r); setErr(false); }
    } catch (e) {
      if (my === seq.current) { setErr(true); toast.error("沒有查到", { description: (e as Error).message }); }
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, [qs]);
  useEffect(() => {
    void load();
    // 第一次載入、或已經在這一頁時別的地方要求查某個 IP；其他時候按「查」才重查
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked]);
  useEffect(() => {
    // 人已經在這一頁：網址沒變，不會重新載入，所以另外聽這個事件
    const on = (e: Event) => {
      try { sessionStorage.removeItem("evidence-ip"); } catch { /* 無痕模式 */ }
      setIp(String((e as CustomEvent<string>).detail || ""));
      setFrom("");
      setTo("");
      setAsked((n) => n + 1);
    };
    window.addEventListener("evidence-ip", on);
    return () => window.removeEventListener("evidence-ip", on);
  }, []);
  if (!d) return err ? <LoadFail retry={() => { void load(); }} /> : <Wait className="h-24" />;

  return (
    <SCard icon={FileSearch} title="證據（每一筆都留著）">
      <div className="px-4 py-3 text-sm sm:px-5">
        {d.n ? <>從 {d.first ? when(d.first).split(" ")[0] : "—"} 開始，一共 {d.n} 筆、{d.ips} 個 IP・{size(d.size)}</> : "還沒有紀錄。"}
      </div>
      <div className="border-t pt-3">
        <form className="flex flex-wrap items-end gap-2 px-4 pb-3 sm:px-5" onSubmit={(e) => { e.preventDefault(); void load(); }}>
          <label className="grid min-w-36 flex-1 gap-1 text-xs text-muted-foreground">IP（可以寫 1.2.3.*）
            <Input value={ip} onChange={(e) => setIp(e.target.value)} placeholder="全部" inputMode="text" autoCapitalize="off" autoCorrect="off" />
          </label>
          <label className="grid gap-1 text-xs text-muted-foreground">從
            <Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label className="grid gap-1 text-xs text-muted-foreground">到
            <Input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
          <Button type="submit" variant="outline" disabled={busy}>{busy && <Loader2 className="animate-spin" />}查</Button>
          <Button asChild variant="outline">
            <a href={`/api/evidence.csv?${qs()}`} download="evidence.csv"><Download />CSV</a>
          </Button>
        </form>
        {d.rows.length ? (
          <More className="border-t" n={20} what="筆" items={d.rows} render={(r, i) => (
              <li key={`${r.t}-${i}`} className="px-4 py-1.5 text-xs sm:px-5">
                <div className="flex flex-wrap gap-x-2">
                  <span className="shrink-0 tabular-nums text-muted-foreground">{when(r.t)}</span>
                  <Ip ip={r.ip} />
                  <span className="font-medium">{r.device || KIND[r.kind] || r.kind}</span>
                </div>
                {(r.path || r.ua || r.extra) && (
                  <div className="truncate text-muted-foreground" title={[r.method, r.path, r.ua, r.extra && JSON.stringify(r.extra)].filter(Boolean).join(" ")}>
                    {r.method && `${r.method} `}{r.path}{r.ua && `・${r.ua}`}{r.extra && `・${JSON.stringify(r.extra)}`}
                  </div>
                )}
              </li>
          )} />
        ) : <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">沒有符合的紀錄。</p>}
        {d.rows.length >= d.limit && <p className="border-t px-4 py-2 text-xs text-muted-foreground sm:px-5">只列最新 {d.limit} 筆，全部請下載 CSV。</p>}
      </div>
      <WhatIs><p>從外面連進來的每一筆都永久存在樹莓派上（家裡和 VPN 的不記），每天跟著備份到 NAS。要報案或檢舉時，下載 CSV 交給警方或對方網路業者：時間是國際標準時間（UTC），有對方 IP、試了什麼網址、用什麼工具、在 App 的誘餌裡打的帳號密碼。</p></WhatIs>
    </SCard>
  );
}
