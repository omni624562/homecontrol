import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { More, WhatIs } from "@/components/sec-ui";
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
  const row = (c: Campaign) => (
    <li key={c.id} className="space-y-1 px-4 py-3 sm:px-5">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-semibold">{c.name}</span>
        <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold", AFFECTS[c.affects_home][1])}>{AFFECTS[c.affects_home][0]}</span>
        <span className="text-xs text-muted-foreground">{STATUS[c.status]}</span>
      </div>
      <p className="text-sm leading-relaxed">{c.what}{c.targets ? `（目標：${c.targets}）` : ""}</p>
      {c.affects_home !== "no" && c.affects_why && <p className="text-sm text-muted-foreground">{c.affects_why}</p>}
      {c.advice && <p className="text-sm text-muted-foreground">建議：{c.advice}</p>}
    </li>
  );
  return (
    <section>
      <div className="mb-1.5 flex min-h-6 flex-wrap items-baseline gap-x-2 px-1 text-[13px] font-semibold text-muted-foreground">
        <h3>攻擊者筆記</h3>
        <span className="font-normal">{d.at ? `${whenShort(d.at)} 更新・每週一次` : "還沒寫過"}</span>
        <span className="ml-auto"><Button size="sm" variant="outline" disabled={busy || d.busy} onClick={run}>{d.busy ? "更新中…" : "現在更新"}</Button></span>
      </div>
      <div className="overflow-hidden rounded-xl border bg-card">
        {d.summary && <p className="px-4 py-3 text-sm leading-relaxed sm:px-5">{d.summary}</p>}
        {d.error && <p className="px-4 py-2 text-sm text-red-700 dark:text-red-400 sm:px-5">上次更新失敗：{d.error}</p>}
        {d.campaigns.length ? <More items={d.campaigns} render={row} className={cn(d.summary && "border-t")} /> :
          !d.summary && <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">Claude 每週會讀一次外面來的紀錄，把它們分成一個個攻擊行動記在這裡。要先在 設定 → 系統 → 安全巡查 打開「請 Claude 看」。</p>}
        {d.rules.length > 0 && (
          <div className="border-t">
            <h4 className="px-4 pt-3 text-xs font-semibold text-muted-foreground sm:px-5">Claude 建議盯的線索（開了之後再出現就記到「待處理」，只記錄、不封鎖）</h4>
            <More items={d.rules} render={(x) => idea(x, false)} n={3} what="條" />
          </div>
        )}
        {d.baits.length > 0 && (
          <div className="border-t">
            <h4 className="px-4 pt-3 text-xs font-semibold text-muted-foreground sm:px-5">Claude 建議的假頁面（開了之後，從外面直接敲 IP 找這個網址的會看到假頁面）</h4>
            <More items={d.baits} render={(x) => idea(x, true)} n={3} what="個" />
          </div>
        )}
        <WhatIs>
          <p>每週一次，Claude 讀完整週外面來的紀錄，把同一夥人、同一種目的的分成一個「攻擊行動」，記下他們要什麼、在打哪個產品或漏洞、家裡有沒有裝置會中。下一週從這份筆記接著更新，所以會越記越完整。</p>
          <p>Claude 只給意見，不能封鎖或改設定。送出去之前會遮掉家裡的位址和裝置名稱；家裡有什麼只送型號。對準家裡的新行動會記到「待處理」。</p>
          <p>建議盯的線索和假頁面要你按「開」才會用。還沒開的也會先數「開了會記幾次」，給你參考。假頁面是寫死的範本（登入頁、假設定檔…），Claude 不會即時回應攻擊者。</p>
        </WhatIs>
      </div>
    </section>
  );
}
