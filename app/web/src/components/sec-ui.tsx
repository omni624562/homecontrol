import { useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

// 安全頁共用的小東西：列表先給幾項、說明收起來、工具名稱縮短

/** 先列前 n 項，其他的按「看全部」才打開。 */
export function More<T>({ items, n = 5, render, className, what = "個" }: { items: T[]; n?: number; render: (x: T, i: number) => ReactNode; className?: string; what?: string }) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, n);
  return (
    <>
      <ul className={cn("divide-y", className)}>{shown.map(render)}</ul>
      {items.length > n && (
        <button type="button" onClick={() => setAll(!all)} className="flex w-full items-center justify-center gap-1 border-t px-4 py-2.5 text-sm font-medium text-primary hover:bg-muted/60">
          {all ? "收起來" : `看全部 ${items.length} ${what}`}
          <ChevronDown className={cn("size-4 transition-transform", all && "rotate-180")} aria-hidden />
        </button>
      )}
    </>
  );
}

/** 卡片最下面的說明：平常收著，按「這是什麼？」才打開。 */
export function WhatIs({ children, label = "這是什麼？" }: { children: ReactNode; label?: string }) {
  return (
    <details className="group border-t">
      <summary className="cursor-pointer list-none px-4 py-2.5 text-xs font-medium text-muted-foreground hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
        <span className="underline decoration-dotted underline-offset-4">{label}</span>
      </summary>
      <div className="space-y-1.5 px-4 pb-3 text-xs leading-relaxed text-muted-foreground sm:px-5">{children}</div>
    </details>
  );
}
