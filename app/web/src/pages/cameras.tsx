// 攝影機頁：每台一張卡片（即時畫面、在做什麼、還差哪一步）；點進去同一頁：畫面＋偵測、要做什麼、紀錄、設定（電腦左右兩欄，手機上面有快速跳轉）
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, Cat, ChevronLeft, ChevronRight, DoorOpen, Ear, HeartPulse, ImagePlus, Lightbulb, Loader2, Play, Plus, PowerOff, ScanFace, ShieldAlert, Trash2, UserRoundX } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { JumpChips } from "@/components/jump-chips";
import { PageHeader } from "@/components/app-shell";
import { DetectEditor } from "@/components/cam-detect";
import { CamAccessBox, CamLive, FollowChip, hhmm, useCamFeed, useFollow, zoomStyle, type Cam, type CamAccess, type EmptyOff, type FacePerson, type Sound, type SoundLevel, type Still, type FaceLogItem, type FaceRep } from "@/components/camera-bits";
import { ClipPlayer, ReplayCard, type ClipTarget } from "@/components/clip-player";
import { WhoDialog } from "@/components/who-dialog";
import type { MotionRule } from "@/components/motion-rules";
import { api } from "@/lib/api";
import { useHub } from "@/lib/hub";
import { useLoad } from "@/lib/use-load";
import { useSaved } from "@/lib/use-saved";
import { LoadFail, Stale } from "@/components/sec-ui";
import type { Plug } from "@/lib/types";
import { cn } from "@/lib/utils";

type Room = { id: string; name: string };
type Tab = "c-view" | "c-replay" | "c-tasks" | "c-log" | "c-set";
const SECTIONS: [Tab, string][] = [["c-view", "畫面"], ["c-replay", "回放"], ["c-tasks", "要做什麼"], ["c-log", "紀錄"], ["c-set", "設定"]];
const PET = { cat: "貓", dog: "狗" } as Record<string, string>;
const GROUPS: ["safe" | "auto" | "log", string][] = [["safe", "要通知的"], ["auto", "自動開關"], ["log", "只記下來"]];

async function call<T>(method: string, path: string, body?: unknown, ok?: string): Promise<T | null> {
  try {
    const r = await api<T>(method, path, body);
    if (ok) toast.success(ok);
    return r;
  } catch (e) {
    toast.error("沒有成功", { description: (e as Error).message });
    return null;
  }
}

// 用相片登記臉：在手機上縮小成最長 1600 像素的 JPEG 再送（相片本身樹莓派不留，只存臉的特徵）
async function photoB64(f: File): Promise<string> {
  const bmp = await createImageBitmap(f); // 會照 EXIF 轉正
  const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k);
  c.height = Math.round(bmp.height * k);
  c.getContext("2d")!.drawImage(bmp, 0, 0, c.width, c.height);
  bmp.close();
  return c.toDataURL("image/jpeg", 0.9).split(",")[1];
}

// 攝影機現在的一張畫面（列表的縮圖）：幾秒換一張
function Thumb({ cam, every = 3000, children }: { cam: Cam; every?: number; children?: ReactNode }) {
  const { src, err, crop } = useCamFeed(cam.id, every, cam.enabled);
  const [follow, toggle] = useFollow();
  const z = follow ? crop : null;
  return (
    <div className="relative aspect-video overflow-hidden rounded-lg bg-muted">
      {cam.enabled && src && !err && <img src={src} alt={`${cam.name} 現在的畫面`} className="size-full object-cover" style={zoomStyle(z)} />}
      {((cam.enabled && err) || !cam.enabled) && <div className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">{cam.enabled ? "讀不到畫面" : "已停用"}</div>}
      {cam.enabled && !err && <FollowChip follow={follow} zoomed={!!z} onToggle={toggle} />}
      {children}
    </div>
  );
}

function Chip({ tone, children }: { tone?: "hot" | "ok" | "info"; children: ReactNode }) {
  return (
    <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold backdrop-blur",
      tone === "hot" ? "bg-orange-500/90 text-white" : tone === "ok" ? "bg-emerald-600/90 text-white" : tone === "info" ? "bg-primary/90 text-primary-foreground" : "bg-background/85 text-foreground")}>
      {children}
    </span>
  );
}

// 這台在做什麼（一行字）和還差哪一步
function summary(c: Cam, rule: MotionRule | undefined): string[] {
  const out: string[] = [];
  if (c.faces !== false && c.role === "entry") out.push("認出家人執行動作");
  if (c.alert) out.push("不認得的人通知");
  if ((c.zones || []).some((z) => z.kind === "door" && z.act.notify !== "off")) out.push("開門通知");
  if (rule?.enabled) out.push("有人就開燈");
  if (c.fall) out.push("跌倒通知");
  if (c.pets !== false) out.push("認貓狗");
  return out;
}

function todos(c: Cam, faces: FaceRep | null): { text: string; tab: Tab }[] {
  const out: { text: string; tab: Tab }[] = [];
  if (!c.enabled) return out;
  if (!c.room) out.push({ text: "選拍的區域", tab: "c-set" });
  if (c.faces !== false && faces?.family.length) {
    const done = faces.family.filter((p) => p.samples > 0).length;
    if (done < faces.family.length) out.push({ text: `登記家人的臉（${done}/${faces.family.length}）`, tab: "c-tasks" });
  }
  const doors = (c.zones || []).filter((z) => z.kind === "door");
  if (doors.some((z) => !z.day)) out.push({ text: "記住門關著的樣子", tab: "c-view" });
  else if (doors.some((z) => !z.night)) out.push({ text: "晚上再記一次門關著的樣子", tab: "c-view" });
  return out;
}

function readSel(): { id: string; tab: Tab } | null {
  const [, kind, id, tab] = location.hash.slice(1).split("/");
  if (kind !== "cam" || !id) return null;
  try {
    return { id: decodeURIComponent(id), tab: SECTIONS.some(([id]) => id === tab) ? (tab as Tab) : "c-view" };
  } catch {
    return null; // 網址裡的 % 寫壞了
  }
}

