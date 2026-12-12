import { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { CalendarIcon, FilmIcon, MapPinIcon } from "lucide-react"

import { api, errorMessage } from "@/api/client"
import type { Show } from "@/api/types"
import { useLiveFeed } from "@/api/useLiveFeed"
import { ConnectionBadge } from "@/components/ConnectionBadge"
import { buttonVariants } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { money, showTime } from "@/lib/format"
import { cn } from "@/lib/utils"

const POSTERS = [
  "from-indigo-600 via-purple-600 to-rose-500",
  "from-slate-800 via-orange-700 to-amber-500",
  "from-emerald-700 via-teal-600 to-cyan-500",
]

function Availability({ show }: { show: Show }) {
  const pct = (n: number) => `${(n / Math.max(1, show.total)) * 100}%`
  return (
    <div className="space-y-1.5">
      <div className="flex h-2 gap-0.5 overflow-hidden rounded-full bg-muted">
        <div className="bg-emerald-500" style={{ width: pct(show.free) }} />
        <div className="bg-amber-400" style={{ width: pct(show.held) }} />
        <div className="bg-rose-500" style={{ width: pct(show.booked) }} />
      </div>
      <p className="text-xs text-muted-foreground">
        {show.free} free · {show.held} held · {show.booked} booked
      </p>
    </div>
  )
}

export default function Movies() {
  const [shows, setShows] = useState<Show[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const load = useCallback(() => {
    api
      .shows()
      .then((s) => {
        setShows(s)
        setError(null)
      })
      .catch((e) => setError(errorMessage(e)))
  }, [])

  useEffect(() => {
    load()
    return () => clearTimeout(refreshTimer.current)
  }, [load])

  // Seat changes anywhere -> refresh the availability bars (debounced).
  const status = useLiveFeed(["seats"], (msg) => {
    if (msg.type !== "seats") return
    clearTimeout(refreshTimer.current)
    refreshTimer.current = setTimeout(load, 800)
  })

  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Now booking</h1>
          <p className="text-sm text-muted-foreground">Pick a show, choose your seats, pay before the timer runs out.</p>
        </div>
        <ConnectionBadge status={status} />
      </div>

      {error && (
        <Card>
          <CardContent className="text-sm text-destructive">{error}</CardContent>
        </Card>
      )}

      {!shows && !error && <p className="text-sm text-muted-foreground">Loading shows…</p>}

      <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {shows?.map((show, i) => (
          <Card key={show.show_id} className="pt-0">
            <div className={cn("flex h-40 items-end bg-gradient-to-br p-4", POSTERS[i % POSTERS.length])}>
              <FilmIcon className="mb-auto ml-auto size-6 text-white/60" />
            </div>
            <CardHeader>
              <CardTitle className="text-lg">{show.movie}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="space-y-1 text-muted-foreground">
                <p className="flex items-center gap-2">
                  <CalendarIcon className="size-4" /> {showTime(show.starts_at)}
                </p>
                <p className="flex items-center gap-2">
                  <MapPinIcon className="size-4" /> {show.hall} · from {money(show.price)}
                </p>
              </div>
              <Availability show={show} />
            </CardContent>
            <CardFooter>
              <Link
                to={`/book/${show.show_id}`}
                className={cn(buttonVariants({ size: "lg" }), "w-full", show.free === 0 && "pointer-events-none opacity-50")}
              >
                {show.free === 0 ? "Sold out" : "Choose seats"}
              </Link>
            </CardFooter>
          </Card>
        ))}
      </div>
    </div>
  )
}
