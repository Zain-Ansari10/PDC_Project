import { useState } from "react"
import { toast } from "sonner"
import { Loader2Icon, PlayIcon } from "lucide-react"

import { admin, errorMessage } from "@/api/client"
import type { FailoverConfig, FailoverPhaseName, FailoverSummary, FailoverTarget, ServerCard } from "@/api/types"
import { Segmented } from "@/components/Segmented"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"
import { LB_LABEL, MUTEX_LABEL, serverColor } from "@/lib/format"
import { cn } from "@/lib/utils"

const DURATION = 40
const CRASH_AT = 10
const RESTART_AT = 25

/** What the dashboard knows about the simulation that is running (or just finished). */
export interface FailoverLive {
  running: boolean
  config: Required<FailoverConfig>
  target: number
  roles: string[]
  t: number
  phase: FailoverPhaseName
  sent: number
  answered: number
  failed: number
  redirected: number
  log: { t: number; message: string }[]
  marks: { kind: "crash" | "restart" | "rejoined"; wall: number; t: number; server: number }[]
  error?: string
}

function phaseLabel(name: FailoverPhaseName, server: number | null) {
  return name === "before" ? "Before crash" : name === "outage" ? `S${server ?? "?"} down` : "After restart"
}

function secs(v: number | null | undefined, digits = 1) {
  return v == null ? "—" : `${v.toFixed(digits)} s`
}

function Timeline({ duration, crashAt, restartAt, t, server }: {
  duration: number
  crashAt: number
  restartAt: number | null
  t: number | null
  server: string
}) {
  const pct = (s: number) => `${(100 * s) / duration}%`
  const end = restartAt ?? duration
  return (
    <div className="space-y-1">
      <div className="relative flex h-7 overflow-hidden rounded-md text-[11px] font-medium">
        <div className="flex items-center justify-center bg-blue-100 text-blue-800" style={{ width: pct(crashAt) }}>
          Normal
        </div>
        <div className="flex items-center justify-center bg-rose-100 text-rose-800" style={{ width: pct(end - crashAt) }}>
          {server} down
        </div>
        {restartAt != null && (
          <div className="flex flex-1 items-center justify-center bg-emerald-100 text-emerald-800">Restarted</div>
        )}
        {t != null && (
          <div
            className="absolute inset-y-0 w-0.5 bg-foreground transition-[left] duration-700 ease-linear"
            style={{ left: pct(Math.min(t, duration)) }}
          />
        )}
      </div>
      <div className="relative h-4 text-[11px] text-muted-foreground tabular-nums">
        <span className="absolute left-0">0 s</span>
        <span className="absolute -translate-x-1/2" style={{ left: pct(crashAt) }}>
          crash {crashAt} s
        </span>
        {restartAt != null && (
          <span className="absolute -translate-x-1/2" style={{ left: pct(restartAt) }}>
            restart {restartAt} s
          </span>
        )}
        <span className="absolute right-0">{duration} s</span>
      </div>
    </div>
  )
}

function Stat({ label, value, sub, tone }: { label: string; value: string | number; sub?: string; tone?: "bad" | "good" }) {
  return (
    <div className="rounded-lg border px-3 py-2">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p
        className={cn(
          "text-lg font-semibold tabular-nums",
          tone === "bad" && "text-rose-600",
          tone === "good" && "text-emerald-700",
        )}
      >
        {value}
      </p>
      {sub && <p className="truncate text-xs text-muted-foreground" title={sub}>{sub}</p>}
    </div>
  )
}

