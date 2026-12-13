import { useEffect, useMemo, useRef, useState } from "react"
import { PauseIcon, PlayIcon, SearchIcon } from "lucide-react"

import { admin, errorMessage } from "@/api/client"
import type { LamportEntry } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { serverColor } from "@/lib/format"
import { cn } from "@/lib/utils"

const LIMIT = 300
const key = (e: LamportEntry) => `${e.server}-${e.seq}`

function wallTime(unixSeconds: number): string {
  const d = new Date(unixSeconds * 1000)
  return `${d.toLocaleTimeString(undefined, { hour12: false })}.${String(d.getMilliseconds()).padStart(3, "0")}`
}

/** The message on the other end of a send/receive row, so both can be highlighted together. */
function partnerOf(e: LamportEntry, entries: LamportEntry[]): LamportEntry | undefined {
  if (e.op === "receive" && e.peer != null && e.received != null) {
    return entries.findLast((x) => x.server === e.peer && x.after === e.received)
  }
  if (e.op === "send" && e.peer != null) {
    return entries.find((x) => x.op === "receive" && x.server === e.peer && x.received === e.after)
  }
  return undefined
}

function OpBadge({ e }: { e: LamportEntry }) {
  const styles = {
    local: "bg-muted text-muted-foreground",
    send: "bg-blue-100 text-blue-800",
    receive: "bg-emerald-100 text-emerald-800",
  }
  const label = e.op === "send" ? `Send${e.peer ? ` → S${e.peer}` : ""}` : e.op === "receive" ? `Receive ← S${e.peer}` : "Local"
  return <span className={cn("rounded px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap", styles[e.op])}>{label}</span>
}

function Rule({ e }: { e: LamportEntry }) {
  if (e.op !== "receive" || e.received == null) {
    return (
      <span>
        C = {e.before} + 1 = <b>{e.after}</b>
      </span>
    )
  }
  const msgWins = e.received >= e.before
  return (
    <span>
      C = max(<span className={cn(!msgWins && "font-semibold underline")}>{e.before}</span>,{" "}
      <span className={cn(msgWins && "font-semibold underline")}>{e.received}</span>) + 1 = <b>{e.after}</b>
    </span>
  )
}

interface Props {
  serverIds: number[]
}

/**
 * Every Lamport clock change on every server, in (timestamp, server ID) order.
 * Columns S1..Sn show each server's clock after the row, so the rules can be followed step by step.
 */
