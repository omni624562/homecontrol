import { useCallback, useEffect, useState } from "react";
import { MapPin } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { hubLink } from "@/lib/hub-base";
import { cn } from "@/lib/utils";
import { EVIDENCE_KIND, outsideIp, whenFull, whenShort } from "@/lib/sec-kinds";

// 安全頁「事件」分頁：左邊時間軸、右邊這一筆的詳情（發生經過、Claude 的看法、怎麼處理、標真的／誤報）。
// 資料是安全巡查的紀錄（後端 plughub/secwatch.py）；發生經過從證據資料庫查同一個 IP

interface Finding { t: number; kind: string; title: string; detail: string; link?: string; where?: string; bg?: boolean; sev?: Sev; ai?: { v: "real" | "false" | "unsure"; text: string }; mark?: { v: Mark; by?: string }; block?: { ip: string; t: number; days: number; off?: number } }
type Mark = "real" | "false" | "drill" | "mine";
interface Data { kinds: { id: string; label: string }[]; findings: Finding[]; background?: Finding[] }
interface Row { t: number; ip: string; kind: string; path?: string; method?: string; device?: string }

type Sev = "high" | "mid" | "low";
const SEV: Record<string, Sev> = { trap: "high", tripwire: "high", host: "high", campaign: "high", router: "mid", night_in: "high", recon: "mid", loiter: "mid", nights: "mid", cve: "mid", callout: "low", ports: "low", rule: "low" };
const SEV_UI: Record<Sev, [string, string]> = {
  high: ["高", "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200"],
  mid: ["中", "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200"],
  low: ["低", "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200"],
};
const ADVICE: Record<string, string> = {
  daily: "Claude 把過去 24 小時合起來看覺得不尋常。看下面的紀錄確認；拿不定主意就找 Claude 一起查。",
  trap: "對方在 App 的誘餌（假的登入頁）裡，碰不到真的 App。有用到假密碼的話，可以到「攻擊情報」最下面的「App 的誘餌」寫檢舉信。",
  tripwire: "正常使用不會碰到絆線。是家裡的裝置的話，先看是哪一台、最近裝了什麼。",
  host: "系統更新、App 更新、Claude 開的埠會自動認出來，不會出現在這裡。這一筆沒人預告過：想不起來是誰做的，就當成有人闖進來，先拔掉樹莓派的網路線，再找 Claude 一起查。",
  night_in: "先看錄影確認是誰。不認得的話，檢查門鎖和其他攝影機。",
  recon: "對方還在外面試探，沒有進來。不用處理；同一個來源一直回來的話，可以到「外面」看它試了什麼。",
  loiter: "看錄影確認是誰。常出現的話，留意是不是同一個人。",
  nights: "同一個人好幾個晚上出現：看錄影，需要的話留著當證據。",
  cve: "把這台裝置更新到最新版就會補好。",
  callout: "被擋上網的裝置突然一直往外連：看是哪一台，需要的話先拔掉。",
  router: "路由器擋下的（AiProtection）對方沒連上，同一台一直出現、或寫著挖礦的，要檢查那台裝置裝了什麼。有人登入路由器的：是你就標「我做的」，不是你就馬上改路由器密碼。",
  campaign: "這是 Claude 從整週的紀錄整理出來的：有一夥人在打家裡有的型號。照建議更新那台裝置；詳細在「攻擊情報」→「敲家裡 App 的人」→ 攻擊者筆記。",
  ports: "用不到的話，在那台裝置上關掉，或只讓特定電腦連。",
};
const AI_UI = { real: "像真的", false: "應該是誤報", unsure: "不確定" } as const;  // Claude 看這一筆是真是假（不是「要不要處理」那三級）
type Filter = "todo" | "real" | "done" | "all";
const state = (f: Finding): [string, Filter] => (f.mark?.v === "real" ? ["真的", "real"] : f.mark?.v === "false" ? ["誤報", "done"] : f.mark?.v === "mine" ? ["是我做的", "done"] : f.mark?.v === "drill" ? ["演習", "done"] : f.bg ? ["原本就這樣", "done"] : f.kind === "daily" || (f.sev || SEV[f.kind] || "low") === "low" ? ["記錄", "done"] : ["要處理", "todo"]);
const keyOf = (f: Finding) => `${f.t}|${f.title}`;

