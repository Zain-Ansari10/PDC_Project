import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import type { LoadSample } from "@/api/types"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { clockTime, LB_LABEL, serverColor } from "@/lib/format"

interface Props {
  samples: LoadSample[]
  serverIds: number[]
  lbMode?: string
}

/** Requests completed per second by each server (last 90 s). */
export function LoadChart({ samples, serverIds, lbMode }: Props) {
  const data = samples.slice(-90).map((s) => {
    const row: Record<string, number | string> = { time: clockTime(s.t), queued: s.queued }
    for (const id of serverIds) row[`S${id}`] = s.servers[String(id)]?.completed ?? 0
    return row
  })
  const totals = serverIds.map((id) => samples.reduce((sum, s) => sum + (s.servers[String(id)]?.completed ?? 0), 0))

  return (
    <Card className="h-full">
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
