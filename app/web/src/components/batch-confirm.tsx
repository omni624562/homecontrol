import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import type { Plug } from "@/lib/types";

// 整批動作（區域全關／全開、情境）會動到設了「開關前確認」的插座時，先問一次、講是哪幾個
export interface BatchAsk { title: string; plugs: Plug[]; verb: string; go: () => void }

export function BatchConfirm({ ask, onClose }: { ask: BatchAsk | null; onClose: () => void }) {
  return (
    <AlertDialog open={!!ask} onOpenChange={(v) => !v && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{ask?.title}</AlertDialogTitle>
          <AlertDialogDescription className="leading-relaxed">
            這次會動到設了「開關前確認」的：{ask?.plugs.map((p) => p.name).join("、")}。
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>取消</AlertDialogCancel>
          <AlertDialogAction onClick={() => ask?.go()}>{ask?.verb}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