// 從推播通知點進來：網址是 #cameras/clip/攝影機/時間，直接打開那段錄影
function DeepClip() {
  const read = (): ClipTarget | null => {
    const [, kind, cam, t] = location.hash.slice(1).split("/");
    return kind === "clip" && cam && Number(t) ? { cam, t: Number(t), title: "通知的那一刻" } : null;
  };
  const [target, setTarget] = useState<ClipTarget | null>(read);
  useEffect(() => {
    const on = () => setTarget(read());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return <ClipPlayer target={target} onClose={() => { history.replaceState(null, "", "#cameras"); setTarget(null); }} />;
}

const NONE: Room[] = [], NONE_RULES: MotionRule[] = [];

export function CamerasPage() {
  const { state } = useHub();
  // 剛存好的不會被晚到的舊回應蓋掉；讀不到會自己再試
  const camL = useLoad<{ cameras: Cam[]; access: CamAccess }>("/api/cameras", 3000);
  const cams = camL.d?.cameras ?? null, acc = camL.d?.access ?? null;
  const setCams = (c: Cam[]) => { if (camL.d) camL.set({ ...camL.d, cameras: c }); };
  const setAcc = (a: CamAccess) => { if (camL.d) camL.set({ ...camL.d, access: a }); };
  const loadCams = camL.retry;
  // 選了哪一台放在網址（#cameras/cam/<id>/<段落>）：手機的返回鍵回得到清單，選單點「攝影機」也回得來
  const [sel, setSelState] = useState(readSel);
  useEffect(() => {
    const on = () => setSelState(readSel());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  const setSel = (v: { id: string; tab: Tab } | null) => { location.hash = v ? `#cameras/cam/${encodeURIComponent(v.id)}/${v.tab}` : "#cameras"; };
  const can = !!acc?.can_view;
  const { d: faces, set: setFaces } = useLoad<FaceRep>(can ? "/api/faces" : "", (x) => (x?.enroll ? 1500 : 10000));
  const rooms = useLoad<{ rooms?: Room[] }>("/api/floorplan").d?.rooms || NONE;
  const rules = useLoad<{ rules: MotionRule[] }>(can ? "/api/motion-rules" : "", 15000).d?.rules || NONE_RULES;
  // 登記臉的結果：只講這次打開這頁之後登記的，之前的舊結果不要每次進來又跳一次
  const enrolling = !!faces?.enroll;
  const watching = useRef(false);
  useEffect(() => {
    if (enrolling) watching.current = true;
    const r = faces?.result;
    if (enrolling || !watching.current || !r) return;
    watching.current = false;
    if (r.ok) toast.success(r.msg);
    else toast.error("沒有登記成功", { description: r.msg });
  }, [enrolling, faces?.result]);

  const ruleOf = (c: Cam) => rules.find((r) => c.room && r.room === c.room);
  const cam = sel ? cams?.find((c) => c.id === sel.id) : null;
  if (cam && can) {
    return (
      <CamDetail key={cam.id} cam={cam} tab={sel!.tab} onBack={() => setSel(null)}
        rooms={rooms} faces={faces} rules={rules} plugs={state?.plugs || []} scenes={state?.scenes || []}
        setCams={setCams} setFaces={setFaces} />
    );
  }
  return (
    <>
      <PageHeader title="攝影機" sub="即時畫面、這台要幫我做什麼、紀錄；影像只在家裡處理，有事的照片和錄影留 7 天" />
      <DeepClip />
      <div className="mx-auto max-w-[112rem] space-y-4 px-4 py-4 sm:px-6 lg:px-8">
        {acc && !acc.can_view && <Card className="gap-0 py-0 pb-3"><CamAccessBox acc={acc} onChange={(a) => { setAcc(a); loadCams(); }} /></Card>}
        {cams && <Stale err={camL.err} retry={camL.retry} />}
        {cams === null && camL.err ? <LoadFail retry={camL.retry} /> : cams === null ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1].map((i) => <Skeleton key={i} className="h-72 rounded-xl" />)}</div>
        ) : cams.length === 0 ? (
          <Card className="p-6 text-center text-muted-foreground">還沒有攝影機。{can && "按下面的「新增攝影機」。"}</Card>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {cams.map((c) => {
              const seen = faces?.log.find((x) => x.camera === c.name && x.kind === "family" && Date.now() / 1000 - x.t < 120);
              const sum = summary(c, ruleOf(c));
              const todo = can ? todos(c, faces) : [];
              const chips = (
                <div className="absolute top-2 left-2 flex flex-wrap gap-1.5">
                  {c.ok === false ? <Chip tone="hot">連不上</Chip> : <Chip tone={c.person ? "hot" : undefined}>{c.person ? "有人" : "沒人"}</Chip>}
                  {seen && <Chip tone="ok">認出 {seen.name}</Chip>}
                  {c.pets_here?.map((x) => <Chip key={x} tone="info">看到{PET[x] || x}</Chip>)}
                  {(c.zones || []).filter((z) => z.kind === "door" && z.refs).map((z) => <Chip key={z.id} tone={z.open ? "hot" : undefined}>{z.name}{z.open ? "開著" : "關著"}</Chip>)}
                </div>
              );
              return (
                <Card key={c.id} className="gap-0 overflow-hidden py-0">
                  <button className="block w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring disabled:cursor-default" disabled={!can}
                    onClick={() => setSel({ id: c.id, tab: "c-view" })} aria-label={`${c.name} 的設定`}>
                    <div className="p-2 pb-0">
                      {can ? <Thumb cam={c}>{chips}</Thumb> : <div className="relative aspect-video rounded-lg bg-muted">{chips}<span className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">開通後才看得到畫面</span></div>}
                    </div>
                    <div className="space-y-1 px-4 pt-3 pb-1">
                      <div className="flex items-center gap-2">
                        <span className="text-lg font-bold">{c.name}</span>
                        <Badge variant="secondary">{c.role === "entry" ? "門口" : "房間"}</Badge>
                        {!c.enabled && <Badge variant="outline">已停用</Badge>}
                        {can && <ChevronRight className="ml-auto size-5 text-muted-foreground" />}
                      </div>
                      <div className="text-sm text-muted-foreground">{c.enabled ? (sum.length ? sum.join("・") : "只認有沒有人") : "不會認人、也不會通知"}</div>
                    </div>
                  </button>
                  {can && c.enabled && (
                    <div className="space-y-1 px-4 pt-1 pb-3">
                      {todo.length ? todo.map((t) => (
                        <button key={t.text} onClick={() => setSel({ id: c.id, tab: t.tab })} className="flex w-full items-center gap-2 rounded-md py-1 text-left text-sm hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                          <span className="size-3.5 shrink-0 rounded-sm border-2 border-muted-foreground/60" aria-hidden />
                          <span className="flex-1">{t.text}</span><span className="font-medium text-primary">去設定 ›</span>
                        </button>
                      )) : <div className="flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-400"><span className="size-3.5 rounded-sm bg-emerald-600" aria-hidden />都設定好了</div>}
                    </div>
                  )}
                </Card>
              );
            })}
          </div>
        )}
        {can && <AddCamera onAdded={loadCams} />}
        {can && acc && <Card className="gap-0 py-0 pb-4"><CamAccessBox acc={acc} onChange={setAcc} /></Card>}
      </div>
    </>
  );
}

function AddCamera({ onAdded }: { onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ host: "", user: "", pwd: "" });
  const [busy, setBusy] = useState(false);
  if (!open) return <Button variant="outline" onClick={() => setOpen(true)}><Plus />新增攝影機</Button>;
  return (
    <Card className="p-4">
      <form className="grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const r = await call<{ camera: Cam }>("POST", "/api/cameras", { host: f.host.trim(), user: f.user, pwd: f.pwd });
        setBusy(false);
        if (r) { toast.success(`加好了：${r.camera.name}，點它設定要做什麼`); setOpen(false); setF({ host: "", user: "", pwd: "" }); onAdded(); }
      }}>
        <Input id="cam-host" placeholder="IP，例如 10.0.2.185" value={f.host} onChange={(e) => setF({ ...f, host: e.target.value })} aria-label="攝影機 IP" />
        <Input id="cam-user" placeholder="帳號" autoComplete="off" value={f.user} onChange={(e) => setF({ ...f, user: e.target.value })} aria-label="攝影機帳號" />
        <Input id="cam-pwd" type="password" placeholder="密碼" autoComplete="new-password" value={f.pwd} onChange={(e) => setF({ ...f, pwd: e.target.value })} aria-label="攝影機密碼" />
        <div className="flex gap-2">
          <Button type="submit" disabled={busy || !f.host.trim()}>{busy && <Loader2 className="animate-spin" />}加入</Button>
          <Button type="button" variant="ghost" onClick={() => setOpen(false)}>取消</Button>
        </div>
        <p className="text-xs text-muted-foreground sm:col-span-4">目前支援 Foscam（HD 系列）。帳密只存在樹莓派上；建議在攝影機另外開一個「訪客」權限的帳號給它用。</p>
      </form>
    </Card>
  );
}

