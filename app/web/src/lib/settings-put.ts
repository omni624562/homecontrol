import { toast } from "sonner";
import { api } from "@/lib/api";

// 改全家共用的設定（/api/settings）
export const put = async (body: object, ok?: string) => {
  try {
    await api("PUT", "/api/settings", body);
    if (ok) toast.success(ok);
    return true;
  } catch (e) {
    toast.error("沒有成功", { description: (e as Error).message });
    return false;
  }
};
