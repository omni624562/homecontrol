import { useEffect, useState, type ReactNode } from "react";
import { AlertCircle, Archive, MonitorSmartphone, House, BarChart3, ListChecks, Bell, Cctv, Download, Lock, Plus, CheckCircle2, CloudSun, KeyRound, MessageCircle, ChevronLeft, ChevronRight, ExternalLink, EyeOff, Link2, Loader2, Zap, CalendarClock, MessageSquareText, Mic, Moon, Palette, Search, Wifi, WifiOff } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { PageHeader, TABS } from "@/components/app-shell";
import { AskSetup, fmtUsd, useAsk } from "@/components/ask-sheet";
import { CloudSheet, cloudBound } from "@/components/cloud-sheet";
import { Sheet } from "@/components/responsive-sheet";
import { SenseSheet } from "@/components/sense-sheet";
import { WeatherKeys, WeatherSheet } from "@/components/weather-sheet";
import { LifeSheet } from "@/components/life-sheet";
import { SettingNumber } from "@/components/settings-bits";
import { ArriveRules } from "@/components/arrive-rules";
import { PatrolRows } from "@/components/patrol-rows";
import { api } from "@/lib/api";
import { passkeySupported, registerPasskey, verifyPasskey } from "@/lib/passkey";
import { askNotify, disablePush, enablePush, enablePushQuiet, isMobile, pushHere, pushSupported, type PushInfo } from "@/lib/push";
import { SetupList, UsageList, useSetup } from "@/components/setup-bits";
import { pad2 } from "@/lib/format";
import { useHub } from "@/lib/hub";
import { setLook, useLook } from "@/lib/look";
import { BAR_MAX, setBarTabs, setNavStyle, useBarTabs, useNavStyle } from "@/lib/nav";
import { previewStandby, setStandbyMin, useStandbyMin } from "@/components/standby";
import { Segmented } from "@/components/schedule-bits";
import type { HubState } from "@/lib/types";
import { cn } from "@/lib/utils";

function SCard({ id, icon: I, title, badge, children }: { id?: string; icon: React.ElementType; title: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <Card id={id} className="scroll-mt-28 gap-0 overflow-hidden py-0">
      <div className="flex items-center gap-3 border-b bg-muted/60 px-4 py-3 sm:px-5 dark:bg-muted/40">
        <div className="flex size-9 items-center justify-center rounded-lg border bg-background text-foreground/70"><I className="size-5" /></div>
        <h2 className="flex-1 text-lg font-bold tracking-tight">{title}</h2>
        {badge}
      </div>
      <div className="divide-y">{children}</div>
    </Card>
  );
}

// 整張卡片關著沒在用：收成一列
function FoldCard({ name, off, children }: { name: string; off: boolean; children: ReactNode }) {
  const [folded] = useState(off);
  if (!folded) return <>{children}</>;
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-2 rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:px-5 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 shrink-0 transition-transform group-open:rotate-90" />
        <span className="flex-1">沒在用的功能：{name}</span>
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

// 一列設定：左邊說明，右邊控制項
function SRow({ label, hint, children, wrap }: { label: ReactNode; hint?: ReactNode; children?: ReactNode; wrap?: boolean }) {
  return (
    <div className={cn("flex items-center gap-3 px-4 py-3.5 sm:px-5", wrap && "flex-wrap")}>
      <div className={cn("min-w-0 flex-1", wrap && "basis-56")}>
        <div className="font-medium leading-snug">{label}</div>
        {hint && <div className="text-sm leading-relaxed text-muted-foreground">{hint}</div>}
      </div>
      {children}
    </div>
  );
}

// 點了會打開別的畫面的一列
function LinkRow({ label, hint, onClick, href }: { label: ReactNode; hint?: ReactNode; onClick?: () => void; href?: string }) {
  const cls = "flex w-full items-center gap-3 px-4 py-3.5 text-left transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none active:bg-muted sm:px-5";
  const inner = (
    <>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 font-medium leading-snug">{label}</div>
        {hint && <div className="text-sm leading-relaxed text-muted-foreground">{hint}</div>}
      </div>
      <ChevronRight className="size-5 shrink-0 text-muted-foreground" />
    </>
  );
  return href ? <a href={href} className={cls}>{inner}</a> : <button onClick={onClick} className={cls}>{inner}</button>;
}

const put = async (body: object, ok?: string) => {
  try {
    await api("PUT", "/api/settings", body);
    if (ok) toast.success(ok);
  } catch (e) {
    toast.error("沒有成功", { description: (e as Error).message });
  }
};

// Wi-Fi 加密方式（插座回報的 key_type）
const keyName = (k: number) => ["沒有加密", "WEP", "WPA", "WPA2"][k] ?? (k > 3 ? "WPA2 以上" : "—");

// 每台插座（不是每個孔）的網路、韌體狀況，以及和大多數不一樣的地方
function netReport(s: HubState) {
  const devices = new Map<string, { net: NonNullable<HubState["plugs"][number]["net"]>; names: string[] }>();
  for (const p of s.plugs) {
    if (!p.net || !p.online) continue;
    const k = p.device || p.id;
    if (!devices.has(k)) devices.set(k, { net: p.net, names: [] });
    devices.get(k)!.names.push(p.name);
  }
  const count: Record<string, number> = {};
  for (const d of devices.values()) if (d.net.ssid) count[d.net.ssid] = (count[d.net.ssid] || 0) + 1;
  const main = Object.entries(count).sort((a, b) => b[1] - a[1])[0]?.[0];
  const ssids = s.router?.ssids || [];
  const issues: { label: string; text: string }[] = [];
  for (const d of devices.values()) {
    const label = d.names.length > 1 ? `${d.net.model || "排插"}（${d.names.join("、")}）` : d.names.join("、");
    const sameRouter = !!main && !!d.net.ssid && [main, d.net.ssid].every((x) => ssids.includes(x));
    if (main && d.net.ssid && d.net.ssid !== main && !sameRouter) issues.push({ label, text: `連到另一個 Wi-Fi「${d.net.ssid}」，其他裝置都在「${main}」` });
    const routerSsid = !!d.net.ssid && ssids.includes(d.net.ssid);
    if (d.net.key_type != null && d.net.key_type < 3 && !routerSsid) issues.push({ label, text: `Wi-Fi 加密是 ${keyName(d.net.key_type)}，比較容易被破解，建議改用 WPA2 以上` });
    if ((d.net.fw_updates || []).length) issues.push({ label, text: `有新韌體 ${d.net.fw_updates![0].version || ""}` });
  }
  const fwUnknown = [...devices.values()].some((d) => d.net.fw_check === "unavailable");
  return { main, devices: devices.size, issues, fwUnknown };
}

// 新款插座的 TP-Link 帳號密碼：只存在樹莓派上，只送給家裡的插座
interface KasaAuthInfo { set: boolean; username: string; broken: boolean; need: { host: string; model: string }[] }
function KasaAuthSheet({ open, onClose, info, onInfo }: { open: boolean; onClose: () => void; info: KasaAuthInfo | null; onInfo: (v: KasaAuthInfo) => void }) {
  const [user, setUser] = useState("");
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const put = async (body: { username: string; password: string }, ok: string) => {
    setBusy(true);
    try {
      const r = await api<KasaAuthInfo>("PUT", "/api/kasa/auth", body);
      onInfo(r);
      setPw("");
      toast.success(r.need.length && body.username ? "已儲存，但還有插座連不上" : ok, r.need.length && body.username ? { description: "帳號或密碼可能不對，或那個插座登記在別的帳號" } : undefined);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet open={open} onOpenChange={(v) => !v && onClose()} title="新款插座的帳號密碼" description={info?.set ? `已設定・${info.username}` : "還沒設定"} icon={<KeyRound />} wide
      aside={info?.set ? <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">已設定</Badge> : undefined}>
      <div className="space-y-4">
        <p className="text-sm leading-relaxed text-muted-foreground">比較新的插座（例如 EP25、Tapo 系列）在家裡的網路也要用 TP-Link 帳號登入才能控制。舊款（HS103、HS105、KP303…）不用，沒有新款插座就不必填。</p>
        {info?.broken && <p className="rounded-lg bg-orange-100 px-3 py-2 text-sm text-orange-900 dark:bg-orange-500/15 dark:text-orange-200">存著的密碼解不開（金鑰換過）：請重新輸入一次。</p>}
        {!!info?.need.length && (
          <div className="rounded-lg bg-orange-100 px-3 py-2 text-sm text-orange-900 dark:bg-orange-500/15 dark:text-orange-200">
            找到 {info.need.length} 個要帳號密碼才連得上的插座：{info.need.map((x) => `${x.model || "插座"}（${x.host}）`).join("、")}。{info.set ? "現在的帳號密碼它不接受。" : "填好下面的帳號密碼就會接上。"}
          </div>
        )}
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (user.trim() && pw) put({ username: user.trim(), password: pw }, "已儲存，正在重新找插座"); }}>
          <Label htmlFor="kasa-user">TP-Link 帳號（Email）</Label>
          <Input id="kasa-user" type="email" autoCapitalize="off" autoComplete="off" spellCheck={false} className="h-12" value={user} onChange={(e) => setUser(e.target.value)} placeholder={info?.set ? `要換帳號才填（現在是 ${info.username}）` : "Kasa App 登入用的 Email"} />
          <Label htmlFor="kasa-pw">密碼</Label>
          <Input id="kasa-pw" type="password" autoComplete="new-password" className="h-12" value={pw} onChange={(e) => setPw(e.target.value)} />
          <div className="flex flex-wrap gap-2 pt-1">
            <Button type="submit" variant="outline" className="h-11" disabled={busy || !user.trim() || !pw}>{busy && <Loader2 className="animate-spin" />}儲存</Button>
            {info?.set && <Button type="button" variant="ghost" className="h-11 text-destructive hover:bg-destructive/10 hover:text-destructive" disabled={busy} onClick={() => put({ username: "", password: "" }, "已移除帳號密碼")}>移除</Button>}
          </div>
        </form>
        <p className="text-xs leading-relaxed text-muted-foreground">帳號密碼只存在樹莓派上（密碼加密後才存），不會再傳回瀏覽器。登入是直接對家裡的插座做的，不會把密碼送到 TP-Link 的伺服器。</p>
      </div>
    </Sheet>
  );
}

// 手機通知：LINE 官方的 Messaging API（自己的機器人；權杖只存在樹莓派上）
function LineSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { state } = useHub();
  const n = state?.notify;
  const [v, setV] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "test" | "del">("");
  const [use, setUse] = useState<{ used?: number | null; limit?: number | null; error?: string } | null>(null);
  const on = !!n?.line;
  useEffect(() => {
    if (!on) return setUse(null);
    api<{ used?: number | null; limit?: number | null; error?: string }>("GET", "/api/notify/usage").then(setUse).catch(() => setUse(null));
  }, [on, n?.name]);
  const run = async (what: "save" | "test" | "del", fn: () => Promise<unknown>, ok: string) => {
    setBusy(what);
    try {
      await fn();
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy("");
    }
  };
  return (
    <Sheet
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title="手機通知（LINE）"
      description={on ? n?.name || "已設定" : "還沒設定"}
      icon={<MessageCircle />}
      wide
      aside={on ? <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">已設定</Badge> : undefined}
    >
    <div className="space-y-3">
      <div>
        <div className="leading-relaxed text-muted-foreground">
          {on
            ? `定時關閉、插座斷線、垃圾車快到時，會用 LINE 傳訊息給加了這個機器人好友的人。${use?.used != null ? `這個月已經傳 ${use.used} 則${use.limit ? `（免費上限 ${use.limit} 則，每個好友各算一則）` : ""}。` : ""}`
            : "不用另外裝 App：建一個自己的 LINE 機器人，通知會像一般訊息出現在 LINE。"}
        </div>
        {(n?.error || use?.error) && <div role="alert" className="mt-1 text-sm text-destructive">上次沒送出去：{n?.error || use?.error}</div>}
      </div>
      {!on && (
        <ol className="list-decimal space-y-2 rounded-xl border bg-muted/40 py-3 pr-4 pl-9 leading-relaxed">
          <li>到 <a className="font-medium text-primary underline-offset-4 hover:underline" href="https://manager.line.biz/" target="_blank" rel="noreferrer">LINE 官方帳號管理頁</a> 用自己的 LINE 登入，建立一個官方帳號（免費，名稱例如「我家」）。</li>
          <li>在那個帳號的「設定 → Messaging API」按「啟用 Messaging API」。同一頁的「回應設定」把自動回應訊息關掉。</li>
          <li>到 <a className="font-medium text-primary underline-offset-4 hover:underline" href="https://developers.line.biz/console/" target="_blank" rel="noreferrer">LINE Developers</a> 點進這個帳號，在「Messaging API」分頁最下面按 Issue，複製 Channel access token 貼到下面。</li>
          <li>用手機 LINE 掃同一頁的 QR code，加這個機器人好友。家人也加的話，他們也會收到。</li>
        </ol>
      )}
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!v.trim()) return;
          run("save", async () => { await api("PUT", "/api/notify", { line_token: v.trim() }); setV(""); }, "已儲存，按「測試」傳一則看看");
        }}
      >
        <Input
          value={v}
          onChange={(e) => setV(e.target.value)}
          placeholder={on ? "要換新的權杖才填" : "貼上 Channel access token"}
          type="password"
          autoCapitalize="off"
          autoComplete="off"
          spellCheck={false}
          aria-label="LINE Channel access token"
          className="h-12 min-w-0 flex-1 basis-full sm:basis-48"
        />
        <Button type="submit" variant="outline" className="h-11" disabled={!!busy || !v.trim()}>{busy === "save" && <Loader2 className="animate-spin" />}儲存</Button>
        {on && (
          <Button type="button" variant="outline" className="h-11" disabled={!!busy} onClick={() => run("test", () => api("POST", "/api/test-notify"), "已傳出測試訊息，看一下 LINE")}>
            {busy === "test" ? <Loader2 className="animate-spin" /> : <Bell />}測試
          </Button>
        )}
        {on && (
          <Button type="button" variant="ghost" className="h-11 text-destructive hover:bg-destructive/10 hover:text-destructive" disabled={!!busy} onClick={() => run("del", () => api("PUT", "/api/notify", { line_token: "" }), "已移除 LINE 通知")}>
            移除
          </Button>
        )}
      </form>
      <p className="text-xs leading-relaxed text-muted-foreground">權杖只存在樹莓派上，不會再傳回瀏覽器。通知的內容（例如「客廳燈 時間到，已經關閉」）會經過 LINE 的伺服器。</p>
    </div>
    </Sheet>
  );
}

