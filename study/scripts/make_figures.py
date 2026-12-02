#!/usr/bin/env python3
"""
Makes the six report figures and plotted_values.csv (every plotted number).

Reads data/results_all.csv and data/visualizer/*.txt.
Writes PNG + PDF per figure and plotted_values.csv into figures/.

Example:
    python3 scripts/make_figures.py
"""
import csv
import textwrap
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

PROJECT_DIR = Path(__file__).resolve().parent.parent
RESULTS_CSV = PROJECT_DIR / "data/results_all.csv"
VISUALIZER_DIR = PROJECT_DIR / "data/visualizer"
OUTPUT_DIR = PROJECT_DIR / "figures"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

COLORS = {"HTM": "#257de0", "RS": "#f47230", "CHATS": "#00b894", "PCL": "#6a4ce2",
          "SGL": "#555555", "GL": "#a8a8a8", "CHATS_NOFWD": "#008a17",
          "CHATS_NOPRIO": "#ee7fac", "CHATS_R6": "#f2a600", "STRICT": "#008a17",
          "OVF1": "#ec4647", "HTM_L1S": "#257de0", "OVF1_L1S": "#ec4647"}
LEGEND_NAMES = {"HTM": "HTM (requester-wins)", "RS": "RS (requester-stalls)", "CHATS": "CHATS",
                "PCL": "PCL (per-cluster locks)", "SGL": "SGL (single global lock)",
                "GL": "GL (lock via HTM fallback)"}
TEXT_COLOR = "#222222"
GRID_COLOR = "#e3e3e3"
FIGURE_WIDTH = 6.5  # inches
HATCH = "////"

plt.rcParams.update({
    "font.family": "sans-serif", "font.size": 10, "axes.titlesize": 10,
    "axes.labelsize": 10, "xtick.labelsize": 9, "ytick.labelsize": 9,
    "legend.fontsize": 8.5, "text.color": TEXT_COLOR, "axes.labelcolor": TEXT_COLOR,
    "xtick.color": TEXT_COLOR, "ytick.color": TEXT_COLOR, "axes.edgecolor": "#888888",
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID_COLOR, "grid.linewidth": 0.6,
    "axes.axisbelow": True, "lines.linewidth": 1.5, "lines.markersize": 6.5,
    "hatch.linewidth": 0.8, "figure.facecolor": "white", "axes.facecolor": "white",
})


def load_valid_runs():
    with open(RESULTS_CSV) as csv_file:
        return [row for row in csv.DictReader(csv_file)
                if row["status"] == "PASS" and row["exitroi"] == "1" and row["visualizer"] == "0"
                and row["isocheck"] in ("0", "False", "")]


# first row wins per seed
RUNS = {}
for row in load_valid_runs():
    key = (row["bench"], row["size"], row["config"], int(row["ncpus"]), int(row["seed"]))
    RUNS.setdefault(key, row)


def run_times(bench, size, config, ncpus):
    return [float(row["sim_ms"]) for key, row in sorted(RUNS.items())
            if key[:4] == (bench, size, config, ncpus)]


def time_stats(bench, size, config, ncpus):
    times = run_times(bench, size, config, ncpus)
    if not times:
        return None
    return sum(times) / len(times), min(times), max(times), len(times)


plotted_values = []


def record(figure, bench, size, config, ncpus, stats, quantity="sim_ms"):
    mean, low, high, num_seeds = stats
    plotted_values.append([figure, bench, size, config, ncpus, quantity,
                           round(mean, 4), round(low, 4), round(high, 4), num_seeds])


def speedup_stats(figure, bench, size, config, ncpus, sequential_bench=None):
    """(mean, min, max, seeds) of speedup over the 1-core SEQ run."""
    sequential = time_stats(sequential_bench or bench, size, "SEQ", 1)
    stats = time_stats(bench, size, config, ncpus)
    if stats is None or sequential is None:
        return None
    mean, low, high, num_seeds = stats
    speedups = (sequential[0] / mean, sequential[0] / high, sequential[0] / low, num_seeds)
    record(figure, bench, size, config, ncpus, speedups,
           "speedup_vs_SEQ(mean SEQ=%.3f ms)" % sequential[0])
    return speedups


