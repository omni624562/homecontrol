import { PageHeader } from "@/components/app-shell";
import { StatusSummary } from "@/pages/status";

// 管理：一份清單，現在的狀況和要進去的地方在同一列（只在家裡 Wi-Fi 或連 VPN 時看得到；外面連進來的請求後端也不給）。
// 安全、網路監測在資安中心（獨立的網站，2026-12-23 搬過去）
export function AdminPage() {
  return (
    <>
      <PageHeader title="管理" sub="網路、裝置權限、系統；只在家裡或連 VPN 時打得開" />
      <div className="no-grid mx-auto max-w-4xl px-4 py-4 sm:px-6 lg:px-8"><StatusSummary /></div>
    </>
  );
}
