import { useCallback, useEffect, useReducer, useState } from "react";
import { api, isDenied } from "@/lib/api";

// 每個網址上次拿到的資料（這次打開網站的期間）：換頁再回來先看到它，不用從灰色方塊等起。
// 同一個網址好幾個地方在用時共用同一份：一個地方按了按鈕，其他地方也跟著變
const last = new Map<string, unknown>();
const seq = new Map<string, number>();
const watch = new Map<string, Set<() => void>>();
const wrote = new Map<string, number>(); // 這個網址的資料換過幾次
const next = (path: string) => { const n = (seq.get(path) || 0) + 1; seq.set(path, n); return n; };

/** 讀一個網址的資料。
 * - 有上次的先給，同時重讀；every（毫秒）有給就定時重讀，也可以看資料決定（正在做的時候讀密一點）
 * - path 給空的就先不讀
 * - 晚到的舊回應不會蓋掉新的（換了天數、剛按過按鈕的時候）
 * - 讀不到：err 有字，10 秒後自己再試
 * - denied：這台沒有權限看（不是壞掉），不會一直重試
 * - fresh：這次打開之後讀到過；還沒有的話看到的是上次的，不要拿它當底去改「整份一起存」的東西 */
export function useLoad<T>(path: string, every: number | ((d: T | null) => number) = 0) {
  const [, draw] = useReducer((x: number) => x + 1, 0);
  const [bad, setBad] = useState<{ path: string; msg: string; denied: boolean } | null>(null);
  const [got, setGot] = useState("");
  const [n, setN] = useState(0);
  const d = (last.get(path) as T | undefined) ?? null;
  const ms = typeof every === "function" ? every(d) : every;
  const put = useCallback((v: T) => { last.set(path, v); wrote.set(path, (wrote.get(path) || 0) + 1); setBad(null); setGot(path); watch.get(path)?.forEach((f) => f()); }, [path]);
  const set = useCallback((v: T) => { next(path); put(v); }, [path, put]);
  useEffect(() => {
    if (!path) return;
    const all = watch.get(path) || new Set();
    watch.set(path, all.add(draw));
    return () => { all.delete(draw); };
  }, [path]);
  useEffect(() => {
    if (!path) return;
    let live = true;
    let timer: number | undefined;
    const go = async () => {
      const my = next(path), had = wrote.get(path);
      let wait = ms;
      try {
        const v = await api<T>("GET", path);
        if (my === seq.get(path)) put(v);
        if (live) { setBad(null); setGot(path); }
      } catch (e) {
        const denied = isDenied(e);
        wait = denied ? ms && Math.max(ms, 300000) : 10000;
        // 讀的時候別的地方已經拿到新的（剛存好）：這次的失敗不用講
        if (live && (denied || wrote.get(path) === had)) setBad({ path, msg: (e as Error).message || "讀不到", denied });
      }
      if (live && wait) timer = window.setTimeout(() => { void go(); }, wait);
    };
    void go();
    return () => { live = false; window.clearTimeout(timer); };
  }, [path, ms, n, put]);
  return { d, set, err: bad?.path === path ? bad.msg : "", denied: bad?.path === path && bad.denied, fresh: got === path, retry: useCallback(() => setN((x) => x + 1), []) };
}
