import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Loader2, NotebookPen, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { More, WhatIs } from "@/components/sec-ui";
import { SCard } from "@/components/settings-rows";
import { api } from "@/lib/api";
import { whenShort } from "@/lib/sec-kinds";
import { cn } from "@/lib/utils";

// 安全 → 外面的人 → 看詳細：攻擊者筆記（後端 plughub/attacknotes.py）。
// 每週一次請 Claude 把外面來的分成「攻擊行動」，記下他們要什麼、打什麼、家裡會不會中；下週接著更新。

interface Campaign { id: string; name: string; what: string; targets?: string; status: "new" | "ongoing" | "quiet"; affects_home: "yes" | "no" | "maybe"; affects_why?: string; advice?: string; seen?: number }
interface Idea { id: string; state: "proposed" | "on" | "off"; why: string; hits: number; last?: number; label: string; type?: string; value?: string; path?: string; page?: string }
interface Notes { at: number | null; next: number | null; busy: boolean; error?: string | null; summary?: string | null; campaigns: Campaign[]; rules: Idea[]; baits: Idea[] }

const STATUS: Record<Campaign["status"], string> = { new: "這週新出現", ongoing: "還在來", quiet: "最近沒來" };
const AFFECTS: Record<Campaign["affects_home"], [string, string]> = {
  yes: ["家裡的裝置會中", "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200"],
  maybe: ["不確定會不會中", "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200"],
  no: ["家裡不會中", "bg-muted text-muted-foreground"],
};

