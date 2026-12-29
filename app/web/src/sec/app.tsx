import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUpRight, Archive, ChevronRight, GraduationCap, LayoutDashboard, ListTree, Plug, Radar, ShieldCheck, TriangleAlert, Unplug, Wifi } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { LoadFail, Stale } from "@/components/sec-ui";
import { AttackNotes } from "@/components/attack-notes";
import { EvidenceView } from "@/components/evidence-view";
import { decideCount, GuardScore, OutsideLog, OutsideView, useGuard } from "@/components/guard-stats";
import { NetLog } from "@/components/net-log";
import { ReconView } from "@/components/recon-view";
import { SCard } from "@/components/settings-rows";
import { TrapView } from "@/components/trap-view";
import { Fold } from "@/sec/card";
import { IntelView } from "@/components/intel-view";
import { RouterFw } from "@/components/router-fw";
import { NetWatch } from "@/components/net-watch";
import { AttackAnalysis } from "@/sec/attack";
import { EntitySheet, NEED, NeedChip, type Need } from "@/sec/entity";
import { DrillView } from "@/sec/drill";
import { DevicesView } from "@/sec/devices";
import { StoryView } from "@/sec/story";
import { VaultView } from "@/sec/vault";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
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
  now: number; parts: Part[]; alerts: { tab: Tab; text: string; need?: Need; word?: string; level?: "high" | "mid" | "low"; why?: string | null; key?: string }[]; ips: number; decoy_ips: number; logins: number; shells: number; blocked: number | null;
  commands: [string, number][]; who: Record<"batch" | "person" | "agent" | "hybrid" | "unknown", number>; last: { t: number; summary: string } | null;
}

