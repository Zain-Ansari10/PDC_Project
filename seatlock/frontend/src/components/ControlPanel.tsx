import { useState, type ReactNode } from "react"
import { toast } from "sonner"
import { Loader2Icon, PlayIcon, Trash2Icon } from "lucide-react"

import { admin, errorMessage } from "@/api/client"
import type { RushConfig, Settings, Show } from "@/api/types"
import { Segmented } from "@/components/Segmented"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { showTime } from "@/lib/format"

type Scenario = "hot" | "spread" | "deadlock" | "hold_pay"

const SCENARIOS: { value: Scenario; label: string; hint: string; users: number; cfg: RushConfig }[] = [
  { value: "hot", label: "Hot seats", hint: "Everyone fights over 10 seats", users: 200, cfg: { hot_seats: 10 } },
  { value: "spread", label: "Spread", hint: "Each user wants a different seat (load test)", users: 300, cfg: { spread: true } },
  {
    value: "deadlock",
    label: "Deadlock",
    hint: "2 seats locked in opposite orders (turn lock ordering off)",
    users: 40,
    cfg: { deadlock: true },
  },
  { value: "hold_pay", label: "Hold + pay", hint: "Two-step flow on 10 hot seats", users: 200, cfg: { flow: "hold_pay", hot_seats: 10 } },
]

function Row({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
      </div>
      {children}
    </div>
  )
}

interface Props {
  settings: Settings | null
  rushRunning: boolean
  /** Another simulation is running: the rush button is disabled without saying "Rush running". */
  blocked?: boolean
  shows: Show[]
}

export function ControlPanel({ settings, rushRunning, blocked = false, shows }: Props) {
  const [saving, setSaving] = useState(false)
  const [scenario, setScenario] = useState<Scenario>("hot")
  const [users, setUsers] = useState(200)
  const [showId, setShowId] = useState("show-1")
  const [resetOpen, setResetOpen] = useState(false)

  async function update(patch: Partial<Settings>, msg: string) {
    setSaving(true)
    try {
      await admin.setSettings(patch)
      toast.success(msg)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }

  async function startRush() {
    const s = SCENARIOS.find((x) => x.value === scenario)!
    try {
      await admin.rush({ ...s.cfg, users, show_id: showId })
      const movie = shows.find((x) => x.show_id === showId)?.movie ?? showId
      toast.info(`${users}-user rush started (${s.label})`, { description: movie })
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  async function reset() {
    setResetOpen(false)
    try {
      await admin.reset()
      toast.success("Seat map reset on every server")
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  const disabled = !settings || saving
  const current = SCENARIOS.find((x) => x.value === scenario)!

  return (
    <Card>
      <CardHeader>
        <CardTitle>Controls</CardTitle>
        <CardDescription>Changes apply to every server immediately.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Row label="Mutual exclusion">
          <Segmented
            aria-label="Mutual exclusion"
            value={settings?.mutex_mode}
            disabled={disabled}
            options={[
              { value: "none", label: "Off" },
              { value: "centralized", label: "Centralized" },
              { value: "distributed", label: "Distributed" },
            ]}
            onChange={(v) => update({ mutex_mode: v }, `Mutual exclusion: ${v}`)}
          />
        </Row>

        <label className="flex items-center justify-between gap-2 text-sm">
          <span>
            <span className="font-medium">Ordered locking</span>
            <span className="block text-xs text-muted-foreground">Lock seats in sorted order (prevents deadlock)</span>
          </span>
          <Switch
            checked={settings?.ordered_locking ?? true}
            disabled={disabled}
            onCheckedChange={(on) => update({ ordered_locking: on }, `Ordered locking ${on ? "on" : "off"}`)}
          />
        </label>

        <Row label="Load balancing">
          <Segmented
            aria-label="Load balancing"
            value={settings?.lb_mode}
            disabled={disabled}
            options={[
              { value: "work_pool", label: "Work pool" },
              { value: "round_robin", label: "Fixed split (round robin)" },
            ]}
            onChange={(v) => update({ lb_mode: v }, `Load balancing: ${v}`)}
          />
        </Row>

        <div className="grid grid-cols-2 gap-3">
          <Row label="Hold time T">
            <Segmented
              aria-label="Hold time"
              value={settings?.hold_ttl}
              disabled={disabled}
              options={[
                { value: 30, label: "30 s" },
                { value: 120, label: "2 m" },
                { value: 300, label: "5 m" },
              ]}
              onChange={(v) => update({ hold_ttl: v }, `Holds now expire after ${v} s`)}
            />
          </Row>
          <Row label="Race window">
            <Segmented
              aria-label="Race window"
              value={settings?.process_delay_ms}
              disabled={disabled}
              options={[
                { value: 0, label: "0" },
                { value: 20, label: "20 ms" },
                { value: 100, label: "100" },
              ]}
              onChange={(v) => update({ process_delay_ms: v }, `Gap between check and write: ${v} ms`)}
            />
          </Row>
        </div>

        <Separator />

        <Row label="Rush simulator" hint={current.hint}>
          <Segmented
            aria-label="Rush scenario"
            value={scenario}
            options={SCENARIOS.map((s) => ({ value: s.value, label: s.label }))}
            onChange={(v) => {
              setScenario(v)
              setUsers(SCENARIOS.find((s) => s.value === v)!.users)
            }}
          />
        </Row>
        <Row label="Movie">
          <Select
            value={showId}
            onValueChange={(v) => v && setShowId(v)}
            items={Object.fromEntries(shows.map((x) => [x.show_id, x.movie]))}
            disabled={rushRunning || shows.length === 0}
          >
            <SelectTrigger className="w-full" aria-label="Movie for the rush">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {shows.map((x) => (
                <SelectItem key={x.show_id} value={x.show_id}>
                  {x.movie}
                  <span className="text-xs text-muted-foreground">{showTime(x.starts_at)}</span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Row>
        <div className="flex gap-2">
          <div className="relative w-28">
            <Input
              type="number"
              min={1}
              max={2000}
              value={users}
              aria-label="Number of simulated users"
              onChange={(e) => setUsers(Math.max(1, Math.min(2000, Number(e.target.value) || 1)))}
              className="pr-12"
            />
            <span className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 text-xs text-muted-foreground">
              users
            </span>
          </div>
          <Button className="flex-1" disabled={rushRunning || blocked} onClick={startRush}>
            {rushRunning ? <Loader2Icon className="animate-spin" /> : <PlayIcon />}
            {rushRunning ? "Rush running…" : `Start ${users}-user rush`}
          </Button>
        </div>

        <Button variant="outline" className="w-full" onClick={() => setResetOpen(true)}>
          <Trash2Icon /> Reset seat map
        </Button>
      </CardContent>

      <Dialog open={resetOpen} onOpenChange={setResetOpen}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Reset the seat map?</DialogTitle>
            <DialogDescription>
              All holds and bookings are deleted on every server and every seat becomes free. Counters are reset too.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
            <Button variant="destructive" onClick={reset}>
              Reset
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  )
}
