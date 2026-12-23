import { useSyncExternalStore } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";

// 現在是不是從外面連進來的（配對畫面問到狀態時記下來）：在家不用登入，所以只有在外面才有「登出」
let outside = false;
let idleS = 0; // 在外面閒置幾秒要重按指紋
let last = Date.now(); // 最後一次有人操作
let told = 0; // 上次跟伺服器說「有人在用」
let timer = 0;
const listeners = new Set<() => void>();
const PING_MS = 60_000;

function active() {
  if (!outside || !idleS) return;
  const now = Date.now();
  if (now - last > idleS * 1000) return void logout(); // 放太久才回來：直接鎖
  last = now;
  if (now - told > Math.min(PING_MS, (idleS * 1000) / 5)) {
    told = now;
    api("GET", "/api/auth/active").catch(() => {});
  }
}
const seen = () => { if (document.visibilityState === "visible") active(); };

// 在外面：盯有沒有人操作，閒置到時間就登出；有在用就定時跟伺服器說一聲
export function setOutside(v: boolean, idle = 0) {
  idleS = v ? idle : 0;
  if (v === outside) return;
  outside = v;
  const ev = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
  if (v) {
    last = told = Date.now();
    ev.forEach((e) => addEventListener(e, active, { passive: true }));
    document.addEventListener("visibilitychange", seen);
    timer = window.setInterval(() => { if (idleS && Date.now() - last > idleS * 1000) logout(); }, 15_000);
  } else {
    ev.forEach((e) => removeEventListener(e, active));
    document.removeEventListener("visibilitychange", seen);
    clearInterval(timer);
  }
  listeners.forEach((f) => f());
}
export function useOutside(): boolean {
  return useSyncExternalStore((f) => { listeners.add(f); return () => { listeners.delete(f); }; }, () => outside, () => false);
}

// 管理用的頁面（網路、裝置權限、系統、資安中心）：從外面連的時候不給看，要在家裡 Wi-Fi 或連 VPN
export const ADMIN_TABS = new Set(["admin", "net", "status", "security"]);
// 這個連結是不是通到管理用的頁面（在外面打不開，就不要放）
export const adminHref = (href: string) => ADMIN_TABS.has(href.replace(/^#/, "").split("/")[0]);
export const ADMIN_AWAY = "管理用的（網路、裝置權限、系統、資安中心）只能在家裡 Wi-Fi 或連 VPN 時打開";

// 登出這台：伺服器忘掉它按過指紋，畫面馬上換成「按指紋」那一頁
export async function logout(): Promise<void> {
  try {
    await api("POST", "/api/auth/logout");
    window.dispatchEvent(new Event("plughub:unpaired"));
  } catch (e) {
    toast.error("沒有成功", { description: (e as Error).message });
  }
}
