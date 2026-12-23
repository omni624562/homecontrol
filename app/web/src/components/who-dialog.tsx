import { useState } from "react";
import { Check, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { hhmm, type FaceLogItem, type FaceRep } from "@/components/camera-bits";
import { cn } from "@/lib/utils";

/** 紀錄上「這是誰？」：選家人、常來的人，或輸入新名字。照片清楚的話順便學起來，下次認得。 */
export function WhoDialog({ item, faces, busy, onPick, onClose }: { item: FaceLogItem | null; faces: FaceRep; busy: boolean; onPick: (body: { person?: string | null; name?: string }) => void; onClose: () => void }) {
  const [name, setName] = useState("");
  const people = [...faces.family, ...faces.guests];
  const door = item?.kind === "visit"; // 門口：整個人或整個畫面，不是臉
  return (
    <Dialog open={!!item} onOpenChange={(o) => { if (!o) { setName(""); onClose(); } }}>
      <DialogContent className="max-w-sm" tabIndex={-1} onOpenAutoFocus={(e) => { e.preventDefault(); (e.currentTarget as HTMLElement).focus(); }}>
        <DialogHeader>
          <DialogTitle>這是誰？</DialogTitle>
          <DialogDescription>{door ? "門口拍不清楚臉，所以只記住他這次的穿著：這幾天穿得像的會先建議你，還是由你確認。" : "選了就會學起來，下次比較認得出來。同一個人多選幾張不同角度的，會更準。"}</DialogDescription>
        </DialogHeader>
        {item && (
          <div className="space-y-4">
            <div className={cn("flex items-center gap-4", door && "flex-col items-stretch gap-2")}>
              <img src={`/api/faces/log/${item.id}.jpg`} alt="紀錄裡的人" className={cn("rounded-lg", door ? "max-h-64 w-full bg-muted object-contain" : "size-28 object-cover")} />
              <p className="text-sm text-muted-foreground">{hhmm(item.t)}{door ? "・" : <br />}{item.camera}{item.desc && <><br />{item.desc}</>}</p>
            </div>
            <div className="flex flex-wrap gap-2" role="group" aria-label="選人">
              {people.map((p) => {
                const on = item.picked === p.id;
                return (
                  <button key={p.id} type="button" disabled={busy || on} aria-pressed={on} onClick={() => onPick({ person: p.id })}
                    className={cn("flex min-h-11 items-center gap-1.5 rounded-full border px-4 text-base font-medium hover:bg-muted disabled:opacity-60", on ? "border-primary bg-primary/10 text-primary disabled:opacity-100" : item.guess?.id === p.id && "border-primary")}>
                    {on && <Check className="size-4" aria-hidden />}{p.name}{!door && p.kind === "family" && !p.samples && <span className="text-xs font-normal text-muted-foreground">還沒學過</span>}
                  </button>
                );
              })}
            </div>
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { onPick({ name: name.trim() }); setName(""); } }}>
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={20} placeholder="其他人：輸入名字" aria-label="新的人的名字" />
              <Button type="submit" variant="outline" disabled={busy || !name.trim()}><Plus />新增</Button>
            </form>
            {item.picked && <Button variant="ghost" className="w-full text-muted-foreground" disabled={busy} onClick={() => onPick({ person: null })}>選錯了，改回不認得</Button>}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
