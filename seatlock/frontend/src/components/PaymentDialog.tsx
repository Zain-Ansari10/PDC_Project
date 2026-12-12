import { CreditCardIcon, Loader2Icon, ShieldCheckIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Separator } from "@/components/ui/separator"
import { money } from "@/lib/format"

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  movie: string
  seats: string[]
  amount: number
  requestId: string | null
  paying: boolean
  onPay: () => void
}

/** Fake payment step. The request_id is fixed per hold, so any retry is charged once. */
export function PaymentDialog({ open, onOpenChange, movie, seats, amount, requestId, paying, onPay }: Props) {
  return (
    <Dialog open={open} onOpenChange={(o) => !paying && onOpenChange(o)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Confirm payment</DialogTitle>
          <DialogDescription>This is a simulated payment. No real money is charged.</DialogDescription>
        </DialogHeader>

        <div className="space-y-3 text-sm">
          <div className="flex justify-between">
            <span className="text-muted-foreground">Movie</span>
            <span className="font-medium">{movie}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">Seats</span>
            <span className="font-medium">{seats.join(", ")}</span>
          </div>
          <Separator />
          <div className="flex justify-between text-base">
            <span>Total</span>
            <span className="font-semibold">{money(amount)}</span>
          </div>
          <div className="flex items-start gap-2 rounded-lg bg-muted p-3 text-xs text-muted-foreground">
            <ShieldCheckIcon className="mt-0.5 size-4 shrink-0" />
            <span>
              If the connection drops, we retry with the same request ID
              {requestId && <span className="font-mono"> {requestId.slice(0, 8)}…</span>}, so you are never charged twice.
            </span>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" disabled={paying} onClick={() => onOpenChange(false)}>
            Back
          </Button>
          <Button disabled={paying} onClick={onPay}>
            {paying ? <Loader2Icon className="animate-spin" /> : <CreditCardIcon />}
            {paying ? "Processing…" : `Pay ${money(amount)}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
