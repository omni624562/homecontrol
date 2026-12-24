import { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, Archive, GraduationCap, LayoutDashboard, ListTree, Plug, Radar, ShieldCheck, TriangleAlert, Unplug, Wifi } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AttackNotes } from "@/components/attack-notes";
import { EvidenceView } from "@/components/evidence-view";
import { GuardScore, OutsideLog, OutsideView } from "@/components/guard-stats";
import { NetLog } from "@/components/net-log";
import { ReconView } from "@/components/recon-view";
import { SCard } from "@/components/settings-rows";
import { TrapView } from "@/components/trap-view";
import { Fold } from "@/sec/card";
import { IntelView } from "@/components/intel-view";
import { RouterFw } from "@/components/router-fw";
import { NetWatch } from "@/components/net-watch";
import { AttackAnalysis } from "@/sec/attack";
import { EntitySheet, RiskChip } from "@/sec/entity";
import { DrillView } from "@/sec/drill";
import { DevicesView } from "@/sec/devices";
import { StoryView } from "@/sec/story";
import { VaultView } from "@/sec/vault";
import { api } from "@/lib/api";
import { setHub } from "@/lib/hub-base";
import { cn } from "@/lib/utils";
import { hhmm } from "@/sec/time";

// 資安中心（後端 sechub/）：獨立的網站，只在家裡和 VPN 用；登入跟家庭中控同一張通行證

type Tab = "home" | "inside" | "intel" | "fw" | "net" | "vault" | "story" | "drill";
// [代號, 名稱, 手機上的短名稱, 圖示]
const TABS: [Tab, string, string, typeof Radar][] = [["home", "總覽", "總覽", LayoutDashboard], ["story", "事件", "事件", ListTree], ["inside", "家裡的裝置", "裝置", Plug], ["intel", "攻擊情報", "攻擊", Radar], ["fw", "自動防禦", "防禦", ShieldCheck], ["net", "網路監測", "網路", Wifi], ["vault", "證據保險箱", "證據", Archive], ["drill", "練習", "練習", GraduationCap]];
const readTab = (): Tab => { const h = location.hash.slice(1).split("/")[0]; return TABS.some(([t]) => t === h) ? (h as Tab) : "home"; };

interface Auth { paired: boolean; device: { name: string } | null; app_port: number }
interface Part { key: string; label: string; ok: boolean; text: string; at?: number | null }
interface Overview {
  now: number; parts: Part[]; alerts: { tab: Tab; text: string; word?: string; level?: "high" | "mid" | "low"; why?: string | null; key?: string }[]; ips: number; decoy_ips: number; logins: number; shells: number; blocked: number | null;
  commands: [string, number][]; who: Record<"batch" | "person" | "agent" | "hybrid" | "unknown", number>; last: { t: number; summary: string } | null;
}

