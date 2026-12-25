import { useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";

export function Card({ title, note, action, children }: { title: string; note?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-4 sm:px-5 py-3">
        <h2 className="min-w-0 flex-1 font-semibold">{title}{note && <span className="ml-2 text-sm font-normal text-muted-foreground">{note}</span>}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

/** 平常收著的一段：打開過才畫裡面（每一段自己會去問資料）。 */
export function Fold({ label, hint, start = false, children }: { label: string; hint: string; start?: boolean; children: ReactNode }) {
  const [seen, setSeen] = useState(start);
  return (
    <details className="group overflow-hidden rounded-xl border bg-card" open={start} onToggle={(e) => { if ((e.target as HTMLDetailsElement).open) setSeen(true); }}>
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-2 px-4 py-3 hover:bg-muted/60 sm:flex-nowrap sm:px-5 [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" aria-hidden />
        <span className="shrink-0 font-semibold">{label}</span><span className="text-sm text-muted-foreground max-sm:basis-full max-sm:pl-6 sm:min-w-0 sm:truncate">{hint}</span>
      </summary>
      {seen && <div className="border-t bg-muted/40 p-3 sm:p-4">{children}</div>}
    </details>
  );
}
