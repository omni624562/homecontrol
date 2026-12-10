import { ChevronRight, KeyRound, MonitorSmartphone, Server, Wifi } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { SCard } from "@/components/settings-rows";
import { StatusSummary } from "@/pages/status";

// 管理：安全、網路、裝置權限、系統集中在這一頁（只在家裡 Wi-Fi 或連 VPN 時看得到；外面連進來的請求後端也不給）
const LINKS = [
  { href: "#net", icon: Wifi, label: "網路裝置", hint: "家裡連著哪些裝置、誰在家、網路地圖" },
  { href: "#settings/devices", icon: MonitorSmartphone, label: "裝置與權限", hint: "誰可以進來：加一台、在外面用、看攝影機" },
  { href: "#settings/system", icon: Server, label: "系統", hint: "安全巡查設定、誰可以從外面進來、備份、HTTPS" },
  { href: "#settings/services", icon: KeyRound, label: "Claude 與隱私", hint: "Claude 金鑰、哪些資料會離開家裡" },
];

export function AdminPage() {
  return (
    <>
      <PageHeader title="管理" sub="安全、網路、裝置權限、系統；只在家裡或連 VPN 時打得開" />
      <div className="no-grid mx-auto grid max-w-[112rem] items-start gap-4 px-4 py-4 sm:px-6 lg:grid-cols-2 lg:px-8">
        <div className="min-w-0"><StatusSummary /></div>
        <SCard icon={Server} title="管理項目">
          {LINKS.map((l) => (
            <a key={l.href} href={l.href} className="flex items-center gap-3 px-4 py-3.5 transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none active:bg-muted sm:px-5">
              <l.icon className="size-5 shrink-0 text-primary" aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block font-medium leading-snug">{l.label}</span>
                <span className="line-clamp-1 block text-sm leading-relaxed text-muted-foreground">{l.hint}</span>
              </span>
              <ChevronRight className="size-5 shrink-0 text-muted-foreground" aria-hidden />
            </a>
          ))}
        </SCard>
      </div>
    </>
  );
}