function Results({ s, serverIds }: { s: FailoverSummary; serverIds: number[] }) {
  const redirects = Object.entries(s.redirects)
    .map(([k, n]) => `${k} ×${n}`)
    .join(", ")
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        Last run {s.when.split(" ")[1]} · crashed <b className="text-foreground">S{s.server}</b> ({s.roles.join(", ")}) ·{" "}
        {LB_LABEL[s.lb_mode] ?? s.lb_mode} · {MUTEX_LABEL[s.mutex_mode] ?? s.mutex_mode} · {s.config.rate} customers/s
      </p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <Stat label="Crash detected after" value={secs(s.detect_s)} sub="missed heartbeats" />
        <Stat
          label="New roles agreed after"
          value={secs(s.recovered_after_s)}
          sub={`coordinator S${s.new_coordinator ?? "?"} · primary S${s.new_primary ?? "?"}`}
        />
        <Stat label="Requests redirected" value={s.redirected} sub={redirects || "none needed"} />
        <Stat
          label="Requests failed"
          value={`${s.failed} / ${s.requests}`}
          sub={`${((100 * s.answered) / Math.max(1, s.requests)).toFixed(1)}% answered`}
          tone={s.failed > 0 ? "bad" : "good"}
        />
        <Stat label="Longest gap with no answers" value={secs(s.max_gap_s, 2)} />
        <Stat
          label="Back in sync"
          value={s.rejoined_at_s != null && s.restart_at_s != null ? secs(s.rejoined_at_s - s.restart_at_s) : "—"}
          sub={s.restart_at_s == null ? "not restarted" : "after the restart"}
        />
      </div>
      <div className="overflow-x-auto rounded-lg border">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b text-left text-xs text-muted-foreground">
              <th className="px-3 py-2 font-medium">Phase</th>
              <th className="px-3 py-2 font-medium">Window</th>
              <th className="px-3 py-2 text-right font-medium">Answered</th>
              <th className="px-3 py-2 text-right font-medium">Redirected</th>
              <th className="px-3 py-2 text-right font-medium">Failed</th>
              {serverIds.map((id) => (
                <th key={id} className="px-3 py-2 text-right font-medium" style={{ color: serverColor(id) }}>
                  S{id}
                </th>
              ))}
              <th className="px-3 py-2 text-right font-medium">Avg latency</th>
            </tr>
          </thead>
          <tbody>
            {s.phases.map((p) => {
              const total = Math.max(1, p.answered)
              return (
                <tr key={p.name} className="border-b last:border-0">
                  <td className="px-3 py-2 font-medium whitespace-nowrap">{phaseLabel(p.name, s.server)}</td>
                  <td className="px-3 py-2 whitespace-nowrap text-muted-foreground tabular-nums">
                    {p.from_s}–{p.to_s} s
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {p.answered}/{p.requests}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{p.redirected}</td>
                  <td className={cn("px-3 py-2 text-right tabular-nums", p.failed > 0 && "font-semibold text-rose-600")}>
                    {p.failed}
                  </td>
                  {serverIds.map((id) => {
                    const n = p.by_server[String(id)] ?? 0
                    const crashed = p.name === "outage" && id === s.server
                    return (
                      <td key={id} className={cn("px-3 py-2 text-right tabular-nums", crashed && "bg-rose-50 text-rose-700")}>
                        {n} <span className="text-xs text-muted-foreground">{Math.round((100 * n) / total)}%</span>
                      </td>
                    )
                  })}
                  <td className="px-3 py-2 text-right tabular-nums">
                    {p.avg_latency_ms == null ? "—" : `${Math.round(p.avg_latency_ms)} ms`}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

interface Props {
  live: FailoverLive | null
  latest?: FailoverSummary
  servers: ServerCard[]
  busy: boolean
}

export function FailoverPanel({ live, latest, servers, busy }: Props) {
  const [target, setTarget] = useState<FailoverTarget>("coordinator")
  const [rate, setRate] = useState(8)
  const [restart, setRestart] = useState(true)
  const [starting, setStarting] = useState(false)

  const running = !!live?.running
  const down = servers.filter((s) => !s.alive).map((s) => `S${s.id}`)
  const serverIds = servers.map((s) => s.id)

  async function start() {
    setStarting(true)
    try {
      await admin.failover({
        target,
        rate,
        duration_s: DURATION,
        crash_at_s: CRASH_AT,
        restart_at_s: restart ? RESTART_AT : null,
      })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setStarting(false)
    }
  }

  const shown = running && live ? live.config : null
  const targetName = running && live ? `S${live.target}` : /^\d$/.test(target) ? `S${target}` : `The ${target}`

  return (
    <Card>
      <CardHeader>
        <CardTitle>Failover simulation</CardTitle>
        <CardDescription>
          Customers keep arriving while a server crashes on schedule. Watch the load move to the other servers, the
          dispatcher redirect requests the crashed server was handling, a new coordinator get elected, and the server
          rejoin after its restart.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-3">
            <div className="space-y-1.5">
              <span className="text-sm font-medium">Server to crash</span>
              <Segmented
                aria-label="Server to crash"
                value={target}
                disabled={running}
                options={[
                  { value: "coordinator", label: "Coordinator" },
                  { value: "primary", label: "Primary" },
                  { value: "backup", label: "Backup" },
                  ...serverIds.map((id) => ({ value: String(id) as FailoverTarget, label: `S${id}` })),
                ]}
                onChange={setTarget}
              />
            </div>
            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-sm font-medium">Traffic</span>
                <span className="text-xs text-muted-foreground">each customer views seats, then books one</span>
              </div>
              <Segmented
                aria-label="Traffic"
                value={rate}
                disabled={running}
                options={[
                  { value: 4, label: "Light · 4/s" },
                  { value: 8, label: "Medium · 8/s" },
                  { value: 16, label: "Heavy · 16/s" },
                ]}
                onChange={setRate}
              />
            </div>
            <label className="flex items-center justify-between gap-2 text-sm">
              <span className="font-medium">Restart the server at {RESTART_AT} s</span>
              <Switch checked={restart} disabled={running} onCheckedChange={setRestart} />
            </label>
          </div>

          <div className="flex flex-col justify-between gap-3">
            <Timeline
              duration={shown?.duration_s ?? DURATION}
              crashAt={shown?.crash_at_s ?? CRASH_AT}
              restartAt={shown ? shown.restart_at_s : restart ? RESTART_AT : null}
              t={running ? live!.t : null}
              server={targetName}
            />
            <Button disabled={running || starting || busy || down.length > 0} onClick={start}>
              {running || starting ? <Loader2Icon className="animate-spin" /> : <PlayIcon />}
              {running ? `Running… ${Math.round(live!.t)} s` : "Run failover simulation"}
            </Button>
            {!running && (down.length > 0 || busy) && (
              <p className="text-xs text-muted-foreground">
                {down.length > 0 ? `Restart ${down.join(", ")} first: the simulation needs every server up.` : "Wait for the rush to finish."}
              </p>
            )}
          </div>
        </div>

        {live && (running || live.error) && (
          <div className="space-y-3 rounded-lg border bg-muted/30 p-3">
            <div className="grid grid-cols-4 gap-2">
              <Stat label="Customers so far" value={live.sent} />
              <Stat label="Requests answered" value={live.answered} />
              <Stat label="Redirected" value={live.redirected} />
              <Stat label="Failed" value={live.failed} tone={live.failed > 0 ? "bad" : undefined} />
            </div>
            <ol className="space-y-1 text-sm">
              {live.log.map((l, i) => (
                <li key={i} className="flex gap-2">
                  <span className="w-12 shrink-0 text-right font-mono text-xs text-muted-foreground tabular-nums">
                    {l.t.toFixed(1)} s
                  </span>
                  <span>{l.message}</span>
                </li>
              ))}
              {live.error && <li className="text-rose-600">Simulation failed: {live.error}</li>}
            </ol>
          </div>
        )}

        {latest && !running && <Results s={latest} serverIds={serverIds} />}
      </CardContent>
    </Card>
  )
}
