// 安全頁共用：證據裡每一種紀錄的白話、時間寫法（evidence-view、sec-events 都用）

export const EVIDENCE_KIND: Record<string, string> = {
  bait: "踩誘餌", unknown: "沒通行證", probe: "亂猜網址", denied: "裝置沒核准", passkey: "指紋失敗", proof: "不是原本的瀏覽器", code: "驗證碼錯",
  link: "連結無效", ban: "封鎖", login: "家人登入", trap: "App 誘餌", cred: "試帳密", canary: "用假密碼", peek: "想拿內部程式", trip: "碰絆線",
};

const p2 = (n: number) => String(n).padStart(2, "0");
export const whenFull = (t: number) => { const d = new Date(t * 1000); return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()} ${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`; };
export const whenShort = (t: number) => { const d = new Date(t * 1000); return `${d.getMonth() + 1}/${d.getDate()} ${p2(d.getHours())}:${p2(d.getMinutes())}`; };

/** 文字裡第一個外面的 IP（家裡內網的不算）。 */
export function outsideIp(text: string): string | null {
  for (const m of text.matchAll(/\b(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}\b/g)) {
    const a = Number(m[1]), b = Number(m[2]);
    if (a === 10 || a === 127 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31)) continue;
    return m[0];
  }
  return null;
}
