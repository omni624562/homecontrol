import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Activity, CalendarClock, Check, Eye, House, Loader2, MessageSquareText, Mic, Power, Send, Star } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/responsive-sheet";
import { api, apiLines } from "@/lib/api";
import { applyAction } from "@/lib/actions";
import { useHub } from "@/lib/hub";
import type { AskAction } from "@/lib/types";
import { cn } from "@/lib/utils";

export const fmtUsd = (v: number) => `US$${(v || 0).toFixed(v >= 10 ? 1 : 2)}（約 NT$${Math.round((v || 0) * 32)}）`;

interface Msg {
  role: "user" | "assistant";
  content: string;
  actions?: AskAction[];
  error?: boolean;
  id?: number; // 正在寫的回答：用這個找到它
}

const Ctx = createContext<{ open: (ask?: unknown) => void } | null>(null); // open("問題")：打開並直接問這一句
export const useAsk = () => useContext(Ctx)!;

// 「問家裡」：整個 App 共用一份對話，關掉面板再打開還在
export function AskProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [seed, setSeed] = useState<string | null>(null);
  return (
    <Ctx.Provider value={{ open: (ask) => { setSeed(typeof ask === "string" && ask ? ask : null); setOpen(true); } }}>
      {children}
      <AskSheet open={open} onClose={() => setOpen(false)} msgs={msgs} setMsgs={setMsgs} seed={seed} clearSeed={() => setSeed(null)} />
    </Ctx.Provider>
  );
}

