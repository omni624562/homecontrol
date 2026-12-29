// 伺服器 /api/state 的資料（只列畫面用到的欄位）

export type Protect = "" | "confirm_off" | "confirm" | "lock";

// 照使用習慣算用電：電器瓦數、一週幾天、一天幾次、一次幾分
export interface Usage {
  kind: string;
  watts: number;
  days: number;
  times: number;
  minutes: number;
}

export interface Plug {
  id: string;
  name: string;
  room: string | null;
  is_on: boolean;
  online: boolean;
  power: number | null;
  keep_on: boolean;
  risky?: boolean;
  short?: string | null; // 地圖上用的短名稱
  icon?: string | null; // 自己選的圖示（空白 = 照名稱猜）
  usage?: Usage | null; // 照使用習慣算（插座常開的電器）
  protect: Protect;
  max_on_s: number | null;
  on_since: number | null;
  timer: number | null;
  standby: boolean;
  model?: string;
  kasa_name?: string;
  host?: string;
  device?: string;
  mode?: "metered" | "estimated";
  matter?: boolean;
  led?: boolean;
  rssi?: number | null;
  cloud?: boolean | null;
  native?: {
    ok: boolean;
    msg: string;
    schedule: number;
    kasa: KasaRule[];
    kasa_away?: KasaAway[];
  } | null;
  net?: {
    fw?: string;
    hw?: string;
    model?: string;
    ssid?: string;
    key_type?: number | null;
    cloud_bound?: boolean | null;
    fw_updates?: { version?: string }[];
    fw_check?: string;
  } | null;
}

export interface KasaRule {
  sact: number;
  opt: number;
  val: number;
  wday: number[];
  enable: number;
  repeat?: number;
  smin?: number;
}

export interface KasaAway {
  smin: number;
  emin: number;
  wday: number[];
  enable: number;
}

export type TimeMode = "clock" | "sunrise" | "sunset";

export interface Schedule {
  id: string;
  enabled: boolean;
  time: string;
  days: number[];
  action: "on" | "off" | "scene";
  scene: string | null;
  plugs: string[];
  restore_at: string | null;
  duration_s: number | null;
  backup: boolean;
  time_mode?: TimeMode;
  offset_min?: number;
  skip_holiday?: boolean;
  skip_rain?: boolean;
  need_home?: boolean;
  today?: string | null;
  backup_status?: {
    total: number;
    ok: number;
    issues: { plug: string; reason: string; pending?: boolean }[];
    rules?: [number, number, number, number[]][];
  };
  skip_today?: string | null;
  skipped?: string | null;
}

export interface HabitSuggestion {
  key: string;
  plug: string;
  action: "on" | "off";
  time: string;
  days: number[];
  mode: TimeMode;
  offset_min: number;
  hits: number;
  of: number;
}

export interface Room {
  id: string;
  name: string;
  icon?: string;
}

export interface Scene {
  id: string;
  name: string;
  icon: string;
  actions?: Record<string, "on" | "off" | "keep">;
  others?: "keep" | "off";
}

export interface Person {
  id: string;
  name: string;
  macs: string[];
  home: boolean | null;
  since?: number;
  why?: string; // 為什麼這樣判斷（一句話）
  stay?: number; // 手機從這時候斷線，但大門口沒看到人出去：先當作在家
  door_t?: number; // 出門時大門口看到人出去的時間
  door_cam?: string;
  phone?: number | null; // 手機最後連線的時間
  where?: Where | null; // 在哪個房間（實驗，教過房間才有）
}

export interface Where {
  room: string | null; // 把握不夠時是 null
  name: string | null;
  p: number;
  top: { room: string; name: string; p: number }[];
  samples: number;
  borrowed?: boolean; // 自己沒教夠，借用其他家人教的房間
  motion?: string[]; // 最近有動靜、因此加分的房間
}

export interface Hourly {
  t: string;
  temp: number | null;
  feels: number | null;
  pop: number | null;
  code: string | null;
  text: string | null;
  day: number;
}

export interface Daily {
  date: string;
  max: number | null;
  min: number | null;
  pop: number | null;
  code: string | null;
  text: string | null;
  uv: number | null;
}

export interface Weather {
  temp: number | null;
  feels: number | null;
  humidity: number | null;
  wind: number | null;
  obs_text: string | null;
  code: string | null;
  text: string | null;
  day: number;
  station: string | null;
  station_km: number | null;
  obs_at: string | null;
  rain: { station: string; km: number; today: number | null; past24h: number | null } | null;
  air: { site: string; km: number | null; aqi: number | null; status: string | null; pm25: number | null } | null;
  place: string | null;
  hourly: Hourly[];
  daily: Daily[];
  pop_today: number | null;
  pop_tomorrow: number | null;
  rain_mm: number;
  rain_pop: number;
  updated: number | null;
  error: string | null;
  air_key: boolean;
  air_error?: string | null;
}