export function AttackNotes() {
  const [d, setD] = useState<Notes | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    const load = () => api<Notes>("GET", "/api/secwatch/notes").then((r) => { if (live) setD(r); }).catch(() => {});
    load();
    const id = window.setInterval(() => { if (d?.busy) load(); }, 5000);
    return () => { live = false; window.clearInterval(id); };
  }, [d?.busy]);
  const run = async () => {
    setBusy(true);
    try {
      setD(await api<Notes>("POST", "/api/secwatch/notes/run"));
      toast.success("開始更新，大約一分鐘");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "更新失敗");
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (x: Idea, on: boolean) => {
    setBusy(true);
    try {
      setD(await api<Notes>("POST", "/api/secwatch/notes/state", { id: x.id, state: on ? "on" : "off" }));
      toast.success(on ? "好，開了" : "好，關了");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "沒有改到");
    } finally {
      setBusy(false);
    }
  };
  if (!d) return null;
  const idea = (x: Idea, bait: boolean) => (
    <li key={x.id} className="flex items-start gap-3 px-4 py-3 sm:px-5">
      <div className="min-w-0 flex-1 space-y-0.5">
        <div className="break-all text-sm font-semibold">{bait ? `${x.path} → 裝成${x.label}` : `${x.label}：${x.value}`}</div>
        <p className="text-sm text-muted-foreground">{x.why}</p>
        <p className="text-xs text-muted-foreground">{x.state === "on" ? `開著・符合 ${x.hits} 次` : x.state === "off" ? "關了" : `建議中・${bait ? "這段時間被找" : "如果開了會記"} ${x.hits} 次`}</p>
      </div>
      <Button size="sm" variant={x.state === "on" ? "default" : "outline"} disabled={busy} aria-pressed={x.state === "on"} onClick={() => toggle(x, x.state !== "on")}>
        {x.state === "on" ? "關掉" : "開"}
      </Button>
    </li>
  );
  // 一個行動兩行：名稱、他們做了什麼（先看得到一行）；點開看全文和建議。只有會中的、還在來又不確定的才上顏色
  const row = (c: Campaign) => {
    const tag = c.affects_home === "yes" || (c.affects_home === "maybe" && c.status !== "quiet");
    return (
      <li key={c.id}>
        <details className="group/c">
          <summary className="flex cursor-pointer list-none items-start gap-3 px-4 py-2.5 hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
            <span className="min-w-0 flex-1">
              <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <span className="font-medium">{c.name}</span>
                {tag && <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold", AFFECTS[c.affects_home][1])}>{AFFECTS[c.affects_home][0]}</span>}
                {c.status !== "quiet" && <span className="text-xs text-muted-foreground">{STATUS[c.status]}</span>}
              </span>
              <span className="line-clamp-1 text-sm text-muted-foreground group-open/c:line-clamp-none group-open/c:text-foreground">{c.what}</span>
            </span>
            <ChevronDown className="mt-1 size-4 shrink-0 text-muted-foreground transition-transform group-open/c:rotate-180" aria-hidden />
          </summary>
          <div className="space-y-1.5 px-4 pb-3 text-sm leading-relaxed sm:px-5">
            {c.targets && <p className="break-words"><b className="font-semibold">目標：</b>{c.targets}</p>}
            <p><b className="font-semibold">{AFFECTS[c.affects_home][0]}{c.affects_why ? "：" : ""}</b>{c.affects_why}</p>
            {c.advice && <p><b className="font-semibold">建議：</b>{c.advice}</p>}
          </div>
        </details>
      </li>
    );
  };
  const active = d.campaigns.filter((c) => c.status !== "quiet");
  const quiet = d.campaigns.filter((c) => c.status === "quiet");
  return (
    <SCard icon={NotebookPen} title="攻擊者筆記" sub="Claude 每週整理：誰來敲過家裡的 App、想做什麼" badge={
      <span className="flex shrink-0 items-center gap-2 font-normal">
        <span className="text-xs text-muted-foreground max-sm:hidden">{d.at ? `${whenShort(d.at)} 更新` : "還沒寫過"}</span>
        <Button size="sm" variant="outline" className="bg-background" disabled={busy || d.busy} onClick={run}>{d.busy ? <Loader2 className="animate-spin" /> : <RefreshCw />}{d.busy ? "更新中…" : "更新"}</Button>
      </span>
    }>
      <div>
        <div className="px-4 py-3 text-sm leading-relaxed sm:px-5">
          {active.length ? <p className="max-w-3xl">{d.summary || `有 ${active.length} 個行動還在來。`}</p> :
            d.at ? <p><b>最近沒有人直接來敲家裡的 App。</b><span className="text-muted-foreground">它只開給台灣的 IP；誘餌抓到的在這一頁上面。</span></p> :
              <p className="text-muted-foreground">Claude 每週會讀一次外面來的紀錄，把它們分成一個個攻擊行動記在這裡。要先到「事件」最下面的「安全巡查的設定」打開「請 Claude 看」。</p>}
        </div>
        {d.error && <p className="border-t px-4 py-2 text-sm text-red-700 dark:text-red-400 sm:px-5">上次更新失敗：{d.error}</p>}
        {active.length > 0 && <More items={active} render={row} className="border-t" />}
        {quiet.length > 0 && (
          <div className="border-t">
            <h3 className="px-4 pt-3 pb-1 text-sm font-semibold text-muted-foreground sm:px-5">以前來過的（最近都沒來）</h3>
            <More items={quiet} n={3} render={row} />
          </div>
        )}
        {d.rules.length > 0 && (
          <details className="group/i border-t">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
              <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open/i:rotate-90" aria-hidden />
              <span className="shrink-0 font-medium">Claude 建議盯的線索</span>
              <span className="min-w-0 truncate text-muted-foreground">開著 {d.rules.filter((x) => x.state === "on").length} 個，共 {d.rules.length} 個</span>
            </summary>
            <p className="border-t px-4 pt-3 text-xs text-muted-foreground sm:px-5">開了之後再出現就記到「待處理」，只記錄、不封鎖。</p>
            <More items={d.rules} render={(x) => idea(x, false)} n={3} what="條" />
          </details>
        )}
        {d.baits.length > 0 && (
          <details className="group/i border-t">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
              <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open/i:rotate-90" aria-hidden />
              <span className="shrink-0 font-medium">Claude 建議的假頁面</span>
              <span className="min-w-0 truncate text-muted-foreground">開著 {d.baits.filter((x) => x.state === "on").length} 個，共 {d.baits.length} 個</span>
            </summary>
            <p className="border-t px-4 pt-3 text-xs text-muted-foreground sm:px-5">開了之後，從外面直接敲 IP 找這個網址的會看到假頁面。</p>
            <More items={d.baits} render={(x) => idea(x, true)} n={3} what="個" />
          </details>
        )}
        <WhatIs>
          <p>每週一次，Claude 讀完整週外面來的紀錄，把同一夥人、同一種目的的分成一個「攻擊行動」，記下他們要什麼、在打哪個產品或漏洞、家裡有沒有裝置會中。下一週從這份筆記接著更新，所以會越記越完整。</p>
          <p>Claude 只給意見，不能封鎖或改設定。送出去之前會遮掉家裡的位址和裝置名稱；家裡有什麼只送型號。對準家裡的新行動會記到「待處理」。</p>
          <p>建議盯的線索和假頁面要你按「開」才會用。還沒開的也會先數「開了會記幾次」，給你參考。假頁面是寫死的範本（登入頁、假設定檔…），Claude 不會即時回應攻擊者。</p>
        </WhatIs>
      </div>
    </SCard>
  );
}
