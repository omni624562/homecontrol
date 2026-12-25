import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { CatTitle, FlatCards } from "@/lib/settings-cat";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";

// 設定用的卡片和列：設定頁、自動化頁共用
// 標題放在卡片外面一行小字（前面一個小圖示），不再用一整條灰底標題列
export function SCard({ id, icon: I, title, sub, badge, children }: { id?: string; icon: React.ElementType; title: string; sub?: string; badge?: ReactNode; children: ReactNode }) {
  const same = useContext(CatTitle) === title;
  const flat = useContext(FlatCards);
  if (flat) {
    return (
      <section id={id} className="scroll-mt-28 pt-3">
        <div className="flex min-h-8 items-start gap-2 px-4 sm:px-5">
          <I className="mt-1 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <h2 className="font-semibold">{title}</h2>
            {sub && <p className="text-sm text-muted-foreground">{sub}</p>}
          </div>
          {badge}
        </div>
        <div className="divide-y">{children}</div>
      </section>
    );
  }
  return (
    <section id={id} className="scroll-mt-28">
      {same ? <h2 className="sr-only">{title}</h2> : (
        <div className="mb-1.5 flex min-h-6 items-center gap-1.5 px-1 text-[13px] font-semibold text-muted-foreground">
          <I className="size-[15px] shrink-0" aria-hidden="true" />
          <h2 className="min-w-0 flex-1">{title}</h2>
          {badge}
        </div>
      )}
      {same && badge && <div className="mb-1.5 flex justify-end px-1">{badge}</div>}
      <Card className="gap-0 overflow-hidden py-0">
        <div className="divide-y">{children}</div>
      </Card>
    </section>
  );
}

// 說明只顯示一行；超過的話點一下展開
export function Hint({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || open) return;
    const check = () => setMore(el.scrollHeight > el.clientHeight + 1);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => ro.disconnect();
  }, [children, open]);
  // 被切掉的時候後面放一個看得到的「更多」：只有「…」看不出來可以點開
  return (
    <div className="text-sm leading-relaxed text-muted-foreground">
      <div className={cn(more && !open && "flex items-baseline gap-1.5")}>
        <div ref={ref} className={cn("min-w-0", !open && "line-clamp-1 flex-1", (more || open) && "cursor-pointer")}
          onClick={(e) => { if ((more || open) && !(e.target as HTMLElement).closest("a,button")) setOpen(!open); }}>
          {children}
        </div>
        {(more || open) && (
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
            className="shrink-0 rounded text-[13px] font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            {open ? "收起" : "更多"}
          </button>
        )}
      </div>
    </div>
  );
}

// 一列設定：左邊說明，右邊控制項
export function SRow({ label, hint, children, wrap }: { label: ReactNode; hint?: ReactNode; children?: ReactNode; wrap?: boolean }) {
  return (
    <div className={cn("flex items-center gap-3 px-4 py-3.5 sm:px-5", wrap && "flex-wrap")}>
      <div className={cn("min-w-0 flex-1", wrap && "basis-56")}>
        <div className="font-medium leading-snug">{label}</div>
        {hint && <Hint>{hint}</Hint>}
      </div>
      {children}
    </div>
  );
}
