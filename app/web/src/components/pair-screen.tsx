import { setOutside } from "@/lib/logout";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Fingerprint, Home, KeyRound, Loader2, Lock, Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api, LEGACY_ADMIN } from "@/lib/api";
import { passkeySupported, registerPasskey, verifyPasskey } from "@/lib/passkey";
import { askNotify, enablePushQuiet, isMobile } from "@/lib/push";
import { bindAtHome, keepProving, prove } from "@/lib/devkey";

// 配對：區網裡的裝置要先輸入一次 6 位數配對碼，才能控制插座。
// 配對碼從已經配對的裝置（管理 → 裝置與權限 → 進階）或手機通知拿。

interface AuthStatus {
  paired: boolean;
  outside?: boolean;
  passkey?: boolean; // 在外面：通行證對了，但還要按指紋
  enroll?: boolean; // 剛換到網址：還沒有通行金鑰，可以在這裡新增第一把
  proof?: boolean; // 在外面：要先用這個瀏覽器的裝置金鑰簽名（通行證被複製到別台會卡在這裡）
  dk?: boolean; // 這台裝置登記過裝置金鑰了沒
  idle_s?: number; // 在外面閒置幾秒要重按指紋
  push?: boolean; // 這台綁過推播：可以把驗證碼推播回來，自己重新新增通行金鑰
  can_send: boolean;
  locked_for: number;
}

export function PairGate({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [error, setError] = useState(false);
  const tried = useRef(false);
  const load = (): Promise<void> =>
    fetch("/api/auth")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(async (s: AuthStatus) => {
        // 從別的位址（例如用 IP 開的那一頁）帶著一次性通行碼過來：自動配對，不用再手動輸入
        const token = new URLSearchParams(location.search).get("handoff");
        if (token) {
          history.replaceState(null, "", location.pathname + location.hash);
          if (!s.paired && !s.passkey) {
            try {
              await fetch("/api/auth/handoff/claim", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) }).then((r) => (r.ok ? r : Promise.reject()));
              location.reload();
              return;
            } catch {
              /* 通行碼過期或用過了：照平常顯示 */
            }
          }
        }
        // 在外面、短期通行證沒了：用裝置金鑰簽一次再問。簽不出來（金鑰不見了）就往下，改用通行金鑰重綁
        if (s.proof && !tried.current) {
          tried.current = true;
          if (await prove()) return load();
        }
        // 在家：這個瀏覽器還沒登記裝置金鑰的話，順手登記（之後在外面就多一層保護）
        if (s.paired && !s.outside && s.dk === false) bindAtHome();
        setOutside(!!s.outside && s.paired, s.idle_s || 0);
        setStatus(s);
        setError(false);
      })
      .catch(() => setError(true));
  useEffect(() => {
    if (location.hash === "#legacy-admin") void api("GET", LEGACY_ADMIN.backup).catch(() => {});
    load();
    const on = () => {
      setStatus((s) => (s ? { ...s, paired: false } : s));
      tried.current = false; // 可能只是短期通行證過期：再用裝置金鑰簽一次
      load(); // 重新問一次：是沒配對，還是在外面要按指紋
    };
    addEventListener("plughub:unpaired", on);
    const stop = keepProving();
    return () => { removeEventListener("plughub:unpaired", on); stop(); };
  }, []);
  if (error && !status)
    return (
      <Center>
        <p className="text-muted-foreground">連不上樹莓派</p>
        <Button variant="outline" onClick={load}>再試一次</Button>
      </Center>
    );
  if (!status) return null;
  if (status.paired) return <>{children}</>;
  if (status.outside && status.passkey) return <PasskeyScreen enroll={!!status.enroll} push={!!status.push} idle={status.idle_s || 0} onDone={() => location.reload()} onRefresh={load} />;
  if (status.outside) return <OutsideScreen />;
  return <PairScreen canSend={status.can_send} onDone={() => location.reload()} />;
}

