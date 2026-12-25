import { Wand2 } from "lucide-react";
import { SCard, SRow } from "@/components/settings-rows";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { put } from "@/lib/settings-put";
import type { HubState } from "@/lib/types";

// 自動化 → 出門時：大家都出門要做什麼（原本在網路裝置頁）
export function LeaveSettings({ s }: { s: HubState }) {
  const pres = (s.settings.presence || {}) as { away_scene?: string | null; left_on?: string; grace_min?: number; risky_off?: boolean };
  const putPres = (body: object) => put({ presence: body }, "已儲存");
  const sceneOpts = [["none", "不做事"], ...s.scenes.map((x) => [x.id, `執行「${x.name}」`])];
  const risky = s.plugs.filter((p) => p.risky).map((p) => p.name);
  return (
    <SCard id="s-leave" icon={Wand2} title="大家都出門時">
      {!s.people?.length && <p className="px-4 py-3 text-sm text-muted-foreground sm:px-5">要先在「管理 → 網路」新增家人、選他的手機，才知道大家是不是都出門了。</p>}
      <SRow wrap label="要執行的情境" hint={`最後一個人離開 ${pres.grace_min || 10} 分鐘後執行`}>
        <PSelect value={pres.away_scene || "none"} opts={sceneOpts} onChange={(v) => putPres({ away_scene: v === "none" ? null : v })} label="大家都出門時" />
      </SRow>
      <SRow wrap label="沒人在家還有電器開著" hint="設成「常開」的、「出門」情境裡設成不動的不算；同一次出門只講一次">
        <PSelect value={pres.left_on || "notify"} opts={[["notify", "通知我"], ["off", "自動關掉"], ["none", "不用管"]]} onChange={(v) => putPres({ left_on: v })} label="怎麼處理" />
      </SRow>
      <SRow wrap label="高風險電器" hint={`${risky.length ? risky.join("、") : "還沒有，在裝置詳細 → 進階打開"}・大家一出門就處理，不等 ${pres.grace_min || 10} 分鐘`}>
        <PSelect value={pres.risky_off === false ? "notify" : "off"} opts={[["off", "馬上關掉"], ["notify", "只緊急通知"]]} onChange={(v) => putPres({ risky_off: v === "off" })} label="高風險電器" />
      </SRow>
      <SRow wrap label="離開多久才算出門" hint="手機睡著時偶爾會斷線一下，太短會誤判">
        <PSelect value={String(pres.grace_min || 10)} opts={[5, 10, 15, 20, 30].map((m) => [String(m), `${m} 分鐘`])} onChange={(v) => putPres({ grace_min: +v })} label="分鐘" />
      </SRow>
    </SCard>
  );
}

function PSelect({ value, opts, onChange, label }: { value: string; opts: string[][]; onChange: (v: string) => void; label: string }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className="w-48 grow bg-background sm:grow-0" aria-label={label}><SelectValue /></SelectTrigger>
      <SelectContent>{opts.map(([v, l]) => <SelectItem key={v} value={v}>{l}</SelectItem>)}</SelectContent>
    </Select>
  );
}
