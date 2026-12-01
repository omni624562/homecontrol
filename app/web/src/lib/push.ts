// 網頁推播：把這個瀏覽器的訂閱綁到這台配對過的裝置上。之後伺服器可以把驗證碼推播回「同一台」。
import { api } from "@/lib/api";

export interface PushCat { id: string; name: string; hint: string; locked: boolean }
export interface PushInfo { key: string; can: boolean; on: boolean; mobile?: boolean | null; cats?: string[]; all?: PushCat[] }

/** 這台是不是手機、平板。推播以行動裝置為主：電腦要瀏覽器開著才收得到，所以電腦上不主動叫人打開。 */
export function isMobile(): boolean {
  const uad = (navigator as Navigator & { userAgentData?: { mobile?: boolean } }).userAgentData;
  if (uad?.mobile) return true;
  if (/Android|iPhone|iPad|iPod/i.test(navigator.userAgent)) return true;
  return /Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1; // iPad 會假裝成 Mac
}

export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

const dec = (s: string) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

/** 這個瀏覽器現在有沒有訂閱（伺服器記得、瀏覽器卻清掉了的話要重開）。 */
export async function pushHere(): Promise<boolean> {
  if (!pushSupported()) return false;
  const reg = await navigator.serviceWorker.getRegistration("/");
  return !!(reg && (await reg.pushManager.getSubscription()));
}

/** 打開：請求通知權限 → 訂閱 → 交給伺服器（伺服器會馬上送一則試試）。 */
export async function enablePush(): Promise<PushInfo> {
  if (!pushSupported()) throw new Error("這個瀏覽器不支援推播（iPhone 要先把家庭中控加到主畫面）");
  const info = await api<PushInfo>("GET", "/api/push");
  if ((await Notification.requestPermission()) !== "granted") throw new Error("通知被擋住了：到瀏覽器的網站設定把「通知」改成允許");
  const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  await navigator.serviceWorker.ready;
  const old = await reg.pushManager.getSubscription();
  if (old) await old.unsubscribe().catch(() => {}); // 換過伺服器金鑰的話舊的不能用
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: dec(info.key) });
  return api<PushInfo>("POST", "/api/push", { subscription: sub.toJSON(), mobile: isMobile() });
}

export async function disablePush(): Promise<PushInfo> {
  const reg = pushSupported() ? await navigator.serviceWorker.getRegistration("/") : undefined;
  const sub = reg && (await reg.pushManager.getSubscription());
  if (sub) await sub.unsubscribe().catch(() => {});
  return api<PushInfo>("DELETE", "/api/push");
}

/**
 * 新增通行金鑰時順便把推播備援打開，使用者只按一次。
 * 通知權限要在「按下去的那一刻」問（瀏覽器規定），所以分兩段：按下去先問權限，通行金鑰好了之後再訂閱。
 * 推播沒開成不算失敗，回傳原因讓畫面說明就好。
 */
export async function askNotify(): Promise<boolean> {
  if (!pushSupported() || Notification.permission === "denied") return false;
  try {
    return (await Notification.requestPermission()) === "granted";
  } catch {
    return false;
  }
}

export async function enablePushQuiet(allowed: boolean): Promise<string> {
  if (!pushSupported()) return "這個瀏覽器不支援推播";
  if (!allowed) return "通知沒有允許";
  try {
    const info = await enablePush();
    return info.on ? "" : "這台不能綁推播";
  } catch (e) {
    return (e as Error).message;
  }
}
