import { useState, type ReactNode } from "react"
import { toast } from "sonner"
import { CopyIcon, CrownIcon, DatabaseIcon, PowerIcon, RotateCwIcon, ServerIcon, ZapIcon } from "lucide-react"

import { admin, errorMessage } from "@/api/client"
import type { ServerCard as ServerInfo } from "@/api/types"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"
import { serverColor } from "@/lib/format"
import { cn } from "@/lib/utils"

const OVERLOAD_MS = 300

const ROLE: Record<string, { label: string; icon: typeof CrownIcon; cls: string }> = {
  coordinator: { label: "Coordinator", icon: CrownIcon, cls: "bg-violet-100 text-violet-800" },
  primary: { label: "Primary", icon: DatabaseIcon, cls: "bg-blue-100 text-blue-800" },
  backup: { label: "Backup", icon: CopyIcon, cls: "bg-sky-100 text-sky-800" },
  worker: { label: "Worker", icon: ServerIcon, cls: "bg-muted text-muted-foreground" },
}

function Metric({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="font-mono text-sm font-medium tabular-nums">{value ?? "–"}</p>
    </div>
  )
}

export function ServerCard({ server }: { server: ServerInfo }) {
  const [busy, setBusy] = useState(false)
  const alive = server.alive

  async function act(fn: () => Promise<unknown>, ok: string) {
    setBusy(true)
    try {
      await fn()
      toast.success(ok)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className={cn(!alive && "bg-muted/40 ring-rose-300")}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <span className="size-3 rounded-full" style={{ backgroundColor: serverColor(server.id) }} />
          Server S{server.id}
          <Badge variant={alive ? "outline" : "destructive"} className="ml-auto">
            <span className={cn("size-1.5 rounded-full", alive ? "bg-emerald-500" : "bg-rose-500")} />
            {alive ? "Alive" : "Crashed"}
          </Badge>
        </CardTitle>
        <div className="flex min-h-5 flex-wrap gap-1.5">
          {alive &&
            server.roles.map((r) => {
              const role = ROLE[r] ?? ROLE.worker
              const Icon = role.icon
              return (
                <Badge key={r} className={role.cls}>
                  <Icon /> {role.label}
                </Badge>
              )
            })}
          {alive && server.election_in_progress && <Badge variant="secondary">electing…</Badge>}
          {alive && server.drop_replies && <Badge variant="destructive">dropping replies</Badge>}
          {alive && server.slow_ms > 0 && <Badge variant="secondary">+{server.slow_ms} ms overload</Badge>}
        </div>
      </CardHeader>

      <CardContent className="grid grid-cols-3 gap-3">
        <Metric label="Lamport clock" value={alive ? server.clock : null} />
        <Metric label="In flight" value={server.inflight} />
        <Metric label="Served" value={server.completed} />
        <Metric label="Avg latency" value={server.avg_latency_ms != null ? `${server.avg_latency_ms} ms` : null} />
        <Metric label="Replica seq" value={alive ? server.last_seq : null} />
        <Metric label="Failed" value={server.failed} />
      </CardContent>

      <CardFooter className="flex-col items-stretch gap-3">
        <div className="flex items-center justify-between text-sm">
          <label className="flex items-center gap-2">
            <Switch
              size="sm"
              checked={server.drop_replies}
              disabled={!alive || busy}
              onCheckedChange={(on) => act(() => admin.dropReplies(server.id, on), `S${server.id} drop replies ${on ? "on" : "off"}`)}
            />
            Drop replies
          </label>
          <label className="flex items-center gap-2">
            <Switch
              size="sm"
              checked={server.slow_ms > 0}
              disabled={!alive || busy}
              onCheckedChange={(on) =>
                act(() => admin.slow(server.id, on ? OVERLOAD_MS : 0), `S${server.id} overload ${on ? "on" : "off"}`)
              }
            />
            <ZapIcon className="size-3.5" /> Overload
          </label>
        </div>
        {alive ? (
          <Button variant="destructive" disabled={busy} onClick={() => act(() => admin.crash(server.id), `S${server.id} crashed`)}>
            <PowerIcon /> Crash S{server.id}
          </Button>
        ) : (
          <Button variant="outline" disabled={busy} onClick={() => act(() => admin.restart(server.id), `S${server.id} restarting…`)}>
            <RotateCwIcon /> Restart S{server.id}
          </Button>
        )}
      </CardFooter>
    </Card>
  )
}
