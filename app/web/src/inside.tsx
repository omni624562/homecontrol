import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { HubProvider } from "@/lib/hub";
import App from "./App";

// 登入後才載入的整個 App（在外面還沒按指紋時，伺服器不給這些檔，別人看不到 App 有哪些功能和位址）
export default function Inside() {
  return (
    <HubProvider>
      <TooltipProvider>
        <App />
        <Toaster position="top-center" richColors closeButton />
      </TooltipProvider>
    </HubProvider>
  );
}
