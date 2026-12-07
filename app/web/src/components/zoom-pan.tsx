import { useEffect, useRef, useState, type ReactNode } from "react";
import { ZoomIn, ZoomOut } from "lucide-react";
import { cn } from "@/lib/utils";

// 包住影片、照片或地圖：兩指縮放、滑鼠滾輪縮放、放大後拖曳移動、點兩下放大／還原（預設最多 4 倍）
const MAX = 4;
export type V = { s: number; x: number; y: number }; // 放大倍數，以及往左上移了多少（佔框的比例）

const clampV = (v: V, max = MAX): V => {
  const s = Math.min(max, Math.max(1, v.s));
  const lim = 1 - 1 / s; // 放大後畫面左上角最多可以移到哪
  return { s, x: Math.min(lim, Math.max(0, v.x)), y: Math.min(lim, Math.max(0, v.y)) };
};

// 以框裡的某一點（0～1）為中心，換成新的倍數
const zoomAt = (v: V, s: number, px: number, py: number, max = MAX): V => {
  const cx = v.x + px / v.s, cy = v.y + py / v.s; // 那一點在原圖上的位置
  return clampV({ s, x: cx - px / s, y: cy - py / s }, max);
};

// onView＋apply={false}：不用 CSS 放大，只把倍數和位置交給裡面自己畫（例如地圖改 SVG 的 viewBox，放很大也清楚）
export function ZoomPan({ children, className, onZoom, onScale, onView, apply = true, max = MAX }: {
  children: ReactNode; className?: string; onZoom?: (zoomed: boolean) => void; onScale?: (s: number) => void; onView?: (v: V) => void; apply?: boolean; max?: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [v, setRaw] = useState<V>({ s: 1, x: 0, y: 0 });
  const was = useRef(false);
  const setV = (f: V | ((o: V) => V)) => setRaw((o) => {
    const n = typeof f === "function" ? f(o) : f;
    const z = n.s > 1.01;
    if (z !== was.current) { was.current = z; queueMicrotask(() => onZoom?.(z)); }
    if (n.s !== o.s) queueMicrotask(() => onScale?.(n.s));
    if (n !== o) queueMicrotask(() => onView?.(n));
    return n;
  });
  const pts = useRef(new Map<number, { x: number; y: number }>());
  const start = useRef<{ v: V; d: number; mid: { x: number; y: number } } | null>(null);
  const moved = useRef(false);

  const rel = (x: number, y: number) => {
    const r = box.current!.getBoundingClientRect();
    return { x: (x - r.left) / r.width, y: (y - r.top) / r.height };
  };
  const snap = (): { d: number; mid: { x: number; y: number } } => {
    const a = [...pts.current.values()];
    if (a.length < 2) return { d: 0, mid: rel(a[0].x, a[0].y) };
    return { d: Math.hypot(a[0].x - a[1].x, a[0].y - a[1].y), mid: rel((a[0].x + a[1].x) / 2, (a[0].y + a[1].y) / 2) };
  };

  // 滾輪：React 的 onWheel 是被動的，擋不住頁面一起捲，所以直接掛在元素上。
  // 會改變倍數時才擋頁面；沒放大時往下滾就讓頁面照常捲（不會卡在地圖上）。
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const on = (e: WheelEvent) => {
      if (e.deltaY === 0 || (e.deltaY > 0 && v.s <= 1.01)) return;
      e.preventDefault();
      const p = rel(e.clientX, e.clientY);
      setV((o) => zoomAt(o, o.s * (e.deltaY < 0 ? 1.25 : 0.8), p.x, p.y, max));
    };
    el.addEventListener("wheel", on, { passive: false });
    return () => el.removeEventListener("wheel", on);
  });

  const zoomed = v.s > 1.01;
  return (
    <div ref={box} className={cn("relative touch-none overflow-hidden", className)}
      onDoubleClick={(e) => {
        const p = rel(e.clientX, e.clientY);
        setV((o) => (o.s > 1.01 ? { s: 1, x: 0, y: 0 } : zoomAt(o, 2.5, p.x, p.y, max)));
      }}
      onPointerDown={(e) => {
        pts.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        moved.current = false;
        start.current = { v, ...snap() };
      }}
      onPointerMove={(e) => {
        if (!pts.current.has(e.pointerId) || !start.current) return;
        pts.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        const now = snap(), st = start.current;
        if (pts.current.size >= 2 && st.d > 0) {
          moved.current = true;
          const z = zoomAt(st.v, st.v.s * (now.d / st.d), st.mid.x, st.mid.y, max);
          setV(clampV({ ...z, x: z.x - (now.mid.x - st.mid.x) / z.s, y: z.y - (now.mid.y - st.mid.y) / z.s }, max));
        } else if (pts.current.size === 1 && st.v.s > 1.01) {
          const dx = now.mid.x - st.mid.x, dy = now.mid.y - st.mid.y;
          if (Math.abs(dx) + Math.abs(dy) > 0.01) moved.current = true;
          setV(clampV({ ...st.v, x: st.v.x - dx / st.v.s, y: st.v.y - dy / st.v.s }, max));
        }
      }}
      onPointerUp={(e) => {
        pts.current.delete(e.pointerId);
        start.current = pts.current.size ? { v, ...snap() } : null;
      }}
      onPointerCancel={(e) => { pts.current.delete(e.pointerId); start.current = null; }}
      onClickCapture={(e) => { if (moved.current) { e.preventDefault(); e.stopPropagation(); moved.current = false; } }}>
      <div className="size-full" style={!apply ? undefined : { transform: `scale(${v.s}) translate(${-v.x * 100}%, ${-v.y * 100}%)`, transformOrigin: "0 0", transition: start.current ? undefined : "transform 150ms ease-out" }}>
        {children}
      </div>
      <div className="absolute top-2 right-2 flex gap-1">
        {zoomed && <span className="rounded-full bg-background/85 px-2 py-1 text-xs font-semibold tabular-nums backdrop-blur">{v.s >= 10 ? Math.round(v.s) : v.s.toFixed(1)}×</span>}
        <button type="button" aria-label={zoomed ? "還原" : "放大"} onClick={(e) => { e.stopPropagation(); setV((o) => (o.s > 1.01 ? { s: 1, x: 0, y: 0 } : zoomAt(o, 2, 0.5, 0.5, max))); }}
          className="flex size-8 items-center justify-center rounded-full bg-background/85 text-foreground backdrop-blur hover:bg-background">
          {zoomed ? <ZoomOut className="size-4" /> : <ZoomIn className="size-4" />}
        </button>
      </div>
    </div>
  );
}
