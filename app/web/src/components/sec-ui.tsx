import { useEffect, useState, type ReactNode } from "react";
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
      <summary className="cursor-pointer list-none px-4 py-2.5 text-[13px] font-medium text-muted-foreground hover:bg-muted/60 sm:px-5 [&::-webkit-details-marker]:hidden">
        <span className="underline decoration-dotted underline-offset-4">{label}</span>
      </summary>
      <div className="max-w-3xl space-y-1.5 px-4 pb-3 text-sm leading-relaxed text-muted-foreground sm:px-5">{children}</div>
    </details>
  );
}

/** 還在讀的灰色方塊。等了 10 秒還沒來就講一句、給「再試一次」（重新整理這一頁）。 */
export function Wait({ className = "h-32" }: { className?: string }) {
  const [late, setLate] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setLate(true), 10000);
    return () => clearTimeout(t);
  }, []);
  return late ? <LoadFail retry={() => location.reload()} /> : <div className={cn("animate-pulse rounded-xl bg-muted", className)} />;
}

/** 有上次的資料，但現在讀不到新的：講一聲，不要讓人把舊的當成現在的。 */
export function Stale({ err, retry }: { err: string; retry: () => void }) {
  if (!err) return null;
  return (
    <p className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm text-amber-900 sm:px-5 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-100" role="status">
      現在讀不到新的資料，下面是上次的。<button type="button" className="tap ml-1 font-medium underline underline-offset-4" onClick={retry}>再試一次</button>
    </p>
  );
}

/** 第一次就讀不到資料：講一句、給一顆「再試一次」（不然整頁只有一塊灰色，分不出是還在讀還是壞了）。 */
export function LoadFail({ retry }: { retry: () => void }) {
  return (
    <p className="rounded-xl border bg-card px-4 py-4 text-sm text-muted-foreground sm:px-5">
      現在讀不到資料。<button type="button" className="tap ml-1 font-medium text-primary underline-offset-4 hover:underline" onClick={retry}>再試一次</button>
    </p>
  );
}

/** 好幾種資料合在一起、其中有幾種讀不到：不能說「都沒事」。 */
export function Partial({ retry }: { retry: () => void }) {
  return (
    <p className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm text-amber-900 sm:px-5 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-100" role="status">
      有一部分現在讀不到，所以不確定是不是都沒事。<button type="button" className="tap ml-1 font-medium underline underline-offset-4" onClick={retry}>再試一次</button>
    </p>
  );
}
