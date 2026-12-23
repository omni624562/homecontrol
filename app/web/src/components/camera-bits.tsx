// 攝影機頁和設定頁共用的小元件：權限、即時畫面、開門偵測，以及攝影機、認臉的資料型別
import { useEffect, useRef, useState } from "react";
import { KeyRound, Loader2, Lock } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useOutside } from "@/lib/logout";
import { pad2 } from "@/lib/format";
import { cn } from "@/lib/utils";

// 網路攝影機：樹莓派每秒看一張快照認人；看到人 → 那間算有動靜（動靜自動開關、地圖），沒人在家時看到人就通知
export interface CamAccess { can_view: boolean; me: string | null; count: number; viewers?: { id: string; name: string }[]; candidates?: { id: string; name: string; kind: string }[] }
export interface Act { notify: "off" | "away" | "always"; scene: string | null; dark: boolean; taken?: boolean }
export interface Zone { id: string; name: string; kind: "area" | "object" | "door"; poly: number[][]; linger: number; act: Act; refs?: number; day?: number; night?: number; busy?: boolean; open?: boolean; score?: number | null }
export interface Line { id: string; name: string; a: number[]; b: number[]; in: Act; out: Act; last?: { way: "in" | "out"; t: number } | null }
export interface Cam { id: string; name: string; host: string; port: number; room: string | null; enabled: boolean; alert: boolean; model?: string; faces?: boolean; role?: "entry" | "room"; light?: string | null; pets?: boolean; fall?: boolean; pet_notify?: boolean; pets_here?: string[]; ignore?: number[][][]; zones?: Zone[]; lines?: Line[];
  night?: boolean | null; person: boolean; score: number | null; ok: boolean | null; error: string | null;
  empty_off?: EmptyOff | null; seen?: number | null; empty?: { done: boolean; pending: number | null } | null; still?: Still | null; still_info?: StillInfo | null; sound?: Sound | null; sound_error?: string | null }
export interface EmptyOff { on: boolean; plugs: string[]; min: number; quiet: string; ask: boolean }
export interface Still { on: boolean; window: string; min: number }
export type SoundLevel = "urgent" | "normal" | "off";
export interface Sound { on: boolean; alarm: SoundLevel; glass: SoundLevel; scream: SoundLevel; dog: SoundLevel }
export interface StillInfo { gap: number; threshold: number; usual: number | null; learned: number; week: { d: string; max: number | null }[]; watching: boolean }

// 誰可以看攝影機畫面：在「管理 → 裝置與權限」開關；這裡只列出名單。沒有任何裝置能看時，才用手機通知的驗證碼開通第一台
export function CamAccessBox({ acc, onChange }: { acc: CamAccess; onChange: (a: CamAccess) => void }) {
  const away = useOutside();
  const [sent, setSent] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  if (!acc.can_view) {
    const send = async () => {
      try {
        await api("POST", "/api/cameras/access/send-code");
        setSent(true);
        toast.success("驗證碼已經傳到手機通知");
      } catch (e) {
        toast.error("沒有送出", { description: (e as Error).message });
      }
    };
    const claim = async () => {
      setBusy(true);
      try {
        const r = await api<{ access: CamAccess }>("POST", "/api/cameras/access/claim", { code });
        onChange(r.access);
        toast.success("這台裝置可以看攝影機了");
      } catch (e) {
        toast.error("沒有開通", { description: (e as Error).message });
      } finally {
        setBusy(false);
      }
    };
    if (acc.count)
      return (
        <div className="mx-4 mt-3 flex items-start gap-2 rounded-lg border border-amber-300/60 bg-amber-50 p-3 text-sm sm:mx-5 dark:border-amber-500/30 dark:bg-amber-500/10">
          <Lock className="mt-0.5 size-4 shrink-0 text-amber-700 dark:text-amber-300" />
          <span>這台裝置沒有看攝影機畫面的權限，也不能改攝影機設定。請在已經可以看的裝置打開「管理 → 裝置與權限」，把這台的「看攝影機」打開。</span>
        </div>
      );
    return (
      <div className="mx-4 mt-3 space-y-2.5 rounded-lg border border-amber-300/60 bg-amber-50 p-3 text-sm sm:mx-5 dark:border-amber-500/30 dark:bg-amber-500/10">
        <div className="flex items-start gap-2"><Lock className="mt-0.5 size-4 shrink-0 text-amber-700 dark:text-amber-300" />
          <span>這台裝置沒有看攝影機畫面的權限，也不能改攝影機設定。目前沒有任何裝置能看，所以用手機通知收到的驗證碼開通。</span>
        </div>
        {sent ? (
          <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); claim(); }}>
            <Input id="cam-code" inputMode="numeric" autoComplete="one-time-code" placeholder="6 位數驗證碼" className="w-36 bg-background" value={code} onChange={(e) => setCode(e.target.value)} aria-label="驗證碼" />
            <Button type="submit" disabled={busy || code.replace(/\D/g, "").length !== 6}>{busy && <Loader2 className="animate-spin" />}開通這台</Button>
            <Button type="button" variant="ghost" onClick={send}>再傳一次</Button>
          </form>
        ) : (
          <Button variant="outline" size="sm" className="bg-background" onClick={send}><KeyRound />傳驗證碼到手機</Button>
        )}
      </div>
    );
  }
  // 已移除的裝置不一個一個列，合成一句「另有 N 台已移除的裝置」
  const gone = (acc.viewers || []).filter((v) => v.name === "已移除的裝置").length;
  const names = (acc.viewers || []).filter((v) => v.name !== "已移除的裝置").map((v) => v.name);
  if (gone) names.push(`另有 ${gone} 台已移除的裝置`);
  return (
    <div className="flex flex-wrap items-center gap-2 px-4 pt-3 sm:px-5">
      <span className="min-w-0 flex-1 basis-56">
        <span className="block font-medium leading-snug">誰可以看畫面</span>
        <span className="block text-sm leading-relaxed text-muted-foreground">{names.length ? names.join("、") : "還沒有"}。只有這些裝置能看畫面、改攝影機設定；認人和通知照常運作。</span>
      </span>
      {away ? <span className="text-sm text-muted-foreground">回家或連 VPN 後，到「管理 → 裝置與權限」改</span>
        : <Button variant="outline" asChild><a href="#status/devices">到「管理 → 裝置與權限」改</a></Button>}
    </div>
  );
}

