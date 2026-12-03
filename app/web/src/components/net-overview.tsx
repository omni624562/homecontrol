import { useCallback, useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, Check, ChevronRight, CircleAlert } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { WatchData } from "@/components/net-watch";
import { api } from "@/lib/api";
import { fmtBytes, isRawName, netName, type NetData } from "@/lib/net";
import type { Person, PresenceEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

// 網路裝置頁的「總覽」分頁：一句話摘要、總覽數字、要你做的事、網路監測（只列有問題的）、網路品質（外網＋家裡）、
// 裝置前幾名、AdGuard、最近發生的事。細節都在其他分頁，這裡每一塊都有「看全部」。

export type NetTab = "overview" | "devices" | "quality" | "log" | "settings";

interface NetEvent { kind: string; name?: string; mac?: string; ssid?: string; start: number; end?: number | null; devices?: number }
interface PlugHealth { id: string; name: string; drops: number; level: string; tip?: string }

const median = (xs: number[]) => { if (!xs.length) return null; const s = [...xs].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
const hhmm = (t: number) => new Date(t * 1000).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
const mins = (s: number) => (s < 90 ? `${Math.max(1, Math.round(s))} 秒` : s < 5400 ? `${Math.round(s / 60)} 分鐘` : `${(s / 3600).toFixed(1)} 小時`);
const WEAK = -70; // 比這個弱才算訊號弱（跟裝置清單的「訊號弱」一樣）

function OCard({ title, end, children, tone }: { title: string; end?: ReactNode; children: ReactNode; tone?: "warn" }) {
  return (
    <Card className={cn("gap-0 overflow-hidden py-0", tone === "warn" && "border-amber-300 dark:border-amber-500/40")}>
      <div className="flex items-center gap-3 border-b bg-muted/60 px-4 py-3 sm:px-5 dark:bg-muted/40">
        <h2 className="flex-1 text-base font-bold tracking-tight">{title}</h2>
        {end}
      </div>
      {children}
    </Card>
  );
}

const More = ({ onClick, children }: { onClick: () => void; children: ReactNode }) => (
  <button onClick={onClick} className="inline-flex min-h-9 items-center gap-0.5 rounded-md px-2 text-sm text-muted-foreground transition-colors hover:bg-background hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
    {children}<ChevronRight className="size-4" />
  </button>
);

function Tile({ k, v, unit, sub, tone, dot }: { k: string; v: ReactNode; unit?: string; sub: ReactNode; tone?: "warn" | "bad"; dot?: "ok" | "warn" | "bad" }) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1 rounded-xl border bg-card px-4 py-3",
      tone === "warn" && "border-amber-300 bg-amber-50/70 dark:border-amber-500/40 dark:bg-amber-500/10",
      tone === "bad" && "border-red-300 bg-red-50/70 dark:border-red-500/40 dark:bg-red-500/10")}>
      <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
        {dot && <span className={cn("size-2 rounded-full", dot === "ok" ? "bg-emerald-500" : dot === "warn" ? "bg-amber-500" : "bg-red-500")} aria-hidden />}{k}
      </div>
      <div className={cn("truncate text-2xl font-bold tabular-nums", tone === "warn" && "text-amber-700 dark:text-amber-400", tone === "bad" && "text-red-700 dark:text-red-400")}>
        {v}{unit && <span className="ml-1 text-sm font-medium text-muted-foreground">{unit}</span>}
      </div>
      <div className="truncate text-sm text-muted-foreground">{sub}</div>
    </div>
  );
}

