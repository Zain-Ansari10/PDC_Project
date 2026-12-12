import type { ReactNode } from "react"

import type { Results, Show, Stats } from "@/api/types"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { LB_LABEL, MUTEX_LABEL } from "@/lib/format"
import { cn } from "@/lib/utils"

function Tile({ label, value, sub, alert }: { label: string; value: ReactNode; sub?: string; alert?: boolean }) {
  return (
    <div className={cn("rounded-lg border p-3", alert && "border-rose-300 bg-rose-50")}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn("mt-1 text-2xl font-semibold tabular-nums", alert && "text-rose-700")}>{value ?? "–"}</p>
      {sub && <p className="mt-0.5 text-xs text-muted-foreground">{sub}</p>}
    </div>
  )
}

export function ResultsPanel({ stats, results, shows }: { stats: Stats | null; results: Results; shows: Show[] }) {
  const movie = (id: string | undefined) => shows.find((x) => x.show_id === id)?.movie ?? id ?? "—"
  const doubles = stats?.double_booked_seats ?? null
  const c = stats?.messages.centralized
  const ra = stats?.messages.ricart_agrawala

  return (
    <Card>
      <CardHeader>
        <CardTitle>Results</CardTitle>
        <CardDescription>Live counters since the last reset, and every finished rush.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
          <Tile
            label="Double-booked seats"
            value={doubles}
            sub={`${stats?.extra_bookings ?? 0} extra bookings`}
            alert={(doubles ?? 0) > 0}
          />
          <Tile label="Bookings" value={stats?.seats.total_bookings} sub={`${stats?.seats.active_holds ?? 0} active holds`} />
          <Tile
            label="Msgs / booking (centralized)"
            value={c?.per_booking ?? "–"}
            sub={c ? `${c.messages} msgs, ${c.entries} bookings` : undefined}
          />
          <Tile
            label="Msgs / booking (Ricart–Agrawala)"
            value={ra?.per_booking ?? "–"}
            sub={ra ? `${ra.messages} msgs, ${ra.entries} bookings` : undefined}
          />
          <Tile label="Retries recognised" value={stats?.duplicates_recognised} sub={`${stats?.duplicate_charges ?? 0} double charges`} />
          <Tile label="Dispatcher retries" value={stats?.dispatcher_retries} sub="requests moved to another server" />
          <Tile label="Lock timeouts" value={stats?.lock_timeouts} sub="possible deadlocks" alert={(stats?.lock_timeouts ?? 0) > 0} />
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-medium">Rush history</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Time</TableHead>
                <TableHead>Movie</TableHead>
                <TableHead>Mutex</TableHead>
                <TableHead>Load balancing</TableHead>
                <TableHead className="text-right">Users</TableHead>
                <TableHead className="text-right">Succeeded</TableHead>
                <TableHead className="text-right">New double bookings</TableHead>
                <TableHead className="text-right">Duration</TableHead>
                <TableHead>Served by</TableHead>
                <TableHead>Errors</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {results.rushes.length === 0 && (
                <TableRow>
                  <TableCell colSpan={10} className="text-center text-muted-foreground">
                    Start a rush from the controls to see results here.
                  </TableCell>
                </TableRow>
              )}
              {[...results.rushes].reverse().map((r, i) => (
                <TableRow key={`${r.when}-${i}`}>
                  <TableCell className="text-muted-foreground">{r.when.split(" ")[1]}</TableCell>
                  <TableCell className="whitespace-nowrap">{movie(r.config.show_id)}</TableCell>
                  <TableCell>
                    {MUTEX_LABEL[r.mutex_mode] ?? r.mutex_mode}
                    {!r.ordered_locking && <span className="text-xs text-muted-foreground"> (unordered)</span>}
                  </TableCell>
                  <TableCell>{LB_LABEL[r.lb_mode] ?? r.lb_mode}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.users}</TableCell>
                  <TableCell className="text-right tabular-nums">{r.succeeded}</TableCell>
                  <TableCell className="text-right">
                    <Badge variant={(r.new_double_bookings ?? 0) > 0 ? "destructive" : "outline"}>{r.new_double_bookings ?? 0}</Badge>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{r.duration_s} s</TableCell>
                  <TableCell className="font-mono text-xs">
                    {Object.entries(r.served_by)
                      .map(([s, n]) => `S${s}:${n}`)
                      .join(" ")}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {Object.entries(r.errors)
                      .map(([e, n]) => `${e} ×${n}`)
                      .join(", ") || "–"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>

        <div className="space-y-2">
          <h3 className="text-sm font-medium">Crash recovery measurements</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Crashed</TableHead>
                <TableHead>Role</TableHead>
                <TableHead className="text-right">Detected after</TableHead>
                <TableHead className="text-right">New roles agreed after</TableHead>
                <TableHead>New coordinator</TableHead>
                <TableHead>New primary</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {results.measurements.length === 0 && (
                <TableRow>
                  <TableCell colSpan={6} className="text-center text-muted-foreground">
                    Crash a server to measure detection and election time.
                  </TableCell>
                </TableRow>
              )}
              {[...results.measurements].reverse().map((m, i) => (
                <TableRow key={`${m.t_crash}-${i}`}>
                  <TableCell>S{m.server}</TableCell>
                  <TableCell>
                    {[m.was_coordinator && "coordinator", m.was_primary && "primary"].filter(Boolean).join(" + ") || "worker"}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{m.detect_s != null ? `${m.detect_s} s` : "–"}</TableCell>
                  <TableCell className="text-right tabular-nums">{m.recovered_after_s} s</TableCell>
                  <TableCell>{m.new_coordinator ? `S${m.new_coordinator}` : "–"}</TableCell>
                  <TableCell>{m.new_primary ? `S${m.new_primary}` : "–"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>
  )
}
