import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { PanelHead } from "@/components/panel-head";
import { ChevronDown, AlertCircle, AppWindow, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Cat, Cctv, Dog, List, Check, Pause, Play, Radio, CheckCircle2, DoorOpen, FlipHorizontal2, Armchair, Copy, ImagePlus, LayoutGrid, RotateCw, Minus, MousePointer2, Maximize2, Pencil, Plus, Redo2, Square, Trash2, Undo2, Archive, BedDouble, Box, Columns, CookingPot, Droplets, Fan, LampCeiling, LampDesk, LampFloor, Lightbulb, Monitor, Package, RectangleHorizontal, Refrigerator, Sofa, SquareDashed, Table, Tablet, Tv, Utensils, WashingMachine, type LucideIcon, Users, Wifi, WifiOff, X } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/app-shell";
import { MapCanvas, ROOM_ACTIVE, ROOM_STRONG, type MapGhost, type MapLayer, type MapPerson, type MapSel, type MapTool } from "@/components/map-canvas";
import { COV_TEXT, bestApSpot, covColor, covQ, coverage, farApHints, fitModel, gapSpots, type ApSuggest } from "@/lib/coverage";
import { WeekHeat } from "@/components/week-heat";
import { needsConfirm } from "@/lib/batch";
import { Segmented } from "@/components/schedule-bits";
import { api } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useHub, useMedia } from "@/lib/hub";
import { useOutside } from "@/lib/logout";
import {
  AP_HEIGHTS, AP_Z, DEV_HEIGHTS, DEV_Z, autoAps, autoLayout, fpPayload, mapDevices, mapLinks, CEIL, DOOR_H, FWIN_H, OBJ_KINDS, TV_WALL, WIN_H, WIN_Z, type Floorplan, type FpAp, type FpObj, type MapSense, type MapReplay, type FpRoom,
  clearOfWalls,
} from "@/lib/map-model";
import { castActive, type Plug } from "@/lib/types";
import { cn } from "@/lib/utils";

const Map3D = lazy(() => import("@/components/map-3d"));

const qText = { good: "適合偵測走動", ok: "勉強可以偵測走動", poor: "不太適合偵測走動" };

function SideCard({ icon: I, title, children, onClose }: { icon: React.ElementType; title: string; children: ReactNode; onClose?: () => void }) {
  return (
    <Card className="gap-0 overflow-hidden py-0">
      <PanelHead icon={<I />} title={title} end={onClose && <Button variant="ghost" size="icon" className="size-8" onClick={onClose} aria-label="關閉"><X /></Button>} />
      <div className="space-y-3 px-4 py-4 sm:px-5">{children}</div>
    </Card>
  );
}

const Q = ({ children, sub }: { children: ReactNode; sub?: ReactNode }) => (
  <div className="text-sm font-medium">{children}{sub && <span className="ml-1.5 font-normal text-muted-foreground">{sub}</span>}</div>
);
const Note = ({ children, icon: I, tone }: { children: ReactNode; icon?: React.ElementType; tone?: "warn" | "ok" }) => (
  <p className={cn("flex gap-2 text-sm leading-relaxed text-muted-foreground", tone === "warn" && "text-orange-700 dark:text-orange-400")}>
    {I && <I className={cn("mt-0.5 size-4 shrink-0", tone === "ok" && "text-emerald-600")} />}
    <span>{children}</span>
  </p>
);

// 側欄裡次要的內容：預設收起來，點標題才展開（有事才講）
const Fold = ({ title, children }: { title: string; children: ReactNode }) => (
  <details className="group rounded-lg border">
    <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 text-sm font-medium select-none [&::-webkit-details-marker]:hidden">
      <span className="flex-1">{title}</span>
      <ChevronDown className="size-4 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden />
    </summary>
    <div className="space-y-3 border-t px-3 py-3">{children}</div>
  </details>
);

// 高度選單（公尺）；目前的值不在選項裡就多一個
// 高度：先挑常見的，挑「自己填」就出現公分欄位。same 有給的話多一個「跟本體一樣」（值是 null）
function HeightSelect({ value, opts, onChange, same, label = "高度" }: { value: number | null; opts: [number, string][]; onChange: (v: number | null) => void; same?: string; label?: string }) {
  const hit = value == null ? null : opts.find(([v]) => Math.abs(v - value) < 0.005);
  const [custom, setCustom] = useState(value != null && !hit);
  const cur = value == null ? "same" : custom || !hit ? "custom" : String(hit[0]);
  return (
    <div className="flex gap-2">
      <Select value={cur} onValueChange={(v) => {
        if (v === "custom") { setCustom(true); if (value == null) onChange(opts[0][0]); return; }
        setCustom(false);
        onChange(v === "same" ? null : Number(v));
      }}>
        <SelectTrigger className="min-w-0 flex-1 bg-background" aria-label={label}><SelectValue /></SelectTrigger>
        <SelectContent>
          {same && <SelectItem value="same">{same}</SelectItem>}
          {opts.map(([v, l]) => <SelectItem key={v} value={String(v)}>{l}（{v} 公尺）</SelectItem>)}
          <SelectItem value="custom">自己填</SelectItem>
        </SelectContent>
      </Select>
      {cur === "custom" && value != null && (
        <label className="flex shrink-0 items-center gap-1.5 text-sm text-muted-foreground">
          <CommitInput inputMode="numeric" className="h-9 w-20 text-foreground" aria-label={`${label}（公分）`} value={String(Math.round(value * 100))}
            onCommit={(v) => { const n = Number(v); if (Number.isFinite(n)) onChange(Math.max(0, Math.min(400, Math.round(n))) / 100); }} />
          公分
        </label>
      )}
    </div>
  );
}
function CommitInput({ value, onCommit, ...rest }: { value: string; onCommit: (v: string) => void } & Omit<React.ComponentProps<typeof Input>, "value" | "onChange">) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  return (
    <Input
      {...rest}
      value={v}
      onChange={(e) => setV(e.target.value)}
      onBlur={() => v !== value && onCommit(v)}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}

function Confirm({ trigger, title, text, ok, onOk, safe }: { trigger: ReactNode; title: string; text: string; ok: string; onOk: () => void; safe?: boolean }) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>{trigger}</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{text}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction variant={safe ? "default" : "destructive"} onClick={onOk}>{ok}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

// 「＋ 新增」的種類：分組、配圖示；沒列到的家具種類自動排進「其他」
const ADD_BASE: [string, string[]][] = [
  ["燈", ["lamp", "uplamp", "desklamp", "downlight", "striplight"]],
  ["電器", ["tv", "monitor", "display", "fan", "water", "fridge", "dishwasher", "oven"]],
  ["家具", ["sofa", "bed", "table", "desk", "chair", "cabinet"]],
];
const ADD_GROUPS: [string, string[]][] = [
  ...ADD_BASE.map(([g, ks]) => [g, ks.filter((k) => OBJ_KINDS[k])] as [string, string[]]),
  ["其他", [...Object.keys(OBJ_KINDS).filter((k) => !ADD_BASE.some(([, ks]) => ks.includes(k))), "room", "ap"]],
];
const ADD_ICON: Record<string, LucideIcon> = {
  lamp: LampFloor, uplamp: Lightbulb, desklamp: LampDesk, downlight: LampCeiling, striplight: RectangleHorizontal,
  tv: Tv, monitor: Monitor, display: Tablet, fan: Fan, water: Droplets, fridge: Refrigerator, dishwasher: WashingMachine, oven: CookingPot,
  sofa: Sofa, bed: BedDouble, table: Utensils, desk: Table, chair: Armchair, cabinet: Archive,
  pillar: Columns, box: Package, room: SquareDashed, ap: Wifi,
};
const addName = (k: string) => (k === "room" ? "區域" : k === "ap" ? "Wi-Fi 基地台" : OBJ_KINDS[k]?.name || k);