export interface Truck {
  none?: boolean;
  car?: string;
  at?: string;
  at_stop?: string;
  stops?: number;
  m?: number;
  eta_min?: number;
}

export interface GarbageStop {
  lineid: string;
  line: string;
  rank: number;
  name: string;
  time: string;
  m?: number;
  memo?: string;
  days: Record<"garbage" | "recycling" | "foodscraps", number[]>;
}

export interface Outage {
  id: string;
  kind: "water" | "power";
  src: string;
  start: string;
  end: string;
  area: string;
  reason: string;
  hit: "road" | "town";
  pressure?: boolean;
}

export interface BusStop { id: string; name: string; m: number }
export interface BusDir { gb: string; to: string; stop: BusStop | null; sec: number | null; near: BusStop[]; first?: string | null } // first：下一班首班車從起點發車的時間
export interface BusInfo {
  names: string[];
  routes: { id: string; name: string; base: string; dirs: BusDir[] }[]; // base：設定裡寫的名字（「橘18福隆路」算在「橘18」）
  missing: string[];
  error: string | null;
  updated: number | null;
  nearby?: { name: string; m: number; stop: string }[]; // 家附近（800 公尺內）有站牌的路線，近到遠
}

export interface BikeStation { sno: string; name: string; m: number; x?: number; y?: number; // x、y：離家往東、往北幾公尺
  bikes: number; ebikes: number; docks: number; ok: boolean }
export interface BikeInfo { show: boolean; near: BikeStation[]; main: string | null; error: string | null; updated: number | null }

export interface Local {
  bus?: BusInfo;
  bike?: BikeInfo;
  garbage: {
    stop: GarbageStop;
    today: string[];
    next: { date: string; kinds: string[]; off?: string }[]; // off：停收（春節停收、除夕停收）
    off_today?: string | null; // 今天照星期該收，但是停收日
    history?: { d: string; m: number }[]; // 最近幾次實際到的時間（第幾分鐘）
    truck: Truck | null;
    watching: boolean;
    done?: boolean; // 今天的已經收過了（next 從明天以後開始）
    usual?: string; // 最近幾次實際到的時間（和表定差很多才有）
  } | null;
  stops: GarbageStop[];
  outages: Outage[]; // 只有範圍包含家裡地址的
  outages_other?: number; // 同一區、但沒寫到家裡地址的公告有幾則
  roads: string[];
  place: string | null;
  errors: Record<string, string>;
  updated: Record<string, number>;
  garbage_supported: boolean;
  garbage_notify: boolean;
  outage_notify: boolean;
  fun?: boolean;
}

export interface HubState {
  version: number;
  now: number;
  plugs: Plug[];
  rooms: Room[];
  scenes: Scene[];
  people: Person[];
  presence_log?: PresenceEvent[];
  away_wait?: { names: string[]; why: string; until: number | null } | null; // 還沒執行「出門」是在等什麼
  room_seen?: number | null; // 房間的攝影機上次看到有人走動
  summary: { power: number | null; energy_today: number; cost_today: number; cost_month: number; hours_today?: number; on_count?: number; history?: { day: string; kwh: number; hours?: number }[] };
  settings: {
    away?: { enabled: boolean; start: string; end: string; plugs: string[]; auto_on?: boolean; auto_h?: number; auto_off?: boolean; auto_started?: number };
    goodnight?: { at?: string; mode?: "notify" | "off" | "none"; keep?: string[] };
    [k: string]: unknown;
  };
  schedules: Schedule[];
  habits?: { suggestions: HabitSuggestion[]; days: number };
  sun?: { sunrise: number | null; sunset: number | null; located?: boolean };
  casts?: CastDev[];
  calendar: { holiday: string | null; day_off?: boolean; rain: string | null; weather: Weather | null; weather_show: boolean; local: Local; alerts?: Alerts };
  router?: { configured: boolean; ok: boolean; error?: string | null; ssids?: string[]; nodes?: { mac: string; model: string; ip: string; main: boolean }[] };
  assistant?: Assistant;
  notify?: { line: boolean; name: string; error: string | null; covered?: boolean; paused?: boolean; line_on?: boolean };
  matter?: { online: boolean; commissioned: boolean; manual_code: string; qr_code: string; fabrics: { vendor: string; label: string }[]; plugs: number; running: boolean };
  net_events?: { kind?: string; start: number; end: number | null; ssid?: string; devices?: number }[];
  backup?: Backup;
  app_version?: string;
}

// 每天自動備份 data/
export interface Backup {
  configured: boolean;
  dir: string | null;
  count: number;
  latest: string | null;
  busy?: boolean;
  ok?: boolean;
  at?: number;
  file?: string;
  size?: number;
  error?: string | null;
  verified?: boolean; // 做完有試著還原過
}

