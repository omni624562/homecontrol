import { useCallback, useEffect, useRef, useState } from "react";

/** 按一下就存的設定：畫面馬上變，一次只送一個（連按只送最後的樣子），存的時候不被伺服器舊的值蓋掉；沒存成功就跳回去。
 * save 回傳有沒有成功（沒成功的提示它自己講） */
export function useSaved<T>(server: T, save: (v: T) => Promise<boolean>) {
  const [local, setLocal] = useState<{ v: T } | null>(null);
  const want = useRef<{ v: T } | null>(null);
  const busy = useRef(false);
  const now = useRef({ server, save });
  const same = !!local && JSON.stringify(local.v) === JSON.stringify(server);
  useEffect(() => { now.current = { server, save }; });
  const drop = useCallback(() => { want.current = null; setLocal(null); }, []);
  useEffect(() => { if (same && !busy.current) drop(); }, [same, drop]);
  const set = useCallback((next: T | ((v: T) => T)) => {
    const cur = want.current ? want.current.v : now.current.server;
    want.current = { v: typeof next === "function" ? (next as (v: T) => T)(cur) : next };
    setLocal(want.current);
    if (busy.current) return;
    busy.current = true;
    void (async () => {
      let ok = false;
      let sent = want.current;
      do {
        sent = want.current;
        ok = !!sent && await now.current.save(sent.v).catch(() => false);
      } while (want.current && want.current !== sent);
      busy.current = false;
      if (!ok) drop();
      else setTimeout(() => { if (!busy.current && want.current === sent) drop(); }, 4000); // 伺服器推新的來之前先留著
    })();
  }, [drop]);
  return [local ? local.v : server, set] as const;
}

/** 「新增」這種按兩下會變成兩筆的按鈕：做完之前不會再做一次。 */
export function useOnce() {
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const run = useCallback(async (fn: () => Promise<unknown>) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    try { await fn(); } finally { lock.current = false; setBusy(false); }
  }, []);
  return [busy, run] as const;
}