// 還沒設定：貼 API 金鑰
export function AskSetup() {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  return (
    <div className="space-y-3">
      <p className="leading-relaxed">要先貼上 Anthropic 的 API 金鑰（只存在樹莓派上，不會再顯示出來）。</p>
      <ol className="list-decimal space-y-1 pl-5 text-sm leading-relaxed text-muted-foreground">
        <li>到 <b className="text-foreground">console.anthropic.com</b> 登入，在「Billing」加一點額度（例如 5 美元）</li>
        <li>到「API Keys」按「Create Key」，複製 <code className="rounded bg-muted px-1">sk-ant-</code> 開頭的金鑰</li>
        <li>貼到下面，按「儲存」</li>
      </ol>
      <form
        className="flex gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!key.trim()) return setErr("請貼上金鑰");
          setBusy(true);
          try {
            await api("PUT", "/api/assistant", { key: key.trim() });
            toast.success("已儲存金鑰，可以開始問了");
            setKey("");
          } catch (x) {
            setErr((x as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <Input type="password" value={key} onChange={(e) => { setKey(e.target.value); setErr(""); }} placeholder="sk-ant-…" autoComplete="off" aria-label="API 金鑰" className="h-11" />
        <Button type="submit" className="h-11" disabled={busy}>{busy && <Loader2 className="animate-spin" />}儲存</Button>
      </form>
      {err && <p role="alert" className="text-sm text-destructive">{err}</p>}
      <p className="text-sm leading-relaxed text-muted-foreground">費用照用量計：預設用 Claude Opus 5.5，一次大約 NT$0.5；可以在「設定 → 外部服務與隱私 → 問家裡」改成 Claude Haiku 5.5，便宜約 40 倍。</p>
    </div>
  );
}

// 模型偶爾還是會寫 **粗體**：顯示成粗體，不要把星號露出來
const rich = (t: string) => t.split(/\*\*([^*\n]+)\*\*/).map((x, i) => (i % 2 ? <b key={i}>{x}</b> : x));

const SUGG = ["客廳的燈都關掉", "還有哪些東西開著？", "這個月哪個最耗電？", "昨天誰最晚回家？", "明天有垃圾車嗎？", "平日天黑開客廳立燈、11 點關", "訊號地圖哪裡訊號最弱？", "昨晚哪裡有動靜？"];

type SR = { lang: string; interimResults: boolean; continuous: boolean; onresult: (e: { results: ArrayLike<{ isFinal: boolean } & ArrayLike<{ transcript: string }>> }) => void; onend: () => void; onerror: (e: { error: string }) => void; start: () => void; stop: () => void };

function AskSheet({ open, onClose, msgs, setMsgs, seed, clearSeed }: { open: boolean; onClose: () => void; msgs: Msg[]; setMsgs: React.Dispatch<React.SetStateAction<Msg[]>>; seed: string | null; clearSeed: () => void }) {
  const { state } = useHub();
  const st = state?.assistant;
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [doing, setDoing] = useState(""); // 正在查什麼
  const turn = useRef(0); // 每問一次加一；重新開始之後，舊的回答不要再寫進來
  const acting = useRef(new Set<string>()); // 正在執行的卡片：連按兩下也只做一次
  const [listening, setListening] = useState(false);
  const rec = useRef<SR | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const W = window as unknown as { SpeechRecognition?: new () => SR; webkitSpeechRecognition?: new () => SR };
  const SRC = window.isSecureContext ? W.SpeechRecognition || W.webkitSpeechRecognition : undefined;
  const model = st?.models.find((m) => m.id === st.model)?.name || "Claude";

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [msgs, busy]);

  // 關掉麥克風，之後才到的辨識結果也不要（不然會蓋掉使用者改過、或已經送出的字）
  const hush = () => {
    const r = rec.current;
    rec.current = null;
    r?.stop();
    setListening(false);
  };
  useEffect(() => {
    if (!open) hush(); // 面板關了就不再聽
    else if (st?.configured) api("POST", "/api/assistant/warm").catch(() => {}); // 先接好連線，第一句才不用多等
  }, [open, st?.configured]);
  useEffect(() => hush, []);

  const send = async (text?: string) => {
    const t = (text ?? draft).trim();
    if (!t || busy) return;
    hush();
    const next = [...msgs, { role: "user" as const, content: t }];
    setMsgs(next);
    setDraft("");
    setBusy(true);
    setDoing("");
    const id = ++turn.current;
    const live = () => turn.current === id;
    // 一邊收一邊寫進同一個泡泡
    const put = (fn: (m: Msg) => Msg) =>
      live() && setMsgs((ms) => (ms.some((m) => m.id === id) ? ms.map((m) => (m.id === id ? fn(m) : m)) : [...ms, fn({ role: "assistant", content: "", id })]));
    let ended = false;
    try {
      const hist = next.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content }));
      await apiLines("POST", "/api/assistant/chat", { messages: hist, stream: true }, (x) => {
        const ev = x as { text?: string; clear?: boolean; doing?: string; error?: string; done?: { reply: string; actions: AskAction[] } };
        if (ev.text) {
          put((m) => ({ ...m, content: m.content + ev.text }));
        } else if (ev.clear) {
          put((m) => ({ ...m, content: "" }));
        } else if (ev.doing) {
          if (live()) setDoing(ev.doing);
        } else if (ev.error) {
          throw new Error(ev.error);
        } else if (ev.done) {
          ended = true;
          const { reply, actions } = ev.done;
          put((m) => ({ ...m, content: reply, actions, id: undefined }));
        }
      });
      if (!ended) throw new Error("回答到一半斷線了，再問一次；要是有叫它開關東西，先看一下有沒有做");
    } catch (err) {
      const msg = (err as Error).message;
      if (!ended) put((m) => ({ ...m, content: `沒有成功：${msg}`, error: true, id: undefined }));
    } finally {
      if (live()) {
        setBusy(false);
        setDoing("");
      }
      setTimeout(() => input.current?.focus(), 50);
    }
  };

  // 從首頁帶著問題打開：直接送出那一句
  const sendRef = useRef(send);
  sendRef.current = send;
  useEffect(() => {
    if (!open || !seed || !st?.configured || busy) return; // 上一句還沒答完：答完再送，不要丟掉
    clearSeed();
    sendRef.current(seed);
  }, [open, seed, st?.configured, clearSeed, busy]);

  // 卡片上的動作：使用者按了才真的做
  const act = async (mi: number, x: AskAction, skip: boolean) => {
    const set = (patch: Partial<AskAction>) =>
      setMsgs((ms) => ms.map((m, i) => (i !== mi ? m : { ...m, actions: m.actions?.map((a) => (a.id === x.id ? { ...a, ...patch } : a)) })));
    if (acting.current.has(x.id)) return;
    if (skip) return set({ state: "skip" });
    acting.current.add(x.id);
    set({ state: "doing", err: undefined });
    try {
      await applyAction(x);
      set({ state: "done" });
    } catch (err) {
      set({ state: "err", err: (err as Error).message });
    } finally {
      acting.current.delete(x.id);
    }
  };

  // 用說的只填字，不會自己送出：講話中間停一下，瀏覽器就會當成一句說完，自動送出會把話切斷
  const mic = () => {
    if (!SRC) return;
    if (listening) return rec.current?.stop(); // 最後幾個字還會進來
    const before = draft.trim(); // 接在已經有的字後面：停下來再按一次可以繼續講
    const r = new SRC();
    r.lang = "zh-TW";
    r.interimResults = true;
    r.continuous = !/Android/i.test(navigator.userAgent); // 停頓也繼續聽；Android 的 Chrome 開這個會把同一句重複好幾次，所以停頓後要再按一次
    r.onresult = (e) => {
      if (rec.current !== r) return;
      setDraft(before + Array.from(e.results).map((x) => x[0].transcript).join(""));
    };
    r.onend = () => {
      if (rec.current !== r) return;
      rec.current = null;
      setListening(false);
      input.current?.focus();
    };
    r.onerror = (e) => rec.current === r && e.error !== "aborted" && toast.error(e.error === "not-allowed" ? "瀏覽器不允許用麥克風（要用 https 或在瀏覽器設定裡允許）" : e.error === "no-speech" ? "沒有聽到聲音，再按一次麥克風" : `語音辨識沒有成功：${e.error}`);
    rec.current = r;
    setListening(true);
    r.start();
  };

  const ActIcon = (k: AskAction["kind"]) =>
    k === "schedule" ? CalendarClock : k === "scene" ? Star : k === "vision_on" ? Eye : k === "arrive" ? House : k === "motion" ? Activity : Power;
  const creates = (x: AskAction) => ["schedule", "scene", "arrive", "motion"].includes(x.kind);

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => !v && onClose()}
      title="問家裡"
      description={st?.configured ? `${model}・打字或按麥克風說話` : "用 Claude 打字或說話控制家裡"}
      icon={<MessageSquareText />}
      wide
    >
      {!st?.configured ? (
        <AskSetup />
      ) : (
        <div className="flex min-h-[50vh] flex-col gap-3">
          <div className="flex-1 space-y-3" aria-live="polite">
            {msgs.length === 0 && (
              <div className="space-y-2">
                <p className="text-muted-foreground">可以這樣問：</p>
                <div className="flex flex-wrap gap-2">
                  {SUGG.map((t) => (
                    <Button key={t} variant="outline" className="h-auto rounded-full py-2 whitespace-normal" onClick={() => send(t)}>{t}</Button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => (m.id && !m.content ? null : (
              <div key={i} className={cn("flex flex-col gap-2", m.role === "user" ? "items-end" : "items-start")}>
                <div
                  className={cn(
                    "max-w-[85%] rounded-2xl px-4 py-2.5 leading-relaxed whitespace-pre-wrap",
                    m.role === "user" ? "rounded-br-md bg-primary text-primary-foreground" : "rounded-bl-md bg-muted",
                    m.error && "bg-destructive/10 text-destructive",
                  )}
                >
                  {m.role === "assistant" ? rich(m.content) : m.content}
                </div>
                {m.actions?.filter((x) => x.kind === "look").map((x, k) => (
                  <span key={`look${k}`} className="flex items-center gap-1.5 text-xs text-muted-foreground"><Eye className="size-3.5" />{x.label}</span>
                ))}
                {m.actions?.filter((x) => x.kind !== "look").map((x) => {
                  const I = ActIcon(x.kind);
                  const btn = x.rule_id ? "修改" : creates(x) ? "建立" : x.kind === "vision_on" ? "打開" : "確認";
                  return (
                    <div key={x.id} className="flex w-full max-w-[85%] flex-wrap items-center gap-3 rounded-xl border bg-background p-3">
                      <I className="size-5 shrink-0 text-primary" />
                      <span className="min-w-0 flex-1 leading-relaxed">{x.label}</span>
                      {x.state === "done" ? (
                        <span className="inline-flex items-center gap-1 text-sm font-medium text-emerald-600"><Check className="size-4" />{x.rule_id ? "已修改" : creates(x) ? "已建立" : x.kind === "vision_on" ? "已打開，再問一次" : "已執行"}</span>
                      ) : x.state === "skip" ? (
                        <span className="text-sm text-muted-foreground">不用了</span>
                      ) : x.state === "err" ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm text-destructive">沒有成功：{x.err || "失敗"}</span>
                          <Button variant="outline" size="sm" onClick={() => act(i, x, false)}>再試一次</Button>
                        </div>
                      ) : x.state === "doing" ? (
                        <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" />處理中</span>
                      ) : (
                        <div className="flex gap-2">
                          <Button variant="ghost" size="sm" onClick={() => act(i, x, true)}>不要</Button>
                          <Button size="sm" onClick={() => act(i, x, false)}>{btn}</Button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )))}
            {busy && !msgs.some((m) => m.id && m.content) && (
              <div className="flex w-fit items-center justify-center gap-1 rounded-2xl rounded-bl-md bg-muted px-4 py-3.5" aria-label="思考中">
                {doing && <span className="mr-1 text-sm text-muted-foreground">{doing}</span>}
                {[0, 150, 300].map((d) => <i key={d} className="size-1.5 animate-bounce rounded-full bg-muted-foreground" style={{ animationDelay: `${d}ms` }} />)}
              </div>
            )}
            <div ref={end} />
          </div>

          <div className="sticky -bottom-6 -mx-6 -mb-6 space-y-2 border-t bg-background/95 px-6 py-3 backdrop-blur max-md:-mx-4 max-md:px-4">
            <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); send(); }}>
              {SRC && (
                <Button type="button" size="icon" variant={listening ? "destructive" : "outline"} className={cn("size-11 shrink-0", listening && "animate-pulse")} onClick={mic} aria-label={listening ? "停止" : "用說的"}>
                  <Mic />
                </Button>
              )}
              <textarea
                ref={input}
                rows={1}
                value={draft}
                onChange={(e) => { hush(); setDraft(e.target.value); }}
                onKeyDown={(e) => {
                  if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return; // 選字中的 Enter 不是送出
                  e.preventDefault();
                  send();
                }}
                placeholder={listening ? "請說…說完按送出" : "想做什麼、想知道什麼？"}
                autoComplete="off"
                aria-label="問題"
                disabled={busy}
                className="field-sizing-content max-h-36 min-h-11 w-full min-w-0 flex-1 resize-none rounded-md border border-input bg-transparent px-3 py-2.5 text-base leading-snug shadow-xs outline-none transition-[color,box-shadow] placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"
              />
              <Button type="submit" className="h-11" disabled={busy || !draft.trim()} aria-label="送出">
                {busy ? <Loader2 className="animate-spin" /> : <Send />}<span className="max-sm:hidden">送出</span>
              </Button>
            </form>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {msgs.length > 0 && <><button className="text-primary hover:underline" onClick={() => { turn.current++; setMsgs([]); setBusy(false); setDoing(""); }}>重新開始</button>・</>}
              每次提問會把需要的家裡資料（裝置名稱、開關狀態、誰在家、進出時間）送到 Anthropic 處理{SRC ? "；用說的會經過瀏覽器的語音辨識（Google）" : ""}。本月用了約 {fmtUsd(st.month_usd)}。
            </p>
          </div>
        </div>
      )}
    </Sheet>
  );
}
