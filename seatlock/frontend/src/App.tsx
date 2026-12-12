import { lazy, Suspense } from "react"
import { BrowserRouter, Link, Route, Routes } from "react-router-dom"

import { Layout } from "@/components/Layout"
import { Toaster } from "@/components/ui/sonner"
import Booking from "@/pages/Booking"
import Movies from "@/pages/Movies"

// The dashboard pulls in the chart library; customers never need to download it.
const Admin = lazy(() => import("@/pages/Admin"))

function NotFound() {
  return (
    <div className="py-20 text-center">
      <p className="text-lg font-medium">Page not found</p>
      <Link to="/" className="text-sm text-blue-600 hover:underline">
        Back to movies
      </Link>
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Movies />} />
          <Route path="/book/:showId" element={<Booking />} />
          <Route
            path="/admin"
            element={
              <Suspense fallback={<p className="text-sm text-muted-foreground">Loading dashboard…</p>}>
                <Admin />
              </Suspense>
            }
          />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
      <Toaster richColors position="top-right" />
    </BrowserRouter>
  )
}
