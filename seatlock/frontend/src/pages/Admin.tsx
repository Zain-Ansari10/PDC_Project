import { useEffect, useReducer, useState } from "react"
import { toast } from "sonner"

import { admin, api } from "@/api/client"
import type { ClusterView, LoadSample, LogEvent, Results, Settings, Show, Stats, WsMessage } from "@/api/types"
import { useLiveFeed } from "@/api/useLiveFeed"
import { ConnectionBadge } from "@/components/ConnectionBadge"
import { ControlPanel } from "@/components/ControlPanel"
import { ElectionView } from "@/components/ElectionView"
import { FailoverPanel, type FailoverLive } from "@/components/FailoverPanel"
import { EventLog } from "@/components/EventLog"
import { LamportTable } from "@/components/LamportTable"
import { LoadChart } from "@/components/LoadChart"
import { ResultsPanel } from "@/components/ResultsPanel"
import { ServerCard } from "@/components/ServerCard"
import { Badge } from "@/components/ui/badge"
import { MUTEX_LABEL } from "@/lib/format"

const MAX_EVENTS = 1500
const MAX_ELECTION = 60
const MAX_LOAD = 180

interface State {
  view: ClusterView
  settings: Settings | null
  events: LogEvent[]
  election: LogEvent[]
  load: LoadSample[]
  results: Results
  rushRunning: boolean
  failover: FailoverLive | null
  stats: Stats | null
}

type Action = { type: "ws"; msg: WsMessage } | { type: "stats"; stats: Stats }

const initial: State = {
  view: { servers: [], coordinator: null, primary: null, backup: null },
  settings: null,
  events: [],
  election: [],
  load: [],
  results: { rushes: [], measurements: [], failovers: [] },
  rushRunning: false,
  failover: null,
  stats: null,
}

const ELECTION_EVENTS = new Set(["ELECTION_START", "ELECTION", "ELECTION_SKIP", "ELECTION_DONE", "COORDINATOR", "CRASH_DETECTED", "PROMOTE"])

function reducer(state: State, action: Action): State {
  if (action.type === "stats") return { ...state, stats: action.stats }
  const msg = action.msg
  switch (msg.type) {
    case "hello":
      return {
        ...state,
        view: { servers: msg.servers, coordinator: msg.coordinator, primary: msg.primary, backup: msg.backup },
        settings: msg.settings,
        events: msg.events,
        election: msg.events.filter((e) => ELECTION_EVENTS.has(e.event)).slice(-MAX_ELECTION),
        load: msg.load,
        results: msg.results,
      }
    case "servers":
      return { ...state, view: { servers: msg.servers, coordinator: msg.coordinator, primary: msg.primary, backup: msg.backup } }
    case "settings":
      return { ...state, settings: msg.settings }
    case "events":
      return { ...state, events: [...state.events, ...msg.events].slice(-MAX_EVENTS) }
    case "election":
      return { ...state, election: [...state.election, ...msg.events].slice(-MAX_ELECTION) }
    case "load":
      return { ...state, load: [...state.load, msg.sample].slice(-MAX_LOAD) }
    case "rush":
      if (msg.status === "running") return { ...state, rushRunning: true }
      if (msg.status === "done" && msg.summary)
        return { ...state, rushRunning: false, results: { ...state.results, rushes: [...state.results.rushes, msg.summary] } }
      return { ...state, rushRunning: false }
    case "measurement": {
      const { type: _type, ...m } = msg
      void _type
      return { ...state, results: { ...state.results, measurements: [...state.results.measurements, m] } }
    }
    case "failover":
      return { ...state, ...failoverReducer(state, msg) }
    default:
      return state
  }
}

function failoverReducer(state: State, msg: Extract<WsMessage, { type: "failover" }>): Partial<State> {
  const f = state.failover
  switch (msg.status) {
    case "running": {
      const { crash_at_s, restart_at_s } = msg.config
      return {
        failover: {
          running: true,
          config: msg.config,
          target: msg.target,
          roles: msg.roles,
          t: 0,
          phase: "before",
          sent: 0,
          answered: 0,
          failed: 0,
          redirected: 0,
          marks: [],
          log: [
            {
              t: 0,
              message:
                `Traffic started at ${msg.config.rate} customers/s. S${msg.target} (${msg.roles.join(", ")}) crashes at ${crash_at_s} s` +
                (restart_at_s != null ? ` and restarts at ${restart_at_s} s.` : "."),
            },
          ],
        },
      }
    }
    case "phase":
      if (!f) return {}
      return {
        failover: {
          ...f,
          phase: msg.phase,
          target: msg.kind === "crash" ? msg.server : f.target,
          log: [...f.log, { t: msg.t, message: msg.message }],
          marks: [...f.marks, { kind: msg.kind, wall: msg.wall, t: msg.t, server: msg.server }],
        },
      }
    case "progress":
      if (!f) return {}
      return { failover: { ...f, t: msg.t, phase: msg.phase, sent: msg.sent, answered: msg.answered, failed: msg.failed, redirected: msg.redirected } }
    case "done":
      return {
        failover: f ? { ...f, running: false } : null,
        results: { ...state.results, failovers: [...(state.results.failovers ?? []), msg.summary] },
      }
    case "error":
      return { failover: f ? { ...f, running: false, error: msg.error } : null }
  }
}