def save_figure(fig, name):
    for extension in ("png", "pdf"):
        fig.savefig(OUTPUT_DIR / f"{name}.{extension}", dpi=300)
    plt.close(fig)


def add_title(fig, text, width=78):
    wrapped = "\n".join(textwrap.wrap(text, width, break_on_hyphens=False))
    fig.suptitle(wrapped, fontsize=10, fontweight="bold", x=0.01, ha="left", y=0.995, va="top")


def draw_bar(ax, x, stats, color, width, hatch=None, **bar_kwargs):
    mean, low, high, num_seeds = stats
    if not hasattr(ax, "bar_tops"):
        ax.bar_tops = []
    ax.bar_tops.append((x, max(mean, high), mean))
    ax.bar(x, mean, width, color=color, edgecolor=TEXT_COLOR if hatch else "white",
           linewidth=0.4 if hatch else 0.0, hatch=hatch, **bar_kwargs)
    if num_seeds > 1:
        ax.plot([x, x], [low, high], color=TEXT_COLOR, lw=0.9, zorder=4)
        for end in (low, high):
            ax.plot([x - width * 0.25, x + width * 0.25], [end, end], color=TEXT_COLOR, lw=0.9, zorder=4)


def label_bars(ax, skip=lambda x, mean: False):
    for x, top, mean in ax.bar_tops:
        if not skip(x, mean):
            ax.text(x, top + ax.get_ylim()[1] * 0.012, f"{mean:.1f}", ha="center", va="bottom", fontsize=6.5,
                    bbox=dict(fc="white", ec="none", pad=0.6, alpha=0.8), zorder=6)


def legend_handles(configs):
    return [Patch(facecolor=COLORS[config], edgecolor="none", label=LEGEND_NAMES.get(config, config))
            for config in configs]


def plot_speedup_at_16_cores():
    benches = ["kmeans-l", "kmeans-h", "vacation-l", "vacation-h"]
    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, 4.0))
    bar_width, group_spacing, x = 0.8, 1.6, 0.0
    group_centers = []
    for bench in benches:
        is_kmeans = bench.startswith("kmeans")
        # (config, bench to run, SEQ baseline bench); None = gap
        slots = [("SGL", bench, None)]
        if is_kmeans:
            slots.append(("PCL", bench, None))
        slots += [(config, bench, None) for config in ("HTM", "RS", "CHATS")]
        if is_kmeans:
            queuesync_bench = bench.replace("kmeans", "kmeans-qs")
            slots.append((None, None, None))
            slots += [(config, queuesync_bench, bench) for config in ("HTM", "RS", "CHATS")]

        group_start = x
        for config, run_bench, sequential_bench in slots:
            if config is not None:
                speedups = speedup_stats("fig1", run_bench, "medium", config, 16,
                                         sequential_bench=sequential_bench)
                if speedups:
                    draw_bar(ax, x, speedups, COLORS[config], bar_width * 0.9,
                             hatch=HATCH if sequential_bench else None)
            x += bar_width
        group_centers.append((group_start + x - bar_width) / 2)
        x += group_spacing - bar_width

    ax.axhline(1.0, color="black", ls="--", lw=1.1)
    ax.text(1.005, 1.0, "SEQ\n1.0×", transform=ax.get_yaxis_transform(), va="center", ha="left", fontsize=7.5)
    ax.set_xticks(group_centers)
    ax.set_xticklabels(benches)
    ax.set_ylabel("Speedup over sequential (×)")
    ax.set_xlabel("Medium input, 16 cores")
    ax.set_ylim(0, ax.get_ylim()[1] * 1.08)
    handles = legend_handles(["SGL", "PCL", "HTM", "RS", "CHATS"])
    handles.append(Patch(facecolor="white", edgecolor=TEXT_COLOR, hatch=HATCH, label="with CAS counter (queuesync)"))
    fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False)

    # indices are bars sorted by x
    sorted_x = sorted(top[0] for top in ax.bar_tops)
    label_bars(ax, skip=lambda x, mean: x < sorted_x[8] or mean < 1.5 or x in (sorted_x[18], sorted_x[22]))
    add_title(fig, "HTM scales about 13× over sequential on read-heavy vacation, while fine-grained PCL matches or beats HTM on kmeans")
    fig.tight_layout(rect=(0, 0.11, 1, 1))
    save_figure(fig, "fig1_speedup16")


