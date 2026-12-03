import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Ban, Gauge, Loader2, RefreshCw, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { BarChart, type Bar } from "@/components/bar-chart";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

// 網路監測：健康、設定被改回去、外網品質、AdGuard（後端 plughub/netwatch.py）

export type Status = "ok" | "warn" | "bad" | "drift" | "info" | "unknown";
export interface Check { id: string; group: string; label: string; status: Status; detail: string; kind: string }
export interface Lat { t: number; gw: number | null; wan: number | null; loss: number | null }
export interface Speed { t: number; down: number; up: number; ping: number; server: string }
export interface WatchData {
  checked_at: number;
  checks: Check[];
  groups: Record<string, string>;
  lat: Lat[];
  speed: Speed[];
  speed_busy: boolean;
  adguard: {
    today: { ip: string; name: string; q: number; blocked: number }[];
    daily: { day: string; q: number; blocked: number }[];
    top_blocked: [string, number][];
    since: string | null;
  };
}

const TONE: Record<Status, string> = {
  ok: "bg-emerald-500",
  info: "bg-sky-500",
  warn: "bg-amber-500",
  drift: "bg-orange-500",
  bad: "bg-red-500",
  unknown: "bg-muted-foreground/40",
};
const WORD: Record<Status, string> = { ok: "正常", info: "有更新", warn: "注意", drift: "設定被改", bad: "有問題", unknown: "讀不到" };

function WCard({ icon: I, title, end, children }: { icon: React.ElementType; title: string; end?: ReactNode; children: ReactNode }) {
  return (
    <Card className="gap-0 overflow-hidden py-0">
      <div className="flex items-center gap-3 border-b bg-muted/60 px-4 py-3 sm:px-5 dark:bg-muted/40">
        <div className="flex size-9 items-center justify-center rounded-lg border bg-background text-foreground/70"><I className="size-5" /></div>
        <h2 className="flex-1 text-lg font-bold tracking-tight">{title}</h2>
        {end}
      </div>
      {children}
    </Card>
  );
}

