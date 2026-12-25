import { lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { Activity, AlertCircle, ArrowUpRight, BarChart3, CheckCircle2, ChevronLeft, ChevronRight, MonitorSmartphone, Plug, Server, ShieldCheck, Wifi } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { JetsonCard } from "@/components/jetson-card";
import type { NetEvent } from "@/components/net-log";
import type { Check, WatchData } from "@/components/net-watch";
import { PlugHealth } from "@/components/plug-health";
import { SCard } from "@/components/settings-rows";
import { UsageList } from "@/components/setup-bits";
import { api } from "@/lib/api";
import { useHub } from "@/lib/hub";
import { secUrl } from "@/lib/sec-url";
import { cn } from "@/lib/utils";
import { Moved } from "@/pages/security";

// 管理的清單（StatusSummary：一句結論，加每一列的重點）和點進去的細節頁：#status/devices、#status/system。
// 安全、網路狀況搬到資安中心了：舊的 #status/guard、#status/net 顯示「搬走了」。只打 #status 的舊連結帶到「管理」。

type Area = "net" | "plugs" | "host";
type Page = "net" | "devices" | "system";
type Tone = "ok" | "warn" | "bad" | "wait";
type Row = [string, ReactNode, Tone?];
const AREAS: Record<Area, { title: string; icon: React.ElementType; href: string }> = {
  net: { title: "網路", icon: Wifi, href: "#net" },
  plugs: { title: "插座", icon: Plug, href: "#status/system/plugs" },
  host: { title: "系統", icon: Server, href: "#status/system" },
};
const PAGES: Record<Exclude<Page, "net">, { title: string }> = { devices: { title: "裝置與權限" }, system: { title: "系統" } };
// 舊的網址：#status/plugs、#status/host、#status/s-xxx
const OLD: Record<string, Page> = { plugs: "system", host: "system", "s-plughealth": "system", "s-net": "net", "s-netlog": "net", "s-jetson": "system", "s-usage": "system" };
// 設定頁很大：管理用的那幾張卡片用到才載入
const AdminDevices = lazy(() => import("@/pages/settings").then((m) => ({ default: m.AdminDevices })));
const AdminPi = lazy(() => import("@/pages/settings").then((m) => ({ default: m.AdminPi })));
const PlugNetCheck = lazy(() => import("@/pages/settings").then((m) => ({ default: m.PlugNetCheck })));
const PILL: Record<Tone, [string, string]> = {
  ok: ["正常", "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300"],
  warn: ["要注意", "bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"],
  bad: ["有問題", "bg-red-50 text-red-800 dark:bg-red-500/15 dark:text-red-300"],
  wait: ["讀取中", "bg-muted text-muted-foreground"],
};
const worst = (...t: Tone[]): Tone => (t.includes("bad") ? "bad" : t.includes("warn") ? "warn" : t.includes("wait") ? "wait" : "ok");
const checkTone = (cs: Check[]): Tone => worst(...cs.map((c): Tone => (c.status === "bad" || c.status === "drift" ? "bad" : c.status === "warn" ? "warn" : "ok")));
const notOk = (xs: Check[]) => xs.filter((c) => c.status !== "ok" && c.status !== "unknown" && c.status !== "info");
const md = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const mins = (s: number) => (s < 3600 ? `${Math.max(1, Math.round(s / 60))} 分鐘` : `${Math.round(s / 3600)} 小時`);
const EVENT: Record<string, string> = { wan: "外網斷了", wifi: "Wi-Fi 斷了", ap: "基地台卡住", power: "停電" };

function readArea(): Page | "guard" | null {
  const p = location.hash.slice(1).split("/")[1] || "";
  return p === "guard" || p === "s-guard" ? "guard" : p === "net" || p in PAGES ? (p as Page) : OLD[p] || null;
}
function useArea(): Page | "guard" | null {
  const [a, setA] = useState(readArea);
  useEffect(() => {
    const on = () => { setA(readArea()); window.scrollTo({ top: 0 }); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return a;
}

interface Guard { blocked: number; orgs: number; strong: number; alerts: unknown[]; active: unknown[] }
interface PlugH { name: string; drops: number; level: string }
interface Vis { configured: boolean; ok?: boolean }
interface Rec { configured: boolean; ok?: boolean; disk?: { free_gb: number } }

function useStatusCards() {
  const { state } = useHub();
  const [g, setG] = useState<Guard | null>(null);
  const [w, setW] = useState<WatchData | null>(null);
  const [ph, setPh] = useState<PlugH[] | null>(null);
  const [ev, setEv] = useState<NetEvent[] | null>(null);
  const [vis, setVis] = useState<Vis | null>(null);
  const [rec, setRec] = useState<Rec | null>(null);
  useEffect(() => {
    api<Guard>("GET", "/api/guard/stats?days=7").then(setG).catch(() => {});
    api<WatchData>("GET", "/api/netwatch").then(setW).catch(() => {});
    api<{ plugs: PlugH[] }>("GET", "/api/net/plug-health").then((d) => setPh(d.plugs || [])).catch(() => {});
    api<{ events: NetEvent[] }>("GET", "/api/net/events?days=30").then((d) => setEv(d.events || [])).catch(() => {});
    api<Vis>("GET", "/api/vision").then(setVis).catch(() => {});
    api<Rec>("GET", "/api/recorder").then(setRec).catch(() => {});
  }, []);
  const cs = (group: string) => (w?.checks || []).filter((c) => c.group === group);
  const chk = (group: string, label: string) => cs(group).find((c) => c.label === label);

  // 有人拿通行證在試、可能是自己人被擋：細節在資安中心，這裡只講有沒有事
  const gTone: Tone = !g ? "wait" : g.strong ? "bad" : g.alerts.length ? "warn" : "ok";
  const secText = !g ? "…" : g.strong ? `有裝置驗證失敗 ${g.strong} 次，去看是誰` : g.alerts.length ? `${g.alerts.length} 件要你決定` : "攻擊、事件、網路監測、證據：獨立的網站，同一個登入";

  // 插座：在線、常斷線、30 天斷幾次
  const plugs = state?.plugs || [];
  const off = plugs.filter((p) => !p.online);
  const flaky = (ph || []).filter((p) => p.level === "bad");
  const pTone: Tone = !ph ? "wait" : off.length ? "warn" : "ok";  // 常斷線只是提醒（首頁鈴鐺也可以先不提醒），不算要注意
  const plugRows: Row[] = [
    ["在線", off.length ? `${plugs.length - off.length}/${plugs.length}・${off.slice(0, 2).map((p) => p.name).join("、")} 離線` : `${plugs.length} 個都在線`, off.length ? "warn" : undefined],
    ["常斷線", !ph ? "…" : flaky.length ? `${flaky.slice(0, 2).map((p) => p.name).join("、")}${flaky.length > 2 ? ` 等 ${flaky.length} 個` : ""}` : "沒有"],
    ["30 天內", !ph ? "…" : `共斷線 ${ph.reduce((n, p) => n + p.drops, 0)} 次`],
  ];

  // 網路：外網、路由器檢查、最近一次大斷線
  const wan = cs("wan");
  const lat = w?.lat[w.lat.length - 1];
  const big = (ev || []).filter((e) => e.kind !== "plug").sort((a, b) => b.start - a.start)[0];
  const quality = cs("quality");
  const nTone: Tone = !w ? "wait" : worst(checkTone(wan), checkTone(quality));
  const people = state?.people || [];
  const netRows: Row[] = [
    ...(people.length ? [["在家", `${people.filter((p) => p.home).length}／${people.length} 人`] as Row] : []),
    ["外網", !w ? "…" : `${chk("wan", "外網")?.detail || "—"}${lat?.wan != null ? `・延遲 ${Math.round(lat.wan)} ms` : ""}`],
    ["路由器檢查", !w ? "…" : notOk(wan).length ? `${notOk(wan).length} 項要看：${notOk(wan)[0].label}` : `${wan.length} 項都正常`, notOk(wan).length ? "warn" : undefined],
    // 網路監測（DNS、延遲…）有要看的也列出來：右邊的標籤把它算進去了，這裡不講的話，上面那句會說「都正常」、標籤卻寫「要注意」
    ...(notOk(quality).length ? [["網路監測", `${notOk(quality).length} 項要看：${notOk(quality)[0].label}`, checkTone(quality) === "bad" ? "bad" : "warn"] as Row] : []),
    ["最近斷線", !ev ? "…" : big ? `${md(big.start)} ${EVENT[big.kind] || "斷線"}${big.end ? ` ${mins(big.end - big.start)}` : "（還沒好）"}` : "30 天都沒斷"],
  ];

  // 主機：樹莓派、Jetson、備份（憑證到期也算這裡）
  const pi = cs("pi");
  const js = cs("jetson");
  const temp = (xs: Check[]) => xs.find((c) => c.label === "溫度")?.detail;
  const disk = (xs: Check[]) => xs.find((c) => c.label === "硬碟")?.detail?.replace("用了 ", "硬碟 ");
  const b = state?.backup;
  const jOk = (!vis?.configured || !!vis.ok) && (!rec?.configured || !!rec.ok);
  const hTone: Tone = !w ? "wait" : worst(checkTone(pi), checkTone(js), b?.ok === false || !b?.configured ? "warn" : "ok", vis && rec && !jOk ? "warn" : "ok");
  const piBad = notOk(pi);
  const hostRows: Row[] = [
    ["樹莓派", !w ? "…" : piBad.length ? `${piBad[0].label}：${piBad[0].detail}` : [temp(pi), disk(pi)].filter(Boolean).join("・") || "正常", piBad.length ? "warn" : undefined],
    ["Jetson", !vis || !rec ? "…" : !jOk ? "錄影或影像辨識連不上" : notOk(js).length ? `${notOk(js)[0].label}：${notOk(js)[0].detail}` : [temp(js), rec.disk ? `錄影硬碟剩 ${Math.round(rec.disk.free_gb)} GB` : null].filter(Boolean).join("・") || "正常", (vis && rec && !jOk) || notOk(js).length ? "warn" : undefined],
    ["備份", !b?.configured ? "沒有設定" : b.ok === false ? "上次失敗" : b.latest ? `每天・最新 ${b.latest.replace(/^plughub-|\.tar\.gz$/g, "").slice(0, 10).replace(/^\d{4}-0?(\d+)-0?(\d+)$/, "$1/$2")}` : "還沒有", b?.ok === false || !b?.configured ? "warn" : undefined],
  ];

  const cards: [Area, Tone, Row[]][] = [["net", nTone, netRows], ["plugs", pTone, plugRows], ["host", hTone, hostRows]];
  const ready = gTone !== "wait" && cards.every(([, t]) => t !== "wait");
  const issues: { text: string; t?: Tone }[] = [...(gTone === "bad" || gTone === "warn" ? [{ text: `資安中心：${secText}`, t: gTone }] : []),
    ...cards.flatMap(([a, , rows]) => rows.filter(([, , t]) => t === "warn" || t === "bad").map(([k, v, t]) => ({ text: `${AREAS[a].title}・${k}：${typeof v === "string" ? v : ""}`, t })))];
  return { cards, sec: { text: secText, tone: gTone }, ready, issues };
}

const ROW = "flex items-center gap-3 px-4 py-3.5 transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none sm:px-5";
const tint = (t?: Tone) => cn(t === "warn" && "text-amber-700 dark:text-amber-300", t === "bad" && "text-red-700 dark:text-red-300");

function Plain({ href, icon: I, label, out, children }: { href: string; icon: React.ElementType; label: string; out?: boolean; children: ReactNode }) {
  const Go = out ? ArrowUpRight : ChevronRight;
  return (
    <a href={href} className={ROW}>
      <I className="size-5 shrink-0 text-primary" aria-hidden />
      <span className="min-w-0 flex-1"><span className="block font-medium leading-snug">{label}</span><span className="mt-0.5 block text-sm leading-snug text-muted-foreground">{children}</span></span>
      <Go className="size-4 shrink-0 text-muted-foreground" aria-hidden />
    </a>
  );
}

// 管理的清單：一句結論，加每一列的重點（點進去看細節）
export function StatusSummary() {
  const { cards, sec, ready, issues } = useStatusCards();
  return (
    <SCard id="s-status" icon={Activity} title="家裡狀況">
      {ready && <Verdict issues={issues} />}
      {cards.map(([area, tone, rows]) => {
        const { title, icon: I } = AREAS[area];
        const [word, cls] = PILL[tone];
        return (
          <a key={area} href={AREAS[area].href} className={ROW}>
            <I className="size-5 shrink-0 text-primary" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="block font-medium leading-snug">{title}</span>
              <span className="mt-0.5 block text-sm leading-snug text-muted-foreground">
                {rows.map(([k, v, t], i) => <span key={k}>{i > 0 && "・"}{k} <span className={tint(t)}>{v}</span></span>)}
              </span>
            </span>
            <span className={cn("shrink-0 rounded-full px-2.5 py-1 text-sm font-medium", cls)}>{word}</span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          </a>
        );
      })}
      <Plain href="#status/devices" icon={MonitorSmartphone} label="裝置與權限">誰可以進來：加一台、在外面用、看攝影機、HTTPS</Plain>
      <Plain href={secUrl()} icon={ShieldCheck} label="資安中心" out><span className={tint(sec.tone)}>{sec.text}</span></Plain>
    </SCard>
  );
}

// 一句話結論：從下面四張卡算，說法跟卡片一致
function Verdict({ issues }: { issues: { text: string; t?: Tone }[] }) {
  const n = issues.length;
  const bad = issues.some((x) => x.t === "bad");
  return (
    <div className={cn("flex items-start gap-3 px-4 py-3.5 sm:px-5",
      bad ? "bg-red-50 text-red-950 dark:bg-red-500/15 dark:text-red-100" : n ? "bg-amber-50 text-amber-950 dark:bg-amber-500/15 dark:text-amber-100" : "bg-emerald-50 text-emerald-950 dark:bg-emerald-500/15 dark:text-emerald-100")}>
      {n ? <AlertCircle className="mt-0.5 size-5 shrink-0" aria-hidden /> : <CheckCircle2 className="mt-0.5 size-5 shrink-0" aria-hidden />}
      <p className="min-w-0 flex-1 leading-relaxed">
        {n ? <><b>有 {n} 件要注意：</b>{issues.slice(0, 2).map((x) => x.text).join("；")}{n > 2 ? " 等" : ""}</> : <><b>都正常。</b>網路、插座、系統都沒事</>}
      </p>
    </div>
  );
}

const Wait = <div className="h-40 animate-pulse rounded-xl bg-muted" />;

function Detail({ area }: { area: Exclude<Page, "net"> }) {
  // 從「插座」那一列進來：捲到插座連線（卡片是慢慢載入的，等一下再捲）
  useEffect(() => {
    if (!location.hash.endsWith("/plugs")) return;
    const t = setTimeout(() => document.getElementById("s-plughealth")?.scrollIntoView({ behavior: "smooth", block: "start" }), 600);
    return () => clearTimeout(t);
  }, []);
  if (area === "devices") return <Suspense fallback={Wait}><div className="space-y-6"><AdminDevices /></div></Suspense>;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <div className="min-w-0 space-y-4">
        <Suspense fallback={Wait}><AdminPi /></Suspense>
        <JetsonCard />
        <details className="group rounded-xl border bg-card">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 font-medium hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
            <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
            <BarChart3 className="size-4 shrink-0 text-primary" aria-hidden />功能使用統計
          </summary>
          <div className="border-t"><UsageList /></div>
        </details>
      </div>
      <SCard id="s-plughealth" icon={Plug} title="插座連線">
        <Suspense fallback={null}><PlugNetCheck /></Suspense>
        <PlugHealth />
      </SCard>
    </div>
  );
}

export function StatusPage() {
  const area = useArea();
  useEffect(() => { if (!area) location.replace("#admin"); }, [area]);
  if (!area) return <></>;
  if (area === "guard" || area === "net") return <Moved title={area === "net" ? "網路狀況" : "安全"} tab={area === "net" ? "net" : "story"} />;
  const a = PAGES[area];
  return (
    <>
      <PageHeader title={a.title}
        sub={<a href="#admin" className="inline-flex items-center text-primary hover:underline"><ChevronLeft className="-ml-1 size-4" aria-hidden />管理</a>} />
      <div className="no-grid mx-auto max-w-[112rem] space-y-4 px-4 py-4 sm:px-6 lg:px-8">
        <Detail area={area} />
      </div>
    </>
  );
}