# (csv column, label, color)
CYCLE_BREAKDOWN = [("pct_useful", "Useful", "#4a4a4a"), ("pct_aborted", "Aborted", "#ec4647"),
                   ("pct_wait", "Waiting for lock", "#f2a600"), ("pct_stalled", "Stalled", "#6a4ce2"),
                   ("pct_inlock", "In lock", "#8b5a2b"), ("pct_barrier", "Barrier", "#c8c8c8")]
DARK_SEGMENT_COLORS = ("#4a4a4a", "#ec4647", "#6a4ce2", "#8b5a2b")  # white text


def plot_kmeans_h_scaling():
    fig, (scaling_ax, breakdown_ax) = plt.subplots(1, 2, figsize=(FIGURE_WIDTH, 3.3),
                                                   gridspec_kw={"width_ratios": [1.15, 1]})

    # (a) scaling
    core_counts = [1, 2, 4, 8, 16]
    markers = {"SGL": "s", "PCL": "D", "HTM": "o", "RS": "^", "CHATS": "v"}
    for config in ["SGL", "PCL", "HTM", "RS", "CHATS"]:
        cores, means, below, above = [], [], [], []
        for ncpus in core_counts:
            stats = time_stats("kmeans-h", "medium", config, ncpus)
            if stats:
                record("fig2a", "kmeans-h", "medium", config, ncpus, stats)
                cores.append(ncpus)
                means.append(stats[0])
                below.append(stats[0] - stats[1])
                above.append(stats[2] - stats[0])
        scaling_ax.errorbar(cores, means, yerr=[below, above], color=COLORS[config], marker=markers[config],
                            ms=6.5, lw=0 if config == "SGL" else 1.5,  # SGL markers only
                            mec="white", mew=0.5, elinewidth=0.8, capsize=2,
                            ecolor=TEXT_COLOR, label=LEGEND_NAMES[config].split(" (")[0])
    scaling_ax.set_xscale("log", base=2)
    scaling_ax.set_xticks(core_counts)
    scaling_ax.set_xticklabels(core_counts)
    scaling_ax.minorticks_off()
    scaling_ax.set_yscale("log", base=2)
    scaling_ax.set_yticks([1, 2, 4, 8, 16, 32])
    scaling_ax.set_yticklabels([1, 2, 4, 8, 16, 32])
    scaling_ax.set_ylim(1, 90)
    scaling_ax.set_xlabel("Cores")
    scaling_ax.set_ylabel("Simulated time (ms)")
    scaling_ax.set_title("(a) kmeans-h, medium input", fontsize=9, loc="left")
    scaling_ax.legend(frameon=False, loc="upper center", ncol=3, fontsize=8, columnspacing=1.0, handlelength=1.6)

    # (b) cycle breakdown
    configs = ["HTM", "RS", "CHATS"]
    for row_index, config in enumerate(configs):
        seed_0_runs = [row for key, row in sorted(RUNS.items())
                       if key[:4] == ("kmeans-h", "medium", config, 16) and key[4] == 0]
        run = seed_0_runs[0]
        left = 0.0
        for column, label, color in CYCLE_BREAKDOWN:
            percent = float(run[column])
            plotted_values.append(["fig2b", "kmeans-h", "medium", config, 16, column, percent, percent, percent, 1])
            breakdown_ax.barh(row_index, percent, 0.62, left=left, color=color, edgecolor="white", linewidth=0.6)
            if percent >= 5:
                breakdown_ax.text(left + percent / 2, row_index, f"{percent:.0f}%", ha="center", va="center",
                                  fontsize=8, color="white" if color in DARK_SEGMENT_COLORS else TEXT_COLOR)
            left += percent
    breakdown_ax.set_yticks(range(3))
    breakdown_ax.set_yticklabels(configs)
    breakdown_ax.invert_yaxis()
    breakdown_ax.set_xlim(0, 100)
    breakdown_ax.set_xlabel("Share of cycles, 16 cores (%, seed 0)")
    breakdown_ax.grid(False)
    breakdown_ax.set_title("(b) cycle breakdown, kmeans-h", fontsize=9, loc="left")
    breakdown_ax.spines["left"].set_visible(False)
    breakdown_ax.tick_params(axis="y", length=0)

    fig.legend(handles=[Patch(color=color, label=label) for _, label, color in CYCLE_BREAKDOWN],
               loc="lower center", bbox_to_anchor=(0.5, 0.075), ncol=6, frameon=False, fontsize=8,
               handlelength=1.2, columnspacing=1.0)
    add_title(fig, "Baseline HTM collapses past 8 cores on kmeans-h as fallback-lock wait overtakes useful work")
    fig.text(0.01, 0.005, "PCL and SGL are omitted from (b): the breakdown cannot see time spent spinning on their locks.\n"
             "Whiskers in (a): min–max over seeds; SGL has runs at 1 and 16 cores only.", fontsize=7, va="bottom", ha="left")
    fig.tight_layout(rect=(0, 0.15, 1, 1))
    save_figure(fig, "fig2_kmeansh_scaling")


