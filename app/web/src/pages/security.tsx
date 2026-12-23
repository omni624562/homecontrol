import { ArrowUpRight } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { secUrl, type SecTab } from "@/lib/sec-url";

// 「安全」和「網路狀況」搬到資安中心了（2026-12-23）：舊的連結、書籤到這裡，指到新的地方
export function Moved({ title, tab }: { title: string; tab: SecTab }) {
  return (
    <>
      <PageHeader title={title} />
      <div className="mx-auto flex max-w-md flex-col items-center gap-4 px-6 py-16 text-center">
        <p className="text-lg font-semibold">這一頁搬到資安中心了</p>
        <p className="text-muted-foreground">用同一個登入，只在家裡或連 VPN 時打得開。</p>
        <Button asChild><a href={secUrl(tab)}>打開資安中心<ArrowUpRight /></a></Button>
      </div>
    </>
  );
}

export function SecurityPage() {
  return <Moved title="安全" tab="story" />;
}