// 24 小時外網連線時間（每小時中位數）的小折線
function Spark({ lat }: { lat: WatchData["lat"] }) {
  const now = Date.now() / 1000;
  const start = Math.floor(now / 3600) * 3600 - 23 * 3600;
  const pts = Array.from({ length: 24 }, (_, i) => median(lat.filter((x) => x.t >= start + i * 3600 && x.t < start + (i + 1) * 3600 && x.wan != null).map((x) => x.wan as number)));
  const have = pts.filter((v): v is number => v != null);
  if (have.length < 2) return <p className="text-sm text-muted-foreground">剛開始量，過幾個小時會有折線。</p>;
  const max = Math.max(10, ...have) * 1.15;
  const W = 520, H = 70;
  const xy = pts.map((v, i) => (v == null ? null : `${((i / 23) * W).toFixed(1)},${(H - (v / max) * H).toFixed(1)}`)).filter(Boolean).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H + 16}`} className="h-auto w-full" role="img" aria-label={`最近 24 小時外網連線時間，中位數 ${median(have)} 毫秒`}>
      <line x1="0" y1={H} x2={W} y2={H} className="stroke-border" />
      <polyline fill="none" className="stroke-primary" strokeWidth="2" strokeLinejoin="round" points={xy} />
      <text x="0" y={H + 13} fontSize="11" className="fill-muted-foreground">24 小時前</text>
      <text x={W} y={H + 13} fontSize="11" textAnchor="end" className="fill-muted-foreground">現在</text>
    </svg>
  );
}

export function NetOverview({ net, people, log, go, openDev }: { net: NetData; people: Person[]; log: PresenceEvent[]; go: (t: NetTab) => void; openDev: (mac: string) => void }) {
  const [w, setW] = useState<WatchData | null>(null);
  const [events, setEvents] = useState<NetEvent[]>([]);
  const [health, setHealth] = useState<PlugHealth[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => {
    api<WatchData>("GET", "/api/netwatch").then(setW).catch(() => {});
    api<{ events: NetEvent[] }>("GET", "/api/net/events?days=2").then((d) => setEvents(d.events || [])).catch(() => {});
    api<{ plugs: PlugHealth[] }>("GET", "/api/net/plug-health").then((d) => setHealth(d.plugs || [])).catch(() => {});
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, [load]);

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

  const now = net.now;
  const day = now - 86400;
  const midnight = new Date(new Date().setHours(0, 0, 0, 0)).getTime() / 1000;
  const problems = (w?.checks || []).filter((c) => c.status !== "ok" && c.status !== "info" && c.status !== "unknown");
  const lat24 = (w?.lat || []).filter((x) => x.t >= day);
  const wanMed = median(lat24.map((x) => x.wan).filter((v): v is number => v != null));
  const gwMed = median(lat24.map((x) => x.gw).filter((v): v is number => v != null));
  const loss = lat24.length ? (lat24.reduce((a, x) => a + (x.loss || 0), 0) / lat24.length) * 100 : null;
  const wanDowns = events.filter((e) => e.kind === "wan" && e.start >= day);
  const wanNow = events.some((e) => e.kind === "wan" && !e.end);
  const speed = w?.speed.length ? w.speed[w.speed.length - 1] : null;
  const onlineAll = net.clients.filter((c) => c.online);
  const homeN = people.filter((p) => p.home).length;
  const weak = onlineAll.filter((c) => !c.wired && c.rssi != null && c.rssi < WEAK);
  const fresh = onlineAll.filter((c) => !c.plug && !c.label && isRawName(c.name) && c.first && now - c.first < 86400);
  const shaky = health.filter((p) => p.level === "bad");
  const plugDropsToday = events.filter((e) => e.kind === "plug" && e.start >= midnight);
  const nodes = net.nodes.map((n) => ({ ...n, wifi: onlineAll.filter((c) => !c.wired && c.node === n.mac).length, stuck: events.some((e) => e.kind === "ap" && e.mac === n.mac && !e.end) }));
  const wired = onlineAll.filter((c) => c.wired).length;

  // ---- 一句話摘要 ----
  const cert = problems.find((c) => c.id.startsWith("cert_"));
  let line: string;
  let tone: "ok" | "warn" | "bad" = "ok";
  if (wanNow) { line = "外網現在斷了。路由器還連得到的話，問題在中華電信那邊。"; tone = "bad"; }
  else if (problems.some((c) => c.status === "bad")) { const b = problems.filter((c) => c.status === "bad"); line = `${b.map((c) => c.label).slice(0, 2).join("、")}有問題，要看一下。`; tone = "bad"; }
  else if (problems.length) { line = `網路都正常，只有${problems.map((c) => c.id.startsWith("cert_") && cert ? `憑證${cert.detail.replace(/（.*）/, "")}` : c.label).slice(0, 2).join("、")}要注意。`; tone = "warn"; }
  else line = "網路一切正常。";
  const sub = [
    people.length ? (homeN ? `${homeN} 人在家` : "大家都出門了") : "",
    `${onlineAll.length} 台裝置連線中`,
    wanDowns.length ? `24 小時內外網斷了 ${wanDowns.length} 次` : "24 小時內外網沒斷過",
  ].filter(Boolean).join("，");

  // ---- 要你做的事 ----
  const todo: { key: string; tone: "warn" | "bad" | "info"; title: string; why: string; act?: ReactNode }[] = [];
  for (const c of problems) {
    const act = c.kind === "drift" && c.status === "drift" ? <Button size="sm" variant="outline" disabled={busy === c.id} onClick={() => accept(c.id)}>這是我改的</Button>
      : c.kind === "failed" && c.status === "bad" ? <Button size="sm" variant="outline" disabled={busy === c.id} onClick={() => accept(c.id)}>知道了</Button>
      : <Button size="sm" variant="outline" onClick={() => go("quality")}>看細節</Button>;
    todo.push({ key: c.id, tone: c.status === "bad" ? "bad" : "warn", title: c.label, why: c.detail, act });
  }
  for (const p of shaky.slice(0, 3)) todo.push({ key: `plug-${p.id}`, tone: "info", title: `${p.name} 最近常斷線`, why: `${p.drops} 次。${p.tip || ""}`, act: <Button size="sm" variant="outline" onClick={() => go("quality")}>看建議</Button> });
  for (const c of weak.slice(0, 3)) todo.push({ key: `weak-${c.mac}`, tone: "info", title: `${netName(c)} 訊號弱`, why: `${c.rssi} dBm，可以移近基地台一點`, act: <Button size="sm" variant="outline" onClick={() => openDev(c.mac)}>看裝置</Button> });
  if (fresh.length) todo.push({ key: "fresh", tone: "info", title: `${fresh.length} 台新裝置還沒取名字`, why: fresh.slice(0, 3).map((c) => netName(c)).join("、"), act: <Button size="sm" variant="outline" onClick={() => openDev(fresh[0].mac)}>取名字</Button> });

  // ---- 最近發生的事 ----
  const evName: Record<string, (e: NetEvent) => string> = {
    wan: (e) => `外網斷線${e.end ? `（${mins(e.end - e.start)}）` : "中"}`,
    wifi: (e) => `Wi-Fi ${e.ssid || ""} 連不上${e.end ? `（${mins(e.end - e.start)}）` : ""}`,
    ap: (e) => `${e.name || "基地台"} 卡住${e.end ? `（${mins(e.end - e.start)}）` : ""}`,
    plug: (e) => `插座 ${e.name || ""} 斷線${e.end ? `（${mins(e.end - e.start)}）` : "中"}`,
  };
  const recent = [
    ...events.filter((e) => e.kind in evName && e.start >= day).map((e) => ({ t: e.start, text: evName[e.kind](e), warn: true })),
    ...log.filter((e) => e.name && e.home != null && !e.stay && e.t >= day).map((e) => ({ t: e.t, text: `${e.name}${e.home ? "回家" : "出門"}`, warn: false })),
  ].sort((a, b) => b.t - a.t)
    // 延長線的插孔同時斷：併成一行
    .filter((x, i, a) => !(i > 0 && a[i - 1].t === x.t && x.text.startsWith("插座") && a[i - 1].text.startsWith("插座")))
    .slice(0, 6);

  const heavy = [...onlineAll].filter((c) => (c.today_bytes || 0) > 0).sort((a, b) => (b.today_bytes || 0) - (a.today_bytes || 0)).slice(0, 6);
  const ag = w?.adguard;
  const agToday = ag?.daily.length ? ag.daily[ag.daily.length - 1] : null;

  const Icon = tone === "ok" ? Check : tone === "warn" ? AlertTriangle : CircleAlert;
  return (
    <div className="space-y-4">
      {/* 一句話摘要 */}
      <div className={cn("flex items-start gap-3 rounded-xl border bg-card px-4 py-4 sm:px-5",
        tone === "warn" && "border-amber-300 bg-amber-50/70 dark:border-amber-500/40 dark:bg-amber-500/10",
        tone === "bad" && "border-red-300 bg-red-50/70 dark:border-red-500/40 dark:bg-red-500/10")}>
        <Icon className={cn("mt-0.5 size-6 shrink-0", tone === "ok" ? "text-emerald-600" : tone === "warn" ? "text-amber-600" : "text-red-600")} aria-hidden />
        <div className="min-w-0">
          <p className="text-lg leading-relaxed font-semibold">{line}</p>
          <p className="text-sm text-muted-foreground">{sub}{w?.checked_at ? `・${hhmm(w.checked_at)} 檢查` : ""}</p>
        </div>
      </div>

      {/* 總覽數字 */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        <Tile k="外網" dot={wanNow ? "bad" : "ok"} tone={wanNow ? "bad" : undefined} v={wanNow ? "斷線" : wanMed != null ? wanMed : "—"} unit={!wanNow && wanMed != null ? "ms" : undefined}
          sub={wanDowns.length ? `24 小時內斷了 ${wanDowns.length} 次` : "24 小時沒斷線"} />
        <Tile k="網路監測" dot={problems.length ? (problems.some((c) => c.status === "bad") ? "bad" : "warn") : "ok"} tone={problems.length ? (problems.some((c) => c.status === "bad") ? "bad" : "warn") : undefined}
          v={problems.length || "正常"} unit={problems.length ? "項注意" : undefined} sub={w ? `${w.checks.length - problems.length} 項正常` : "檢查中"} />
        <Tile k="在家" v={people.length ? homeN : "—"} unit={people.length ? `/ ${people.length} 人` : undefined} sub={people.length ? (homeN ? people.filter((p) => p.home).map((p) => p.name).join("、") : "大家都出門了") : "還沒登記家人"} />
        <Tile k="連線中" v={onlineAll.length} unit="台" sub={`共 ${net.clients.length} 台${fresh.length ? `・${fresh.length} 台新的` : ""}`} />
        <Tile k="上次測速" v={speed ? speed.down : "—"} unit={speed ? "Mbps" : undefined} sub={speed ? `上傳 ${speed.up}・${new Date(speed.t * 1000).getMonth() + 1}/${new Date(speed.t * 1000).getDate()}` : "每週三凌晨測"} />
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="min-w-0 space-y-4">
          {todo.length > 0 && (
            <OCard title="要你做的事" tone={todo.some((x) => x.tone !== "info") ? "warn" : undefined} end={<span className="rounded-full bg-background px-2 text-sm tabular-nums text-muted-foreground">{todo.length}</span>}>
              <ul className="divide-y">
                {todo.map((x) => (
                  <li key={x.key} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-5">
                    <span className={cn("size-2.5 shrink-0 rounded-full", x.tone === "bad" ? "bg-red-500" : x.tone === "warn" ? "bg-amber-500" : "bg-slate-400")} aria-hidden />
                    <div className="min-w-0 flex-1 basis-48">
                      <div className="font-medium">{x.title}</div>
                      <div className="text-sm leading-relaxed text-muted-foreground">{x.why}</div>
                    </div>
                    {x.act}
                  </li>
                ))}
              </ul>
            </OCard>
          )}

          <OCard title="網路監測" end={<More onClick={() => go("quality")}>看全部</More>}>
            <div className="space-y-2 px-4 py-3 sm:px-5">
              {!w ? <p className="text-sm text-muted-foreground">讀取中…</p> : (
                <div className="grid gap-2 sm:grid-cols-3">
                  {Object.entries(w.groups).map(([k, title]) => {
                    const list = w.checks.filter((c) => c.group === k);
                    if (!list.length) return null;
                    const bad = list.filter((c) => c.status !== "ok" && c.status !== "info" && c.status !== "unknown");
                    return (
                      <div key={k} className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">
                        <span className={cn("size-2 rounded-full", bad.length ? (bad.some((c) => c.status === "bad") ? "bg-red-500" : "bg-amber-500") : "bg-emerald-500")} aria-hidden />
                        <span className="flex-1">{title}</span>
                        <span className="tabular-nums text-muted-foreground">{list.length - bad.length}/{list.length}</span>
                      </div>
                    );
                  })}
                </div>
              )}
              {w && <p className="text-sm text-muted-foreground">{problems.length ? `要注意的 ${problems.length} 項列在上面「要你做的事」` : `${w.checks.length} 項都正常`}・每 5 分鐘檢查</p>}
            </div>
          </OCard>

          <OCard title="網路品質" end={<More onClick={() => go("quality")}>看細節</More>}>
            <div className="px-4 pt-3 text-sm font-semibold text-muted-foreground sm:px-5">外網</div>
            <div className="space-y-1 px-4 pb-3 sm:px-5">
              {w && <Spark lat={w.lat} />}
              <p className="text-sm text-muted-foreground">
                {wanMed != null ? `${wanMed} ms` : "—"}・連不上 {loss != null ? `${loss.toFixed(loss < 1 ? 2 : 1)}%` : "—"}{speed ? `・測速 ${speed.down}／${speed.up} Mbps` : ""}
              </p>
            </div>
            <div className="border-t px-4 pt-3 text-sm font-semibold text-muted-foreground sm:px-5">家裡</div>
            <div className="grid gap-2 px-4 py-3 sm:grid-cols-2 sm:px-5">
              <div className="rounded-lg border px-3 py-2">
                <div className="text-sm text-muted-foreground">路由器回應</div>
                <div className="text-xl font-bold tabular-nums">{gwMed != null ? gwMed : "—"}<span className="ml-1 text-sm font-medium text-muted-foreground">ms</span></div>
                <div className="text-xs text-muted-foreground">{gwMed != null && gwMed > 5 ? "比平常慢，家裡的網路可能卡住" : "正常（超過 5 ms 才算慢）"}</div>
              </div>
              <div className="rounded-lg border px-3 py-2">
                <div className="text-sm text-muted-foreground">基地台</div>
                {nodes.map((n) => (
                  <div key={n.mac} className="flex items-center gap-1.5 text-sm">
                    <span className={cn("size-2 rounded-full", n.stuck ? "bg-red-500" : "bg-emerald-500")} aria-hidden />
                    <span className="font-medium">{n.model}</span><span className="text-muted-foreground">{n.stuck ? "卡住了" : `${n.wifi} 台 Wi-Fi`}</span>
                  </div>
                ))}
                <div className="text-xs text-muted-foreground">另外 {wired} 台有線</div>
              </div>
              <div className={cn("rounded-lg border px-3 py-2", weak.length && "border-amber-300 bg-amber-50/70 dark:border-amber-500/40 dark:bg-amber-500/10")}>
                <div className="text-sm text-muted-foreground">訊號弱的裝置</div>
                <div className={cn("text-xl font-bold tabular-nums", weak.length && "text-amber-700 dark:text-amber-400")}>{weak.length}<span className="ml-1 text-sm font-medium text-muted-foreground">台</span></div>
                <div className="truncate text-xs text-muted-foreground">{weak.length ? weak.slice(0, 3).map((c) => `${netName(c)}（${c.rssi}）`).join("、") : "都在 -70 dBm 以內"}</div>
              </div>
              <div className="rounded-lg border px-3 py-2">
                <div className="text-sm text-muted-foreground">插座斷線（今天）</div>
                <div className="text-xl font-bold tabular-nums">{plugDropsToday.length}<span className="ml-1 text-sm font-medium text-muted-foreground">次</span></div>
                <div className="truncate text-xs text-muted-foreground">{plugDropsToday.length ? [...new Set(plugDropsToday.map((e) => e.name))].slice(0, 3).join("、") : "今天都沒斷"}</div>
              </div>
            </div>
            <p className="border-t px-4 py-2.5 text-sm text-muted-foreground sm:px-5">外網慢、家裡快 → 中華電信的問題；家裡也慢 → 看基地台和訊號。</p>
          </OCard>
        </div>

        <div className="min-w-0 space-y-4">
          <OCard title="今天用最多網路" end={<More onClick={() => go("devices")}>全部裝置</More>}>
            {heavy.length ? (
              <ul className="divide-y">
                {heavy.map((c) => (
                  <li key={c.mac}>
                    <button onClick={() => openDev(c.mac)} className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none sm:px-5">
                      <span className="min-w-0 flex-1 truncate font-medium">{netName(c)}</span>
                      <span className="hidden text-muted-foreground sm:inline">{c.person || ""}</span>
                      <span className="w-28 truncate text-muted-foreground">{c.wired ? "有線" : [c.band, net.nodes.find((n) => n.mac === c.node)?.model].filter(Boolean).join("・")}</span>
                      <span className="w-16 text-right tabular-nums">{fmtBytes(c.today_bytes || 0)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">今天還沒有資料。</p>}
          </OCard>

          {ag && agToday && (
            <OCard title="AdGuard 擋廣告" end={<More onClick={() => go("quality")}>看細節</More>}>
              <div className="space-y-3 px-4 py-3 sm:px-5">
                <div className="flex gap-8">
                  <div><div className="text-xl font-bold tabular-nums">{agToday.q.toLocaleString()}</div><div className="text-sm text-muted-foreground">今天查詢</div></div>
                  <div><div className="text-xl font-bold tabular-nums">{agToday.q ? Math.round((agToday.blocked / agToday.q) * 100) : 0}%</div><div className="text-sm text-muted-foreground">被擋掉</div></div>
                </div>
                <div className="space-y-1.5">
                  {ag.today.slice(0, 3).map((x) => (
                    <div key={x.ip} className="grid grid-cols-[minmax(0,8rem)_1fr_4rem] items-center gap-3 text-sm">
                      <span className="truncate">{x.name}</span>
                      <span className="h-2 overflow-hidden rounded-full bg-muted"><span className="block h-full rounded-full bg-primary/60" style={{ width: `${(x.q / Math.max(1, ag.today[0].q)) * 100}%` }} /></span>
                      <span className="text-right tabular-nums text-muted-foreground">{x.q.toLocaleString()}</span>
                    </div>
                  ))}
                </div>
              </div>
            </OCard>
          )}

          <OCard title="最近發生的事" end={<More onClick={() => go("log")}>看紀錄</More>}>
            {recent.length ? (
              <ul className="divide-y">
                {recent.map((x, i) => (
                  <li key={`${x.t}-${i}`} className="flex gap-3 px-4 py-2.5 text-sm sm:px-5">
                    <span className="w-12 shrink-0 tabular-nums text-muted-foreground">{hhmm(x.t)}</span>
                    <span className={cn(x.warn && "text-amber-800 dark:text-amber-300")}>{x.text}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">24 小時內沒有斷線，也沒有人進出。</p>}
          </OCard>
        </div>
      </div>
    </div>
  );
}