// 攝影機現在的畫面：上一張載完再過 1 秒拿下一張（不會越積越多）；看不到就顯示原因
type Box = [number, number, number, number]; // 0～1 的 x, y, w, h
const FOLLOW_KEY = "cam-follow";
const HOLD_MS = 10000; // 人走出畫面（或偵測漏了幾張）後，等 10 秒才拉回全畫面
const NEED_HITS = 2; // 連續幾張都看到人才放大（偶爾誤認一張不算）
// 已經放大時，新的框跟現在的差不多就不動（移動不到放大區塊的 1/4、倍數差不到 25%）：免得每張都微微跳
const close = (a: Crop, b: Crop) => Math.abs(a.x - b.x) < 0.25 / a.s && Math.abs(a.y - b.y) < 0.25 / a.s && Math.abs(Math.log(a.s / b.s)) < 0.22;

// 看到人的時候要放大到哪一塊：把所有人框起來、四周留一點，正方形（畫面跟框都是 16:9，正方形的比例才一樣），最多放大 3 倍
function cropFor(boxes: Box[]): { x: number; y: number; s: number } | null {
  if (!boxes.length) return null;
  const x0 = Math.min(...boxes.map((b) => b[0])), y0 = Math.min(...boxes.map((b) => b[1]));
  const x1 = Math.max(...boxes.map((b) => b[0] + b[2])), y1 = Math.max(...boxes.map((b) => b[1] + b[3]));
  const c = Math.min(1, Math.max((x1 - x0) * 1.6, (y1 - y0) * 1.3, 1 / 3));
  if (c > 0.8) return null; // 人已經佔了大半個畫面：不用放大
  const clamp = (v: number) => Math.min(1 - c, Math.max(0, v));
  return { x: clamp((x0 + x1) / 2 - c / 2), y: clamp((y0 + y1) / 2 - c / 2), s: 1 / c };
}

export type Crop = { x: number; y: number; s: number };

