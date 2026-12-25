import { useState, type ReactNode } from "react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { PanelHead } from "@/components/panel-head";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { X } from "lucide-react";
import { Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from "@/components/ui/drawer";
import { useMedia } from "@/lib/hub";
import { cn } from "@/lib/utils";

// 面板：電腦是置中的對話框，手機是從下面滑上來的抽屜（可以往下拖關掉）
export function Sheet({
  open, onOpenChange, title, description, icon, children, wide, aside, inline, dirty,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  children: ReactNode;
  wide?: boolean | "xl";
  // 標題列右邊：這個面板最重要的一項（狀態、數字、開關）
  aside?: ReactNode;
  // 不是彈出的面板，直接放在頁面上的一張卡片
  inline?: boolean;
  // 有還沒儲存的修改：點旁邊、按 X、Esc 要關的時候先問，不會一滑就不見（面板裡的「取消」是自己說不要了，不問）
  dirty?: boolean;
}) {
  const desktop = useMedia("(min-width: 768px)");
  const [ask, setAsk] = useState(false);
  const change = (v: boolean) => { if (!v && dirty) setAsk(true); else onOpenChange(v); };
  const confirm = (
    <AlertDialog open={ask} onOpenChange={setAsk}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>還沒儲存，要放棄修改嗎？</AlertDialogTitle>
          <AlertDialogDescription>剛剛改的還沒存起來。</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>繼續編輯</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={() => { setAsk(false); onOpenChange(false); }}>放棄修改</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
  if (inline)
    return (
      <section className="overflow-hidden rounded-xl border bg-card shadow-xs">
        <PanelHead icon={icon} title={title} sub={description} end={aside} />
        <div className="p-4 sm:p-5">{children}</div>
      </section>
    );
  const head = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-left">
      {icon && <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-background text-foreground/70 [&_svg]:size-5">{icon}</div>}
      {/* basis：右邊的東西太寬時（例如狀態＋開關）它換到下一列，標題不會被擠成一字一行 */}
      <div className="min-w-0 flex-1 basis-32">
        {desktop ? <DialogTitle className="text-lg">{title}</DialogTitle> : <DrawerTitle className="text-lg">{title}</DrawerTitle>}
        {description &&
          (desktop ? (
            <DialogDescription className="leading-relaxed">{description}</DialogDescription>
          ) : (
            <DrawerDescription className="leading-relaxed">{description}</DrawerDescription>
          ))}
      </div>
      {aside && <div className="ml-auto flex shrink-0 items-center gap-3">{aside}</div>}
    </div>
  );
  if (desktop)
    return (
      <>
      <Dialog open={open} onOpenChange={change}>
        <DialogContent
          className={cn(
            "flex max-h-[88vh] flex-col gap-0 overflow-hidden rounded-2xl p-0",
            wide === "xl" ? "sm:max-w-5xl" : wide ? "sm:max-w-2xl" : "sm:max-w-md",
          )}
        >
          <DialogHeader className="shrink-0 border-b bg-muted/60 px-6 py-3.5 pr-14 dark:bg-muted/40">{head}</DialogHeader>
          <div className="scroll-area min-h-0 min-w-0 flex-1 overflow-y-auto px-6 pt-4 pb-6">{children}</div>
        </DialogContent>
      </Dialog>
      {confirm}
      </>
    );
  return (
    <>
    <Drawer open={open} onOpenChange={change} dismissible={!dirty}>
      <DrawerContent className="max-h-[92vh]">
        {/* 手機：除了往下拖，右上角也有一顆看得到的關閉（編輯既有項目時底下只有「刪除」「儲存」，要有出口） */}
        <DrawerHeader className="relative border-b pt-2 pr-12 pb-3">
          {head}
          {/* 有沒存的修改時往下拖關不掉（dismissible=false），只剩這顆：按了先問 */}
          {dirty ? (
            <button type="button" aria-label="關閉" onClick={() => change(false)} className="absolute top-1.5 right-2 inline-flex size-9 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted active:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><X className="size-5" /></button>
          ) : (
            <DrawerClose aria-label="關閉" className="absolute top-1.5 right-2 inline-flex size-9 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted active:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><X className="size-5" /></DrawerClose>
          )}
        </DrawerHeader>
        <div className="scroll-area min-h-0 overflow-y-auto px-4 pt-3 pb-[max(1.5rem,env(safe-area-inset-bottom))]">{children}</div>
      </DrawerContent>
    </Drawer>
    {confirm}
    </>
  );
}