// 從外面連進來、但這台還沒核准：什麼資料都不給看、也不能配對
function OutsideScreen() {
  return (
    <Center>
      <Card className="w-full max-w-sm items-center gap-3 px-6 py-7 text-center">
        <div className="flex size-14 items-center justify-center rounded-2xl bg-muted"><Lock className="size-7 text-foreground/70" /></div>
        <h1 className="text-xl font-bold">這台不能在外面用</h1>
        <p className="leading-relaxed text-muted-foreground">回到家連上家裡的 Wi-Fi 配對一次，再請家人在「管理 → 裝置與權限」打開這台。</p>
      </Card>
      <p className="text-center text-sm text-muted-foreground">從外面看不到家裡的資料，也不能輸入配對碼。</p>
    </Center>
  );
}

// 從外面連進來：通行證對了，還要按一次指紋（通行金鑰）確認是本人
function PasskeyScreen({ enroll, push, idle, onDone, onRefresh }: { enroll: boolean; push: boolean; idle: number; onDone: () => void; onRefresh: () => void }) {
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [fallback, setFallback] = useState(false); // 備用的路平常收起來，免得看起來像必須做的步驟
  const [note, setNote] = useState<{ text: string; bad?: boolean } | null>(null);
  const check = async (c: string) => {
    setNote(null);
    try {
      await api("POST", "/api/passkeys/push-code/verify", { code: c });
      onRefresh(); // 對了：這個畫面會變成「新增通行金鑰」
    } catch (e) {
      setNote({ text: (e as Error).message, bad: true });
    }
  };
  useEffect(() => {
    // 點推播通知進來的：網址帶著驗證碼，自動填入
    const c = new URLSearchParams(location.search).get("pkcode");
    if (!c) return;
    history.replaceState(null, "", location.pathname + location.hash);
    setFallback(true);
    setSent(true);
    setCode(c);
    check(c);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const sendCode = async () => {
    setNote(null);
    try {
      await api("POST", "/api/passkeys/push-code");
      setSent(true);
      setNote({ text: "送出了：看這台裝置的通知，點它就會自動填入" });
    } catch (e) {
      setNote({ text: (e as Error).message, bad: true });
    }
  };
  useEffect(() => {
    // 等別台裝置按「讓它新增」：一被允許，這裡就自動變成新增畫面
    if (enroll) return;
    const t = setInterval(() => { if (!document.hidden) onRefresh(); }, 4000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enroll]);
  const [msg, setMsg] = useState("");
  const can = passkeySupported();
  const go = async () => {
    setBusy(true);
    setMsg("");
    try {
      if (enroll) {
        // 手機、平板順便把推播備援打開（權限要在按下去的這一刻問）；電腦不主動開，推播以行動裝置為主
        const allowed = isMobile() ? await askNotify() : false;
        await registerPasskey();
        if (isMobile()) await enablePushQuiet(allowed); // 沒開成不影響，之後可以在設定裡再開
      } else await verifyPasskey();
      onDone();
    } catch (e) {
      setMsg((e as Error).message);
      setBusy(false);
    }
  };
  const how = unlockHow();
  const mobile = isMobile();
  return (
    <main className="flex min-h-dvh flex-col bg-background px-7 pt-12 pb-9 md:px-10 md:pt-8 md:pb-8">
      <div className="flex items-center gap-2.5">
        <div className="flex size-9 items-center justify-center rounded-[10px] bg-muted"><Home className="size-5 text-primary" /></div>
        <span className="text-[17px] font-bold">家庭中控</span>
      </div>
      <div className="flex flex-1 flex-col md:items-center md:justify-center md:gap-5">
        <div className="flex flex-1 flex-col md:w-[440px] md:flex-none md:rounded-[20px] md:bg-card md:px-10 md:pt-10 md:pb-8 md:shadow-2xl">
          <div className="flex flex-1 flex-col items-center justify-center gap-4 text-center md:flex-none">
            <div className="flex size-24 items-center justify-center rounded-full bg-primary/10 md:size-20"><Fingerprint className="size-12 text-primary md:size-10" strokeWidth={1.6} /></div>
            {enroll ? (
              <h1 className="text-2xl font-extrabold leading-snug">幫這台裝置新增通行金鑰</h1>
            ) : (
              <h1 className="text-[26px] font-extrabold leading-snug md:text-2xl">在外面連線<span className="max-md:hidden">，</span><br className="md:hidden" />先確認是你</h1>
            )}
            <p className="leading-relaxed text-muted-foreground">
              {enroll
                ? "從外面連進來一律要通行金鑰。這台還沒有，10 分鐘內在這裡新增一把（指紋、臉、螢幕鎖或 Windows Hello），之後在外面就用它進來。" + (mobile ? "會順便問要不要允許通知，請選允許：哪天金鑰失效，可以把驗證碼推播到這支手機，自己重新新增。" : "")
                : <>{how.desc}<br />{idle ? `${idleText(idle)}內不用再按` : "之後一段時間內不用再按"}</>}
            </p>
          </div>
          <div className="flex flex-col items-center gap-3 pt-6">
            {msg && <p role="alert" className="text-center text-sm text-destructive">{msg}</p>}
            <Button className="h-14 w-full rounded-2xl text-lg font-bold md:h-[52px] md:text-[17px]" disabled={busy || !can} onClick={go}>
              {busy && <Loader2 className="animate-spin" />}{enroll ? "新增通行金鑰" : `用 ${how.word} 解鎖`.replace("用 指紋", "用指紋")}
            </Button>
            {!can && <p className="text-center text-sm text-destructive">這個瀏覽器不支援通行金鑰，換用 Chrome 或 Safari 開。</p>}
            {!enroll && push && !fallback && (
              <button type="button" className="p-2 text-[15px] text-foreground/80 underline underline-offset-4 hover:text-foreground" onClick={() => setFallback(true)}>
                {mobile ? `${how.word}不能用了？` : "沒辦法解鎖？"}
              </button>
            )}
            {!enroll && push && fallback && (
              <div className="w-full space-y-2 border-t pt-3 text-left">
                <p className="text-sm leading-relaxed text-muted-foreground">平常不用這個。通行金鑰壞了、被移除時才用：把驗證碼推播到這台，確認是同一台裝置後就能重新新增。</p>
                {sent && (
                  <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); check(code); }}>
                    <Input id="pk-code" inputMode="numeric" autoComplete="one-time-code" maxLength={9} placeholder="8 位數驗證碼" value={code}
                      onChange={(e) => setCode(e.target.value)} className="h-11 flex-1 text-center text-lg tracking-widest tabular-nums" />
                    <Button type="submit" className="h-11" disabled={code.replace(/\D/g, "").length !== 8}>確認</Button>
                  </form>
                )}
                <Button variant="outline" className="h-11 w-full" onClick={sendCode}><Send />{sent ? "再送一次" : "把驗證碼推播到這台"}</Button>
                {note && <p role="status" className={note.bad ? "text-sm text-destructive" : "text-sm text-emerald-700 dark:text-emerald-400"}>{note.text}</p>}
              </div>
            )}
          </div>
        </div>
        {!enroll && (!push || fallback) && (
          <p className="mt-4 max-w-md text-center text-sm leading-relaxed text-muted-foreground md:mt-0">這台裝置沒有通行金鑰、也收不到推播？在另一台已經能用的裝置（家裡的、連著 VPN 的，或已經解鎖的）打開「管理 → 裝置與權限」，在這台旁邊按「讓它新增」，這個畫面就會自動變成新增。確認之前看不到家裡的任何資料。</p>
        )}
        {!enroll && push && !fallback && (
          <p className="max-w-md text-center text-sm text-muted-foreground max-md:hidden">在家裡的網路不用確認；從外面連進來才需要，避免別人拿到網址就能開你家的電器。</p>
        )}
      </div>
    </main>
  );
}