// ---- 一台攝影機的詳細頁 ----

type Upd = (b: object, ok?: string) => Promise<boolean>;
// 一組設定（好幾格一起存）：連按好幾下要疊上去，不能後面的把前面的蓋掉
function useGroup<T extends object>(server: T, key: string, upd: Upd) {
  const say = useRef("已更新");
  const [v, set] = useSaved<T>(server, (x) => upd({ [key]: x }, say.current));
  return [v, (patch: Partial<T> | ((x: T) => Partial<T>), ok = "已更新") => { say.current = ok; set((x) => ({ ...x, ...(typeof patch === "function" ? patch(x) : patch) })); }] as const;
}

interface DetailProps {
  cam: Cam; tab: Tab; onBack: () => void; rooms: Room[]; faces: FaceRep | null; rules: MotionRule[]; plugs: Plug[];
  scenes: { id: string; name: string }[];
  setCams: (c: Cam[]) => void; setFaces: (f: FaceRep) => void;
}

const go = (id: Tab) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

function CamDetail(p: DetailProps) {
  const { cam, tab } = p;
  const upd = async (body: object, ok?: string) => {
    const r = await call<{ cameras: Cam[] }>("PUT", `/api/cameras/${cam.id}`, body, ok);
    if (r) p.setCams(r.cameras);
    return !!r;
  };
  // 從卡片的「去設定」點進來：捲到那一段
  useEffect(() => {
    if (tab === "c-view") return;
    const t = setTimeout(() => document.getElementById(tab)?.scrollIntoView({ block: "start" }), 50);
    return () => clearTimeout(t);
  }, [tab]);
  const log = <LogTab faces={p.faces} cam={cam} setFaces={p.setFaces} />;
  return (
    <>
      {/* 回清單放在標題下面（跟設定、管理的子頁同一種）：手機和電腦都看得到；型號和位址是管理用的，手機上不佔位置 */}
      <PageHeader title={cam.name}
        sub={<><button type="button" onClick={p.onBack} className="inline-flex items-center text-primary hover:underline"><ChevronLeft className="-ml-1 size-4" aria-hidden />全部攝影機</button><span className="max-lg:hidden">・{cam.model ? `${cam.model}・` : ""}{cam.host}</span></>}
        chips={<JumpChips sections={SECTIONS} />} chipsClassName="lg:hidden" />
      <div className="mx-auto grid max-w-[112rem] items-start gap-4 px-4 py-4 sm:px-6 lg:grid-cols-[1.25fr_1fr] lg:px-8">
        <div className="min-w-0 space-y-4">
          <section id="c-view" className="scroll-mt-28 space-y-4"><DetectEditor cam={cam} scenes={p.scenes} setCams={p.setCams} upd={upd} /></section>
          <section id="c-replay" className="scroll-mt-28 space-y-4"><div className="space-y-2"><div className="px-1 text-lg font-bold">回放</div><ReplayCard cam={cam.id} camName={cam.name} /></div><HeatCard cam={cam} /></section>
          <div className="max-lg:hidden">{log}</div>
        </div>
        <div className="min-w-0 space-y-4">
          <section id="c-tasks" className="scroll-mt-28 space-y-4"><TasksTab {...p} upd={upd} /></section>
          <section id="c-log" className="scroll-mt-28 lg:hidden">{log}</section>
          <section id="c-set" className="scroll-mt-28 space-y-2"><div className="px-1 text-lg font-bold">這台的設定</div><CamSettings {...p} upd={upd} /></section>
        </div>
      </div>
    </>
  );
}

// 這台的設定：拍的是門口還是房間、區域、名稱、啟用、移除
function CamSettings({ cam, rooms, setCams, upd, onBack }: DetailProps & { upd: Upd }) {
  const [name, setName] = useState(cam.name);
  return (
      <Card className="gap-0 divide-y py-0">
        <div className="space-y-2 px-4 py-3.5">
          <div className="font-medium">這台拍的是？</div>
          <div className="grid grid-cols-2 gap-2">
            {([["entry", "門口", "大門、玄關、陽台門：認出誰回家、門口的陌生人"], ["room", "房間裡", "客廳、臥室、走廊：有人就開燈、跌倒"]] as const).map(([k, label, hint]) => (
              <button key={k} aria-pressed={cam.role === k} onClick={() => cam.role !== k && upd({ role: k, defaults: true }, `改成「${label}」，常用的功能已經幫你打開，可以到「要做什麼」調整`)}
                className={cn("rounded-xl border-2 p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", cam.role === k ? "border-primary bg-primary/10" : "hover:bg-muted")}>
                <div className="font-semibold">{label}</div><div className="text-xs leading-relaxed text-muted-foreground">{hint}</div>
              </button>
            ))}
          </div>
        </div>
        <label className="flex items-center gap-3 px-4 py-3.5">
          <span className="flex-1"><span className="block font-medium">拍的區域</span><span className="text-sm text-muted-foreground">看到人時，家中地圖上這一區算有人；「有人就開燈」也看這一區</span></span>
          <Select value={cam.room || "_none"} onValueChange={(v) => upd({ room: v === "_none" ? null : v }, "已更新")}>
            <SelectTrigger className="w-32 bg-background" aria-label="拍的區域"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="_none">不指定</SelectItem>{rooms.map((r) => <SelectItem key={r.id} value={r.id}>{r.name}</SelectItem>)}</SelectContent>
          </Select>
        </label>
        <form className="flex items-center gap-3 px-4 py-3.5" onSubmit={(e) => { e.preventDefault(); if (name.trim() && name !== cam.name) upd({ name: name.trim() }, "已改名"); }}>
          <label htmlFor="cam-name" className="flex-1 font-medium">名稱</label>
          <Input id="cam-name" className="w-40 bg-background" value={name} onChange={(e) => setName(e.target.value)} />
          {name.trim() && name !== cam.name && <Button type="submit" size="sm">改名</Button>}
        </form>
        <label className="flex items-center gap-3 px-4 py-3.5">
          <span className="flex-1"><span className="block font-medium">啟用</span><span className="text-sm text-muted-foreground">停用就不會看這台、也不會通知</span></span>
          <Switch checked={cam.enabled} onCheckedChange={(v) => upd({ enabled: v }, v ? "開始看這台" : "已停用")} aria-label="啟用" />
        </label>
        <div className="px-4 py-3">
          <AlertDialog>
            <AlertDialogTrigger asChild><Button variant="ghost" size="sm" className="text-muted-foreground hover:text-destructive"><Trash2 />移除這台攝影機</Button></AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>移除「{cam.name}」？</AlertDialogTitle>
                <AlertDialogDescription>樹莓派不會再看這台攝影機，存著的帳密也會刪掉。攝影機本身的設定不會動。</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>取消</AlertDialogCancel>
                <AlertDialogAction variant="destructive" onClick={async () => { const r = await call<{ cameras: Cam[] }>("DELETE", `/api/cameras/${cam.id}`, undefined, `已移除 ${cam.name}`); if (r) { setCams(r.cameras); onBack(); } }}>移除</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      </Card>
  );
}

