export interface ImportEntry {
  house_id?: string | null;
  title: string;
  district?: string | null;
  size_ping?: number | null;
  rent_price?: number | null;
  source?: string | null;
}

export interface ImportRun {
  id: string;
  ran_at: string;
  fetched: number | null;
  skipped: number | null;
  checked: number | null;
  created: ImportEntry[];
  updated: ImportEntry[];
  offline: ImportEntry[];
}

// 每日任務在台灣跑，紀錄一律用台北時間看，不跟著瀏覽器時區走
const RUN_TIME = new Intl.DateTimeFormat("zh-TW", {
  timeZone: "Asia/Taipei",
  month: "numeric",
  day: "numeric",
  weekday: "narrow",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function formatRunTime(iso: string): string {
  const parts = Object.fromEntries(
    RUN_TIME.formatToParts(new Date(iso)).map((p) => [p.type, p.value]),
  );
  return `${parts.month}/${parts.day}（${parts.weekday}）${parts.hour}:${parts.minute}`;
}

export function entryMeta(entry: ImportEntry): string {
  const parts: string[] = [];
  if (entry.district) parts.push(entry.district);
  if (entry.size_ping != null) parts.push(`${entry.size_ping} 坪`);
  if (entry.rent_price != null) parts.push(`$${entry.rent_price.toLocaleString("en-US")}`);
  return parts.join("・");
}

export function houseLink(entry: ImportEntry): string | null {
  return entry.house_id ? `/houses/${encodeURIComponent(entry.house_id)}` : null;
}

export function runSummary(run: ImportRun): { label: string; value: number }[] {
  const items: { label: string; value: number }[] = [];
  if (run.fetched != null) items.push({ label: "抓到", value: run.fetched });
  items.push(
    { label: "新增", value: run.created.length },
    { label: "更新", value: run.updated.length },
    { label: "下架", value: run.offline.length },
  );
  return items;
}
