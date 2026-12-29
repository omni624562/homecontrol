import { toast } from "sonner";
import { api } from "@/lib/api";
import type { Plug, Scene } from "@/lib/types";

// 設了防呆的插座：開關前先確認
export function needsConfirm(p: Plug, on: boolean) {
  return p.protect === "confirm" || (p.protect === "confirm_off" && on);
}

// 整批動作（全部關閉、區域全關／全開、情境）後端都記著動之前的樣子：按「復原」就回到那時候
export interface Batch { count: number; failed?: string[]; away?: string[] } // away：早就連不上、沒去動的

export async function undoLast() {
  const id = toast.loading("復原中…");
  try {
    const r = await api<Batch>("POST", "/api/restore");
    if (r.failed?.length)
      toast.warning(r.count ? `改回來 ${r.count} 個，還有 ${r.failed.length} 個沒有` : "沒有改回來", { id, description: `${r.failed.join("、")} 沒有回應`, action: { label: "再試", onClick: undoLast }, duration: 12000 });
    else toast.success(r.count ? "已經復原" : "已經是原本的樣子了", { id, duration: 4000 });
  } catch (err) {
    toast.error("沒有成功", { id, description: (err as Error).message, duration: 6000 });
  }
}
// 整批動作成功後的提示都帶這個：「復原」留 8 秒（提示在畫面最上面，單手要來得及按）
export const UNDO = { action: { label: "復原", onClick: undoLast }, duration: 8000 };

// 整批動作做完講結果：done＝有做到的話怎麼說、none＝什麼都不用做時怎麼說；沒有回應的一定講是哪幾顆。回傳有沒有全部做到
export function batchToast(r: Batch, done: string, none: string): boolean {
  if (r.failed?.length) {
    toast.warning(r.count ? `${done}，還有 ${r.failed.length} 個沒有成功` : "沒有成功", {
      description: `${r.failed.join("、")} 沒有回應，還是原來的樣子`, ...(r.count ? { action: UNDO.action } : {}), duration: 12000,
    });
    return false;
  }
  if (r.away?.length) {
    const description = `${r.away.join("、")} 連不上，沒有動到`;
    if (r.count) toast.success(done, { ...UNDO, description });
    else toast.warning("沒有動到任何插座", { description, duration: 8000 });
    return true;
  }
  if (r.count) toast.success(done, UNDO);
  else toast(none);
  return true;
}

// 這次整批動作會動到哪些設了「開關前確認」的插座：單顆開關會先問，整批的也要先問一次。
// want：這顆要變成開（true）、關（false），或不動（null）。離線、鎖定（後端不會動）、常開（不會被關）、本來就是那樣的不算
export function guardedHits(plugs: Plug[], isOn: (p: Plug) => boolean, want: (p: Plug) => boolean | null): Plug[] {
  return plugs.filter((p) => {
    const w = want(p);
    if (w == null || !p.online || p.protect === "lock" || isOn(p) === w) return false;
    if (!w && p.keep_on) return false;
    return needsConfirm(p, isOn(p));
  });
}

// 情境會動到的（沒列在情境裡的照「其他的」：不動或關掉）
export function sceneHits(scene: Scene | undefined, plugs: Plug[], isOn: (p: Plug) => boolean): Plug[] {
  if (!scene) return [];
  return guardedHits(plugs, isOn, (p) => {
    const act = scene.actions?.[p.id] ?? scene.others ?? "keep";
    return act === "on" ? true : act === "off" ? false : null;
  });
}
