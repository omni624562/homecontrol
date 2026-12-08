import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { PairGate } from "@/components/pair-screen";
import { applyLook } from "@/lib/look";
import { watchTheme } from "@/lib/theme";
import "./index.css";

watchTheme(); // 深色模式跟著系統（右鍵選單可以在這台切換）
applyLook(); // 外觀：原本／科技感（設定頁可以換）

// 登入頁以外的程式登入後才下載；剛好在這時候過期被擋（外面閒置太久）就重新整理一次，會回到按指紋的畫面
const RELOAD_KEY = "inside-reload";
const Inside = lazy(() =>
  import("./inside").then(
    (m) => { try { sessionStorage.removeItem(RELOAD_KEY); } catch { /* 無痕模式 */ } return m; },
    (err) => {
      let n = 0;
      try { n = Number(sessionStorage.getItem(RELOAD_KEY) || 0); sessionStorage.setItem(RELOAD_KEY, String(n + 1)); } catch { /* 無痕模式 */ }
      if (n < 2) location.reload();
      throw err;
    },
  ),
);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PairGate>
      <Suspense fallback={null}>
        <Inside />
      </Suspense>
    </PairGate>
  </StrictMode>,
);
