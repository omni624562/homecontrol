import { useEffect, useRef, useState, type ReactNode } from "react";
import { Ban, CheckCircle2, ChevronDown, Gauge, Loader2, RefreshCw, RotateCcw, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { BarChart, type Bar } from "@/components/bar-chart";
import { api } from "@/lib/api";
import { LoadFail, Stale, Wait } from "@/components/sec-ui";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

// 網路監測：健康、設定被改回去、外網品質、AdGuard（後端 plughub/netwatch.py）

export type Status = "ok" | "warn" | "bad" | "drift" | "info" | "unknown";
export interface Check { id: string; group: string; label: string; status: Status; detail: string; kind: string; can?: "reboot"; busy?: boolean }
export interface Lat { t: number; gw: number | null; wan: number | null; loss: number | null; ploss?: number | null; jit?: number | null }
export interface Speed { t: number; down: number; up: number; ping: number; server: string }
export interface WatchData {
  checked_at: number;
  checks: Check[];
  groups: Record<string, string>;
  lat: Lat[];
  speed: Speed[];
  speed_busy: boolean;
  speed_err?: string | null;
  check_busy?: boolean;
  check_err?: string | null;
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
  warn: "bg-amber-600",
  drift: "bg-orange-500",
  bad: "bg-red-500",
  unknown: "bg-muted-foreground/40",
};
const WORD: Record<Status, string> = { ok: "正常", info: "有更新", warn: "注意", drift: "設定被改", bad: "有問題", unknown: "讀不到" };

function WCard({ icon: I, title, end, children }: { icon: React.ElementType; title: string; end?: ReactNode; children: ReactNode }) {
  return (
    <section>
      {/* 跟設定、家裡狀況的卡片同一個樣子：標題是卡片外一行小字，按鈕放右邊 */}
      <div className="mb-1.5 flex min-h-8 items-center gap-1.5 px-1 text-[13px] font-semibold text-muted-foreground">
        <I className="size-[15px] shrink-0" aria-hidden="true" />
        <h2 className="min-w-0 flex-1">{title}</h2>
        {end}
      </div>
      <Card className="gap-0 overflow-hidden py-0">{children}</Card>
    </section>
  );
}

const hhmm = (t: number) => new Date(t * 1000).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
const md = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()}`; };
const median = (xs: number[]) => { if (!xs.length) return null; const s = [...xs].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };

function Stat({ k, v, unit, sub, warn }: { k: string; v: ReactNode; unit?: string; sub: string; warn?: boolean }) {
  return (
    <div className={cn("min-w-0 rounded-xl border bg-card px-4 py-3", warn && "border-amber-300 bg-amber-50/70 dark:border-amber-500/40 dark:bg-amber-500/10")}>
      <div className="text-sm text-muted-foreground">{k}</div>
      <div className={cn("truncate text-2xl font-bold tabular-nums", warn && "text-amber-700 dark:text-amber-400")}>
        {v}{unit && <span className="ml-1 text-sm font-medium text-muted-foreground">{unit}</span>}
      </div>
      <div className="truncate text-xs text-muted-foreground">{sub}</div>
    </div>
  );
}

// 品質分頁：上面一排數字；左欄 網路監測＋插座連線，右欄 外網＋AdGuard
export function NetWatch({ side }: { side?: ReactNode }) {
  const { d, set: setD, err, retry } = useLoad<WatchData>("/api/netwatch", (x) => (x?.speed_busy || x?.check_busy ? 2500 : 60000));
  const [busy, setBusy] = useState<string | null>(null);
  const [openOk, setOpenOk] = useState(false);
  // 測速、重新檢查在背景做：自己按的那次做完講一聲
  const asked = useRef<{ speed: number | null; check: number | null }>({ speed: null, check: null }); // 按的時候，上一次的時間
  const speeding = !!d?.speed_busy, checking = !!d?.check_busy;
  const speedErr = d?.speed_err;
  const checkErr = d?.check_err, checkedAt = d?.checked_at || 0;
  const newest = d?.speed[d.speed.length - 1];
  useEffect(() => {
    if (speeding || asked.current.speed === null) return;
    const before = asked.current.speed;
    asked.current.speed = null;
    if (speedErr) toast.error("測速沒有成功", { description: speedErr });
    else if ((newest?.t || 0) === before) toast.error("測速沒有做完", { description: "可能剛好重新啟動，再按一次" });
    else if (newest) toast.success(`測好了：下載 ${newest.down}、上傳 ${newest.up} Mbps`);
  }, [speeding, speedErr, newest]);
  useEffect(() => {
    if (checking || asked.current.check === null) return;
    const before = asked.current.check;
    asked.current.check = null;
    if (checkErr) toast.error("重新檢查沒有成功", { description: checkErr });
    else if (checkedAt === before) toast.error("重新檢查沒有做完", { description: "可能剛好重新啟動，再按一次" });
    else toast.success("重新檢查好了");
  }, [checking, checkErr, checkedAt]);

  const act = async (key: string, path: string, body?: object, ok?: string) => {
    setBusy(key);
    try {
      const r = await api<WatchData>("POST", path, body);
      if (key === "speed") asked.current.speed = newest?.t || 0;
      if (key === "check") asked.current.check = checkedAt;
      setD(r);
      if (ok) toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };

  if (!d) return err ? <LoadFail retry={retry} /> : <Wait className="h-48" />;
  const problems = d.checks.filter((c) => c.status !== "ok");
  const groups = Object.entries(d.groups).map(([k, title]) => ({ k, title, list: d.checks.filter((c) => c.group === k && c.status === "ok") })).filter((g) => g.list.length);
  const okN = d.checks.length - problems.length;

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
  // 掉包：有 UDP 量測的用它（掉了不會重送，才是真的掉包），舊資料用連不上的比例
  const pl = day.filter((x) => x.ploss != null);
  const lossPct = pl.length ? (pl.reduce((a, x) => a + (x.ploss || 0), 0) / pl.length) * 100 : day.length ? (day.reduce((a, x) => a + (x.loss || 0), 0) / day.length) * 100 : null;
  const jitMed = median(day.map((x) => x.jit).filter((v): v is number => v != null));
  const last = d.speed[d.speed.length - 1];
  const speedBusy = busy === "speed" || speeding;

  const ag = d.adguard;
  const agMax = Math.max(1, ...ag.today.map((x) => x.q));
  const agDaily: Bar[] = ag.daily.map((x, i) => ({ v: x.q, label: x.day.slice(8), tip: `${x.day.slice(5)} 查了 ${x.q.toLocaleString()} 次・擋掉 ${x.blocked.toLocaleString()} 次（${x.q ? Math.round((x.blocked / x.q) * 100) : 0}%）`, now: i === ag.daily.length - 1 }));
  const agToday = ag.daily[ag.daily.length - 1];

  return (
    <div className="space-y-4">
      <Stale err={err} retry={retry} />
      {/* 一排數字 */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
        <Stat k="網路監測" v={problems.length || "正常"} unit={problems.length ? "項注意" : undefined} sub={`${okN} / ${d.checks.length} 項正常`} warn={problems.length > 0} />
        <Stat k="外網連線" v={wanMed ?? "—"} unit={wanMed != null ? "ms" : undefined} sub="24 小時中位數" />
        <Stat k="掉包" v={lossPct != null ? lossPct.toFixed(lossPct < 1 ? 2 : 1) : "—"} unit="%" sub={jitMed != null ? `24 小時・抖動 ${jitMed} ms` : "24 小時"} warn={lossPct != null && lossPct >= 1} />
        <Stat k="路由器回應" v={gwMed ?? "—"} unit={gwMed != null ? "ms" : undefined} sub="家裡的網路" warn={gwMed != null && gwMed > 5} />
        <Stat k="下載" v={last ? last.down : "—"} unit={last ? "Mbps" : undefined} sub={last ? `${md(last.t)} 測・方案 1 Gbps` : "還沒測過"} warn={!!last && last.down < 300} />
        <Stat k="上傳" v={last ? last.up : "—"} unit={last ? "Mbps" : undefined} sub={last ? `延遲 ${last.ping} ms` : "每週三凌晨測"} />
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="min-w-0 space-y-4">
          <WCard
            icon={ShieldCheck}
            title="網路監測"
            end={
              <Button variant="outline" size="sm" className="bg-background" disabled={busy === "check" || checking} onClick={() => act("check", "/api/netwatch/check")}>
                {busy === "check" || checking ? <Loader2 className="animate-spin" /> : <RefreshCw />}重新檢查
              </Button>
            }
          >
            <div className="px-4 py-3 text-sm text-muted-foreground sm:px-5">
              {!d.checks.length ? "還沒檢查過，大約 5 分鐘內會有結果" : `${d.checked_at ? `${hhmm(d.checked_at)} 檢查・` : ""}每 5 分鐘一次・有問題會發通知`}
            </div>
            {/* 有問題的：完整說明＋按鈕 */}
            {problems.length > 0 && (
              <ul className="divide-y border-t">
                {problems.map((c) => (
                  <li key={c.id} className={cn("flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-5", (c.status === "bad" || c.status === "drift") && "bg-red-50/60 dark:bg-red-500/5", c.status === "warn" && "bg-amber-50/60 dark:bg-amber-500/5")}>
                    <span className={cn("size-2.5 shrink-0 rounded-full", TONE[c.status])} aria-hidden />
                    <span className="min-w-0 flex-1 basis-48">
                      <span className="flex flex-wrap items-baseline gap-x-2">
                        <span className="font-semibold">{c.label}</span>
                        <span className="text-xs text-muted-foreground">{WORD[c.status]}・{d.groups[c.group]}</span>
                      </span>
                      <span className="block text-sm leading-relaxed">{c.detail}</span>
                    </span>
                    {((c.kind === "drift" && c.status === "drift") || (c.kind === "failed" && c.status === "bad")) && (
                      <Button size="sm" variant="outline" className="bg-background" disabled={busy === c.id} onClick={() => act(c.id, "/api/netwatch/accept", { id: c.id }, "好，以後用現在的設定為準")}>
                        {c.kind === "failed" ? "知道了" : "這是我改的"}
                      </Button>
                    )}
                    {/* 看完就能在這裡做：不用再切去別的地方 */}
                    {c.can === "reboot" && (
                      <AlertDialog>
                        <AlertDialogTrigger asChild>
                          <Button size="sm" variant="outline" className="bg-background" disabled={busy === c.id}>
                            {busy === c.id ? <Loader2 className="animate-spin" /> : <RotateCcw />}現在重新開機
                          </Button>
                        </AlertDialogTrigger>
                        <AlertDialogContent>
                          <AlertDialogHeader>
                            <AlertDialogTitle>現在幫 {d.groups[c.group]} 重新開機？</AlertDialogTitle>
                            <AlertDialogDescription className="leading-relaxed">大約 3 分鐘。這段時間跑在 {d.groups[c.group]} 上的東西（錄影、辨識畫面裡的人）會停，開好之後自己恢復。這幾分鐘連不上它不會發通知。</AlertDialogDescription>
                          </AlertDialogHeader>
                          <AlertDialogFooter>
                            <AlertDialogCancel>先不要</AlertDialogCancel>
                            <AlertDialogAction onClick={() => act(c.id, "/api/netwatch/reboot", { who: c.group }, "重新開機中，大約 3 分鐘後回來")}>重新開機</AlertDialogAction>
                          </AlertDialogFooter>
                        </AlertDialogContent>
                      </AlertDialog>
                    )}
                    {c.busy && <span className="flex items-center gap-1.5 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" />重新開機中</span>}
                  </li>
                ))}
              </ul>
            )}
            {/* 正常的：收起來，打開是兩欄小格 */}
            {okN > 0 && (
              <div className="border-t">
                <button onClick={() => setOpenOk(!openOk)} aria-expanded={openOk} className="flex w-full items-center gap-2 px-4 py-3 text-left text-sm transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none sm:px-5">
                  <CheckCircle2 className="size-4 text-emerald-600" />
                  <span className="flex-1 font-medium">{okN} 項正常</span>
                  <span className="text-muted-foreground">{openOk ? "收起來" : "看是哪些"}</span>
                  <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", openOk && "rotate-180")} />
                </button>
                {openOk && groups.map((g) => (
                  <div key={g.k} className="px-4 pb-3 sm:px-5">
                    <div className="pb-1.5 text-xs font-semibold tracking-wide text-muted-foreground">{g.title}</div>
                    <ul className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
                      {g.list.map((c) => (
                        <li key={c.id} className="flex min-w-0 items-start gap-2 text-sm">
                          <span className="mt-1.5 size-2 shrink-0 rounded-full bg-emerald-500" aria-hidden />
                          <span className="min-w-0">
                            <span className="font-medium">{c.label}</span>
                            <span className="block truncate text-xs text-muted-foreground" title={c.detail}>{c.detail}</span>
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            )}
            <p className="border-t px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">
              只讀，不會改路由器或主機的設定。{d.checks.some((c) => c.status === "drift") && "「設定被改」是跟第一次看到的設定比；是你自己改的就按「這是我改的」。"}
            </p>
          </WCard>
          {side}
        </div>

        <div className="min-w-0 space-y-4">
          <WCard
            icon={Gauge}
            title="外網品質"
            end={
              <Button variant="outline" size="sm" className="bg-background" disabled={speedBusy} onClick={() => act("speed", "/api/netwatch/speedtest")}>
                {speedBusy ? <><Loader2 className="animate-spin" />測速中（約 30 秒）</> : "現在測速"}
              </Button>
            }
          >
            <div className="px-4 pt-3 text-sm font-semibold text-muted-foreground sm:px-5">最近 24 小時連線時間</div>
            <div className="px-4 pb-3 sm:px-5">
              {day.length ? <BarChart items={hours} unit="ms" name="最近 24 小時外網連線時間" height="h-32" /> : <p className="text-sm text-muted-foreground">剛開始量，5 分鐘後會有第一筆。</p>}
            </div>
            <div className="border-t px-4 pt-3 text-sm font-semibold text-muted-foreground sm:px-5">測速紀錄・每週三凌晨 4 點</div>
            {d.speed.length ? (
              <table className="w-full text-sm tabular-nums">
                <thead>
                  <tr className="text-left text-xs text-muted-foreground">
                    <th className="px-4 py-2 font-medium sm:pl-5">時間</th>
                    <th className="px-2 py-2 text-right font-medium">下載</th>
                    <th className="px-2 py-2 text-right font-medium">上傳</th>
                    <th className="px-4 py-2 text-right font-medium sm:pr-5">延遲</th>
                  </tr>
                </thead>
                <tbody className="divide-y border-t">
                  {[...d.speed].reverse().slice(0, 5).map((s) => (
                    <tr key={s.t} title={s.server}>
                      <td className="px-4 py-2 text-muted-foreground sm:pl-5">{md(s.t)} {hhmm(s.t)}</td>
                      <td className={cn("px-2 py-2 text-right font-semibold", s.down < 300 && "text-amber-700 dark:text-amber-400")}>{s.down}<span className="ml-0.5 text-xs font-normal text-muted-foreground">Mbps</span></td>
                      <td className="px-2 py-2 text-right">{s.up}<span className="ml-0.5 text-xs text-muted-foreground">Mbps</span></td>
                      <td className="px-4 py-2 text-right text-muted-foreground sm:pr-5">{s.ping} ms</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">還沒測過。</p>}
            <p className="border-t px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">每分鐘量一次連到中華電信 DNS、Cloudflare、Google 要多久。外網慢但路由器快，問題在中華電信；兩個都慢，問題在家裡。方案 1 Gbps，一般在 800～950 Mbps；每次測速約用 2 GB。</p>
          </WCard>

          {ag.today.length > 0 && (
            <WCard icon={Ban} title="AdGuard 擋廣告">
              {agToday && (
                <div className="flex gap-8 px-4 pt-3 sm:px-5">
                  <div><div className="text-xl font-bold tabular-nums">{agToday.q.toLocaleString()}</div><div className="text-xs text-muted-foreground">今天查詢</div></div>
                  <div><div className="text-xl font-bold tabular-nums">{agToday.blocked.toLocaleString()}</div><div className="text-xs text-muted-foreground">擋掉</div></div>
                  <div><div className="text-xl font-bold tabular-nums">{agToday.q ? Math.round((agToday.blocked / agToday.q) * 100) : 0}%</div><div className="text-xs text-muted-foreground">擋掉比例</div></div>
                </div>
              )}
              {agDaily.length > 1 && <div className="px-4 py-3 sm:px-5"><BarChart items={agDaily} unit="次" name="每天查詢次數" height="h-24" /></div>}
              <div className="border-t px-4 pt-3 pb-1 text-sm font-semibold text-muted-foreground sm:px-5">今天各裝置查了幾次<span className="ml-2 font-normal">（<span className="text-red-600 dark:text-red-400">紅色</span>是擋掉的）</span></div>
              <div className="space-y-0.5 px-2 pb-2">
                {ag.today.slice(0, 10).map((x) => (
                  <div key={x.ip} className="grid grid-cols-[minmax(0,8rem)_1fr_auto] items-center gap-3 rounded-lg px-3 py-1.5 sm:grid-cols-[minmax(0,11rem)_1fr_auto]">
                    <span className="truncate text-sm font-medium" title={x.ip}>{x.name}</span>
                    <span className="relative h-2.5 overflow-hidden rounded-full bg-muted">
                      <span className="absolute inset-y-0 left-0 rounded-full bg-primary/60" style={{ width: `${Math.max(2, (x.q / agMax) * 100)}%` }} />
                      <span className="absolute inset-y-0 left-0 rounded-full bg-red-500/80" style={{ width: `${(x.blocked / agMax) * 100}%` }} />
                    </span>
                    <span className="w-16 text-right text-sm tabular-nums text-muted-foreground">{x.q.toLocaleString()}</span>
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
              <p className="border-t px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">一小時更新一次。某台裝置的查詢量突然變成平常的好幾倍，網路監測會提醒。</p>
            </WCard>
          )}
        </div>
      </div>
    </div>
  );
}
