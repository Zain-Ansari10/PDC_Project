"""Generate performance graphs from results/benchmark_results.csv.

Usage (from the project root):
    python scripts/plot_results.py
    python scripts/plot_results.py path/to/benchmark_results.csv

Outputs (written next to the input CSV):
    execution_time.png     - parallel vs sequential time, one panel per input size
    speedup.png            - speedup vs thread count, with ideal linear speedup
    efficiency.png         - parallel efficiency vs thread count
    benchmark_summary.csv  - the averaged numbers behind every graph
    benchmark_summary.md   - the same table in Markdown, for the report

Requires: matplotlib  (pip install matplotlib)
"""

import csv
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # render to files, no window
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

# ---------------------------------------------------------------------------
# Style
# ---------------------------------------------------------------------------
# Series colors are assigned per input size, in this fixed order, and the same
# input size keeps the same color in every graph. The three colors were
# checked for colour-blind separation. Two of them are low-contrast on white,
# so every graph also has a legend and the numbers are in the summary table.
SERIES_COLORS = ["#257de0", "#f47230", "#00b894"]  # blue, orange, aqua

SURFACE = "#ffffff"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRIDLINE = "#e7e7e7"
AXIS_LINE = "#c2c2c2"
REFERENCE = "#9c9c9c"  # ideal-speedup / sequential reference lines

plt.rcParams.update({
    "font.family": ["Segoe UI", "DejaVu Sans", "sans-serif"],
    "font.size": 10,
    "text.color": TEXT_PRIMARY,
    "axes.labelcolor": TEXT_SECONDARY,
    "axes.edgecolor": AXIS_LINE,
    "axes.linewidth": 0.8,
    "axes.facecolor": SURFACE,
    "figure.facecolor": SURFACE,
    "xtick.color": TEXT_SECONDARY,
    "ytick.color": TEXT_SECONDARY,
    "xtick.major.size": 0,
    "ytick.major.size": 0,
    "xtick.major.pad": 6,
    "ytick.major.pad": 6,
    "legend.frameon": False,
    "savefig.dpi": 200,
    "savefig.facecolor": SURFACE,
})

LINE_STYLE = dict(linewidth=2, solid_capstyle="round", solid_joinstyle="round",
                  marker="o", markersize=8, markeredgecolor=SURFACE,
                  markeredgewidth=2, zorder=3)


def style_axes(ax):
    """Recessive chrome: horizontal hairline grid, baseline only."""
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.grid(axis="y", color=GRIDLINE, linewidth=0.8, linestyle="-")
    ax.set_axisbelow(True)


def add_header(fig, title, subtitle):
    fig.text(0.02, 0.97, title, fontsize=14, fontweight="semibold",
             color=TEXT_PRIMARY, ha="left", va="top")
    fig.text(0.02, 0.905, subtitle, fontsize=10, color=TEXT_SECONDARY,
             ha="left", va="top")


def add_legend(ax, by_limit):
    """Legend with plain solid-line keys (the marker's white ring would make
    the key look dashed)."""
    handles = [Line2D([0], [0], color=color, linewidth=2.5, solid_capstyle="round")
               for color in SERIES_COLORS[:len(by_limit)]]
    labels = [f"N = {fmt_limit(limit)}" for limit in by_limit]
    ax.legend(handles, labels, loc="upper left", ncols=len(by_limit),
              bbox_to_anchor=(0, 1.08), handlelength=1.4, columnspacing=1.8)


def fmt_ms(v):
    return f"{v:,.1f} ms" if v < 10 else f"{v:,.0f} ms"


def fmt_limit(n):
    return f"{n:,}"


def label_line_ends(ax, points, min_gap_frac=0.06):
    """Write each series' end value just right of its last point.

    points: list of (y, text). Labels are placed largest-first and a label is
    skipped if it would overlap one already placed; the legend and the summary
    table still carry every value.
    """
    y_min, y_max = ax.get_ylim()
    min_gap = (y_max - y_min) * min_gap_frac
    placed = []
    x_end = ax.get_xlim()[1]
    for y, text in sorted(points, key=lambda p: -p[0]):
        if any(abs(y - other) < min_gap for other in placed):
            continue
        ax.annotate(text, xy=(x_end, y), xytext=(4, 0), textcoords="offset points",
                    ha="left", va="center", fontsize=9, color=TEXT_PRIMARY,
                    annotation_clip=False)
        placed.append(y)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load_runs(csv_path):
    runs = defaultdict(lambda: {"seq": [], "par": []})
    with open(csv_path, newline="") as f:
        for row in csv.DictReader(f):
            key = (int(row["input_limit"]), int(row["threads"]))
            runs[key]["seq"].append(float(row["sequential_ms"]))
            runs[key]["par"].append(float(row["parallel_ms"]))
    if not runs:
        sys.exit(f"No benchmark rows found in {csv_path}. Run benchmark.exe first.")
    return runs


