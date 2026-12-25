import { ChevronRight, ShieldAlert, ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";

// 安全頁最上面唯一的一張卡：安全分數、一句話結論（外面的連線）、每一項扣分（後端 secwatch.score()）。
// 自己算的參考分數，每項寫明扣幾分、去哪裡處理

export interface Score { n: number; label: string; items: { pts: number; text: string; go: string; do: string }[] }

export function SecScore({ s, verdict, bad, go }: { s: Score | null; verdict?: string; bad?: boolean; go: (tab: string) => void }) {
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
          <div className="text-base font-semibold">{s.label}</div>
          <div className="text-xs text-muted-foreground">滿分 100，越高越好・自己算的參考分數</div>
        </div>
      </div>
      <div className="min-w-0 flex-1 space-y-3">
        {verdict && (
          <p className={cn("flex items-start gap-2 text-sm leading-relaxed sm:text-[15px]", bad ? "text-red-800 dark:text-red-200" : "text-emerald-800 dark:text-emerald-200")}>
            {bad ? <ShieldAlert className="mt-0.5 size-5 shrink-0" aria-hidden /> : <ShieldCheck className="mt-0.5 size-5 shrink-0" aria-hidden />}
            <span>{verdict}</span>
          </p>
        )}
        {s.items.length ? (
          <ul className="divide-y rounded-lg border">
            {s.items.map((x) => (
              <li key={x.text}>
                <button type="button" onClick={() => go(x.go)} className="flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm hover:bg-muted/60">
                  <span className="w-14 shrink-0 font-semibold sm:w-16 tabular-nums text-amber-700 dark:text-amber-400">扣 {x.pts} 分</span>
                  <span className="min-w-0 flex-1 leading-snug">{x.text}</span>
                  <span className="hidden shrink-0 text-primary sm:inline">{x.do}</span>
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
