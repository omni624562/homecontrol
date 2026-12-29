import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { LoadFail, Stale, WhatIs } from "@/components/sec-ui";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { Dev, Ip } from "@/sec/entity";

// 資安中心 →「自動防禦」：路由器上自動擋的東西（App 每 6 小時更新清單；Claude 判定是真的攻擊會馬上加）
interface Hit { t: number; what: "out" | "jet"; mac: string | null; src: string; dst: string; port: number | null; proto: string; name?: string; why?: string | null; manual?: string | null }
interface Fw {
  tw: number; tw_at: number | null; spam: number; pushed_at: number | null; error: string | null;
  counts: { block_in?: number; block_out?: number; geo?: number; jetson?: number } | null;
  counts_since?: number | null; counts_at?: number | null; counts_hours?: number | null;
  n_tw?: number | null; n_block?: number | null; n_attack?: number | null;
  ai_block: { ip: string; t: number; why: string }[]; ai_allow: string[]; manual?: { net: string; t: number; why: string }[];
  feeds?: Record<string, { n: number; at: number | null; label: string }>; nets24?: string[];
  hits?: Hit[]; pending?: string[]; apply_error?: string | null;
}
const when = (t?: number | null) => {
  if (!t) return "還沒有";
  const d = new Date(t * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
const num = (n?: number | null) => (n ?? 0).toLocaleString();
const HEAD = "px-4 py-3 font-semibold sm:px-5";
const NOTE = "ml-2 text-sm font-normal text-muted-foreground";

export function RouterFw() {
  const { d, set, err, retry } = useLoad<Fw>("/api/routerfw", 60000);
  const [busy, setBusy] = useState(false);
  const waiting = d?.pending?.length ?? 0;
  useEffect(() => {  // 還在送到路由器的：好了就更新
    if (!waiting) return;
    const t = setInterval(retry, 3000);
    return () => clearInterval(t);
  }, [waiting, retry]);
  // 同一台、連同一個地方的，合成一列（同一件事被擋 4 次，不要畫成 4 列、4 顆按鈕）
  const groups = useMemo(() => {
    const m = new Map<string, { h: Hit; n: number; t: number }>();
    for (const h of d?.hits || []) {
      const k = `${h.name || h.src}|${h.dst}|${h.port}|${h.what}`;
      const g = m.get(k);
      if (g) { g.n += 1; g.t = Math.max(g.t, h.t); } else m.set(k, { h, n: 1, t: h.t });
    }
    return [...m.values()].sort((a, b) => b.t - a.t);
  }, [d]);
  if (!d) return err ? <LoadFail retry={retry} /> : <div className="h-32 animate-pulse rounded-xl bg-muted" />;
  // 做完之後可以馬上改回來的，通知上給一顆「復原」
  const run = async (fn: () => Promise<Fw>, ok: string, undo?: () => void) => {
    setBusy(true);
    try {
      const r = await fn();
      set(r);
      toast.success(r.pending?.length ? "記下來了，正在送到路由器" : ok, undo ? { action: { label: "復原", onClick: undo } } : undefined);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const allow = (ip: string, on: boolean): Promise<void> => run(() => api<Fw>("POST", "/api/routerfw/allow", { ip, on }), on ? `好，以後任何清單都不封 ${ip}` : `好，${ip} 照清單處理`, on ? () => { void allow(ip, false); } : undefined);
  const block = (net: string, why: string) => run(() => api<Fw>("POST", "/api/routerfw/block", { net, why }), "封回去了");
  const c = d.counts || {};
  const full = (d.counts_hours ?? 24) >= 24;
  const rows: [string, string, number | undefined][] = [
    ["App 只讓台灣的 IP 連", d.n_tw ? "家人用過的 IP 一定放行" : "台灣清單還沒抓到，這一項先沒開", c.geo],
    ["封鎖已知的攻擊來源", `封鎖清單 ${num(d.n_block)} 筆；進來、出去都擋`, (c.block_in || 0) + (c.block_out || 0)],
    ["Jetson 只能連 80、443、22", "其他的埠（挖礦、後門常用）出不去", c.jetson],
  ];
  return (
    <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0">
      {err && <div className="lg:col-span-2"><Stale err={err} retry={retry} /></div>}
      <div className="space-y-5">
        <div className="overflow-hidden rounded-xl border bg-card">
          {waiting > 0 && <p className="bg-sky-50 px-4 py-3 text-sm text-sky-900 dark:bg-sky-500/15 dark:text-sky-100 sm:px-5" role="status">{d.apply_error ? `路由器現在連不上（${d.apply_error}），每分鐘會再試：` : "正在送到路由器："}{d.pending!.slice(0, 5).join("、")}</p>}
          {d.error && <p className="bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:bg-amber-500/15 dark:text-amber-100 sm:px-5">上次更新路由器沒成功：{d.error}</p>}
          <ul className="divide-y">
            {rows.map(([label, hint, n]) => (
              <li key={label} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                <span className="min-w-0 flex-1"><span className="block font-medium">{label}</span><span className="block text-sm leading-relaxed text-muted-foreground">{hint}</span></span>
                <span className="shrink-0 text-right"><span className="block text-lg font-bold tabular-nums">{d.counts ? num(n) : "—"}</span><span className="block text-xs text-muted-foreground">擋下的封包</span></span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">
            <span className="min-w-0 flex-1 basis-56">
              {!d.counts ? (d.counts_at ? `${when(d.counts_at)} 之後讀不到路由器，數字先不顯示（不代表沒有擋下東西）。` : "擋下的數字還沒讀到第一次。")
                : full ? "數字是最近 24 小時。" : `數字從 ${when(d.counts_since ?? null)} 算起，還沒滿一天。`}
              清單 {when(d.pushed_at)} 送到路由器，每 6 小時更新。
            </span>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/push"), "清單更新了")}>現在更新</Button>
          </div>
          <WhatIs>
            <p>這些都是路由器自己擋的，封包到不了樹莓派。App 只負責更新清單。</p>
            <p>封鎖清單裡有：Spamhaus（犯罪集團控制的網段）{num(d.spam)} 段{Object.values(d.feeds || {}).map((f) => `、${f.label} ${num(f.n)} 個`).join("")}{d.nets24?.length ? `、好幾個攻擊者來自的整段 ${d.nets24.length} 段` : ""}、進了 App 的誘餌又帶著攻擊的 {num(d.n_attack)} 個、Claude 判定的 {d.ai_block.length} 個{d.manual?.length ? `、你自己封的 ${d.manual.length} 筆` : ""}。同一個位址在好幾份裡只算一次。</p>
            {!!d.n_tw && <p>台灣清單 {num(d.n_tw)} 段，{when(d.tw_at)} 更新，每週一次。</p>}
            <p>Claude 只能讓一個來源被封鎖：封的是 App 自己記下的來源 IP，家人用過的 IP、公共 DNS 不會被封。封錯了按「解除」，或把那一筆紀錄標成「誤報」。</p>
          </WhatIs>
        </div>
        {!!d.manual?.length && (
          <div className="overflow-hidden rounded-xl border bg-card">
            <div className={HEAD}>你自己封鎖的<span className={NOTE}>不會到期</span></div>
            <ul className="divide-y border-t">
              {d.manual.map((b) => (
                <li key={b.net} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                  <span className="min-w-0 flex-1">{b.net.includes("/") ? <span className="block font-medium tabular-nums">{b.net}</span> : <Ip ip={b.net} className="block text-base font-medium" />}<span className="block break-words text-sm text-muted-foreground">{when(b.t)}・{b.why}</span></span>
                  <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/unblock", { net: b.net }), `解除了 ${b.net}`, () => { void block(b.net, b.why); })}>解除</Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="space-y-5">
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className={HEAD}>家裡的裝置想連出去、被擋下的</div>
          {groups.length ? (
            <ul className="divide-y border-t">
              {groups.slice(0, 10).map(({ h, n, t }) => {
                const name = h.name && h.name !== h.src ? h.name : null;
                return (
                  <li key={`${h.src}-${h.dst}-${h.port}-${h.what}`} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                    <span className="min-w-0 flex-1">
                      <span className="block break-words font-medium">{name ? <Dev name={name} /> : h.src} 想連 <Ip ip={h.dst} className="text-base font-medium" />{h.port ? <span className="font-normal text-muted-foreground">（埠 {h.port}）</span> : ""}</span>
                      <span className="block break-words text-sm text-muted-foreground">擋下 {n} 次・最近 {when(t)}・{h.what === "jet" ? "Jetson 不准連的埠" : h.manual ? `在你自己封鎖的 ${h.manual} 裡` : h.why || "封鎖清單上的位址"}</span>
                    </span>
                    {h.what === "out" && !h.manual && !d.ai_allow.includes(h.dst) && <Button variant="outline" size="sm" disabled={busy} onClick={() => allow(h.dst, true)}>以後不要封</Button>}
                  </li>
                );
              })}
            </ul>
          ) : <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">沒有。家裡的裝置都沒有想連封鎖清單上的位址；有的話會馬上通知是哪一台。</p>}
        </div>
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className={HEAD}>Claude 自動封鎖的來源<span className={NOTE}>判定是真的攻擊，封 30 天</span></div>
          {d.ai_block.length ? (
            <ul className="divide-y border-t">
              {d.ai_block.map((b) => (
                <li key={b.ip} className="flex items-center gap-3 px-4 py-3 sm:px-5">
                  <span className="min-w-0 flex-1"><Ip ip={b.ip} className="block text-base font-medium" /><span className="block break-words text-sm text-muted-foreground">{when(b.t)}・{b.why}</span></span>
                  <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<Fw>("POST", "/api/routerfw/unblock", { ip: b.ip }), "解除了，之後也不會再自動封它（下面可以收回）")}>解除</Button>
                </li>
              ))}
            </ul>
          ) : <p className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">目前沒有。</p>}
          {d.ai_allow.length > 0 && (
            <div className="border-t px-4 py-3 text-sm sm:px-5">
              <p className="text-muted-foreground">你說過不要封的（任何清單都不封它）</p>
              <ul className="mt-1">
                {d.ai_allow.map((ip) => (
                  <li key={ip} className="flex items-center gap-3 py-1"><span className="min-w-0 flex-1"><Ip ip={ip} /></span><Button variant="ghost" size="sm" disabled={busy} onClick={() => allow(ip, false)}>收回</Button></li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