def summarise(runs):
    """Average each (limit, threads) configuration.

    Speedup is computed from the average times (mean sequential / mean
    parallel) rather than averaging the per-run ratios, which is more stable.
    """
    summary = []
    for (limit, threads), r in sorted(runs.items()):
        seq_avg = sum(r["seq"]) / len(r["seq"])
        par_avg = sum(r["par"]) / len(r["par"])
        speedup = seq_avg / par_avg
        summary.append({
            "input_limit": limit,
            "threads": threads,
            "runs": len(r["par"]),
            "sequential_ms": seq_avg,
            "parallel_ms": par_avg,
            "parallel_min_ms": min(r["par"]),
            "parallel_max_ms": max(r["par"]),
            "speedup": speedup,
            "efficiency_pct": speedup / threads * 100,
        })
    return summary


def series_by_limit(summary):
    by_limit = defaultdict(list)
    for row in summary:
        by_limit[row["input_limit"]].append(row)
    return dict(sorted(by_limit.items()))


# ---------------------------------------------------------------------------
# Graphs
# ---------------------------------------------------------------------------
def plot_speedup(by_limit, thread_ticks, runs_note, out_path):
    fig, ax = plt.subplots(figsize=(8, 5))
    fig.subplots_adjust(left=0.08, right=0.88, top=0.80, bottom=0.12)
    add_header(fig, "Speedup by thread count",
               f"Sequential time ÷ parallel time · {runs_note}")

    max_t = max(thread_ticks)
    ax.plot([1, max_t], [1, max_t], color=REFERENCE, linewidth=1, zorder=2)
    ax.annotate("Ideal (linear)", xy=(max_t, max_t), xytext=(-4, 6),
                textcoords="offset points", ha="right", va="bottom",
                fontsize=9, color=TEXT_SECONDARY)

    ends = []
    for color, (limit, rows) in zip(SERIES_COLORS, by_limit.items()):
        xs = [r["threads"] for r in rows]
        ys = [r["speedup"] for r in rows]
        ax.plot(xs, ys, color=color, **LINE_STYLE)
        ends.append((ys[-1], f"{ys[-1]:.1f}×"))

    style_axes(ax)
    ax.set_xticks(thread_ticks)
    ax.set_xlim(0.5, max_t + 0.5)
    ax.set_ylim(0, max_t + 1)
    ax.set_xlabel("Threads")
    ax.set_ylabel("Speedup (×)")
    add_legend(ax, by_limit)
    label_line_ends(ax, ends)
    fig.savefig(out_path)
    plt.close(fig)


def plot_efficiency(by_limit, thread_ticks, runs_note, out_path):
    fig, ax = plt.subplots(figsize=(8, 5))
    fig.subplots_adjust(left=0.08, right=0.88, top=0.80, bottom=0.12)
    add_header(fig, "Parallel efficiency by thread count",
               f"Speedup ÷ threads × 100 · {runs_note}")

    ax.axhline(100, color=REFERENCE, linewidth=1, zorder=2)
    ax.annotate("Ideal (100%)", xy=(max(thread_ticks), 100), xytext=(-4, 6),
                textcoords="offset points", ha="right", va="bottom",
                fontsize=9, color=TEXT_SECONDARY)

    ends = []
    for color, (limit, rows) in zip(SERIES_COLORS, by_limit.items()):
        xs = [r["threads"] for r in rows]
        ys = [r["efficiency_pct"] for r in rows]
        ax.plot(xs, ys, color=color, **LINE_STYLE)
        ends.append((ys[-1], f"{ys[-1]:.0f}%"))

    style_axes(ax)
    ax.set_xticks(thread_ticks)
    ax.set_xlim(0.5, max(thread_ticks) + 0.5)
    top = max(120, max(r["efficiency_pct"] for rows in by_limit.values() for r in rows) + 10)
    ax.set_ylim(0, top)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_xlabel("Threads")
    ax.set_ylabel("Efficiency")
    add_legend(ax, by_limit)
    label_line_ends(ax, ends)
    fig.savefig(out_path)
    plt.close(fig)