export function MapPage() {
  const away = useOutside();
  const { state, isOn, setPower } = useHub();
  const [confirmPw, setConfirmPw] = useState<Plug | null>(null);
  // 地圖縮小時圓點沒有名字：開關之後講動到哪一個，按錯可以馬上改回來
  const powerSay = async (p: Plug, on: boolean) => {
    if (await setPower(p, on)) toast(`${p.name}：${on ? "打開了" : "關掉了"}`, { action: { label: "復原", onClick: () => { setPower(p, !on); } }, duration: 6000 });
  };
  const narrow = !useMedia("(min-width: 1024px)");
  const [fp, setFpState] = useState<Floorplan | null>(null);
  const [failed, setFailed] = useState(false);
  const [sense, setSense] = useState<MapSense | null>(null);
  const [edit, setEdit] = useState(false);
  // 圖層：平常想看的是「家人在哪、哪裡有動靜」，所以預設是動靜；Wi-Fi 訊號是要查問題時才切過去。選過的記在這台裝置上
  const savedLayer = (): MapLayer | null => { try { const v = localStorage.getItem("map.layer"); return v === "signal" || v === "coverage" || v === "motion" || v === "activity" ? v : null; } catch { return null; } };
  const [layer, setLayerRaw] = useState<MapLayer>(() => savedLayer() || "motion");
  const setLayer = (v: MapLayer) => { setLayerRaw(v); try { localStorage.setItem("map.layer", v); } catch { /* 這次開著的期間有效 */ } };
  const [showLayers, setShowLayers] = useState(false); // 圖層選單平常收起來
  // Wi-Fi 感測關著、又沒選過圖層：動靜那一層是空的，改看訊號
  useEffect(() => { if (sense?.enabled === false && !savedLayer()) setLayerRaw("signal"); }, [sense?.enabled]);
  // 平面／立體：記在這台裝置上
  const [view3d, setView3d] = useState(() => { try { return localStorage.getItem("map.3d") === "1"; } catch { return false; } });
  const [layer3d, setLayer3d] = useState<"none" | "signal" | "coverage">("none"); // 立體地圖上疊什麼
  const pickView = (v: string) => { setView3d(v === "3d"); try { localStorage.setItem("map.3d", v === "3d" ? "1" : "0"); } catch { /* 記不住沒關係 */ } };
  const [actRange, setActRange] = useState<ActRange>("today");
  const [act, setAct] = useState<ActData | null>(null);
  useEffect(() => {
    if (layer !== "activity") return;
    api<ActData>("GET", `/api/activity?range=${actRange}`).then(setAct).catch(() => setAct(null));
  }, [layer, actRange]);
  const actMap = useMemo(() => activityMap(act), [act]);
  const [apSug, setApSug] = useState<ApSuggest[] | null>(null);
  const [showGaps, setShowGaps] = useState(false);
  const [sel, setSel] = useState<MapSel>(null);
  const [tool, setTool] = useState<MapTool>("select");
  const [adding, setAdding] = useState(false); // 「＋ 新增」的種類清單打開了沒
  const [placing, setPlacing] = useState<string | null>(null);
  const [growing, setGrowing] = useState(false); // 「加大範圍」那一排打開了沒 // 要放的種類（家具種類、room、ap），點地圖就放
  const [tip, setTip] = useState<string | null>(null);
  const [replay, setReplay] = useState<MapReplay | null>(null);
  const [frame, setFrame] = useState<number | null>(null); // null = 現在
  const [playing, setPlaying] = useState(false);
  const fpRef = useRef<Floorplan | null>(null);
  const saveT = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const fileRef = useRef<HTMLInputElement>(null);
  const sideRef = useRef<HTMLDivElement>(null);

  const setFp = useCallback((f: Floorplan) => {
    fpRef.current = f;
    setFpState(f);
  }, []);
  // 改了就存（停 0.4 秒再存，拖曳時不會一直送）
  const save = useCallback(() => {
    clearTimeout(saveT.current);
    saveT.current = setTimeout(() => {
      if (!fpRef.current) return;
      api("PUT", "/api/floorplan", fpPayload(fpRef.current)).catch((err) => toast.error("地圖沒有存到", { description: (err as Error).message }));
    }, 400);
  }, []);
  // 復原／重做：每次改動前把舊的地圖記下來；連續的改動（拖曳中每一步）間隔不到 0.7 秒算同一步
  const hist = useRef<{ undo: Floorplan[]; redo: Floorplan[]; t: number }>({ undo: [], redo: [], t: 0 });
  const [histN, setHistN] = useState({ u: 0, r: 0 });
  // 改地圖但先不存（拖曳中每一步）：一樣記進復原，放開時才存
  const track = useCallback((f: Floorplan) => {
    const h = hist.current, now = Date.now();
    if (fpRef.current && now - h.t > 700) {
      h.undo.push(fpRef.current);
      if (h.undo.length > 100) h.undo.shift();
    }
    h.t = now;
    h.redo = [];
    setHistN({ u: h.undo.length, r: 0 });
    setFp(f);
  }, [setFp]);
  const update = useCallback((f: Floorplan) => {
    track(f);
    save();
  }, [track, save]);
  const undo = useCallback((back = true) => {
    const h = hist.current, from = back ? h.undo : h.redo, to = back ? h.redo : h.undo;
    const f = from.pop();
    if (!f || !fpRef.current) return;
    to.push(fpRef.current);
    h.t = 0;
    setHistN({ u: h.undo.length, r: h.redo.length });
    setFp(f);
    save();
  }, [setFp, save]);
  // 刪掉東西後下面跳出「復原」
  const removed = useCallback((what: string) => toast(`已${what}`, { action: { label: "復原", onClick: () => undo() }, duration: 6000 }), [undo]);

  const devs = useMemo(() => mapDevices(state?.plugs || [], sense), [state?.plugs, sense]);
  // 連線、訊號模型、預估覆蓋（地圖或裝置變了才重算）
  const links = useMemo(() => (fp?.rooms ? mapLinks(fp, devs) : []), [fp, devs]);
  // 路由器找得到、但現在一台裝置都沒連的基地台（Wi-Fi 可能卡住了）：預估覆蓋先不算它
  const idleAps = useMemo(() => {
    const cl = (sense?.net?.clients || []).filter((c) => c.online);
    const nodes = new Set((sense?.net?.nodes || []).map((n) => n.mac));
    if (cl.length < 5 || !fp) return [];
    return fp.aps.filter((a) => a.node && nodes.has(a.node) && !cl.some((c) => c.node === a.node));
  }, [sense, fp]);
  const covFp = useMemo(() => (fp && idleAps.length ? { ...fp, aps: fp.aps.filter((a) => !idleAps.includes(a)) } : fp), [fp, idleAps]);
  const model = useMemo(() => (covFp?.rooms ? fitModel(covFp, links) : null), [covFp, links]);
  const covStep = fp ? fp.w / 50 : 20;
  const cover = useMemo(() => (covFp?.rooms && model && (view3d && !edit ? layer3d === "coverage" : layer === "coverage") ? coverage(covFp, model, covStep) : null), [covFp, model, layer, covStep, view3d, edit, layer3d]);
  useEffect(() => setApSug(null), [fp, model]);
  const devsRef = useRef(devs);
  devsRef.current = devs;

  // 讀地圖；第一次（還沒有區域）用家庭中控的區域排出草圖
  const roomsReady = !!state;
  useEffect(() => {
    if (!roomsReady) return;
    let alive = true;
    api<Floorplan>("GET", "/api/floorplan")
      .then((f) => {
        if (!alive) return;
        if (!f.rooms) {
          const laid = autoLayout(f, state!.rooms, devsRef.current, false);
          fpRef.current = laid;
          setFpState(laid);
          save();
        } else setFp(f);
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomsReady]);

  // 動靜和路由器資料：每 10 秒更新
  useEffect(() => {
    let alive = true;
    const load = () => api<MapSense>("GET", "/api/sensing?lite=1").then((d) => alive && setSense(d)).catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  // 動靜回放的資料：看動靜圖層時才讀，每 5 分鐘更新
  const wantReplay = layer === "motion" && !edit;
  useEffect(() => {
    if (!wantReplay) return;
    let alive = true;
    const load = () => api<MapReplay>("GET", "/api/sensing/replay?hours=24").then((d) => alive && setReplay(d)).catch(() => {});
    load();
    const t = setInterval(load, 300000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [wantReplay]);
  useEffect(() => {
    if (!wantReplay) {
      setFrame(null);
      setPlaying(false);
    }
  }, [wantReplay]);
  // 播放：每 0.3 秒往後一格（5 分鐘），播到最後回到「現在」
  useEffect(() => {
    if (!playing || !replay) return;
    const t = setInterval(() => {
      setFrame((f) => {
        const next = (f ?? -1) + 1;
        if (next >= replay.n) {
          setPlaying(false);
          return null;
        }
        return next;
      });
    }, 300);
    return () => clearInterval(t);
  }, [playing, replay]);

  // 路由器讀到的主路由器、節點自動擺上去
  useEffect(() => {
    const f = fpRef.current;
    if (!f) return;
    const next = autoAps(f, sense?.net?.nodes || [], devs);
    if (next) update(next);
  }, [sense, fp?.rooms, devs, update]);

  useEffect(() => () => clearTimeout(saveT.current), []);

  // 微調：拖曳會吸到別的轉角和 5 格的倍數，移不了很小的距離；按鈕和方向鍵一次移 1 格（不吸附）
  const nudge = useCallback((dx: number, dy: number) => {
    const f = fpRef.current;
    if (!f || !sel) return;
    const cx = (v: number) => Math.max(0, Math.min(f.w, v)), cy = (v: number) => Math.max(0, Math.min(f.h, v));
    if (sel.kind === "wall") update({ ...f, walls: (f.walls || []).map((x) => {
      if (x.id !== sel.id) return x;
      // 整道牆一起擋在邊上（兩端各自擋的話，牆會被壓短）
      const mx = Math.max(-Math.min(x.x1, x.x2), Math.min(f.w - Math.max(x.x1, x.x2), dx)), my = Math.max(-Math.min(x.y1, x.y2), Math.min(f.h - Math.max(x.y1, x.y2), dy));
      return { ...x, x1: x.x1 + mx, y1: x.y1 + my, x2: x.x2 + mx, y2: x.y2 + my };
    }) });
    else if (sel.kind === "obj") update({ ...f, objs: (f.objs || []).map((x) => (x.id === sel.id ? { ...x, ...clearOfWalls(f, x, cx(x.x + dx), cy(x.y + dy)) } : x)) });
  }, [sel, update]);
  const nudgePad = (unitCm: number) => (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs text-muted-foreground">微調位置（一次約 {fmt(unitCm, 1)} 公分；電腦可以按方向鍵，按住 Shift 一次 5 格）</span>
      <div className="grid w-[8.5rem] grid-cols-3 gap-1">
        <span />
        <Button variant="outline" size="icon" className="size-10" aria-label="往上移一格" onClick={() => nudge(0, -1)}><ArrowUp /></Button>
        <span />
        <Button variant="outline" size="icon" className="size-10" aria-label="往左移一格" onClick={() => nudge(-1, 0)}><ArrowLeft /></Button>
        <Button variant="outline" size="icon" className="size-10" aria-label="往下移一格" onClick={() => nudge(0, 1)}><ArrowDown /></Button>
        <Button variant="outline" size="icon" className="size-10" aria-label="往右移一格" onClick={() => nudge(1, 0)}><ArrowRight /></Button>
      </div>
    </div>
  );

  // 編輯時按 Delete 刪掉選取的牆或門；Esc 回到選取工具
  useEffect(() => {
    if (!edit) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input, textarea, select, [contenteditable]")) return;
      const f = fpRef.current;
      if (e.key === "Escape") { setTool("select"); setPlacing(null); setAdding(false); }
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "z" || e.key.toLowerCase() === "y")) {
        e.preventDefault();
        undo(e.key.toLowerCase() === "z" && !e.shiftKey);
        return;
      }
      const arrow = ({ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] } as Record<string, number[]>)[e.key];
      if (arrow && sel && (sel.kind === "wall" || sel.kind === "obj")) {
        e.preventDefault();
        const n = e.shiftKey ? 5 : 1;
        nudge(arrow[0] * n, arrow[1] * n);
        return;
      }
      if ((e.key === "Delete" || e.key === "Backspace") && f && sel?.kind === "obj") {
        e.preventDefault();
        update({ ...f, objs: (f.objs || []).filter((x) => x.id !== sel.id) });
        setSel(null);
        removed("拿掉");
        return;
      }
      if ((e.key === "Delete" || e.key === "Backspace") && f && sel && (sel.kind === "wall" || sel.kind === "door")) {
        e.preventDefault();
        update(sel.kind === "wall"
          ? { ...f, walls: (f.walls || []).filter((x) => x.id !== sel.id), doors: (f.doors || []).filter((x) => x.wall !== sel.id) }
          : { ...f, doors: (f.doors || []).filter((x) => x.id !== sel.id) });
        setSel(null);
        removed(sel.kind === "wall" ? "刪掉牆" : "刪掉");
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [edit, sel, update, nudge, undo, removed]);

  // 放新東西：在「＋ 新增」選了種類，再點地圖上的位置
  const place = (x: number, y: number) => {
    const f = fpRef.current;
    if (!f || !placing) return;
    const t = Date.now().toString(36), lim = (v: number, hi: number) => Math.max(0, Math.min(hi, v));
    if (placing === "room") {
      const id = `r${t}`, w = 240, h = 180;
      update({ ...f, rooms: [...(f.rooms || []), { id, name: "新區域", x: lim(x - w / 2, f.w - w), y: lim(y - h / 2, f.h - h), w, h }] });
      pick({ kind: "room", id });
    } else if (placing === "ap") {
      const id = `a${t}`;
      update({ ...f, aps: [...f.aps, { id, name: `Wi-Fi 基地台 ${f.aps.length + 1}` }], items: { ...f.items, [`ap:${id}`]: { x, y } } });
      pick({ kind: "ap", id });
    } else {
      const k = OBJ_KINDS[placing], id = `o${t}`;
      if (!k) return;
      const o = { id, kind: placing, name: "", x, y, w: k.w, d: k.d, h: k.h, rot: 0, z: k.z ?? 0 };
      const at = clearOfWalls(f, o, x, y); // 點在牆上的話推到牆面
      update({ ...f, objs: [...(f.objs || []), { ...o, x: Math.round(at.x * 10) / 10, y: Math.round(at.y * 10) / 10 }] });
      pick({ kind: "obj", id });
    }
    setPlacing(null);
    setTool("select");
  };
  // 加大畫布：往哪邊加 1 公尺；比例尺不變（公尺數跟著加），往左、往上加時已經畫好的東西一起挪，看起來位置不變
  const grow = (side: "l" | "r" | "t" | "b") => {
    const f = fpRef.current;
    if (!f) return;
    const m = f.meters || 12, add = Math.round(f.w / m);
    const dx = side === "l" ? add : 0, dy = side === "t" ? add : 0;
    const w = f.w + (side === "l" || side === "r" ? add : 0), h = f.h + (side === "t" || side === "b" ? add : 0);
    if (w > 4000 || h > 4000) return toast("已經是最大了");
    update({
      ...f, w, h, meters: Math.round((m * w) / f.w * 1000) / 1000,
      rooms: (f.rooms || []).map((r) => ({ ...r, x: r.x + dx, y: r.y + dy, pts: r.pts ? r.pts.map(([x, y]) => [x + dx, y + dy] as [number, number]) : r.pts })),
      walls: (f.walls || []).map((x) => ({ ...x, x1: x.x1 + dx, x2: x.x2 + dx, y1: x.y1 + dy, y2: x.y2 + dy })),
      objs: (f.objs || []).map((o) => ({ ...o, x: o.x + dx, y: o.y + dy })),
      items: Object.fromEntries(Object.entries(f.items).map(([k, it]) => [k, { ...it, x: it.x + dx, y: it.y + dy }])),
    });
  };
  const growRow = growing ? (
    <div className="flex flex-wrap items-center gap-1.5 rounded-lg border bg-muted/30 p-2 text-sm" role="group" aria-label="加大範圍">
      <span className="text-xs text-muted-foreground">畫布往外加 1 公尺：</span>
      {([["l", ArrowLeft, "左邊"], ["t", ArrowUp, "上面"], ["b", ArrowDown, "下面"], ["r", ArrowRight, "右邊"]] as const).map(([k, I, label]) => (
        <Button key={k} type="button" variant="outline" size="sm" className="h-9" onClick={() => grow(k)}><I />{label}</Button>
      ))}
      <span className="w-full text-xs text-muted-foreground">現在 {fmt(fp?.meters || 12, 1)} × {fmt(((fp?.meters || 12) * (fp?.h || 700)) / (fp?.w || 1000), 1)} 公尺，虛線框是邊界。按錯了按 ↶ 復原。</span>
    </div>
  ) : null;
  const addPanel = adding ? (
    <div className="flex flex-col gap-2.5 rounded-lg border bg-muted/30 p-2.5" role="group" aria-label="要新增什麼">
      {ADD_GROUPS.map(([g, ks]) => (
        <div key={g} className="flex flex-col gap-1">
          <span className="text-xs font-semibold tracking-wide text-muted-foreground">{g}</span>
          <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-6 xl:grid-cols-8">
            {ks.map((k) => {
              const I = ADD_ICON[k] || Box;
              return (
                <Button key={k} type="button" variant="outline" className="h-auto min-h-14 flex-col gap-1 whitespace-normal px-1 py-2 text-xs leading-tight"
                  onClick={() => { setPlacing(k); setTool("place"); setAdding(false); setSel(null); }}>
                  <I className="size-5" />{addName(k)}
                </Button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  ) : placing ? (
    <div className="flex items-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm text-primary-foreground" role="status">
      <span className="min-w-0 flex-1">點地圖上要放「{addName(placing)}」的位置（放大後可以拖動畫面）</span>
      <Button type="button" size="sm" variant="secondary" className="h-8" onClick={() => { setPlacing(null); setTool("select"); }}>取消</Button>
    </div>
  ) : null;

  const pick = (s: MapSel) => {
    setSel(s);
    if (s && narrow) requestAnimationFrame(() => sideRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  };

  const head = (
    <PageHeader
      title="家中地圖"
      sub={edit ? "拖曳區域和裝置到實際的位置；選了區域可以改形狀；也可以畫牆、放門窗" : "家人在哪、哪裡有動靜、各裝置的 Wi-Fi 訊號；點插座開關，長按看詳細"}
      actions={
        <>
        {!edit && !away && <Button asChild variant="ghost" className="h-10 lg:hidden"><a href="#net/devices" aria-label="網路"><List /><span>網路</span></a></Button>}
        <Button variant={edit ? "default" : "outline"} className="h-10" onClick={() => { setEdit((v) => !v); setSel(null); setTool("select"); setPlacing(null); setAdding(false); }}>
          {edit ? <><Check />完成</> : <><Pencil /><span className="max-sm:sr-only">編輯</span></>}
        </Button>
        </>
      }
    />
  );

  if (!fp || !fp.rooms)
    return (
      <>
        {head}
        <div className="mx-auto max-w-[112rem] px-4 py-4 sm:px-6 lg:px-8">
          {failed ? <p className="py-16 text-center text-muted-foreground">讀不到地圖，稍後再試。</p> : <Skeleton className="aspect-[10/7] w-full rounded-xl" />}
        </div>
      </>
    );

  const past = frame != null && replay ? frame : null;
  const motion: Record<string, number | null> = past != null
    ? Object.fromEntries(Object.entries(replay!.devices).map(([k, v]) => [k, v[past]]))
    : Object.fromEntries((sense?.devices || []).map((d) => [d.key, d.now]));
  const roomHeat: Record<string, number | null> = past != null
    ? Object.fromEntries(Object.entries(replay!.rooms).map(([k, v]) => [k, v[past]]))
    : Object.fromEntries(Object.entries(sense?.rooms || {}).map(([k, v]) => [k, v.score]));
  const roomCover = sense?.rooms || {};
  // 家人在哪個房間（在家、教過房間、地圖上有那個區域才標）
  const fpRooms = new Set(fp.rooms.map((r) => r.id));
  const people: MapPerson[] = (state?.people || []).flatMap((p) => {
    const w = p.home ? p.where : null;
    const room = w?.room || w?.top[0]?.room;
    if (!w || !room || !fpRooms.has(room)) return [];
    // 名字用家庭中控的區域名（地圖上的區域名可能是舊的，例如工作區寫成「臥室」）
    const roomName = (w.room ? w.name : w.top[0].name) || fp.rooms!.find((r) => r.id === room)?.name || "";
    return [{ id: p.id, name: p.name, room, roomName, sure: !!w.room, p: w.room ? w.p : w.top[0].p, motion: !!w.motion?.includes(room) }];
  });
  const nodes = sense?.net?.nodes || [];
  const ssids = [...new Set(devs.map((d) => d.ssid).filter(Boolean))] as string[];

  // 上傳平面圖：縮到最長邊 1600px；地圖的比例跟著平面圖
  const upload = async (file: File) => {
    try {
      const img = await new Promise<HTMLImageElement>((resolve, reject) => {
        const im = new Image();
        im.onload = () => resolve(im);
        im.onerror = reject;
        im.src = URL.createObjectURL(file);
      });
      const scale = Math.min(1, 1600 / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * scale);
      c.height = Math.round(img.height * scale);
      c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
      const data = c.toDataURL("image/jpeg", 0.85);
      const f = fpRef.current!;
      const nh = Math.round((1000 * c.height) / c.width);
      const sy = nh / f.h;
      const scaled: Floorplan = {
        ...f,
        w: 1000,
        h: nh,
        rooms: f.rooms!.map((r) => ({ ...r, y: r.y * sy, h: r.h * sy, pts: r.pts ? r.pts.map(([x, y]) => [x, y * sy] as [number, number]) : null })),
        items: Object.fromEntries(Object.entries(f.items).map(([key, it]) => [key, { ...it, y: it.y * sy }])),
      };
      clearTimeout(saveT.current);
      await api("PUT", "/api/floorplan", fpPayload(scaled));
      setFp(await api<Floorplan>("POST", "/api/floorplan/image", { data }));
      toast.success("已上傳平面圖");
    } catch (err) {
      toast.error("上傳沒有成功", { description: (err as Error)?.message || String(err) });
    }
  };

  // 選取的項目
  let picked: ReactNode = null;
  if (edit && !sel)
    picked = (
      <>
        <Note>{tool === "wall" ? "畫牆：在地圖上按住，拖到牆的另一端放開。會自動對齊別的牆和區域的轉角；按住 Shift 可以畫斜的。畫完按「選取」或 Esc。" : tool === "door" ? "放門：點一道牆，就在那裡開一扇門（預設 90 公分）。之後可以選它改寬度、換開門方向。" : tool === "window" ? "放窗：點一道牆，就在那裡開一扇窗（預設一般窗 120 公分）。之後可以選它改成落地窗、改寬度。" : "點區域、裝置、家具、牆、門或 Wi-Fi 基地台可以選取、拖曳移動；區域要先點一下選起來才拖得動。放大後，按住沒選的區域或空白處拖曳是移動整張圖（手機也可以兩指）。按錯了按上面的 ↶ 復原。按「＋ 新增」選種類，再點地圖上要放的位置。選了區域可以拖轉角、拖牆改形狀。上面的「畫牆」「放門」「放窗」可以加上實牆和門窗。"}</Note>
        <Q sub="用來算距離">地圖的實際寬度</Q>
        <div className="flex items-center gap-2">
          <CommitInput
            type="number" min={2} max={100} step={0.5} inputMode="decimal" aria-label="實際寬度" className="h-10 w-28"
            value={String(fp.meters || 12)}
            onCommit={(v) => { const n = Number(v); if (n >= 2 && n <= 100) update({ ...fp, meters: n }); else toast.error("請輸入 2～100 公尺"); }}
          />
          <span className="text-sm text-muted-foreground">公尺</span>
        </div>
        <Q sub="立體地圖的牆畫多高">天花板高度</Q>
        <div className="flex items-center gap-2">
          <CommitInput
            type="number" min={200} max={600} step={5} inputMode="numeric" aria-label="天花板高度" className="h-10 w-28"
            value={String(Math.round((fp.ceil || CEIL) * 100))}
            onCommit={(v) => { const n = Number(v); if (n >= 200 && n <= 600) update({ ...fp, ceil: n / 100 }); else toast.error("請輸入 200～600 公分"); }}
          />
          <span className="text-sm text-muted-foreground">公分</span>
        </div>
      </>
    );
  else if (sel?.kind === "room" && edit) {
    const r = fp.rooms.find((x) => x.id === sel.id);
    if (r)
      picked = (
        <>
          <Q>區域名稱</Q>
          <div className="flex gap-2">
            <CommitInput maxLength={20} aria-label="區域名稱" className="h-10" value={r.name}
              onCommit={(v) => update({ ...fp, rooms: fp.rooms!.map((x) => (x.id === r.id ? { ...x, name: v.trim().slice(0, 20) || x.name } : x)) })} />
            <Confirm
              trigger={<Button variant="outline" className="h-10 text-destructive hover:text-destructive"><Trash2 />移除</Button>}
              title="從地圖移除這個區域？" text="只影響地圖，家庭中控的區域設定不變。" ok="移除"
              onOk={() => { update({ ...fp, rooms: fp.rooms!.filter((x) => x.id !== r.id) }); setSel(null); removed("移除區域"); }}
            />
          </div>
          <Note>拖<b>圓點</b>（轉角）改大小、形狀；拖<b>牆中間的短條</b>把整道牆推進、拉出。<br />L 形：在要缺一塊的那個<b>圓點上按兩下</b>，角會切掉一塊，再拖新的圓點調整大小。<br />凹字形：在<b>短條上按兩下</b>，那道牆多兩個轉角，再把中間那段推進去或拉出來。<br />推平的轉角會自動消失。</Note>
          {r.pts && (
            <Button variant="outline" className="h-10 self-start" onClick={() => update({ ...fp, rooms: fp.rooms!.map((x) => (x.id === r.id ? { ...x, pts: null } : x)) })}>
              <Square />改回長方形
            </Button>
          )}
          <Note>區域名稱會自動找不被圓點、基地台蓋住的位置；想自己決定的話，直接<b>拖名稱</b>。</Note>
          {r.label && (
            <Button variant="outline" className="h-10 self-start" onClick={() => update({ ...fp, rooms: fp.rooms!.map((x) => (x.id === r.id ? { ...x, label: null } : x)) })}>
              名稱改回自動擺放
            </Button>
          )}
        </>
      );
  } else if (sel?.kind === "wall" && edit) {
    const w = (fp.walls || []).find((x) => x.id === sel.id);
    const mpu = (fp.meters || 12) / fp.w;
    if (w)
      picked = (
        <>
          <Q sub={`長 ${fmt(Math.hypot(w.x2 - w.x1, w.y2 - w.y1) * mpu, 1)} 公尺`}>牆</Q>
          {nudgePad(mpu * 100)}
          <Q sub="立體地圖用">牆高</Q>
          <Segmented label="牆高" value={w.h == null ? "full" : "part"}
            onChange={(v) => update({ ...fp, walls: (fp.walls || []).map((x) => (x.id === w.id ? { ...x, h: v === "full" ? null : 1.1 } : x)) })}
            options={[["full", "到天花板"], ["part", "半牆、女兒牆"]]} />
          {w.h != null && (
            <label className="flex max-w-32 flex-col gap-1 text-xs text-muted-foreground">高度（公分）
              <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round(w.h * 100))}
                onCommit={(v) => { const n = Number(v); if (Number.isFinite(n) && n > 0) update({ ...fp, walls: (fp.walls || []).map((x) => (x.id === w.id ? { ...x, h: Math.max(10, Math.min(600, n)) / 100 } : x)) }); }} />
            </label>
          )}
          <p className="text-xs text-muted-foreground">陽台外側那道牆通常只有 110 公分左右，選「半牆、女兒牆」再填高度。比 100 公分矮的牆，估 Wi-Fi 訊號時不算。</p>
          <label className="flex max-w-32 flex-col gap-1 text-xs text-muted-foreground">牆厚（公分）
            <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round((w.th ?? 0.1) * 100))}
              onCommit={(v) => { const n = Number(v); if (Number.isFinite(n) && n > 0) update({ ...fp, walls: (fp.walls || []).map((x) => (x.id === w.id ? { ...x, th: Math.max(3, Math.min(60, n)) / 100 } : x)) }); }} />
          </label>
          <p className="text-xs text-muted-foreground">輕隔間約 10、磚牆約 12～15、外牆和承重牆約 20～25。越厚的牆，預估覆蓋會算它擋掉越多訊號（厚一倍算兩道）。</p>
          {(() => {
            // 這道牆中間有別道牆接上來的地方：可以從那裡切開，各段才能設不同的高度（一整道外牆只有陽台那一段是矮的）
            const vx = w.x2 - w.x1, vy = w.y2 - w.y1, L2 = vx * vx + vy * vy || 1, L = Math.sqrt(L2);
            const cuts = [...new Set((fp.walls || []).filter((x) => x.id !== w.id).flatMap((x) => [[x.x1, x.y1], [x.x2, x.y2]]).map(([x, y]) => {
              const t = ((x - w.x1) * vx + (y - w.y1) * vy) / L2;
              return t > 0.02 && t < 0.98 && Math.hypot(w.x1 + vx * t - x, w.y1 + vy * t - y) <= 4 ? Math.round(t * 1000) / 1000 : null;
            }).filter((t): t is number => t != null))].sort((p, q) => p - q);
            if (!cuts.length) return null;
            return (
              <Button variant="outline" className="h-10 self-start" onClick={() => {
                const ts = [0, ...cuts, 1], base = Date.now().toString(36);
                const parts = ts.slice(0, -1).map((t0, n) => ({ ...w, id: n ? `w${base}${n}` : w.id, x1: Math.round(w.x1 + vx * t0), y1: Math.round(w.y1 + vy * t0), x2: Math.round(w.x1 + vx * ts[n + 1]), y2: Math.round(w.y1 + vy * ts[n + 1]), t0, t1: ts[n + 1] }));
                const doors = (fp.doors || []).map((d) => {
                  if (d.wall !== w.id) return d;
                  const p = parts.find((q) => d.t >= q.t0 && d.t <= q.t1) || parts[0];
                  return { ...d, wall: p.id, t: Math.max(0, Math.min(1, (d.t - p.t0) / (p.t1 - p.t0))) };
                });
                update({ ...fp, walls: (fp.walls || []).flatMap((x) => (x.id === w.id ? parts.map((q) => ({ id: q.id, x1: q.x1, y1: q.y1, x2: q.x2, y2: q.y2, h: q.h ?? null, th: q.th ?? null })) : [x])), doors });
                toast.success(`切成 ${parts.length} 段`, { description: `每段大約 ${fmt((L * mpu) / parts.length, 1)} 公尺上下，可以各自設高度` });
              }}><Minus />在別道牆接上來的地方切開（{cuts.length + 1} 段）</Button>
            );
          })()}
          <Note>拖牆移動、拖兩端的圓點改長度（會對齊別的牆和轉角，按住 Shift 可以斜的）。按 Delete 也能刪掉。</Note>
          <Button variant="outline" className="h-10 self-start text-destructive hover:text-destructive"
            onClick={() => { update({ ...fp, walls: (fp.walls || []).filter((x) => x.id !== w.id), doors: (fp.doors || []).filter((x) => x.wall !== w.id) }); setSel(null); removed("刪掉牆"); }}>
            <Trash2 />刪掉這道牆{(fp.doors || []).some((x) => x.wall === w.id) ? "（和上面的門窗）" : ""}
          </Button>
        </>
      );
  } else if (sel?.kind === "door" && edit) {
    const d = (fp.doors || []).find((x) => x.id === sel.id);
    const u = fp.w / (fp.meters || 12);
    const setDoor = (patch: Partial<NonNullable<typeof d>>) => update({ ...fp, doors: (fp.doors || []).map((x) => (x.id === sel.id ? { ...x, ...patch } : x)) });
    const isWin = !!d?.kind;
    const widths = isWin ? [0.6, 0.9, 1.2, 1.5, 1.8, 2.4, 3] : [0.7, 0.8, 0.9, 1.2, 1.6];
    if (d && isWin)
      picked = (
        <>
          <Q>哪一種窗</Q>
          <Segmented label="窗的種類" value={d.kind!} onChange={(v) => setDoor({ kind: v as "win" | "fwin", z: null, h: null })} options={[["win", "一般窗"], ["fwin", "落地窗"]]} />
          <Q>窗寬</Q>
          <Segmented label="窗寬" value={String(widths.reduce((a, b) => (Math.abs(b * u - d.w) < Math.abs(a * u - d.w) ? b : a)))}
            onChange={(v) => setDoor({ w: Math.round(Number(v) * u) })}
            options={widths.map((x) => [String(x), String(Math.round(x * 100))] as [string, string])} />
          <p className="text-xs text-muted-foreground">公分。</p>
          <Q>高度（公分）</Q>
          <div className="grid max-w-64 grid-cols-2 gap-2">
            {d.kind === "win" && (
              <label className="flex flex-col gap-1 text-xs text-muted-foreground">窗台離地
                <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round((d.z ?? WIN_Z) * 100))}
                  onCommit={(v) => { const n = Number(v); if (Number.isFinite(n)) setDoor({ z: Math.max(0, Math.min(250, n)) / 100 }); }} />
              </label>
            )}
            <label className="flex flex-col gap-1 text-xs text-muted-foreground">窗高
              <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round((d.h ?? (d.kind === "win" ? WIN_H : FWIN_H)) * 100))}
                onCommit={(v) => { const n = Number(v); if (Number.isFinite(n) && n > 0) setDoor({ h: Math.max(20, Math.min(300, n)) / 100 }); }} />
            </label>
          </div>
          <p className="text-xs text-muted-foreground">立體地圖會照這個高度畫：下面是窗台、中間是玻璃。氣窗可以填離地 180、窗高 40 這樣。</p>
          <Button variant="outline" className="h-10 w-fit text-destructive hover:text-destructive" onClick={() => { update({ ...fp, doors: (fp.doors || []).filter((x) => x.id !== d.id) }); setSel(null); removed(d.kind ? "刪掉窗" : "刪掉門"); }}><Trash2 />刪掉</Button>
          <Note>沿著牆拖曳可以移動窗的位置。一般窗畫成牆上的細框，落地窗多畫兩片拉門的樣子。</Note>
        </>
      );
    else if (d)
      picked = (
        <>
          <Q>門寬</Q>
          <Segmented label="門寬" value={String(widths.reduce((a, b) => (Math.abs(b * u - d.w) < Math.abs(a * u - d.w) ? b : a)))}
            onChange={(v) => setDoor({ w: Math.round(Number(v) * u) })}
            options={[["0.7", "70"], ["0.8", "80"], ["0.9", "90"], ["1.2", "120"], ["1.6", "160"]]} />
          <p className="text-xs text-muted-foreground">公分。廁所門大約 70～80、房門 90、大門或雙開 120 以上。</p>
          <label className="flex max-w-32 flex-col gap-1 text-xs text-muted-foreground">門高（公分）
            <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round((d.h ?? DOOR_H) * 100))}
              onCommit={(v) => { const n = Number(v); if (Number.isFinite(n) && n > 0) setDoor({ h: Math.max(50, Math.min(300, n)) / 100 }); }} />
          </label>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="h-10" onClick={() => setDoor({ flip: ((d.flip || 0) + 1) % 4 })}><FlipHorizontal2 />換開門方向</Button>
            <Button variant="outline" className="h-10 text-destructive hover:text-destructive" onClick={() => { update({ ...fp, doors: (fp.doors || []).filter((x) => x.id !== d.id) }); setSel(null); removed(d.kind ? "刪掉窗" : "刪掉門"); }}><Trash2 />刪掉</Button>
          </div>
          <Note>沿著牆拖曳可以移動門的位置。「換開門方向」每按一次換一種（往裡、往外、鉸鏈在左、在右）。</Note>
        </>
      );
  } else if (sel?.kind === "obj" && edit) {
    const o = (fp.objs || []).find((x) => x.id === sel.id);
    // 改大小、轉方向之後可能壓到牆：推回牆面
    const setObj = (patch: Partial<FpObj>) => update({ ...fp, objs: (fp.objs || []).map((x) => { if (x.id !== sel.id) return x; const n = { ...x, ...patch }; return { ...n, ...clearOfWalls(fp, n, n.x, n.y) }; }) });
    // 可以接的插座：擺在地圖上的排前面，離這個物件近的更前面
    const plugOpts = devs.flatMap((d) => d.plugs.map((p) => {
      const at = fp.items[`o:${p.id}`] || fp.items[d.key];
      return { id: p.id, label: d.plugs.length > 1 ? `${p.name}（${d.name || "排插"}的一孔）` : p.name, dist: at && o ? Math.hypot(at.x - o.x, at.y - o.y) : Infinity };
    })).sort((a, b) => a.dist - b.dist);
    const isLamp = !!o && ["lamp", "uplamp", "desklamp", "downlight", "striplight"].includes(o.kind);
    const cm = (v: string, lo: number, hi: number, old: number) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? Math.max(lo, Math.min(hi, n / 100)) : old; };
    if (o)
      picked = (
        <>
          {nudgePad(((fp.meters || 12) / fp.w) * 100)}
          <Q>這是什麼</Q>
          <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="種類">
            {Object.entries(OBJ_KINDS).map(([k, v]) => (
              <Button key={k} size="sm" variant={o.kind === k ? "default" : "outline"} className="h-10" role="radio" aria-checked={o.kind === k}
                onClick={() => setObj({ kind: k, w: v.w, d: v.d, h: v.h, z: v.z ?? 0 })}>{v.name}</Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">換種類會把大小改成那一種常見的尺寸。</p>
          <Q>名稱</Q>
          <CommitInput maxLength={20} aria-label="名稱" className="h-10" placeholder={OBJ_KINDS[o.kind]?.name || "物件"} value={o.name} onCommit={(v) => setObj({ name: v.trim().slice(0, 20) })} />
          <Q>大小（公分）</Q>
          <div className="grid grid-cols-3 gap-2">
            {([["w", "寬", 10, 1000], ["d", "深", 10, 1000], ["h", "高", 5, 400]] as const).map(([key, text, lo, hi]) => (
              <label key={key} className="flex flex-col gap-1 text-xs text-muted-foreground">{text}
                <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round(o[key] * 100))} onCommit={(v) => setObj({ [key]: cm(v, lo / 100, hi / 100, o[key]) })} />
              </label>
            ))}
          </div>
          {o.kind === "tv" && (
            <Segmented label="電視怎麼放" value={o.z ? "wall" : "stand"}
              onChange={(v) => setObj(v === "wall" ? { ...TV_WALL } : { w: OBJ_KINDS.tv.w, d: OBJ_KINDS.tv.d, h: OBJ_KINDS.tv.h, z: 0 })}
              options={[["stand", "放在電視櫃上"], ["wall", "釘在牆上"]]} />
          )}
          <label className="flex max-w-40 flex-col gap-1 text-xs text-muted-foreground">離地（公分）
            <CommitInput inputMode="numeric" className="h-10 text-foreground" value={String(Math.round((o.z || 0) * 100))}
              onCommit={(v) => { const n = Number(v); setObj({ z: Number.isFinite(n) ? Math.max(0, Math.min(300, n)) / 100 : o.z || 0 }); }} />
          </label>
          <p className="text-xs text-muted-foreground">放在地上的是 0。釘在牆上的電視、吊櫃填底部離地多高，立體地圖會照這個高度畫。</p>
          {(o.kind === "tv" || o.kind === "display") && (() => {
            const casts = state?.casts || [], c = casts.find((x) => x.id === o.cast);
            return (
              <>
                <Q sub="電視開沒開、在播什麼，照它回報的">連到哪台 Chromecast</Q>
                {casts.length ? (
                  <Select value={o.cast && c ? o.cast : "none"} onValueChange={(v) => setObj({ cast: v === "none" ? null : v })}>
                    <SelectTrigger className="w-full bg-background" aria-label="連到哪台 Chromecast"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="none">不連</SelectItem>
                      {casts.map((x) => <SelectItem key={x.id} value={x.id}>{x.name}{x.model ? `（${x.model}）` : ""}</SelectItem>)}
                    </SelectContent>
                  </Select>
                ) : <Note>家裡還沒找到 Chromecast（開機後最多 10 分鐘會找到）。</Note>}
                {c && (
                  <div className="rounded-lg bg-muted/60 px-3 py-2 text-sm">
                    {!c.online ? <span className="text-muted-foreground">連不上（電視拔電或不在網路上）</span>
                      : castActive(c) ? <><b className="block">{c.state === "PAUSED" ? "❚❚ " : c.state === "PLAYING" ? "▶ " : ""}{c.title || c.app}</b>
                        <span className="text-muted-foreground">{[c.app, c.sub, c.muted ? "靜音" : c.volume != null ? `音量 ${c.volume}%` : null].filter(Boolean).join("・")}</span></>
                      : <span className="text-muted-foreground">{c.standby ? "待機中，沒在播" : "開著，沒在播"}</span>}
                  </div>
                )}
              </>
            );
          })()}
          <Q sub="那個插座開著，這個物件在地圖上就會亮（電風扇會轉）；平常點物件就能開關">插在哪個插座</Q>
          <Select value={o.plug && plugOpts.some((x) => x.id === o.plug) ? o.plug : "none"} onValueChange={(v) => setObj({ plug: v === "none" ? null : v })}>
            <SelectTrigger className="w-full bg-background" aria-label="插在哪個插座"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="none">沒有接插座</SelectItem>
              {plugOpts.map((x) => <SelectItem key={x.id} value={x.id}>{x.label}</SelectItem>)}
            </SelectContent>
          </Select>
          {(isLamp || o.plug || ["tv", "monitor", "fan", "water", "fridge", "oven", "dishwasher", "washer"].includes(o.kind)) && (
            <div className="flex flex-wrap items-end gap-3">
              <label className="flex max-w-28 flex-col gap-1 text-xs text-muted-foreground">瓦數
                <CommitInput inputMode="decimal" className="h-10 text-foreground" placeholder="不知道" value={o.watts ? String(o.watts) : ""}
                  onCommit={(v) => { const n = Number(v); setObj({ watts: v.trim() && Number.isFinite(n) && n > 0 ? Math.min(5000, n) : null }); }} />
              </label>
              {isLamp && (
                <div className="flex flex-col gap-1 text-xs text-muted-foreground">色溫
                  <Segmented label="色溫" value={o.cct || "warm"} onChange={(v) => setObj({ cct: v })} options={[["warm", "黃光"], ["neutral", "自然光"], ["cool", "白光"]]} />
                </div>
              )}
              <p className="w-full text-xs text-muted-foreground">{isLamp ? "填燈泡上標的瓦數。立體圖「晚上」照多亮、什麼顏色照這裡算（估的，不是實際照度）；之後也拿來估用電。" : "填電器銘牌上的瓦數，之後拿來估用電。"}</p>
            </div>
          )}
          {o.plug && (
            <>
              <Q>插座開了，它會自己開嗎</Q>
              <Segmented label="插座開了會自己開嗎" value={o.manual ? "manual" : "auto"} onChange={(v) => setObj({ manual: v === "manual" })}
                options={[["auto", "會"], ["manual", "不會，要再按它的開關"]]} />
              {o.manual && <p className="text-xs text-muted-foreground">電子式開關（觸控、按鍵）的燈和電器選這個。地圖不會只因為插座有電就當它開著；插座會量用電的話，照實際用電判斷，不會量的就不顯示亮。</p>}
            </>
          )}
          <Q>方向</Q>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="h-10" onClick={() => setObj({ rot: (o.rot + 90) % 360 })}><RotateCw />轉 90 度</Button>
            <Button variant="outline" className="h-10" onClick={() => setObj({ rot: (o.rot + 15) % 360 })}>再轉 15 度</Button>
            {o.rot % 90 !== 0 && <Button variant="outline" className="h-10" onClick={() => setObj({ rot: Math.round(o.rot / 90) * 90 % 360 })}>擺正</Button>}
          </div>
          <p className="text-xs text-muted-foreground">畫粗的那一邊是正面（沙發坐的那一面、櫃子開門的那一面）。</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="h-10" onClick={() => {
              const id = `o${Date.now().toString(36)}`;
              update({ ...fp, objs: [...(fp.objs || []), { ...o, id, ...clearOfWalls(fp, o, Math.min(fp.w, o.x + 30), Math.min(fp.h, o.y + 30)) }] });
              setSel({ kind: "obj", id });
            }}><Copy />再放一個一樣的</Button>
            <Button variant="outline" className="h-10 text-destructive hover:text-destructive" onClick={() => { update({ ...fp, objs: (fp.objs || []).filter((x) => x.id !== o.id) }); setSel(null); removed("拿掉"); }}><Trash2 />拿掉</Button>
          </div>
          <Note>在地圖上直接拖可以移動。按 Delete 也能拿掉。</Note>
        </>
      );
  } else if (sel?.kind === "ap") {
    const a = fp.aps.find((x) => x.id === sel.id);
    const setAp = (patch: Partial<FpAp>) => update({ ...fp, aps: fp.aps.map((x) => (x.id === sel.id ? { ...x, ...patch } : x)) });
    if (a)
      picked = (
        <>
          {edit ? (
            <>
              <Q>Wi-Fi 基地台名稱</Q>
              <div className="flex gap-2">
                <CommitInput maxLength={30} aria-label="名稱" className="h-10" value={a.name} onCommit={(v) => setAp({ name: v.trim().slice(0, 30) || a.name })} />
                <Confirm
                  trigger={<Button variant="outline" className="h-10 text-destructive hover:text-destructive"><Trash2 />移除</Button>}
                  title="移除這個 Wi-Fi 基地台？" text="只從地圖移除。" ok="移除"
                  onOk={() => {
                    const items = { ...fp.items };
                    delete items[`ap:${a.id}`];
                    update({ ...fp, aps: fp.aps.filter((x) => x.id !== a.id), items });
                    setSel(null);
                  }}
                />
              </div>
            </>
          ) : (
            <div className="text-base font-semibold">{a.name}</div>
          )}
          {nodes.length ? (
            <>
              <Q sub="從路由器讀到的；連在這台的裝置會自動畫線">這是哪一台</Q>
              <Select
                value={a.node || "none"}
                onValueChange={(v) => {
                  const node = v === "none" ? null : v;
                  const n = nodes.find((x) => x.mac === node);
                  setAp({ node, ...(n && /^Wi-Fi 基地台 \d+$/.test(a.name) ? { name: n.model } : {}) });
                }}
              >
                <SelectTrigger className="w-full bg-background" aria-label="哪一台"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">還沒選</SelectItem>
                  {nodes.map((n) => <SelectItem key={n.mac} value={n.mac}>{n.model}（{n.main ? "主路由器" : "節點"}）</SelectItem>)}
                </SelectContent>
              </Select>
            </>
          ) : (
            <>
              <Q sub="連這個 Wi-Fi 的插座會畫一條線連到它">它發出的 Wi-Fi</Q>
              <Select value={a.ssid || "none"} onValueChange={(v) => setAp({ ssid: v === "none" ? null : v })}>
                <SelectTrigger className="w-full bg-background" aria-label="Wi-Fi 名稱"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">還沒選</SelectItem>
                  {ssids.map((x) => <SelectItem key={x} value={x}>{x}</SelectItem>)}
                </SelectContent>
              </Select>
            </>
          )}
          <Q sub="放高一點，訊號線才會穿過人的身體">放的高度</Q>
          <HeightSelect key={a.id} value={a.z ?? AP_Z} opts={AP_HEIGHTS} onChange={(z) => setAp({ z })} />
          <Note>{links.filter((l) => l.ap.id === a.id).length} 台裝置連到這裡</Note>
        </>
      );
  } else if (sel?.kind === "dev") {
    const d = devs.find((x) => x.key === sel.id);
    const l = links.find((x) => x.dev.key === sel.id);
    if (d && fp.items[d.key]) {
      const linkTxt = l ? (
        <>連到「{l.ap.name}」{l.guess ? "（同名的 Wi-Fi 有好幾台，先猜最近的）" : ""}，相距約 {fmt(l.L, 1)} 公尺，其中約 {fmt(l.band, 1)} 公尺經過人的腰到胸的高度{l.walls ? `，中間隔了 ${l.walls} 道牆（門窗的地方不算）` : (fp.walls || []).length ? "，中間沒有隔牆" : ""}：<b className="text-foreground">{qText[l.q]}</b>{l.walls >= 2 ? "（牆會吃掉訊號，人走過去的跳動比較小）" : ""}{l.rooms.length > 0 && <>。這條線有動靜時，人可能在{l.rooms.join("、")}</>}</>
      ) : d.node ? (
        `連在 ${nodes.find((n) => n.mac === d.node)?.model || ""}，在地圖上加一台 Wi-Fi 基地台、選這一台，就會畫出連線`
      ) : d.ssid ? (
        `連「${d.ssid}」，在地圖上加一台 Wi-Fi 基地台、選這個 Wi-Fi，就會畫出連線`
      ) : null;
      picked = (
        <>
          <div className="text-base font-semibold leading-snug">{d.full}</div>
          <Note>訊號 {d.rssi ?? "—"} dBm{linkTxt ? <>・{linkTxt}</> : null}</Note>
          <Q>{d.router ? "放在多高" : d.plugs.some((p) => fp.items[`o:${p.id}`]) ? "本體（收 Wi-Fi 的那一頭）在多高" : "插在多高"}</Q>
          <HeightSelect key={d.key} value={fp.items[d.key].z ?? DEV_Z} opts={DEV_HEIGHTS} onChange={(z) => update({ ...fp, items: { ...fp.items, [d.key]: { ...fp.items[d.key], z } } })} />
          {d.plugs.filter((p) => fp.items[`o:${p.id}`]).map((p) => {
            const k = `o:${p.id}`, z = fp.items[k].z;
            return (
              <div key={k}>
                <Q sub="這一孔用延長線拉到別的地方，高度可以跟本體不一樣">「{p.name}」這一孔在多高</Q>
                <HeightSelect value={z ?? null} opts={DEV_HEIGHTS} same="跟本體一樣" label={`${p.name}的高度`} onChange={(v) => update({ ...fp, items: { ...fp.items, [k]: { ...fp.items[k], z: v } } })} />
              </div>
            );
          })}
          {edit && (
            <Button variant="outline" size="sm" onClick={() => { const items = { ...fp.items }; delete items[d.key]; update({ ...fp, items }); setSel(null); removed("從地圖拿下來"); }}>
              從地圖拿下來
            </Button>
          )}
        </>
      );
    }
  }

  const tray = devs.filter((d) => !fp.items[d.key]);
  const weakDevs = devs.filter((d) => d.online && d.rssi != null && d.rssi < -70);
  // 家人的手機沒連線、而且那個人出門了：那是出門，不是離線
  const outMacs = new Set((state?.people || []).filter((x) => x.home === false).flatMap((x) => x.macs.map((m) => m.toLowerCase())));
  const isOut = (d: { key: string }) => outMacs.has(d.key.toLowerCase());
  const off = devs.filter((d) => !d.online && !isOut(d));
  const outDevs = devs.filter((d) => !d.online && isOut(d));
  const far = model && covFp ? farApHints(covFp, model, links) : [];
  const good = links.filter((l) => l.q === "good");
  const hot = links.filter((l) => (motion[l.dev.key] ?? 0) > 0.15).sort((a, b) => motion[b.dev.key]! - motion[a.dev.key]!);
  const gaps = model && covFp && layer === "motion" ? gapSpots(covFp, model, roomCover) : [];
  const apName = (id: string) => fp.aps.find((a) => a.id === id)?.name || "基地台";
  const ghosts: MapGhost[] = layer === "coverage"
    ? (apSug || []).filter((g) => g.then - g.now >= 3 && g.now < -60).map((g) => ({ id: `ap-${g.ap}`, kind: "ap", x: g.x, y: g.y, label: `${apName(g.ap)} 放這裡`, to: fp.items[`ap:${g.ap}`] }))
    : layer === "motion" && showGaps ? gaps.map((g) => ({ id: `gap-${g.room}`, kind: "plug", x: g.x, y: g.y, label: "插座放這裡", to: fp.items[`ap:${g.ap}`] })) : [];
  const roomCov = cover ? (fp.rooms || []).map((r) => {
    const v = cover.filter((c) => c.room === r.id).map((c) => c.v);
    return { r, min: v.length ? Math.min(...v) : null, avg: v.length ? v.reduce((a, b) => a + b, 0) / v.length : null };
  }).filter((x) => x.min != null).sort((a, b) => a.min! - b.min!) : [];
  // 立體地圖有自己的圖層選擇：旁邊的說明要跟著畫面上真的疊著的那一層
  const eff = view3d && !edit ? layer3d : layer;
  const wifiLayer = eff === "signal" || eff === "coverage";
  const dflt = eff === "coverage" ? "預估每個角落收到的 Wi-Fi：藍色強、淡藍好、黃色普通、橘色弱（用插座實際量到的訊號校正）" : eff === "signal" ? "外圈顏色是訊號強弱；滑過或長按插座看數字" : sense?.enabled === false ? "Wi-Fi 感測已暫停（設定 → Wi-Fi 感測）" : "橘色光圈越大，那附近越可能有人在走動・每 10 秒更新";

  return (
    <>
      {head}
      <div className="mx-auto grid max-w-[112rem] grid-cols-[minmax(0,1fr)] items-start gap-4 px-4 py-4 sm:px-6 lg:grid-cols-[minmax(0,1fr)_22rem] lg:px-8">
        <Card className="gap-3 px-3 py-3 sm:px-4 sm:py-4">
          {edit ? (
            <>
            <div className="flex flex-wrap gap-2">
              <div className="flex rounded-lg border bg-muted/50 p-0.5" role="group" aria-label="工具">
                {([["select", MousePointer2, "選取"], ["wall", Minus, "畫牆"], ["door", DoorOpen, "放門"], ["window", AppWindow, "放窗"]] as const).map(([t, I, label]) => (
                  <Button key={t} size="sm" variant={tool === t ? "default" : "ghost"} className="h-8" aria-pressed={tool === t} onClick={() => { setTool(t); setPlacing(null); setAdding(false); }}><I />{label}</Button>
                ))}
              </div>
              <div className="flex gap-1">
                <Button variant="outline" size="icon" className="size-8" aria-label="復原" title="復原（Ctrl+Z）" disabled={!histN.u} onClick={() => undo()}><Undo2 /></Button>
                <Button variant="outline" size="icon" className="size-8" aria-label="重做" title="重做（Ctrl+Shift+Z）" disabled={!histN.r} onClick={() => undo(false)}><Redo2 /></Button>
              </div>
              <Button variant={adding || tool === "place" ? "default" : "outline"} size="sm" aria-expanded={adding} onClick={() => { setAdding((v) => !v); setGrowing(false); setPlacing(null); setTool("select"); }}><Plus />新增</Button>
              {!fp.image && <Button variant={growing ? "default" : "outline"} size="sm" aria-expanded={growing} onClick={() => { setGrowing((v) => !v); setAdding(false); }}><Maximize2 />加大範圍</Button>}
              <Button variant="outline" size="sm" onClick={() => fileRef.current?.click()}><ImagePlus />{fp.image ? "換" : "上傳"}平面圖</Button>
              {fp.image && (
                <Confirm
                  trigger={<Button variant="outline" size="sm">移除平面圖</Button>}
                  title="移除平面圖？" text="只移除底圖，區域和裝置的位置會保留。" ok="移除"
                  onOk={async () => {
                    try {
                      setFp(await api<Floorplan>("DELETE", "/api/floorplan/image"));
                    } catch (e) {
                      toast.error("沒有成功", { description: (e as Error).message });
                    }
                  }}
                />
              )}
              <Confirm
                safe
                trigger={<Button variant="outline" size="sm"><LayoutGrid />重新自動排版</Button>}
                title="重新自動排版？" text="區域會依家庭中控的區域重新排列，裝置放回各自的區域；Wi-Fi 基地台的位置保留。" ok="重新排版"
                onOk={() => { update(autoLayout(fp, state?.rooms || [], devs, true)); setSel(null); }}
              />
              <input ref={fileRef} type="file" accept="image/*" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }} />
            </div>
            {addPanel}
            {growRow}
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Segmented label="平面或立體" value={view3d ? "3d" : "2d"} onChange={pickView} options={[["2d", "平面"], ["3d", "立體"]]} />
              <Button type="button" variant="outline" size="sm" className="h-9" aria-expanded={showLayers} onClick={() => setShowLayers((v) => !v)}>
                圖層：{view3d ? ({ none: "不疊", signal: "訊號強度", coverage: "預估覆蓋" } as const)[layer3d] : ({ signal: "訊號強度", coverage: "預估覆蓋", motion: "動靜", activity: "活動" } as Record<string, string>)[layer]}
                <ChevronDown className={cn("transition-transform", showLayers && "rotate-180")} />
              </Button>
              {showLayers && view3d && <div className="max-w-full overflow-x-auto"><Segmented label="立體地圖上疊什麼" value={layer3d} onChange={setLayer3d} options={[["none", "不疊"], ["signal", "訊號強度"], ["coverage", "預估覆蓋"]]} /></div>}
              <div className={cn("max-w-full overflow-x-auto", (view3d || !showLayers) && "hidden")}><Segmented label="圖層" value={layer} onChange={setLayer} options={[["signal", "訊號強度"], ["coverage", "預估覆蓋"], ["motion", "動靜"], ["activity", "活動"]]} /></div>
              <div className={cn("ml-auto flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground", view3d && "hidden")} aria-hidden>
                {eff === "activity" ? (
                  <span className="inline-flex items-center gap-1">少{[0.15, 0.35, 0.6, 0.9].map((a) => <i key={a} className="size-3 rounded-sm bg-primary" style={{ opacity: a }} />)}常有人</span>
                ) : layer === "coverage" ? (
                  <span className="inline-flex items-center gap-1.5">
                    很強<b className="h-3 w-24 rounded-sm" style={{ background: `linear-gradient(90deg, ${[-45, -56, -63, -68, -76].map((v) => covColor(v)).join(",")})` }} />弱
                  </span>
                ) : layer === "signal" ? (
                  <span className="inline-flex items-center gap-1.5">
                    <b className="size-3 rounded-full border-[2.5px] border-primary" />強
                    <b className="size-3 rounded-full border-[2.5px]" style={{ borderColor: "color-mix(in srgb, var(--primary) 45%, var(--card))" }} />普通
                    <b className="size-3 rounded-full border-[2.5px] border-orange-500" />弱
                  </span>
                ) : (
                  <>
                    <span className="inline-flex items-center gap-1">安靜{[0.15, 0.4, 0.7, 1].map((a) => <i key={a} className="size-3 rounded-full bg-orange-500" style={{ opacity: a }} />)}擾動大</span>
                    {links.length > 0 && (
                      <span className="inline-flex items-center gap-1.5">
                        <svg width="22" height="6"><line x1="1" y1="3" x2="21" y2="3" stroke="var(--muted-foreground)" strokeWidth="2.5" strokeLinecap="round" /></svg>適合偵測的線
                        <svg width="22" height="6"><line x1="1" y1="3" x2="21" y2="3" stroke="var(--muted-foreground)" strokeWidth="2.5" strokeDasharray="2 5" strokeLinecap="round" opacity=".5" /></svg>不太適合
                      </span>
                    )}
                  </>
                )}
              </div>
            </div>
          )}
          <div className="min-h-6 text-sm tabular-nums text-muted-foreground" aria-live="polite">
            <span className={cn(tip && "font-medium text-foreground")}>{tip || dflt}</span>
          </div>
          {/* 地圖一律縮到放得下（不用左右滑）；要看細節就放大 */}
          {view3d && !edit ? (
            <Suspense fallback={<p className="py-16 text-center text-sm text-muted-foreground">載入立體地圖…</p>}>
              <Map3D sun={state?.sun} casts={state?.casts} fp={fp} devs={devs} people={past != null ? [] : people} isOn={isOn} overlay={layer3d} links={links} cover={cover ? { cells: cover, step: covStep } : null} />
            </Suspense>
          ) : (
          <div>
            <MapCanvas casts={state?.casts}
              fp={fp} devs={devs} links={links} layer={layer} edit={edit} sel={sel} motion={motion} roomHeat={roomHeat} activity={actMap} cover={cover ? { cells: cover, step: covStep } : null} ghosts={ghosts} people={past != null ? [] : people} tool={tool}
              onChange={track} onDragEnd={save} onPick={pick} onTip={setTip} onPlace={place}
              powerOf={(p) => isOn(p)}
              onPower={(p) => {
                if (p.protect === "lock") return toast(`「${p.name}」已鎖定`, { description: "要先在裝置詳細解鎖" });
                if (needsConfirm(p, isOn(p))) return setConfirmPw(p);
                powerSay(p, !isOn(p));
              }}
            />
          </div>
          )}
          {wantReplay && replay && replay.n > 0 && (
            <ReplayBar replay={replay} frame={frame} playing={playing}
              onFrame={(f) => { setPlaying(false); setFrame(f); }}
              onPlay={() => { if (playing) setPlaying(false); else { if (frame == null) setFrame(Math.max(0, replay.n - 72)); setPlaying(true); } }} />
          )}
        </Card>

        <div ref={sideRef} className="min-w-0 space-y-4">
          {edit ? (
            <SideCard icon={MousePointer2} title="選取的項目">
              {picked || <Note>點區域、裝置或 Wi-Fi 基地台可以選取。</Note>}
              {tray.length > 0 && (
                <div className="space-y-2 border-t pt-3">
                  <Q>還沒擺上去的裝置</Q>
                  <div className="flex flex-wrap gap-2">
                    {tray.map((d) => (
                      <Button key={d.key} variant="outline" size="sm" className="rounded-full" onClick={() => update({ ...fp, items: { ...fp.items, [d.key]: { x: fp.w / 2 + (Math.random() - 0.5) * 80, y: fp.h / 2 + (Math.random() - 0.5) * 80 } } })}>
                        <Plus />{d.name}
                      </Button>
                    ))}
                  </div>
                </div>
              )}
            </SideCard>
          ) : (
            <>
              {picked && (sel?.kind === "dev" || sel?.kind === "ap") && (
                <SideCard icon={sel.kind === "ap" ? Radio : Monitor} title={sel.kind === "ap" ? "Wi-Fi 基地台" : "裝置"} onClose={() => setSel(null)}>{picked}</SideCard>
              )}
              {people.length > 0 && (
                <SideCard icon={Users} title="誰在哪裡">
                  {people.map((p) => (
                    <Note key={p.id}>
                      <b className="text-foreground">{p.name}</b>：{p.sure ? "大概在" : "可能在"}{p.roomName}（{Math.round(p.p * 100)}%{p.sure ? " 把握" : "，不確定"}）
                    </Note>
                  ))}
                  <Note>用手機的 Wi-Fi 訊號猜的（實驗）；房間在「管理 → 網路 → 誰在家 → 點人 → 在哪個房間」教。</Note>
                </SideCard>
              )}
              <SideCard icon={Wifi} title="訊號狀況">
                {/* Wi-Fi 的提醒只在看 Wi-Fi 的圖層出現；看動靜、活動時不拿 dBm 來吵 */}
                {wifiLayer && idleAps.map((a) => (
                  <Note key={a.id} icon={AlertCircle} tone="warn">
                    <b className="text-foreground">{a.name} 現在沒有任何裝置連著</b>（網路上還找得到它）。它的 Wi-Fi 可能卡住了，附近的裝置都跑去連比較遠的基地台、訊號變差。重開 {a.name} 試試。預估覆蓋先不算它。
                  </Note>
                ))}
                {!wifiLayer ? null : weakDevs.length ? (
                  weakDevs.map((d) => <Note key={d.key} icon={AlertCircle} tone="warn"><b>{d.full}</b>：Wi-Fi 訊號偏弱（{d.rssi} dBm），容易斷線。可以考慮把 Wi-Fi 基地台移近一點。</Note>)
                ) : (
                  <Note icon={CheckCircle2} tone="ok">所有裝置的 Wi-Fi 訊號都夠強。</Note>
                )}
                {wifiLayer && far.map((f) => (
                  <Note key={f.key} icon={AlertCircle} tone="warn">
                    <b className="text-foreground">{f.name} 連到比較遠的 {apName(f.ap)}</b>（{f.rssi} dBm）。旁邊的 {apName(f.alt)} 預估可以到 {f.est} 左右，讓它重新連一次通常就會換過去：插座拔掉再插回去，其他裝置把 Wi-Fi 關掉再打開。
                  </Note>
                ))}
                {off.length > 0 && <Note icon={WifiOff} tone="warn">{off.length} 台離線：{off.map((d) => d.name).join("、")}</Note>}
                {outDevs.length > 0 && <p className="text-sm text-muted-foreground">跟著人出門了：{outDevs.map((d) => d.name).join("、")}</p>}
                {eff === "coverage" && model && (
                  <CoveragePanel model={model} rooms={roomCov} aps={fp.aps.filter((a) => fp.items[`ap:${a.id}`])} sug={apSug}
                    onFind={() => setApSug(covFp!.aps.filter((a) => fp.items[`ap:${a.id}`]).map((a) => bestApSpot(covFp!, model, a.id)).filter((x): x is ApSuggest => !!x))} />
                )}
                {eff === "activity" && <ActivityPanel range={actRange} setRange={setActRange} data={act} rooms={fp.rooms} />}
                {eff === "motion" && gaps.length > 0 && (
                  <div className="space-y-1.5">
                    <Note icon={AlertCircle} tone="warn">
                      <b className="text-foreground">偵測死角</b>：{gaps.map((g) => g.roomName).join("、")} 幾乎沒有訊號線經過，在那裡走動抓不到。
                      在每間{showGaps ? "地圖上的綠色 + 號" : "建議的位置"}插一個 Kasa 插座（連到虛線那台基地台），就能偵測那一間。
                    </Note>
                    <Button type="button" variant="outline" className="h-9" onClick={() => setShowGaps((v) => !v)}><Plus />{showGaps ? "收起建議位置" : "在地圖上標出建議位置"}</Button>
                  </div>
                )}
                {eff === "motion" && (
                  <RoomMotionList rooms={fp.rooms} heat={roomHeat} covered={past != null ? replay!.rooms : roomCover} past={past != null} cams={past != null ? {} : roomCover} />
                )}
                {eff === "motion" && hot.length > 0 && (
                  <Note tone="warn"><b className="text-foreground">現在有動靜</b>：{hot.map((l) => `${l.dev.name}${l.rooms.length ? `（${l.rooms.join("、")}）` : ""}`).join("；")}</Note>
                )}
                {eff === "motion" && (
                  <Fold title={past == null ? "這週的走動、有人就開燈、訊號線說明" : "訊號線說明"}>
                    {past == null && <WeekHeat rooms={fp.rooms} />}
                    {past == null && <Note><b className="text-foreground">有人就開燈</b>：規則在 <a href="#schedule/motion" className="font-medium text-primary hover:underline">自動化 → 有人就開燈</a> 改。</Note>}
                    {links.length ? (
                      <Note><b className="text-foreground">{good.length} 條線適合偵測走動</b>{good.length ? `：${good.map((l) => l.dev.name).join("、")}` : ""}。實線穿過人的腰到胸的高度，有人走過去訊號會明顯跳動；虛線大多貼著地面、太短，或隔了兩道以上的牆{(fp.walls || []).length ? "" : "（畫上實牆會算得更準）"}。</Note>
                    ) : (
                      <Note>在「編輯」裡加上 Wi-Fi 基地台、選它是哪一台和放的高度，就會畫出每台裝置到基地台的訊號線，看得出哪幾條適合偵測走動。電視、電腦也能當感測器：到「管理 → 網路」點它、打開「放到訊號地圖」。</Note>
                    )}
                  </Fold>
                )}
                {eff !== "motion" && !fp.aps.length && <Note>按右上角「編輯」可以把你的 Wi-Fi 基地台也擺上去，比較容易看出哪裡離基地台太遠。</Note>}
                <Fold title="怎麼操作這張地圖">
                  <Note>點一下插座就開關（實心是開著）；長按（電腦按右鍵）看詳細、設定放的高度。圓點外圈的顏色是 Wi-Fi 訊號：藍色強、淡藍普通、橘色弱（低於 -70，容易斷線），訊號弱的會直接標出數字。多孔插座每一孔各有一個點，編輯時可以拖到電器的位置；地圖可以兩指放大、拖曳，或按右下角的 ＋／－。</Note>
                </Fold>
              </SideCard>
            </>
          )}
        </div>
      </div>
      <AlertDialog open={!!confirmPw} onOpenChange={(v) => !v && setConfirmPw(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{confirmPw && (isOn(confirmPw) ? `關閉「${confirmPw.name}」？` : `打開「${confirmPw.name}」？`)}</AlertDialogTitle>
            <AlertDialogDescription className="leading-relaxed">這個裝置設定了開關前確認，避免誤按。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction onClick={() => confirmPw && powerSay(confirmPw, !isOn(confirmPw))}>{confirmPw && (isOn(confirmPw) ? "關閉" : "打開")}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

// 各房間的動靜：有人走動／有動靜／安靜／沒有線經過
function RoomMotionList({ rooms, heat, covered, past, cams }: { rooms: FpRoom[]; heat: Record<string, number | null>; covered: Record<string, unknown>; past: boolean; cams: NonNullable<MapSense["rooms"]> }) {
  const rows = rooms.map((r) => ({ r, h: heat[r.id], has: r.id in covered })).sort((a, b) => (b.h ?? -1) - (a.h ?? -1));
  const none = rows.filter((x) => !x.has);
  return (
    <div className="space-y-1.5">
      <Q>{past ? "那時候各房間" : "現在各房間"}</Q>
      <ul className="divide-y rounded-lg border text-sm">
        {rows.filter((x) => x.has).map(({ r, h }) => (
          <li key={r.id} className="flex items-center gap-2 px-3 py-1.5">
            <span className="flex flex-1 items-center gap-1.5">{r.name}{cams[r.id]?.camera && <Cctv className="size-3.5 text-muted-foreground" aria-label={`攝影機：${cams[r.id].camera!.join("、")}`} />}</span>
            {cams[r.id]?.pets?.map((x) => (x === "cat" ? <Cat key={x} className="size-4 text-muted-foreground" aria-label="看到貓" /> : <Dog key={x} className="size-4 text-muted-foreground" aria-label="看到狗" />))}
            {cams[r.id]?.person ? <b className="text-orange-600 dark:text-orange-400">攝影機看到人</b>
              : h == null ? <span className="text-xs text-muted-foreground">沒有讀數</span>
              : h >= ROOM_STRONG ? <b className="text-orange-600 dark:text-orange-400">有人走動</b>
              : h >= ROOM_ACTIVE ? <span className="text-orange-600 dark:text-orange-400">有動靜</span>
              : <span className="text-muted-foreground">安靜</span>}
            <span className="w-8 text-right text-xs tabular-nums text-muted-foreground">{h == null ? "" : fmt(h, 1)}</span>
          </li>
        ))}
      </ul>
      {none.length > 0 && <p className="text-xs text-muted-foreground">{none.map((x) => x.r.name).join("、")}：沒有訊號線經過，偵測不到（不代表沒人）。</p>}
    </div>
  );
}

// 動靜回放：最近 24 小時，每 5 分鐘一格；上面的小長條是那時候最熱的房間有多熱
function ReplayBar({ replay, frame, playing, onFrame, onPlay }: { replay: MapReplay; frame: number | null; playing: boolean; onFrame: (f: number | null) => void; onPlay: () => void }) {
  const peaks = useMemo(() => Array.from({ length: replay.n }, (_, i) => Math.max(0, ...Object.values(replay.rooms).map((v) => v[i] ?? 0))), [replay]);
  const at = frame == null ? null : new Date((replay.start + frame * replay.bucket) * 1000);
  const label = at == null ? "現在" : `${at.toDateString() === new Date().toDateString() ? "今天" : "昨天"} ${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
  const val = frame ?? replay.n;
  return (
    <div className="flex items-center gap-3 rounded-lg border px-3 py-2">
      <Button type="button" size="icon" variant="outline" className="size-9 shrink-0" aria-label={playing ? "暫停" : "播放最近 6 小時"} onClick={onPlay}>{playing ? <Pause /> : <Play />}</Button>
      <div className="min-w-0 flex-1">
        <div className="flex h-5 items-end gap-px" aria-hidden>
          {peaks.map((p, i) => (
            <i key={i} className={cn("flex-1 rounded-t-sm", i === frame ? "bg-primary" : "bg-orange-500")} style={{ height: `${Math.max(8, Math.min(100, p * 60))}%`, opacity: i === frame ? 1 : p >= ROOM_ACTIVE ? 0.85 : 0.2 }} />
          ))}
        </div>
        <input type="range" min={0} max={replay.n} value={val} aria-label="回放時間" className="w-full accent-primary"
          onChange={(e) => { const v = Number(e.target.value); onFrame(v >= replay.n ? null : v); }} />
      </div>
      <button type="button" className={cn("w-20 shrink-0 text-right text-sm tabular-nums", frame == null ? "font-medium text-foreground" : "text-primary underline-offset-2 hover:underline")}
        onClick={() => onFrame(null)} title="回到現在">
        {frame == null ? <span className="inline-flex items-center gap-1"><Radio className="size-3.5 text-emerald-500" />現在</span> : label}
      </button>
    </div>
  );
}

// 預估覆蓋：模型怎麼來的、每間最弱的地方、基地台建議位置
function CoveragePanel({ model, rooms, aps, sug, onFind }: {
  model: NonNullable<ReturnType<typeof fitModel>>; rooms: { r: FpRoom; min: number | null; avg: number | null }[]; aps: { id: string; name: string }[]; sug: ApSuggest[] | null; onFind: () => void;
}) {
  const name = (id: string) => aps.find((a) => a.id === id)?.name || "基地台";
  return (
    <div className="space-y-3">
      <Note>
        {model.fitted
          ? <>用 {model.samples} 台裝置實際量到的訊號校正：每道牆大約吃掉 {model.wall} dB，預估和實際平均差 {fmt(model.rmse!, 1)} dB。</>
          : <>連著基地台、有訊號讀數的裝置不到 3 台，先用一般的數值估（每道牆 5 dB），可能不準。</>}
        {" "}沒有算高度和家具，當作大概的參考。
      </Note>
      <div className="space-y-1.5">
        <Q>各房間最弱的地方</Q>
        <ul className="divide-y rounded-lg border text-sm">
          {rooms.map(({ r, min }) => (
            <li key={r.id} className="flex items-center gap-2 px-3 py-1.5">
              <span className="flex-1">{r.name}</span>
              <span className={cn(covQ(min!) >= 3 ? "font-medium text-orange-600 dark:text-orange-400" : covQ(min!) === 2 ? "text-amber-600 dark:text-amber-400" : "text-muted-foreground")}>{COV_TEXT[covQ(min!)]}</span>
              <span className="w-12 text-right text-xs tabular-nums text-muted-foreground">{Math.round(min!)}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="space-y-2">
        <Q sub="試遍家裡每個位置，看哪裡能讓最弱的地方變最強">基地台放哪最好</Q>
        {sug == null ? (
          <Button type="button" variant="outline" className="h-9" onClick={onFind}><Wifi />幫我找</Button>
        ) : sug.length && sug.every((g) => g.now >= -60) ? (
          <Note icon={CheckCircle2} tone="ok">家裡最弱的地方也有 {Math.round(Math.min(...sug.map((g) => g.now)))} dBm 左右，訊號已經夠強，基地台不需要移。</Note>
        ) : sug.map((g) => g.then - g.now >= 3 ? (
          <Note key={g.ap} icon={Wifi}>
            <b className="text-foreground">{name(g.ap)}</b> 移到{g.room}（地圖上的虛線位置，大約 {fmt(g.moveM, 1)} 公尺外），家裡最弱的 10% 地方從 {Math.round(g.now)} 改善到 {Math.round(g.then)} dBm。
          </Note>
        ) : (
          <Note key={g.ap} icon={CheckCircle2} tone="ok"><b className="text-foreground">{name(g.ap)}</b> 現在的位置已經差不多是最好的（再怎麼移，改善不到 3 dB）。</Note>
        ))}
        {sug != null && <p className="text-xs text-muted-foreground">一次只移一台、另一台不動的估計。真的搬了之後，地圖上的基地台也要拖到新位置，預估才會跟著更新。</p>}
      </div>
    </div>
  );
}


// ---- 活動圖層：攝影機看到人的時間（有攝影機的區域才有） ----
type ActRange = "today" | "week" | "compare";
interface ActData { range: string; cams: Record<string, { name: string; room: string | null; hours: number[]; seconds: number }>; rooms: Record<string, { seconds: number; last: number }> }
const hrs = (sec: number) => (sec >= 3600 ? `${(sec / 3600).toFixed(1)} 小時` : `${Math.round(sec / 60)} 分鐘`);

function activityMap(d: ActData | null): Record<string, { v: number; label: string; tone?: "up" | "down" }> {
  if (!d) return {};
  const max = Math.max(1, ...Object.values(d.rooms).map((r) => r.seconds));
  return Object.fromEntries(Object.entries(d.rooms).map(([id, r]) => {
    if (d.range === "compare") {
      const ch = r.last ? Math.round(((r.seconds - r.last) / r.last) * 100) : null;
      return [id, { v: r.seconds / max, label: ch == null ? `這週 ${hrs(r.seconds)}` : `${ch >= 0 ? "+" : ""}${ch}%（比上週）`, tone: ch != null && Math.abs(ch) >= 30 ? "up" : undefined }];
    }
    return [id, { v: r.seconds / max, label: hrs(r.seconds) }];
  }));
}

function ActivityPanel({ range, setRange, data, rooms }: { range: ActRange; setRange: (r: ActRange) => void; data: ActData | null; rooms: { id: string; name: string }[] }) {
  const cams = Object.values(data?.cams || {}).filter((c) => c.seconds > 0);
  const roomName = (id: string | null) => rooms.find((r) => r.id === id)?.name;
  return (
    <div className="space-y-3">
      <div className="w-72 max-w-full"><Segmented label="時間" value={range} onChange={(v) => setRange(v as ActRange)} options={[["today", "今天"], ["week", "這週"], ["compare", "跟上週比"]]} /></div>
      {cams.length ? cams.map((c) => {
        const mx = Math.max(1, ...c.hours);
        return (
          <div key={c.name} className="space-y-1">
            <div className="text-sm"><b>{c.name}</b>{roomName(c.room) && <span className="text-muted-foreground">（{roomName(c.room)}）</span>}・有人 {hrs(c.seconds)}</div>
            <div className="flex h-10 items-end gap-0.5" aria-label={`${c.name} 每小時有人的時間`}>
              {c.hours.map((v, h) => <i key={h} title={`${h}:00・${hrs(v)}`} className="flex-1 rounded-sm bg-primary" style={{ height: `${Math.max(4, (v / mx) * 100)}%`, opacity: v ? 0.85 : 0.15 }} />)}
            </div>
            <div className="flex justify-between text-[11px] tabular-nums text-muted-foreground"><span>0</span><span>6</span><span>12</span><span>18</span><span>24</span></div>
          </div>
        );
      }) : <Note>還沒有資料：攝影機看到人時會開始記（只記時間和位置，沒有畫面）。</Note>}
      <p className="text-xs text-muted-foreground">只有選了「拍的區域」的攝影機會算進地圖上的區域。攝影機頁還有畫在畫面上的熱圖，看得出房間裡哪裡最常有人。</p>
    </div>
  );
}