def plot_chats_on_vacation():
    configs = ["HTM", "RS", "CHATS", "CHATS_NOPRIO", "CHATS_R6", "CHATS_NOFWD"]
    two_line_names = {"CHATS_NOPRIO": "CHATS_\nNOPRIO", "CHATS_R6": "CHATS_\nR6", "CHATS_NOFWD": "CHATS_\nNOFWD"}
    benches = ["vacation-l", "vacation-h"]
    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, 3.5))
    bar_width = 0.8
    x = 0.0
    group_centers, tick_positions, tick_labels = [], [], []

    # NOFWD run is filtered out above
    nofwd_time = None
    with open(RESULTS_CSV) as csv_file:
        for row in csv.DictReader(csv_file):
            if row["config"] == "CHATS_NOFWD" and row["bench"] == "vacation-l" and row["status"] == "PASS":
                nofwd_time = float(row["sim_ms"])

    for bench in benches:
        group_start = x
        for config in configs:
            if config == "CHATS_NOFWD":
                stats = (nofwd_time, nofwd_time, nofwd_time, 1) if bench == "vacation-l" else None
            else:
                stats = time_stats(bench, "medium", config, 8)
            if stats:
                record("fig3", bench, "medium", config, 8, stats)
                draw_bar(ax, x, stats, COLORS[config], bar_width * 0.85,
                         hatch=HATCH if config == "CHATS_NOFWD" else None)
                ax.text(x, stats[2] + 0.06, f"{stats[0]:.2f}", ha="center", va="bottom", fontsize=7)
                # align "n="
                name = two_line_names.get(config, config)
                padding = "\n" if "\n" not in name else ""
                tick_positions.append(x)
                tick_labels.append(f"{name}\n{padding}n={stats[3]}")
            x += bar_width
        group_centers.append((group_start + x - bar_width) / 2)
        x += 0.8
    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_labels, fontsize=7)
    ax.tick_params(axis="x", length=0)
    for center, bench in zip(group_centers, benches):
        ax.text(center, -0.30, bench + " (medium, 8 cores)", transform=ax.get_xaxis_transform(),
                ha="center", fontsize=9)
    ax.set_ylabel("Simulated time (ms)")
    ax.set_ylim(0, ax.get_ylim()[1] * 1.08)
    add_title(fig, "Disabling forwarding (CHATS_NOFWD) eliminates CHATS's slowdown on vacation-l")
    fig.text(0.01, 0.005, "Hatched: CHATS_NOFWD, single run, recorded with the visualizer on (vacation-l only).\n"
             "Bars: mean over seeds; whiskers: min–max; n = number of seeds.", fontsize=7, va="bottom")
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    save_figure(fig, "fig3_chats_vacation")


