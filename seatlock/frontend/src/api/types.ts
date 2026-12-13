// Shapes returned by the SeatLock dispatcher (see seatlock/backend/README.md).

export type SeatState = "free" | "held" | "booked"
export type MutexMode = "none" | "centralized" | "distributed"
export type LbMode = "work_pool" | "round_robin"

export interface Show {
  show_id: string
  movie: string
  starts_at: string
  hall: string
  price: number
  free: number
  held: number
  booked: number
  total: number
}

export interface Seat {
  seat_id: string
  row_label: string
  number: number
  section: "standard" | "premium"
  state: SeatState
  customer_id: string | null
  hold_id: string | null
  updated_ts?: number
  updated_by?: number | null
}

export interface Meta {
  served_by: number | null
  attempts: number
  retried: boolean
  failed_servers: number[]
}

export interface ApiResult {
  ok: boolean
  error?: string
  message?: string
  request_id?: string
  duplicate?: boolean
  served_by?: number
  _meta?: Meta
}

export interface HoldResult extends ApiResult {
  status: "held"
  hold_id: string
  show_id: string
  seats: string[]
  amount: number
  expires_at: number
  hold_ttl: number
}

export interface BookingResult extends ApiResult {
  status: "booked"
  show_id: string
  seats: string[]
  booking_ids: string[]
  payment_id: string
  amount: number
  hold_id?: string
  booked_by?: number
}

export interface SeatsResponse {
  show: Omit<Show, "free" | "held" | "booked" | "total">
  seats: Seat[]
  hold_ttl: number
}

export interface ServerCard {
  id: number
  url: string
  alive: boolean
  roles: string[]
  clock: number | null
  coordinator: number | null
  role_info: { primary: number | null; backup: number | null; epoch: number } | null
  drop_replies: boolean
  slow_ms: number
  last_seq: number | null
  election_in_progress: boolean
  inflight: number
  completed: number
  failed: number
  avg_latency_ms: number | null
  queued: number
}

export interface ClusterView {
  servers: ServerCard[]
  coordinator: number | null
  primary: number | null
  backup: number | null
}

export interface Settings {
  mutex_mode: MutexMode
  ordered_locking: boolean
  process_delay_ms: number
  hold_ttl: number
  lock_timeout: number
  lb_mode: LbMode
  slots_per_server: number
  attempt_timeout: number
  max_attempts: number
}

export interface LogEvent {
  ts: number
  wall: number
  server: number
  event: string
  msg: string
  show_id: string | null
  seat: string | null
  election_id?: string
  ids?: number[]
  to?: number | number[] | null
  winner?: number
  peer?: number
  [key: string]: unknown
}

export interface LoadSample {
  t: number
  servers: Record<string, { completed: number; inflight: number; alive: boolean }>
  queued: number
}

export interface ModeMessages {
  messages: number
  entries: number
  per_booking: number | null
}

export interface Stats {
  double_booked_seats: number | null
  extra_bookings: number | null
  duplicate_charges: number | null
  messages: Record<"centralized" | "distributed", ModeMessages>
  duplicates_recognised: number
  lock_timeouts: number
  dispatcher_retries: number
  requests_per_server: Record<string, number>
  seats: {
    total_bookings?: number
    total_payments?: number
    revenue?: number
    active_holds?: number
    expired_holds?: number
    error?: string
  }
}

export interface RushConfig {
  users?: number
  show_id?: string
  hot_seats?: number
  seats_per_user?: number
  flow?: "book" | "hold_pay"
  spread?: boolean
  deadlock?: boolean
  ramp_seconds?: number
}

export interface RushSummary {
  when: string
  config: RushConfig
  mutex_mode: MutexMode
  ordered_locking: boolean
  lb_mode: LbMode
  users: number
  succeeded: number
  failed: number
  errors: Record<string, number>
  served_by: Record<string, number>
  retried: number
  duration_s: number
  throughput_rps: number | null
  latency_ms: { p50: number | null; p95: number | null; max: number | null }
  double_booked_seats: number | null
  new_double_bookings: number | null
}

export interface Measurement {
  server: number
  t_crash: number
  was_coordinator: boolean
  was_primary: boolean
  recovered_after_s: number
  detect_s: number | null
  new_coordinator: number | null
  new_primary: number | null
}

export type FailoverTarget = "coordinator" | "primary" | "backup" | "1" | "2" | "3"

export interface FailoverConfig {
  duration_s?: number
  rate?: number
  crash_at_s?: number
  restart_at_s?: number | null
  target?: FailoverTarget
}

export type FailoverPhaseName = "before" | "outage" | "after"

export interface FailoverPhase {
  name: FailoverPhaseName
  from_s: number
  to_s: number
  requests: number
  answered: number
  failed: number
  redirected: number
  by_server: Record<string, number>
  avg_latency_ms: number | null
  throughput_rps: number | null
}

export interface FailoverSummary {
  when: string
  config: Required<FailoverConfig>
  lb_mode: LbMode
  mutex_mode: MutexMode
  server: number | null
  roles: string[]
  crash_at_s: number | null
  restart_at_s: number | null
  rejoined_at_s: number | null
  detect_s: number | null
  recovered_after_s: number | null
  new_coordinator: number | null
  new_primary: number | null
  duration_s: number
  requests: number
  answered: number
  failed: number
  redirected: number
  bookings: number
  redirects: Record<string, number>
  max_gap_s: number
  phases: FailoverPhase[]
  timeline: Record<string, number>[]
  new_double_bookings: number | null
}

export type FailoverMessage =
  | { type: "failover"; status: "running"; config: Required<FailoverConfig>; target: number; roles: string[] }
  | {
      type: "failover"
      status: "phase"
      kind: "crash" | "restart" | "rejoined"
      phase: FailoverPhaseName
      t: number
      wall: number
      server: number
      message: string
    }
  | {
      type: "failover"
      status: "progress"
      t: number
      phase: FailoverPhaseName
      sent: number
      answered: number
      failed: number
      redirected: number
    }
  | { type: "failover"; status: "done"; summary: FailoverSummary }
  | { type: "failover"; status: "error"; error: string }

export interface Results {
  rushes: RushSummary[]
  measurements: Measurement[]
  failovers?: FailoverSummary[]
}

export interface SeatUpdate {
  show_id: string
  seat_id: string
  state: SeatState | "reset"
  customer_id: string | null
  hold_id: string | null
  ts?: number
  server?: number
}

/** One change of one server's Lamport clock (local tick, message send or message receive). */
export interface LamportEntry {
  seq: number
  server: number
  op: "local" | "send" | "receive"
  before: number
  after: number
  /** Timestamp carried by the received message (receive rows only). */
  received: number | null
  note: string | null
  wall: number
  peer?: number
  kind?: string
  seat?: string
  event?: string
}

export type WsMessage =
  | ({ type: "hello"; settings: Settings; events: LogEvent[]; load: LoadSample[]; results: Results } & ClusterView)
  | { type: "seats"; updates: SeatUpdate[] }
  | ({ type: "servers" } & ClusterView)
  | { type: "events"; events: LogEvent[] }
  | { type: "election"; events: LogEvent[] }
  | { type: "load"; sample: LoadSample }
  | { type: "retry"; request_id: string | null; failed_server: number; message: string; will_retry: boolean }
  | { type: "rush"; status: "running" | "done" | "error"; summary?: RushSummary; error?: string }
  | ({ type: "measurement" } & Measurement)
  | { type: "settings"; settings: Settings }
  | FailoverMessage
