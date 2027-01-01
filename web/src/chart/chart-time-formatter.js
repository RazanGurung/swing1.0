// Match the pinned library's UTC-to-local label conversion while reusing Intl
// formatters instead of constructing one for every tick on a redraw.
const optionsByType = [
  { year: 'numeric' },
  { month: 'short' },
  { day: 'numeric' },
  { hour12: false, hour: '2-digit', minute: '2-digit' },
  { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' },
];
const formatters = new Map();

export function formatChartTick(time, type, locale) {
  const options = optionsByType[type];
  if (!options) return null;
  let date;
  if (typeof time === 'number') date = new Date(time * 1000);
  else if (typeof time === 'string') {
    const [year, month, day] = time.split('-').map(Number);
    date = new Date(Date.UTC(year, month - 1, day));
  } else if (time && typeof time === 'object') {
    date = new Date(Date.UTC(time.year, time.month - 1, time.day));
  } else return null;
  const localDate = new Date(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate(),
    date.getUTCHours(), date.getUTCMinutes(), date.getUTCSeconds(), date.getUTCMilliseconds());
  if (!Number.isFinite(localDate.getTime())) return localDate.toLocaleString(locale, options);
  // Format the same wall-clock fields in UTC so a cached formatter does not
  // retain an obsolete host timezone after the operating-system zone changes.
  const labelDate = new Date(Date.UTC(localDate.getFullYear(), localDate.getMonth(), localDate.getDate(),
    localDate.getHours(), localDate.getMinutes(), localDate.getSeconds(), localDate.getMilliseconds()));
  const key = `${locale}:${type}`;
  let formatter = formatters.get(key);
  if (!formatter) {
    if (formatters.size >= 32) formatters.clear();
    formatter = new Intl.DateTimeFormat(locale, { ...options, timeZone: 'UTC' });
    formatters.set(key, formatter);
  }
  return formatter.format(labelDate);
}