export default function Admin() {
  const [state, dispatch] = useReducer(reducer, initial)

  const status = useLiveFeed([], (msg) => {
    dispatch({ type: "ws", msg })
    if (msg.type === "rush" && msg.status === "done" && msg.summary) {
      const s = msg.summary
      toast.success(`Rush finished: ${s.succeeded}/${s.users} booked`, {
        description: `${MUTEX_LABEL[s.mutex_mode]} · ${s.new_double_bookings ?? 0} new double bookings · ${s.duration_s} s`,
      })
    } else if (msg.type === "rush" && msg.status === "error") {
      toast.error(`Rush failed: ${msg.error}`)
    } else if (msg.type === "failover" && msg.status === "done") {
      const s = msg.summary
      toast.success("Failover simulation finished", {
        description: `${s.answered}/${s.requests} requests answered · ${s.redirected} redirected · ${s.failed} failed`,
      })
    } else if (msg.type === "failover" && msg.status === "error") {
      toast.error(`Failover simulation failed: ${msg.error}`)
    } else if (msg.type === "measurement") {
      toast.info(`S${msg.server} crash handled in ${msg.recovered_after_s} s`, {
        description: `Detected after ${msg.detect_s ?? "?"} s · coordinator S${msg.new_coordinator} · primary S${msg.new_primary}`,
      })
    }
  })

  // The movie list never changes while the cluster runs: fetch it once the dispatcher is reachable.
  const [shows, setShows] = useState<Show[]>([])
  const haveShows = shows.length > 0
  useEffect(() => {
    if (status === "open" && !haveShows) api.shows().then(setShows).catch(() => undefined)
  }, [status, haveShows])

  // Counters that live in the servers (double bookings, messages per booking) are polled.
  useEffect(() => {
    let alive = true
    const tick = () =>
      admin
        .stats()
        .then((stats) => alive && dispatch({ type: "stats", stats }))
        .catch(() => undefined)
    tick()
    const id = setInterval(tick, 2000)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [])

  const { view, settings } = state
  const serverIds = view.servers.map((s) => s.id)
  const failoverRunning = !!state.failover?.running
  const markers = (state.failover?.marks ?? []).map((m) => ({
    wall: m.wall,
    label: m.kind === "crash" ? `S${m.server} crash` : m.kind === "restart" ? "restart" : "in sync",
    color: m.kind === "crash" ? "#e11d48" : "#059669",
    side: m.kind === "restart" ? ("left" as const) : ("right" as const),
  }))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Admin dashboard</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <span>Coordinator {view.coordinator ? `S${view.coordinator}` : "—"}</span>·
            <span>Primary {view.primary ? `S${view.primary}` : "—"}</span>·
            <span>Backup {view.backup ? `S${view.backup}` : "—"}</span>
            {settings && <Badge variant="outline">{MUTEX_LABEL[settings.mutex_mode]}</Badge>}
          </div>
        </div>
        <ConnectionBadge status={status} />
      </div>

      {view.servers.length === 0 && (
        <p className="text-sm text-muted-foreground">
          Waiting for the dispatcher… start the backend with <code className="font-mono">python run_cluster.py</code>.
        </p>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {view.servers.map((s) => (
          <ServerCard key={s.id} server={s} />
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <ControlPanel settings={settings} rushRunning={state.rushRunning} blocked={failoverRunning} shows={shows} />
        <div className="space-y-4 xl:col-span-2">
          <LoadChart samples={state.load} serverIds={serverIds} lbMode={settings?.lb_mode} markers={markers} />
          <FailoverPanel
            live={state.failover}
            latest={state.results.failovers?.at(-1)}
            servers={view.servers}
            busy={state.rushRunning}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <ElectionView servers={view.servers} coordinator={view.coordinator} events={state.election} />
        <div className="xl:col-span-2">
          <EventLog events={state.events} />
        </div>
      </div>

      <LamportTable serverIds={serverIds} />

      <ResultsPanel stats={state.stats} results={state.results} shows={shows} />
    </div>
  )
}
