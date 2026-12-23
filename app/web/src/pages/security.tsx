import { ArrowUpRight } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { AttackNotes } from "@/components/attack-notes";
import { EvidenceView } from "@/components/evidence-view";
import { GuardAi } from "@/components/guard-rows";
import { GuardStatsView, OutsideLog } from "@/components/guard-stats";
import { IntelView } from "@/components/intel-view";
import { ReconView } from "@/components/recon-view";
import { RouterFw } from "@/components/router-fw";
import { SecEvents } from "@/components/sec-events";
import { SecFootprint } from "@/components/sec-footprint";
import { SecWatchSettings, SecWatchView } from "@/components/sec-watch";
import { TrapView } from "@/components/trap-view";

// 主選單「安全」（只在家裡或 VPN）：安全的東西都在這一頁，設定也在最下面。
// 以前分散在 管理 → 家裡狀況 → 安全 的四個分頁，和 設定 → 系統 → 安全巡查（2026-12-14 整理）。
export function SecurityPage() {
  return (
    <>
      <PageHeader title="安全" sub="要你處理的在最上面，其他平常收著；只在家裡或連 VPN 時打得開" />
      <div className="no-grid mx-auto max-w-[112rem] space-y-4 px-4 py-4 sm:px-6 lg:px-8">
        <a href={`https://${location.hostname}:8444/`} className="flex items-center gap-3 rounded-xl border bg-card px-4 py-3 hover:bg-muted/60 sm:px-5">
          <span className="min-w-0 flex-1"><span className="block font-semibold">資安中心</span><span className="block text-sm text-muted-foreground">新的獨立網站（試用中）：攻擊情報、自動防禦。用同一個登入。</span></span>
          <ArrowUpRight className="size-5 shrink-0 text-muted-foreground" aria-hidden />
        </a>
        <GuardStatsView top={<SecEvents />} folds={[
          { key: "fw", label: "自動防禦", hint: "路由器自己擋的：只讓台灣連、封鎖名單、Claude 封鎖的來源", node: <RouterFw /> },
          { key: "out", label: "外面的人", hint: "", node: null },
          { key: "intel", label: "攻擊情報", hint: "誘餌和路由器記到的：誰在敲門、試什麼帳密、要什麼網址；每週報告", node: <IntelView /> },
          { key: "trap", label: "陷阱與偵察", hint: "攻擊者筆記、假網站抓到的、慢慢偵察的人", node: (
            <div className="grid grid-cols-1 divide-y lg:grid-cols-2 lg:divide-x lg:divide-y-0 [&>*]:min-w-0"><div className="divide-y"><AttackNotes /><ReconView /></div><TrapView /></div>
          ), flat: true },
          { key: "home", label: "家裡的裝置", hint: "開的埠、韌體和漏洞、被擋上網的、連到哪裡、隱私標籤", node: <><SecWatchView /><SecFootprint /></> },
          { key: "log", label: "紀錄與證據", hint: "外面連進來的每一筆、封鎖中的來源、可以搜尋和下載的證據", node: <><OutsideLog /><EvidenceView /></> },
          { key: "set", label: "安全的設定", hint: "哪幾項要通知、要不要請 Claude 看", node: <SecWatchSettings extra={<GuardAi />} />, flat: true },
        ]} />
      </div>
    </>
  );
}
