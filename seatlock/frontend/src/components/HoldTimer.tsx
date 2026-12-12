import { useEffect, useRef, useState } from "react"
import { TimerIcon } from "lucide-react"

import { mmss } from "@/lib/format"
import { cn } from "@/lib/utils"

interface Props {
  /** Local time (ms) when the hold expires. */
  deadline: number
  /** Total hold length in seconds (for the progress bar). */
  total: number
  onExpire: () => void
}

/** "Your seats are held for 4:59" -- seats are released by the server when it runs out. */
export function HoldTimer({ deadline, total, onExpire }: Props) {
  const [now, setNow] = useState(() => Date.now())
  const fired = useRef(false)

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(id)
  }, [])

  const remaining = Math.max(0, (deadline - now) / 1000)

  useEffect(() => {
    if (remaining <= 0 && !fired.current) {
      fired.current = true
      onExpire()
    }
  }, [remaining, onExpire])

  const urgent = remaining < 30
  return (
    <div className="space-y-2">
      <div className={cn("flex items-center gap-2 text-sm", urgent ? "text-destructive" : "text-foreground")}>
        <TimerIcon className="size-4" />
        <span>
          Your seats are held for <span className="font-mono text-base font-semibold tabular-nums">{mmss(remaining)}</span>
        </span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className={cn("h-full rounded-full transition-[width] duration-300", urgent ? "bg-destructive" : "bg-blue-600")}
          style={{ width: `${Math.min(100, (remaining / total) * 100)}%` }}
        />
      </div>
    </div>
  )
}
