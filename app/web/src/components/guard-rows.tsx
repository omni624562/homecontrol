import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import { hubLink } from "@/lib/hub-base";
import { cn } from "@/lib/utils";

interface Who { name?: string; country?: string; org?: string; abuse?: string }
interface GuardEvent { t: number; ip: string; kind: string; n: number; device?: string; text: string; banned?: boolean; paths?: string[]; info?: Who }
interface GuardInfo {
  log: GuardEvent[];
  bans: { ip: string; left: number; times: number; info?: Who }[];
  today: number;
  ai: boolean;
  ai_ready: boolean;
  ai_last: { t: number; text?: string; error?: string } | null;
}

const when = (t: number) => {
  const d = new Date(t * 1000);
  const today = new Date().toDateString() === d.toDateString();
  const yest = new Date(Date.now() - 86400000).toDateString() === d.toDateString();
  return `${today ? "" : yest ? "昨天 " : `${d.getMonth() + 1}/${d.getDate()} `}${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
const left = (s: number) => (s >= 3600 ? `${Math.ceil(s / 3600)} 小時` : `${Math.max(1, Math.ceil(s / 60))} 分鐘`);
const GOOD = "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300";
const WARN = "bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300";
const BAD = "bg-red-50 text-red-800 dark:bg-red-500/15 dark:text-red-300";
const STRONG = ["passkey", "proof", "code"];
const whoText = (w: Who) => [w.country, w.org || w.name].filter(Boolean).join("・");

// 外面的連線紀錄：誰進來過、誰被擋、封鎖中的來源；平常收成一列
export function GuardRows() {
  const [g, setG] = useState<GuardInfo | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = () => api<GuardInfo>("GET", "/api/guard").then(setG).catch(() => setG(null));
  useEffect(() => { load(); }, []);
  if (!g) return null;
  const run = async (fn: () => Promise<GuardInfo>, ok: string) => {
    setBusy(true);
    try {
      setG(await fn());
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  // 來源是哪裡來的：查過的顯示國家、單位、檢舉信箱；沒查過的給一顆「查來源」
  const who = (ip: string, info?: Who) => info ? (
    <span className="block break-all text-xs text-muted-foreground">{whoText(info) || "登記資料沒有寫單位"}{info.abuse && <>・檢舉：<a className="underline underline-offset-2" href={`mailto:${info.abuse}`}>{info.abuse}</a></>}</span>
  ) : (
    <button type="button" disabled={busy} className="text-xs text-muted-foreground underline underline-offset-2" onClick={() => run(() => api<GuardInfo>("POST", `/api/guard/lookup/${encodeURIComponent(ip)}`), "查到了")}>查來源</button>
  );
  const alarm = g.log.some((e) => !!e.device && STRONG.includes(e.kind) && e.n >= 3 && Date.now() / 1000 - e.t < 86400);
  const tag = (e: GuardEvent): [string, string] =>
    e.kind === "login" ? ["進來", GOOD] : e.kind === "ban" || e.banned ? ["封鎖", BAD] : e.device && STRONG.includes(e.kind) && e.n >= 3 ? ["注意", BAD] : ["擋下", WARN];
  return (
    <div className="px-4 py-3.5 sm:px-5">
      <button type="button" aria-expanded={open} onClick={() => { setOpen(!open); if (!open) load(); }} className="flex w-full items-center gap-2 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <span className="min-w-0 flex-1">
          <span className="block font-medium">外面的連線紀錄</span>
          <span className="block text-sm text-muted-foreground">{g.bans.length ? `封鎖中 ${g.bans.length} 個來源` : g.log.length ? "試太多次的來源會自動封鎖" : "還沒有紀錄"}</span>
        </span>
        <span className={cn("shrink-0 rounded-full px-2.5 py-1 text-sm", alarm ? BAD : GOOD)}>{alarm ? "有可疑的" : g.today ? `24 小時內擋下 ${g.today} 次` : "24 小時內沒事"}</span>
        <ChevronRight className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          {g.bans.length > 0 && (
            <div className="overflow-hidden rounded-xl border">
              <p className="bg-muted/50 px-3 py-2 text-sm font-semibold text-muted-foreground">封鎖中</p>
              {g.bans.map((b) => (
                <div key={b.ip} className="flex items-center gap-2 border-t px-3 py-2">
                  <span className="min-w-0 flex-1"><span className="block break-all font-medium">{b.ip}</span>
                    <span className="block text-sm text-muted-foreground">還有 {left(b.left)}{b.times > 1 && `・一天內第 ${b.times} 次`}</span>
                    {who(b.ip, b.info)}</span>
                  <Button variant="outline" size="sm" disabled={busy} onClick={() => run(() => api<GuardInfo>("DELETE", `/api/guard/bans/${encodeURIComponent(b.ip)}`), "解除了")}>解除</Button>
                </div>
              ))}
            </div>
          )}
          {g.log.length > 0 ? (
            <div className="overflow-hidden rounded-xl border">
              <p className="bg-muted/50 px-3 py-2 text-sm font-semibold text-muted-foreground">最近</p>
              <div className="max-h-96 overflow-y-auto">
                {g.log.map((e, i) => {
                  const [label, cls] = tag(e);
                  return (
                    <div key={i} className="flex items-start gap-2 border-t px-3 py-2">
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium">{e.device ? `${e.device} ` : ""}{e.text}{e.n > 1 && ` ×${e.n}`}</span>
                        <span className="block break-all text-sm text-muted-foreground">{when(e.t)}・{e.ip}</span>
                        {e.paths && e.paths.length > 0 && <span className="block break-all text-xs text-muted-foreground">試了：{e.paths.join("、")}</span>}
                        {e.kind !== "login" && who(e.ip, e.info)}
                      </span>
                      <span className={cn("shrink-0 rounded-full px-2 py-0.5 text-xs", cls)}>{label}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : <p className="rounded-xl bg-muted p-3 text-sm text-muted-foreground">外面還沒有人來試過。</p>}
          <p className="text-xs leading-relaxed text-muted-foreground">只留最近 200 筆。家裡和 VPN 的連線不會記在這裡，也不會被封鎖。被封的來源會自動查公開的 IP 登記資料（只送對方的 IP）；登記的通常是機房或電信商，不是人。</p>
        </div>
      )}
    </div>
  );
}

/** 安全頁「安全的設定」裡的一列：可疑連線要不要請 Claude 判讀（以前在「紀錄」分頁最下面） */
export function GuardAi() {
  const [g, setG] = useState<GuardInfo | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<GuardInfo>("GET", "/api/guard").then(setG).catch(() => setG(null)); }, []);
  if (!g) return null;
  const run = async (fn: () => Promise<GuardInfo>, ok: string) => {
    setBusy(true);
    try {
      setG(await fn());
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2 border-t px-4 py-3 sm:px-5">
      <div className="flex items-center gap-3">
        <span className="min-w-0 flex-1"><span className="block font-medium">讓 Claude 判讀可疑連線</span>
          <span className="block text-sm leading-relaxed text-muted-foreground">封鎖或通行證可能外流時，通知多一段白話判斷。會把紀錄（時間、對方的 IP、被試的網址、裝置名稱）送到 Anthropic；它只給意見，不會動設定。</span></span>
        <Switch checked={g.ai} disabled={busy || (!g.ai && !g.ai_ready)} aria-label="讓 Claude 判讀可疑連線"
          onCheckedChange={(ai) => run(() => api<GuardInfo>("PUT", "/api/guard", { ai }), ai ? "打開了：下次有可疑連線會請 Claude 看" : "關了：紀錄不會再送出去")} />
      </div>
      {!g.ai_ready && <p className="text-sm text-muted-foreground">要先設定 Claude 金鑰：<a className="underline underline-offset-2" href={hubLink("#settings/s-ask")}>外部服務與隱私</a></p>}
      {g.ai && g.ai_last && (
        <p className={cn("rounded-lg p-2.5 text-sm leading-relaxed", g.ai_last.error ? WARN : "bg-orange-500/10")}>
          {when(g.ai_last.t)} · {g.ai_last.text || `上次沒問到：${g.ai_last.error}`}
        </p>
      )}
    </div>
  );
}
