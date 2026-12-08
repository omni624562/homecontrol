import { useEffect, useState } from "react";
import { Telescope } from "lucide-react";
import { SCard } from "@/components/settings-rows";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

// 安全頁：慢慢偵察（後端 plughub/recon.py）。每個外面來源留一年的精簡紀錄，看有沒有人潛伏、一點一點收集弱點

interface Net { name: string; net: string | null; kind: string | null; n: number; country: string | null }
interface Sig {
  key: string; org: string | null; ips: string[]; nips: number; signals: string[]; weeks: number; days: number; paths: string[]; npaths: number; first: number; last: number;
  kind: string | null; tool?: string; nets?: Net[]; span?: number;
}
interface ReconData { since: number; sources: number; week: number; signals: Sig[]; text: Record<string, string>; mix: Record<string, number>; net_text: Record<string, string> }

const day = (t: number) => { const d = new Date(t * 1000); return `${d.getFullYear() !== new Date().getFullYear() ? `${d.getFullYear()}/` : ""}${d.getMonth() + 1}/${d.getDate()}`; };
const STRONG = new Set(["trip", "app"]);
const MIX_ORDER = ["tor", "vpn", "cloud", "isp", "research"];
// 工具名稱太長：只留看得懂的部分（例如 Mac Chrome 120）
const toolName = (ua: string) => {
  const os = /Macintosh/.test(ua) ? "Mac" : /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone/.test(ua) ? "iPhone" : /Linux/.test(ua) ? "Linux" : "";
  const br = ua.match(/(Edg|Firefox|Chrome|Safari|curl|python-requests|Go-http-client|zgrab)\/?(\d+)?/);
  return br ? `${os} ${br[1] === "Edg" ? "Edge" : br[1]}${br[2] ? ` ${br[2]}` : ""}`.trim() : ua.slice(0, 40);
};

export function ReconView() {
  const [d, setD] = useState<ReconData | null>(null);
  useEffect(() => {
    const load = () => api<ReconData>("GET", "/api/recon").then(setD).catch(() => {});
    load();
    const t = setInterval(load, 300000);
    return () => clearInterval(t);
  }, []);
  if (!d) return <div className="h-24 animate-pulse rounded-xl bg-muted" />;

  const strong = d.signals.filter((s) => s.signals.some((x) => STRONG.has(x)));
  const relays = d.signals.filter((s) => s.signals.includes("relay")).length;
  return (
    <SCard icon={Telescope} title="長期觀察（慢慢偵察）">
      <div className="px-4 py-3 text-sm sm:px-5">
        {strong.length ? <span className="font-semibold text-red-700 dark:text-red-400">有 {strong.length} 群在研究這個網站。</span> : relays ? `有 ${relays} 群用跳板輪換來看過，還沒有在研究這個網站的樣子。` : d.signals.length ? "沒有人在研究這個網站，" : "沒有看到慢慢偵察的樣子。"}
        <span className="text-muted-foreground">{day(d.since)} 開始記，一共 {d.sources} 個來源，這週 {d.week} 個。</span>
        {MIX_ORDER.some((k) => d.mix[k]) && (
          <div className="mt-1 text-xs text-muted-foreground">
            最近 30 天從哪種網路來：{MIX_ORDER.filter((k) => d.mix[k]).map((k) => `${d.net_text[k]} ${d.mix[k]}`).join("・")}
          </div>
        )}
      </div>
      {d.signals.length > 0 && (
        <ul className="divide-y border-t">
          {d.signals.slice(0, 10).map((s) => (
            <li key={s.key} className="px-4 py-2.5 sm:px-5">
              {s.nets ? (
                <>
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <span className="min-w-0 truncate font-medium" title={s.tool}>同一支工具（{toolName(s.tool || "")}）</span>
                    <span className="text-xs text-muted-foreground">{s.nips} 個 IP・{s.span} 秒內換了 {s.nets.length} 個網路・{day(s.last)}</span>
                  </div>
                  <ul className="mt-1 space-y-0.5 text-xs">
                    {s.nets.map((n) => (
                      <li key={n.name} className="flex flex-wrap gap-x-1.5">
                        <span className="min-w-0 truncate">{n.name}{n.net ? <span className="text-muted-foreground">（{n.net}）</span> : null}</span>
                        {n.country && <span className="text-muted-foreground">{n.country}</span>}
                        {n.kind && <span className="text-muted-foreground">・{d.net_text[n.kind]}</span>}
                        {n.n > 1 && <span className="text-muted-foreground">・{n.n} 個 IP</span>}
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="min-w-0 truncate font-medium">{s.org || s.ips[0]}</span>
                  {s.kind && <span className="text-xs text-muted-foreground">{d.net_text[s.kind]}</span>}
                  <span className="text-xs text-muted-foreground">{s.nips} 個 IP・{s.weeks} 週裡來過 {s.days} 天・{day(s.first)}～{day(s.last)}</span>
                </div>
              )}
              <div className="mt-1 flex flex-wrap gap-1">
                {s.signals.map((x) => (
                  <span key={x} className={cn("rounded-md px-1.5 py-0.5 text-xs", STRONG.has(x) ? "bg-red-100 font-semibold text-red-900 dark:bg-red-500/15 dark:text-red-300" : x === "relay" ? "bg-amber-100 text-amber-900 dark:bg-amber-500/15 dark:text-amber-300" : "bg-muted text-muted-foreground")}>{d.text[x]}</span>
                ))}
                {s.npaths > 0 && <span className="px-1 text-xs text-muted-foreground">試過 {s.npaths} 種網址</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
      <p className="border-t px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">
        用 AI 的駭客可能潛伏很久，一點一點收集弱點，找到破口再一次攻擊。這裡每個外面來源留一年的紀錄，同一個單位換 IP 也合在一起看。紅色最要注意：碰了絆線（只寫在登入頁程式碼裡、從來沒人用的假位址），或沒登入卻知道 App 裡才有的名稱。在外面還沒按指紋，只拿得到登入頁，看不到 App 其他的程式。黃色「跳板輪換」：同一支工具幾分鐘內從好幾個不同的網路來（一個人不可能幾秒內同時在中國和美國的家裡），是代理池、被駭的家用電腦或 VPN 在幫他換出口；看得出用了跳板，但看不到後面是誰。「一般網路」是家用或公司的網路，住宅代理也長這樣。公開的資安研究掃描不算。
      </p>
    </SCard>
  );
}