// 解鎖按鈕用這台裝置自己的說法：iPhone 是 Face ID、Mac 是 Touch ID、Windows 是 Windows Hello
function unlockHow(): { word: string; desc: string } {
  const ua = navigator.userAgent;
  if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return { word: "Face ID", desc: "用 Face ID、Touch ID 或密碼確認一次" };
  if (/Android/i.test(ua)) return { word: "指紋", desc: "用指紋、臉或螢幕鎖確認一次" };
  if (/Windows/i.test(ua)) return { word: "Windows Hello", desc: "用這台電腦的 Windows Hello、指紋或 PIN 確認一次" };
  if (/Macintosh/i.test(ua)) return { word: "Touch ID", desc: "用這台電腦的 Touch ID 或密碼確認一次" };
  return { word: "指紋", desc: "用這台裝置的指紋、臉或螢幕鎖確認一次" };
}

function idleText(sec: number): string {
  const m = Math.round(sec / 60);
  if (m >= 1440 && m % 1440 === 0) return `${m / 1440} 天`;
  if (m >= 60 && m % 60 === 0) return `${m / 60} 小時`;
  return `${m} 分鐘`;
}

function Center({ children }: { children: ReactNode }) {
  return <main className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-background p-4">{children}</main>;
}

function PairScreen({ canSend, onDone }: { canSend: boolean; onDone: () => void }) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null);

  const pair = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await api("POST", "/api/auth/pair", { code, name });
      onDone();
    } catch (err) {
      setMsg({ text: (err as Error).message, bad: true });
      setBusy(false);
    }
  };
  const send = async () => {
    try {
      await api("POST", "/api/auth/send-code");
      setMsg({ text: "配對碼已經送到手機通知（LINE），10 分鐘內有效" });
    } catch (err) {
      setMsg({ text: (err as Error).message, bad: true });
    }
  };

  return (
    <Center>
      <Card className="w-full max-w-sm gap-5 p-6">
        <div className="flex items-center gap-3">
          <div className="flex size-10 items-center justify-center rounded-lg border bg-muted/60"><KeyRound className="size-5" /></div>
          <div>
            <h1 className="text-xl font-bold tracking-tight">配對這台裝置</h1>
            <p className="text-sm text-muted-foreground">輸入一次，之後就記住了</p>
          </div>
        </div>
        <form onSubmit={pair} className="space-y-3">
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">6 位數配對碼</span>
            <Input
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9 ]*"
              maxLength={7}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="h-12 text-center text-2xl tracking-[0.4em] tabular-nums"
              autoFocus
              required
            />
          </label>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">這台裝置的名字 <span className="text-muted-foreground">（選填）</span></span>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：媽媽的手機" maxLength={40} />
          </label>
          {msg && <p role="status" className={msg.bad ? "text-sm text-destructive" : "text-sm text-emerald-700 dark:text-emerald-400"}>{msg.text}</p>}
          <Button type="submit" className="h-11 w-full" disabled={busy || code.replace(/\D/g, "").length !== 6}>
            {busy && <Loader2 className="animate-spin" />}配對
          </Button>
        </form>
        <div className="space-y-2 border-t pt-4 text-sm leading-relaxed text-muted-foreground">
          <p>家人的手機在「管理 → 網路 → 誰在家」登記後會自動認得，不用配對碼；家裡的平板可以在「管理 → 網路」點那台裝置、打開「不用配對」。</p>
          <p className="font-medium text-foreground">配對碼在哪裡？</p>
          <p>在已經能用的手機或電腦：管理 → 裝置與權限 → 進階 →「新增裝置」。更快的方式是請它在「管理 → 裝置與權限」按「加一台」，產生 QR code 給這台掃。</p>
          {canSend && (
            <Button variant="outline" size="sm" onClick={send}><Send />傳配對碼到手機通知</Button>
          )}
          <p>
            或在樹莓派上執行 <code className="rounded bg-muted px-1 py-0.5 text-xs">docker exec plughub python -m plughub.auth</code>
          </p>
        </div>
      </Card>
    </Center>
  );
}
