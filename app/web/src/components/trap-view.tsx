import { useCallback, useEffect, useState } from "react";
import { Fish, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { SCard } from "@/components/settings-rows";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { More, WhatIs } from "@/components/sec-ui";
import { toolName } from "@/lib/tool-name";

// 安全頁：陷阱（後端 plughub/honeypot.py）。外面直接敲 IP 的訪客進假網站，這裡看他們做了什麼

interface Group { fp: string; ua: string; n: number; nips: number; ips: string[]; first: number; last: number; paths: string[]; cred: number; urls: number; link: string[]; orgs: string[]; research: boolean }
interface Ev { t: number; ip: string; m: string; path: string; fp: string; cred?: string[]; urls?: string[]; canary?: { from: string; given: number; path: string }[] }
interface TrapData {
  since: number; week: number; ips: number; given: number;
  creds: [string, number][];
  urls: { url: string; n: number; ips: string[]; last: number }[];
  canary: { t: number; ip: string; from: string; given: number; path: string }[];
  groups: Group[];
  recent: Ev[];
}

const when = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const day = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()}`; };

export function TrapView() {
  const [d, setD] = useState<TrapData | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => api<TrapData>("GET", "/api/trap").then(setD).catch(() => {}), []);
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, [load]);
  if (!d) return <div className="h-32 animate-pulse rounded-xl bg-muted" />;

  const report = async (ip: string) => {
    setBusy(ip);
    try {
      const r = await api<{ to: string | null; subject: string; body: string }>("GET", `/api/trap/report/${encodeURIComponent(ip)}`);
      if (r.to) {
        window.location.href = `mailto:${encodeURIComponent(r.to)}?subject=${encodeURIComponent(r.subject)}&body=${encodeURIComponent(r.body)}`;
        toast.success("檢舉信打開了，看過再按寄出", { description: `寄給 ${r.to}（對方網路業者登記的檢舉信箱）` });
      } else {
        await navigator.clipboard.writeText(`${r.subject}\n\n${r.body}`);
        toast.info("查不到檢舉信箱，信的內容已經複製", { description: "可以貼到對方網站的檢舉表單" });
      }
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };

  const bad = d.groups.filter((g) => !g.research);
  const research = d.groups.length - bad.length;
  return (
    <SCard icon={Fish} title="App 的誘餌">
      <div className="px-4 py-3 text-sm sm:px-5">
        {d.week ? <>最近 7 天 <b>{d.week}</b> 次、<b>{d.ips}</b> 個來源進了 App 的誘餌・發出 {d.given} 組有記號的假密碼</> : d.groups.length ? <>最近 7 天沒有人進來。<span className="text-muted-foreground">下面是以前的（{day(d.since)} 開始放誘餌）。</span></> : `${day(d.since)} 開始放誘餌，還沒有人進來。`}
      </div>

      {d.canary.length > 0 && (
        <div className="border-t bg-red-50 px-4 py-3 text-sm dark:bg-red-500/10 sm:px-5">
          <div className="font-semibold text-red-800 dark:text-red-300">有人拿假密碼回來用</div>
          <ul className="mt-1 space-y-0.5">
            {d.canary.map((c, i) => (
              <li key={i}>{when(c.t)}・{c.ip} 用了 {when(c.given)} 給 {c.from} 的假密碼（{c.path}）{c.ip !== c.from && "，換了 IP，是同一夥"}</li>
            ))}
          </ul>
        </div>
      )}

      {d.urls.length > 0 && (
        <div className="border-t px-4 py-3 text-sm sm:px-5">
          <div className="font-semibold">抓到的病毒位址（沒有去連）</div>
          <ul className="mt-1 space-y-0.5">
            {d.urls.map((u) => (
              <li key={u.url} className="flex flex-wrap gap-x-2"><code className="min-w-0 max-w-full flex-1 truncate text-xs" title={u.url}>{u.url}</code><span className="min-w-0 text-xs break-all text-muted-foreground">{u.ips.join("、")}</span></li>
            ))}
          </ul>
        </div>
      )}

      {bad.length > 0 && (
        <>
          <div className="border-t px-4 pt-3 pb-1 text-sm font-semibold text-muted-foreground sm:px-5">同一夥（同一支工具，換 IP 也認得）</div>
          <More items={bad} what="群" render={(g) => {
            const ip = g.ips[g.ips.length - 1];
            return (
              <li key={g.fp} className="flex items-start gap-3 px-4 py-2.5 sm:px-5">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <span className="font-medium" title={g.ua}>{toolName(g.ua)}</span>
                    <span className="text-xs text-muted-foreground">{g.nips} 個 IP・{g.n} 次・最近 {when(g.last)}</span>
                    {g.link.length > 0 && <span className="text-xs font-semibold text-red-700 dark:text-red-400">和另一群是同一夥</span>}
                  </div>
                  <div className="truncate text-xs text-muted-foreground" title={g.paths.join("、")}>
                    {g.orgs.length > 0 && `${g.orgs.join("、")}・`}試了 {g.paths.slice(0, 5).join("、")}
                    {g.cred > 0 && <span className="ml-1 font-semibold text-amber-800 dark:text-amber-300">・試密碼 {g.cred} 次</span>}
                  </div>
                </div>
                <Button variant="ghost" size="sm" className="shrink-0 text-muted-foreground" disabled={busy === ip} onClick={() => report(ip)} title={`檢舉 ${ip}`}>
                  {busy === ip && <Loader2 className="animate-spin" />}檢舉
                </Button>
              </li>
            );
          }} />
        </>
      )}
      {research > 0 && <p className="border-t px-4 py-2.5 text-sm text-muted-foreground sm:px-5">另外 {research} 群是公開的資安研究掃描，不用理。</p>}

      {(d.creds.length > 0 || d.recent.length > 0) && (
        <details className="border-t">
          <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">他們試的密碼、最近的紀錄</summary>
          {d.creds.length > 0 && (
            <div className="flex flex-wrap gap-1 px-4 pb-2 sm:px-5">
              {d.creds.map(([c, n]) => <code key={c} className="rounded-md bg-muted px-1.5 py-0.5 text-xs">{c}{n > 1 ? ` ×${n}` : ""}</code>)}
            </div>
          )}
          <ul className="divide-y">
            {d.recent.map((e, i) => (
              <li key={`${e.t}-${i}`} className="flex gap-2 px-4 py-1.5 text-xs sm:px-5">
                <span className="shrink-0 tabular-nums text-muted-foreground">{when(e.t)}</span>
                <span className="w-28 shrink-0 truncate tabular-nums">{e.ip}</span>
                <code className="min-w-0 flex-1 truncate" title={e.path}>{e.m} {e.path}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      <WhatIs><p>從外面直接敲家裡 IP 的（不是用家裡網址）一定不是家人：他們看到的是 App 的誘餌：假的 VPN、路由器登入頁和假設定檔，真的 App 完全看不到。假設定檔裡的密碼每次都不一樣，有人拿回來用就知道是誰給的。攻擊叫我們去下載的位址只記下來，不會去連。亂猜網址的回應會慢慢給，拖住掃描程式。檢舉信要你自己看過再寄。</p></WhatIs>
    </SCard>
  );
}
