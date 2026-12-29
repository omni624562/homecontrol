// 錄影：播放視窗（紀錄、摘要、找錄影都用這個）、首頁「昨天門口」卡片、攝影機頁「回放」（找錄影＋時間軸）
// 影片都在 Jetson（錄影機）上，經過樹莓派檢查權限才拿得到；只有「可以看攝影機」的裝置看得到
import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronLeft, ChevronRight, Film, Images, Loader2, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, isDenied } from "@/lib/api";
import { useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";
import { ZoomPan } from "@/components/zoom-pan";

const pad2 = (n: number) => String(n).padStart(2, "0");
const hms = (t: number) => { const d = new Date(t * 1000); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`; };
const hm = (t: number) => hms(t).slice(0, 5);
const dayLabel = (t: number) => {
  const d = new Date(t * 1000), now = new Date();
  const days = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() - new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()) / 864e5);
  return days === 0 ? "今天" : days === 1 ? "昨天" : `${d.getMonth() + 1}/${d.getDate()}`;
};

export interface ClipTarget {
  cam: string;
  t: number; // 發生的那一刻（回放：從這裡開始）
  title: string;
  replay?: boolean; // 回放：一次 2 分鐘，播完接下一段
  photos?: { id: string; frames: number }; // 紀錄裡偵測到時存的照片
}

const EVENT_BEFORE = 10, EVENT_AFTER = 20, REPLAY_LEN = 120;

// ---- 播放視窗 ----
export function ClipPlayer({ target, onClose }: { target: ClipTarget | null; onClose: () => void }) {
  const [t, setT] = useState(0);
  const [tab, setTab] = useState<"video" | "photo">("video");
  const [photo, setPhoto] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [pos, setPos] = useState(0);
  const [ready, setReady] = useState(""); // 哪一段已經有畫面了（剪影片要幾秒，先講在做什麼）
  const showing = useRef("");
  const [zoomed, setZoomed] = useState(false);
  const vid = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (!target) return;
    setT(target.t);
    setPhoto(0);
    setErr(null);
    const fresh = target.t + (target.replay ? REPLAY_LEN : EVENT_AFTER) > Date.now() / 1000 - 5;
    setTab(fresh && target.photos ? "photo" : "video"); // 剛發生：錄影還沒寫好，先看照片
  }, [target]);
  useEffect(() => { setZoomed(false); }, [t, target]); // 換一段影片：放大會還原，內建控制列要回來
  if (!target) return null;
  const before = target.replay ? 0 : EVENT_BEFORE, after = target.replay ? REPLAY_LEN : EVENT_AFTER;
  const src = `/api/cameras/${target.cam}/clip.mp4?t=${Math.round(t)}&before=${before}&after=${after}`;
  showing.current = src;
  // 播不出來：問一下真正的原因（沒有錄到、錄影機連不上、還在錄）
  const why = async () => {
    let text = "這段影片播不出來，等一下再試";
    try {
      const r = await fetch(src, { headers: { Range: "bytes=0-0" } });
      const code = r.status;
      if (!r.ok) text = ((await r.json().catch(() => null)) as { detail?: string } | null)?.detail || text;
      if (code === 404) text = `${text}（沒事的錄影只留幾天，有事的片段留比較久）`;
    } catch {
      text = "連不上家庭中控，看一下網路";
    }
    if (showing.current === src) setErr(text);
  };
  const later = t + after > Date.now() / 1000 - 5;
  const n = (target.photos?.frames || 0) + 1;
  const shift = (d: number) => { setErr(null); setT((x) => Math.min(x + d, Date.now() / 1000 - after - 5)); };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl gap-3 p-3 sm:p-4">
        <DialogTitle className="pr-8 text-base">{target.title}<span className="ml-2 text-sm font-normal text-muted-foreground">{dayLabel(target.t)} {hms(target.t)}</span></DialogTitle>
        {target.photos && (
          <div className="flex w-fit gap-1 rounded-full border p-1" role="tablist">
            {([["video", "影片", Film], ["photo", `照片 ${n} 張`, Images]] as const).map(([k, label, I]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={cn("flex items-center gap-1.5 rounded-full px-3 py-1 text-sm", tab === k ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted")}><I className="size-4" />{label}</button>
            ))}
          </div>
        )}
        {tab === "video" ? (
          <>
            {later ? (
              <div className="flex aspect-video items-center justify-center rounded-md bg-muted px-6 text-center text-sm text-muted-foreground">影片還在錄，大約 {Math.ceil(t + after + 5 - Date.now() / 1000)} 秒後就能看{target.photos ? "；先看照片" : ""}。</div>
            ) : err ? (
              <div className="flex aspect-video items-center justify-center rounded-md bg-muted px-6 text-center text-sm text-muted-foreground">{err}</div>
            ) : (
              <ZoomPan key={src} className="aspect-video w-full rounded-md bg-black" onZoom={setZoomed}>
              {ready !== src && <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center gap-2 text-sm text-white/80"><Loader2 className="size-4 animate-spin" />正在準備影片…</div>}
              {/* 放大時拿掉內建控制列（會跟著被放大、跑出畫面）：點一下畫面就暫停／播放 */}
              <video key={src} ref={vid} src={src} controls={!zoomed} autoPlay muted playsInline className="size-full"
                onClick={(e) => { if (zoomed) { const el = e.currentTarget; if (el.paused) el.play(); else el.pause(); } }}
                onTimeUpdate={(e) => setPos(e.currentTarget.currentTime / Math.max(1, e.currentTarget.duration || before + after))}
                onLoadedData={() => setReady(src)}
                onError={() => void why()}
                onEnded={() => { if (target.replay && t + 2 * REPLAY_LEN < Date.now() / 1000) setT(t + REPLAY_LEN); }} />
              </ZoomPan>
            )}
            <div className="flex items-center gap-2 text-xs tabular-nums text-muted-foreground">
              <span>{hms(t - before)}</span>
              <div className="relative h-1.5 flex-1 rounded-full bg-muted">
                <i className="absolute inset-y-0 left-0 rounded-full bg-primary" style={{ width: `${Math.min(100, pos * 100)}%` }} />
                {!target.replay && t === target.t && <b className="absolute -top-1 h-3.5 w-0.5 bg-red-500" style={{ left: `${(before / (before + after)) * 100}%` }} title="發生的那一刻" />}
              </div>
              <span>{hms(t + after)}</span>
            </div>
            <div className="flex flex-wrap gap-2">
              {target.replay && <Button variant="outline" size="sm" onClick={() => shift(-300)}>－5 分鐘</Button>}
              <Button variant="outline" size="sm" onClick={() => shift(-30)}><ChevronLeft />往前 30 秒</Button>
              <Button variant="outline" size="sm" onClick={() => shift(30)}>往後 30 秒<ChevronRight /></Button>
              {target.replay && <Button variant="outline" size="sm" onClick={() => shift(300)}>＋5 分鐘</Button>}
            </div>
            {!target.replay && <p className="text-xs text-muted-foreground">播發生前 {EVENT_BEFORE} 秒到後 {EVENT_AFTER} 秒，紅線是發生的那一刻。沒有聲音。</p>}
            <p className="text-xs text-muted-foreground">兩指或滑鼠滾輪放大、拖曳移動，右上角按鈕還原{zoomed ? "；放大時點一下畫面暫停／播放" : ""}。</p>
          </>
        ) : target.photos && (
          <>
            <ZoomPan className="rounded-md bg-muted"><img src={`/api/faces/log/${target.photos.id}${photo ? `_${photo}` : ""}.jpg`} alt={`第 ${photo + 1} 張`} className="w-full" draggable={false} /></ZoomPan>
            {n > 1 && (
              <div className="flex items-center gap-2">
                <Button variant="outline" size="icon" aria-label="上一張" disabled={photo === 0} onClick={() => setPhoto(photo - 1)}><ChevronLeft /></Button>
                <span className="flex-1 text-center text-sm text-muted-foreground">第 {photo + 1}／{n} 張（{photo === 0 ? "偵測到時" : `${photo * 2} 秒後`}）</span>
                <Button variant="outline" size="icon" aria-label="下一張" disabled={photo === n - 1} onClick={() => setPhoto(photo + 1)}><ChevronRight /></Button>
              </div>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

// ---- 摘要 ----
interface Highlight { t: number; kind: "object" | "stranger" | "fall" | "night" | "linger"; text: string; id?: string; thumb?: boolean; end?: number }
interface CamSummary { id: string; name: string; role?: string; counts: Record<string, number>; hours: number[]; highlights: Highlight[]; more: number; indexed: boolean }
interface Summary { day: string; cams: CamSummary[]; indexed: boolean; story?: string | null; story_pending?: boolean }
const TONE: Record<Highlight["kind"], string> = { object: "bg-amber-500", stranger: "bg-red-500", fall: "bg-red-500", night: "bg-red-500", linger: "bg-primary" };

function tiles(c: CamSummary): [string, number][] {
  const out: [string, number][] = [];
  const zone = Object.entries(c.counts).filter(([k]) => !["有人來", "陌生人"].includes(k) && !k.startsWith("認出")).sort((a, b) => b[1] - a[1]);
  // 人先講（有人來、陌生人），其他看到的東西（包包、車子…）排後面
  if ("有人來" in c.counts) out.push(["有人來", c.counts["有人來"]]);
  out.push(["陌生人", c.counts["陌生人"] || 0]);
  for (const z of zone) if (out.length < 4) out.push(z);
  return out;
}

const short = (label: string, cam: string) => label.replace(new RegExp(`^${cam}`), "").replace(/^：/, "") || label;

const SEEN_KEY = "summary-seen";

/** 首頁：昨天門口（門口的攝影機；有看攝影機權限才看得到） */
export function SummaryCard() {
  const [s, setS] = useState<Summary | null>(null);
  const [play, setPlay] = useState<ClipTarget | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  // 每台門口攝影機上次看過哪一天的摘要（只記在這台裝置；剛載入時讀一次，這次畫面不變，下次才收起來）
  const [seen] = useState<Record<string, string>>(() => {
    try { return JSON.parse(localStorage.getItem(SEEN_KEY) || "{}"); } catch { return {}; }
  });
  useEffect(() => {
    let n = 0;
    let t: ReturnType<typeof setTimeout>;
    let live = true;
    const load = () => api<Summary>("GET", "/api/summary").then((r) => {
      if (!live) return;
      setS(r);
      if (r.story_pending && n++ < 6) t = setTimeout(load, 15000); // Claude 正在寫一段話：等一下再拿
    }).catch((e) => { if (live && !isDenied(e)) t = setTimeout(load, 10000); }); // 沒有看攝影機的權限：不用再試； 讀不到：畫面上的先留著，等一下再試
    load();
    // 頁面一直開著（電腦、平板）：過了半夜要換成新的「昨天」；半夜錄影分析做完也要換上去。每 30 分鐘、切回這個畫面時重拿
    let day = new Date().toDateString();
    let at = Date.now();
    const again = () => {
      if (new Date().toDateString() === day && Date.now() - at < 30 * 60_000) return;
      day = new Date().toDateString();
      at = Date.now();
      n = 0;
      clearTimeout(t);
      load();
    };
    const iv = setInterval(again, 5 * 60_000);
    const onVis = () => document.visibilityState === "visible" && again();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      live = false;
      clearTimeout(t);
      clearInterval(iv);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);
  const cams = (s?.cams || []).filter((c) => c.role === "entry" && Object.keys(c.counts).length);
  useEffect(() => {
    if (!s?.day) return;
    try {
      const m = JSON.parse(localStorage.getItem(SEEN_KEY) || "{}");
      for (const c of s.cams || []) m[c.id] = s.day;
      localStorage.setItem(SEEN_KEY, JSON.stringify(m));
    } catch { /* 無痕模式：每次都會打開 */ }
  }, [s?.day, s?.cams]);
  if (!cams.length) return null;
  // 平常收成一行；有陌生人、跌倒、半夜有人這類要注意的才自動打開。
  // 同一天的摘要在這台看過一次（自動打開過）就不再打開、也不再標紅：不然整天一打開首頁都是同一件舊事
  const hot = (c: CamSummary) => c.highlights.some((h) => h.kind === "stranger" || h.kind === "fall" || h.kind === "night");
  const urgent = (c: CamSummary) => hot(c) && seen[c.id] !== s?.day;
  const isOpen = (c: CamSummary) => open[c.id] ?? urgent(c);
  return (
    <>
      {cams.map((c) => (
        <Card key={c.id} className={cn("mb-4 gap-0 overflow-hidden py-0", urgent(c) && "border-red-300 dark:border-red-500/40")}>
          <button type="button" onClick={() => setOpen((o) => ({ ...o, [c.id]: !isOpen(c) }))} aria-expanded={isOpen(c)}
            className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-left transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <span className="font-semibold">昨天{c.name}</span>
            <span className="min-w-0 flex-1 truncate text-sm text-muted-foreground">{tiles(c).map(([k, v]) => `${short(k, c.name)} ${v}`).join("・")}</span>
            <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", isOpen(c) && "rotate-180")} />
          </button>
          {isOpen(c) && (
            <div className="space-y-3 border-t px-4 py-3">
              <div className="text-xs text-muted-foreground">{c.indexed ? "全天錄影分析" : "依偵測紀錄（錄影還沒分析）"}</div>
              <div className="grid grid-cols-4 gap-2">
                {tiles(c).map(([k, v]) => (
                  <div key={k} className="rounded-lg border bg-muted/40 px-1 py-1.5 text-center">
                    <div className="text-lg font-bold tabular-nums">{v}</div>
                    <div className="truncate text-[11px] text-muted-foreground">{short(k, c.name)}</div>
                  </div>
                ))}
              </div>
              {s?.story && c === cams[0] && <p className="border-l-2 border-orange-500 pl-2.5 text-sm leading-relaxed">{s.story}</p>}
              {c.highlights.length ? (
                <ul className="divide-y">
                  {c.highlights.map((h) => (
                    <li key={`${h.kind}${h.t}`}>
                      <button type="button" onClick={() => setPlay({ cam: c.id, t: h.t, title: `${c.name}：${short(h.text, c.name)}`, photos: h.id && h.thumb ? { id: h.id, frames: 3 } : undefined })}
                        className="flex w-full items-center gap-3 py-2 text-left hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                        <span className="w-11 shrink-0 text-sm tabular-nums text-muted-foreground">{hm(h.t)}</span>
                        <span className={cn("size-2.5 shrink-0 rounded-full", TONE[h.kind])} aria-hidden />
                        <span className="min-w-0 flex-1 text-sm">{short(h.text, c.name)}</span>
                        <img src={`/api/cameras/${c.id}/frame.jpg?t=${Math.round(h.t)}&w=320`} alt="" loading="lazy" className="h-9 w-16 shrink-0 rounded object-cover bg-muted" />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-muted-foreground">昨天{c.name}沒什麼特別的事。</p>}
              {c.more > 0 && <p className="text-xs text-muted-foreground">還有 {c.more} 件，到攝影機頁的「回放」看。</p>}
            </div>
          )}
        </Card>
      ))}
      <ClipPlayer target={play} onClose={() => setPlay(null)} />
    </>
  );
}

// ---- 攝影機頁：回放（找錄影＋時間軸）----
interface Hit { cam: string; name: string; t: number; cls: string; box: number[]; score: number }
const SUGGEST = ["穿紅衣服的人", "背包", "狗", "腳踏車"];

export function ReplayCard({ cam, camName }: { cam: string; camName: string }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [asked, setAsked] = useState(""); // 現在的結果是找什麼
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [day, setDay] = useState(0); // 0 = 今天
  const [play, setPlay] = useState<ClipTarget | null>(null);
  const rec = useLoad<{ configured: boolean }>("/api/recorder").d?.configured;
  const dayStart = useCallback((d: number) => { const x = new Date(); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - d); return x; }, []);
  const d0 = dayStart(day);
  const line = useLoad<Summary>(`/api/summary?day=${d0.getFullYear()}-${pad2(d0.getMonth() + 1)}-${pad2(d0.getDate())}`);
  const hours = line.d ? line.d.cams.find((c) => c.id === cam)?.hours || Array<number>(24).fill(0) : null;
  const seq = useRef(0);
  const search = async (text: string) => {
    const v = text.trim();
    if (!v) return;
    const my = ++seq.current; // 又找了別的：前一次晚回來的不要蓋掉
    setQ(v);
    setBusy(v);
    setErr(null);
    try {
      const r = await api<{ hits: Hit[] }>("GET", `/api/recordings/search?q=${encodeURIComponent(v)}&cam=${encodeURIComponent(cam)}&days=30`);
      if (my !== seq.current) return;
      setHits(r.hits);
      setAsked(v);
    } catch (e) {
      if (my !== seq.current) return;
      setErr((e as Error).message);
      setHits(null);
    } finally {
      if (my === seq.current) setBusy("");
    }
  };
  const nowH = new Date().getHours();
  const max = Math.max(1, ...(hours || [0]));
  if (!rec) return null; // 沒有錄影機：不顯示
  return (
    <Card className="gap-3 p-4">
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); search(q); }}>
        <Input id="replay-q" value={q} onChange={(e) => setQ(e.target.value)} onFocus={() => { api("POST", "/api/recordings/warm").catch(() => undefined); }} placeholder="打字找錄影，例如：穿紅衣服的人" className="bg-background" aria-label="找錄影" />
        <Button type="submit" disabled={!!busy || !q.trim()}>{busy ? <Loader2 className="animate-spin" /> : <Search />}找</Button>
      </form>
      <div className="flex flex-wrap gap-1.5">
        {SUGGEST.map((s) => <button key={s} type="button" onClick={() => search(s)} className="rounded-full border border-dashed px-2.5 py-0.5 text-xs text-muted-foreground hover:bg-muted">{s}</button>)}
      </div>
      {busy && <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status"><Loader2 className="size-4 animate-spin" />正在最近 30 天的錄影裡找「{busy}」…</p>}
      {err && <p className="text-sm text-destructive">{err}</p>}
      {hits && (hits.length ? (
        <div className={cn("grid grid-cols-3 gap-1.5", busy && "opacity-50")}>
          {hits.map((h) => (
            <button key={`${h.cam}${h.t}`} type="button" onClick={() => setPlay({ cam: h.cam, t: h.t, title: `${h.name}：「${asked}」` })}
              className="relative aspect-video overflow-hidden rounded-md bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label={`${dayLabel(h.t)} ${hm(h.t)}`}>
              <img src={`/api/cameras/${h.cam}/frame.jpg?t=${Math.round(h.t)}&w=320`} alt="" loading="lazy" onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} className="size-full object-cover" />
              <i className="absolute rounded-sm border-2 border-amber-400" style={{ left: `${h.box[0] * 100}%`, top: `${h.box[1] * 100}%`, width: `${h.box[2] * 100}%`, height: `${h.box[3] * 100}%` }} />
              <span className="absolute bottom-0.5 left-0.5 rounded bg-black/60 px-1 text-[10px] tabular-nums text-white">{dayLabel(h.t)} {hm(h.t)}</span>
            </button>
          ))}
        </div>
      ) : <p className="text-sm text-muted-foreground">最近 30 天沒找到「{asked}」。</p>)}
      <p className="text-xs text-muted-foreground">可以找人（穿著、顏色）、動物、包包、車；門、電梯這種固定的東西找不到。當天的錄影要等半夜 2 點分析完才找得到。</p>

      <div className="space-y-2 border-t pt-3">
        <div className="flex flex-wrap gap-1.5">
          {Array.from({ length: 7 }, (_, i) => (
            <button key={i} type="button" onClick={() => setDay(i)} aria-pressed={day === i}
              className={cn("rounded-full border px-2.5 py-0.5 text-xs", day === i ? "border-primary bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted")}>
              {i === 0 ? "今天" : i === 1 ? "昨天" : `${dayStart(i).getMonth() + 1}/${dayStart(i).getDate()}`}
            </button>
          ))}
        </div>
        <div className="flex h-12 items-end gap-0.5" role="group" aria-label={`${camName} 每小時的時間軸`}>
          {Array.from({ length: 24 }, (_, h) => {
            const future = day === 0 && h > nowH;
            const v = hours?.[h] || 0;
            return (
              <button key={h} type="button" disabled={future || !hours} title={`${pad2(h)}:00${v ? `・${v} 次` : ""}`} aria-label={`${pad2(h)} 點${v ? `，${v} 次` : ""}`}
                onClick={() => setPlay({ cam, t: dayStart(day).getTime() / 1000 + h * 3600, title: `${camName} 回放`, replay: true })}
                className={cn("flex-1 rounded-sm transition-colors", future ? "bg-muted/40" : v ? "bg-primary hover:bg-primary/80" : "bg-primary/15 hover:bg-primary/30", day === 0 && h === nowH && "bg-red-500/70")}
                style={{ height: `${future ? 15 : 15 + (v / max) * 85}%` }} />
            );
          })}
        </div>
        <div className="flex justify-between text-[11px] tabular-nums text-muted-foreground"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
        {line.err && !line.d && <p className="text-sm text-muted-foreground">時間軸現在讀不到，<button type="button" className="tap font-medium text-primary hover:underline" onClick={line.retry}>再試一次</button></p>}
        <p className="text-xs text-muted-foreground">柱子越高，那個小時事件越多。點一下從那個小時開始播，一次 2 分鐘，播完接下一段。</p>
      </div>
      <ClipPlayer target={play} onClose={() => setPlay(null)} />
    </Card>
  );
}
