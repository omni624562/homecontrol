import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

// 全站內容卡片的標題列：灰底、左邊一個 36px 圖示方塊、粗體標題、可選一行說明、右邊放按鈕或數字
// 每張卡片都用這個，標題列才會一樣高、一樣大
export function PanelHead({ icon, title, sub, end, tone, className, children }: {
  icon?: ReactNode;
  title: ReactNode;
  sub?: ReactNode;
  end?: ReactNode;
  tone?: "timer";
  className?: string;
  children?: ReactNode; // 標題前面額外的東西（例如拖拉握把）
}) {
  return (
    <div className={cn("flex min-h-[61px] flex-wrap items-center gap-x-3 gap-y-2 border-b bg-muted/60 px-4 py-3 sm:px-5 dark:bg-muted/40", className)}>
      {children}
      {icon && (
        <div className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg border bg-background text-foreground/70 [&_svg]:size-5",
          tone === "timer" && "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-400")}>
          {icon}
        </div>
      )}
      <div className="min-w-32 flex-1">
        <h2 className="text-lg font-bold tracking-tight">{title}</h2>
        {sub && <p className="text-sm leading-snug text-muted-foreground">{sub}</p>}
      </div>
      {end && <div className="ml-auto flex shrink-0 items-center gap-2">{end}</div>}
    </div>
  );
}
