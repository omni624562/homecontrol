import { useCallback, useEffect, useState } from "react";
import { Bug, Loader2, MapPin, Radar, ShieldAlert, Unplug } from "lucide-react";
import { toast } from "sonner";
import { SCard, SRow } from "@/components/settings-rows";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Input } from "@/components/ui/input";
import { More, WhatIs } from "@/components/sec-ui";

// 安全巡查（試用中，後端 plughub/secwatch.py）：六項各自記紀錄，通知一項一項打開

interface Finding { t: number; kind: string; title: string; detail: string; link?: string; where?: string; ai?: { v: "real" | "false" | "unsure"; text: string }; mark?: { v: "real" | "false"; by?: string } }
const AI = { real: ["要注意", "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200"], false: ["應該是誤報", "bg-muted text-muted-foreground"], unsure: ["不確定", "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200"] } as const;
interface SecData {
  since: number;
  kinds: { id: string; label: string; notify: boolean; n: number; marked?: number; false?: number; advice?: "ok" | "bad" | "wait" }[];
  findings: Finding[];
  ai?: { on: boolean; configured: boolean; error: string | null; compared?: number; agree?: number };
  background?: Finding[];
  ports: { at?: number; count?: number; busy: boolean; error?: string | null; hosts: { ip: string; name: string; where?: string | null; ports: [number, string, boolean][] }[] };
  versions: { at?: number; busy: boolean; items?: { what: string; ver: string; newer: string | null }[] };
  cve: { id: string; score: number | null; desc: string; published: string; model: string; mine?: "hit" | "fixed" | "unknown" }[];
  nas?: { url: string; user: string; model?: string; version?: string; at?: number; error?: string | null; hits?: number }[];
  blocked: { name: string; n: number; where?: string | null }[];
  deps?: { at?: number; n?: number; error?: string; items?: { eco: string; name: string; ver: string; id: string; sev: string | null; summary: string; fixed: string | null }[] };
  host?: { at: number | null; watching: boolean };
}