export function SecEvents() {
  const [d, setD] = useState<Data | null>(null);
  const [filter, setFilter] = useState<Filter>("todo");
  const [sel, setSel] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<Data>("GET", "/api/secwatch").then(setD).catch(() => {}), []);
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [load]);
  if (!d) return <div className="h-40 animate-pulse rounded-xl bg-muted" />;

  const all = [...d.findings, ...(d.background || [])].sort((a, b) => b.t - a.t);
  const count = (k: Filter) => (k === "all" ? all.length : all.filter((f) => state(f)[1] === k).length);
  const list = filter === "all" ? all : all.filter((f) => state(f)[1] === filter);
  const cur = list.find((f) => keyOf(f) === sel) || list[0] || null;
  const label = Object.fromEntries(d.kinds.map((k) => [k.id, k.label]));
  const mark = async (f: Finding, v: Mark) => {
    setBusy(true);
    try {
      setD(await api<Data>("POST", "/api/secwatch/mark", { t: f.t, title: f.title, v: f.mark?.v === v ? null : v }));
      toast.success(f.mark?.v === v ? "好，取消標記" : v === "real" ? "好，記成真的" : v === "mine" ? "好，記成你自己做的" : v === "drill" ? "好，記成演習" : "好，記成誤報");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const detail = (f: Finding) => <Detail f={f} kind={label[f.kind] || f.kind} busy={busy} onMark={(v) => mark(f, v)} />;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="要看哪些事件">
        {([["todo", "要處理"], ["real", "真的"], ["done", "不用處理"], ["all", "全部"]] as [Filter, string][]).map(([k, t]) => (
          <button key={k} type="button" aria-pressed={filter === k} onClick={() => { setFilter(k); setSel(null); }}
            className={cn("rounded-full border px-3 py-1.5 text-sm", filter === k ? "border-foreground bg-foreground font-semibold text-background" : "text-muted-foreground hover:bg-muted")}>
            {t} {count(k)}
          </button>
        ))}
      </div>
      {list.length === 0 ? (
        <p className="rounded-xl border bg-card px-4 py-6 text-center text-sm text-muted-foreground">{filter === "todo" ? "沒有要處理的事件。" : "這一類沒有事件。"}</p>
      ) : (
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[2fr_3fr]">
          <ol className="min-w-0 overflow-hidden rounded-xl border bg-card">
            {list.map((f) => {
              const on = cur !== null && keyOf(f) === keyOf(cur);
              const sev = f.sev || SEV[f.kind] || "low";
              return (
                <li key={keyOf(f)} className="border-b last:border-b-0">
                  <button type="button" aria-expanded={on} onClick={() => setSel(keyOf(f))}
                    className={cn("flex w-full gap-3 px-4 py-3 text-left hover:bg-muted/60", on && "bg-muted/70")}>
                    <span className="w-[4.5rem] shrink-0 pt-0.5 text-xs tabular-nums text-muted-foreground">{whenShort(f.t)}</span>
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-1.5">
                        <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold", SEV_UI[sev][1])}>{SEV_UI[sev][0]}</span>
                        <span className="text-xs text-muted-foreground">{state(f)[0]}</span>
                      </span>
                      <span className="mt-0.5 block font-medium leading-snug">{f.title}</span>
                    </span>
                  </button>
                  {on && <div className="border-t lg:hidden">{detail(f)}</div>}
                </li>
              );
            })}
          </ol>
          {cur && <div className="hidden min-w-0 overflow-hidden rounded-xl border bg-card lg:block">{detail(cur)}</div>}
        </div>
      )}
    </div>
  );
}

