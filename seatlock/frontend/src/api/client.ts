import axios, { AxiosError } from "axios"

import type {
  BookingResult,
  ClusterView,
  FailoverConfig,
  HoldResult,
  LamportEntry,
  LoadSample,
  LogEvent,
  Results,
  RushConfig,
  SeatsResponse,
  Settings,
  Show,
  Stats,
} from "./types"

// Empty = same origin (the Vite dev server proxies /api and /ws to the dispatcher on :8000).
// Set VITE_DISPATCHER_URL (e.g. http://192.168.1.10:8000) to talk to a dispatcher elsewhere.
export const DISPATCHER_URL: string = (import.meta.env.VITE_DISPATCHER_URL ?? "").replace(/\/$/, "")

const http = axios.create({
  baseURL: DISPATCHER_URL,
  // The dispatcher may try up to 3 servers (10 s each) before giving up.
  timeout: 45_000,
})

export function wsUrl(topics: string[]): string {
  const query = topics.length ? `?topics=${topics.join(",")}` : ""
  if (DISPATCHER_URL) return `${DISPATCHER_URL.replace(/^http/, "ws")}/ws${query}`
  const proto = window.location.protocol === "https:" ? "wss" : "ws"
  return `${proto}://${window.location.host}/ws${query}`
}

// ---------------------------------------------------------------- retries

/** Network errors, timeouts and 5xx are worth retrying; business errors are not. */
export function isRetryable(err: unknown): boolean {
  if (!(err instanceof AxiosError)) return false
  if (!err.response) return true
  return [502, 503, 504].includes(err.response.status)
}

/**
 * Call `fn` until it succeeds. The caller builds the request body (with its request_id)
 * once, outside `fn`, so every retry carries the SAME request_id: the servers recognise
 * the repeat and never book or charge twice.
 */
export async function withRetry<T>(
  fn: () => Promise<T>,
  { attempts = 3, onRetry }: { attempts?: number; onRetry?: (attempt: number, err: unknown) => void } = {},
): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await fn()
    } catch (err) {
      if (attempt >= attempts || !isRetryable(err)) throw err
      onRetry?.(attempt, err)
      await new Promise((r) => setTimeout(r, 700 * attempt))
    }
  }
}

export function errorMessage(err: unknown): string {
  if (err instanceof AxiosError) {
    const data = err.response?.data as { message?: string; detail?: string } | undefined
    if (data?.message) return data.message
    if (data?.detail) return String(data.detail)
    if (!err.response) return "Cannot reach the booking service. Is the dispatcher running on port 8000?"
    return `Request failed (HTTP ${err.response.status})`
  }
  return err instanceof Error ? err.message : String(err)
}

// ---------------------------------------------------------------- customer API

export const api = {
  shows: () => http.get<{ shows: Show[] }>("/api/shows").then((r) => r.data.shows),
  seats: (showId: string) => http.get<SeatsResponse>(`/api/shows/${showId}/seats`).then((r) => r.data),
  hold: (body: { request_id: string; customer_id: string; show_id: string; seats: string[] }) =>
    http.post<HoldResult>("/api/hold", body).then((r) => r.data),
  pay: (body: { request_id: string; customer_id: string; hold_id: string }) =>
    http.post<BookingResult>("/api/pay", body).then((r) => r.data),
  cancel: (body: { request_id: string; customer_id: string; hold_id: string }) =>
    http.post<{ ok: boolean; message?: string }>("/api/cancel", body).then((r) => r.data),
}

// ---------------------------------------------------------------- admin API

export const admin = {
  servers: () => http.get<ClusterView>("/api/admin/servers").then((r) => r.data),
  settings: () => http.get<{ settings: Settings }>("/api/admin/settings").then((r) => r.data.settings),
  setSettings: (patch: Partial<Settings>) =>
    http.post<{ settings: Settings }>("/api/admin/settings", patch).then((r) => r.data.settings),
  crash: (id: number) => http.post(`/api/admin/servers/${id}/crash`).then((r) => r.data),
  restart: (id: number) => http.post(`/api/admin/servers/${id}/restart`).then((r) => r.data),
  dropReplies: (id: number, on: boolean) =>
    http.post(`/api/admin/servers/${id}/drop-replies`, null, { params: { on } }).then((r) => r.data),
  slow: (id: number, ms: number) => http.post(`/api/admin/servers/${id}/slow`, null, { params: { ms } }).then((r) => r.data),
  failover: (cfg: FailoverConfig) => http.post("/api/admin/failover", cfg).then((r) => r.data),
  rush: (cfg: RushConfig) => http.post("/api/admin/rush", cfg).then((r) => r.data),
  stats: () => http.get<Stats>("/api/admin/stats").then((r) => r.data),
  results: () => http.get<Results>("/api/admin/results").then((r) => r.data),
  events: (limit = 300) => http.get<{ events: LogEvent[] }>("/api/admin/events", { params: { limit } }).then((r) => r.data.events),
  lamport: (limit = 300, q?: string) =>
    http
      .get<{ entries: LamportEntry[]; clocks: Record<string, number> }>("/api/admin/lamport", {
        params: { limit, ...(q ? { q } : {}) },
      })
      .then((r) => r.data),
  load: () => http.get<{ history: LoadSample[] }>("/api/admin/load").then((r) => r.data.history),
  reset: (clearResults = false) =>
    http.post("/api/admin/reset", null, { params: { clear_results: clearResults } }).then((r) => r.data),
}
