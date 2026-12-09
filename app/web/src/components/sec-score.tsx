import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

// 安全頁最上面：安全分數和每一項扣分（後端 secwatch.score()）。自己算的參考分數，每項寫明扣幾分、去哪裡處理

interface Score { n: number; label: string; items: { pts: number; text: string; go: string; do: string }[] }

export function SecScore({ go }: { go: (tab: string) => void }) {
  const [s, setS] = useState<Score | null>(null);
  useEffect(() => {
    const load = () => api<{ score: Score }>("GET", "/api/secwatch").then((d) => setS(d.score)).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);
  if (!s) return <div className="h-32 animate-pulse rounded-xl bg-muted" />;
  const tone = s.n >= 85 ? "text-emerald-600 dark:text-emerald-400" : s.n >= 65 ? "text-amber-600 dark:text-amber-400" : "text-red-600 dark:text-red-400";
  const R = 44, C = 2 * Math.PI * R;
  return (
    <section className="flex flex-col gap-4 rounded-xl border bg-card p-4 sm:flex-row sm:items-center sm:gap-6 sm:p-5" aria-label="安全分數">
      <div className="flex shrink-0 items-center gap-4">
        <svg viewBox="0 0 100 100" className={cn("size-24", tone)} role="img" aria-label={`安全分數 ${s.n} 分，滿分 100`}>
          <circle cx="50" cy="50" r={R} fill="none" strokeWidth="9" className="stroke-muted" />
          <circle cx="50" cy="50" r={R} fill="none" strokeWidth="9" stroke="currentColor" strokeLinecap="round" strokeDasharray={`${(C * s.n) / 100} ${C}`} transform="rotate(-90 50 50)" />
          <text x="50" y="50" textAnchor="middle" dominantBaseline="central" className="fill-foreground text-[30px] font-extrabold">{s.n}</text>
        </svg>
        <div>
          <div className="text-sm text-muted-foreground">安全分數</div>
          <div className="text-xl font-bold">{s.label}</div>
          <div className="text-xs text-muted-foreground">自己算的參考分數・滿分 100</div>
        </div>
      </div>
      <div className="min-w-0 flex-1">
        {s.items.length ? (
          <ul className="divide-y rounded-lg border">
            {s.items.map((x) => (
              <li key={x.text}>
                <button type="button" onClick={() => go(x.go)} className="flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm hover:bg-muted/60">
                  <span className="w-16 shrink-0 font-semibold tabular-nums text-amber-700 dark:text-amber-400">扣 {x.pts} 分</span>
                  <span className="min-w-0 flex-1 leading-snug">{x.text}</span>
                  <span className="shrink-0 text-primary">{x.do}</span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-muted-foreground">沒有扣分的項目。</p>}
      </div>
    </section>
  );
}
