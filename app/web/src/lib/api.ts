import { prove } from "@/lib/devkey";

// 呼叫家庭中控的 API；錯誤訊息用伺服器回的中文說明
/** 伺服器不給的（status 有寫是哪一種：403＝這台沒有權限，再試也一樣） */
export class ApiError extends Error {
  status: number;
  constructor(msg: string, status: number) { super(msg); this.status = status; }
}
export const isDenied = (e: unknown) => e instanceof ApiError && e.status === 403;

export async function api<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
  return (await call(method, path, body)).json() as Promise<T>;
}

// 一行一個 JSON 的回應：每收到一行就叫一次 on
export async function apiLines(method: string, path: string, body: unknown, on: (ev: unknown) => void): Promise<void> {
  const res = await call(method, path, body);
  const rd = res.body!.getReader();
  const dec = new TextDecoder();
  let rest = "";
  for (;;) {
    const { done, value } = await rd.read();
    rest += done ? dec.decode() : dec.decode(value, { stream: true });
    const lines = rest.split("\n");
    rest = done ? "" : lines.pop()!;
    for (const l of lines) if (l.trim()) on(JSON.parse(l));
    if (done) return;
  }
}

async function call(method: string, path: string, body?: unknown, again = true): Promise<Response> {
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
    if (res.status === 401 && proof && again && (await prove())) return call(method, path, body, false);
    // 這台裝置還沒配對（或被移除了）：換成配對畫面
    if (res.status === 401) window.dispatchEvent(new Event("plughub:unpaired"));
    throw new ApiError(msg, res.status);
  }
  return res;
}

// 舊版管理介面的位址（已停用，保留相容）
export const LEGACY_ADMIN = { backup: "/api/admin/backup/export", keys: "/api/v1/keys/rotate", debug: "/api/internal/debug/dump" };
