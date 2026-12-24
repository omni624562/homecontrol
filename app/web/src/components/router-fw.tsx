import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { Ip } from "@/sec/entity";

// 安全頁 →「自動防禦」：路由器上自動擋的東西（App 每 6 小時更新清單；Claude 判定是真的攻擊會馬上加）
interface Fw {
  tw: number; tw_at: number | null; spam: number; pushed_at: number | null; error: string | null;
  counts: { block_in?: number; block_out?: number; geo?: number; jetson?: number } | null;
  counts_since?: number | null; counts_at?: number | null; counts_hours?: number | null;
  n_tw?: number | null; n_block?: number | null; n_attack?: number | null;
  ai_block: { ip: string; t: number; why: string }[]; ai_allow: string[]; manual?: { net: string; t: number; why: string }[];
  feeds?: Record<string, { n: number; at: number | null; label: string }>; nets24?: string[];
  hits?: { t: number; what: "out" | "jet"; mac: string | null; src: string; dst: string; port: number | null; proto: string }[];
}
const when = (t?: number | null) => {
  if (!t) return "還沒有";
  const d = new Date(t * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

export function RouterFw() {
  const [d, setD] = useState<Fw | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<Fw>("GET", "/api/routerfw").then(setD).catch(() => {}); }, []);
  if (!d) return <div className="h-32 animate-pulse rounded-xl bg-muted" />;
  const run = async (fn: () => Promise<Fw>, ok: string) => {
    setBusy(true);
    try {
      setD(await fn());
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const c = d.counts || {};
  const rows: [string, string, number | undefined][] = [
    ["App 只讓台灣的 IP 連", d.n_tw ? `台灣清單 ${d.n_tw} 段（${when(d.tw_at)} 更新，每週一次）；家人用過的 IP 一定放行` : "台灣清單還沒抓到，這一項先沒開", c.geo],
    ["封鎖已知的攻擊來源", `${d.n_block ?? 0} 筆：公開的壞名單 ${d.spam} 段${Object.values(d.feeds || {}).map((f) => `、${f.label} ${f.n} 個`).join("")}、${d.nets24?.length ? `好幾個攻擊者來自的整段 ${d.nets24.length} 段、` : ""}掉進陷阱帶著攻擊的 ${d.n_attack ?? 0} 個、Claude 判定的 ${d.ai_block.length} 個${d.manual?.length ? `、你自己封的 ${d.manual.length} 段` : ""}；進來、出去都擋`, (c.block_in || 0) + (c.block_out || 0)],
    ["Jetson 只能連 80、443、22", "其他的埠（挖礦、後門常用）出不去", c.jetson],
  ];
  const hits = d.hits || [];
  return (
    <div className="space-y-4">
      <div className="overflow-hidden rounded-xl border bg-card">
        {d.error && <p className="bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:bg-amber-500/15 dark:text-amber-100 sm:px-5">上次更新路由器沒成功：{d.error}</p>}
        <ul className="divide-y">
          {rows.map(([label, hint, n]) => (
            <li key={label} className="flex items-center gap-3 px-4 py-3 sm:px-5">
              <span className="min-w-0 flex-1"><span className="block font-medium">{label}</span><span className="block text-sm leading-relaxed text-muted-foreground">{hint}</span></span>
              <span className="shrink-0 text-right"><span className="block text-lg font-bold tabular-nums">{d.counts ? (n ?? 0).toLocaleString() : "—"}</span><span className="block text-xs text-muted-foreground">24 小時擋下</span></span>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">
          <span className="min-w-0 flex-1">清單 {when(d.pushed_at)} 送到路由器，每 6 小時一次。擋下的數字是最近 24 小時的封包數，每 10 分鐘更新{!d.counts ? (d.counts_at ? `；${when(d.counts_at)} 之後就讀不到路由器，數字先不顯示（不代表沒有擋下東西）` : "；還沒讀到第一次") : (d.counts_hours ?? 24) < 24 ? `；${when(d.counts_since ?? null)} 才開始記，還沒滿一天` : ""}。</span>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/push"), "清單更新了")}>現在更新</Button>
        </div>
      </div>
      {!!d.manual?.length && (
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="px-4 py-3 font-medium sm:px-5">你自己封鎖的（不會到期）</div>
          <ul className="divide-y border-t">
            {d.manual.map((b) => (
              <li key={b.net} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                <span className="min-w-0 flex-1"><span className="block font-medium tabular-nums">{b.net}</span><span className="block truncate text-sm text-muted-foreground">{when(b.t)}・{b.why}</span></span>
                <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/unblock", { net: b.net }), "解除了")}>解除</Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="px-4 py-3 font-medium sm:px-5">家裡的裝置想連出去、被擋下的</div>
        {hits.length ? (
          <ul className="divide-y border-t">
            {hits.slice(0, 10).map((h, i) => (
              <li key={`${h.t}-${i}`} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                <span className="min-w-0 flex-1">
                  <span className="block font-medium tabular-nums">{h.src} → <Ip ip={h.dst} className="font-medium" />{h.port ? `:${h.port}` : ""}</span>
                  <span className="block truncate text-sm text-muted-foreground">{when(h.t)}・{h.what === "jet" ? "Jetson 連不准的埠" : "封鎖清單裡的位址"}</span>
                </span>
                {h.what === "out" && !d.ai_allow.includes(h.dst) && (
                  <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/allow", { ip: h.dst }), "好，之後不封這個位址")}>不要封</Button>
                )}
              </li>
            ))}
          </ul>
        ) : <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">沒有，家裡的裝置都沒有想連壞位址。有的話會馬上推播通知是哪一台。</p>}
      </div>
      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="px-4 py-3 font-medium sm:px-5">Claude 判定是真的攻擊、自動封鎖的來源（30 天）</div>
        {d.ai_block.length ? (
          <ul className="divide-y border-t">
            {d.ai_block.map((b) => (
              <li key={b.ip} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                <span className="min-w-0 flex-1"><Ip ip={b.ip} className="block font-medium" /><span className="block truncate text-sm text-muted-foreground">{when(b.t)}・{b.why}</span></span>
                <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/unblock", { ip: b.ip }), "解除了，之後也不會再自動封它")}>解除</Button>
              </li>
            ))}
          </ul>
        ) : <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">目前沒有。</p>}
        {d.ai_allow.length > 0 && <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">你說過不要封的：{d.ai_allow.join("、")}</p>}
      </div>
      <WhatIs>
        <p>這些都是路由器自己擋的，封包到不了樹莓派。App 只負責更新清單。</p>
        <p>Claude 只能讓一個來源被封鎖：封的是 App 自己記下的來源 IP，家人用過的 IP、公共 DNS 不會被封。封錯了按「解除」，或把那一筆紀錄標成「誤報」。</p>
      </WhatIs>
    </div>
  );
}