// 一直抓即時畫面（fetch，讀得到 X-People 人框）；看到人算出要放大的那一塊，人走了 HOLD_MS 才拉回
export function useCamFeed(id: string, every = 1000, on = true) {
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState(false);
  const [crop, setCrop] = useState<Crop | null>(null);
  const lastSeen = useRef(0);
  const hits = useRef(0);
  const cur = useRef<Crop | null>(null);
  useEffect(() => {
    if (!on) return;
    let stop = false;
    let timer: number | undefined;
    let url: string | null = null;
    const tick = async () => {
      let bad = false;
      try {
        const r = await fetch(`/api/cameras/${id}/snapshot.jpg?t=${Date.now()}`, { cache: "no-store" });
        if (!r.ok) throw new Error(String(r.status));
        let boxes: Box[] = [];
        try { boxes = JSON.parse(r.headers.get("X-People") || "[]"); } catch { /* 舊版沒有 */ }
        const blob = await r.blob();
        if (stop) return;
        const next = URL.createObjectURL(blob);
        setSrc(next);
        if (url) URL.revokeObjectURL(url);
        url = next;
        const c = cropFor(boxes);
        hits.current = boxes.length ? hits.current + 1 : 0;
        if (boxes.length) lastSeen.current = Date.now();
        if (c && hits.current >= NEED_HITS) {
          if (!cur.current || !close(cur.current, c)) { cur.current = c; setCrop(c); }
        } else if (cur.current && ((boxes.length && hits.current >= NEED_HITS) || Date.now() - lastSeen.current > HOLD_MS)) {
          cur.current = null; // 人走了一陣子，或人走近、已經佔了大半個畫面：拉回全畫面
          setCrop(null);
        }
      } catch {
        bad = true;
      }
      if (stop) return;
      setErr(bad);
      timer = window.setTimeout(tick, bad ? 5000 : every);
    };
    tick();
    return () => {
      stop = true;
      window.clearTimeout(timer);
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, every, on]);
  return { src, err, crop };
}

// 「看到人會放大」開不開：記在這台裝置（每個畫面共用同一個設定）
export function useFollow(): [boolean, () => void] {
  const [follow, setFollow] = useState(() => {
    try { return localStorage.getItem(FOLLOW_KEY) !== "0"; } catch { return true; }
  });
  useEffect(() => {
    const on = () => { try { setFollow(localStorage.getItem(FOLLOW_KEY) !== "0"); } catch { /* 無痕模式 */ } };
    addEventListener("cam-follow", on);
    return () => removeEventListener("cam-follow", on);
  }, []);
  const toggle = () => {
    try { localStorage.setItem(FOLLOW_KEY, follow ? "0" : "1"); } catch { /* 無痕模式 */ }
    setFollow(!follow);
    dispatchEvent(new Event("cam-follow"));
  };
  return [follow, toggle];
}

export const zoomStyle = (z: Crop | null): React.CSSProperties => ({
  transform: z ? `scale(${z.s}) translate(${-z.x * 100}%, ${-z.y * 100}%)` : undefined,
  transformOrigin: "0 0",
  transition: "transform 1200ms ease-in-out",
});

export function FollowChip({ follow, zoomed, onToggle, className }: { follow: boolean; zoomed: boolean; onToggle: () => void; className?: string }) {
  return (
    <span role="button" tabIndex={0} aria-pressed={follow}
      onClick={(e) => { e.stopPropagation(); e.preventDefault(); onToggle(); }}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.stopPropagation(); e.preventDefault(); onToggle(); } }}
      className={cn("absolute right-2 bottom-2 z-10 cursor-pointer rounded-full px-2.5 py-1 text-xs font-semibold backdrop-blur transition-colors",
        follow ? "bg-primary/90 text-primary-foreground" : "bg-background/85 text-foreground", className)}>
      {follow ? (zoomed ? "跟著人・放大中" : "看到人會放大") : "全畫面"}
    </span>
  );
}

export function CamLive({ id, name }: { id: string; name: string }) {
  const { src, err, crop } = useCamFeed(id);
  const [follow, toggle] = useFollow();
  const z = follow ? crop : null;
  return (
    <div className="relative aspect-video w-full max-w-xl overflow-hidden rounded-lg border bg-muted">
      {src && <img src={src} alt={`${name} 現在的畫面`} className="size-full object-contain" style={zoomStyle(z)} />}
      <FollowChip follow={follow} zoomed={!!z} onToggle={toggle} />
      {err && <div className="absolute inset-0 flex items-center justify-center bg-muted/90 text-sm text-muted-foreground">讀不到畫面，5 秒後再試</div>}
    </div>
  );
}


// 認臉：登記家人和訪客、認出家人時做什麼、最近的紀錄（只有「可以看攝影機」的裝置看得到）
export interface FacePerson { id: string; name: string; kind: "family" | "guest"; samples: number; at: number | null; notify?: boolean }
export interface FaceLogItem { id: string; t: number; camera: string; kind: "family" | "guest" | "stranger" | "pet" | "fall" | "door" | "zone" | "sound" | "visit"; name?: string | null; sim: number | null; thumb: boolean; frames?: number; desc?: string; sound_t?: number; picked?: string; guess?: { id: string; name: string } }
export interface FaceAct { day?: string | null; night?: string | null; late?: string | null; notify?: boolean }
export interface FaceRep {
  family: FacePerson[]; guests: FacePerson[]; actions: Record<string, FaceAct>; slot: "day" | "night" | "late";
  enroll: { pid: string; name: string; cam: string; count: number; need: number; left: number } | null;
  result: { pid: string; ok: boolean; msg: string } | null; error: string | null; log: FaceLogItem[];
}
export const hhmm = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`; };
