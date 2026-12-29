import { Moon } from "lucide-react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { SCard, SRow } from "@/components/settings-rows";
import { put } from "@/lib/settings-put";
import { useSaved } from "@/lib/use-saved";
import type { HubState } from "@/lib/types";
import { cn } from "@/lib/utils";

// 晚安檢查：幾點檢查、通知還是直接關、哪些電器晚上本來就開著
export function GoodnightCard({ s }: { s: HubState }) {
  const gn = (s.settings.goodnight || {}) as { at?: string; mode?: "notify" | "off" | "none"; keep?: string[] };
  const mode = gn.mode || "notify";
  const [keepIds, setKeep] = useSaved<string[]>(gn.keep || [], (v) => put({ goodnight: { keep: v } }));
  const keep = new Set(keepIds);
  const times = ["21:30", "22:00", "22:30", "23:00", "23:30", "00:00", "00:30", "01:00"];
  const at = gn.at || "23:30";
  const cands = s.plugs.filter((p) => !p.keep_on);
  return (
    <SCard id="s-night" icon={Moon} title="晚安檢查">
      <SRow wrap label="睡前還開著的電器" hint="到了這個時間、有人在家，還有電器開著就通知或直接關掉（沒人在家時交給「出門」的檢查）；首頁晚上也有「晚安」按鈕可以自己檢查">
        <div className="flex flex-wrap items-center gap-2">
          <Select value={mode} onValueChange={(v) => put({ goodnight: { mode: v } }, v === "none" ? "不做晚安檢查" : v === "off" ? "晚安時會自動關掉" : "晚安時會通知")}>
            <SelectTrigger className="w-28 bg-background" aria-label="晚安檢查要做什麼"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="notify">通知</SelectItem>
              <SelectItem value="off">自動關掉</SelectItem>
              <SelectItem value="none">不檢查</SelectItem>
            </SelectContent>
          </Select>
          {mode !== "none" && (
            <Select value={at} onValueChange={(v) => put({ goodnight: { at: v } }, `每天 ${v} 檢查`)}>
              <SelectTrigger className="w-24 bg-background" aria-label="晚安檢查時間"><SelectValue /></SelectTrigger>
              <SelectContent>
                {(times.includes(at) ? times : [at, ...times]).map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}
              </SelectContent>
            </Select>
          )}
        </div>
      </SRow>
      {mode !== "none" && cands.length > 0 && (
        <div className="px-4 py-3.5 sm:px-5">
          <div className="font-medium leading-snug">晚上本來就開著的</div>
          <div className="mb-2.5 text-sm leading-relaxed text-muted-foreground">點一下選起來，晚安檢查就不會管它（例如電扇、除濕機）；設成「常開」的本來就不算</div>
          <div className="flex flex-wrap gap-2">
            {cands.map((p) => {
              const on = keep.has(p.id);
              return (
                <button key={p.id} aria-pressed={on}
                  onClick={() => setKeep((x) => (x.includes(p.id) ? x.filter((y) => y !== p.id) : [...x, p.id]))}
                  className={cn("rounded-full border px-3 py-1.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", on ? "border-primary bg-primary/10 font-medium text-primary" : "bg-background text-muted-foreground hover:bg-muted")}>
                  {p.name}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </SCard>
  );
}
