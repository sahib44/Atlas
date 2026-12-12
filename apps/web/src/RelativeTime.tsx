import { date } from "./api";

export function RelativeTime({ value }: { value?: string | null }) {
  if (!value) return null;
  const elapsed = Math.max(0, (Date.now() - Date.parse(value)) / 1000);
  const text = elapsed < 60 ? "Now" : elapsed < 3600 ? `${Math.floor(elapsed / 60)}m`
    : elapsed < 86400 ? `${Math.floor(elapsed / 3600)}h` : elapsed < 604800 ? `${Math.floor(elapsed / 86400)}d`
      : new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  return <time dateTime={value} title={date(value)}>{text}</time>;
}
