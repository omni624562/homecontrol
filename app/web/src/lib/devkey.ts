// 裝置金鑰：這個瀏覽器自己的一把簽名金鑰，私鑰設成程式讀不出來（non-extractable），存在瀏覽器的資料庫裡。
// 從外面連的時候，要用它簽伺服器出的題目，才換得到 20 分鐘的短期通行證；通行證被複製到別台也沒用。

const DB = "plughub";
const STORE = "keys";
const ID = "device";

function open(): Promise<IDBDatabase> {
  return new Promise((ok, bad) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => ok(r.result);
    r.onerror = () => bad(r.error);
  });
}

function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return open().then((db) => new Promise<T>((ok, bad) => {
    const r = fn(db.transaction(STORE, mode).objectStore(STORE));
    r.onsuccess = () => ok(r.result);
    r.onerror = () => bad(r.error);
  }));
}

const enc = (b: ArrayBuffer) => {
  let s = "";
  for (const x of new Uint8Array(b)) s += String.fromCharCode(x);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};
const dec = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

export const devKeySupported = () => typeof indexedDB !== "undefined" && !!globalThis.crypto?.subtle;

async function pair(create: boolean): Promise<CryptoKeyPair | null> {
  if (!devKeySupported()) return null;
  const have = await tx<CryptoKeyPair | undefined>("readonly", (s) => s.get(ID));
  if (have || !create) return have ?? null;
  const made = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]); // false = 私鑰拿不出來
  await tx("readwrite", (s) => s.put(made, ID));
  return made;
}

/** 這個瀏覽器的公鑰（沒有就產生一把）；瀏覽器不支援回 undefined。 */
export async function devPub(): Promise<string | undefined> {
  try {
    const k = await pair(true);
    return k ? enc(await crypto.subtle.exportKey("raw", k.publicKey)) : undefined;
  } catch {
    return undefined;
  }
}

const post = (path: string, body?: unknown) =>
  fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

let running: Promise<boolean> | null = null;

/** 用裝置金鑰換一張短期通行證。這個瀏覽器沒有那把金鑰（或伺服器不認）回 false。 */
export function prove(): Promise<boolean> {
  running ??= (async () => {
    try {
      const k = await pair(false);
      if (!k) return false;
      const c = await post("/api/auth/proof/challenge");
      if (!c.ok) return false;
      const { nonce } = (await c.json()) as { nonce: string };
      const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, k.privateKey, dec(nonce));
      return (await post("/api/auth/proof", { sig: enc(sig) })).ok;
    } catch {
      return false;
    }
  })().finally(() => { running = null; });
  return running;
}

/** 在家：把這個瀏覽器的金鑰登記到這台裝置名下（已經登記過就不用）。失敗不影響使用。 */
export async function bindAtHome(): Promise<void> {
  const pub = await devPub();
  if (pub) await post("/api/auth/key", { pub }).catch(() => {});
}

/** App 開著的時候定時換新，免得看到一半短期通行證過期（影像、即時更新不會自己重簽）。 */
export function keepProving(): () => void {
  const tick = () => { if (!document.hidden) prove(); };
  const t = setInterval(tick, 5 * 60 * 1000);
  document.addEventListener("visibilitychange", tick);
  return () => { clearInterval(t); document.removeEventListener("visibilitychange", tick); };
}