function ReportPreview({ url, title, empty }: { url: string; title: string; empty: string }) {
  const [text, setText] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <Button
        variant="outline"
        size="sm"
        onClick={async () => {
          setText(null);
          setOpen(true);
          try {
            const r = await api<{ text: string }>("GET", url);
            setText(r.text || empty);
          } catch (e) {
            setText(`讀不到：${(e as Error).message}`);
          }
        }}
      >
        預覽
      </Button>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}（預覽）</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="max-h-[60vh] overflow-y-auto leading-relaxed whitespace-pre-wrap text-foreground">{text ?? <Loader2 className="mx-auto my-6 size-6 animate-spin text-muted-foreground" />}</div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter><AlertDialogAction>好</AlertDialogAction></AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function AskCard() {
  const { state } = useHub();
  const ask = useAsk();
  const st = state?.assistant;
  const [keyOpen, setKeyOpen] = useState(false);
  if (!st) return null;
  const setA = async (body: object, ok: string) => {
    try {
      await api("PUT", "/api/assistant", body);
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    }
  };
  return (
    <SCard id="s-ask" icon={MessageSquareText} title="問家裡（Claude）" badge={<Badge variant={st.configured ? "default" : "secondary"} className={cn(st.configured && "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300")}>{st.configured ? "已設定" : "還沒設定"}</Badge>}>
      <SRow label="打字或說話控制家裡" hint="例如「客廳的燈都關掉」「這個月哪個最耗電」">
        <Button variant="outline" onClick={ask.open}><MessageSquareText />打開</Button>
      </SRow>
      {st.configured ? (
        <>
          <SRow wrap label="模型" hint="Opus 比較聰明；Haiku 便宜很多，簡單的開關、查詢夠用">
            <Select value={st.model} onValueChange={(v) => setA({ model: v }, "已換模型")}>
              <SelectTrigger className="w-56 bg-background" aria-label="模型"><SelectValue /></SelectTrigger>
              <SelectContent>{st.models.map((m) => <SelectItem key={m.id} value={m.id}>{m.name}</SelectItem>)}</SelectContent>
            </Select>
          </SRow>
          <SRow label="本月費用" hint={`${st.month_count} 次・估算，實際以 Anthropic 帳單為準`}>
            <span className="text-right font-semibold tabular-nums">{fmtUsd(st.month_usd)}</span>
          </SRow>
          <SRow wrap label="每月上限" hint="到了就先停用到下個月；家裡 Wi-Fi 上的人都能用，建議設上限">
            <Select value={String(+st.cap)} onValueChange={(v) => setA({ cap: +v }, "已更新上限")}>
              <SelectTrigger className="w-56 bg-background" aria-label="每月上限"><SelectValue /></SelectTrigger>
              <SelectContent>{[1, 3, 5, 10, 20, 50, 0].map((c) => <SelectItem key={c} value={String(c)}>{c ? `US$${c}（約 NT$${c * 32}）` : "不限"}</SelectItem>)}</SelectContent>
            </Select>
          </SRow>
          <SRow label="API 金鑰" hint="只存在樹莓派上">
            <AlertDialog>
              <AlertDialogTrigger asChild><Button variant="outline" className="text-destructive hover:text-destructive">刪除</Button></AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>刪除 API 金鑰？</AlertDialogTitle>
                  <AlertDialogDescription>刪除後就不能用「問家裡」，要再貼一次金鑰。</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>取消</AlertDialogCancel>
                  <AlertDialogAction variant="destructive" onClick={() => setA({ key: "" }, "已刪除金鑰")}>刪除</AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </SRow>
        </>
      ) : (
        <>
          <LinkRow label="API 金鑰" hint="還沒設定・貼上 Anthropic 的金鑰才能用" onClick={() => setKeyOpen(true)} />
          <Sheet open={keyOpen} onOpenChange={setKeyOpen} title="問家裡的 API 金鑰" description="只存在樹莓派上" icon={<KeyRound />} wide>
            <AskSetup />
          </Sheet>
        </>
      )}
      {st.configured && <ClaudeVisionRows />}
      {st.configured && <PatrolRows />}
    </SCard>
  );
}

