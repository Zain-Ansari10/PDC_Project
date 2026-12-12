import { cn } from "@/lib/utils"

interface Props<T extends string | number> {
  value: T | undefined
  options: { value: T; label: string }[]
  onChange: (value: T) => void
  disabled?: boolean
  "aria-label"?: string
}

/** A row of mutually exclusive buttons (clearer than a dropdown for live demo switches). */
export function Segmented<T extends string | number>({ value, options, onChange, disabled, ...rest }: Props<T>) {
  return (
    <div role="radiogroup" aria-label={rest["aria-label"]} className="inline-flex w-full rounded-lg bg-muted p-0.5">
      {options.map((o) => {
        const active = o.value === value
        return (
          <button
            key={String(o.value)}
            type="button"
            role="radio"
            aria-checked={active}
            disabled={disabled}
            onClick={() => !active && onChange(o.value)}
            className={cn(
              "flex-1 rounded-md px-2 py-1 text-xs font-medium whitespace-nowrap transition-colors disabled:opacity-50",
              active ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