const hhmm = (t: number) => new Date(t * 1000).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
const md = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()}`; };
const median = (xs: number[]) => { if (!xs.length) return null; const s = [...xs].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };

export function NetWatch() {
  const [d, setD] = useState<WatchData | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => { api<WatchData>("GET", "/api/netwatch").then(setD).catch(() => {}); }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, [load]);

  const act = async (key: string, path: string, body?: object, ok?: string) => {
    setBusy(key);
    try {
      setD(await api<WatchData>("POST", path, body));
      if (ok) toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };

  if (!d) return null;
  const problems = d.checks.filter((c) => c.status !== "ok");
  const groups = Object.entries(d.groups).map(([k, title]) => ({ k, title, list: d.checks.filter((c) => c.group === k) })).filter((g) => g.list.length);

  // 外網連線時間：最近 24 小時，每小時一根（中位數）
  const now = Date.now() / 1000;
  const hourStart = Math.floor(now / 3600) * 3600;
  const hours: Bar[] = Array.from({ length: 24 }, (_, i) => {
    const s = hourStart - (23 - i) * 3600;
    const xs = d.lat.filter((x) => x.t >= s && x.t < s + 3600);
    const wan = median(xs.map((x) => x.wan).filter((v): v is number => v != null));
    const loss = xs.length ? xs.reduce((a, x) => a + (x.loss || 0), 0) / xs.length : 0;
    const h = new Date(s * 1000).getHours();
    return { v: wan || 0, label: h % 6 === 0 ? `${h}` : "", tip: `${h}:00～${h + 1}:00 外網 ${wan != null ? `${wan} ms` : "沒有資料"}${loss > 0 ? `・連不上 ${(loss * 100).toFixed(1)}%` : ""}`, now: i === 23 };
  });
  const day = d.lat.filter((x) => x.t >= now - 86400);
  const wanMed = median(day.map((x) => x.wan).filter((v): v is number => v != null));
  const gwMed = median(day.map((x) => x.gw).filter((v): v is number => v != null));
  const lossPct = day.length ? (day.reduce((a, x) => a + (x.loss || 0), 0) / day.length) * 100 : null;
  const lastSpeed = d.speed[d.speed.length - 1];

  const ag = d.adguard;
  const agMax = Math.max(1, ...ag.today.map((x) => x.q));
  const agDaily: Bar[] = ag.daily.map((x, i) => ({ v: x.q, label: x.day.slice(8), tip: `${x.day.slice(5)} 查了 ${x.q.toLocaleString()} 次・擋掉 ${x.blocked.toLocaleString()} 次（${x.q ? Math.round((x.blocked / x.q) * 100) : 0}%）`, now: i === ag.daily.length - 1 }));

  return (
    <div className="space-y-4">
      <WCard
        icon={ShieldCheck}
        title="網路監測"
        end={
          <Button variant="outline" size="sm" className="bg-background" disabled={busy === "check"} onClick={() => act("check", "/api/netwatch/check", undefined, "重新檢查好了")}>
            {busy === "check" ? <Loader2 className="animate-spin" /> : <RefreshCw />}重新檢查
          </Button>
        }
      >
        <div className="px-4 py-3 sm:px-5">
          <div className={cn("font-semibold", problems.length ? "text-amber-700 dark:text-amber-400" : "text-emerald-700 dark:text-emerald-400")}>
            {!d.checks.length ? "還沒檢查過，大約 5 分鐘內會有結果" : problems.length ? `${problems.length} 項要注意` : "全部正常"}
          </div>
          {d.checked_at > 0 && <div className="text-sm text-muted-foreground">{hhmm(d.checked_at)} 檢查・每 5 分鐘一次・有問題會發通知</div>}
        </div>
        {groups.map((g) => (
          <div key={g.k} className="border-t">
            <div className="px-4 pt-3 pb-1 text-sm font-semibold text-muted-foreground sm:px-5">{g.title}</div>
            <ul className="pb-2">
              {g.list.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 sm:px-5">
                  <span className={cn("size-2.5 shrink-0 rounded-full", TONE[c.status])} aria-hidden />
                  <span className="min-w-0 flex-1 basis-48">
                    <span className="font-medium">{c.label}</span>
                    <span className="sr-only">：{WORD[c.status]}</span>
                    <span className={cn("block text-sm leading-relaxed", c.status === "ok" ? "text-muted-foreground" : "text-foreground")}>{c.detail}</span>
                  </span>
                  {c.status !== "ok" && <Badge variant="secondary" className="shrink-0">{WORD[c.status]}</Badge>}
                  {((c.kind === "drift" && c.status === "drift") || (c.kind === "failed" && c.status === "bad")) && (
                    <Button size="sm" variant="outline" disabled={busy === c.id} onClick={() => act(c.id, "/api/netwatch/accept", { id: c.id }, "好，以後用現在的設定為準")}>
                      {c.kind === "failed" ? "知道了" : "這是我改的"}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
        <p className="border-t px-4 py-3 text-sm leading-relaxed text-muted-foreground sm:px-5">
          只讀，不會改路由器或主機的設定。「設定被改」是跟第一次看到的設定比；是你自己改的就按「這是我改的」。
        </p>
      </WCard>

      <WCard
        icon={Gauge}
        title="外網品質"
        end={
          <Button variant="outline" size="sm" className="bg-background" disabled={busy === "speed" || d.speed_busy} onClick={() => act("speed", "/api/netwatch/speedtest", undefined, "測好了")}>
            {busy === "speed" || d.speed_busy ? <><Loader2 className="animate-spin" />測速中（約 30 秒）</> : "現在測速"}
          </Button>
        }
      >
        <div className="grid grid-cols-3 gap-2 px-4 py-3 text-center sm:px-5">
          {[
            ["外網", wanMed != null ? `${wanMed} ms` : "—"],
            ["連不上", lossPct != null ? `${lossPct.toFixed(lossPct < 1 ? 2 : 1)}%` : "—"],
            ["路由器", gwMed != null ? `${gwMed} ms` : "—"],
          ].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-muted/60 px-2 py-2">
              <div className="text-lg font-bold tabular-nums">{v}</div>
              <div className="text-xs text-muted-foreground">{k}（24 小時）</div>
            </div>
          ))}
        </div>
        <div className="px-4 pb-3 sm:px-5">
          {day.length ? <BarChart items={hours} unit="ms" name="最近 24 小時外網連線時間" height="h-28" /> : <p className="text-sm text-muted-foreground">剛開始量，5 分鐘後會有第一筆。</p>}
        </div>
        <div className="border-t px-4 py-3 sm:px-5">
          <div className="mb-1 text-sm font-semibold text-muted-foreground">測速（每週三凌晨 4 點，在路由器上測）</div>
          {d.speed.length ? (
            <ul className="space-y-1 text-sm tabular-nums">
              {[...d.speed].reverse().slice(0, 5).map((s) => (
                <li key={s.t} className="flex flex-wrap gap-x-3">
                  <span className="w-20 text-muted-foreground">{md(s.t)} {hhmm(s.t)}</span>
                  <span className={cn("font-medium", s.down < 300 && "text-amber-700 dark:text-amber-400")}>↓ {s.down} Mbps</span>
                  <span>↑ {s.up} Mbps</span>
                  <span className="text-muted-foreground">{s.ping} ms・{s.server}</span>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-muted-foreground">還沒測過。</p>}
          {lastSpeed && <p className="mt-2 text-xs text-muted-foreground">方案是 1 Gbps；一般會在 800～950 Mbps。每次測速大約用掉 2 GB 流量。</p>}
        </div>
        <p className="border-t px-4 py-3 text-sm leading-relaxed text-muted-foreground sm:px-5">每分鐘量一次連到中華電信 DNS、Cloudflare、Google 要多久。外網慢但路由器快，問題在外面（中華電信）；兩個都慢，問題在家裡。</p>
      </WCard>

      {ag.today.length > 0 && (
        <WCard icon={Ban} title="AdGuard 擋廣告">
          <div className="px-4 py-3 sm:px-5">
            {agDaily.length > 1 && <BarChart items={agDaily} unit="次" name="每天查詢次數" height="h-24" />}
          </div>
          <div className="border-t px-4 pt-3 pb-1 text-sm font-semibold text-muted-foreground sm:px-5">今天各裝置查了幾次</div>
          <div className="space-y-1 px-2 pb-2">
            {ag.today.slice(0, 12).map((x) => (
              <div key={x.ip} className="grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3 rounded-lg px-3 py-1.5 sm:grid-cols-[minmax(0,12rem)_1fr_auto]">
                <span className="truncate text-sm font-medium" title={x.ip}>{x.name}</span>
                <span className="relative h-2.5 overflow-hidden rounded-full bg-muted">
                  <span className="absolute inset-y-0 left-0 rounded-full bg-primary/70" style={{ width: `${Math.max(2, (x.q / agMax) * 100)}%` }} />
                  <span className="absolute inset-y-0 left-0 rounded-full bg-red-500/70" style={{ width: `${(x.blocked / agMax) * 100}%` }} />
                </span>
                <span className="w-28 text-right text-sm tabular-nums text-muted-foreground">{x.q.toLocaleString()}・擋 {x.q ? Math.round((x.blocked / x.q) * 100) : 0}%</span>
              </div>
            ))}
          </div>
          {ag.top_blocked.length > 0 && (
            <details className="border-t">
              <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-muted-foreground hover:bg-muted/60 sm:px-5">今天擋最多的網址</summary>
              <ol className="space-y-1 px-4 pb-3 text-sm sm:px-5">
                {ag.top_blocked.map(([n, c]) => <li key={n} className="flex gap-3"><span className="min-w-0 flex-1 truncate">{n}</span><span className="tabular-nums text-muted-foreground">{c.toLocaleString()}</span></li>)}
              </ol>
            </details>
          )}
          <p className="border-t px-4 py-3 text-sm leading-relaxed text-muted-foreground sm:px-5">紅色是被擋掉的。一小時更新一次。某台裝置的查詢量突然變成平常的好幾倍，上面「網路監測」會提醒。</p>
        </WCard>
      )}
    </div>
  );
}
