// Number and date formatting used across the UI.

const nf0 = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function money(x: number | null | undefined): string {
  return x == null || Number.isNaN(x) ? "–" : nf0.format(x);
}

/** Compact amounts for chart axes: 1,200 -> 1.2k, 3,400,000 -> 3.4M. */
export function compact(x: number): string {
  const abs = Math.abs(x);
  if (abs >= 1e9) return `${trim(x / 1e9)}B`;
  if (abs >= 1e6) return `${trim(x / 1e6)}M`;
  if (abs >= 1e3) return `${trim(x / 1e3)}k`;
  return trim(x);
}

function trim(x: number): string {
  return Number(x.toFixed(1)).toString();
}

export function ratio(x: number | null | undefined, digits = 2): string {
  if (x == null || Number.isNaN(x)) return "–";
  return digits === 2 ? nf2.format(x) : x.toFixed(digits);
}

export function pct(x: number | null | undefined, digits = 0): string {
  return x == null || Number.isNaN(x) ? "–" : `${(x * 100).toFixed(digits)}%`;
}

export function signedPct(x: number | null | undefined, digits = 1): string {
  if (x == null || Number.isNaN(x)) return "–";
  const v = (x * 100).toFixed(digits);
  return x > 0 ? `+${v}%` : `${v}%`;
}

export function signed(x: number | null | undefined, digits = 0): string {
  if (x == null || Number.isNaN(x)) return "–";
  const v = digits === 0 ? nf0.format(Math.abs(x)) : Math.abs(x).toFixed(digits);
  return x > 0 ? `+${v}` : x < 0 ? `−${v}` : v;
}

export function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function dateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Run ids look like run_20261217_164836; turn them into a readable date. */
export function runLabel(id: string): string {
  const m = id.match(/^run_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})/);
  if (!m) return id;
  const [, y, mo, d, h, mi] = m;
  return dateTime(`${y}-${mo}-${d}T${h}:${mi}:00`);
}

/** A stable colour per channel name across all charts. */
export const PALETTE = ["#4f46e5", "#0ea5e9", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#ec4899", "#14b8a6", "#f97316", "#64748b"];

export function channelColor(channel: string, channels: string[]): string {
  const i = channels.indexOf(channel);
  return PALETTE[(i < 0 ? 0 : i) % PALETTE.length];
}