# trace character colors
STATE_COLORS = {"$": "#257de0", "C": "#ec4647", "S": "#f2a600", "+": "#c8c8c8", "%": "#f0f0f0",
                "x": "#6a4ce2", "X": "#6a4ce2", "c": "#6a4ce2", "r": "#6a4ce2", "L": "#000000"}
NUM_TRACE_CPUS = 8


def read_timeline(trace_path):
    """Return (runs, end_cycle); runs[cpu] = [(start, length, state)]."""
    runs = [[] for _ in range(NUM_TRACE_CPUS)]
    current_state = [None] * NUM_TRACE_CPUS
    start_cycle = [0] * NUM_TRACE_CPUS
    last_cycle = 0
    for line in open(trace_path):
        fields = line.split()
        if len(fields) < 10:
            continue
        cycle = int(fields[9])
        last_cycle = cycle
        for cpu in range(NUM_TRACE_CPUS):
            if fields[cpu] != current_state[cpu]:
                if current_state[cpu] is not None:
                    runs[cpu].append((start_cycle[cpu], cycle - start_cycle[cpu], current_state[cpu]))
                current_state[cpu], start_cycle[cpu] = fields[cpu], cycle
    for cpu in range(NUM_TRACE_CPUS):
        if current_state[cpu] is not None:
            runs[cpu].append((start_cycle[cpu], last_cycle - start_cycle[cpu], current_state[cpu]))
    return runs, last_cycle


