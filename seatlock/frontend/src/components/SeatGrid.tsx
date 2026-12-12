import { CheckIcon } from "lucide-react"

import type { Seat } from "@/api/types"
import { cn } from "@/lib/utils"

type Look = "free" | "held" | "booked" | "selected" | "mine" | "mine-booked"

const LOOK: Record<Look, { cls: string; label: string }> = {
  free: { cls: "bg-emerald-500 hover:bg-emerald-600 text-white cursor-pointer", label: "free" },
  held: { cls: "bg-amber-400 text-amber-950 cursor-not-allowed", label: "held by another customer" },
  booked: { cls: "bg-rose-500 text-white cursor-not-allowed", label: "booked" },
  selected: { cls: "bg-blue-600 text-white ring-2 ring-blue-300 cursor-pointer", label: "your selection" },
  mine: { cls: "bg-blue-600 text-white cursor-default", label: "held for you" },
  "mine-booked": { cls: "bg-rose-500 text-white ring-2 ring-blue-500 ring-offset-1 cursor-default", label: "booked by you" },
}

const AISLES_AFTER = new Set([4, 10]) // 4 | 6 | 4 layout

export function SeatLegend() {
  const items: [Look, string][] = [
    ["free", "Free"],
    ["held", "Held"],
    ["booked", "Booked"],
    ["selected", "Your selection"],
  ]
  return (
    <div className="flex flex-wrap items-center gap-4 text-sm text-muted-foreground">
      {items.map(([look, text]) => (
        <span key={look} className="inline-flex items-center gap-1.5">
          <span className={cn("inline-block size-4 rounded-sm", LOOK[look].cls.split(" ")[0])} />
          {text}
        </span>
      ))}
    </div>
  )
}

interface Props {
  seats: Seat[]
  customerId: string
  selected: string[]
  disabled?: boolean
  onToggle: (seatId: string) => void
}

export function SeatGrid({ seats, customerId, selected, disabled, onToggle }: Props) {
  const rows = new Map<string, Seat[]>()
  for (const s of seats) {
    if (!rows.has(s.row_label)) rows.set(s.row_label, [])
    rows.get(s.row_label)!.push(s)
  }
  const selectedSet = new Set(selected)

  const lookOf = (s: Seat): Look => {
    if (s.state === "free") return selectedSet.has(s.seat_id) ? "selected" : "free"
    if (s.customer_id === customerId) return s.state === "held" ? "mine" : "mine-booked"
    return s.state
  }

  return (
    <div className="overflow-x-auto pb-2">
      <div className="mx-auto w-fit">
        <div className="mx-auto mb-8 w-4/5">
          <div className="h-2 rounded-t-[100%] bg-gradient-to-b from-slate-400 to-slate-200" />
          <p className="mt-1 text-center text-xs tracking-[0.4em] text-muted-foreground">SCREEN</p>
        </div>

        <div className="flex flex-col gap-1.5">
          {[...rows.entries()].map(([row, rowSeats]) => {
            const premium = rowSeats[0]?.section === "premium"
            return (
              <div key={row} className={cn("flex items-center gap-1.5", premium && row === "I" && "mt-4")}>
                <span className="w-5 text-right text-xs font-medium text-muted-foreground">{row}</span>
                {rowSeats.map((s) => {
                  const look = lookOf(s)
                  const clickable = !disabled && (look === "free" || look === "selected")
                  return (
                    <span key={s.seat_id} className={cn("flex", AISLES_AFTER.has(s.number) && "mr-4")}>
                      <button
                        type="button"
                        title={`${s.seat_id}${premium ? " (premium)" : ""} — ${LOOK[look].label}`}
                        aria-label={`Seat ${s.seat_id}, ${LOOK[look].label}`}
                        aria-pressed={look === "selected"}
                        disabled={!clickable}
                        onClick={() => onToggle(s.seat_id)}
                        className={cn(
                          "flex size-7 items-center justify-center rounded-t-lg rounded-b-sm text-[10px] font-medium transition-colors",
                          "disabled:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600",
                          LOOK[look].cls,
                          disabled && look === "free" && "cursor-not-allowed opacity-70",
                        )}
                      >
                        {look === "selected" || look === "mine" ? <CheckIcon className="size-3.5" /> : s.number}
                      </button>
                    </span>
                  )
                })}
                <span className="w-5 text-xs font-medium text-muted-foreground">{row}</span>
              </div>
            )
          })}
        </div>
        <p className="mt-3 text-center text-xs text-muted-foreground">Rows I–J are premium seats (+50%)</p>
      </div>
    </div>
  )
}
