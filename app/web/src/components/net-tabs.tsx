import { cn } from "@/lib/utils";

// 管理 → 網路 的兩頁：裝置（#net：家裡連著哪些、誰在家）、狀況（#status/net：監測、外網品質、AdGuard、斷線紀錄）
export function NetTabs({ cur }: { cur: "devices" | "health" }) {
  const tabs: ["devices" | "health", string, string][] = [["devices", "裝置", "#net"], ["health", "狀況", "#status/net"]];
  return (
    <nav className="flex gap-1" aria-label="網路的分頁">
      {tabs.map(([k, label, href]) => (
        <a key={k} href={href} aria-current={cur === k ? "page" : undefined}
          className={cn("rounded-full px-4 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", cur === k ? "bg-primary font-bold text-primary-foreground" : "bg-muted text-muted-foreground hover:text-foreground")}>
          {label}
        </a>
      ))}
    </nav>
  );
}
