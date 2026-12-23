import type { ReactNode } from "react";

export function Card({ title, note, action, children }: { title: string; note?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-5 py-3">
        <h2 className="min-w-0 flex-1 font-semibold">{title}{note && <span className="ml-2 text-sm font-normal text-muted-foreground">{note}</span>}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}
