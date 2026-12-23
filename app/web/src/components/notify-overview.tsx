import { secUrl } from "@/lib/sec-url";
import { useEffect, useState, type ReactNode } from "react";
import { BellRing, ChevronRight } from "lucide-react";
import { SCard } from "@/components/settings-rows";
import { api } from "@/lib/api";
import { adminHref, useOutside } from "@/lib/logout";
import type { HubState } from "@/lib/types";
import { cn } from "@/lib/utils";

// 設定 → 通知最下面：這一頁上面那幾個開關以外，其他所有會通知你的事。
// 開關分散在攝影機、自動化、生活、在外面用…各自的地方（一件事只有一個家），這裡只列出來、說現在開著沒有，點了帶過去改。

type Pill = "on" | "off" | "always";
const PILL: Record<Pill, [string, string]> = {
  on: ["開", "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"],
  off: ["關", "bg-muted text-muted-foreground"],
  always: ["一定會", "bg-sky-500/10 text-sky-700 dark:text-sky-400"],
};

interface Cam { id: string; name: string; enabled?: boolean; alert?: boolean; fall?: boolean; faces?: boolean; pet_notify?: boolean; still?: { on?: boolean } | null; sound?: { on?: boolean } | null }

function Row({ label, hint, pill, href }: { label: ReactNode; hint: ReactNode; pill: Pill; href: string }) {
  const [word, cls] = PILL[pill];
  const away = useOutside();
  if (away && adminHref(href))  // 在外面打不開管理用的頁面：只講，不給點
    return (
      <div className="flex items-center gap-3 px-4 py-3 sm:px-5">
        <span className="min-w-0 flex-1">
          <span className="block font-medium leading-snug">{label}</span>
          <span className="mt-0.5 block text-sm leading-snug text-muted-foreground">{hint}</span>
        </span>
        <span className={cn("shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium", cls)}>{word}</span>
      </div>
    );
  return (
    <a href={href} className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none sm:px-5">
      <span className="min-w-0 flex-1">
        <span className="block font-medium leading-snug">{label}</span>
        <span className="mt-0.5 block text-sm leading-snug text-muted-foreground">{hint}</span>
      </span>
      <span className={cn("shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium", cls)}>{word}</span>
      <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
    </a>
  );
}

function Group({ title }: { title: string }) {
  return <div className="bg-muted/40 px-4 py-1.5 text-xs font-semibold text-muted-foreground sm:px-5">{title}</div>;
}

export function NotifyOverview({ state }: { state: HubState }) {
  const [cams, setCams] = useState<Cam[] | null>(null);
  useEffect(() => {
    api<{ cameras: Cam[] }>("GET", "/api/cameras").then((d) => setCams(d.cameras || [])).catch(() => setCams([]));
  }, []);
  const s = state.settings as Record<string, unknown>;
  const gn = state.settings.goodnight || {};
  const away = state.settings.away;
  const patrol = (s.patrol || {}) as { on?: boolean; time?: string; notify?: string };
  const L = state.calendar.local;
  const onOff = (v: boolean): Pill => (v ? "on" : "off");

  const camRows = (cams || []).filter((c) => c.enabled !== false).map((c) => {
    const what = [c.alert && "不認得的人", c.faces && "認出家人", c.fall && "跌倒", c.still?.on && "很久沒走動", c.sound?.on && "聽到警報聲等", c.pet_notify && "貓狗"].filter(Boolean) as string[];
    return <Row key={c.id} label={c.name} hint={what.length ? what.join("、") : "沒有開任何通知"} pill={onOff(what.length > 0)} href="#cameras" />;
  });

  return (
    <SCard id="s-notify-all" icon={BellRing} title="其他會通知你的事">
      <div className="px-4 py-2.5 text-sm text-muted-foreground sm:px-5">上面幾個開關以外，所有會發通知的事；點一下到那個地方改</div>
      <Group title="攝影機" />
      {cams === null ? <div className="px-4 py-3 text-sm text-muted-foreground sm:px-5">讀取中…</div> : camRows.length ? camRows : <div className="px-4 py-3 text-sm text-muted-foreground sm:px-5">還沒有攝影機</div>}
      <Group title="有人回家、出門、睡前" />
      <Row label="沒人在家時" hint="攝影機看到人、有人進了家門、還有電器（高風險電器）開著" pill="always" href="#schedule/leave" />
      <Row label="回家、出門" hint="門口認出家人回家；家裡只剩一個人、還有電器開著時問要不要出門" pill="always" href="#schedule/arrive" />
      <Row label="晚安檢查" hint={gn.mode === "none" ? "沒有開" : `${gn.at || "23:30"} ${gn.mode === "off" ? "自動關掉電器，再告訴你結果" : "還有電器開著就通知"}`} pill={onOff(gn.mode !== "none")} href="#schedule/night" />
      <Row label="離家模式" hint={away?.auto_on || away?.auto_off ? "自動打開、關閉時通知" : "自己打開、關閉，不另外通知"} pill={onOff(!!(away?.auto_on || away?.auto_off))} href="#schedule/away" />
      <Group title="插座" />
      <Row label="插座連不上、恢復" hint="單獨一台斷線超過 10 分鐘；整個 Wi-Fi 斷掉時只講一次" pill="always" href="#status/system" />
      <Row label="定時關閉、最長開啟時間" hint="時間到關掉了，或插座沒回應關不掉" pill="always" href="#schedule" />
      <Row label="停電後恢復插座" hint="停電回來、開關跟停電前不一樣，恢復了哪些" pill={onOff(s.power_restore !== false)} href="#schedule" />
      <Row label="排程沒做完" hint="插座連不上、排程沒執行到，連回來補做" pill="always" href="#schedule" />
      <Group title="網路" />
      <Row label="外網、Wi-Fi、基地台斷線" hint="斷了、恢復了各講一次" pill="always" href={secUrl("net")} />
      <Group title="資安中心（盾牌圖示，標題有「資安中心」）" />
      <Row label="攻擊和可疑的裝置" hint="有裝置碰了誘餌、連到攻擊者、電腦多了帳號或挖礦程式、正在被攻擊的漏洞" pill="always" href={secUrl("story")} />
      <Row label="路由器設定被改、網路監測" hint="跟記下來的基準不一樣、憑證快到期之類" pill="always" href={secUrl("net")} />
      <Group title="生活" />
      <Row label="垃圾車快到了" hint="剩 3 站時" pill={onOff(!!L?.garbage_notify)} href="#life" />
      <Row label="停水停電" hint="新公告會影響你家時" pill={onOff(!!L?.outage_notify)} href="#life" />
      <Row label="Claude 巡家" hint={patrol.on ? `每天 ${patrol.time || "22:30"}・${patrol.notify === "issue" ? "有事才通知" : "每天都通知"}` : "沒有開"} pill={onOff(!!patrol.on)} href="#settings/s-ask" />
      <Group title="帳號與連線" />
      <Row label="從外面登入、新裝置、通行金鑰" hint="裝置第一次從外面登入或換了金鑰、有新裝置配對、登記或允許新的通行金鑰" pill="always" href="#settings/s-devices" />
      <Row label="家庭中控連不上、恢復" hint="樹莓派上的程式卡住、自動重新啟動" pill="always" href="#status/system" />
    </SCard>
  );
}
