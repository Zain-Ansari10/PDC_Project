# SeatLock frontend

React 18 + TypeScript + Vite + Tailwind v4 + shadcn/ui. It has two parts:

- **`/`**: the customer app. Pick a show, choose seats, hold them, then pay.
- **`/admin`**: the professor/demo dashboard. It shows server cards (crash/restart, drop replies, overload), mutex and load-balancing controls, the rush simulator, a live load chart, the ring-election view, the merged event log and the results tables.

All calls go to the **dispatcher** (port 8000). It never talks to a booking server directly. Live updates come over the dispatcher's WebSocket at `/ws`.

## Run

Start the backend first (from `seatlock/backend`, with the venv active):

```powershell
python run_cluster.py --fresh
```

Then start the frontend:

```powershell
npm run dev
```

Open http://localhost:5173 for customers and http://localhost:5173/admin for the dashboard. In dev, Vite proxies `/api` and `/ws` to `127.0.0.1:8000`.

Each browser tab is a separate customer (`guest-NNNN`, stored in sessionStorage). Open two tabs to watch seats change live.

## Multi-laptop setup

If the dispatcher runs on another machine, point the frontend at it before starting:

```powershell
$env:VITE_DISPATCHER_URL = "http://192.168.1.10:8000"; npm run dev -- --host
```

## Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Dev server with HMR |
| `npm run build` | Type-check (`tsc -b`) and build to `dist/` |
| `npm run lint` | ESLint |
| `npm run preview` | Serve the production build |

## Layout

```
src/
  api/         types.ts (backend shapes), client.ts (axios + retry), useLiveFeed.ts (WebSocket)
  lib/         session.ts (customer + request IDs), format.ts (money/time/colours)
  components/  SeatGrid, HoldTimer, PaymentDialog, ServerCard, ControlPanel,
               LoadChart, ElectionView, EventLog, ResultsPanel, Layout, ui/ (shadcn)
  pages/       Movies, Booking, Admin
```

The currency label (`Rs`) is the `CURRENCY` constant in `src/lib/format.ts`.
