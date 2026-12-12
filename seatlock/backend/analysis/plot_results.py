"""Turn experiment results and server logs into graphs and tables for the report.

    python -m simulator.experiments      # produces analysis/results/experiments.json
    python -m analysis.plot_results      # produces analysis/results/*.png + *.csv

Outputs
  double_bookings.png        double bookings with and without mutual exclusion
  messages_per_booking.png   centralized vs Ricart-Agrawala
  load_distribution.png      requests per server, fixed split vs work pool
  failover_times.png         crash -> detected -> new coordinator / primary
  event_log_lamport.csv      every server's events merged in Lamport order
  elections.csv              election timings reconstructed from the logs
  summary.md                 the numbers in one table
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from common import config  # noqa: E402

# Validated categorical slots 1-3 (blue, orange, aqua) + recessive text/grid inks.
SERIES = ["#257de0", "#f47230", "#00b894"]
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": TEXT_2, "xtick.color": TEXT_2,
    "ytick.color": TEXT_2, "axes.titlecolor": TEXT, "axes.titleweight": "bold", "axes.titlesize": 12,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y",
    "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True, "legend.frameon": False,
    "figure.dpi": 150,
})


def _bar_labels(ax, bars, fmt="{:g}") -> None:
    for b in bars:
        h = b.get_height()
        if pd.notna(h):
            ax.annotate(fmt.format(h), (b.get_x() + b.get_width() / 2, h), xytext=(0, 3),
                        textcoords="offset points", ha="center", va="bottom", color=TEXT, fontsize=9)


def _save(fig, out: Path, name: str) -> None:
    fig.tight_layout()
    fig.savefig(out / name)
    plt.close(fig)
    print(f"  wrote {out / name}")


def plot_double_bookings(res: dict, out: Path) -> None:
    rows = res.get("double_booking")
    if not rows:
        return
    df = pd.DataFrame(rows)
    labels = {"none": "No locking", "centralized": "Centralized", "ricart_agrawala": "Ricart–Agrawala"}
    fig, ax = plt.subplots(figsize=(6, 4))
    bars = ax.bar(df["mutex_mode"].map(labels), df["extra_bookings"].fillna(0), width=0.55,
                  color=SERIES[0], edgecolor="white", linewidth=2)
    _bar_labels(ax, bars)
    ax.set_title(f"Double bookings, {int(df['users'].iloc[0])} customers on 10 seats")
    ax.set_ylabel("Extra bookings (seat sold more than once)")
    _save(fig, out, "double_bookings.png")


def plot_messages(res: dict, out: Path) -> None:
    rows = [r for r in res.get("messages", []) if r.get("per_booking") is not None]
    if not rows:
        return
    df = pd.DataFrame(rows)
    n = res.get("servers", 3)
    labels = {"centralized": "Centralized\n(≤3 per seat)", "ricart_agrawala": f"Ricart–Agrawala\n(2(N−1) = {2 * (n - 1)} per seat)"}
    fig, ax = plt.subplots(figsize=(6, 4))
    bars = ax.bar(df["mutex_mode"].map(labels), df["per_booking"], width=0.5, color=SERIES[0],
                  edgecolor="white", linewidth=2)
    _bar_labels(ax, bars, "{:.2f}")
    ax.set_title("Mutex messages per booking (measured)")
    ax.set_ylabel("Messages sent per critical-section entry")
    _save(fig, out, "messages_per_booking.png")


def plot_load(res: dict, out: Path) -> None:
    rows = res.get("load_balance")
    if not rows:
        return
    servers = sorted({int(s) for r in rows for s in r["served_by"]})
    fig, ax = plt.subplots(figsize=(7, 4))
    width = 0.36
    names = {"round_robin": "Fixed split (round robin)", "work_pool": "Work pool"}
    for k, r in enumerate(rows):
        xs = [i + (k - 0.5) * width for i in range(len(servers))]
        ys = [r["served_by"].get(str(s), 0) for s in servers]
        bars = ax.bar(xs, ys, width=width, color=SERIES[k], edgecolor="white", linewidth=2,
                      label=f"{names.get(r['lb_mode'], r['lb_mode'])} — {r['duration_s']} s total")
        _bar_labels(ax, bars)
    slow = rows[0]["slow_server"]
    ax.set_xticks(range(len(servers)), [f"S{s}" + (f"\n(+{rows[0]['slow_ms']} ms overload)" if s == slow else "")
                                        for s in servers])
    ax.set_ylabel("Requests served")
    ax.set_title("Requests per server with one overloaded server")
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.18), ncol=2)
    _save(fig, out, "load_distribution.png")


def plot_failover(res: dict, out: Path) -> None:
    rows = []
    for key, label in (("coordinator_crash", "Coordinator crash"), ("primary_crash", "Primary crash")):
        r = res.get(key)
        if r and r.get("measurement"):
            m = r["measurement"]
            rows.append({"label": label, "detect": m.get("detect_s"), "recovered": m.get("recovered_after_s"),
                         "lost": r.get("lost_confirmed_bookings")})
    if not rows:
        return
    df = pd.DataFrame(rows)
    fig, ax = plt.subplots(figsize=(6.5, 4))
    width = 0.36
    x = range(len(df))
    b1 = ax.bar([i - width / 2 for i in x], df["detect"], width, color=SERIES[0], edgecolor="white",
                linewidth=2, label="Crash detected (heartbeats)")
    b2 = ax.bar([i + width / 2 for i in x], df["recovered"], width, color=SERIES[1], edgecolor="white",
                linewidth=2, label="Cluster agrees on new roles")
    _bar_labels(ax, b1, "{:.1f}s")
    _bar_labels(ax, b2, "{:.1f}s")
    ax.set_xticks(list(x), [f"{r.label}\n(confirmed bookings lost: {r.lost})" for r in df.itertuples()])
    ax.set_ylabel("Seconds after the crash")
    ax.set_title("Failure detection and recovery")
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.2), ncol=2)
    _save(fig, out, "failover_times.png")


def merge_logs(out: Path) -> pd.DataFrame | None:
    frames = []
    for p in sorted(config.LOG_DIR.glob("server_*.jsonl")):
        try:
            frames.append(pd.read_json(p, lines=True))
        except ValueError:
            continue
    if not frames:
        return None
    df = pd.concat(frames, ignore_index=True)
    df = df[df["event"] != "SEAT"].sort_values(["ts", "server"], kind="stable")
    cols = [c for c in ("ts", "server", "event", "show_id", "seat", "msg", "wall") if c in df.columns]
    df[cols].to_csv(out / "event_log_lamport.csv", index=False)
    print(f"  wrote {out / 'event_log_lamport.csv'} ({len(df)} events)")
    return df


def election_timings(df: pd.DataFrame, out: Path) -> None:
    """For each CRASH_DETECTED of the coordinator, time until the next COORDINATOR event."""
    rows = []
    crashes = df[df["event"] == "CRASH"].sort_values("wall")
    coords = df[df["event"] == "COORDINATOR"].sort_values("wall")
    detects = df[df["event"] == "CRASH_DETECTED"].sort_values("wall")
    for c in crashes.itertuples():
        d = detects[(detects["wall"] >= c.wall) & (detects.get("peer") == c.server)] if "peer" in detects else detects
        e = coords[coords["wall"] >= c.wall]
        rows.append({"crashed": c.server, "crash_wall": c.wall,
                     "detected_after_s": round(d["wall"].iloc[0] - c.wall, 2) if len(d) else None,
                     "coordinator_set_after_s": round(e["wall"].iloc[0] - c.wall, 2) if len(e) else None,
                     "new_coordinator": int(e["winner"].iloc[0]) if len(e) and "winner" in e else None})
    if rows:
        pd.DataFrame(rows).to_csv(out / "elections.csv", index=False)
        print(f"  wrote {out / 'elections.csv'}")


def write_summary(res: dict, out: Path) -> None:
    lines = ["# SeatLock experiment summary", "", f"Run: {res.get('started')} → {res.get('finished')}", ""]
    if res.get("double_booking"):
        lines += ["## Double bookings", "", "| Mutex | Succeeded | Double-booked seats | Extra bookings |",
                  "|---|---|---|---|"]
        lines += [f"| {r['mutex_mode']} | {r['succeeded']} | {r['double_booked_seats']} | {r['extra_bookings']} |"
                  for r in res["double_booking"]]
    if res.get("messages"):
        lines += ["", "## Messages per booking", "", "| Mutex | Messages | Entries | Per booking |", "|---|---|---|---|"]
        lines += [f"| {r['mutex_mode']} | {r.get('messages')} | {r.get('entries')} | {r.get('per_booking')} |"
                  for r in res["messages"]]
    if res.get("load_balance"):
        lines += ["", "## Load balancing", "", "| Mode | Served by | Duration (s) | p95 (ms) |", "|---|---|---|---|"]
        lines += [f"| {r['lb_mode']} | {r['served_by']} | {r['duration_s']} | {r['p95_ms']} |"
                  for r in res["load_balance"]]
    for key in ("coordinator_crash", "primary_crash"):
        r = res.get(key)
        if r:
            m = r.get("measurement") or {}
            lines += ["", f"## {key.replace('_', ' ').title()}", "",
                      f"- crashed S{r['victim']}; detected after {m.get('detect_s')} s; "
                      f"new roles agreed after {m.get('recovered_after_s')} s",
                      f"- confirmed bookings: {r['confirmed']}, lost: **{r['lost_confirmed_bookings']}**"]
    if res.get("duplicate_retry"):
        lines += ["", "## Dropped replies", "", f"- {res['duplicate_retry']}"]
    if res.get("hold_expiry"):
        lines += ["", "## Abandoned hold", "", f"- {res['hold_expiry']}"]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  wrote {out / 'summary.md'}")


def main() -> None:
    p = argparse.ArgumentParser(description="Plot SeatLock experiment results")
    p.add_argument("--results", default=str(config.RESULTS_DIR / "experiments.json"))
    p.add_argument("--out", default=str(config.RESULTS_DIR))
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    res_path = Path(a.results)
    if res_path.exists():
        res = json.loads(res_path.read_text(encoding="utf-8"))
        plot_double_bookings(res, out)
        plot_messages(res, out)
        plot_load(res, out)
        plot_failover(res, out)
        write_summary(res, out)
    else:
        print(f"  {res_path} not found -- run `python -m simulator.experiments` first")

    df = merge_logs(out)
    if df is not None:
        election_timings(df, out)


if __name__ == "__main__":
    main()