export function LamportTable({ serverIds }: Props) {
  const [entries, setEntries] = useState<LamportEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  const [live, setLive] = useState(true)
  const [query, setQuery] = useState("")
  const [q, setQ] = useState("")
  const [focus, setFocus] = useState<string | null>(null)

  useEffect(() => {
    const id = setTimeout(() => setQ(query.trim()), 400)
    return () => clearTimeout(id)
  }, [query])

  useEffect(() => {
    if (!live) return
    let alive = true
    const load = () =>
      admin
        .lamport(LIMIT, q || undefined)
        .then((r) => {
          if (!alive) return
          setEntries(r.entries)
          setError(null)
        })
        .catch((e) => alive && setError(errorMessage(e)))
    load()
    const id = setInterval(load, 2000)
    return () => {
      alive = false
      clearInterval(id)
    }
  }, [live, q])

  const ids = serverIds.length ? serverIds : [...new Set(entries.map((e) => e.server))].sort()

  // Each server's clock after every row. Before its first row in the window, a server's clock is
  // that row's "before" value.
  const rows = useMemo(() => {
    const clocks: Record<number, number> = {}
    for (const e of entries) if (!(e.server in clocks)) clocks[e.server] = e.before
    return entries.map((e) => {
      clocks[e.server] = e.after
      return { e, clocks: { ...clocks } }
    })
  }, [entries])

  const focused = useMemo(() => {
    const e = entries.find((x) => key(x) === focus)
    if (!e) return new Set<string>()
    const p = partnerOf(e, entries)
    return new Set([key(e), ...(p ? [key(p)] : [])])
  }, [entries, focus])

  const box = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    if (box.current && stick.current) box.current.scrollTop = box.current.scrollHeight
  }, [rows])

  return (
    <Card>
      <CardHeader>
        <CardTitle>Lamport clock table</CardTitle>
        <CardDescription>
          Every clock change on every server, ordered by Lamport timestamp (server ID breaks ties). Click a send or
          receive to highlight the other end of that message.
        </CardDescription>
        <CardAction>
          <Button variant="outline" size="sm" onClick={() => setLive(!live)}>
            {live ? <PauseIcon /> : <PlayIcon />}
            {live ? "Pause" : "Resume"}
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div className="relative min-w-56 flex-1">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by seat (A-5) or message (REQUEST, ELECTION…)"
              className="pl-8"
              aria-label="Filter clock changes"
            />
          </div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-muted-foreground">
            <span>Local event or send: C = C + 1</span>
            <span>Receive: C = max(C, message ts) + 1</span>
          </div>
        </div>

        <div
          ref={box}
          onScroll={(e) => {
            const el = e.currentTarget
            stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
          }}
          className="max-h-[28rem] overflow-auto rounded-lg border"
        >
          <table className="w-full text-sm">
            <thead className="sticky top-0 z-10 bg-card shadow-[0_1px_0_var(--border)]">
              <tr className="text-left text-xs text-muted-foreground">
                <th className="px-3 py-2 font-medium">Wall time</th>
                <th className="px-3 py-2 font-medium">Server</th>
                <th className="px-3 py-2 font-medium">Event</th>
                <th className="px-3 py-2 font-medium">Rule applied</th>
                {ids.map((id) => (
                  <th key={id} className="px-3 py-2 text-right font-medium" style={{ color: serverColor(id) }}>
                    S{id}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={4 + ids.length} className="px-3 py-8 text-center text-muted-foreground">
                    {error ?? (q ? `No clock changes match “${q}”.` : "No clock changes yet. Book a seat or run a rush.")}
                  </td>
                </tr>
              )}
              {rows.map(({ e, clocks }) => {
                const k = key(e)
                const clickable = e.op !== "local"
                return (
                  <tr
                    key={k}
                    onClick={clickable ? () => setFocus(focus === k ? null : k) : undefined}
                    className={cn(
                      "border-t border-border/60",
                      clickable && "cursor-pointer hover:bg-muted/50",
                      focused.has(k) && "bg-amber-50 hover:bg-amber-50",
                    )}
                  >
                    <td className="px-3 py-1.5 font-mono text-xs whitespace-nowrap text-muted-foreground tabular-nums">
                      {wallTime(e.wall)}
                    </td>
                    <td className="px-3 py-1.5 font-semibold" style={{ color: serverColor(e.server) }}>
                      S{e.server}
                    </td>
                    <td className="max-w-[28rem] px-3 py-1.5">
                      <div className="flex items-center gap-2">
                        <OpBadge e={e} />
                        <span className="truncate" title={e.note ?? undefined}>
                          {e.note ?? <span className="text-muted-foreground">internal tick</span>}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-1.5 font-mono text-xs whitespace-nowrap">
                      <Rule e={e} />
                    </td>
                    {ids.map((id) => {
                      const active = id === e.server
                      return (
                        <td
                          key={id}
                          className={cn(
                            "px-3 py-1.5 text-right font-mono text-xs tabular-nums",
                            active ? "font-semibold" : "text-muted-foreground/70",
                          )}
                          style={active ? { color: serverColor(id), backgroundColor: `${serverColor(id)}14` } : undefined}
                        >
                          {clocks[id] ?? "—"}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-muted-foreground">
          {live ? "Live, refreshes every 2 s" : "Paused"} · last {rows.length} changes
          {error && rows.length > 0 && <span className="text-rose-600"> · {error}</span>}
        </p>
      </CardContent>
    </Card>
  )
}
