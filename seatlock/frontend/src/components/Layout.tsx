import { NavLink, Outlet } from "react-router-dom"
import { LockKeyholeIcon } from "lucide-react"

import { getCustomerId } from "@/lib/session"
import { cn } from "@/lib/utils"

const link = ({ isActive }: { isActive: boolean }) =>
  cn(
    "rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
    isActive ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground",
  )

export function Layout() {
  return (
    <div className="min-h-svh bg-muted/30">
      <header className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-4">
          <NavLink to="/" className="flex items-center gap-2 font-semibold">
            <LockKeyholeIcon className="size-5 text-blue-600" />
            SeatLock
          </NavLink>
          <nav className="flex gap-1">
            <NavLink to="/" end className={link}>
              Movies
            </NavLink>
            <NavLink to="/admin" className={link}>
              Admin
            </NavLink>
          </nav>
          <span className="ml-auto hidden text-xs text-muted-foreground sm:block">
            Signed in as <span className="font-mono text-foreground">{getCustomerId()}</span>
          </span>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  )
}
