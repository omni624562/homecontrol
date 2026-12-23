// 資安中心（獨立的網站，同一台、8444 埠，同一個登入）
export type SecTab = "home" | "story" | "inside" | "intel" | "fw" | "net" | "vault" | "drill";
export const secUrl = (tab: SecTab = "home") => `https://${location.hostname}:8444/#${tab}`;
