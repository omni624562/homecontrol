import { useEffect, useState } from "react";
import { Activity, AlertCircle, BarChart3, CheckCircle2, Lock, Plug, Server, ShieldCheck } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { GuardStatsView } from "@/components/guard-stats";
import { JetsonCard } from "@/components/jetson-card";
import { NetLog } from "@/components/net-log";
import { NetWatch } from "@/components/net-watch";
import { PlugHealth } from "@/components/plug-health";
import { SCard, SRow } from "@/components/settings-rows";
import { UsageList } from "@/components/setup-bits";
import { useTodos } from "@/components/todo-card";
import { api } from "@/lib/api";
import { useHub } from "@/lib/hub";
import { cn } from "@/lib/utils";

// 家裡狀況：會回來看的（安全、插座連線、網路、主機）。開關都在設定，每區右上「設定 ›」跳過去
// 網址 #status/s-guard 之類：捲到那一區

const Set = ({ to }: { to: string }) => (
  <a href={`#settings/${to}`} className="shrink-0 rounded px-1.5 py-0.5 font-medium text-primary hover:underline">設定 ›</a>
);

function Verdict() {
  const t = useTodos();
  if (!t.ready) return null;
  const n = t.todo.length;
  return (
    <div className={cn("flex items-start gap-3 rounded-2xl px-4 py-3.5 sm:px-5",
      n ? "bg-amber-50 text-amber-950 dark:bg-amber-500/15 dark:text-amber-100" : "bg-emerald-50 text-emerald-950 dark:bg-emerald-500/15 dark:text-emerald-100")}>
      {n ? <AlertCircle className="mt-0.5 size-5 shrink-0" aria-hidden /> : <CheckCircle2 className="mt-0.5 size-5 shrink-0" aria-hidden />}
      <p className="min-w-0 flex-1 leading-relaxed">
        {n ? <><b>有 {n} 件要注意：</b>{t.todo.slice(0, 3).map((x) => x.title).join("、")}{n > 3 ? " 等" : ""}。細節在首頁的鈴鐺和下面各區。</> : <><b>都正常。</b>沒有人闖進來，網路、插座、主機都沒事。</>}
      </p>
    </div>
  );
}

function Tls() {
  const [info, setInfo] = useState<{ ready: boolean; until?: string; error?: string } | null>(null);
  useEffect(() => { api<typeof info>("GET", "/api/tls").then(setInfo).catch(() => {}); }, []);
  if (!info) return null;
  return (
    <SCard id="s-tlsstate" icon={Lock} title="HTTPS 憑證" badge={<Set to="s-tls" />}>
      <SRow label={info.ready ? "正常" : "還沒準備好"} hint={info.ready ? `用到 ${info.until}，到期前會自動換新` : info.error || "重新啟動後會自動產生"} />
    </SCard>
  );
}

function Pi() {
  const { state, connected } = useHub();
  const b = state?.backup;
  return (
    <SCard id="s-pi" icon={Server} title="樹莓派（家庭中控）" badge={<Set to="s-sys" />}>
      <SRow label="連線" hint={connected ? `這台裝置和樹莓派連線正常${state?.app_version ? `・版本 ${state.app_version}` : ""}` : "連不上樹莓派，重新連線中"}>
        <span className={cn("size-3 rounded-full", connected ? "bg-emerald-500" : "animate-pulse bg-amber-500")} aria-hidden />
      </SRow>
      <SRow label="每天備份" hint={!b?.configured ? "沒有設定備份資料夾" : b.ok === false ? `上次失敗：${b.error}` : b.latest ? `最新 ${b.latest.replace(/^plughub-|\.tar\.gz$/g, "")}・共 ${b.count} 份` : "還沒有備份"}>
        {b?.configured && <span className={cn("size-3 rounded-full", b.ok === false ? "bg-amber-500" : "bg-emerald-500")} aria-hidden />}
      </SRow>
    </SCard>
  );
}

export function StatusPage() {
  useEffect(() => {  // #status/s-guard：捲到那一區（內容是慢慢載入的，等一下再捲）
    const go = () => {
      const id = location.hash.slice(1).split("/")[1];
      if (id) setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" }), 400);
    };
    go();
    addEventListener("hashchange", go);
    return () => removeEventListener("hashchange", go);
  }, []);
  return (
    <>
      <PageHeader title="家裡狀況" sub="安全、插座連線、網路、主機；開關在設定" />
      <div className="no-grid mx-auto max-w-[112rem] space-y-6 px-4 py-4 sm:px-6 lg:px-8 lg:pt-6">
        <Verdict />
        <div className="space-y-4">
          <SCard id="s-guard" icon={ShieldCheck} title="外面的連線" badge={<Set to="system" />}><div className="p-4 sm:p-5"><GuardStatsView /></div></SCard>
          <Tls />
        </div>
        <div className="grid items-start gap-6 xl:grid-cols-2">
          <SCard id="s-plughealth" icon={Plug} title="插座連線" badge={<Set to="s-dev" />}><PlugHealth /></SCard>
          <div className="min-w-0 space-y-4">
            <Pi />
            <JetsonCard />
            <SCard id="s-usage" icon={BarChart3} title="功能使用統計"><UsageList /></SCard>
          </div>
        </div>
        <div id="s-net" className="scroll-mt-28">
          <NetWatch side={<SCard id="s-netlog" icon={Activity} title="斷線紀錄"><NetLog /></SCard>} />
        </div>
      </div>
    </>
  );
}
