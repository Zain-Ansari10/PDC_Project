// Customer identity and request IDs.

/** A random UUID that also works on plain-HTTP LAN addresses (where crypto.randomUUID is missing). */
export function newRequestId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID()
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("")
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

const KEY = "seatlock.customer"

/**
 * One customer per browser TAB (sessionStorage), so two tabs side by side act as two
 * different customers competing for the same seats during the demo.
 */
export function getCustomerId(): string {
  let id = sessionStorage.getItem(KEY)
  if (!id) {
    id = `guest-${Math.floor(1000 + Math.random() * 9000)}`
    sessionStorage.setItem(KEY, id)
  }
  return id
}
