import { useSyncExternalStore } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";

// 現在是不是從外面連進來的（配對畫面問到狀態時記下來）：在家不用登入，所以只有在外面才有「登出」
let outside = false;
const listeners = new Set<() => void>();
export function setOutside(v: boolean) {
  if (v === outside) return;
  outside = v;
  listeners.forEach((f) => f());
}
export function useOutside(): boolean {
  return useSyncExternalStore((f) => { listeners.add(f); return () => { listeners.delete(f); }; }, () => outside, () => false);
}

// 登出這台：伺服器忘掉它按過指紋，畫面馬上換成「按指紋」那一頁
export async function logout(): Promise<void> {
  try {
    await api("POST", "/api/auth/logout");
    window.dispatchEvent(new Event("plughub:unpaired"));
  } catch (e) {
    toast.error("沒有成功", { description: (e as Error).message });
  }
}