def plot_chats_timeline():
    fig, timeline_axes = plt.subplots(2, 1, figsize=(FIGURE_WIDTH, 4.4), sharex=True)
    traces = [("CHATS (R_try=6): visualizer run", VISUALIZER_DIR / "vis_chats_Rtry6.txt"),
              ("CHATS_NOFWD: visualizer run", VISUALIZER_DIR / "vis_chats_nofwd.txt")]
    for ax, (label, trace_path) in zip(timeline_axes, traces):
        runs, end_cycle = read_timeline(trace_path)
        for cpu, cpu_runs in enumerate(runs):
            segments_by_state = defaultdict(list)
            for start, length, state in cpu_runs:
                segments_by_state[state].append((start / 1e6, length / 1e6))
            for state, segments in segments_by_state.items():
                ax.broken_barh(segments, (cpu - 0.4, 0.8), facecolors=STATE_COLORS[state], edgecolor="none")
        ax.set_ylim(7.5, -0.5)
        ax.set_yticks(range(NUM_TRACE_CPUS))
        ax.set_yticklabels([f"CPU{cpu}" for cpu in range(NUM_TRACE_CPUS)], fontsize=8)
        ax.grid(False)
        ax.set_title(label + f" (ends at {end_cycle/1e6:.2f}M cycles)", fontsize=9, loc="left")
        ax.spines["left"].set_visible(False)
        ax.tick_params(axis="y", length=0)
        ax.axvline(0, color="#888888", lw=0.5)
        plotted_values.append(["fig4", label, "medium", "-", 8, "end_cycles", end_cycle, end_cycle, end_cycle, 1])

    # long commit freeze
    runs, _ = read_timeline(VISUALIZER_DIR / "vis_chats_Rtry6.txt")
    long_commits = [(start, start + length) for start, length, state in runs[0] if state == "C" and length > 1e6]
    commit_start, commit_end = long_commits[0]
    middle = (commit_start + commit_end) / 2e6
    timeline_axes[0].annotate(f"CPU0 waiting to commit, {(commit_end - commit_start)/1e6:.1f}M cycles",
                              xy=(middle, 0), xytext=(middle, 0),
                              fontsize=8, ha="center", va="center", color="black", fontweight="bold")
    timeline_axes[0].text(7.0, 4.5, "other CPUs wait at barrier", fontsize=8, ha="center", va="center",
                          bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#888888", lw=0.5))
    timeline_axes[1].set_xlabel("Simulated cycles (millions)")
    plotted_values.append(["fig4", "CPU0 commit stall", "medium", "CHATS_R6", 8, "C start/end cycles",
                           commit_start, commit_start, commit_end, 1])

    state_names = {"$": "transaction", "C": "committing", "S": "speculating on forwarded data",
                   "+": "barrier", "%": "non-transactional", "x": "aborting / lock wait", "L": "holds fallback lock"}
    handles = [Patch(facecolor=STATE_COLORS[state], edgecolor="#999999", linewidth=0.5, label=name)
               for state, name in state_names.items()]
    fig.legend(handles=handles, loc="lower center", ncol=4, frameon=False, fontsize=8, handlelength=1.2)
    add_title(fig, "One 4.9M-cycle consumer commit freeze strands 7 cores at the barrier until the last active transaction commits")
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    save_figure(fig, "fig4_chats_timeline")


def plot_capacity_aborts():
    fig, (kmeans_ax, vacation_ax) = plt.subplots(1, 2, figsize=(FIGURE_WIDTH, 3.7),
                                                 gridspec_kw={"width_ratios": [1, 1.25]})
    bar_width = 0.8

    # (a) kmeans-h
    configs = ["STRICT", "HTM", "OVF1"]
    x = 0.0
    group_centers = []
    for ncpus in (8, 16):
        group_start = x
        for config in configs:
            stats = time_stats("kmeans-h", "medium", config, ncpus)
            record("fig5a", "kmeans-h", "medium", config, ncpus, stats)
            draw_bar(kmeans_ax, x, stats, COLORS[config], bar_width * 0.85)
            x += bar_width
        group_centers.append((group_start + x - bar_width) / 2)
        x += 0.6
    kmeans_ax.set_xticks(group_centers)
    kmeans_ax.set_xticklabels(["8 cores", "16 cores"])
    kmeans_ax.set_ylabel("Simulated time (ms)")
    kmeans_ax.set_title("(a) kmeans-h, medium", fontsize=9, loc="left")
    kmeans_ax.legend(handles=[Patch(color=COLORS[config], label=config) for config in configs],
                     frameon=False, loc="upper left", ncol=3, fontsize=8, columnspacing=1.0, handlelength=1.2)
    kmeans_ax.set_ylim(0, kmeans_ax.get_ylim()[1] * 1.3)

    # (b) vacation
    vacation_configs = ["HTM", "OVF1", "HTM_L1S", "OVF1_L1S"]
    x = 0.0
    group_centers = []
    for bench in ("vacation-l", "vacation-h"):
        group_start = x
        for config in vacation_configs:
            stats = time_stats(bench, "medium", config, 16)
            record("fig5b", bench, "medium", config, 16, stats)
            hatch = HATCH if config.endswith("L1S") else None
            draw_bar(vacation_ax, x, stats, COLORS[config], bar_width * 0.85, hatch=hatch)
            capacity_aborts = int(RUNS[(bench, "medium", config, 16, 0)]["aborts_capacity"])
            plotted_values.append(["fig5b", bench, "medium", config, 16, "aborts_capacity(seed0)",
                                   capacity_aborts, capacity_aborts, capacity_aborts, 1])
            vacation_ax.text(x, stats[2] + 0.04, f"cap={capacity_aborts}", ha="center", va="bottom",
                             fontsize=6.5, rotation=90)
            x += bar_width
        group_centers.append((group_start + x - bar_width) / 2)
        x += 0.6
    vacation_ax.set_xticks(group_centers)
    vacation_ax.set_xticklabels(["vacation-l", "vacation-h"])
    vacation_ax.set_ylabel("Simulated time (ms)")
    vacation_ax.set_title("(b) vacation, medium, 16 cores", fontsize=9, loc="left")
    vacation_ax.set_ylim(0, vacation_ax.get_ylim()[1] * 1.7)
    handles = [Patch(facecolor=COLORS[config], edgecolor=TEXT_COLOR if config.endswith("L1S") else "none",
                     hatch=HATCH if config.endswith("L1S") else None, label=config)
               for config in vacation_configs]
    vacation_ax.legend(handles=handles, frameon=False, loc="upper left", ncol=2, fontsize=8)
    add_title(fig, "Capacity aborts stay near zero even at 128 KiB L1, while OVF1 reproducibly slows kmeans-h by 10–12% at 8 cores")
    fig.text(0.01, 0.005, "Whiskers: min–max over seeds (single-seed bars have none). cap = aborts_capacity of the seed-0 run.", fontsize=7)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    save_figure(fig, "fig5_capacity")


def plot_problem_size():
    fig, axes = plt.subplots(1, 2, figsize=(FIGURE_WIDTH, 3.7))
    configs = ["SGL", "HTM", "RS", "CHATS"]
    bar_width = 0.8
    for ax, bench in zip(axes, ["kmeans-h", "vacation-l"]):
        x = 0.0
        group_centers = []
        for size in ("medium", "small"):
            group_start = x
            for config in configs:
                speedups = speedup_stats("fig6", bench, size, config, 16)
                draw_bar(ax, x, speedups, COLORS[config], bar_width * 0.85, hatch=HATCH if size == "small" else None)
                x += bar_width
            group_centers.append((group_start + x - bar_width) / 2)
            x += 0.7
        ax.set_xticks(group_centers)
        ax.set_xticklabels(["medium input", "small input"])
        ax.axhline(1.0, color="black", ls="--", lw=1.0)
        ax.set_title(bench + " (16 cores)", fontsize=9, loc="left")
        ax.set_ylim(0, ax.get_ylim()[1] * 1.1)
        label_bars(ax, skip=lambda x, mean: mean < 1.5)
    axes[0].set_ylabel("Speedup over sequential (×)\n(same input size)")
    handles = [Patch(facecolor=COLORS[config], label=config) for config in configs] + \
              [Patch(facecolor="white", edgecolor=TEXT_COLOR, hatch=HATCH, label="small input"),
               Line2D([], [], color="black", ls="--", label="SEQ = 1.0×")]
    fig.legend(handles=handles, loc="lower center", ncol=6, frameon=False, fontsize=8, handlelength=1.4)
    add_title(fig, "Small kmeans-h breaks RS (50% aborted, likely from higher arrival rates), while CHATS forwarding still scales to about 8×")
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    save_figure(fig, "fig6_problem_size")


if __name__ == "__main__":
    for make_figure in (plot_speedup_at_16_cores, plot_kmeans_h_scaling, plot_chats_on_vacation,
                        plot_chats_timeline, plot_capacity_aborts, plot_problem_size):
        make_figure()
    header = ["figure", "bench", "size", "config", "ncpus", "quantity", "mean", "min", "max", "n"]
    with open(OUTPUT_DIR / "plotted_values.csv", "w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(header)
        writer.writerows(plotted_values)
    print("\t".join(header))
    for values in plotted_values:
        print("\t".join(map(str, values)))