def plot_execution_time(by_limit, thread_ticks, runs_note, out_path):
    """Small multiples: each input size gets its own y-scale."""
    n = len(by_limit)
    fig, axes = plt.subplots(1, n, figsize=(4.2 * n, 4.6), squeeze=False)
    axes = axes[0]
    fig.subplots_adjust(left=0.06, right=0.95, top=0.74, bottom=0.14, wspace=0.42)
    add_header(fig, "Execution time by thread count",
               f"Line: mean parallel time · band: fastest–slowest run · "
               f"grey line: mean sequential time · {runs_note}")

    for ax, color, (limit, rows) in zip(axes, SERIES_COLORS, by_limit.items()):
        xs = [r["threads"] for r in rows]
        par = [r["parallel_ms"] for r in rows]
        lo = [r["parallel_min_ms"] for r in rows]
        hi = [r["parallel_max_ms"] for r in rows]
        seq = sum(r["sequential_ms"] for r in rows) / len(rows)

        ax.fill_between(xs, lo, hi, color=color, alpha=0.12, linewidth=0, zorder=1)
        ax.axhline(seq, color=REFERENCE, linewidth=1, zorder=2)
        ax.plot(xs, par, color=color, **LINE_STYLE)

        style_axes(ax)
        ax.set_title(f"N = {fmt_limit(limit)}", loc="left", fontsize=11,
                     fontweight="semibold", color=TEXT_PRIMARY, pad=22)
        ax.set_xticks(thread_ticks)
        ax.set_xlim(0.5, max(thread_ticks) + 0.5)
        ax.set_ylim(0, max(max(hi), seq) * 1.15)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 5, 10]))
        ax.set_xlabel("Threads")
        ax.set_ylabel("Time (ms)")

        ax.annotate(f"Sequential {fmt_ms(seq)}", xy=(max(thread_ticks), seq),
                    xytext=(0, 5), textcoords="offset points", ha="right",
                    va="bottom", fontsize=9, color=TEXT_SECONDARY)
        ax.annotate(fmt_ms(par[-1]), xy=(xs[-1], par[-1]), xytext=(0, -14),
                    textcoords="offset points", ha="center", va="top",
                    fontsize=9, color=TEXT_PRIMARY)

    fig.savefig(out_path)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Table view
# ---------------------------------------------------------------------------
SUMMARY_FIELDS = ["input_limit", "threads", "runs", "sequential_ms", "parallel_ms",
                  "parallel_min_ms", "parallel_max_ms", "speedup", "efficiency_pct"]


def write_summary(summary, csv_path, md_path):
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for row in summary:
            writer.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v)
                             for k, v in row.items()})

    lines = [
        "| Input limit | Threads | Sequential (ms) | Parallel (ms) | Speedup | Efficiency |",
        "|------------:|--------:|----------------:|--------------:|--------:|-----------:|",
    ]
    for r in summary:
        lines.append(
            f"| {fmt_limit(r['input_limit'])} | {r['threads']} "
            f"| {r['sequential_ms']:,.2f} | {r['parallel_ms']:,.2f} "
            f"| {r['speedup']:.2f}× | {r['efficiency_pct']:.1f}% |"
        )
    md_path.write_text(
        "# Benchmark summary\n\n"
        f"Mean of {summary[0]['runs']} runs per configuration. "
        "Speedup = mean sequential time ÷ mean parallel time.\n\n"
        + "\n".join(lines) + "\n",
        encoding="utf-8",
    )


def main():
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results/benchmark_results.csv")
    if not csv_path.exists():
        sys.exit(f"{csv_path} not found. Run benchmark.exe from the project root first.")
    out_dir = csv_path.parent

    summary = summarise(load_runs(csv_path))
    by_limit = series_by_limit(summary)
    if len(by_limit) > len(SERIES_COLORS):
        sys.exit(f"At most {len(SERIES_COLORS)} input sizes can be plotted "
                 f"(found {len(by_limit)}).")

    thread_ticks = sorted({r["threads"] for r in summary})
    run_counts = {r["runs"] for r in summary}
    runs_note = (f"mean of {run_counts.pop()} runs" if len(run_counts) == 1
                 else "mean of all runs")

    plot_execution_time(by_limit, thread_ticks, runs_note, out_dir / "execution_time.png")
    plot_speedup(by_limit, thread_ticks, runs_note, out_dir / "speedup.png")
    plot_efficiency(by_limit, thread_ticks, runs_note, out_dir / "efficiency.png")
    write_summary(summary, out_dir / "benchmark_summary.csv", out_dir / "benchmark_summary.md")

    for name in ("execution_time.png", "speedup.png", "efficiency.png",
                 "benchmark_summary.csv", "benchmark_summary.md"):
        print(f"Wrote {out_dir / name}")


if __name__ == "__main__":
    main()
