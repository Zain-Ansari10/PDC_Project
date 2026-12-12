import type { LogEvent, ServerCard } from "@/api/types"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ScrollArea } from "@/components/ui/scroll-area"
import { serverColor } from "@/lib/format"

const SIZE = 240
const R = 82
const NODE = 24

interface Props {
  servers: ServerCard[]
  coordinator: number | null
  events: LogEvent[]
}

function pos(i: number, n: number) {
  const a = -Math.PI / 2 + (2 * Math.PI * i) / n
  return { x: SIZE / 2 + R * Math.cos(a), y: SIZE / 2 + R * Math.sin(a) }
}

/** Shorten a line so the arrow stops at the edge of the target circle. */
function trim(a: { x: number; y: number }, b: { x: number; y: number }, by: number) {
  const dx = b.x - a.x
  const dy = b.y - a.y
  const len = Math.hypot(dx, dy) || 1
  return {
    x1: a.x + (dx / len) * by,
    y1: a.y + (dy / len) * by,
    x2: b.x - (dx / len) * by,
    y2: b.y - (dy / len) * by,
  }
}

/** The ring of servers, with the hops of the most recent ELECTION message drawn on it. */
export function ElectionView({ servers, coordinator, events }: Props) {
  const ids = servers.map((s) => s.id).sort((a, b) => a - b)
  const index = new Map(ids.map((id, i) => [id, i]))
  const alive = new Map(servers.map((s) => [s.id, s.alive]))

  const latest = [...events].reverse().find((e) => e.event === "ELECTION_START")
  const hops = latest
    ? events
        .filter((e) => e.election_id === latest.election_id && (e.event === "ELECTION_START" || e.event === "ELECTION"))
        .filter((e) => typeof e.to === "number" && index.has(e.to as number))
    : []
  const done = latest && events.find((e) => e.election_id === latest.election_id && e.event === "ELECTION_DONE")

  return (
    <Card className="h-full">
      <CardHeader>
        <CardTitle>Ring election</CardTitle>
        <CardDescription>
          {done
            ? `Last election: ring ${JSON.stringify(done.ids)} → winner S${done.winner}`
            : latest
              ? "Election in progress…"
              : "No election yet. Crash the coordinator to start one."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <svg viewBox={`0 0 ${SIZE} ${SIZE}`} className="mx-auto h-60 w-60" role="img" aria-label="Ring of booking servers">
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#6a4ce2" />
            </marker>
            <marker id="ring-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#c4c4c4" />
            </marker>
          </defs>

          {/* successor links */}
          {ids.map((id, i) => {
            const t = trim(pos(i, ids.length), pos((i + 1) % ids.length, ids.length), NODE + 4)
            return <line key={`ring-${id}`} {...t} stroke="#d4d4d4" strokeWidth={1.5} strokeDasharray="4 4" markerEnd="url(#ring-arrow)" />
          })}

          {/* hops of the latest ELECTION message */}
          {hops.map((h, k) => {
            const a = pos(index.get(h.server)!, ids.length)
            const b = pos(index.get(h.to as number)!, ids.length)
            const t = trim(a, b, NODE + 4)
            const mx = (t.x1 + t.x2) / 2
            const my = (t.y1 + t.y2) / 2
            return (
              <g key={`hop-${k}`}>
                <line {...t} stroke="#6a4ce2" strokeWidth={2.5} markerEnd="url(#arrow)" />
                <circle cx={mx} cy={my} r={9} fill="#fff" stroke="#6a4ce2" strokeWidth={1.5} />
                <text x={mx} y={my + 3.5} textAnchor="middle" fontSize={10} fontWeight={600} fill="#6a4ce2">
                  {k + 1}
                </text>
              </g>
            )
          })}

          {ids.map((id, i) => {
            const p = pos(i, ids.length)
            const up = alive.get(id)
            const isCoord = up && coordinator === id
            return (
              <g key={id}>
                <circle
                  cx={p.x}
                  cy={p.y}
                  r={NODE}
                  fill={up ? serverColor(id) : "#f1f1f1"}
                  stroke={isCoord ? "#191919" : up ? "#fff" : "#bbb"}
                  strokeWidth={isCoord ? 3 : 2}
                  strokeDasharray={up ? undefined : "4 3"}
                />
                <text x={p.x} y={p.y + 5} textAnchor="middle" fontSize={14} fontWeight={600} fill={up ? "#fff" : "#999"}>
                  S{id}
                </text>
                {isCoord && (
                  <text x={p.x} y={p.y - NODE - 6} textAnchor="middle" fontSize={16}>
                    👑
                  </text>
                )}
                {!up && (
                  <text x={p.x} y={p.y + NODE + 14} textAnchor="middle" fontSize={10} fill="#999">
                    crashed
                  </text>
                )}
              </g>
            )
          })}
        </svg>

        <ScrollArea className="h-36 rounded-md border">
          <ul className="space-y-1 p-2 font-mono text-xs">
            {events.length === 0 && <li className="text-muted-foreground">Election messages will appear here.</li>}
            {[...events].reverse().map((e, i) => (
              <li key={`${e.server}-${e.ts}-${i}`} className="flex gap-2">
                <span className="text-muted-foreground">[ts {e.ts}]</span>
                <span className="text-foreground">{e.msg}</span>
              </li>
            ))}
          </ul>
        </ScrollArea>
      </CardContent>
    </Card>
  )
}
