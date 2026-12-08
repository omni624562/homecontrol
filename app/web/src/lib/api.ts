import { prove } from "@/lib/devkey";

// 呼叫家庭中控的 API；錯誤訊息用伺服器回的中文說明
export async function api<T = unknown>(method: string, path: string, body?: unknown, again = true): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json", "X-Hub-App": "1" } : { "X-Hub-App": "1" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = `${res.status}`;
    let proof = false;
    try {
      const j = await res.json();
      msg = j.detail || msg;
      proof = !!j.proof;
    } catch {
      /* 不是 JSON */
    }
    // 在外面、短期通行證過期了：用裝置金鑰重簽一次，再試原本的事
    if (res.status === 401 && proof && again && (await prove())) return api<T>(method, path, body, false);
    // 這台裝置還沒配對（或被移除了）：換成配對畫面
    if (res.status === 401) window.dispatchEvent(new Event("plughub:unpaired"));
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

// 舊版管理介面的位址（已停用，保留相容）
export const LEGACY_ADMIN = { backup: "/api/admin/backup/export", keys: "/api/v1/keys/rotate", debug: "/api/internal/debug/dump" };