const when = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const day = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()}`; };
const Note = ({ children }: { children: React.ReactNode }) => <WhatIs><p>{children}</p></WhatIs>;

function NasLogin({ nas, busy, post }: { nas: NonNullable<SecData["nas"]>; busy: boolean; post: (body: object, ok: string) => Promise<void> }) {
  const [url, setUrl] = useState("");
  const [user, setUser] = useState("");
  const [pw, setPw] = useState("");
  return (
    <details className="border-t">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">
        NAS 的 DSM 版本{nas.length ? `・${nas.length} 台` : "・還沒設定"}
        {nas.some((n) => n.hits) && <span className="ml-1 text-xs font-semibold text-red-700 dark:text-red-400">有還沒補的漏洞</span>}
      </summary>
      {nas.length > 0 && (
        <ul className="divide-y border-t">
          {nas.map((n) => (
            <li key={n.url} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-sm sm:px-5">
              <span className="min-w-0 flex-1">
                <span className="font-medium">{n.model || "NAS"}</span> <span className="text-xs text-muted-foreground">{n.url}・{n.user}</span>
                <span className={cn("block text-xs", n.error ? "text-red-700 dark:text-red-400" : "text-muted-foreground")}>
                  {n.error ? `上次讀不到：${n.error}` : `DSM ${n.version}・${n.hits ? `${n.hits} 個漏洞還沒補，請更新 DSM` : "已知的漏洞都補好了"}`}
                </span>
              </span>
              <Button variant="outline" size="sm" disabled={busy} onClick={() => post({ url: n.url, remove: true }, "好，拿掉了，密碼也刪了")}>拿掉</Button>
            </li>
          ))}
        </ul>
      )}
      <form className="grid gap-2 border-t px-4 py-3 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end sm:px-5"
        onSubmit={(e) => { e.preventDefault(); void post({ url, user, password: pw }, "登入成功，存好了").then(() => setPw("")); }}>
        <label className="grid gap-1 text-xs text-muted-foreground">NAS 管理頁的網址（用家裡的 IP）
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://10.0.2.42:5001" autoComplete="off" inputMode="url" />
        </label>
        <label className="grid gap-1 text-xs text-muted-foreground">帳號
          <Input value={user} onChange={(e) => setUser(e.target.value)} autoComplete="off" />
        </label>
        <label className="grid gap-1 text-xs text-muted-foreground">密碼
          <Input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" />
        </label>
        <Button type="submit" variant="outline" disabled={busy || !url || !user || !pw}>{busy ? "登入中" : "加這台"}</Button>
      </form>
    </details>
  );
}

export function SecWatchView() {
  const [d, setD] = useState<SecData | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => api<SecData>("GET", "/api/secwatch").then(setD).catch(() => {}), []);
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [load]);
  if (!d) return <div className="h-40 animate-pulse rounded-xl bg-muted" />;

  const post = async (key: string, path: string, body: object, ok: string) => {
    setBusy(key);
    try {
      setD(await api<SecData>("POST", path, body));
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const label = Object.fromEntries(d.kinds.map((k) => [k.id, k.label]));
  const p = d.ports, v = d.versions;
  const high = d.cve.filter((c) => (c.score || 0) >= 7);

  const row = (f: Finding, i: number) => (
    <li key={`${f.t}-${i}`} className="px-4 py-2.5 sm:px-5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-medium">{f.title}</span>
        <span className="text-xs text-muted-foreground">{when(f.t)}・{label[f.kind]}</span>
      </div>
      <div className="text-sm leading-relaxed text-muted-foreground">{f.detail}</div>
      {f.ai && (
        <div className="mt-1 text-sm leading-relaxed">
          <span className={`mr-1.5 rounded-full px-2 py-0.5 text-xs font-medium ${AI[f.ai.v][1]}`}>Claude：{AI[f.ai.v][0]}</span>{f.ai.text}
        </div>
      )}
      <div className="mt-1.5 flex items-center gap-1.5 text-xs">
        <span className="text-muted-foreground">{f.mark?.by === "auto" ? "系統確認：" : "這一筆是"}</span>
        {(["real", "false"] as const).map((v) => (
          <button key={v} type="button" aria-pressed={f.mark?.v === v} disabled={busy === `m${f.t}`}
            onClick={() => post(`m${f.t}`, "/api/secwatch/mark", { t: f.t, title: f.title, v: f.mark?.v === v ? null : v }, f.mark?.v === v ? "好，取消標記" : v === "real" ? "好，記成真的" : "好，記成誤報，收到下面")}
            className={cn("rounded-full border px-2.5 py-0.5 font-medium", f.mark?.v === v ? (v === "real" ? "border-red-600 bg-red-600 text-white" : "border-foreground bg-foreground text-background") : "text-muted-foreground hover:bg-muted")}>
            {v === "real" ? "真的" : "誤報"}
          </button>
        ))}
      </div>
      {f.where && <div className="text-sm"><MapPin className="mr-1 inline size-3.5 align-[-2px] text-muted-foreground" aria-hidden />{f.where}</div>}
      {f.link && <a href={f.link.replace(/^\//, "")} className="text-sm text-primary hover:underline">看錄影</a>}
    </li>
  );
  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
      <div className="min-w-0 space-y-6">
        <SCard icon={ShieldAlert} title="安全巡查（試用中）">
          <div className="px-4 py-3 text-sm text-muted-foreground sm:px-5">{day(d.since)} 開始只記錄、不通知・{d.kinds.filter((k) => k.notify).length ? `${d.kinds.filter((k) => k.notify).length} 項會發通知` : "還沒有打開任何通知"}</div>
          <details className="border-t">
            <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">哪幾項要發通知（{d.kinds.length} 項）</summary>
            <div className="divide-y border-t">
              {d.kinds.map((k) => (
                <SRow key={k.id} label={k.label} hint={`${k.n ? `${k.n} 筆紀錄` : "還沒有紀錄"}${k.marked ? `・標過 ${k.marked} 筆，${k.false} 筆誤報` : ""}${k.advice === "bad" ? "・誤報多，先不要開" : k.advice === "ok" ? "・夠準，可以開" : k.marked ? "・還在觀察（標滿 5 筆再看）" : ""}`}>
                  <Switch checked={k.notify} disabled={busy === k.id} aria-label={`${k.label}發通知`}
                    onCheckedChange={(on) => post(k.id, "/api/secwatch/notify", { kind: k.id, on }, on ? "好，之後會發通知" : "好，只記錄")} />
                </SRow>
              ))}
            </div>
          </details>
          {d.ai && (
            <div className="border-t">
              <SRow label="每筆新紀錄請 Claude 看" hint={!d.ai.configured ? "要先在 設定 → 問家裡 放 API 金鑰" : d.ai.error ? `上次沒成功：${d.ai.error}` : `只給意見：一句白話，加上「要注意／應該是誤報／不確定」${d.ai.compared ? `・跟你標的一樣 ${d.ai.agree}／${d.ai.compared} 筆` : ""}`}>
                <Switch checked={d.ai.on} disabled={busy === "ai" || (!d.ai.configured && !d.ai.on)} aria-label="每筆新紀錄請 Claude 看"
                  onCheckedChange={(on) => post("ai", "/api/secwatch/ai", { on }, on ? "好，新紀錄會請 Claude 看" : "好，不送了")} />
              </SRow>
            </div>
          )}
          <div className="border-t px-4 pt-3 pb-1 text-sm font-semibold text-muted-foreground sm:px-5">最近的紀錄</div>
          {d.findings.length ? <More items={d.findings} what="筆" render={row} /> : <p className="px-4 pb-3 text-sm text-muted-foreground sm:px-5">沒有新的事。</p>}
          {!!d.background?.length && (
            <details className="border-t">
              <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">原本就這樣、或確認是誤報的（{d.background.length} 筆）</summary>
              <p className="px-4 pb-2 text-xs leading-relaxed text-muted-foreground sm:px-5">不是新發生的事：第一次掃描就開著的埠、第一次查到的舊漏洞、後來確認的誤報。這些不會發通知。</p>
              <More className="border-t" items={d.background} what="筆" render={row} />
            </details>
          )}
          <Note>每一筆可以按「真的」或「誤報」：標成誤報的收到下面（紀錄留著，再按一次取消）。每一類標過的會算出誤報比例，當作要不要開通知的參考；Claude 也會參考你以前標的同一類紀錄。請 Claude 看：打開後，每一筆新紀錄會送到 Anthropic（對方的 IP、工具名稱、試的網址）；家裡的對外位址、內網位址、裝置名稱會先遮掉，「在家裡哪裡」不送。Claude 只給意見，不能改設定、封鎖或把紀錄藏起來；費用跟「問家裡」算在一起。半夜進門：凌晨 0～5 點有人進來，前後沒有家人的手機回家、沒認出臉、前 30 分鐘也沒人出去。門口徘徊：晚上 10 點到早上 6 點，不認得的人待超過 90 秒、沒有開門。好幾個晚上：7 天內同一個人（比穿著、身形）2 個晚上以上出現。</Note>
        </SCard>

        <SCard icon={Unplug} title="被擋上網的裝置・今天">
          {d.blocked.length ? (
            <More items={d.blocked} what="台" render={(b) => (
              <li key={b.name} className="flex items-center gap-3 px-4 py-2 text-sm sm:px-5">
                <span className="min-w-0 flex-1"><span className="block truncate">{b.name}</span>{b.where && <span className="block truncate text-xs text-muted-foreground">{b.where}</span>}</span>
                <span className="tabular-nums text-muted-foreground">{b.n.toLocaleString()} 次</span>
              </li>
            )} />
          ) : <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">一小時讀一次，還沒有資料。</p>}
          <Note>攝影機和插座在路由器被擋上網，這裡是它們今天試著往外連、被擋掉的次數。某台比平常多 5 倍以上會記一筆。</Note>
        </SCard>
      </div>

      <div className="min-w-0 space-y-6">
        <SCard icon={Radar} title="家裡裝置開的埠"
          badge={<Button variant="outline" size="sm" className="bg-background" disabled={p.busy || busy === "scan"} onClick={() => post("scan", "/api/secwatch/run", { what: "scan" }, "開始掃，大約要 10～30 分鐘")}>
            {p.busy ? <><Loader2 className="animate-spin" />掃描中</> : "現在掃"}
          </Button>}>
          <div className="px-4 py-3 text-sm text-muted-foreground sm:px-5">
            {p.error ? `上次沒掃成功：${p.error}` : p.at ? `${when(p.at)} 掃了 ${p.count} 台・每週日凌晨 3 點` : p.busy ? "第一次掃描中，大約 10～30 分鐘" : "還沒掃過"}
          </div>
          {p.hosts.length > 0 && (
            <More className="border-t" what="台" items={[...p.hosts].sort((a, b) => Number(b.ports.some((x) => x[2])) - Number(a.ports.some((x) => x[2])))} render={(h) => (
                <li key={h.ip} className="px-4 py-2.5 sm:px-5">
                  <div className="flex flex-wrap items-baseline gap-x-2"><span className="min-w-0 truncate font-medium">{h.name}</span><span className="text-xs tabular-nums text-muted-foreground">{h.ip}</span>{h.where && <span className="text-xs text-muted-foreground">{h.where}</span>}</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {h.ports.map(([port, what, risky]) => (
                      <span key={port} className={cn("rounded-md px-1.5 py-0.5 text-xs tabular-nums", risky ? "bg-amber-100 text-amber-900 dark:bg-amber-500/15 dark:text-amber-300" : "bg-muted text-muted-foreground")}>
                        {port} {what}
                      </span>
                    ))}
                  </div>
                </li>
            )} />
          )}
          <Note>從樹莓派慢慢掃每台裝置最常見的 200 個埠，只看有沒有開、不會登入。插座不掃（大量掃描會讓 Kasa 插座卡住）。黃色是要注意的（Telnet、VNC、網路芳鄰…）；之後多開了埠會記一筆。</Note>
        </SCard>

        <SCard icon={Bug} title="韌體和已知漏洞"
          badge={<Button variant="outline" size="sm" className="bg-background" disabled={v.busy || busy === "cve"} onClick={() => post("cve", "/api/secwatch/run", { what: "cve" }, "開始查，大約 1～2 分鐘")}>
            {v.busy ? <><Loader2 className="animate-spin" />查詢中</> : "現在查"}
          </Button>}>
          <div className="px-4 py-3 text-sm text-muted-foreground sm:px-5">{v.at ? `${when(v.at)} 查過・每月一次` : v.busy ? "查詢中" : "還沒查過"}</div>
          {(v.items || []).length > 0 && (
            <ul className="divide-y border-t">
              {(v.items || []).map((x) => (
                <li key={x.what} className="flex flex-wrap items-baseline gap-x-3 px-4 py-2 text-sm sm:px-5">
                  <span className="min-w-0 flex-1 font-medium">{x.what}</span>
                  <span className="tabular-nums text-muted-foreground">{x.ver}</span>
                  {x.newer && <span className="text-xs font-semibold text-sky-700 dark:text-sky-400">可更新到 {x.newer}</span>}
                </li>
              ))}
            </ul>
          )}
          <NasLogin nas={d.nas || []} busy={busy === "nas"} post={(body, ok) => post("nas", "/api/secwatch/nas", body, ok)} />
          {d.cve.length > 0 && (
            <details className="border-t">
              <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">最近公布的漏洞 {d.cve.length} 個{high.length ? `・7 分以上 ${high.length} 個` : ""}</summary>
              <ul className="divide-y">
                {d.cve.slice(0, 20).map((c) => (
                  <li key={c.id} className="px-4 py-2 text-sm sm:px-5">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <a href={`https://nvd.nist.gov/vuln/detail/${c.id}`} target="_blank" rel="noreferrer" className="font-medium text-primary hover:underline">{c.id}</a>
                      <span className={cn("text-xs tabular-nums", (c.score || 0) >= 7 ? "font-semibold text-red-700 dark:text-red-400" : "text-muted-foreground")}>{c.score ?? "未評分"}</span>
                      <span className="text-xs text-muted-foreground">{c.model}・{c.published}</span>
                      {c.mine && <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", c.mine === "hit" ? "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200" : "bg-muted text-muted-foreground")}>{c.mine === "hit" ? "家裡的 NAS 會中" : c.mine === "fixed" ? "家裡的 NAS 已經補好" : "看不出來"}</span>}
                    </div>
                    <div className="line-clamp-2 text-xs text-muted-foreground" title={c.desc}>{c.desc}</div>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {d.deps?.at && (
            <details className="border-t">
              <summary className="cursor-pointer px-4 py-3 text-sm font-medium hover:bg-muted/60 sm:px-5">
                App 自己用的套件 {d.deps.n} 個・{(d.deps.items || []).length ? `有漏洞 ${(d.deps.items || []).length} 個` : "沒有已知漏洞"}
                {(d.deps.items || []).some((x) => x.sev === "HIGH" || x.sev === "CRITICAL") && <span className="ml-1 text-xs font-semibold text-red-700 dark:text-red-400">有嚴重的</span>}
              </summary>
              <ul className="divide-y">
                {(d.deps.items || []).slice(0, 30).map((x) => (
                  <li key={`${x.id}-${x.name}`} className="px-4 py-2 text-sm sm:px-5">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <span className="font-medium">{x.name} {x.ver}</span>
                      <span className={cn("text-xs", x.sev === "HIGH" || x.sev === "CRITICAL" ? "font-semibold text-red-700 dark:text-red-400" : "text-muted-foreground")}>{x.sev || "未分級"}</span>
                      <a href={`https://osv.dev/vulnerability/${x.id}`} target="_blank" rel="noreferrer" className="text-xs text-primary hover:underline">{x.id}</a>
                      {x.fixed && <span className="text-xs text-muted-foreground">升到 {x.fixed}</span>}
                    </div>
                    <div className="line-clamp-2 text-xs text-muted-foreground" title={x.summary}>{x.summary}</div>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="border-t px-4 py-3 text-sm text-muted-foreground sm:px-5">
            {d.host?.watching ? `樹莓派的痕跡每 5 分鐘比對一次${d.host.at ? `・上次 ${when(d.host.at)}` : ""}：SSH 金鑰、帳號、sudo、開的埠、排程、系統服務、App 容器裡的檔案，有變就記一筆。` : "樹莓派的痕跡還沒讀到（等 5 分鐘）。"}
          </div>
          <Note>NAS：樹莓派用你給的帳號登入 NAS 讀 DSM 版本（登入、讀、登出），再跟每個漏洞寫的「哪一版之前會中」比。帳號密碼只存在樹莓派上，畫面看不到、不會送出去；建議在 NAS 開一個權限最小、沒有兩步驟驗證的帳號專門給它用。App 自己用的套件（Python 和畫面的 npm）每月拿名稱和版本問 OSV 公開漏洞資料庫。路由器自己查到新韌體會記一筆。漏洞是拿型號名稱問美國 NVD 漏洞資料庫（只送型號，不送家裡的任何資料），用關鍵字比對，可能有不相干的；7 分以上才記一筆。攝影機型號太短查不準，沒有列。</Note>
        </SCard>
      </div>
    </div>
  );
}