// 錄影在家庭中控：從這裡點要連過去那邊
// 用家裡的 IP 打開是 8443；用網址（路由器轉送）打開是 9443，那裡的 8443 是路由器自己的管理頁
const HUB_PORT = /^[\d.]+$|^\[|^localhost$|\.local$/.test(location.hostname) ? 8443 : 9443;
const appUrl = `https://${location.hostname}:${HUB_PORT}/`;
setHub(appUrl);

// 每一頁上次捲到哪裡（只記這次打開網站的期間）：換到別頁再回來，接著原本的地方看
const seen: Partial<Record<Tab, number>> = {};
let stopRestore = () => {};

/** 換頁之後捲回上次的位置。那一頁的資料是換過去才讀的，高度夠了才捲得到，所以內容長出來的時候再試；
 * 你自己動了畫面、或過了 4 秒，就不再動它。 */
function restore(y: number) {
  stopRestore();
  scrollTo(0, 0);
  if (!y) return;
  const put = () => { if (document.documentElement.scrollHeight - innerHeight >= y - 2) scrollTo(0, y); };
  const ro = new ResizeObserver(put);
  const keys = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
  const end = () => {
    ro.disconnect();
    clearTimeout(timer);
    keys.forEach((k) => removeEventListener(k, end));
    stopRestore = () => {};
  };
  const timer = setTimeout(end, 4000);
  keys.forEach((k) => addEventListener(k, end, { passive: true }));
  ro.observe(document.body);
  stopRestore = end;
  requestAnimationFrame(put);
}

export function SecApp() {
  const [auth, setAuth] = useState<Auth | "down" | null>(null);
  const [tab, setTab] = useState<Tab>(readTab);
  const shown = useRef(tab);
  const check = useCallback(() => { fetch("/api/auth").then((r) => r.json()).then(setAuth).catch(() => setAuth("down")); }, []);
  useEffect(() => {
    check();
    const onHash = () => {
      const next = readTab();
      const moved = next !== shown.current;
      shown.current = next;
      setTab(next);
      // 換頁：回到那一頁上次看到的地方（連到某一件、某一區的網址除外，那邊自己會捲過去）。
      // 同一頁裡跳到某一件、按上一頁關掉面板，位置都不動
      if (moved) restore(location.hash.includes("/") ? 0 : seen[next] ?? 0);
    };
    const onScroll = () => { if (!document.querySelector('[role="dialog"]')) seen[shown.current] = scrollY; };  // 面板開著的時候，有些瀏覽器會把頁面固定在 0：那不算
    const onFocus = () => check(); // 從家庭中控登入完回來：自動進去
    addEventListener("hashchange", onHash);
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("focus", onFocus);
    addEventListener("plughub:unpaired", check);
    return () => { removeEventListener("hashchange", onHash); removeEventListener("scroll", onScroll); removeEventListener("focus", onFocus); removeEventListener("plughub:unpaired", check); };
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
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-4 px-4 pt-[env(safe-area-inset-top)] sm:px-6 xl:gap-x-6">
          <a href="#home" className="flex items-center gap-2 py-3 text-lg font-bold"><img src="/icon.svg" alt="" className="size-7" />資安中心</a>
          <a href={appUrl} className="ml-auto flex items-center gap-1 py-3 text-sm text-muted-foreground hover:text-foreground lg:order-last">家庭中控<ArrowUpRight className="size-4" aria-hidden /></a>
          <nav className="-mx-2 grid w-[calc(100%+1rem)] grid-cols-8 lg:mx-0 lg:flex lg:w-auto lg:gap-1" aria-label="頁面">
            {TABS.map(([t, label, short, I]) => (
              <a key={t} href={`#${t}`} aria-current={tab === t ? "page" : undefined} onClick={() => { if (tab === t) { stopRestore(); scrollTo({ top: 0, behavior: "smooth" }); } }}
                className={cn("flex flex-col items-center gap-1 border-b-2 py-2 text-xs whitespace-nowrap lg:flex-row lg:gap-1.5 lg:px-2 lg:py-3 lg:text-sm xl:px-3", tab === t ? "border-primary font-semibold" : "border-transparent text-muted-foreground hover:text-foreground")}>
                <I className="size-5 lg:size-4" aria-hidden /><span className="lg:hidden" aria-hidden>{short}</span><span className="max-lg:sr-only">{label}</span>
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
            <IntelView />
            <Fold label="敲家裡 App 的人" hint="誘餌以外，直接來找家庭中控的：Claude 每週的筆記、從哪裡來、在找什麼"><div className="space-y-4"><AttackNotes /><OutsideView /></div></Fold>
            <Fold label="App 的誘餌、慢慢偵察" hint="直接敲 IP、被送進假登入頁的；好幾個星期一點一點試的"><div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2 [&>*]:min-w-0"><TrapView /><ReconView /></div></Fold>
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
      <Fold label="外面連進來的每一筆" hint="封鎖中的來源（可以解除）、家人的登入、被擋下的"><OutsideLog /></Fold>
      <Fold label="搜尋和下載證據" hint="依 IP、日期查，下載 CSV 報案用" start={picked}><EvidenceView /></Fold>
    </div>
  );
}

function Num({ v, label, tab }: { v: number; label: string; tab: Tab }) {
  return (
    <a href={`#${tab}`} className="rounded-xl border bg-card px-4 py-3 hover:bg-muted/60">
      <span className="block text-2xl font-semibold tabular-nums">{v.toLocaleString()}</span>
      <span className="text-sm text-muted-foreground">{label}</span>
    </a>
  );
}

// 哪個部分停了 → 到哪裡看、哪裡修
const PART_AT: Record<string, string> = { decoy: "#intel", knock: "#net", inside: "#inside", machines: "#inside", vault: "#vault", fw: "#fw", app: appUrl };

function Home() {
  const { d, err, retry } = useLoad<Overview>("/api/overview", 60000);
  const guard = useGuard(30);
  const [busy, setBusy] = useState(false);
  if (!d) return err ? <LoadFail retry={retry} /> : <div className="h-48 animate-pulse rounded-xl bg-muted" />;
  const bad = d.parts.filter((p) => !p.ok);
  const ask = decideCount(guard.s);  // 在等你回答的（事件頁最上面「要處理」）
  // 三級說法：有要處理的才用黃色；只有「看一下」的還是綠色（沒有人進來，有空看一眼就好）
  const need = (a: Overview["alerts"][number]): Need => a.need ?? "look";
  const dos = d.alerts.filter((a) => need(a) === "do").length + bad.length + ask;
  const looks = d.alerts.filter((a) => need(a) === "look").length;
  const sure = !!guard.s;  // 入口的資料還沒讀到：先不要說「不用處理」
  const known = async () => {
    setBusy(true);
    try {
      await api("POST", "/api/vault/seen");
      retry();
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const head = !dos && !sure ? (guard.err ? "有一部分現在讀不到" : "正在看有沒有事…") : dos ? (dos === ask ? `沒有人闖進來，有 ${ask} 件${NEED.do}` : `有 ${dos} 件${NEED.do}`) : looks ? `沒有${NEED.do}的，有 ${looks} 件${NEED.look}就好` : `現在沒事，${NEED.none}`;
  return (
    <div className="space-y-5">
      <Stale err={err} retry={retry} />
      <section className={cn("rounded-xl border px-4 py-4 sm:p-5", !dos && !sure ? "bg-card" : dos ? "border-amber-500/50 bg-amber-50 dark:bg-amber-500/10" : "border-emerald-600/40 bg-emerald-50 dark:bg-emerald-500/10")}>
        <h1 className="flex items-center gap-2 text-xl font-bold">
          {!dos && !sure ? <ShieldCheck className="size-6 shrink-0 text-muted-foreground" aria-hidden /> : dos ? <TriangleAlert className="size-6 shrink-0 text-amber-700 dark:text-amber-400" aria-hidden /> : <ShieldCheck className="size-6 shrink-0 text-emerald-700 dark:text-emerald-400" aria-hidden />}
          {head}
        </h1>
        {dos + looks === 0 && !sure ? (
          guard.err ? <p className="mt-1 text-sm text-muted-foreground">誰敲過家裡的 App 還沒讀到，所以不能說沒事。<button type="button" className="tap ml-1 text-primary hover:underline" onClick={() => { void guard.load(); }}>再試一次</button></p> : null
        ) : dos + looks === 0 ? (
          <p className="mt-1 text-sm text-muted-foreground">外面一直有人在敲門和試密碼，那是平常的；他們碰到的是誘餌，不是你家。</p>
        ) : (
          <ul className="mt-2.5 space-y-2">
            {ask > 0 && <li className="flex flex-wrap items-baseline gap-x-2"><NeedChip need="do" /><a href="#story" className="underline decoration-dotted underline-offset-4">有 {ask} 個問題在等你回答</a></li>}
            {bad.map((p) => <li key={p.key} className="flex flex-wrap items-baseline gap-x-2"><NeedChip need="do" /><span className="min-w-0">{p.label}：{p.text}</span><a href={PART_AT[p.key] ?? "#home"} className="text-sm text-primary hover:underline">去看</a></li>)}
            {d.alerts.map((a) => (
              <li key={a.text} className="flex flex-wrap items-baseline gap-x-2">
                <NeedChip need={need(a)} />
                <a href={a.key ? `#story/${encodeURIComponent(a.key)}` : `#${a.tab}`} className="min-w-0 break-words underline decoration-dotted underline-offset-4">{a.text}</a>
                {a.tab === "vault" && <Button size="sm" variant="outline" className="bg-background" disabled={busy} onClick={known}>我知道了</Button>}
                {a.why && <span className="basis-full text-sm text-muted-foreground sm:basis-auto">{a.why}</span>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <GuardScore g={guard} />

      {/* 手機：數字、做到哪一步、每個部分；電腦：左邊做到哪一步，右邊數字和每個部分 */}
      <div className="grid items-start gap-5 lg:grid-cols-2 lg:grid-rows-[auto_1fr] [&>*]:min-w-0">
        <section aria-label="24 小時" className="grid grid-cols-2 gap-3 lg:col-start-2 lg:row-start-1">
          <Num v={d.ips} label="24 小時來過的 IP" tab="intel" />
          <Num v={d.decoy_ips} label="碰了誘餌的 IP" tab="intel" />
          <Num v={d.logins} label="試密碼的次數" tab="intel" />
          <Num v={d.shells} label="進到誘餌裡面的次數" tab="intel" />
        </section>
        <div className="lg:col-start-1 lg:row-span-2 lg:row-start-1"><AttackAnalysis compact /></div>
        {/* 有事才講：都在跑就收成一行，有哪個停了才自己打開 */}
        <details className="group overflow-hidden rounded-xl border bg-card lg:col-start-2 lg:row-start-2" open={bad.length > 0 || undefined}>
          <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-3 hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
            <span className={cn("size-2.5 shrink-0 rounded-full", bad.length ? "bg-amber-600" : "bg-emerald-600")} aria-hidden />
            <span className="min-w-0 flex-1 font-semibold">{bad.length ? `${bad.length} 個部分${NEED.do}` : `${d.parts.length} 個部分都在跑`}</span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
          </summary>
          <ul className="divide-y border-t">
            {d.parts.map((p) => (
              <li key={p.key} className="flex items-center gap-3 px-4 py-3 text-sm sm:px-5">
                <span className={cn("size-2.5 shrink-0 rounded-full", p.ok ? "bg-emerald-600" : "bg-amber-600")} aria-label={p.ok ? "正常" : NEED.do} role="img" />
                <span className="min-w-0 flex-1"><span className="block font-medium">{p.label}</span><span className="text-muted-foreground">{p.text}</span></span>
                {p.at && <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{hhmm(p.at)}</span>}
              </li>
            ))}
          </ul>
        </details>
      </div>
    </div>
  );
}