function GoogleCard() {
  const { state } = useHub();
  const m = state?.matter;
  const admin = (
    <SRow wrap label="Matterbridge 管理頁" hint="進階：看紀錄、重設配對。只能從這裡點進去">
      <Button variant="outline" asChild><a href="/matterbridge" target="_blank" rel="noopener"><ExternalLink />打開</a></Button>
    </SRow>
  );
  const P = ({ children }: { children: ReactNode }) => <div className="px-4 py-3.5 leading-relaxed text-muted-foreground sm:px-5">{children}</div>;
  if (!m || !m.running)
    return (
      <SCard id="s-google" icon={Mic} title="Google Home" badge={<Badge variant="secondary">沒有在執行</Badge>}>
        <P>用 Google Home 語音或 App 控制插座（Matter，不經過 TP-Link 雲端）。要先在樹莓派上啟動串接：<code className="mt-1 block rounded bg-muted px-2 py-1 text-sm text-foreground">cd app &amp;&amp; docker compose up -d matterbridge</code></P>
      </SCard>
    );
  if (m.commissioned) {
    const names = [...new Set(m.fabrics.map((f) => f.vendor))];
    const on = state?.settings.matter_scenes !== false;
    return (
      <SCard id="s-google" icon={Mic} title="Google Home" badge={<Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">已連上</Badge>}>
        <P>
          {m.plugs} 個插座已加入{names.join("、") || "Google Home"}。可以說「Hey Google，關掉{state?.plugs[0]?.name || "立燈"}」。
          <details className="mt-1 text-sm">
            <summary className="cursor-pointer py-1 font-medium text-foreground">改名稱、加到 Apple 家庭或 Alexa</summary>
            名稱和房間在 Google Home App 裡設定。要再加到 Apple 家庭或 Alexa：在 Google Home 打開任一個插座 → 設定 →「連結的 Matter 應用程式與服務」。
          </details>
        </P>
        <SRow label="情境也放到 Google Home" hint={`每個情境變成一個開關，說「Hey Google，打開${state?.scenes[0]?.name || "出門"}」就執行；執行完會自己變回關`}>
          <Switch checked={on} onCheckedChange={(v) => put({ matter_scenes: v }, v ? "情境已放到 Google Home" : "情境已從 Google Home 拿掉")} aria-label="情境也放到 Google Home" />
        </SRow>
        {admin}
      </SCard>
    );
  }
  const code = m.manual_code.replace(/^(\d{4})(\d{3})(\d{4})$/, "$1-$2-$3");
  return (
    <SCard id="s-google" icon={Mic} title="Google Home" badge={<Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">等待配對</Badge>}>
      <div className="space-y-4 px-4 py-4 sm:px-5">
        <p className="leading-relaxed text-muted-foreground">用 Google Home 語音或 App 控制插座，不經過 TP-Link 雲端。需要家裡有 Nest 音箱、Nest Hub 或 Google TV。</p>
        <div className="flex flex-wrap items-center gap-5">
          <img src={`/api/matter/qr.svg?c=${encodeURIComponent(m.manual_code)}`} alt="配對 QR code" className="size-40 rounded-lg border bg-white p-2" />
          <div><div className="text-sm text-muted-foreground">或輸入配對碼</div><div className="text-2xl font-bold tracking-wider tabular-nums">{code}</div></div>
        </div>
        <ol className="list-decimal space-y-1 pl-5 leading-relaxed">
          <li>打開 <b>Google Home</b> App →「＋」→「裝置」→「新裝置」→ 選家庭</li>
          <li>選「<b>Matter 裝置</b>」，掃上面的 QR code（或輸入配對碼）</li>
          <li>出現「未經認證的裝置」時選「<b>仍要繼續</b>」</li>
          <li>{m.plugs} 個插座會一次加進來，再把它們分到房間</li>
        </ol>
        <p className="text-sm text-muted-foreground">配對的手機要和樹莓派在同一個 Wi-Fi。</p>
      </div>
      {admin}
    </SCard>
  );
}

function NetCheck({ s }: { s: HubState }) {
  const r = netReport(s);
  if (!r.devices) return null;
  const ok = !r.issues.length;
  const t = s.now;
  const evs = (s.net_events || []).filter((e) => (!e.kind || e.kind === "wifi") && (!e.end || t - e.end < 7 * 86400)).reverse();
  return (
    <div className="flex gap-3 px-4 py-3.5 sm:px-5">
      <div className="min-w-0 flex-1 space-y-2">
        <div>
          <div className="font-medium">網路與韌體檢查</div>
          <div className="text-sm leading-relaxed text-muted-foreground">
            {ok ? `${r.devices} 台插座都連在「${r.main || ""}」，加密 WPA2，韌體${r.fwUnknown ? "無法檢查（已斷開 TP-Link 雲端）" : "都是最新"}` : `${r.issues.length} 個地方要注意`}
          </div>
        </div>
        {r.issues.map((i, k) => (
          <div key={k} className="flex gap-2 text-sm leading-relaxed text-orange-700 dark:text-orange-400"><AlertCircle className="mt-0.5 size-4 shrink-0" /><span><b>{i.label}</b>：{i.text}</span></div>
        ))}
        {evs.map((e, k) => {
          const d = new Date(e.start * 1000);
          const at = `${d.getMonth() + 1}/${d.getDate()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
          const I = e.end ? Wifi : WifiOff;
          return (
            <div key={k} className={cn("flex gap-2 text-sm leading-relaxed", e.end ? "text-muted-foreground" : "text-orange-700 dark:text-orange-400")}>
              <I className="mt-0.5 size-4 shrink-0" />
              <span>
                <b>「{e.ssid}」</b>：
                {e.end
                  ? `${at} 斷了大約 ${Math.max(1, Math.round((e.end - e.start) / 60))} 分鐘，${e.devices} 台插座同時連不上，多半是路由器重開或當機`
                  : `從 ${at} 開始，${e.devices} 台插座同時連不上，可能是路由器的問題`}
              </span>
            </div>
          );
        })}
      </div>
      {ok && <CheckCircle2 className="size-6 shrink-0 text-emerald-600" aria-label="都正常" />}
    </div>
  );
}


const when = (t: number) => {
  const d = new Date(t * 1000);
  return `${d.getMonth() + 1}/${d.getDate()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
};

// 配對碼：給新裝置輸入，10 分鐘有效
function NewCode() {
  const [code, setCode] = useState<{ code: string; until: number } | null>(null);
  const [, tick] = useState(0);
  useEffect(() => {
    if (!code) return;
    const t = setInterval(() => {
      tick((x) => x + 1);
      if (Date.now() > code.until) setCode(null);
    }, 1000);
    return () => clearInterval(t);
  }, [code]);
  if (!code)
    return (
      <Button
        variant="outline"
        onClick={async () => {
          try {
            const r = await api<{ code: string; expires_in: number }>("POST", "/api/auth/code");
            setCode({ code: r.code, until: Date.now() + r.expires_in * 1000 });
          } catch (e) {
            toast.error("沒有成功", { description: (e as Error).message });
          }
        }}
      >
        <Plus />新增裝置
      </Button>
    );
  const left = Math.max(0, Math.round((code.until - Date.now()) / 1000));
  return (
    <div className="text-right">
      <div className="font-mono text-2xl font-bold tracking-[0.25em] tabular-nums" aria-label={`配對碼 ${code.code.split("").join(" ")}`}>{code.code}</div>
      <div className="text-xs text-muted-foreground">{Math.floor(left / 60)}:{pad2(left % 60)} 內在新裝置輸入</div>
    </div>
  );
}

// 安全連線（HTTPS）：樹莓派自己當憑證機構；每台要用鏡頭、麥克風的裝置裝一次根憑證
interface TlsInfo { ready: boolean; port: number; secure: boolean; fingerprint?: string; until?: string; ca_until?: string; ips?: string[]; names?: string[]; error?: string }
const TLS_STEPS: [string, string[]][] = [
  ["Windows 電腦", ["按上面的「下載憑證」", "在下載的檔案上點兩下 →「安裝憑證」→ 存放位置選「目前使用者」", "選「將所有憑證放入以下的存放區」→「瀏覽」→「受信任的根憑證授權單位」→ 完成", "關掉瀏覽器再打開，用下面的 https 網址"]],
  ["Mac", ["按「下載憑證」，點兩下下載的檔案，加到「系統」鑰匙圈", "在「鑰匙圈存取」裡找到「家庭中控 本機憑證」，點兩下 →「信任」→ 使用此憑證時選「永遠信任」", "關掉瀏覽器再打開，用下面的 https 網址"]],
  ["iPhone、iPad", ["用 Safari 打開這一頁，按「下載憑證」→「允許」", "到「設定 → 一般 → VPN 與裝置管理」安裝「家庭中控 本機憑證」", "再到「設定 → 一般 → 關於本機 → 憑證信任設定」，把它打開", "用下面的 https 網址"]],
  ["Android", ["按「下載憑證」", "到「設定 → 安全性 → 加密與憑證 → 安裝憑證 → CA 憑證」，選剛下載的檔案（各廠牌位置稍有不同）", "用下面的 https 網址"]],
];

function TlsCard() {
  const [info, setInfo] = useState<TlsInfo | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { api<TlsInfo>("GET", "/api/tls").then(setInfo).catch(() => {}); }, []);
  if (!info) return null;
  const url = `https://${location.hostname}:${info.port}${location.pathname}${location.hash}`;
  return (
    <SCard id="s-tls" icon={Lock} title="安全連線（HTTPS）" badge={info.secure ? <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">現在是 HTTPS</Badge> : undefined}>
      <p className="px-4 pt-3 text-sm leading-relaxed text-muted-foreground sm:px-5">
        瀏覽器只在 HTTPS 下讓網頁用鏡頭、麥克風。樹莓派做了一張家裡專用的憑證，每台要用的電腦、手機裝一次就好；沒裝的照常用原本的網址，不受影響。
      </p>
      {!info.ready ? (
        <p className="px-4 py-3 text-sm text-red-600 sm:px-5 dark:text-red-400">HTTPS 還沒準備好{info.error ? `：${info.error}` : "（重新啟動後會自動產生憑證）"}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-4 py-3 sm:px-5">
            <Button asChild><a href="/api/tls/ca.crt" download="homecontrol-ca.crt"><Download />下載憑證</a></Button>
            {!info.secure && <Button variant="outline" asChild><a href={url}><Lock />改用 HTTPS 打開</a></Button>}
          </div>
          <div className="px-4 pb-1 sm:px-5">
            {TLS_STEPS.map(([os, steps]) => (
              <div key={os} className="border-t first:border-t-0">
                <button className="flex w-full items-center justify-between py-2.5 text-left font-medium" aria-expanded={open === os} onClick={() => setOpen(open === os ? null : os)}>
                  {os}<ChevronRight className={cn("size-4 text-muted-foreground transition-transform", open === os && "rotate-90")} />
                </button>
                {open === os && <ol className="mb-3 list-decimal space-y-1 pl-5 text-sm leading-relaxed">{steps.map((x) => <li key={x}>{x}</li>)}</ol>}
              </div>
            ))}
          </div>
          <div className="space-y-1 px-4 py-3 text-sm sm:px-5">
            <div><span className="text-muted-foreground">HTTPS 網址：</span><span className="font-mono">https://{location.hostname}:{info.port}</span></div>
            <div><span className="text-muted-foreground">包含的位址：</span>{[...(info.ips || []), ...(info.names || [])].join("、")}</div>
            <div><span className="text-muted-foreground">伺服器憑證到：</span>{info.until}（到期前會自動換新，不用重裝）・根憑證到 {info.ca_until}</div>
            <div className="break-all"><span className="text-muted-foreground">根憑證指紋（SHA-256，安裝時可以對照）：</span><span className="font-mono text-xs">{info.fingerprint}</span></div>
            <p className="pt-1 text-xs text-muted-foreground">Firefox 用自己的憑證清單：到「設定 → 隱私權與安全性 → 憑證 → 檢視憑證 → 憑證機構 → 匯入」。根憑證的私鑰只在樹莓派上，不會傳出去。</p>
          </div>
        </>
      )}
    </SCard>
  );
}

// 只影響「現在這台裝置」的設定：標出來；沒標的都是全家共用
const Here = () => <Badge variant="secondary" className="ml-1.5 align-middle font-normal">這台</Badge>;

// 進階：少用的收起來；網址指到裡面的卡片（#settings/s-tls）時自己打開
function Advanced({ hint, ids, children }: { hint: string; ids: string[]; children: ReactNode }) {
  const key = ids.join(" ");
  const [open, setOpen] = useState(() => key.split(" ").some((id) => location.hash.includes(id)));
  useEffect(() => {
    const on = () => { if (key.split(" ").some((id) => location.hash.includes(id))) setOpen(true); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, [key]);
  return (
    <>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-3 rounded-xl border bg-card px-4 py-3 text-left transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:px-5">
        <span className="min-w-0 flex-1"><span className="block font-medium">進階</span><span className="block text-sm text-muted-foreground">{hint}</span></span>
        <ChevronRight className={cn("size-5 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
      </button>
      {open && children}
    </>
  );
}

// 掃不了 QR code 時的加入方式：備用配對碼、家裡 Wi-Fi 自動認得
function AccessCard() {
  const [trusted, setTrusted] = useState<{ mac: string; name: string; online: boolean; current: boolean }[]>([]);
  useEffect(() => {
    api<{ trusted?: { mac: string; name: string; online: boolean; current: boolean }[] }>("GET", "/api/auth/devices").then((r) => setTrusted(r.trusted || [])).catch(() => {});
  }, []);
  return (
    <SCard id="s-pair" icon={KeyRound} title="其他加入方式">
      <SRow wrap label="配對碼（備用）" hint="平常用上面「加一台」的 QR code。掃不了的時候才用這個：只能在家用，10 分鐘有效">
        <NewCode />
      </SRow>
      <SRow
        wrap
        label="自動認得的裝置"
        hint={trusted.length
          ? `${trusted.map((t) => t.name + (t.current ? "（這台）" : "")).join("、")}・不用配對`
          : "家人的手機在「網路裝置 → 誰在家」登記後就自動認得；家裡的平板在網路裝置裡打開「不用配對」"}
      >
        <Button variant="outline" asChild><a href="#net">網路裝置</a></Button>
      </SRow>
    </SCard>
  );
}

function SystemCard({ s }: { s: HubState }) {
  const { connected } = useHub();
  const [backing, setBacking] = useState(false);
  const b = s.backup;
  const backupHint = !b?.configured
    ? "沒有設定備份資料夾（見 app/docker-compose.yml）"
    : b.ok === false
      ? `上次失敗：${b.error}`
      : `每天 03:30 備份到 ${b.dir}・${b.latest ? `最新 ${b.latest.replace(/^plughub-|\.tar\.gz$/g, "")}` : "還沒有備份"}・共 ${b.count} 份`;
  return (
    <SCard id="s-sys" icon={Archive} title="系統與備份" badge={s.app_version ? <Badge variant="secondary" className="font-mono">{s.app_version}</Badge> : undefined}>
      <SRow
        wrap
        label={<span className="flex items-center gap-2">自動備份{b?.ok === false && <Badge className="bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300">失敗</Badge>}</span>}
        hint={backupHint}
      >
        <Button
          variant="outline"
          disabled={backing || !b?.configured || b?.busy}
          onClick={async () => {
            setBacking(true);
            try {
              await api("POST", "/api/backup");
              toast.success("備份好了");
            } catch (e) {
              toast.error("備份失敗", { description: (e as Error).message });
            } finally {
              setBacking(false);
            }
          }}
        >
          {backing ? <Loader2 className="animate-spin" /> : <Archive />}現在備份
        </Button>
      </SRow>
      {b?.ok && b.at && <SRow label="上次備份" hint={`${when(b.at)}・${b.file}・${Math.round((b.size || 0) / 1024)} KB${b.verified ? "・已確認能還原" : ""}`} />}
      <SRow label="連線" hint={connected ? "這台裝置和樹莓派連線正常" : "連不上樹莓派，重新連線中"}>
        <span className={cn("size-3 rounded-full", connected ? "bg-emerald-500" : "animate-pulse bg-amber-500")} aria-hidden />
      </SRow>
    </SCard>
  );
}

// 設定進度：還沒設定完的功能
function SetupCard() {
  const s = useSetup();
  if (!s.items) return null;
  return (
    <SCard id="s-setup" icon={ListChecks} title="設定進度" badge={<Badge variant="secondary" className="tabular-nums">{s.done}/{s.total}</Badge>}>
      <SetupList s={s} />
    </SCard>
  );
}

// 攝影機：搬到主選單的「攝影機」頁
function CameraLinkCard() {
  return (
    <SCard id="s-cam" icon={Cctv} title="攝影機">
      <LinkRow label="攝影機和認臉" hint="即時畫面、每台要幫我做什麼、紀錄，都在「攝影機」頁；誰可以看在「裝置與權限」" href="#cameras" />
      <NightEnhanceRow />
      <RecordingRows />
    </SCard>
  );
}

// 自動化：回家自動開、晚安、停電恢復＋其他頁面的自動化捷徑
function AutoCards({ s }: { s: HubState }) {
  return (
    <>
      <SCard id="s-arrive" icon={House} title="回家自動開">
        <ArriveRules s={s} />
      </SCard>
      <FoldCard name="晚安檢查" off={(s.settings.goodnight as { mode?: string } | undefined)?.mode === "none"}><GoodnightCard s={s} /></FoldCard>
      <SCard id="s-auto" icon={CalendarClock} title="其他自動化">
        <SRow label="停電後恢復插座" hint="停電回來，插座開關跟停電前不一樣就改回來（6 小時內）；高風險電器不會自動打開">
          <Switch checked={s.settings.power_restore !== false} onCheckedChange={(v) => put({ power_restore: v }, v ? "停電後會恢復插座" : "停電後不自動恢復")} aria-label="停電後恢復插座" />
        </SRow>
        <LinkRow label="排程" hint="幾點開、幾點關，在「排程」頁" href="#schedule" />
        <LinkRow label="動靜自動化" hint="房間有人就開、沒人就關，在「地圖」頁的「動靜」" href="#map" />
        <LinkRow label="攝影機的自動化" hint="沒人自動關燈、很久沒動提醒、聽到警報…每台攝影機各自設，在「攝影機」頁" href="#cameras" />
      </SCard>
    </>
  );
}

// 裝置與權限：一台裝置一列（同一台的配對記錄、網址那一筆、MAC 由後端合成一台），三個權限並排：
// 在家不用配對、在外面用（要通行金鑰）、看攝影機。加裝置只有一個入口：產生 QR code。
// 通行金鑰綁在網址上，所以用 IP 開的頁面要先換到網址才能設定這台。
interface RemoteInfo {
  on: boolean;
  host: string | null;
  router_read: boolean;
  forward: { ext: string; ip: string; port: string } | null;
  url: string | null;
  https_port: number;
  cert_ok: boolean;
  cert_until: string | null;
  public: { issuer: string; until: string } | null;
}

interface PasskeyInfo {
  hours: number;
  choices: number[];
  supported: boolean;
  keys: { id: string; name: string; created: number; last_used: number | null }[];
  host: string | null;
  here: boolean;
}

interface UDevice {
  id: string; name: string; owner: string | null; ids: string[]; current: boolean; paired: boolean;
  records: { id: string; created: number | null; last_seen: number | null; url: boolean }[];
  auto: boolean; auto_fixed: boolean; mac: boolean;
  remote: boolean; key: boolean; pk_left: number; push: boolean; boot: boolean; outside: string | null;
  last_remote: { t: number; ip: string } | null;
  view: boolean; created: number | null; last_seen: number | null;
}
interface DevicesInfo { devices: UDevice[]; can_view: boolean; viewers: number }

const leftText = (s: number) => (s >= 86400 ? `${Math.ceil(s / 86400)} 天` : s >= 3600 ? `${Math.ceil(s / 3600)} 小時` : `${Math.max(1, Math.ceil(s / 60))} 分鐘`);
const OK_BG = "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300";
const WARN_BG = "bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300";

type DevState = "ok" | "todo" | "home";
const devState = (d: UDevice): DevState => (!d.remote ? "home" : d.key ? "ok" : "todo");
const PILL: Record<DevState, [string, string]> = {
  ok: ["外面可以用", OK_BG],
  todo: ["還差一步", WARN_BG],
  home: ["只在家", "bg-muted text-muted-foreground"],
};
const keyText = (d: UDevice) => (!d.key ? "還差通行金鑰" : d.pk_left ? `指紋還有 ${leftText(d.pk_left)}` : "下次要按指紋");

function Check({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <span className="flex items-start gap-1.5 text-sm">
      <span aria-hidden className={cn("font-bold", ok ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400")}>{ok ? "✓" : "○"}</span>
      <span>{children}<span className="sr-only">{ok ? "：好了" : "：還沒"}</span></span>
    </span>
  );
}

function OwnerTag({ d }: { d: UDevice }) {
  return d.owner ? <span className="ml-1.5 rounded-full bg-muted px-2 py-0.5 text-xs font-normal text-muted-foreground">{d.owner}</span> : null;
}

function RenameBox({ d, onDone }: { d: UDevice; onDone: () => void }) {
  const [name, setName] = useState(d.name);
  const [busy, setBusy] = useState(false);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const n = name.trim();
    if (!n || n === d.name) return;
    setBusy(true);
    try {
      await api("PATCH", `/api/devices/${encodeURIComponent(d.id)}`, { name: n });
      toast.success(`改名成「${n}」`);
      onDone();
    } catch (err) {
      toast.error("沒有成功", { description: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="flex flex-wrap items-center gap-2" onSubmit={save}>
      <Label htmlFor={`name-${d.id}`} className="text-sm text-muted-foreground">名字</Label>
      <Input id={`name-${d.id}`} className="h-9 min-w-0 flex-1 basis-40" maxLength={34} value={name} onChange={(e) => setName(e.target.value)} />
      <Button type="submit" variant="outline" size="sm" disabled={busy || !name.trim() || name.trim() === d.name}>改名</Button>
    </form>
  );
}

function DevicesCard() {
  const [info, setInfo] = useState<DevicesInfo | null>(null);
  const [r, setR] = useState<RemoteInfo | null>(null);
  const [p, setP] = useState<PasskeyInfo | null>(null);
  const [pushOn, setPushOn] = useState(false); // 這個瀏覽器的推播：伺服器記得、訂閱也還在
  const [pushCan, setPushCan] = useState(false);
  const [busy, setBusy] = useState("");
  const [open, setOpen] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showOld, setShowOld] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [mergeTo, setMergeTo] = useState("");
  const [adding, setAdding] = useState(false);
  const [invite, setInvite] = useState<{ url: string; qr: string; until: number } | null>(null);
  const [inv, setInv] = useState({ name: "", remote: true, view: false });
  const [loadErr, setLoadErr] = useState("");
  const load = () => Promise.all([
    api<DevicesInfo>("GET", "/api/devices").then((x) => { setInfo(x); setLoadErr(""); }).catch((e) => setLoadErr((e as Error).message || "讀不到")),
    api<RemoteInfo>("GET", "/api/remote").then(setR).catch(() => setR(null)),
    api<PasskeyInfo>("GET", "/api/passkeys").then(setP).catch(() => setP(null)),
    Promise.all([api<PushInfo>("GET", "/api/push"), pushHere().catch(() => false)])
      .then(([i, here]) => { setPushCan(i.can); setPushOn(i.on && here); }).catch(() => {}),
  ]);
  useEffect(() => { load(); }, []);
  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy("");
      setConfirm("");
    }
  };
  // 資料還沒回來：先把卡片畫出來（不要整頁空白）；讀不到就說原因
  if (!info)
    return (
      <SCard id="s-devices" icon={MonitorSmartphone} title="裝置與權限">
        {loadErr ? (
          <SRow label="讀不到裝置清單" hint={loadErr}><Button variant="outline" size="sm" onClick={() => { setLoadErr(""); load(); }}>再試一次</Button></SRow>
        ) : (
          <div className="space-y-3 px-4 py-4 sm:px-5" aria-busy="true" aria-label="載入中">
            <Skeleton className="h-24 w-full rounded-xl" />
            <Skeleton className="h-11 w-full rounded-xl" />
            <Skeleton className="h-11 w-full rounded-xl" />
            <Skeleton className="h-11 w-full rounded-xl" />
          </div>
        )}
      </SCard>
    );

  const devs = info.devices;
  const cur = devs.find((d) => d.current);
  const others = devs.filter((d) => !d.current);
  const old = (d: UDevice) => !d.remote && !d.view && !d.auto && !!d.last_seen && Date.now() / 1000 - d.last_seen > 30 * 86400;
  const shown = others.filter((d) => showOld || !old(d));
  const hidden = others.length - shown.length;
  const remoteOn = r?.on !== false;
  const base = r?.url || (p?.host ? `https://${p.host}` : "");
  const here = !!p?.here;
  const canKey = !!p?.supported && passkeySupported();
  const patch = (d: UDevice, body: object, done?: string) => run("patch", async () => {
    setInfo(await api<DevicesInfo>("PATCH", `/api/devices/${encodeURIComponent(d.id)}`, body));
    if (done) toast.success(done);
  });

  // 「設定好這台」：核准 → （用 IP 開的話先換到網址）→ 問通知權限 → 按指紋 → 推播備援。裝置金鑰會順便綁好
  const setup = () => run("setup", async () => {
    if (!cur) return;
    if (!here) {
      if (!base) throw new Error("路由器沒有開 DDNS：沒有網址就不能在外面用");
      if (!cur.remote) await api("PATCH", `/api/devices/${encodeURIComponent(cur.id)}`, { remote: true });
      const { token } = await api<{ token: string }>("POST", "/api/auth/handoff");
      location.href = `${base}/?handoff=${encodeURIComponent(token)}#settings/s-devices`;
      return;
    }
    if (!canKey) throw new Error("這個瀏覽器不支援通行金鑰，換用 Chrome 或 Safari 開");
    const wantPush = isMobile() && !pushOn && pushCan; // 推播以行動裝置為主：電腦不主動開
    const allowed = wantPush ? await askNotify() : false; // 通知權限要在按下去的這一刻問
    if (!cur.remote) await api("PATCH", `/api/devices/${encodeURIComponent(cur.id)}`, { remote: true });
    if (!cur.key) await registerPasskey();
    const why = wantPush ? await enablePushQuiet(allowed) : "";
    await load();
    toast.success("這台設定好了：在外面可以用指紋進來", {
      description: !wantPush ? (pushOn ? undefined : "推播以手機為主，這台電腦沒有開") : why ? `推播備援沒有打開（${why}），之後可以再按一次` : "推播備援也打開了",
    });
  });

  const curState = cur ? devState(cur) : null;
  const curPush = cur ? (here ? pushOn : cur.push) : false;
  const sw = (d: UDevice, key: "auto" | "remote" | "view") => {
    const label = { auto: "在家不用配對", remote: "在外面用", view: "看攝影機" }[key];
    const disabled = !!busy || (key === "auto" ? d.auto_fixed || !d.mac : key === "remote" ? !d.paired || !remoteOn : !info.can_view);
    return <Switch checked={d[key]} disabled={disabled} aria-label={`${d.name} ${label}`} onCheckedChange={(v) => patch(d, { [key]: v })} />;
  };
  const why = (d: UDevice, key: "auto" | "remote" | "view") =>
    key === "auto" ? (d.auto_fixed ? "家人的手機，在「誰在家」登記的" : !d.mac ? "要先在家連一次 Wi-Fi 才能設" : "連家裡 Wi-Fi 時自動認得")
      : key === "remote" ? (!d.paired ? "沒有配對過：先用 QR code 加一次" : !d.remote ? "沒有核准" : keyText(d))
        : !info.can_view ? "要由可以看攝影機的裝置來開" : "畫面、錄影、攝影機設定";
  const GRID = "xl:grid-cols-[1.6fr_5.5rem_1.7fr_5rem_1.1fr_6.5rem]";

  return (
    <SCard id="s-devices" icon={MonitorSmartphone} title="裝置與權限"
      badge={<Button size="sm" variant={adding ? "outline" : "default"} onClick={() => { setAdding((v) => !v); setInvite(null); }}><Plus />加一台</Button>}>
      <div className="space-y-5 px-4 py-4 sm:px-5">
        {/* 加一台裝置：新裝置掃 QR code 就配對好，權限在這裡先決定 */}
        {adding && (
          <section className="space-y-3 rounded-xl border p-3.5">
            <h3 className="font-semibold">加一台裝置</h3>
            {invite && invite.until > Date.now() ? (
              <div className="flex flex-wrap items-start gap-4">
                <img alt="邀請新裝置的 QR code" className="size-44 rounded-lg bg-white p-1" src={`data:image/svg+xml;utf8,${encodeURIComponent(invite.qr)}`} />
                <div className="min-w-0 flex-1 basis-56 space-y-2 text-sm leading-relaxed">
                  <p className="text-base font-medium">用新裝置的相機掃這個 QR code</p>
                  <p className="text-muted-foreground">打開後就配對好了{inv.remote && "，接著照畫面按「新增通行金鑰」"}。5 分鐘內有效、只能用一次。只給你自己信任的裝置掃。</p>
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" size="sm" onClick={() => navigator.clipboard?.writeText(invite.url).then(() => toast.success("複製了：貼到新裝置的瀏覽器打開"), () => toast.error("複製不了"))}>複製連結</Button>
                    <Button variant="ghost" size="sm" onClick={() => { setInvite(null); setAdding(false); load(); }}>好了，收起來</Button>
                  </div>
                </div>
              </div>
            ) : !base ? (
              <p className="text-sm leading-relaxed text-muted-foreground">路由器沒有開 DDNS，沒有網址就不能用 QR code。改用配對碼：下面「進階」→「新增裝置」（只能在家用）。</p>
            ) : (
              <>
                <Input id="invite-name" className="h-10" placeholder="新裝置的名字（選填），例如：媽媽的手機" maxLength={40} value={inv.name} onChange={(e) => setInv({ ...inv, name: e.target.value })} />
                <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
                  <label className="flex items-center gap-2"><Switch checked={inv.remote} onCheckedChange={(v) => setInv({ ...inv, remote: v })} />在外面用</label>
                  <label className="flex items-center gap-2"><Switch checked={inv.view} disabled={!info.can_view} onCheckedChange={(v) => setInv({ ...inv, view: v })} />看攝影機{!info.can_view && <span className="text-muted-foreground">（這台自己不能看，給不了）</span>}</label>
                </div>
                <Button disabled={!!busy} onClick={() => run("invite", async () => {
                  const x = await api<{ url: string; qr: string; expires_in: number }>("POST", "/api/auth/invite", { base, ...inv });
                  setInvite({ url: x.url, qr: x.qr, until: Date.now() + x.expires_in * 1000 });
                })}>{busy === "invite" && <Loader2 className="animate-spin" />}產生 QR code</Button>
                <p className="text-sm text-muted-foreground">新手機、被移除的裝置、人在外面都可以用。掃不了的話：下面「進階」→「新增裝置」拿 6 位數配對碼（只能在家用）。</p>
              </>
            )}
          </section>
        )}

        {/* ① 這台裝置 */}
        <section className="space-y-2">
          <h3 className="text-sm font-semibold text-muted-foreground">這台裝置</h3>
          {!cur ? (
            <p className="rounded-xl bg-muted p-3 text-sm leading-relaxed text-muted-foreground">這是樹莓派本機，不用配對。</p>
          ) : (
            <div className={cn("space-y-2.5 rounded-xl p-3.5", curState === "ok" ? "bg-emerald-50 dark:bg-emerald-500/10" : curState === "todo" ? "bg-amber-50 dark:bg-amber-500/10" : "bg-muted")}>
              <p className="flex flex-wrap items-center gap-x-2 text-base font-bold">
                <span>{cur.name}<OwnerTag d={cur} /></span>
                {(cur.paired || !cur.auto_fixed) && <button type="button" className="text-sm font-normal text-muted-foreground underline underline-offset-2" onClick={() => setRenaming((v) => !v)}>改名</button>}
              </p>
              {renaming && <RenameBox d={cur} onDone={() => { setRenaming(false); load(); }} />}
              <div className="flex flex-col gap-1 xl:flex-row xl:flex-wrap xl:gap-x-5">
                <Check ok={curState === "ok"}>在外面用{curState === "ok" ? `・${keyText(cur)}` : curState === "todo" ? "：還差通行金鑰" : "：沒有核准，只在家用"}</Check>
                <Check ok={cur.view}>看攝影機{!cur.view && (info.viewers ? "：請可以看的裝置在這一頁幫這台打開" : "：還沒有任何裝置能看，到「攝影機」頁用 LINE 驗證碼開通第一台")}</Check>
                {cur.auto && <Check ok>在家自動認得</Check>}
                {cur.key && (curPush || isMobile()) && <Check ok={curPush}>推播備援{!curPush && "（通行金鑰失效時，把驗證碼推播到這台）"}</Check>}
              </div>
              {!cur.paired ? (
                <p className="text-sm leading-relaxed text-muted-foreground">這台是 Wi-Fi 自動認得的，沒有配對過，在外面不算數。要在外面用：用另一台裝置按上面的「加一台」，產生 QR code 給這台掃。</p>
              ) : (curState !== "ok" || (!curPush && here && pushCan && pushSupported() && isMobile())) && (
                <>
                  <Button variant={curState === "home" ? "outline" : "default"} disabled={!!busy || !remoteOn} onClick={setup}>
                    {busy === "setup" && <Loader2 className="animate-spin" />}
                    {curState === "home" ? "讓這台在外面也能用" : curState === "todo" ? "設定好這台" : "打開推播備援"}
                  </Button>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    {!remoteOn ? "「在外面用」的總開關關著（在下面那張卡片）。"
                      : !here ? "通行金鑰綁在網址上，這頁是用 IP 開的：會先換成用網址打開，到那邊再按一次就完成。"
                        : curState === "ok" ? "會問要不要允許通知，選允許就好。" : "會問要不要允許通知，再按一次指紋（電腦是 Windows Hello，或用手機掃 QR code），就全部完成。"}
                  </p>
                </>
              )}
            </div>
          )}
        </section>

        {/* ② 其他裝置 */}
        {others.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold text-muted-foreground">其他裝置</h3>
            <div className="overflow-hidden rounded-xl border">
              <div className={cn("hidden gap-2 border-b bg-muted/50 px-3 py-2 text-sm text-muted-foreground xl:grid", GRID)}>
                <span>裝置</span><span>在家不用配對</span><span>在外面用</span><span>看攝影機</span><span>上次使用</span><span>狀態</span>
              </div>
              {shown.map((d) => {
                const st = devState(d);
                const isOpen = open === d.id;
                return (
                  <div key={d.id} className={cn("border-b last:border-b-0", isOpen && "bg-primary/5")}>
                    <div role="button" tabIndex={0} aria-expanded={isOpen} className={cn("grid cursor-pointer grid-cols-[1fr_auto] items-center gap-2 px-3 py-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset", GRID)}
                      onClick={() => { setOpen(isOpen ? "" : d.id); setConfirm(""); }}
                      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(isOpen ? "" : d.id); } }}>
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{d.name}<OwnerTag d={d} /></span>
                        <span className="block text-sm text-muted-foreground xl:hidden">
                          {[st === "ok" ? "外面 ✓" : st === "todo" ? "外面：還差通行金鑰" : "只在家用", d.view && "攝影機 ✓", d.auto && "不用配對"].filter(Boolean).join("　")}
                        </span>
                      </span>
                      <span className="hidden xl:block" onClick={(e) => e.stopPropagation()}>{sw(d, "auto")}</span>
                      <span className="hidden items-center gap-2 xl:flex" onClick={(e) => e.stopPropagation()}>
                        {sw(d, "remote")}
                        {d.remote && <span className={cn("text-sm", d.key ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400")}>{keyText(d)}</span>}
                      </span>
                      <span className="hidden xl:block" onClick={(e) => e.stopPropagation()}>{sw(d, "view")}</span>
                      <span className="hidden truncate text-sm text-muted-foreground xl:block">{d.last_seen ? when(d.last_seen) : "—"}</span>
                      <span className={cn("justify-self-end rounded-full px-2.5 py-0.5 text-sm whitespace-nowrap xl:justify-self-start", PILL[st][1])}>{PILL[st][0]}</span>
                    </div>
                    {isOpen && (
                      <div className="space-y-2.5 border-t bg-muted/40 px-3 py-3">
                        {(d.paired || !d.auto_fixed) && <RenameBox key={d.name} d={d} onDone={load} />}
                        <p className="text-sm text-muted-foreground">
                          {d.records.length ? d.records.map((x) => `${d.records.length > 1 ? (x.url ? "網址那邊：" : "家裡那邊：") : ""}${x.created ? when(x.created) : "?"} 配對・上次用 ${x.last_seen ? when(x.last_seen) : "?"}`).join("；") : "沒有配對過，只是在家自動認得"}
                          {d.last_remote && `；上次從外面：${when(d.last_remote.t)}`}
                        </p>
                        <div className="divide-y overflow-hidden rounded-lg border bg-background xl:hidden">
                          {(["auto", "remote", "view"] as const).map((k) => (
                            <div key={k} className="flex items-center justify-between gap-3 px-3 py-2">
                              <span><span className="block">{{ auto: "在家不用配對", remote: "在外面用", view: "看攝影機" }[k]}</span><span className="block text-sm text-muted-foreground">{why(d, k)}</span></span>
                              {sw(d, k)}
                            </div>
                          ))}
                        </div>
                        {st === "todo" && (
                          <p className="text-sm leading-relaxed text-muted-foreground">
                            {d.boot ? "等它設定中：10 分鐘內在那台按「新增通行金鑰」。" : "那台人在外面、要現在設定通行金鑰？按了之後 10 分鐘內，它的畫面會變成新增通行金鑰。只幫你自己手上的裝置按。在家的話，直接在那台打開這一頁按「設定好這台」。"}
                          </p>
                        )}
                        {devs.length > 1 && (
                          <div className="flex flex-wrap items-center gap-2 text-sm">
                            <span className="text-muted-foreground">其實跟哪一台是同一台？</span>
                            <Select value={devs.some((x) => x.id === mergeTo && x.id !== d.id) ? mergeTo : ""} onValueChange={setMergeTo}>
                              <SelectTrigger className="h-9 w-44" aria-label="跟哪一台是同一台"><SelectValue placeholder="選一台" /></SelectTrigger>
                              <SelectContent>{devs.filter((x) => x.id !== d.id).map((x) => <SelectItem key={x.id} value={x.id}>{x.name}</SelectItem>)}</SelectContent>
                            </Select>
                            <Button variant="outline" size="sm" disabled={!!busy || !devs.some((x) => x.id === mergeTo && x.id !== d.id)} onClick={() => run("merge", async () => {
                              setInfo(await api<DevicesInfo>("PATCH", `/api/devices/${encodeURIComponent(d.id)}`, { merge: mergeTo }));
                              setOpen("");
                              toast.success("合併成一台了");
                            })}>合併</Button>
                            {d.records.length > 1 && (
                              <button type="button" className="text-muted-foreground underline underline-offset-2" disabled={!!busy} onClick={() => patch(d, { split: true }, "拆成兩筆了")}>這其實是不同的裝置：拆開</button>
                            )}
                          </div>
                        )}
                        <div className="flex flex-wrap gap-2">
                          {st === "todo" && !d.boot && (
                            <Button size="sm" disabled={!!busy} onClick={() => run("allow", async () => {
                              setInfo(await api<DevicesInfo>("POST", `/api/devices/${encodeURIComponent(d.id)}/allow`));
                              toast.success(`可以了：請在「${d.name}」上按「新增通行金鑰」`);
                            })}>讓它現在設定通行金鑰（10 分鐘）</Button>
                          )}
                          {d.key && (confirm === `key:${d.id}` ? (
                            <Button variant="destructive" size="sm" disabled={!!busy} onClick={() => run("delkey", async () => {
                              setInfo(await api<DevicesInfo>("DELETE", `/api/devices/${encodeURIComponent(d.id)}/key`));
                              toast.success(`移除了「${d.name}」的通行金鑰：它在外面要重新設定`);
                            })}>確定移除通行金鑰</Button>
                          ) : (
                            <Button variant="outline" size="sm" onClick={() => setConfirm(`key:${d.id}`)}>移除它的通行金鑰</Button>
                          ))}
                          {d.paired && (confirm === `dev:${d.id}` ? (
                            <Button variant="destructive" size="sm" disabled={!!busy} onClick={() => run("deldev", async () => {
                              setInfo(await api<DevicesInfo>("DELETE", `/api/devices/${encodeURIComponent(d.id)}`));
                              setOpen("");
                              toast.success(`移除了「${d.name}」`, { description: "要加回來：按上面的「加一台」產生 QR code 給它掃" });
                            })}>確定移除這台裝置</Button>
                          ) : (
                            <Button variant="ghost" size="sm" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => setConfirm(`dev:${d.id}`)}>移除這台裝置</Button>
                          ))}
                          {confirm && <Button variant="ghost" size="sm" onClick={() => setConfirm("")}>不要</Button>}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
              {hidden > 0 && (
                <button type="button" className="flex w-full items-center justify-between px-3 py-2.5 text-sm text-muted-foreground hover:bg-muted/60" onClick={() => setShowOld(true)}>
                  <span>很久沒用的 {hidden} 台</span><ChevronRight className="size-4" />
                </button>
              )}
            </div>
          </section>
        )}
        <p className="text-sm leading-relaxed text-muted-foreground">
          在外面用還要通行金鑰（指紋），每台自己設定一次。總開關、多久要再按一次指紋，在下面的「在外面用」。家人的手機在<a className="underline underline-offset-2" href="#net">網路裝置 → 誰在家</a>登記。
        </p>
      </div>
    </SCard>
  );
}

// 在外面用（不用 VPN）：總開關、連線設定、進階。哪些裝置能用在「裝置與權限」那一頁
function RemoteCard() {
  const [r, setR] = useState<RemoteInfo | null>(null);
  const [p, setP] = useState<PasskeyInfo | null>(null);
  const [devs, setDevs] = useState<UDevice[]>([]);
  const [showLink, setShowLink] = useState<boolean | null>(null); // 連線狀態：正常就收著，有問題自己打開
  const [busy, setBusy] = useState("");
  const load = () => Promise.all([
    api<RemoteInfo>("GET", "/api/remote").then(setR).catch(() => setR(null)),
    api<PasskeyInfo>("GET", "/api/passkeys").then(setP).catch(() => setP(null)),
    api<DevicesInfo>("GET", "/api/devices").then((x) => setDevs(x.devices)).catch(() => {}),
  ]);
  useEffect(() => { load(); }, []);
  const fail = (e: unknown) => toast.error("沒有成功", { description: (e as Error).message });
  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
    } catch (e) {
      fail(e);
    } finally {
      setBusy("");
    }
  };
  if (!r)
    return (
      <SCard id="s-remote" icon={Link2} title="在外面用">
        <div className="space-y-3 px-4 py-4 sm:px-5" aria-busy="true" aria-label="載入中">
          <Skeleton className="h-12 w-full rounded-xl" />
          <Skeleton className="h-20 w-full rounded-xl" />
        </div>
      </SCard>
    );
  const chip = (good: boolean, text: string) => (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-sm", good ? OK_BG : WARN_BG)}>
      <span aria-hidden className={cn("size-2 rounded-full", good ? "bg-emerald-500" : "bg-amber-500")} />{text}
    </span>
  );
  const out = devs.filter((d) => d.remote);
  const cur = devs.find((d) => d.current);
  const here = !!p?.here;
  const linkOk = r.router_read && !!r.forward && !!r.host && (!!r.public || r.cert_ok);
  const linkOpen = showLink ?? !linkOk;
  return (
    <SCard id="s-remote" icon={Link2} title="在外面用" badge={<Switch checked={r.on} aria-label="在外面用"
      onCheckedChange={(on) => run("on", async () => {
        setR(await api<RemoteInfo>("PUT", "/api/remote", { on }));
        toast.success(on ? "在外面用打開了" : "在外面用關了：外面都連不進來");
      })} />}>
      <div className="space-y-2 px-4 py-3.5 sm:px-5">
        <p className="text-sm leading-relaxed text-muted-foreground">不用 VPN，從外面的網路打開家庭中控。只認核准過的裝置，進來時還要用通行金鑰按指紋；在家裡不用。</p>
        {!r.on && <p className={cn("rounded-xl p-3 text-sm", WARN_BG)}>總開關關著：現在外面全部連不進來，裝置的設定都還留著。</p>}
        {p && !p.supported && <p className={cn("rounded-xl p-3 text-sm", WARN_BG)}>這個版本沒有裝通行金鑰要用的套件，外面來的連線暫時不會要求按指紋。</p>}
        <div className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 flex-1 basis-56">
            <span className="block font-medium">{out.length ? `${out.length} 台裝置可以在外面用` : "還沒有裝置可以在外面用"}</span>
            {out.length > 0 && <span className="block text-sm text-muted-foreground">{out.map((d) => d.name + (d.key ? "" : "（還差通行金鑰）")).join("、")}</span>}
          </span>
        </div>
      </div>
      {p && (
        <SRow label="多久要再按一次指紋" hint="在外面驗過之後，那台裝置多久內不用再按" wrap>
          <Segmented label="多久要再按一次指紋" value={p.hours} options={p.choices.map((h) => [h, h < 24 ? `${h} 小時` : `${h / 24} 天`])}
            onChange={(hours) => run("hours", async () => { setP(await api<PasskeyInfo>("PUT", "/api/passkeys", { hours })); toast.success("改好了"); })} />
        </SRow>
      )}
      <SRow label="讓所有裝置重新驗證" hint="覺得手機被借走、通行證外洩時用：每台下次在外面都要重按指紋">
        <Button variant="outline" size="sm" disabled={!!busy} onClick={() => run("re", async () => { await api("POST", "/api/passkeys/reverify"); await load(); toast.success("好了：每台裝置下次在外面都要重按指紋"); })}>重新驗證</Button>
      </SRow>
      {here && cur?.key && p?.supported && passkeySupported() && (
        <SRow label="試按一次" hint="確認這台的通行金鑰能用">
          <Button variant="outline" size="sm" disabled={!!busy} onClick={() => run("try", async () => { const x = await verifyPasskey(); await load(); toast.success(`「${x.key}」可以用`); })}>試按</Button>
        </SRow>
      )}
      <div className="px-4 py-3.5 sm:px-5">
        <button type="button" aria-expanded={linkOpen} onClick={() => setShowLink(!linkOpen)} className="flex w-full items-center gap-2 rounded-md text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <span className="flex-1 font-medium">連線狀態、VPN</span>
          {chip(linkOk, linkOk ? "正常" : "要處理")}
          <ChevronRight className={cn("size-4 shrink-0 text-muted-foreground transition-transform", linkOpen && "rotate-90")} />
        </button>
        {linkOpen && (
        <div className="mt-3 space-y-2.5">
        {r.url && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 break-all font-mono text-sm">{r.url}</span>
            <Button variant="outline" size="sm" onClick={() => navigator.clipboard?.writeText(r.url!).then(() => toast.success("複製了"), fail)}>複製</Button>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {!r.router_read ? chip(false, "還沒讀到路由器的設定") : r.forward ? chip(true, `路由器把外部 ${r.forward.ext} 轉到這台`) : chip(false, `路由器沒有轉送到這台的 ${r.https_port}`)}
          {!r.host ? chip(false, "路由器沒有開 DDNS") : r.public ? chip(true, `${r.public.issuer} 憑證（到 ${r.public.until}）`) : chip(r.cert_ok, r.cert_ok ? "用家裡的憑證（要先裝根憑證）" : "憑證還沒更新（10 分鐘內）")}
        </div>
        {!r.forward && r.router_read && (
          <p className={cn("rounded-xl p-3 text-sm leading-relaxed", WARN_BG)}>華碩 App → 外部網路 → 虛擬伺服器：新增一條，外部埠自訂（例如 9443）→ 這台樹莓派的 {r.https_port}，TCP。</p>
        )}
        {!r.public && <p className="text-sm leading-relaxed text-muted-foreground">在外面用的手機、電腦要先裝過家裡的根憑證（下面「進階」裡的 HTTPS）；路由器開了 Let's Encrypt 就不用。</p>}
          <p className="text-sm leading-relaxed text-muted-foreground">也可以用 VPN：手機連上路由器的 OpenVPN 後，照家裡的網址打開；VPN 連進來算在家裡，不用通行金鑰。</p>
        </div>
        )}
      </div>
    </SCard>
  );
}

// 推播通知：這台裝置自己選要收哪幾類（LINE 照常發全部）。內容只有文字，點了開到對應的畫面
function PushRows() {
  const [i, setI] = useState<PushInfo | null>(null);
  const [here, setHere] = useState(false);
  const [list, setList] = useState<{ id: string; name: string; owner: string | null; current: boolean; on: boolean; mobile?: boolean | null; cats: string[] }[]>([]);
  const [busy, setBusy] = useState("");
  const load = () => Promise.all([
    api<PushInfo>("GET", "/api/push").then(setI).catch(() => {}),
    pushHere().then(setHere).catch(() => setHere(false)),
    api<{ devices: typeof list }>("GET", "/api/push/devices").then((x) => setList(x.devices)).catch(() => {}),
  ]);
  useEffect(() => { load(); }, []);
  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    try {
      await fn();
      await load();
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    } finally {
      setBusy("");
    }
  };
  if (!i) return null;
  const on = i.on && here;
  const cats = i.cats || [];
  const others = list.filter((d) => d.on);
  const mobile = isMobile(); // 推播以行動裝置為主：電腦可以開，但不主動叫人開
  const kind = (d: { mobile?: boolean | null }) => (d.mobile === true ? "手機" : d.mobile === false ? "電腦" : "");
  return (
    <>
      <SRow wrap label="推播通知（這台裝置）"
        hint={!pushSupported() ? "這個瀏覽器不支援推播（iPhone 要先把家庭中控加到主畫面）"
          : !i.can ? "這台是 Wi-Fi 自動認得的，沒有自己的通行證：先用「裝置與權限 → 加一台」配對一次"
            : on ? (mobile ? "打開了，下面選這支手機要收哪幾類。LINE 照常發，不受這裡影響"
              : "這台電腦開著。推播以手機為主：電腦要瀏覽器開著才收得到，關機或離開超過 10 分鐘的通知不會補送")
              : mobile ? "直接送到這支手機的通知列，點了會開到那段錄影。LINE 照常發，不受這裡影響"
                : "推播以手機為主：請在手機上打開這一頁設定。電腦也可以開，但瀏覽器要開著才收得到，關機或離開超過 10 分鐘的通知不會補送"}>
        {pushSupported() && i.can && (on ? (
          <>
            <Button variant="outline" size="sm" disabled={!!busy} onClick={() => run("test", async () => { await api("POST", "/api/push/test"); toast.success("送出了：看這台的通知"); })}>送測試通知</Button>
            <Button variant="ghost" size="sm" disabled={!!busy} onClick={() => run("off", async () => { await disablePush(); toast.success("這台的推播關掉了"); })}>關掉</Button>
          </>
        ) : (
          <Button size="sm" variant={mobile ? "default" : "outline"} disabled={!!busy} onClick={() => run("on", async () => {
            await enablePush();
            if (!cats.length && mobile) await api("PUT", "/api/push", { cats: ["urgent"], mobile }); // 手機先幫它開「緊急」，其他自己選；電腦要收什麼自己開
            toast.success("推播打開了", { description: "應該會收到一則「推播設定好了」的通知" });
          })}>{busy === "on" && <Loader2 className="animate-spin" />}{mobile ? "打開推播" : "這台電腦也要收"}</Button>
        ))}
      </SRow>
      {on && (i.all || []).map((c) => (
        <SRow key={c.id} label={<span className="pl-4">{c.name}</span>} hint={<span className="pl-4">{c.hint}{c.locked && "・這台不能看攝影機，收不到這一類"}</span>}>
          <Switch checked={cats.includes(c.id)} disabled={!!busy || c.locked} aria-label={`推播：${c.name}`}
            onCheckedChange={(v) => run("cat", async () => { setI(await api<PushInfo>("PUT", "/api/push", { cats: v ? [...cats, c.id] : cats.filter((x) => x !== c.id), mobile })); })} />
        </SRow>
      ))}
      <SRow label="哪些裝置開了推播"
        hint={<>
          {others.length ? others.map((d) => `${d.name}${kind(d) ? `（${kind(d)}${d.current ? "・這台" : ""}）` : d.current ? "（這台）" : ""}：${d.cats.length ? d.cats.join("、") : "只收驗證碼"}`).join("；") : "還沒有裝置打開"}
          <span className="block">推播以手機、平板為主。要開關只能在那台裝置自己操作。內容經過 Google／Apple 的推播伺服器轉送（加密，它們看不到）；通知裡只有文字，不放畫面。插座、自動化、生活資訊這幾類之後再加。</span>
        </>} />
    </>
  );
}

function JetsonCard() {
  const [v, setV] = useState<{ configured: boolean; ok?: boolean; error?: string | null; avg_ms?: number | null } | null>(null);
  const [r, setR] = useState<{ configured: boolean; ok?: boolean; error?: string | null } | null>(null);
  const [err, setErr] = useState(""); // 讀不到（例如這台沒有看攝影機的權限）：說明原因，不要一直顯示讀取中
  useEffect(() => {
    api<typeof v>("GET", "/api/vision").then(setV).catch((e) => setErr((e as Error).message));
    api<typeof r>("GET", "/api/recorder").then(setR).catch((e) => setErr((e as Error).message));
  }, []);
  if (err)
    return (
      <SCard id="s-jetson" icon={Cctv} title="Jetson 主機（GPU、錄影）">
        <SRow label="這台裝置看不到" hint={`${err}。這裡的狀態跟攝影機有關，只有「可以看攝影機」的裝置看得到；在已經有權限的裝置到「裝置與權限」，把這台的「看攝影機」打開。`} />
      </SCard>
    );
  const dot = (ok?: boolean) => <span className={cn("size-3 rounded-full", ok ? "bg-emerald-500" : "bg-amber-500")} aria-hidden />;
  return (
    <SCard id="s-jetson" icon={Cctv} title="Jetson 主機（GPU、錄影）">
      <SRow label="影像辨識" hint={!v ? "讀取中…" : !v.configured ? "沒設定：只用樹莓派自己的模型" : v.ok ? `正常${v.avg_ms ? `・平均 ${v.avg_ms} 毫秒` : ""}` : `連不上${v.error ? `：${v.error}` : ""}`}>{v?.configured && dot(v.ok)}</SRow>
      <SRow label="錄影機" hint={!r ? "讀取中…" : !r.configured ? "沒設定" : r.ok ? "正常（保留天數在上面那張「攝影機」）" : `連不上${r.error ? `：${r.error}` : ""}`}>{r?.configured && dot(r.ok)}</SRow>
    </SCard>
  );
}

// Claude 看影像：總開關＋每一項＋可以送的攝影機（會把事件畫面送到 Anthropic；預設全關）
interface CVInfo { on: boolean; describe: boolean; ask: boolean; second: boolean; story: boolean; classify: boolean; cams: string[]; looks: number; month_usd: number; model: string; error: string | null }
const CV_ITEMS: [keyof CVInfo, string, string][] = [
  ["describe", "一句話說發生什麼事", "通知、紀錄寫成「穿藍外套的人把紙箱放在門口」"],
  ["ask", "問家裡看得到畫面", "「門口現在有包裹嗎？」「下午誰來過？」"],
  ["second", "緊急通知加上 Claude 的看法", "跌倒、很久沒動、陌生人；只是多傳一則，通知照常送"],
  ["story", "每日摘要寫成一段話", "首頁「昨天門口」多一段"],
  ["classify", "看不出多了什麼時問 Claude", "包裹辨識比較準"],
];
function ClaudeVisionRows() {
  const [c, setC] = useState<CVInfo | null>(null);
  const [cams, setCams] = useState<{ id: string; name: string; role?: string }[]>([]);
  useEffect(() => {
    api<CVInfo>("GET", "/api/claude-vision").then(setC).catch(() => setC(null));
    api<{ cameras: { id: string; name: string; role?: string }[] }>("GET", "/api/cameras").then((r) => setCams(r.cameras)).catch(() => {});
  }, []);
  if (!c) return null;
  const put = async (body: Partial<CVInfo>, ok = "已更新") => {
    try {
      setC(await api<CVInfo>("PUT", "/api/claude-vision", body));
      toast.success(ok);
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    }
  };
  return (
    <div className="border-t">
      <div className="m-4 flex items-center gap-3 rounded-xl border border-orange-500/60 bg-orange-500/5 p-3 sm:mx-5">
        <span className="min-w-0 flex-1"><span className="block font-medium">讓 Claude 看攝影機畫面</span>
          <span className="text-sm text-muted-foreground">事件發生時把那幾張畫面（縮小）送到 Anthropic 處理；關掉＝完全不送，問家裡也看不到攝影機</span></span>
        <Switch checked={c.on} onCheckedChange={(v) => put({ on: v, cams: c.cams.length ? c.cams : cams.filter((x) => x.role === "entry").map((x) => x.id) }, v ? "Claude 看影像打開了" : "Claude 看影像關了：不會再送任何畫面")} aria-label="讓 Claude 看攝影機畫面" />
      </div>
      {c.on && (
        <>
          {CV_ITEMS.map(([k, label, hint]) => (
            <SRow key={k} label={label} hint={hint}>
              <Switch checked={!!c[k]} onCheckedChange={(v) => put({ [k]: v })} aria-label={label} />
            </SRow>
          ))}
          <SRow wrap label="哪些攝影機可以送" hint="房間裡的攝影機比較私密，可以只開門口">
            <div className="flex flex-wrap gap-1.5">
              {cams.map((x) => {
                const on = c.cams.includes(x.id);
                return <button key={x.id} type="button" aria-pressed={on} onClick={() => put({ cams: on ? c.cams.filter((y) => y !== x.id) : [...c.cams, x.id] })}
                  className={cn("rounded-full border px-2.5 py-0.5 text-sm", on ? "border-primary bg-primary text-primary-foreground" : "bg-background text-muted-foreground hover:bg-muted")}>{x.name}</button>;
              })}
            </div>
          </SRow>
          <SRow label="這個月" hint={`模型跟問家裡一樣；跟問家裡共用每月上限，到了就自動停${c.error ? `・最近一次失敗：${c.error}` : ""}`}>
            <span className="text-sm tabular-nums text-muted-foreground">看了 {c.looks} 次・問家裡＋看影像共 US${c.month_usd.toFixed(2)}</span>
          </SRow>
        </>
      )}
    </div>
  );
}

// 夜間畫面增強：天黑時 Jetson 先提亮再辨識（錄影和看到的畫面不變）
function NightEnhanceRow() {
  const { state } = useHub();
  const on = (state?.settings as Record<string, unknown> | undefined)?.night_enhance !== false;
  const put = async (v: boolean) => {
    try {
      await api("PUT", "/api/settings", { night_enhance: v });
      toast.success(v ? "天黑時會先提亮再辨識" : "夜間畫面增強關了");
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    }
  };
  return (
    <SRow label="夜間畫面增強" hint="天黑或夜視黑白時，Jetson 先把畫面提亮、拉出細節再認人、認臉；錄影和 App 上看到的畫面不變">
      <Switch checked={on} onCheckedChange={put} aria-label="夜間畫面增強" />
    </SRow>
  );
}

// 錄影（另一台主機全天錄）：全部留幾天、有事的片段留幾天、硬碟用了多少
interface RecInfo {
  configured: boolean; ok?: boolean; error?: string | null; keep?: { all: number; event: number };
  disk?: { free_gb: number; total_gb: number; rec_gb?: number; event_gb?: number }; cams?: Record<string, { recording: boolean }>;
}
function RecordingRows() {
  const [r, setR] = useState<RecInfo | null>(null);
  useEffect(() => { api<RecInfo>("GET", "/api/recorder").then(setR).catch(() => setR(null)); }, []);
  if (!r?.configured || !r.keep) return null;
  const keep = r.keep;
  const put = async (body: object) => {
    try {
      setR(await api<RecInfo>("PUT", "/api/recorder", body));
      toast.success("已更新", { description: "超過的錄影會在 5 分鐘內清掉" });
    } catch (e) {
      toast.error("沒有成功", { description: (e as Error).message });
    }
  };
  const d = r.disk;
  const camsOn = Object.values(r.cams || {}).filter((c) => c.recording).length;
  const pct = (gb: number) => `${Math.min(100, (gb / Math.max(1, d?.total_gb || 1)) * 100)}%`;
  return (
    <>
      <SRow label="錄影" hint={r.ok ? `${camsOn} 台正在錄（Jetson）` : `錄影機連不上${r.error ? `：${r.error}` : ""}`}>
        <span className={cn("size-2.5 rounded-full", r.ok && camsOn ? "bg-red-500" : "bg-muted-foreground")} aria-hidden />
      </SRow>
      <SRow label="全部錄影留" hint="這幾天內任何時間都能回放">
        <Select value={String(keep.all)} onValueChange={(v) => put({ keep_all: Number(v) })}>
          <SelectTrigger className="w-28 bg-background" aria-label="全部錄影留幾天"><SelectValue /></SelectTrigger>
          <SelectContent>{[1, 2, 3, 5, 7, 14].map((n) => <SelectItem key={n} value={String(n)}>{n} 天</SelectItem>)}</SelectContent>
        </Select>
      </SRow>
      <SRow label="有事的片段留" hint="有人來、門開了、包裹…前後各 1 分鐘；找錄影也能找這麼久">
        <Select value={String(keep.event)} onValueChange={(v) => put({ keep_event: Number(v) })}>
          <SelectTrigger className="w-28 bg-background" aria-label="有事的片段留幾天"><SelectValue /></SelectTrigger>
          <SelectContent>{[7, 14, 30, 60, 90].filter((n) => n >= keep.all).map((n) => <SelectItem key={n} value={String(n)}>{n} 天</SelectItem>)}</SelectContent>
        </Select>
      </SRow>
      {d && d.rec_gb !== undefined && (
        <div className="space-y-1.5 border-t px-4 py-3.5 sm:px-5">
          <div className="flex h-3 overflow-hidden rounded bg-muted" role="img" aria-label={`錄影用了 ${d.rec_gb} GB，硬碟剩 ${d.free_gb} GB`}>
            <i className="h-full bg-primary" style={{ width: pct((d.rec_gb || 0) - (d.event_gb || 0)) }} />
            <i className="h-full bg-amber-500" style={{ width: pct(d.event_gb || 0) }} />
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground tabular-nums">
            <span><i className="mr-1 inline-block size-2 rounded-sm bg-primary align-middle" />最近 {keep.all} 天全部 {Math.round((d.rec_gb || 0) - (d.event_gb || 0))} GB</span>
            <span><i className="mr-1 inline-block size-2 rounded-sm bg-amber-500 align-middle" />更早的有事片段 {Math.round(d.event_gb || 0)} GB</span>
            <span>硬碟剩 {Math.round(d.free_gb)} GB／{Math.round(d.total_gb)} GB</span>
          </div>
        </div>
      )}
    </>
  );
}

// 下方分頁放哪幾頁：點一下加入／拿掉，最多 4 個，其他在「更多」
function BarTabsPicker() {
  const chosen = useBarTabs();
  const toggle = (key: string) => {
    if (chosen.includes(key)) {
      if (chosen.length <= 1) return toast("至少要放一頁");
      setBarTabs(chosen.filter((k) => k !== key));
    } else {
      if (chosen.length >= BAR_MAX) return toast(`最多放 ${BAR_MAX} 頁`, { description: "先點一個已選的拿掉" });
      setBarTabs(TABS.map((t) => t.key).filter((k) => k === key || chosen.includes(k)));
    }
  };
  return (
    <div className="border-t px-4 py-3.5 sm:px-5">
      <div className="font-medium leading-snug">下方放哪幾頁</div>
      <div className="mb-2.5 text-sm leading-relaxed text-muted-foreground">最多 {BAR_MAX} 頁，沒選的放在「更多」裡；只換這台裝置</div>
      <div className="flex flex-wrap gap-2">
        {TABS.map((t) => {
          const on = chosen.includes(t.key);
          return (
            <button key={t.key} aria-pressed={on} onClick={() => toggle(t.key)}
              className={cn("flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-primary bg-primary/10 font-medium text-primary" : "bg-background text-muted-foreground hover:bg-muted")}>
              <t.icon className="size-4" />{t.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// 晚安檢查：幾點檢查、通知還是直接關、哪些電器晚上本來就開著
function GoodnightCard({ s }: { s: HubState }) {
  const gn = (s.settings.goodnight || {}) as { at?: string; mode?: "notify" | "off" | "none"; keep?: string[] };
  const mode = gn.mode || "notify";
  const keep = new Set(gn.keep || []);
  const times = ["21:30", "22:00", "22:30", "23:00", "23:30", "00:00", "00:30", "01:00"];
  const at = gn.at || "23:30";
  const cands = s.plugs.filter((p) => !p.keep_on);
  return (
    <SCard id="s-night" icon={Moon} title="晚安檢查">
      <SRow wrap label="睡前還開著的電器" hint="到了這個時間、有人在家，還有電器開著就通知或直接關掉（沒人在家時交給「出門」的檢查）；首頁晚上也有「晚安」按鈕可以自己檢查">
        <div className="flex flex-wrap items-center gap-2">
          <Select value={mode} onValueChange={(v) => put({ goodnight: { mode: v } }, v === "none" ? "不做晚安檢查" : v === "off" ? "晚安時會自動關掉" : "晚安時會通知")}>
            <SelectTrigger className="w-28 bg-background" aria-label="晚安檢查要做什麼"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="notify">通知</SelectItem>
              <SelectItem value="off">自動關掉</SelectItem>
              <SelectItem value="none">不檢查</SelectItem>
            </SelectContent>
          </Select>
          {mode !== "none" && (
            <Select value={at} onValueChange={(v) => put({ goodnight: { at: v } }, `每天 ${v} 檢查`)}>
              <SelectTrigger className="w-24 bg-background" aria-label="晚安檢查時間"><SelectValue /></SelectTrigger>
              <SelectContent>
                {(times.includes(at) ? times : [at, ...times]).map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}
              </SelectContent>
            </Select>
          )}
        </div>
      </SRow>
      {mode !== "none" && cands.length > 0 && (
        <div className="px-4 py-3.5 sm:px-5">
          <div className="font-medium leading-snug">晚上本來就開著的</div>
          <div className="mb-2.5 text-sm leading-relaxed text-muted-foreground">點一下選起來，晚安檢查就不會管它（例如電扇、除濕機）；設成「常開」的本來就不算</div>
          <div className="flex flex-wrap gap-2">
            {cands.map((p) => {
              const on = keep.has(p.id);
              return (
                <button key={p.id} aria-pressed={on}
                  onClick={() => { const next = new Set(keep); if (on) next.delete(p.id); else next.add(p.id); put({ goodnight: { keep: [...next] } }); }}
                  className={cn("rounded-full border px-3 py-1.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-primary bg-primary/10 font-medium text-primary" : "bg-background text-muted-foreground hover:bg-muted")}>
                  {p.name}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </SCard>
  );
}

// ---- 設定首頁：分類＋搜尋；#settings/<分類>、#settings/setup；#settings/s-xxx 會跳到那張卡片所在的分類，舊的分類網址也照樣能用 ----
type CatKey = "devices" | "notify" | "auto" | "cam" | "home" | "services" | "look" | "system";
const CATS: { key: CatKey; title: string; hint: string; icon: React.ElementType }[] = [
  { key: "devices", title: "裝置與權限", hint: "誰可以進來：加一台、在外面用、看攝影機", icon: MonitorSmartphone },
  { key: "notify", title: "通知", hint: "什麼事、送到哪：LINE、手機推播、每週摘要", icon: Bell },
  { key: "auto", title: "自動化", hint: "回家自動開、晚安檢查、停電恢復、排程捷徑", icon: Zap },
  { key: "cam", title: "攝影機與錄影", hint: "錄影留多久、夜間增強、Jetson 主機", icon: Cctv },
  { key: "home", title: "插座與用電", hint: "開太久、功率門檻、找新插座、Wi-Fi 感測", icon: Search },
  { key: "services", title: "外部服務與隱私", hint: "Claude、Google Home、天氣；哪些資料會離開家裡", icon: EyeOff },
  { key: "look", title: "畫面", hint: "風格、手機選單、待機畫面、小動畫", icon: Palette },
  { key: "system", title: "系統與備份", hint: "備份、版本、使用統計", icon: Archive },
];
// 一張卡片只屬於一個分類（一件事只有一個家；別的分類要提到它，只放連結）
const CARD_CAT: Record<string, string> = {
  "s-devices": "devices", "s-remote": "devices", "s-pair": "devices", "s-tls": "devices",
  "s-notify": "notify", "s-remind": "notify", "s-report": "notify",
  "s-night": "auto", "s-arrive": "auto", "s-auto": "auto",
  "s-cam": "cam", "s-jetson": "cam",
  "s-power": "home", "s-dev": "home",
  "s-privacy": "services", "s-ask": "services", "s-google": "services", "s-life": "services",
  "s-look": "look",
  "s-sys": "system", "s-usage": "system", "s-setup": "setup",
};
// 以前的分類網址（#settings/link 之類）：帶到現在的分類
const OLD_CAT: Record<string, string> = { google: "services", ai: "services", life: "services", link: "services", privacy: "services", security: "system", other: "look" };
// 搜尋：[關鍵字, 分類, 卡片 id]
const SEARCH: [string, string, string][] = [
  ["LINE 手機通知", "notify", "s-notify"], ["手機推播 推播通知 push", "notify", "s-notify"],
  ["開太久通知", "notify", "s-remind"], ["使用時間異常 開太久", "notify", "s-remind"],
  ["每週摘要", "notify", "s-report"], ["每月報告", "notify", "s-report"],
  ["開太久幾小時 時數 提醒", "home", "s-power"], ["功率過高 瓦數 待機門檻", "home", "s-power"],
  ["錄影 保留 硬碟", "cam", "s-cam"], ["夜間畫面增強", "cam", "s-cam"], ["Jetson GPU 錄影機", "cam", "s-jetson"],
  ["問家裡 Claude 金鑰 模型 上限", "services", "s-ask"], ["Claude 看攝影機畫面", "services", "s-ask"], ["Claude 巡家 每天檢查", "services", "s-ask"],
  ["回家自動開 回家開燈", "auto", "s-arrive"], ["晚安檢查 睡前", "auto", "s-night"], ["排程 動靜自動化", "auto", "s-auto"], ["停電後恢復插座", "auto", "s-auto"],
  ["天氣 授權碼 氣象署", "services", "s-life"], ["垃圾車 公車 YouBike", "services", "s-life"],
  ["裝置檢查 網路", "home", "s-dev"], ["Wi-Fi 感測", "home", "s-dev"], ["TP-Link 雲端", "home", "s-dev"], ["找新插座", "home", "s-dev"],
  ["Google Home Matter", "services", "s-google"],
  ["在外面用 外面連回家 VPN 遠端 DDNS 核准裝置 指紋多久", "devices", "s-remote"],
  ["裝置 配對 加一台 QR code 權限 誰可以看攝影機 通行金鑰 指紋 FIDO passkey", "devices", "s-devices"],
  ["配對碼 存取碼 自動認得", "devices", "s-pair"], ["HTTPS 憑證 安全連線", "devices", "s-tls"],
  ["備份 還原 版本", "system", "s-sys"], ["使用統計", "system", "s-usage"],
  ["畫面風格 科技感", "look", "s-look"], ["手機選單 下方分頁", "look", "s-look"], ["待機畫面 平板", "look", "s-look"], ["趣味小動畫", "look", "s-look"],
  ["隱私 資料 Anthropic 離開家裡", "services", "s-privacy"], ["設定進度 還沒設定", "setup", ""],
];

function useSettingsView(ready: boolean): string {
  const read = () => location.hash.slice(1).split("/")[1] || "";
  const [part, setPart] = useState(read);
  useEffect(() => {
    const on = () => setPart(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const view = part.startsWith("s-") ? CARD_CAT[part] || "" : (OLD_CAT as Record<string, string>)[part] || part;
  useEffect(() => {  // 舊的連結（#settings/s-tls 之類）：到那個分類後捲到那張卡片
    if (!ready || !part.startsWith("s-")) return;
    const t = setTimeout(() => document.getElementById(part)?.scrollIntoView({ behavior: "smooth", block: "start" }), 300);
    return () => clearTimeout(t);
  }, [part, ready]);
  return view;
}

function SettingsHome({ view, go, state }: { view: string; go: (to: string) => void; state: HubState }) {
  const [q, setQ] = useState("");
  const setup = useSetup();
  const [rec, setRec] = useState<{ configured: boolean; cams?: Record<string, { recording: boolean }> } | null>(null);
  const [cv, setCv] = useState<{ on: boolean } | null>(null);
  const [tls, setTls] = useState<{ secure: boolean } | null>(null);
  const [rem, setRem] = useState<{ on: boolean } | null>(null);
  const [out, setOut] = useState<number | null>(null);
  useEffect(() => {
    api<typeof rec>("GET", "/api/recorder").then(setRec).catch(() => {});
    api<typeof cv>("GET", "/api/claude-vision").then(setCv).catch(() => {});
    api<typeof tls>("GET", "/api/tls").then(setTls).catch(() => {});
    api<typeof rem>("GET", "/api/remote").then(setRem).catch(() => {});
    api<{ devices: { remote: boolean }[] }>("GET", "/api/devices").then((x) => setOut(x.devices.filter((d) => d.remote).length)).catch(() => {});
  }, []);
  const gn = (state.settings.goodnight || {}) as { at?: string; mode?: string };
  const recOn = Object.values(rec?.cams || {}).filter((c) => c.recording).length;
  // 綠＝正常、橘＝該處理、灰＝自己關的、AI＝會送畫面出去
  const bk = state.backup;
  const chip: Record<CatKey, [string, "ok" | "warn" | "ai" | "off"] | null> = {
    devices: tls && !tls.secure ? ["這台還沒用 HTTPS", "warn"] : rem && !rem.on ? ["在外面用：關", "off"] : out === null ? null : out ? [`${out} 台可在外面用`, "ok"] : ["只在家裡用", "off"],
    notify: state.notify?.error ? ["LINE 沒送出去", "warn"] : state.notify?.line ? ["LINE 正常", "ok"] : ["LINE 還沒設定", "warn"],
    auto: gn.mode === "none" ? ["不做晚安檢查", "off"] : [`${gn.at || "23:30"} 晚安檢查`, "ok"],
    cam: rec?.configured ? [`${recOn} 台在錄`, recOn ? "ok" : "warn"] : null,
    home: [`${state.plugs.filter((p) => p.online).length}/${state.plugs.length} 個插座在線`, state.plugs.every((p) => p.online) ? "ok" : "warn"],
    services: cv ? (cv.on ? ["看畫面：開", "ai"] : ["看畫面：關", "off"]) : null,
    look: null,
    system: bk?.ok === false ? ["備份失敗", "warn"] : bk?.configured ? ["每天備份", "ok"] : ["沒有備份", "warn"],
  };
  const hits = q.trim() ? SEARCH.filter(([k]) => q.trim().split(/\s+/).every((w) => k.toLowerCase().includes(w.toLowerCase()))) : [];
  const todo = (setup.items || []).filter((x) => !x.done && !x.skipped);
  return (
    <>
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input id="settings-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜尋設定，例如「錄影」「晚安」「金鑰」" className="h-10 bg-background pl-9" aria-label="搜尋設定" />
      </div>
      {q.trim() ? (
        <Card className="gap-0 py-1">
          {hits.length ? hits.map(([k, cat, id]) => (
            <button key={k} type="button" onClick={() => { setQ(""); go(id || cat); }} className="flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm hover:bg-muted/60">
              <span className="flex-1">{k.split(" ")[0]}</span><span className="text-xs text-muted-foreground">{CATS.find((c) => c.key === cat)?.title || "設定進度"}</span><ChevronRight className="size-4 text-muted-foreground" />
            </button>
          )) : <p className="px-4 py-3 text-sm text-muted-foreground">找不到「{q}」</p>}
        </Card>
      ) : (
        <>
          {setup.items && todo.length > 0 && (
            <button type="button" onClick={() => go("setup")} aria-current={view === "setup" ? "page" : undefined}
              className="flex w-full items-center gap-3 rounded-xl bg-amber-50 px-4 py-3 text-left text-amber-900 transition-colors hover:bg-amber-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:bg-amber-500/15 dark:text-amber-200 dark:hover:bg-amber-500/25">
              <ListChecks className="size-5 shrink-0" />
              <span className="min-w-0 flex-1"><span className="block font-medium">還有 {todo.length} 項沒設定完</span>
                <span className="block truncate text-xs opacity-80">{todo.slice(0, 3).map((x) => x.title).join("、")}</span></span>
              <ChevronRight className="size-4 shrink-0" />
            </button>
          )}
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-1">
            {CATS.map((c) => {
              const ch = chip[c.key];
              return (
                <button key={c.key} type="button" onClick={() => go(c.key)} aria-current={view === c.key ? "page" : undefined}
                  className={cn("flex min-w-0 flex-col items-start gap-0.5 rounded-xl border bg-card p-3 text-left transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:flex-row lg:items-center lg:gap-3",
                    view === c.key && "border-primary bg-primary/5")}>
                  <c.icon className="size-5 shrink-0 text-primary" />
                  <span className="min-w-0 lg:flex-1"><span className="block font-semibold leading-snug">{c.title}</span><span className="block text-xs leading-snug text-muted-foreground lg:truncate">{c.hint}</span></span>
                  {ch && <span className={cn("mt-1 shrink-0 rounded-full px-2 text-[11px] lg:mt-0", ch[1] === "ok" ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400" : ch[1] === "ai" ? "bg-orange-500/10 text-orange-700 dark:text-orange-400" : ch[1] === "off" ? "bg-muted text-muted-foreground" : "bg-amber-500/15 text-amber-700 dark:text-amber-400")}>{ch[0]}</span>}
                </button>
              );
            })}
          </div>
        </>
      )}
    </>
  );
}

// 隱私：每個會把資料送出家門的功能
function PrivacyView({ go }: { go: (to: string) => void }) {
  const { state } = useHub();
  const [cv, setCv] = useState<{ on: boolean; cams: string[] } | null>(null);
  const [ask, setAsk] = useState<{ configured: boolean } | null>(null);
  useEffect(() => {
    api<typeof cv>("GET", "/api/claude-vision").then(setCv).catch(() => {});
    api<typeof ask>("GET", "/api/assistant").then(setAsk).catch(() => {});
  }, []);
  const bound = state ? cloudBound(state.plugs).length : 0;
  const tone = { home: "bg-emerald-500", ai: "bg-orange-500", out: "bg-amber-500" };
  const Row = ({ t, title, hint, right }: { t: keyof typeof tone; title: string; hint: string; right: ReactNode }) => (
    <div className="flex items-center gap-3 px-4 py-3 sm:px-5">
      <span className={cn("size-2.5 shrink-0 rounded-full", tone[t])} aria-hidden />
      <span className="min-w-0 flex-1"><span className="block font-medium">{title}</span><span className="block text-sm text-muted-foreground">{hint}</span></span>
      {right}
    </div>
  );
  const link = (to: string, label: string) => <Button variant="ghost" size="sm" onClick={() => go(to)}>{label}<ChevronRight /></Button>;
  return (
    <SCard id="s-privacy" icon={EyeOff} title="哪些資料會離開家裡">
      <div className="divide-y">
        <Row t="ai" title="問家裡（Claude）" hint={ask?.configured ? "你問的話、需要的家裡資料（裝置名稱、開關狀態、誰在家）送到 Anthropic" : "沒設定金鑰：不會送"} right={link("s-ask", "設定")} />
        <Row t="ai" title="Claude 看攝影機畫面" hint={cv?.on ? `開著：事件那幾張（縮小）送到 Anthropic・可以送的攝影機 ${cv.cams.length} 台` : "關著：不會送任何畫面"} right={link("s-ask", cv?.on ? "去關掉" : "設定")} />
        <Row t="out" title="Google Home" hint={state?.matter?.commissioned ? "插座名稱和開關狀態（Matter，家裡網路）；Google 帳號那邊看得到" : "沒連結"} right={link("s-google", "設定")} />
        <Row t="out" title="LINE 通知" hint={state?.notify?.line ? "通知的文字（不含照片）經過 LINE 送到手機" : "沒設定：不會送"} right={link("notify", "到通知")} />
        <Row t="out" title="手機推播" hint="通知的文字經過 Google／Apple 的推播伺服器轉送；加密過，它們看不到內容" right={link("notify", "到通知")} />
        <Row t="out" title="天氣、垃圾車、停水停電" hint="只送大概的位置去查，不送家裡的資料" right={link("s-life", "設定")} />
        <Row t="out" title="TP-Link 雲端" hint={bound ? `${bound} 個插座還綁著 TP-Link 帳號` : "已解除綁定：插座不會連到 TP-Link"} right={link("s-dev", "到插座")} />
        <Row t="home" title="攝影機畫面、錄影、聲音" hint="錄影在 Jetson、辨識在 Jetson 和樹莓派；只有有權限的裝置看得到" right={<span className="text-sm text-muted-foreground">只在家裡</span>} />
      </div>
    </SCard>
  );
}

export function SettingsPage() {
  const look = useLook();
  const { state: hubState } = useHub();
  const view = useSettingsView(!!hubState);
  const navStyle = useNavStyle();
  const standby = useStandbyMin();
  const { state } = useHub();
  const [sheet, setSheet] = useState<"sense" | "cloud" | "weather" | "life" | "line" | "keys" | "kasa" | null>(null);
  const [kasa, setKasa] = useState<KasaAuthInfo | null>(null);
  useEffect(() => { api<KasaAuthInfo>("GET", "/api/kasa/auth").then(setKasa).catch(() => setKasa(null)); }, [state?.plugs.length]);
  const [finding, setFinding] = useState(false);
  if (!state)
    return (
      <>
        <PageHeader title="設定" />
        <div className="mx-auto grid max-w-[112rem] gap-4 px-4 py-4 sm:px-6 lg:grid-cols-2 lg:px-8" aria-busy="true" aria-label="載入中">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-64 rounded-xl" />)}
        </div>
      </>
    );
  const set = state.settings;
  const metered = state.plugs.some((p) => p.mode === "metered");
  const bound = cloudBound(state.plugs).length;
  const weekly = set.weekly !== false;
  const remind = (set.remind || {}) as { long_on?: boolean; anomaly?: boolean };
  const putRemind = (k: keyof typeof remind, v: boolean, label: string) => put({ remind: { [k]: v } }, `${label}${v ? "已打開" : "已關閉"}`);
  const notifyCard = (
        <>
          <SCard id="s-notify" icon={Bell} title="送到哪">
            <LinkRow
              label={<>LINE{state.notify?.error && <Badge className="bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300">沒送出去</Badge>}</>}
              hint={state.notify?.line ? `已設定${state.notify.name ? `・${state.notify.name}` : ""}・每一則通知都會發` : "還沒設定・不用另外裝 App"}
              onClick={() => setSheet("line")}
            />
            <PushRows />
          </SCard>
          <SCard id="s-remind" icon={AlertCircle} title="要不要提醒">
            <SRow label="電器開太久" hint={<>{set.long_on_hours ? `開超過 ${set.long_on_hours} 小時` : "開太久"}就通知手機，每次開著只講一次；常開的、「出門」情境裡設成不動的不算。<a className="underline underline-offset-2" href="#settings/s-power">改時數</a></>}>
              <Switch checked={remind.long_on !== false} onCheckedChange={(v) => putRemind("long_on", v, "開太久通知")} aria-label="電器開太久通知手機" />
            </SRow>
            <SRow label="使用時間和平常不一樣" hint="某個電器最近 3 天開得比它自己平常久；每天早上 9 點檢查">
              <Switch checked={remind.anomaly !== false} onCheckedChange={(v) => putRemind("anomaly", v, "使用時間異常通知")} aria-label="使用時間異常通知" />
            </SRow>
            {metered && <LinkRow label="功率過高" hint="有計量的插座超過設定的瓦數 1 分鐘就通知；瓦數在「插座與用電」改" href="#settings/s-power" />}
          </SCard>
          <SCard id="s-report" icon={BarChart3} title="定期報告">
            <SRow wrap label="每週摘要" hint="每週日晚上 8 點，用通知傳這週插座開了多久、開最久的和網路狀況">
              <div className="flex items-center gap-3">
                <ReportPreview url="/api/weekly" title="這週的家" empty="這週還沒有資料" />
                <Switch checked={weekly} onCheckedChange={(v) => put({ weekly: v }, v ? "每週摘要已打開" : "每週摘要已關閉")} aria-label="每週摘要" />
              </div>
            </SRow>
            <SRow wrap label="每月報告" hint="每月 1 號早上 9 點，傳上個月插座開了多久、開最久的電器、網路斷線和常斷線的插座">
              <div className="flex items-center gap-3">
                <ReportPreview url="/api/report/monthly" title="上個月的家" empty="上個月還沒有資料" />
                <Switch checked={set.monthly !== false} onCheckedChange={(v) => put({ monthly: v }, v ? "每月報告已打開" : "每月報告已關閉")} aria-label="每月報告" />
              </div>
            </SRow>
          </SCard>
        </>);
  const lifeCard = (
          <SCard id="s-life" icon={CloudSun} title="天氣與生活資訊">
            <LinkRow
              label="天氣"
              hint={state.calendar.weather ? `${state.calendar.weather.place || "中央氣象署"}・現在、24 小時、一週預報` : "還沒有氣象署授權碼"}
              onClick={() => setSheet("weather")}
            />
            <LinkRow label="生活資訊" hint="垃圾車、公車、YouBike、停水停電；選清運點、路線、你家的路名，在「生活」頁" href="#life" />
            <WeatherKeys part="show" />
            <LinkRow
              label="天氣資料的授權碼"
              hint={`氣象署${state.calendar.weather ? "已設定" : "還沒設定"}・環境部（空氣品質）${state.calendar.weather?.air_key ? "已設定" : "還沒設定"}`}
              onClick={() => setSheet("keys")}
            />
          </SCard>);
  const lookCard = (
          <SCard id="s-look" icon={Palette} title="畫面">
            <SRow wrap label={<>畫面風格<Here /></>} hint="只換這台裝置的樣子；功能和資料都一樣，隨時可以換回來">
              <div className="w-56"><Segmented label="畫面風格" value={look} onChange={setLook} options={[["classic", "原本"], ["tech", "科技感"]]} /></div>
            </SRow>
            <div className="lg:hidden">
              <SRow wrap label={<>手機選單<Here /></>} hint="左上角「☰」打開全部頁面，或放在畫面下方（排程、網路裝置、設定在「更多」裡）；只換這台裝置">
                <div className="w-56"><Segmented label="手機選單" value={navStyle} onChange={setNavStyle} options={[["menu", "左上角 ☰"], ["tabs", "下方分頁"]]} /></div>
              </SRow>
              {navStyle === "tabs" && <BarTabsPicker />}
            </div>
            <SRow wrap label={<>待機畫面<Here /></>} hint="這台裝置沒人碰這麼久，就換成大時鐘和公車、垃圾車這些當下有用的事；碰一下回來。適合牆上的平板">
              <Select value={String(standby)} onValueChange={(v) => setStandbyMin(Number(v))}>
                <SelectTrigger className="w-32 bg-background" aria-label="待機畫面"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="0">不用</SelectItem>
                  {[1, 2, 5, 10, 30].map((n) => <SelectItem key={n} value={String(n)}>{n} 分鐘後</SelectItem>)}
                </SelectContent>
              </Select>
              <Button variant="outline" size="sm" onClick={previewStandby}>預覽</Button>
            </SRow>
            <SRow label="趣味小動畫" hint="全部關閉時畫面暗一下、有人回家小人走進門、使用時間比上月少噴彩帶…全家每台一起開關">
              <Switch
                checked={state.calendar.local?.fun !== false}
                aria-label="趣味小動畫"
                onCheckedChange={async (v) => {
                  try {
                    await api("PUT", "/api/local", { fun: v });
                    toast.success(v ? "小動畫已打開" : "小動畫已關閉");
                  } catch (e) {
                    toast.error("沒有成功", { description: (e as Error).message });
                  }
                }}
              />
            </SRow>
            <SRow label="深色、淺色" hint="跟著手機或電腦的系統設定自動切換，兩種風格都有深淺兩套" />
          </SCard>);
  const devCard = (
          <SCard id="s-dev" icon={Search} title="插座">
            <NetCheck s={state} />
            <LinkRow label={<>Wi-Fi 感測 <Badge variant="secondary">實驗</Badge></>} hint="用插座的訊號擾動，猜哪裡有人在走動" onClick={() => setSheet("sense")} />
            <LinkRow label="TP-Link 雲端" hint={`${bound ? `${bound} 個插座綁著 TP-Link 帳號` : "已和 TP-Link 帳號解除綁定"}・家庭中控和 Google Home 都不需要它`} onClick={() => setSheet("cloud")} />
            <LinkRow
              label={<>新款插座的帳號密碼{!!kasa?.need.length && <Badge className="bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300">{kasa.need.length} 個連不上</Badge>}</>}
              hint={kasa?.set ? `已設定・${kasa.username}` : "EP25、Tapo 這類新款才需要・還沒設定"}
              onClick={() => setSheet("kasa")}
            />
            <SRow label="找新插座" hint="每分鐘會自動找一次；剛插上的插座可以按這裡馬上找">
              <Button
                variant="outline"
                disabled={finding}
                onClick={async () => {
                  setFinding(true);
                  try {
                    await api("POST", "/api/discover");
                    toast.success("找好了");
                  } catch (e) {
                    toast.error("沒有成功", { description: (e as Error).message });
                  } finally {
                    setFinding(false);
                  }
                }}
              >
                {finding ? <Loader2 className="animate-spin" /> : <Search />}現在找
              </Button>
            </SRow>
          </SCard>);
  const powerCard = (
          <SCard id="s-power" icon={Zap} title="用電門檻">
            <SRow wrap label="開太久" hint="插座開超過這麼久，名稱下方會變橘色（常開的不算）。要不要通知手機，在「通知」">
              <SettingNumber k="long_on_hours" step={1} unit="小時" label="開太久" />
            </SRow>
            {metered && (
              <SRow wrap label="功率過高" hint="有計量的插座超過這個瓦數 1 分鐘就通知">
                <SettingNumber k="overload_watts" step={50} unit="W" label="功率過高" />
              </SRow>
            )}
            {metered && (
              <SRow wrap label="待機門檻" hint="有計量的插座開著但低於這個瓦數，就當作待機">
                <SettingNumber k="standby_watts" step={0.5} unit="W" label="待機門檻" />
              </SRow>
            )}
          </SCard>);

  const go = (to: string) => {
    location.hash = to ? `settings/${to}` : "settings";
    const el = to.startsWith("s-") ? document.getElementById(to) : null; // 同一頁裡的卡片：直接捲過去
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    else window.scrollTo({ top: 0 });
  };
  const cards: Record<CatKey, ReactNode> = {
    devices: <><DevicesCard /><RemoteCard /><Advanced hint="備用配對碼、自動認得的裝置、HTTPS 憑證" ids={["s-pair", "s-tls"]}><AccessCard /><TlsCard /></Advanced></>,
    notify: notifyCard,
    auto: <AutoCards s={state} />,
    cam: <><CameraLinkCard /><JetsonCard /></>,
    home: <>{powerCard}{devCard}</>,
    services: <><PrivacyView go={go} /><AskCard /><GoogleCard />{lifeCard}</>,
    look: lookCard,
    system: <><SystemCard s={state} /><SCard id="s-usage" icon={BarChart3} title="功能使用統計"><UsageList /></SCard></>,
  };
  const content = view === "setup" ? <SetupCard /> : view in cards ? cards[view as CatKey] : null;
  const title = view === "setup" ? "設定進度" : CATS.find((c) => c.key === view)?.title;

  return (
    <>
      <PageHeader title={title ? title : "設定"} sub={title ? undefined : "分類點進去看細項；也可以直接搜尋"}
        lead={title ? <Button variant="ghost" className="-ml-2 h-9 lg:hidden" onClick={() => go("")}><ChevronLeft />設定</Button> : undefined} />
      <div className="mx-auto grid max-w-[112rem] items-start gap-4 px-4 py-4 sm:px-6 lg:grid-cols-[22rem_1fr] lg:px-8">
        <div className={cn("min-w-0 space-y-4", title && "max-lg:hidden")}>
          <SettingsHome view={view} go={go} state={state} />
        </div>
        <div className={cn("min-w-0 space-y-4", !title && "max-lg:hidden")}>
          {content || <div className="max-lg:hidden">{cards.notify}</div>}
        </div>
      </div>
      <SenseSheet open={sheet === "sense"} onClose={() => setSheet(null)} />
      <CloudSheet open={sheet === "cloud"} onClose={() => setSheet(null)} />
      <WeatherSheet open={sheet === "weather"} onClose={() => setSheet(null)} />
      <LifeSheet open={sheet === "life"} onClose={() => setSheet(null)} />
      <LineSheet open={sheet === "line"} onClose={() => setSheet(null)} />
      <KasaAuthSheet open={sheet === "kasa"} onClose={() => setSheet(null)} info={kasa} onInfo={setKasa} />
      <Sheet open={sheet === "keys"} onOpenChange={(v) => !v && setSheet(null)} title="天氣資料的授權碼" description="只存在樹莓派上，不會再傳回瀏覽器" icon={<KeyRound />} wide>
        <div className="divide-y overflow-hidden rounded-xl border"><WeatherKeys part="keys" /></div>
      </Sheet>
    </>
  );
}
