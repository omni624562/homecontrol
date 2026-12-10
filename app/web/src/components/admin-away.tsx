import { ShieldCheck } from "lucide-react";

// 從外面連的時候打開管理用的頁面：說要在家裡或連 VPN
export function AdminAway({ text }: { text: string }) {
  return (
    <div className="mx-auto flex min-h-[50vh] max-w-md flex-col items-center justify-center gap-3 px-6 text-center text-muted-foreground">
      <ShieldCheck className="size-10 text-primary" />
      <p className="text-base">{text}</p>
    </div>
  );
}
