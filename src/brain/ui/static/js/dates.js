/* The app's one date formatter (spec U2-04): `Dec 9`, or `Dec 9, 2025` outside
 * the current year, rendered in `<time datetime="YYYY-MM-DD">`.
 *
 * Every list uses it: the ledger, the recent rail and the tag view, the tree.
 * The input may be a date-only string or a full ISO timestamp with an offset;
 * only its calendar day is ever shown, so no time of day or UTC offset reaches
 * the screen.
 *
 * PARSED OFF THE STRING, NEVER THROUGH `new Date(iso)`. A bare `YYYY-MM-DD`
 * handed to the Date constructor is UTC midnight, rendered in the viewer's
 * zone, so a note dated the 1st would show as the previous month west of
 * Greenwich. The day the server wrote is the day shown.
 *
 * `formatDay`, `dayIso` and `formatMonth` are pure (tests/test_ui_dates.py runs
 * them under node); only `dayTime` touches the DOM, and only when called.
 */

export const MONTHS = Object.freeze([
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]);

const LEADING_DAY = /^(\d{4})-(\d{2})-(\d{2})/;
const MONTH_KEY = /^(\d{4})-(\d{2})$/;

/* {year, month, day} for a real calendar day at the start of `iso`, else null. */
function parseDay(iso) {
  if (typeof iso !== "string") return null;
  const match = LEADING_DAY.exec(iso);
  if (!match) return null;
  const [year, month, day] = match.slice(1).map(Number);
  /* Date.UTC rolls 2026-02-30 over to March; a round trip that changes the
     fields means the day does not exist. UTC here is arithmetic, not display. */
  const probe = new Date(Date.UTC(year, month - 1, day));
  const real = probe.getUTCFullYear() === year && probe.getUTCMonth() === month - 1
    && probe.getUTCDate() === day;
  return real ? { year, month, day } : null;
}

/* The calendar day of `iso` as `YYYY-MM-DD` (a `<time datetime>` value), or "". */
export function dayIso(iso) {
  return parseDay(iso) ? iso.slice(0, 10) : "";
}

/* `Dec 9` in `now`'s year, `Dec 9, 2025` otherwise; "" for anything invalid. */
export function formatDay(iso, now = new Date()) {
  const parsed = parseDay(iso);
  if (!parsed) return "";
  const label = `${MONTHS[parsed.month - 1]} ${parsed.day}`;
  return parsed.year === now.getFullYear() ? label : `${label}, ${parsed.year}`;
}

/* `YYYY-MM` -> `Jul 2025` (the tree's month headers); "" for anything invalid. */
export function formatMonth(key) {
  const match = typeof key === "string" ? MONTH_KEY.exec(key) : null;
  if (!match) return "";
  const month = Number(match[2]);
  return month >= 1 && month <= 12 ? `${MONTHS[month - 1]} ${match[1]}` : "";
}

/* A `<time>` showing `formatDay(iso)`, or null when `iso` is not a date, so the
   caller decides what an undated row shows. */
export function dayTime(iso) {
  const label = formatDay(iso);
  if (!label) return null;
  const node = document.createElement("time");
  node.dateTime = dayIso(iso);
  node.textContent = label;
  return node;
}
