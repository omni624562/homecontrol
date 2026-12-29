import { useState, type ReactNode } from "react";
import { AlertTriangle, Bell, BellOff, CheckCircle2, ChevronRight, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/responsive-sheet";
import { secUrl } from "@/lib/sec-url";
import type { WatchData } from "@/components/net-watch";
import type { GuardStats } from "@/components/guard-stats";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { Partial } from "@/components/sec-ui";
import { useHub } from "@/lib/hub";
import { adminHref, useOutside } from "@/lib/logout";
import { isRawName, netName, type NetData } from "@/lib/net";
import { cn } from "@/lib/utils";

// 首頁右上角的鈴鐺「要你做的事」：全站需要你動手的事放在一起
// 網路監測、插座常斷線、新裝置還沒取名字、LINE 送不出去、備份失敗、路由器連不上、外面的連線（通行證可能外流、同一個單位一直來）
// 紅色（真的出事）另外在首頁放一行橫幅；其他只在鈴鐺裡
// 「先不用提醒」：30 天內不算進數字；變嚴重（例如憑證剩不到 7 天）或數字變大（斷更多次）就再出現

type Tone = "bad" | "warn" | "info";
export interface Todo { key: string; tone: Tone; title: string; why: string; act: ReactNode; n?: number; snoozable?: boolean }
interface PlugHealth { id: string; name: string; drops: number; level: string; tip?: string }
interface Snooze { tone: Tone; n: number; until: number }
interface StuckCam { id: string; name: string; stuck?: { box: [number, number, number, number]; since: number }[] }

// 一直沒動的「人」那一塊的小圖：從現在的畫面裁出正方形（畫面是 16:9，寬高比例要換算）
function StuckThumb({ cam, box }: { cam: string; box: [number, number, number, number] }) {
  const [x, y, w, h] = box;
  const rw = Math.min(1, Math.max(w * 1.6, h * 1.6 * 9 / 16, 0.08)), rh = Math.min(1, rw * 16 / 9);
  const left = Math.min(1 - rw, Math.max(0, x + w / 2 - rw / 2)), top = Math.min(1 - rh, Math.max(0, y + h / 2 - rh / 2));
  return (
    <span className="relative block size-16 shrink-0 overflow-hidden rounded-md bg-muted">
      <img src={`/api/cameras/${cam}/snapshot.jpg`} alt="一直沒動的那一塊" className="absolute max-w-none"
        style={{ width: `${100 / rw}%`, height: `${100 / rh}%`, left: `${(-left / rw) * 100}%`, top: `${(-top / rh) * 100}%` }}
        onError={(e) => { e.currentTarget.style.display = "none"; }} />
      <i className="absolute border-2 border-amber-500" style={{ left: `${((x - left) / rw) * 100}%`, top: `${((y - top) / rh) * 100}%`, width: `${(w / rw) * 100}%`, height: `${(h / rh) * 100}%` }} />
    </span>
  );
}

const RANK: Record<Tone, number> = { info: 0, warn: 1, bad: 2 };

function Go({ href, children }: { href: string; children: ReactNode }) {
  const away = useOutside();
  // 在外面打不開管理用的頁面：不放按鈕，講什麼時候能看
  if (away && adminHref(href)) return <span className="shrink-0 text-xs text-muted-foreground">回家或連 VPN 再看</span>;
  return <Button size="sm" variant="outline" asChild className="shrink-0 bg-background"><a href={href}>{children}</a></Button>;
}

export function useTodos() {
  const { state } = useHub();
  const [busy, setBusy] = useState<string | null>(null);
  const configured = !!state?.router?.configured;
  const every = 5 * 60000;
  const away = useOutside(); // 管理用的在外面本來就讀不到：不要去要，也不要說「讀不到」
  const wL = useLoad<WatchData>(away ? "" : "/api/netwatch", every), pL = useLoad<{ plugs: PlugHealth[] }>("/api/net/plug-health", every), gL = useLoad<GuardStats>(away ? "" : "/api/guard/stats?days=1", every);
  const sL = useLoad<{ items: Record<string, Snooze> }>("/api/todo/snooze", every), cL = useLoad<{ cameras: StuckCam[] }>("/api/cameras", every), nL = useLoad<NetData>(configured && !away ? "/api/net" : "", every);
  const all6 = [wL, pL, gL, sL, cL, ...(configured && !away ? [nL] : [])];
  const w = wL.d, plugs = pL.d?.plugs || [], guard = gL.d?.alerts || [], cams = cL.d?.cameras || [], net = nL.d;
  // 還不知道哪些按過「先不用提醒」之前不要亮：不然每次打開鈴鐺都先跳出一堆、再消失
  const snooze: Record<string, Snooze> = sL.d?.items || {};
  const known = !!sL.d || !!sL.err;
  const failed = all6.filter((x) => x.err && !x.denied);
  const reading = all6.some((x) => !x.d && !x.err && !(away && (x === wL || x === gL)));

  const accept = async (id: string) => {
    setBusy(id);
    try {
      wL.set(await api<WatchData>("POST", "/api/netwatch/accept", { id }));
      toast.success("好，以後用現在的設定為準");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const ignoreStuck = async (cam: StuckCam, box: [number, number, number, number]) => {
    setBusy(`stuck-${cam.id}`);
    try {
      await api("POST", `/api/cameras/${cam.id}/ignore-stuck`, { box });
      toast.success(`好，${cam.name} 不再看那一塊`, { description: "要改回來：攝影機 → 畫面，點那塊灰色的「不要看」刪掉" });
      cL.retry();
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(null);
    }
  };
  const mute = async (x: Todo, clear = false) => {
    try {
      const d = await api<{ items: Record<string, Snooze> }>("POST", "/api/todo/snooze", clear ? { key: x.key, clear: true } : { key: x.key, tone: x.tone, n: x.n || 0, days: 30 });
      sL.set({ items: d.items || {} });
      if (!clear) toast.success("好，30 天內先不提醒", { description: "變嚴重的話會再出現" });
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    }
  };

  const all: Todo[] = [];
  if (state && known) {
    if (state.router?.configured && !state.router.ok) all.push({ key: "router", tone: "bad", title: "路由器連不上", why: state.router.error || "看不到誰在家、家裡有哪些裝置", act: <Go href="#net">看看</Go> });
    // LINE 則數用完，但手機推播已經收「其他通知」：通知照樣收得到，不用提醒
    if (state.notify?.error && !(state.notify.covered && state.notify.error.includes("免費則數"))) all.push({ key: "line", tone: "bad", title: "LINE 通知送不出去", why: state.notify.error, act: <Go href="#settings/s-notify">去設定</Go> });
    if (state.backup?.ok === false) all.push({ key: "backup", tone: "bad", title: "備份失敗", why: "最近一次備份沒有成功", act: <Go href="#status/system">看細節</Go> });
    for (const c of (w?.checks || []).filter((x) => x.status !== "ok" && x.status !== "unknown")) {
      const own = (c.kind === "drift" && c.status === "drift") || (c.kind === "failed" && c.status === "bad");
      const act = own
        ? <Button size="sm" variant="outline" className="shrink-0 bg-background" disabled={busy === c.id} onClick={() => accept(c.id)}>{c.kind === "failed" ? "知道了" : "這是我改的"}</Button>
        : <Go href={secUrl("net")}>看細節</Go>;
      const tone: Tone = c.status === "bad" || c.status === "drift" ? "bad" : c.status === "info" ? "info" : "warn";
      all.push({ key: `nw-${c.id}`, tone, title: c.label, why: c.detail, act, snoozable: !own && tone !== "bad" });
    }
    for (const a of guard)
      all.push({ key: a.key, tone: a.tone, title: a.title, why: a.why, snoozable: a.tone !== "bad", act: <Go href={secUrl("story")}>看分析</Go> });
    // 常斷線的插座：一個一件的話，十幾件都是同一句，真正不一樣的那件會被淹掉 → 兩個以上合成一件。
    // 以前一個一個按過「先不用提醒」的照舊安靜（還是各自一件，會排到「先不提醒的」那邊）
    const flaky = plugs.filter((x) => x.level === "bad");
    const hushed = (p: PlugHealth) => { const s = snooze[`plug-${p.id}`]; return !!s && p.drops <= s.n; };
    const loud = flaky.filter((p) => !hushed(p));
    const sum = loud.reduce((a, p) => a + p.drops, 0);
    const group = snooze["plugs-flaky"];
    const one = (p: PlugHealth): Todo => ({ key: `plug-${p.id}`, tone: "info", n: p.drops, snoozable: true, title: p.drops < 3 ? `${p.name} 斷線斷了很久` : `${p.name} 最近常斷線`, why: `30 天斷了 ${p.drops} 次${p.tip ? `。${p.tip}` : ""}`, act: <Go href="#status/system/plugs">看建議</Go> });
    for (const p of flaky.filter(hushed)) all.push(one(p));
    // 合起來那件已經按過「先不用提醒」：好了幾個、只剩一個時也照舊安靜，不要換個名字又跳出來
    if (loud.length === 1 && !(group && sum <= group.n)) all.push(one(loud[0]));
    else if (loud.length === 1) all.push({ ...one(loud[0]), key: "plugs-flaky", n: sum });
    else if (loud.length > 1) {
      const top = [...loud].sort((a, b) => b.drops - a.drops);
      // 超過一半的插座都在斷：比較像 Wi-Fi、基地台的事，不要叫人一個一個換插座
      const many = flaky.length * 2 > state.plugs.length;
      all.push({
        key: "plugs-flaky", tone: "info", n: sum, snoozable: true, title: `${loud.length} 個插座最近常斷線`,
        why: `${top.slice(0, 3).map((p) => p.name).join("、")}${loud.length > 3 ? " 等" : ""}・30 天共斷了 ${sum} 次。${many ? "這麼多個一起斷，比較像 Wi-Fi 或基地台的問題，先不用換插座" : "每一個的狀況和建議在「看建議」"}`,
        act: <Go href="#status/system/plugs">看建議</Go>,
      });
    }
    for (const c of cams)
      for (const k of c.stuck || []) {
        const min = Math.round((Date.now() / 1000 - k.since) / 60);
        all.push({
          key: `stuck-${c.id}-${k.box.map((v) => Math.round(v * 100)).join("-")}`, tone: "warn", snoozable: true,
          title: `${c.name} 有個「人」${min >= 90 ? `${Math.round(min / 60)} 小時` : `${min} 分鐘`}都沒動`,
          why: "多半是東西被認成人（娃娃、掛著的衣服），會讓房間一直算「有人」，影響有人就開燈、沒人自動關。按「不要看這裡」就把框起來那塊加進「不要看的地方」；真的有人一直在那裡就按「先不用提醒」。",
          act: (
            <span className="flex items-center gap-2">
              <StuckThumb cam={c.id} box={k.box} />
              <Button size="sm" variant="outline" className="shrink-0 bg-background" disabled={busy === `stuck-${c.id}`} onClick={() => ignoreStuck(c, k.box)}>不要看這裡</Button>
            </span>
          ),
        });
      }
    const fresh = (net?.clients || []).filter((c) => c.online && !c.plug && !c.label && isRawName(c.name) && c.first && net!.now - c.first < 86400);
    if (fresh.length) all.push({ key: "fresh", tone: "info", n: fresh.length, snoozable: true, title: `${fresh.length} 台新裝置還沒取名字`, why: `第一次連上家裡的網路：${fresh.slice(0, 3).map((c) => netName(c)).join("、")}`, act: <Go href="#net">取名字</Go> });
  }
  all.sort((a, b) => RANK[b.tone] - RANK[a.tone]);
  const quiet = (x: Todo) => {
    const s = snooze[x.key];
    return !!s && !!x.snoozable && RANK[x.tone] <= RANK[s.tone] && (x.n || 0) <= s.n;
  };
  const todo = all.filter((x) => !quiet(x));
  const muted = all.filter(quiet);
  return { ready: !!state && !reading, away, todo, muted, mute, failed: failed.length > 0, retry: () => failed.forEach((x) => x.retry()) };
}

export type Todos = ReturnType<typeof useTodos>;

// 標題列的鈴鐺：紅點＋數字（有真的出事）、灰色數字（一般提醒）、沒事只有鈴鐺
export function TodoBell({ t, open, onOpenChange }: { t: Todos; open: boolean; onOpenChange: (v: boolean) => void }) {
  const n = t.todo.length;
  const bad = t.todo.some((x) => x.tone === "bad");
  return (
    <>
      <Button variant="outline" className="relative h-9 rounded-full bg-background px-2.5" onClick={() => onOpenChange(true)}
        title={n ? `要你做的事：${n} 件` : t.ready && !t.failed ? "沒有要你處理的事" : "要你做的事"} aria-label={n ? `要你做的事 ${n} 件` : t.ready && !t.failed ? "要你做的事：沒有" : "要你做的事"}>
        <Bell />
        {n > 0 && (
          <span className={cn("absolute -top-1.5 -right-1.5 flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-xs font-bold tabular-nums",
            bad ? "bg-red-600 text-white" : "bg-muted-foreground/80 text-background")}>{n}</span>
        )}
      </Button>
      <Sheet open={open} onOpenChange={onOpenChange} icon={<Bell />} title="要你做的事" wide
        description={n ? "處理好或按「先不用提醒」就會從這裡消失" : undefined}>
        {t.failed && <div className="mb-3"><Partial retry={t.retry} /></div>}
        {!n && t.failed ? null : !n && !t.ready ? (
          <div className="flex items-center gap-2 py-6 text-muted-foreground"><Loader2 className="size-5 animate-spin" />正在看…</div>
        ) : !n ? (
          <div className="flex items-center gap-2 py-6 text-muted-foreground"><CheckCircle2 className="size-5 text-emerald-600" />沒有要你處理的事</div>
        ) : (
          <ul className="-mx-4 divide-y sm:-mx-5">
            {t.todo.map((x) => (
              <li key={x.key} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-5">
                <span className={cn("size-2.5 shrink-0 rounded-full", x.tone === "bad" ? "bg-red-500" : x.tone === "warn" ? "bg-amber-500" : "bg-slate-400")} aria-hidden />
                <div className="min-w-0 flex-1 basis-48">
                  <div className="font-medium">{x.title}</div>
                  <div className="text-sm leading-relaxed text-muted-foreground">{x.why}</div>
                </div>
                <div className="flex shrink-0 items-center gap-1.5" onClick={(e) => { if ((e.target as HTMLElement).closest("a")) onOpenChange(false); }}>
                  {x.snoozable && <Button size="sm" variant="ghost" className="text-muted-foreground" onClick={() => t.mute(x)}><BellOff />先不用提醒</Button>}
                  {x.act}
                </div>
              </li>
            ))}
          </ul>
        )}
        {t.away && <p className="mt-3 text-sm text-muted-foreground">你在外面：網路和安全的提醒要在家裡 Wi-Fi 或連 VPN 才看得到。</p>}
        {t.muted.length > 0 && (
          <details className="mt-4 text-sm text-muted-foreground">
            <summary className="cursor-pointer select-none">先不提醒的 {t.muted.length} 件</summary>
            <ul className="mt-2 space-y-1.5">
              {t.muted.map((x) => (
                <li key={x.key} className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate">{x.title}</span>
                  <Button size="sm" variant="ghost" onClick={() => t.mute(x, true)}>恢復提醒</Button>
                </li>
              ))}
            </ul>
          </details>
        )}
      </Sheet>
    </>
  );
}

// 首頁一行橫幅：只有真的出事（紅色）才出現
export function TodoBanner({ t, onOpen }: { t: Todos; onOpen: () => void }) {
  const bad = t.todo.filter((x) => x.tone === "bad");
  if (!bad.length) return null;
  return (
    <button onClick={onOpen}
      className="mb-4 flex w-full items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-4 py-2.5 text-left text-red-800 transition-colors hover:bg-red-100 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-200 dark:hover:bg-red-500/15">
      <AlertTriangle className="size-4 shrink-0" />
      <span className="min-w-0 flex-1 truncate font-medium">{bad[0].title}{bad.length > 1 && <span className="font-normal">，還有 {bad.length - 1} 件</span>}</span>
      <ChevronRight className="size-4 shrink-0" />
    </button>
  );
}