// 錄影在家庭中控：從這裡點要連過去那邊
// 用家裡的 IP 打開是 8443；用網址（路由器轉送）打開是 9443，那裡的 8443 是路由器自己的管理頁
const HUB_PORT = /^[\d.]+$|^\[|^localhost$|\.local$/.test(location.hostname) ? 8443 : 9443;
const appUrl = `https://${location.hostname}:${HUB_PORT}/`;
setHub(appUrl);

export function SecApp() {
  const [auth, setAuth] = useState<Auth | "down" | null>(null);
  const [tab, setTab] = useState<Tab>(readTab);
  const check = useCallback(() => { fetch("/api/auth").then((r) => r.json()).then(setAuth).catch(() => setAuth("down")); }, []);
  useEffect(() => {
    check();
    const onHash = () => { setTab(readTab()); scrollTo(0, 0); };
    const onFocus = () => check(); // 從家庭中控登入完回來：自動進去
    addEventListener("hashchange", onHash);
    addEventListener("focus", onFocus);
    addEventListener("plughub:unpaired", check);
    return () => { removeEventListener("hashchange", onHash); removeEventListener("focus", onFocus); removeEventListener("plughub:unpaired", check); };
  }, [check]);
  if (!auth) return null;
  if (auth === "down" || !auth.paired) {
    return (
      <main className="mx-auto flex min-h-svh max-w-sm flex-col items-center justify-center gap-4 px-6 text-center">
        <img src="/icon.svg" alt="" className="size-16" />
        <h1 className="text-2xl font-bold">資安中心</h1>
        {auth === "down" ? <><p className="text-muted-foreground">現在連不上，等一下再試。</p><Button onClick={check}>再試一次</Button></> : (
          <>
            <p className="text-muted-foreground">用家庭中控的登入。先在這台裝置打開家庭中控登入，再回來這裡。</p>
            <Button asChild><a href={appUrl} target="_blank" rel="noreferrer">打開家庭中控<ArrowUpRight /></a></Button>
          </>
        )}
      </main>
    );
  }
  return (
    <div className="min-h-svh bg-neutral-50 dark:bg-background">
      <header className="sticky top-0 z-20 border-b bg-neutral-50/90 backdrop-blur-md dark:bg-background/90">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 px-4 pt-[env(safe-area-inset-top)] sm:px-6">
          <a href="#home" className="flex items-center gap-2 py-3 text-lg font-bold"><img src="/icon.svg" alt="" className="size-7" />資安中心</a>
          <a href={appUrl} className="ml-auto flex items-center gap-1 py-3 text-sm text-muted-foreground hover:text-foreground sm:order-last">家庭中控<ArrowUpRight className="size-4" aria-hidden /></a>
          <nav className="-mx-2 grid w-[calc(100%+1rem)] grid-cols-8 sm:mx-0 sm:flex sm:w-auto sm:gap-1" aria-label="頁面">
            {TABS.map(([t, label, short, I]) => (
              <a key={t} href={`#${t}`} aria-current={tab === t ? "page" : undefined}
                className={cn("flex flex-col items-center gap-1 border-b-2 py-2 text-xs whitespace-nowrap sm:flex-row sm:gap-1.5 sm:px-3 sm:py-3 sm:text-sm", tab === t ? "border-primary font-semibold" : "border-transparent text-muted-foreground hover:text-foreground")}>
                <I className="size-5 sm:size-4" aria-hidden /><span className="sm:hidden" aria-hidden>{short}</span><span className="max-sm:sr-only">{label}</span>
              </a>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-5 sm:px-6">
        {tab === "home" && <Home />}
        {tab === "story" && <StoryView />}
        <EntitySheet />
        {tab === "intel" && (
          <div className="space-y-5">
            <AttackAnalysis /><IntelView /><AttackNotes />
            <Fold label="敲家裡 App 的人" hint="誘餌以外，直接來找家庭中控的：從哪裡來、在找什麼、是誰"><OutsideView /></Fold>
            <Fold label="App 的陷阱、慢慢偵察" hint="掉進假網站的、好幾個星期一點一點試的"><div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0"><TrapView /><ReconView /></div></Fold>
          </div>
        )}
        {tab === "fw" && <RouterFw />}
        {tab === "inside" && <DevicesView />}
        {tab === "net" && <NetWatch side={<SCard icon={Unplug} title="斷線紀錄"><NetLog /></SCard>} />}
        {tab === "drill" && <DrillView />}
        {tab === "vault" && <Vault />}
      </main>
    </div>
  );
}

function Vault() {
  const [picked] = useState(() => { try { return !!sessionStorage.getItem("evidence-ip"); } catch { return false; } });  // 從地圖點某個 IP 過來：直接打開
  return (
    <div className="space-y-5">
      <VaultView />
      <Fold label="外面連進來的每一筆" hint="誰進來過、誰被擋、封鎖中的來源（可以解除）"><OutsideLog /></Fold>
      <Fold label="搜尋和下載證據" hint="依 IP、日期查，下載 CSV 報案用" start={picked}><EvidenceView /></Fold>
    </div>
  );
}

function Num({ v, label, tab }: { v: number; label: string; tab: Tab }) {
  return (
    <a href={`#${tab}`} className="rounded-xl border bg-card px-4 py-3 hover:bg-muted/60">
      <span className="block text-3xl font-bold tabular-nums">{v.toLocaleString()}</span>
      <span className="text-sm text-muted-foreground">{label}</span>
    </a>
  );
}

function Home() {
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    const load = () => api<Overview>("GET", "/api/overview").then((r) => { setD(r); setErr(false); }).catch(() => setErr(true));
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);
  if (!d) return err ? <p className="text-muted-foreground">讀不到資料，等一下會再試。</p> : <div className="h-48 animate-pulse rounded-xl bg-muted" />;
  const bad = d.parts.filter((p) => !p.ok);
  const calm = !bad.length && !d.alerts.length;
  return (
    <div className="space-y-5">
      <section className={cn("rounded-xl border p-5", calm ? "border-emerald-600/40 bg-emerald-50 dark:bg-emerald-500/10" : "border-amber-500/50 bg-amber-50 dark:bg-amber-500/10")}>
        <h1 className="flex items-center gap-2 text-xl font-bold">
          {calm ? <ShieldCheck className="size-6 text-emerald-700 dark:text-emerald-400" aria-hidden /> : <TriangleAlert className="size-6 text-amber-700 dark:text-amber-400" aria-hidden />}
          {calm ? "一切正常，不用做什麼" : "有事情可以看一下"}
        </h1>
        {calm ? <p className="mt-1 text-sm text-muted-foreground">外面一直有人在敲門和試密碼，那是平常的；他們碰到的是誘餌，不是你家。</p> : (
          <ul className="mt-2 space-y-1.5">
            {d.alerts.map((a) => (
              <li key={a.text} className="flex flex-wrap items-baseline gap-x-2">
                {a.word && <RiskChip word={a.word} score={0} level={a.level} />}
                <a href={a.key ? `#story/${encodeURIComponent(a.key)}` : `#${a.tab}`} className="underline decoration-dotted underline-offset-4">{a.text}</a>
                {a.why && <span className="basis-full text-sm text-muted-foreground sm:basis-auto">{a.why}</span>}
              </li>
            ))}
            {bad.map((p) => <li key={p.key}>{p.label}：{p.text}</li>)}
          </ul>
        )}
      </section>

      <GuardScore />

      <section aria-label="24 小時" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Num v={d.ips} label="24 小時敲門的 IP" tab="intel" />
        <Num v={d.decoy_ips} label="碰了誘餌的 IP" tab="intel" />
        <Num v={d.logins} label="試密碼的次數" tab="intel" />
        <Num v={d.shells} label="進到假系統的次數" tab="intel" />
      </section>

      <div className="grid items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0">
        <div className="space-y-5">
        <AttackAnalysis compact />
        <section className="overflow-hidden rounded-xl border bg-card">
          <h2 className="border-b px-5 py-3 font-semibold">Claude 最近的分析</h2>
          <div className="px-5 py-4 text-sm leading-relaxed">
            {d.last ? <><p>{d.last.summary}</p><p className="mt-1 text-xs text-muted-foreground">{hhmm(d.last.t)}</p></> : <p className="text-muted-foreground">還沒有，誘餌有新東西時每 3 小時看一次。</p>}
          </div>
          {d.commands.length > 0 && (
            <div className="border-t px-5 py-4 text-sm">
              <h3 className="mb-1.5 font-medium">24 小時內在假系統打的指令</h3>
              <ul className="space-y-1">{d.commands.map(([c, n]) => <li key={c} className="flex gap-3"><code className="min-w-0 flex-1 truncate text-[13px]" title={c}>{c}</code><span className="shrink-0 tabular-nums text-muted-foreground">{n} 次</span></li>)}</ul>
            </div>
          )}
        </section>
        </div>
        <section className="overflow-hidden rounded-xl border bg-card">
          <h2 className="border-b px-5 py-3 font-semibold">每個部分有沒有在跑</h2>
          <ul className="divide-y">
            {d.parts.map((p) => (
              <li key={p.key} className="flex items-center gap-3 px-5 py-3 text-sm">
                <span className={cn("size-2.5 shrink-0 rounded-full", p.ok ? "bg-emerald-600" : "bg-amber-500")} aria-label={p.ok ? "正常" : "要看一下"} role="img" />
                <span className="min-w-0 flex-1"><span className="block font-medium">{p.label}</span><span className="text-muted-foreground">{p.text}</span></span>
                {p.at && <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{hhmm(p.at)}</span>}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