// 誰在家的最近變化：有 name 的是某人回家／出門，有 scene 的是因此執行了情境
export interface PresenceEvent {
  t: number;
  name?: string;
  home?: boolean;
  scene?: string;
  stay?: boolean; // 手機斷線，但大門口沒看到這個人出去：先當作還在家
  door?: "in" | "out"; // 大門口看到有人進來／出去：k 人（why 是攝影機名稱）
  k?: number;
  hold?: boolean; // 手機都不在、但攝影機剛看到人：「出門」先不執行
  n?: number;
  door_t?: number; // 這次出門，大門口看到人出去的時間（看錄影用）
  cam?: string;
  alert?: "in" | "inout" | "out" | "none"; // 沒人在家時：有人進了家門／進來又出去／那個人出去了／房間看到人但大門口沒人進來（沒通知）
  why: string;
}

// 已配對的裝置
export interface PairedDevice {
  id: string;
  name: string;
  created: number;
  last_seen: number;
  current: boolean;
  remote?: boolean;
  last_remote?: { t: number; ip: string } | null;
  key?: boolean; // 這台有沒有登記通行金鑰
  push?: boolean; // 這台有沒有綁推播
  from?: string | null; // 換到網址那一邊的記錄：原本（IP 那邊）是哪一筆
  boot?: boolean; // 被允許中：10 分鐘內可以從外面新增通行金鑰
  pk_left?: number; // 通行金鑰的驗證還剩幾秒（0 = 下次在外面要按指紋）
}

// Chromecast（含內建 Chromecast 的電視、Nest Hub）：只讀的狀態
export interface CastDev {
  id: string; // 裝置的 uuid
  name: string;
  model: string | null;
  online: boolean;
  standby: boolean | null;
  app: string | null; // 正在跑的 App（YouTube、Netflix…）；沒在跑是 null
  state: "PLAYING" | "PAUSED" | "BUFFERING" | "IDLE" | null;
  title: string | null;
  sub: string | null; // 演出者、劇名
  volume: number | null; // 0～100
  muted: boolean | null;
}
// 有在用：開著一個 App，而且不是待機畫面（相簿、時鐘那種）
export const castActive = (c?: CastDev | null) => !!c && c.online && !!c.app && !/backdrop|ambient|screensaver/i.test(c.app);

// /api/energy：插座記錄的開機時間 × 瓦數
export interface EnergyPlug {
  id: string;
  name: string;
  icon?: string | null;
  watts: number | null;
  known: boolean;
  room: string | null;
  today_min: number;
  month_min: number;
  same_min: number;
  month_kwh: number;
  month_cost: number;
  days: number[];
  months: number[];
}

export interface Energy {
  price: number;
  season: string;
  day_of_month: number;
  month_days: number;
  today: { kwh: number; hours: number };
  month: { kwh: number; cost: number; hours: number };
  projected: { kwh: number; cost: number };
  same_period: { kwh: number; cost: number; hours: number };
  days: { day: string; kwh: number; hours: number }[];
  months: { month: string; kwh: number; hours: number; cost?: number }[];
  rooms: { name: string; kwh: number; hours?: number }[];
  plugs: EnergyPlug[];
  insights: { kind: string; plug?: string; text: string }[];
  updated: number;
}

export interface Assistant {
  configured: boolean;
  model: string;
  models: { id: string; name: string }[];
  month_usd: number;
  month_count: number;
  cap: number;
}

export interface AskAction {
  id: string;
  kind: "power" | "all_off" | "schedule" | "scene" | "look" | "vision_on" | "arrive" | "motion";
  label: string;
  plug?: string;
  on?: boolean;
  body?: unknown;
  rule_id?: string | null;
  state?: "doing" | "done" | "skip" | "err";
  err?: string;
}

// 停班停課、天氣特報、地震、供電、空品預報（後端 alerts.py）
export interface DayOff { text: string; work: boolean; school: boolean; part: string | null; full: boolean }
export interface Alerts {
  county: string | null;
  town: string | null;
  dayoff: { today: DayOff | null; tomorrow: DayOff | null };
  dgpa_any: boolean;
  warnings: { name: string; phen: string; start: string | null; end: string | null }[];
  quake: { no: number; time: string; text: string; mag: number | null; depth: number | null; where: string; county_intensity: string | null; station: { name: string; km: number; intensity: string } | null; here: string | null; rank: number } | null;
  power: { rate: number | null; light: string | null; light_name: string | null; peak: string | null; load: string | null; util: string | null; published: string | null } | null;
  air: { date: string; aqi: number; status: string; pollutant: string | null; zone: string }[];
  air_key: boolean;
  cwa_key: boolean;
  errors: Record<string, string>;
  updated: Record<string, number>;
}
