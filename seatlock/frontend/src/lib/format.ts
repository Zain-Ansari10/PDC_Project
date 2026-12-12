export const CURRENCY = "Rs"

export function money(n: number | null | undefined): string {
  return `${CURRENCY} ${(n ?? 0).toLocaleString()}`
}

/** "2026-12-18 18:00" -> "Fri 18 Dec · 18:00" */
export function showTime(startsAt: string): string {
  const d = new Date(startsAt.replace(" ", "T"))
  if (Number.isNaN(d.getTime())) return startsAt
  const day = d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })
  const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false })
  return `${day} · ${time}`
}

export function clockTime(unixSeconds: number): string {
  return new Date(unixSeconds * 1000).toLocaleTimeString(undefined, { hour12: false })
}

export function mmss(totalSeconds: number): string {
  const s = Math.max(0, Math.ceil(totalSeconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`
}

export const MUTEX_LABEL: Record<string, string> = {
  none: "No locking",
  centralized: "Centralized",
  ricart_agrawala: "Ricart–Agrawala",
}

export const LB_LABEL: Record<string, string> = {
  work_pool: "Work pool",
  round_robin: "Round robin",
}

/** Validated categorical slots (blue, orange, aqua) -- one fixed colour per server. */
export const SERVER_COLORS: Record<number, string> = { 1: "#257de0", 2: "#f47230", 3: "#00b894" }
export const serverColor = (id: number) => SERVER_COLORS[id] ?? "#6a4ce2"
