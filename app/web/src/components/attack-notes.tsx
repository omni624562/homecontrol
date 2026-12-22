import { useEffect, useState } from "react";
import { ChevronRight, Loader2, NotebookPen, RefreshCw } from "lucide-react";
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
  // 一個行動一行，點開才看細節；只有會中的、還在來又不確定的才上顏色
  const row = (c: Campaign) => {
    const tag = c.affects_home === "yes" || (c.affects_home === "maybe" && c.status !== "quiet");
    return (
      <li key={c.id}>
        <details className="group/c">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-2.5 hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
            <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open/c:rotate-90" aria-hidden />
            <span className="min-w-0 flex-1 text-sm font-medium">{c.name}</span>
            {tag && <span className={cn("shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold", AFFECTS[c.affects_home][1])}>{AFFECTS[c.affects_home][0]}</span>}
            {c.status !== "quiet" && <span className="shrink-0 text-xs text-muted-foreground">{STATUS[c.status]}</span>}
          </summary>
          <dl className="grid max-w-3xl grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 px-4 pb-3 pl-10 text-sm leading-relaxed sm:pl-11 [&_dt]:text-muted-foreground">
            <dt>做什麼</dt><dd>{c.what}</dd>
            {c.targets && <><dt>目標</dt><dd className="break-words">{c.targets}</dd></>}
            <dt>家裡</dt><dd>{AFFECTS[c.affects_home][0]}{c.affects_why ? `。${c.affects_why}` : ""}</dd>
            {c.advice && <><dt>建議</dt><dd>{c.advice}</dd></>}
          </dl>
        </details>
      </li>
    );
  };
  const active = d.campaigns.filter((c) => c.status !== "quiet");
  const quiet = d.campaigns.filter((c) => c.status === "quiet");
  return (
    <SCard icon={NotebookPen} title="攻擊者筆記" badge={
      <span className="flex items-center gap-2 font-normal">
        <span className="text-xs">{d.at ? `${whenShort(d.at)} 更新` : "還沒寫過"}</span>
        <Button size="sm" variant="outline" className="bg-background" disabled={busy || d.busy} onClick={run}>{d.busy ? <Loader2 className="animate-spin" /> : <RefreshCw />}{d.busy ? "更新中…" : "更新"}</Button>
      </span>
    }>
      <div>
        <div className="px-4 py-3 text-sm leading-relaxed sm:px-5">
          {active.length ? <p className="max-w-3xl">{d.summary || `有 ${active.length} 個行動還在來。`}</p> :
            d.at ? <p><b>最近沒有人直接來敲家裡的 App。</b><span className="text-muted-foreground">它只開給台灣的 IP；誘餌抓到的在上面「攻擊情報」。</span></p> :
              <p className="text-muted-foreground">Claude 每週會讀一次外面來的紀錄，把它們分成一個個攻擊行動記在這裡。要先在下面「安全的設定」打開「請 Claude 看」。</p>}
        </div>
        {d.error && <p className="border-t px-4 py-2 text-sm text-red-700 dark:text-red-400 sm:px-5">上次更新失敗：{d.error}</p>}
        {active.length > 0 && <More items={active} render={row} className="border-t" />}
        {quiet.length > 0 && (
          <details className="group/q border-t">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
              <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open/q:rotate-90" aria-hidden />
              <span className="font-medium">以前來過的 {quiet.length} 個行動</span>
              <span className="min-w-0 truncate text-muted-foreground">最近都沒來</span>
            </summary>
            <ul className="divide-y border-t bg-muted/30">{quiet.map(row)}</ul>
          </details>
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
