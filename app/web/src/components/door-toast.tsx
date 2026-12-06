import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { useHub } from "@/lib/hub";

// 中控開著的時候，大門口看到有人進來就在畫面上方跳一下（只在這個畫面，不另外發 LINE／推播）。
// 剛打開頁面時已經在紀錄裡的不算，只提醒之後新發生的。
export function DoorToast() {
  const { state } = useHub();
  const seen = useRef<number | null>(null);
  useEffect(() => {
    const ins = (state?.presence_log || []).filter((x) => x.door === "in");
    if (!state) return;
    const last = ins.reduce((m, x) => Math.max(m, x.t), 0);
    if (seen.current === null) {
      seen.current = last;
      return;
    }
    for (const x of ins) {
      if (x.t <= seen.current || state.now - x.t > 120) continue;
      const k = x.k && x.k > 1 ? `${x.k} 個人` : "有人";
      const when = new Date(x.t * 1000).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
      toast(`${k}開門進來`, {
        id: `door-${x.t}`,
        description: `${x.why || "大門口"}・${when}`,
        duration: 20000,
        action: x.cam ? { label: "看錄影", onClick: () => { location.hash = `cameras/clip/${x.cam}/${x.t - 5}`; } } : undefined,
      });
    }
    seen.current = Math.max(seen.current, last);
  }, [state]);
  return null;
}
