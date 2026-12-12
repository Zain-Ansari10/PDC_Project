import type { FeedStatus } from "@/api/useLiveFeed"
import { cn } from "@/lib/utils"

const TEXT: Record<FeedStatus, string> = { open: "Live", connecting: "Connecting…", closed: "Reconnecting…" }

export function ConnectionBadge({ status }: { status: FeedStatus }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
      <span
        className={cn(
          "size-2 rounded-full",
          status === "open" ? "bg-emerald-500" : status === "connecting" ? "bg-amber-400" : "bg-rose-500 animate-pulse",
        )}
      />
      {TEXT[status]}
    </span>
  )
}
