import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useParams } from "react-router-dom"
import { toast } from "sonner"
import { ArrowLeftIcon, CheckCircle2Icon, Loader2Icon, RotateCcwIcon, TicketIcon, XIcon } from "lucide-react"

import { api, errorMessage, withRetry } from "@/api/client"
import type { ApiResult, BookingResult, Seat, SeatsResponse } from "@/api/types"
import { useLiveFeed } from "@/api/useLiveFeed"
import { ConnectionBadge } from "@/components/ConnectionBadge"
import { HoldTimer } from "@/components/HoldTimer"
import { PaymentDialog } from "@/components/PaymentDialog"
import { SeatGrid, SeatLegend } from "@/components/SeatGrid"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { money, showTime } from "@/lib/format"
import { getCustomerId, newRequestId } from "@/lib/session"
import { cn } from "@/lib/utils"

const MAX_SEATS = 6
const PREMIUM_ROWS = new Set(["I", "J"])

interface ActiveHold {
  hold_id: string
  seats: string[]
  amount: number
  deadline: number // local ms
  ttl: number
}

/** Tell the customer what the distributed system did behind the scenes. */
function explain(r: ApiResult) {
  if (r.duplicate) {
    toast.success("Recognised as a retry", {
      description: "The server returned your original result. You were charged only once.",
    })
  } else if (r._meta?.retried) {
    const failed = r._meta.failed_servers.map((s) => `S${s}`).join(", ")
    toast.info(`${failed} did not answer`, { description: `Your request was completed by S${r._meta.served_by}.` })
  }
}