function Detail({ f, kind, busy, onMark }: { f: Finding; kind: string; busy: boolean; onMark: (v: Mark) => void }) {
  const ip = outsideIp(f.detail);
  const [rows, setRows] = useState<Row[] | null>(null);
  useEffect(() => {
    setRows(null);
    if (!ip) return;
    let live = true;
    api<{ rows: Row[] }>("GET", `/api/evidence?ip=${encodeURIComponent(ip)}`).then((r) => { if (live) setRows(r.rows.slice(0, 8).reverse()); }).catch(() => {});
    return () => { live = false; };
  }, [ip, f.t]);
  const sev = f.sev || SEV[f.kind] || "low";
  const H = ({ children }: { children: string }) => <h4 className="mb-1 text-xs font-semibold text-muted-foreground">{children}</h4>;
  return (
    <div className="space-y-4 p-4 sm:p-5">
      <div>
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className={cn("rounded-full px-2 py-0.5 font-semibold", SEV_UI[sev][1])}>嚴重程度：{SEV_UI[sev][0]}</span>
          <span className="rounded-full bg-muted px-2 py-0.5 text-muted-foreground">{state(f)[0]}</span>
          <span className="text-muted-foreground">{whenFull(f.t)}・{kind}</span>
        </div>
        <h3 className="mt-2 hidden text-lg font-bold leading-snug lg:block">{f.title}</h3>
      </div>
      <div>
        <H>發生了什麼</H>
        <p className="break-words text-sm leading-relaxed">{f.detail}</p>
        {f.where && <p className="mt-1 text-sm"><MapPin className="mr-1 inline size-3.5 align-[-2px] text-muted-foreground" aria-hidden />{f.where}</p>}
        {f.link && <a href={hubLink(f.link)} className="mt-1 inline-block text-sm text-primary hover:underline">看錄影</a>}
      </div>
      {ip && rows && rows.length > 0 && (
        <div>
          <H>{`發生經過（${ip} 最近 ${rows.length} 筆，全部在「證據」分頁）`}</H>
          <ol className="divide-y rounded-lg border text-xs">
            {rows.map((r, i) => (
              <li key={`${r.t}-${i}`} className="flex gap-2 px-3 py-1.5">
                <span className="w-5 shrink-0 text-muted-foreground">{i + 1}</span>
                <span className="shrink-0 tabular-nums text-muted-foreground">{whenFull(r.t).split(" ")[1]}</span>
                <span className="shrink-0 font-medium">{r.device || EVIDENCE_KIND[r.kind] || r.kind}</span>
                <span className="min-w-0 truncate text-muted-foreground" title={r.path}>{r.method && `${r.method} `}{r.path}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
      {f.ai && (
        <div>
          <H>Claude 的看法</H>
          <p className="text-sm leading-relaxed"><span className="mr-1.5 font-semibold">{AI_UI[f.ai.v]}：</span>{f.ai.text}</p>
        </div>
      )}
      {f.block && (
        <p className="text-sm leading-relaxed text-muted-foreground">
          {f.block.off ? `標成誤報後，已經解除路由器對 ${f.block.ip} 的封鎖，之後也不會再自動封它。` : `因為 Claude 判斷是真的，路由器已經自動封鎖 ${f.block.ip}（${f.block.days} 天）。封錯了就標成「誤報」，會馬上解除。`}
        </p>
      )}
      <div className="rounded-lg border border-primary/30 bg-primary/5 px-3 py-2.5">
        <H>建議怎麼處理</H>
        <p className="text-sm leading-relaxed">{f.mark?.v === "false" ? "已經標成誤報，不用處理。" : f.mark?.v === "mine" ? "你說這是你自己做的，不用處理。" : f.mark?.v === "drill" ? "這是故意測試偵測器的演習，不用處理。" : ADVICE[f.kind] || "看過之後，標成「真的」或「誤報」。"}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-muted-foreground">{f.mark?.by === "auto" ? "系統確認：" : "這一筆是"}</span>
        {([...(["mine", "real", "false"] as const), ...(f.mark?.v === "drill" ? (["drill"] as const) : [])] as Mark[]).map((v) => (
          <button key={v} type="button" aria-pressed={f.mark?.v === v} disabled={busy} onClick={() => onMark(v)}
            className={cn("min-h-10 rounded-full border px-5 text-sm font-semibold", f.mark?.v === v ? (v === "real" ? "border-red-600 bg-red-600 text-white" : "border-foreground bg-foreground text-background") : "hover:bg-muted")}>
            {v === "mine" ? "我做的" : v === "real" ? "真的" : v === "drill" ? "演習" : "誤報"}
          </button>
        ))}
        {f.mark && <span className="text-xs text-muted-foreground">再按一次取消</span>}
      </div>
    </div>
  );
}
