import { toast } from "sonner";
import { api } from "@/lib/api";

// 登出這台：伺服器忘掉它按過指紋。在外面馬上回到按指紋的畫面；在家本來就不用登入，只影響下次從外面連
export async function logout(): Promise<void> {
  try {
    const r = await api<{ paired: boolean; outside: boolean }>("POST", "/api/auth/logout");
    if (r.outside) window.dispatchEvent(new Event("plughub:unpaired"));
    else toast.success("登出了", { description: "在家裡不用登入，所以畫面還在；這台下次從外面連要重按指紋。" });
  } catch (e) {
    toast.error("沒有成功", { description: (e as Error).message });
  }
}