// 一項「要做什麼」：開關＋一句話；打開才展開細節
function Task({ icon: I, title, hint, on, onChange, children, disabled }: { icon: React.ElementType; title: string; hint: ReactNode; on: boolean; onChange: (v: boolean) => void; children?: ReactNode; disabled?: boolean }) {
  return (
    <div className={cn("rounded-xl border p-3.5 transition-colors", on && "border-primary/60 bg-primary/5")}>
      <label className="flex items-start gap-3">
        <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", on ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}><I className="size-5" /></span>
        <span className="min-w-0 flex-1"><span className="block font-semibold">{title}</span><span className="block text-sm leading-relaxed text-muted-foreground">{hint}</span></span>
        <Switch checked={on} disabled={disabled} onCheckedChange={onChange} aria-label={title} />
      </label>
      {on && children && <div className="mt-3 space-y-3 border-t pt-3">{children}</div>}
    </div>
  );
}

function TasksTab({ cam, faces, rules, plugs, setFaces, setCams, upd, tab }: DetailProps & { upd: Upd }) {
  const [guest, setGuest] = useState("");
  const [grp, setGrp] = useState<"safe" | "auto" | "log">(tab === "c-tasks" ? "auto" : "safe"); // 要做什麼：安全／自動化／紀錄；從「登記家人的臉」點進來先開自動化
  const entry = cam.role === "entry";
  const rule = rules.find((r) => cam.room && r.room === cam.room);
  const facesCall = async (method: string, path: string, body?: object, ok?: string) => { const r = await call<FaceRep>(method, path, body, ok); if (r) setFaces(r); };
  const lights = plugs.filter((p) => /燈|lamp|light/i.test(p.name));
  const doors = (cam.zones || []).filter((z) => z.kind === "door");
  const [eo, setEo] = useGroup<EmptyOff>({ on: false, plugs: [], min: 30, quiet: "23:00-07:00", ask: false, ...(cam.empty_off || {}) }, "empty_off", upd);
  const [sl, setSl] = useGroup<Still>({ on: false, window: "07:00-22:00", min: 0, ...(cam.still || {}) }, "still", upd);
  const info = cam.still_info;
  const onCount = {
    safe: [cam.alert, doors.some((z) => z.act.notify !== "off"), !!cam.fall, !entry && !!cam.still?.on, !!cam.sound?.on].filter(Boolean).length,
    auto: [cam.faces !== false, !!rule?.enabled, !!cam.empty_off?.on].filter(Boolean).length,
    log: [cam.pets !== false].filter(Boolean).length,
  };
  const [snd, setSnd] = useGroup<Sound>({ on: false, alarm: "urgent", glass: "urgent", scream: "urgent", dog: "normal", ...(cam.sound || {}) }, "sound", upd);
  const e = faces?.enroll;
  const enroll = (person: string | null, name?: string) => facesCall("POST", "/api/faces/enroll", { person, name, camera: cam.id });
  const photoIn = useRef<HTMLInputElement>(null);
  const [photoFor, setPhotoFor] = useState<FacePerson | null>(null);
  const [photoBusy, setPhotoBusy] = useState<string | null>(null);
  const pickPhotos = (pp: FacePerson) => { setPhotoFor(pp); photoIn.current?.click(); };
  const sendPhotos = async (files: FileList | null) => {
    const pp = photoFor;
    if (!pp || !files?.length) return;
    if (files.length > 12) { toast.error("一次最多 12 張"); return; }
    setPhotoBusy(pp.id);
    try {
      let images: string[];
      try { images = await Promise.all([...files].map(photoB64)); } catch { toast.error("有相片打不開", { description: "這台瀏覽器讀不了這種格式（例如 HEIC），請換成 JPG 再試" }); return; }
      const r = await call<FaceRep & { photo?: { msg: string } }>("POST", "/api/faces/photos", { person: pp.id, images });
      if (r) { setFaces(r); toast.success("登記好了", { description: r.photo?.msg }); }
    } finally {
      setPhotoBusy(null);
      if (photoIn.current) photoIn.current.value = "";
    }
  };
  const personRow = (pp: FacePerson, extra?: ReactNode) => (
    <div key={pp.id} className="flex flex-wrap items-center gap-2">
      <span className="min-w-0 flex-1 basis-32"><span className="font-medium">{pp.name}</span><span className="ml-2 text-sm text-muted-foreground">{pp.samples ? `已登記 ${pp.samples} 個角度` : "還沒登記臉"}</span></span>
      {extra}
      <Button variant="outline" size="sm" className="bg-background" disabled={!!e} onClick={() => enroll(pp.id)}><ScanFace />{pp.samples ? "重新登記" : "登記臉"}</Button>
      <Button variant="outline" size="sm" className="bg-background" disabled={!!e || !!photoBusy} onClick={() => pickPhotos(pp)} title="選 2～12 張只有他一個人、看得清楚的正面相片；會加到原本登記的臉裡">
        {photoBusy === pp.id ? <Loader2 className="animate-spin" /> : <ImagePlus />}用相片
      </Button>
      {(pp.samples > 0 || pp.kind === "guest") && (
        <AlertDialog>
          <AlertDialogTrigger asChild><Button variant="ghost" size="sm" className="text-muted-foreground hover:text-destructive" aria-label={`刪除 ${pp.name} 的臉`}><Trash2 /></Button></AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>刪除「{pp.name}」登記的臉？</AlertDialogTitle>
              <AlertDialogDescription>{pp.samples ? `已經登記的 ${pp.samples} 個角度會全部刪掉，` : ""}之後攝影機就認不出他，要重新登記才行。</AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>取消</AlertDialogCancel>
              <AlertDialogAction variant="destructive" onClick={() => facesCall("DELETE", `/api/faces/${pp.id}`, undefined, "已刪除")}>刪除</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </div>
  );
  return (
    <>
      <input ref={photoIn} type="file" accept="image/*" multiple hidden onChange={(ev) => void sendPhotos(ev.target.files)} />
      {e && e.cam === cam.id && (
        <Card className="gap-3 p-4">
          <div className="font-semibold">正在登記「{e.name}」</div>
          <p className="text-sm text-muted-foreground">請站在這台攝影機前 1～2 公尺、畫面裡只有一個人，慢慢左右轉頭、抬頭低頭。</p>
          <CamLive id={cam.id} name={cam.name} />
          <div className="flex items-center gap-3">
            <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${Math.min(100, (e.count / (e.need * 3)) * 100)}%` }} /></div>
            <span className="text-sm tabular-nums text-muted-foreground">拍到 {e.count} 張・剩 {e.left} 秒</span>
            <Button variant="ghost" size="sm" onClick={() => facesCall("DELETE", "/api/faces/enroll")}>取消</Button>
          </div>
        </Card>
      )}
      <div className="px-1 text-lg font-bold">這台要幫我做什麼？</div>
      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="要做什麼的分類">
        {GROUPS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={grp === k} onClick={() => setGrp(k)}
            className={cn("rounded-full border px-3.5 py-1 text-sm font-medium", grp === k ? "border-primary bg-primary text-primary-foreground" : "bg-background text-muted-foreground hover:bg-muted")}>
            {label} <span className="tabular-nums opacity-80">{onCount[k]}</span>
          </button>
        ))}
      </div>

      {grp === "safe" && (
        <>
      <Task icon={UserRoundX} title="不認得的人通知我" on={cam.alert} onChange={(v) => upd({ alert: v }, v ? "會通知" : "不會通知")}
        hint={entry ? "看清楚的臉、跟登記的人都不像，在門口待 30 秒以上才通知；沒人在家或半夜是緊急通知" : "沒人在家或半夜才通知；家裡有人時只記紀錄（多半是客人）"}>
        <div className="space-y-2">
          <VisitorGroups />
          <div className="text-sm font-medium">常來的人（不算陌生人）</div>
          {faces?.guests.map((g) => personRow(g, (
            <label className="flex items-center gap-1.5 text-sm"><Switch checked={g.notify !== false} onCheckedChange={(v) => facesCall("PUT", `/api/faces/${g.id}`, { notify: v }, v ? `${g.name} 來了會通知` : `${g.name} 來了不通知`)} aria-label={`${g.name} 來了通知`} />來了通知</label>
          )))}
          <form className="flex gap-2" onSubmit={(ev) => { ev.preventDefault(); if (guest.trim()) { enroll(null, guest.trim()); setGuest(""); } }}>
            <Input id="guest-name" placeholder="例如：清潔阿姨" className="max-w-48 bg-background" value={guest} onChange={(ev) => setGuest(ev.target.value)} aria-label="常來的人的名字" />
            <Button type="submit" variant="outline" className="bg-background" disabled={!!e || !guest.trim()}><Plus />新增並登記</Button>
          </form>
        </div>
        {entry && (
          <label className="flex items-center gap-2 text-sm">
            <span className="flex-1">半夜看到陌生人時，打開</span>
            <Select value={cam.light || "_none"} onValueChange={(v) => upd({ light: v === "_none" ? null : v }, v === "_none" ? "不開燈" : "半夜看到陌生人會開這個 5 分鐘")}>
              <SelectTrigger className="h-8 w-36 bg-background" aria-label="半夜看到陌生人時打開的插座"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="_none">不開</SelectItem>{plugs.map((pl) => <SelectItem key={pl.id} value={pl.id}>{pl.name}</SelectItem>)}</SelectContent>
            </Select>
          </label>
        )}
      </Task>

      <Task icon={DoorOpen} title="開門時通知" on={doors.some((z) => z.act.notify !== "off")}
        hint={doors.length ? doors.map((z) => `${z.name}：${z.act.notify === "always" ? "每次開了都通知" : z.act.notify === "away" ? "沒人在家時開了才通知" : "不通知"}`).join("・") : "先在畫面下面按「新增偵測」選「門」"}
        onChange={async (v) => {
          if (!doors.length) { go("c-view"); toast("在畫面上按「新增偵測」，選「門」"); return; }
          const r = await call<{ cameras: Cam[] }>("PUT", `/api/cameras/${cam.id}/zones`, { zones: (cam.zones || []).map((z) => (z.kind === "door" ? { ...z, act: { ...z.act, notify: v ? "away" : "off" } } : z)) }, v ? "沒人在家時開門會通知" : "開門不通知");
          if (r) setCams(r.cameras);
        }}>
        <p className="text-sm text-muted-foreground">每個門什麼時候通知、要不要執行情境，在畫面上點那個門就能改。沒人在家時門開了，會先等 3 分鐘：有家人的手機連上 Wi-Fi、或門口認出家人，就不通知。</p>
      </Task>

      <Task icon={ShieldAlert} title={"有人跌倒通知我"} on={!!cam.fall} onChange={(v) => upd({ fall: v }, v ? "會偵測跌倒" : "不偵測跌倒")}
        hint={<>站著突然倒下、20 秒沒起來就緊急通知；慢慢坐下再躺下不算 <Badge variant="secondary">實驗</Badge></>} />

      {!entry && (
        <Task icon={HeartPulse} title="家裡有人但很久沒動，通知我" on={!!sl.on} onChange={(v) => setSl({ on: v }, v ? "很久沒動會通知" : "不會通知")}
          hint="有人在家（手機在家）、設定的時段裡比平常久都沒看到人走動，通知家人；坐著手有動不算沒動">
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="flex items-center gap-2 text-sm"><span className="w-16 shrink-0 text-muted-foreground">時段</span>
              <Select value={sl.window} onValueChange={(v) => setSl({ window: v })}>
                <SelectTrigger className="h-8 min-w-0 flex-1 bg-background" aria-label="什麼時段要看"><SelectValue /></SelectTrigger>
                <SelectContent>{["07:00-22:00", "08:00-23:00", "06:00-21:00"].map((w) => <SelectItem key={w} value={w}>白天 {w.replace("-", "～")}</SelectItem>)}</SelectContent>
              </Select>
            </label>
            <label className="flex items-center gap-2 text-sm"><span className="w-16 shrink-0 text-muted-foreground">多久沒動</span>
              <Select value={String(sl.min)} onValueChange={(v) => setSl({ min: Number(v) })}>
                <SelectTrigger className="h-8 min-w-0 flex-1 bg-background" aria-label="多久沒動才通知"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="0">自動（比平常久一倍）</SelectItem>{[60, 120, 180].map((m) => <SelectItem key={m} value={String(m)}>{m / 60} 小時</SelectItem>)}</SelectContent>
              </Select>
            </label>
          </div>
          {info && (
            <div className="space-y-1.5">
              <p className="text-sm text-muted-foreground">
                {info.usual != null ? `平常白天最久大約 ${info.usual} 分鐘沒走動（學了 ${info.learned} 天）` : `還在學平常的作息（${info.learned}/3 天），先用 ${info.threshold / 60} 小時`}
                {info.watching ? `・現在 ${info.gap} 分鐘沒動，${info.threshold} 分鐘會通知` : "・現在不在時段內或沒人在家"}
              </p>
              <details className="group">
              <summary className="cursor-pointer text-sm text-muted-foreground hover:text-foreground">過去 7 天每天最久沒走動的時間</summary>
              <div className="flex h-9 items-end gap-1 pt-1" aria-label="過去 7 天每天最久沒走動的時間">
                {info.week.map((w, i) => {
                  const mx = Math.max(info.threshold, ...info.week.map((x) => x.max || 0));
                  return <i key={w.d} title={`${w.d.slice(5)}：${w.max ?? "—"} 分鐘`} className={cn("flex-1 rounded-sm", i === 6 ? "bg-amber-500" : "bg-primary/30")} style={{ height: `${Math.max(6, ((w.max || 0) / mx) * 100)}%` }} />;
                })}
              </div>
              <p className="text-xs text-muted-foreground">橘色是今天</p>
              </details>
            </div>
          )}
        </Task>
      )}

      <Task icon={Ear} title="聽到這些就通知" on={!!snd.on} onChange={(v) => setSnd({ on: v }, v ? "會聽聲音" : "不聽聲音")}
        hint="Jetson 即時聽攝影機收到的聲音；平常不錄、不上傳，只有聽到時才留前後 10 秒（7 天後刪）">
        {cam.sound_error && <p className="text-sm text-amber-700 dark:text-amber-400">現在聽不到這台的聲音：{cam.sound_error}（攝影機可能沒有麥克風，或沒開聲音）</p>}
        {([["alarm", "煙霧／火災警報聲"], ["glass", "玻璃破掉"], ["scream", "有人大叫、呼救"], ["dog", "狗一直叫（超過 2 分鐘）"]] as const).map(([k, label]) => (
          <label key={k} className="flex items-center gap-2 text-sm">
            <span className="min-w-0 flex-1">{label}</span>
            <Select value={snd[k]} onValueChange={(v) => setSnd({ [k]: v as SoundLevel })}>
              <SelectTrigger className="h-8 w-32 bg-background" aria-label={`${label}的時候`}><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="urgent">緊急通知</SelectItem><SelectItem value="normal">一般通知</SelectItem><SelectItem value="off">只記紀錄</SelectItem></SelectContent>
            </Select>
          </label>
        ))}
      </Task>
        </>
      )}
      {grp === "auto" && (
        <>
      <Task icon={ScanFace} title="認出家人" on={cam.faces !== false} onChange={(v) => upd({ faces: v }, v ? "會認臉" : "不認臉，只認有沒有人")}
        hint={<>認臉用來分辨家人和陌生人{entry ? "，門口認出家人可以通知大家" : ""}。回家要開什麼，在 <a href="#schedule/arrive" className="font-medium text-primary underline-offset-2 hover:underline">自動化 → 回家自動開</a>（看手機連上 Wi-Fi）</>}>
        {faces?.family.length ? faces.family.map((pp) => {
          const a = faces.actions[pp.id] || {};
          return (
            <div key={pp.id} className="space-y-2 rounded-lg border bg-background p-3">
              {personRow(pp)}
              {entry && (
                <label className="flex items-center gap-2 text-sm"><Switch checked={!!a.notify} onCheckedChange={(v) => facesCall("PUT", "/api/faces/actions", { [pp.id]: { notify: v } }, v ? `${pp.name} 回家時會通知` : "不通知")} aria-label={`${pp.name} 回家時通知`} />回家時通知大家</label>
              )}
            </div>
          );
        }) : <p className="text-sm text-muted-foreground">先在「管理 → 網路 → 誰在家」新增家人。</p>}
        {entry && <p className="text-xs text-muted-foreground">家裡只剩他一個、門口又認出他時，會提醒他還開著的電器（多半是要出門）。</p>}
      </Task>

      {/* 有人就開燈：規則只在「自動化」改（家中地圖、攝影機以前各有一份編輯畫面，改的是同一條） */}
      <a href="#schedule/motion" className={cn("flex items-start gap-3 rounded-xl border p-3.5 transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", rule?.enabled && "border-primary/60 bg-primary/5")}>
        <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg", rule?.enabled ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}><Lightbulb className="size-5" /></span>
        <span className="min-w-0 flex-1"><span className="block font-semibold">有人就開燈</span>
          <span className="block text-sm leading-relaxed text-muted-foreground">
            {!cam.room ? "先在下面「這台的設定」選拍的區域" : rule?.enabled ? `開著：有人就開「${plugs.find((p) => p.id === rule.plug)?.name || "插座"}」，沒人 ${rule.off_min} 分鐘後關` : rule ? "有規則但關著" : "這一區還沒有規則"}・在「自動化 → 有人就開燈」改
          </span></span>
        <ChevronRight className="mt-2 size-4 shrink-0 text-muted-foreground" aria-hidden />
      </a>

      <Task icon={PowerOff} title="沒人一陣子就關掉" on={!!eo.on} disabled={!plugs.length}
        hint={plugs.length ? "拍的這一區沒人超過設定的時間，關掉選的插座（攝影機看不到的角落有人時可能誤關）" : "還沒有插座"}
        onChange={(v) => setEo({ on: v, plugs: eo.plugs.length ? eo.plugs : lights.slice(0, 1).map((x) => x.id) }, v ? "沒人一陣子會自動關" : "不會自動關")}>
        {cam.empty?.pending && (
          <div className="flex flex-wrap items-center gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
            <span className="flex-1">沒人 {eo.min} 分鐘了，大約 {Math.max(1, Math.ceil((cam.empty.pending + 300 - Date.now() / 1000) / 60))} 分鐘後關掉</span>
            <Button size="sm" variant="outline" className="bg-background" onClick={async () => { const r = await call<{ cameras: Cam[] }>("POST", `/api/cameras/${cam.id}/empty-off/cancel`, undefined, "這次不關"); if (r) setCams(r.cameras); }}>不要關</Button>
          </div>
        )}
        <div className="space-y-1.5">
          <div className="text-sm text-muted-foreground">關哪些</div>
          <div className="flex flex-wrap gap-1.5">
            {plugs.map((pl) => {
              const sel = eo.plugs.includes(pl.id);
              return (
                <button key={pl.id} type="button" aria-pressed={sel} onClick={() => setEo((x) => ({ plugs: x.plugs.includes(pl.id) ? x.plugs.filter((y) => y !== pl.id) : [...x.plugs, pl.id] }))}
                  className={cn("rounded-full border px-2.5 py-0.5 text-sm", sel ? "border-primary bg-primary text-primary-foreground" : "bg-background text-muted-foreground hover:bg-muted")}>{pl.name}</button>
              );
            })}
          </div>
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="flex items-center gap-2 text-sm"><span className="w-16 shrink-0 text-muted-foreground">沒人多久</span>
            <Select value={String(eo.min)} onValueChange={(v) => setEo({ min: Number(v) })}>
              <SelectTrigger className="h-8 min-w-0 flex-1 bg-background" aria-label="沒人多久才關"><SelectValue /></SelectTrigger>
              <SelectContent>{[...new Set([15, 30, 60, 120, eo.min])].sort((a, b) => a - b).map((m) => <SelectItem key={m} value={String(m)}>{m} 分鐘</SelectItem>)}</SelectContent>
            </Select>
          </label>
          <label className="flex items-center gap-2 text-sm"><span className="w-16 shrink-0 text-muted-foreground">不要關</span>
            <Select value={eo.quiet || "_none"} onValueChange={(v) => setEo({ quiet: v === "_none" ? "" : v })}>
              <SelectTrigger className="h-8 min-w-0 flex-1 bg-background" aria-label="什麼時段不要關"><SelectValue /></SelectTrigger>
              <SelectContent><SelectItem value="_none">整天都會關</SelectItem><SelectItem value="23:00-07:00">睡覺時間 23:00～07:00</SelectItem><SelectItem value="22:00-08:00">睡覺時間 22:00～08:00</SelectItem></SelectContent>
            </Select>
          </label>
        </div>
        <label className="flex items-center gap-2 text-sm"><Switch checked={eo.ask} onCheckedChange={(v) => setEo({ ask: v })} aria-label="關之前先通知" />關之前先通知，5 分鐘內可以按「不要關」</label>
      </Task>
        </>
      )}
      {grp === "log" && (
        <>
      <Task icon={Cat} title="看到貓狗" on={cam.pets !== false} onChange={(v) => upd({ pets: v }, v ? "會認貓、狗" : "不認貓、狗")}
        hint="記在紀錄裡、地圖上顯示；貓狗不會被當成人">
        <label className="flex items-center gap-2 text-sm"><Switch checked={!!cam.pet_notify} onCheckedChange={(v) => upd({ pet_notify: v }, v ? "看到貓狗會通知" : "只記紀錄")} aria-label="看到貓狗通知" />看到時通知（每 10 分鐘最多一次）</label>
      </Task>
        </>
      )}
    </>
  );
}

function LogTab({ faces, cam, setFaces }: { faces: FaceRep | null; cam: Cam; setFaces: (f: FaceRep) => void }) {
  const [who, setWho] = useState<FaceLogItem | null>(null); // 正在選「這是誰」的那一筆
  const [busy, setBusy] = useState(false);
  const pick = async (x: FaceLogItem, body: { person?: string | null; name?: string }) => {
    setBusy(true);
    const r = await call<FaceRep & { learned: boolean }>("PUT", `/api/faces/log/${x.id}/who`, body);
    setBusy(false);
    if (!r) return;
    setFaces(r);
    setWho(null);
    const now = r.log.find((i) => i.id === x.id);
    if (now?.kind === "stranger") toast.success("改回不認得的人了");
    else {
      const n = [...r.family, ...r.guests].find((p) => p.id === now?.picked)?.samples || 0;
      const more = r.log.filter((i) => i.guess?.id === now?.picked).length;
      toast.success(`記成${now?.name}了`, { description: `${r.learned && x.kind === "visit" ? "記住他這次的穿著，這幾天穿得像的會先建議你" : r.learned ? `學了這張臉（共 ${n} 張${n < 5 ? "，多選幾張會更準" : ""}）` : "只記名字，這張沒有拿來學（看不清楚，或已經有很像的）"}${more ? `。還有 ${more} 張可能也是他` : ""}` });
    }
  };
  const [all, setAll] = useState(false);
  const [play, setPlay] = useState<ClipTarget | null>(null); // 點開：影片（錄影機）＋偵測到時連拍的照片
  const every = (faces?.log || []).filter((x) => x.camera === cam.name);
  const items = all ? every : every.slice(0, 5);
  const tone = (k: string) => (k === "stranger" || k === "fall" ? "bg-orange-500" : k === "family" ? "bg-emerald-500" : k === "door" || k === "zone" ? "bg-primary" : k === "sound" ? "bg-red-500" : "bg-muted-foreground");
  const text = (x: (typeof items)[number]) => x.picked ? x.name || "" : x.kind === "stranger" ? (x.name ? `不認得的人・${x.name}` : "不認得的人") : x.kind === "guest" ? `${x.name}（訪客）` : x.kind === "pet" ? `看到${x.name}` : x.kind === "fall" ? "可能有人跌倒" : x.kind === "visit" ? "有人來" : x.kind === "door" ? "門打開了" : x.kind === "zone" || x.kind === "sound" ? x.name || "偵測到" : `認出 ${x.name}`;
  return (
    <div className="space-y-2">
    <div className="px-1 text-lg font-bold">紀錄<span className="ml-2 text-sm font-normal text-muted-foreground">最近 7 天</span></div>
    <Card className="gap-0 py-0">
      {items.length === 0 ? <p className="px-4 py-6 text-sm text-muted-foreground">還沒有紀錄。</p> : (
        <ul className="divide-y">
          {items.map((x) => (
            <li key={x.id} className="flex items-center gap-3 px-4 py-2.5">
              <span className="w-24 shrink-0 text-sm tabular-nums text-muted-foreground">{hhmm(x.t)}</span>
              <span className={cn("size-2.5 shrink-0 rounded-full", tone(x.kind))} aria-hidden />
              <span className={cn("min-w-0 flex-1 text-sm", (x.kind === "stranger" || x.kind === "fall") && "font-semibold text-orange-600 dark:text-orange-400")}>{text(x)}{x.sim != null && <span className="ml-1 text-xs text-muted-foreground">相似度 {x.sim}</span>}{x.desc && <span className="block text-xs font-normal text-muted-foreground">{x.desc}</span>}
                {x.picked && <span className="ml-1 text-xs text-muted-foreground">你選的</span>}
                {x.thumb && (x.kind === "stranger" || x.kind === "visit" || x.picked) && (
                  <span className="mt-1.5 flex flex-wrap items-center gap-1.5 font-normal">
                    {x.guess && <Button size="sm" disabled={busy} onClick={() => pick(x, { person: x.guess!.id })}>是{x.guess.name}</Button>}
                    <Button size="sm" variant="outline" className="bg-background text-foreground" disabled={busy} onClick={() => setWho(x)}>{x.picked ? "改" : x.guess ? "不是" : "這是誰？"}</Button>
                  </span>
                )}
                {x.sound_t && <audio controls preload="none" src={`/api/cameras/${cam.id}/sound.wav?t=${x.sound_t}`} className="mt-1 h-8 w-full max-w-64" aria-label={`${text(x)}前後 10 秒的聲音`} />}</span>
              {x.thumb && (
                <button type="button" onClick={() => setPlay({ cam: cam.id, t: x.t, title: text(x), photos: { id: x.id, frames: x.frames || 0 } })} className="relative shrink-0 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label={`看${text(x)}的畫面`}>
                  <img src={`/api/faces/log/${x.id}.jpg`} alt="" className={cn("rounded-md object-cover", x.kind === "zone" ? "h-12 w-20" : "size-12")} loading="lazy" />
                  {(x.frames || 0) > 0 && <span className="absolute right-0.5 bottom-0.5 rounded bg-black/60 px-1 text-[10px] font-medium text-white tabular-nums">{(x.frames || 0) + 1} 張</span>}
                </button>
              )}
              {!x.thumb && x.kind !== "sound" && (
                <Button variant="ghost" size="icon" className="size-9 shrink-0 text-muted-foreground" aria-label={`看${text(x)}的錄影`}
                  onClick={() => setPlay({ cam: cam.id, t: x.t, title: text(x) })}><Play /></Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {every.length > 5 && <button type="button" onClick={() => setAll(!all)} className="w-full border-t px-4 py-2.5 text-left text-sm font-medium text-primary hover:bg-muted/60">{all ? "只看最近幾筆" : `看全部 ${every.length} 筆`}</button>}
      <p className="border-t px-4 py-2.5 text-xs text-muted-foreground">陌生人、門口有人來、跌倒、偵測（門開了…）會存照片；有錄影機的話每一筆都能看前後的影片。照片和錄影都 7 天後自動刪掉。認出來的家人、訪客只記名字。選了「這是誰」只存臉的特徵（數字），不會把照片留得更久。</p>
      <ClipPlayer target={play} onClose={() => setPlay(null)} />
      {faces && <WhoDialog item={who} faces={faces} busy={busy} onPick={(b) => who && pick(who, b)} onClose={() => setWho(null)} />}
    </Card>
    </div>
  );
}


// 活動熱圖：畫面上哪裡最常有人（Jetson 追蹤到的腳的位置）；只有數字，沒有存畫面
function HeatCard({ cam }: { cam: Cam }) {
  const [range, setRange] = useState<"today" | "week">("today");
  const [open, setOpen] = useState(false);
  const [d, setD] = useState<{ grid: number[]; gw: number; gh: number; seconds: number } | null>(null);
  useEffect(() => {
    api<{ cams: Record<string, { grid: number[]; gw: number; gh: number; seconds: number }> }>("GET", `/api/activity?range=${range}`)
      .then((r) => setD(r.cams[cam.id] || null)).catch(() => setD(null));
  }, [cam.id, range]);
  if (!d || !d.grid.some((v) => v > 0)) return null;
  const max = Math.max(...d.grid);
  const secs = d.seconds >= 3600 ? `${(d.seconds / 3600).toFixed(1)} 小時` : `${Math.round(d.seconds / 60)} 分鐘`;
  // 平常收起來，只顯示一行
  if (!open)
    return (
      <button type="button" onClick={() => setOpen(true)} aria-expanded={false} className="flex w-full items-center gap-2 rounded-xl border bg-card px-4 py-3 text-left text-sm transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <span className="font-semibold">活動熱圖</span><span className="flex-1 text-muted-foreground">{range === "today" ? "今天" : "這週"}有人 {secs}・畫面上哪裡最常有人</span><ChevronDown className="size-4 text-muted-foreground" />
      </button>
    );
  return (
    <Card className="gap-3 p-4">
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => setOpen(false)} aria-expanded className="flex flex-1 items-center gap-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><ChevronDown className="size-4 rotate-180 text-muted-foreground" /><span className="font-semibold">活動熱圖<span className="ml-2 text-sm font-normal text-muted-foreground">有人 {secs}</span></span></button>
        {(["today", "week"] as const).map((k) => (
          <button key={k} type="button" aria-pressed={range === k} onClick={() => setRange(k)}
            className={cn("rounded-full border px-2.5 py-0.5 text-xs", range === k ? "border-primary bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted")}>{k === "today" ? "今天" : "這週"}</button>
        ))}
      </div>
      <div className="relative aspect-video overflow-hidden rounded-lg bg-muted">
        <img src={`/api/cameras/${cam.id}/snapshot.jpg`} alt="" className="size-full object-cover opacity-70" />
        <div className="absolute inset-0 grid" style={{ gridTemplateColumns: `repeat(${d.gw}, 1fr)`, gridTemplateRows: `repeat(${d.gh}, 1fr)` }} aria-label="畫面上哪裡最常有人">
          {d.grid.map((v, i) => <i key={i} style={{ background: v ? `rgba(220, 38, 38, ${0.12 + 0.6 * Math.sqrt(v / max)})` : "transparent" }} />)}
        </div>
      </div>
      <p className="text-xs text-muted-foreground">紅色越深，人越常站在那裡（算的是腳的位置）。家中地圖頁的「活動」圖層可以看每個區域、跟上週比。</p>
    </Card>
  );
}


// 常來的人（自動分群）：7 天內同一個人（看穿著、身形）來了 3 次以上，給他取名字就不再當陌生人
interface VGroup { id: string; count: number; first: number; last: number; weekdays: number[]; hours: number[]; thumbs: string[] }
function VisitorGroups() {
  const [d, setD] = useState<{ groups: VGroup[] } | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [big, setBig] = useState<string | null>(null);  // 點小圖看大圖
  useEffect(() => { api<typeof d>("GET", "/api/visitors").then(setD).catch(() => setD(null)); }, []);
  if (!d || !d.groups.length) return null;
  const DAYS = "一二三四五六日";
  const save = async (gid: string) => {
    const r = await call<typeof d>("PUT", `/api/visitors/${gid}`, { name: names[gid] }, `記住了：這幾天穿得像的，紀錄上會建議「是${names[gid]}」`);
    if (r) setD(r);
  };
  return (
    <div className="space-y-2 rounded-lg border bg-background p-3">
      <div className="text-sm font-medium">常看到、還沒取名字的人</div>
      {d.groups.map((g) => {
        const wd = [...new Set(g.weekdays)].sort().map((i) => DAYS[i]).join("、");
        return (
          <div key={g.id} className="flex flex-wrap items-center gap-2 border-t pt-2 first-of-type:border-t-0">
            <span className="flex w-full gap-1.5">{g.thumbs.map((t) => (
              <button key={t} type="button" onClick={() => setBig(big === t ? null : t)} aria-label="看大圖"
                className={`overflow-hidden rounded-md ring-offset-2 ${big === t ? "ring-2 ring-primary" : ""}`}>
                <img src={`/api/visitors/thumb/${t}`} alt="" className="h-36 w-24 object-cover sm:h-44 sm:w-28" loading="lazy" />
              </button>
            ))}</span>
            {big && g.thumbs.includes(big) && (
              <button type="button" className="w-full" onClick={() => setBig(null)} aria-label="收起大圖">
                <img src={`/api/visitors/thumb/${big}`} alt="" className="mx-auto max-h-[70vh] w-auto rounded-md object-contain" />
              </button>
            )}
            <span className="min-w-0 flex-1 basis-32 text-sm">最近 7 天來了 {g.count} 次<span className="block text-xs text-muted-foreground">多在週{wd}・{g.hours[0]}～{g.hours[1] + 1} 點</span></span>
            <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); if (names[g.id]?.trim()) save(g.id); }}>
              <Input id={`vname-${g.id}`} className="h-8 w-28 bg-background" placeholder="例如：清潔阿姨" value={names[g.id] || ""} onChange={(e) => setNames({ ...names, [g.id]: e.target.value })} aria-label="取名字" />
              <Button type="submit" size="sm" disabled={!names[g.id]?.trim()}>取名字</Button>
            </form>
          </div>
        );
      })}
      <p className="text-xs text-muted-foreground">臉沒拍清楚時用穿著、身形分群，可能會分錯，所以只當建議，由你在紀錄上確認。小圖和特徵只存在家裡、7 天後刪。</p>
    </div>
  );
}
