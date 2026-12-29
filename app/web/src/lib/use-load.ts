import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api } from "@/lib/api";

// 每個網址上次拿到的資料（這次打開網站的期間）：換頁再回來先看到它，不用從灰色方塊等起
const last = new Map<string, unknown>();

/** 讀一個網址的資料。
 * - 有上次的先給，同時重讀；every（毫秒）有給就定時重讀
 * - 晚到的舊回應不會蓋掉新的（換了天數、剛按過按鈕的時候）
 * - 讀不到：err 有字，10 秒後自己再試 */
export function useLoad<T>(path: string, every = 0) {
  const [, draw] = useReducer((x: number) => x + 1, 0);
  const [bad, setBad] = useState<{ path: string; msg: string } | null>(null);
  const [n, setN] = useState(0);
  const seq = useRef(0);
  const set = useCallback((v: T) => { seq.current++; last.set(path, v); setBad(null); draw(); }, [path]);
  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    const go = async () => {
      const my = ++seq.current;
      let wait = every;
      try {
        const v = await api<T>("GET", path);
        if (live && my === seq.current) set(v);
      } catch (e) {
        wait = 10000;
        if (live && my === seq.current) setBad({ path, msg: (e as Error).message || "讀不到" });
      }
      if (live && wait) timer = window.setTimeout(() => { void go(); }, wait);
    };
    void go();
    return () => { live = false; window.clearTimeout(timer); };
  }, [path, every, n, set]);
  return { d: (last.get(path) as T | undefined) ?? null, set, err: bad?.path === path ? bad.msg : "", retry: useCallback(() => setN((x) => x + 1), []) };
}
