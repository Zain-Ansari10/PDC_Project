import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import type { LoadSample } from "@/api/types"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { clockTime, LB_LABEL, serverColor } from "@/lib/format"

interface Props {
  samples: LoadSample[]
  serverIds: number[]
  lbMode?: string
  /** Vertical markers (e.g. "S2 crashed") at a unix time; shown while that time is on the chart. */
  markers?: { wall: number; label: string; color: string; side?: "left" | "right" }[]
}

/** Requests completed per second by each server (last 90 s). */
export function LoadChart({ samples, serverIds, lbMode, markers = [] }: Props) {
  const visible = samples.slice(-90)
  const data = visible.map((s) => {
    const row: Record<string, number | string> = { time: clockTime(s.t), queued: s.queued }
    for (const id of serverIds) row[`S${id}`] = s.servers[String(id)]?.completed ?? 0
    return row
  })
  // The x axis is categorical (one tick per sample), so pin each marker to the nearest sample.
  const pinned = markers.flatMap((m) => {
    let best: LoadSample | undefined
    for (const s of visible) if (!best || Math.abs(s.t - m.wall) < Math.abs(best.t - m.wall)) best = s
    return best && Math.abs(best.t - m.wall) <= 1.5 ? [{ ...m, x: clockTime(best.t) }] : []
  })
  const totals = serverIds.map((id) => samples.reduce((sum, s) => sum + (s.servers[String(id)]?.completed ?? 0), 0))

  return (
    <Card>
      <CardHeader>
        <CardTitle>Load per server</CardTitle>
        <CardDescription>
          Requests completed per second · {lbMode ? LB_LABEL[lbMode] : "…"} ·{" "}
          {serverIds.map((id, i) => `S${id}: ${totals[i]}`).join(" · ")}
        </CardDescription>
      </CardHeader>
      <CardContent className="h-72">
        {data.length === 0 ? (
          <p className="flex h-full items-center justify-center text-sm text-muted-foreground">Waiting for traffic…</p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: -12 }}>
              <CartesianGrid stroke="#e6e6e6" strokeDasharray="0" vertical={false} />
              <XAxis dataKey="time" tick={{ fontSize: 11, fill: "#666" }} tickLine={false} axisLine={{ stroke: "#e6e6e6" }} minTickGap={40} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "#666" }} tickLine={false} axisLine={false} width={44} />
              <Tooltip
                cursor={{ stroke: "#999", strokeWidth: 1 }}
                contentStyle={{ borderRadius: 8, border: "1px solid #e6e6e6", fontSize: 12 }}
                formatter={(v, name) => [`${v} req/s`, name]}
              />
              <Legend iconType="plainline" wrapperStyle={{ fontSize: 12 }} />
              {pinned.map((m) => (
                <ReferenceLine
                  key={`${m.label}-${m.wall}`}
                  x={m.x}
                  stroke={m.color}
                  strokeDasharray="4 3"
                  label={{ value: m.label, position: m.side === "left" ? "insideTopRight" : "insideTopLeft", fontSize: 11, fill: m.color }}
                />
              ))}
              {serverIds.map((id) => (
                <Line
                  key={id}
                  type="monotone"
                  dataKey={`S${id}`}
                  stroke={serverColor(id)}
                  strokeWidth={2}
                  dot={false}
                  activeDot={{ r: 4, strokeWidth: 2, stroke: "#fff" }}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
      </CardContent>
    </Card>
  )
}