export default function Booking() {
  const { showId = "" } = useParams()
  const [customerId] = useState(getCustomerId)

  const [data, setData] = useState<SeatsResponse | null>(null)
  const [seats, setSeats] = useState<Record<string, Seat>>({})
  const [loadError, setLoadError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [hold, setHold] = useState<ActiveHold | null>(null)
  const [booking, setBooking] = useState<BookingResult | null>(null)
  const [busy, setBusy] = useState<"hold" | "pay" | "cancel" | "repay" | null>(null)
  const [payOpen, setPayOpen] = useState(false)
  const [payRequestId, setPayRequestId] = useState<string | null>(null)
  const pending = useRef(new Set<string>())

  const load = useCallback(() => {
    api
      .seats(showId)
      .then((r) => {
        setData(r)
        setSeats(Object.fromEntries(r.seats.map((s) => [s.seat_id, s])))
        setLoadError(null)
      })
      .catch((e) => setLoadError(errorMessage(e)))
  }, [showId])

  useEffect(load, [load])

  const status = useLiveFeed(["seats", "retry"], (msg) => {
    if (msg.type === "retry") {
      if (msg.request_id && pending.current.has(msg.request_id)) {
        toast.warning("Server busy, retrying on another server…", { description: msg.message })
      }
      return
    }
    if (msg.type !== "seats") return
    if (msg.updates.some((u) => u.seat_id === "*")) {
      toast.info("The seat map was reset by the admin")
      setSelected([])
      setHold(null)
      setBooking(null)
      load()
      return
    }
    const mine = msg.updates.filter((u) => u.show_id === showId)
    if (!mine.length) return
    setSeats((prev) => {
      const next = { ...prev }
      for (const u of mine) {
        const s = next[u.seat_id]
        if (s && u.state !== "reset") next[u.seat_id] = { ...s, state: u.state, customer_id: u.customer_id, hold_id: u.hold_id }
      }
      return next
    })
    // A seat I was about to hold was just taken by someone else.
    const taken = mine.filter((u) => u.state !== "free" && u.customer_id !== customerId).map((u) => u.seat_id)
    const lost = selected.filter((s) => taken.includes(s))
    if (lost.length) {
      toast.warning(`${lost.join(", ")} was just taken by another customer`)
      setSelected((prev) => prev.filter((s) => !lost.includes(s)))
    }
  })

  const seatList = useMemo(() => Object.values(seats), [seats])
  const price = data?.show.price ?? 0
  const selectionTotal = selected.reduce((sum, s) => sum + (PREMIUM_ROWS.has(s.split("-")[0]) ? price * 1.5 : price), 0)

  function toggle(seatId: string) {
    setSelected((prev) => {
      if (prev.includes(seatId)) return prev.filter((s) => s !== seatId)
      if (prev.length >= MAX_SEATS) {
        toast.error(`You can select at most ${MAX_SEATS} seats`)
        return prev
      }
      return [...prev, seatId]
    })
  }

  async function run<T extends ApiResult>(kind: NonNullable<typeof busy>, requestId: string, call: () => Promise<T>) {
    setBusy(kind)
    pending.current.add(requestId)
    try {
      const r = await withRetry(call, {
        onRetry: () => toast.warning("Server busy, retrying on another server…"),
      })
      explain(r)
      return r
    } catch (e) {
      toast.error(errorMessage(e))
      return null
    } finally {
      pending.current.delete(requestId)
      setBusy(null)
    }
  }

  async function holdSeats() {
    const body = { request_id: newRequestId(), customer_id: customerId, show_id: showId, seats: selected }
    const r = await run("hold", body.request_id, () => api.hold(body))
    if (!r) return
    if (!r.ok) {
      toast.error(r.message ?? "Could not hold these seats")
      if (r.error === "seat_unavailable") load()
      return
    }
    setHold({ hold_id: r.hold_id, seats: r.seats, amount: r.amount, ttl: r.hold_ttl, deadline: Date.now() + r.hold_ttl * 1000 })
    setPayRequestId(newRequestId()) // one payment request ID per hold, reused on every retry
    setSelected([])
    setBooking(null)
  }

  async function pay() {
    if (!hold || !payRequestId) return
    const body = { request_id: payRequestId, customer_id: customerId, hold_id: hold.hold_id }
    const r = await run("pay", body.request_id, () => api.pay(body))
    if (!r) return
    if (r.ok) {
      setBooking(r)
      setHold(null)
      setPayOpen(false)
      if (!r.duplicate) toast.success("Booking confirmed!")
    } else {
      toast.error(r.message ?? "Payment failed")
      if (r.error === "hold_expired" || r.error === "hold_not_found") {
        setHold(null)
        setPayOpen(false)
      }
    }
  }

  /** Demo: press "Pay" again with the same request ID -- the server must not charge twice. */
  async function payAgain() {
    if (!booking || !payRequestId || !booking.hold_id) return
    const body = { request_id: payRequestId, customer_id: customerId, hold_id: booking.hold_id }
    const r = await run("repay", body.request_id, () => api.pay(body))
    if (r && !r.duplicate) toast.info(r.message ?? "Payment was not repeated")
  }

  async function cancel() {
    if (!hold) return
    const body = { request_id: newRequestId(), customer_id: customerId, hold_id: hold.hold_id }
    const r = await run("cancel", body.request_id, () => api.cancel(body))
    if (r?.ok) {
      setHold(null)
      toast.info("Seats released")
    } else if (r) {
      toast.error(r.message ?? "Could not release the seats")
    }
  }

  const onExpire = useCallback(() => {
    setHold(null)
    setPayOpen(false)
    toast.error("Your hold expired", { description: "The seats were released for other customers." })
  }, [])

  if (loadError) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Could not load this show</CardTitle>
          <CardDescription>{loadError}</CardDescription>
        </CardHeader>
        <CardFooter className="gap-2">
          <Button onClick={load}>Try again</Button>
          <Link to="/" className={buttonVariants({ variant: "outline" })}>
            Back to movies
          </Link>
        </CardFooter>
      </Card>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <Link to="/" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeftIcon className="size-4" /> All movies
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight">{data?.show.movie ?? "Loading…"}</h1>
          {data && (
            <p className="text-sm text-muted-foreground">
              {showTime(data.show.starts_at)} · {data.show.hall}
            </p>
          )}
        </div>
        <ConnectionBadge status={status} />
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Card>
          <CardHeader>
            <CardTitle>Choose your seats</CardTitle>
            <CardDescription>
              <SeatLegend />
            </CardDescription>
          </CardHeader>
          <CardContent>
            {data ? (
              <SeatGrid
                seats={seatList}
                customerId={customerId}
                selected={selected}
                disabled={!!hold || busy !== null}
                onToggle={toggle}
              />
            ) : (
              <p className="py-20 text-center text-sm text-muted-foreground">Loading seat map…</p>
            )}
          </CardContent>
        </Card>

        <div className="space-y-4">
          {booking && (
            <Card className="ring-emerald-500/40">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-emerald-700">
                  <CheckCircle2Icon className="size-5" /> Booking confirmed
                </CardTitle>
                <CardDescription>Show this at the entrance. Enjoy the movie!</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Seats</span>
                  <span className="font-medium">{booking.seats.join(", ")}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Paid</span>
                  <span className="font-medium">{money(booking.amount)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Payment</span>
                  <span className="font-mono text-xs">{booking.payment_id}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Confirmed by</span>
                  <Badge variant="outline">S{booking._meta?.served_by ?? booking.served_by}</Badge>
                </div>
              </CardContent>
              <CardFooter className="flex-col items-stretch gap-2">
                <Button variant="outline" size="sm" disabled={busy !== null} onClick={payAgain}>
                  {busy === "repay" ? <Loader2Icon className="animate-spin" /> : <RotateCcwIcon />}
                  Press “Pay” again (same request ID)
                </Button>
                <p className="text-xs text-muted-foreground">
                  Demo of duplicate protection: the repeat is recognised and you are not charged twice.
                </p>
              </CardFooter>
            </Card>
          )}

          {hold ? (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <TicketIcon className="size-5" /> Seats on hold
                </CardTitle>
                <CardDescription>{hold.seats.join(", ")}</CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <HoldTimer deadline={hold.deadline} total={hold.ttl} onExpire={onExpire} />
                <div className="flex justify-between text-sm">
                  <span className="text-muted-foreground">Total</span>
                  <span className="text-base font-semibold">{money(hold.amount)}</span>
                </div>
              </CardContent>
              <CardFooter className="gap-2">
                <Button variant="outline" disabled={busy !== null} onClick={cancel}>
                  {busy === "cancel" ? <Loader2Icon className="animate-spin" /> : <XIcon />}
                  Release
                </Button>
                <Button className="flex-1" disabled={busy !== null} onClick={() => setPayOpen(true)}>
                  Continue to payment
                </Button>
              </CardFooter>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>Your selection</CardTitle>
                <CardDescription>
                  {selected.length ? selected.join(", ") : `Tap free seats to select them (up to ${MAX_SEATS}).`}
                </CardDescription>
              </CardHeader>
              <CardContent className="flex justify-between text-sm">
                <span className="text-muted-foreground">{selected.length} seat(s)</span>
                <span className="font-semibold">{money(selectionTotal)}</span>
              </CardContent>
              <CardFooter>
                <Button
                  size="lg"
                  className="w-full"
                  disabled={!selected.length || busy !== null}
                  onClick={holdSeats}
                >
                  {busy === "hold" && <Loader2Icon className="animate-spin" />}
                  Hold {selected.length || ""} seat{selected.length === 1 ? "" : "s"}
                </Button>
              </CardFooter>
            </Card>
          )}

          <p className={cn("text-xs text-muted-foreground")}>
            You are <span className="font-mono">{customerId}</span>. Open another tab to act as a second customer.
          </p>
        </div>
      </div>

      {hold && (
        <PaymentDialog
          open={payOpen}
          onOpenChange={setPayOpen}
          movie={data?.show.movie ?? ""}
          seats={hold.seats}
          amount={hold.amount}
          requestId={payRequestId}
          paying={busy === "pay"}
          onPay={pay}
        />
      )}
    </div>
  )
}
