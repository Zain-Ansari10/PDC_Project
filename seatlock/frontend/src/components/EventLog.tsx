import { useEffect, useMemo, useRef, useState } from "react"
import { PauseIcon, PlayIcon, SearchIcon } from "lucide-react"

import type { LogEvent } from "@/api/types"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { serverColor } from "@/lib/format"
import { cn } from "@/lib/utils"

const CATEGORY: { match: RegExp; cls: string }[] = [
  { match: /^(BOOKED|HELD|PAID)$/, cls: "text-emerald-700" },
  { match: /^(REJECTED|DEADLOCK_SUSPECTED|CRASH|CRASH_DETECTED|BACKUP_UNREACHABLE|DROP_REPLY|SYNC_FAILED)$/, cls: "text-rose-600" },
  { match: /^(ELECTION|COORDINATOR|PROMOTE|ROLES)/, cls: "text-violet-700" },
  { match: /^MUTEX_/, cls: "text-blue-700" },
  { match: /^(DUPLICATE|EXPIRED|CANCELLED)$/, cls: "text-amber-700" },
]
const classFor = (event: string) => CATEGORY.find((c) => c.match.test(event))?.cls ?? "text-muted-foreground"

interface Props {
  events: LogEvent[]
}

/** Live feed ordered by Lamport timestamp (server ID breaks ties). */
export function EventLog({ events }: Props) {
  const [query, setQuery] = useState("")
  const [showMutex, setShowMutex] = useState(true)
  const [frozen, setFrozen] = useState<LogEvent[] | null>(null)

  const source = frozen ?? events
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return source
      .filter((e) => showMutex || !e.event.startsWith("MUTEX_"))
      .filter((e) => !q || `${e.event} ${e.msg} ${e.seat ?? ""} s${e.server}`.toLowerCase().includes(q))
      .slice()
      .sort((a, b) => a.ts - b.ts || a.server - b.server)
      .slice(-400)
  }, [source, query, showMutex])

  // Follow the newest events, unless the user has scrolled up to read older ones.
  const box = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    if (box.current && stick.current) box.current.scrollTop = box.current.scrollHeight
  }, [rows])

  return (
    <Card className="h-full">
      <CardHeader>
        <CardTitle>Event log</CardTitle>
        <CardDescription>Ordered by Lamport timestamp: who got each contested seat and why.</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm" onClick={() => setFrozen(frozen ? null : events)}>
            {frozen ? <PlayIcon /> : <PauseIcon />}
            {frozen ? "Resume" : "Pause"}
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-48 flex-1">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by seat (A-5), server (s2) or event…"
              className="pl-8"
            />
          </div>
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            <Switch size="sm" checked={showMutex} onCheckedChange={setShowMutex} />
            Mutex messages
          </label>
        </div>
        <div
          ref={box}
          onScroll={(e) => {
            const el = e.currentTarget
            stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
          }}
          className="h-80 overflow-auto rounded-md border"
        >
          <ol className="p-2 font-mono text-xs leading-relaxed">
            {rows.length === 0 && <li className="text-muted-foreground">No events yet.</li>}
            {rows.map((e, i) => (
              <li key={`${e.server}-${e.ts}-${i}`} className="flex gap-2 whitespace-nowrap">
                <span className="w-16 shrink-0 text-right text-muted-foreground tabular-nums">[ts {e.ts}]</span>
                <span className="w-6 shrink-0 font-semibold" style={{ color: serverColor(e.server) }}>
                  S{e.server}
                </span>
                <span className={cn("w-36 shrink-0 truncate", classFor(e.event))}>{e.event}</span>
                <span className="text-foreground">{e.msg}</span>
              </li>
            ))}
          </ol>
        </div>
        <p className="text-xs text-muted-foreground">
          Showing {rows.length} of {source.length} recent events{frozen ? " (paused)" : ""}.
        </p>
      </CardContent>
    </Card>
  )
}
