import { useContext, type ReactNode } from "react";
import { CatTitle } from "@/lib/settings-cat";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";

// 設定用的卡片和列：設定頁、自動化頁共用
export function SCard({ id, icon: I, title, badge, children }: { id?: string; icon: React.ElementType; title: string; badge?: ReactNode; children: ReactNode }) {
  const same = useContext(CatTitle) === title;
  return (
    <Card id={id} className="scroll-mt-28 gap-0 overflow-hidden py-0">
      {same ? (
        <h2 className="sr-only">{title}</h2>
      ) : (
        <div className="flex items-center gap-3 border-b bg-muted/60 px-4 py-3 sm:px-5 dark:bg-muted/40">
          <div className="flex size-9 items-center justify-center rounded-lg border bg-background text-foreground/70"><I className="size-5" /></div>
          <h2 className="flex-1 text-lg font-bold tracking-tight">{title}</h2>
          {badge}
        </div>
      )}
      {same && badge && <div className="flex justify-end border-b px-4 py-2.5 sm:px-5">{badge}</div>}
      <div className="divide-y">{children}</div>
    </Card>
  );
}

// 一列設定：左邊說明，右邊控制項
export function SRow({ label, hint, children, wrap }: { label: ReactNode; hint?: ReactNode; children?: ReactNode; wrap?: boolean }) {
  return (
    <div className={cn("flex items-center gap-3 px-4 py-3.5 sm:px-5", wrap && "flex-wrap")}>
      <div className={cn("min-w-0 flex-1", wrap && "basis-56")}>
        <div className="font-medium leading-snug">{label}</div>
        {hint && <div className="text-sm leading-relaxed text-muted-foreground">{hint}</div>}
      </div>
      {children}
    </div>
  );
}
