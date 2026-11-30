#!/usr/bin/env python3
"""
Build the per-run results table (CSV) from the gem5 run folders.

Input:  data/validation.csv (run index) and each PASS/EXPECTED/KNOWN run's
        stats.txt, launch_script.rcS and simulate.info under --results.
Output: data/results_all.csv, or --out.

Example:
    python3 scripts/extract_results.py --out results_all.csv
"""
import argparse
import csv
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = PROJECT_DIR.parent
VALIDATION_CSV = PROJECT_DIR / "data" / "validation.csv"
DEFAULT_OUTPUT = PROJECT_DIR / "data" / "results_all.csv"
DEFAULT_RESULTS_DIR = REPO_DIR / "results"

USABLE_STATUSES = ("PASS", "EXPECTED", "KNOWN")

# cycle region -> pct_* column (unlisted = other)
REGION_TO_PCT_GROUP = {
    "DEFAULT": "useful",
    "TRANSACTIONAL_COMMITTED": "useful",
    "TRANSACTIONAL_SPECULATING": "useful",
    "COMMITTING": "useful",
    "TRANSACTIONAL_ABORTED": "aborted",
    "ABORTING": "aborted",
    "ABORT_HANDLER": "aborted",
    "WAITFORRETRY_SIZE": "wait",
    "WAITFORRETRY_THRESHOLD": "wait",
    "STALLED_ABORTED": "stalled",
    "STALLED_COMMITTED": "stalled",
    "HASLOCK": "inlock",
    "BARRIER": "barrier",
}
PCT_GROUPS = ["useful", "aborted", "wait", "stalled", "inlock", "barrier", "other"]

# abort cause -> aborts_* column (unlisted = other)
ABORT_CAUSE_TO_COLUMN = {
    "memory_conflict": "conflict",
    "memory_conflict_staledata": "conflict",
    "memory_conflict_power": "conflict",
    "memory_conflict_falsesharing": "conflict",
    "lsq_conflict": "conflict",
    "transaction_size": "capacity",
    "transaction_size_rset": "capacity",
    "transaction_size_wset": "capacity",
    "transaction_size_l1priv": "capacity",
    "transaction_size_llc": "capacity",
    "transaction_size_wrongcache": "capacity",
    "explicit_fallbacklock": "fallbacklock",
    "memory_conflict_fallbacklock": "fallbacklock",
    "spec_validation_failure": "validation",
}
ABORT_COLUMN_GROUPS = ["conflict", "capacity", "fallbacklock", "validation", "other"]

CSV_COLUMNS = (
    ["bench", "config", "ncpus", "seed", "sim_ms", "host_min", "sim_insts"]
    + ["pct_" + group for group in PCT_GROUPS]
    + ["commits", "fl_acq"]
    + ["aborts_" + group for group in ABORT_COLUMN_GROUPS]
    + ["aborts_total", "fwd_consumers", "fwd_consumer_commits", "fwd_commit_rate",
       "batch", "speedup_vs_seq", "speedup_vs_gl", "speedup_vs_sgl",
       "size", "isocheck", "exitroi", "status", "bench_args", "visualizer"]
)


def parse_stats(stats_path):
    stats = {}
    with open(stats_path, errors="replace") as stats_file:
        for line in stats_file:
            fields = line.split()
            if len(fields) < 2 or fields[0].startswith(("-", "#")):
                continue
            try:
                stats[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return stats


def sum_over_cpus(stats, stat_name, suffix):
    key_ending = ".xact_mgr.%s::%s" % (stat_name, suffix)
    return sum(value for key, value in stats.items() if key.endswith(key_ending))


def percent_by_group(stats):
    cycles_by_region = {}
    for key, value in stats.items():
        if key.startswith("system.htm.cyclesInRegion::"):
            cycles_by_region[key.split("::")[1]] = value
    total_cycles = cycles_by_region.pop("total", 0) or sum(cycles_by_region.values())

    cycles_by_group = defaultdict(float)
    for region, cycles in cycles_by_region.items():
        cycles_by_group[REGION_TO_PCT_GROUP.get(region, "other")] += cycles

    return {group: 100.0 * cycles_by_group[group] / total_cycles if total_cycles else 0.0
            for group in PCT_GROUPS}


def abort_counts_by_column(stats):
    """Return (aborts per aborts_* group, total aborts)."""
    cause_pattern = re.compile(r"\.xact_mgr\.htm_aborted_tx_xid_cause_(\w+)::samples$")
    causes = set()
    for key in stats:
        match = cause_pattern.search(key)
        if match:
            causes.add(match.group(1))

    aborts_by_group = defaultdict(int)
    total_aborts = 0
    for cause in causes:
        count = int(sum_over_cpus(stats, "htm_aborted_tx_xid_cause_" + cause, "samples"))
        aborts_by_group[ABORT_CAUSE_TO_COLUMN.get(cause, "other")] += count
        total_aborts += count
    return aborts_by_group, total_aborts


def round_sim_ms(sim_seconds):
    # round twice: 6.805 -> 6.8, 1.255 -> 1.25
    return float("%.3g" % round(sim_seconds * 1000, 3))


def read_key_value_file(path):
    values = {}
    if os.path.exists(path):
        with open(path, errors="replace") as info_file:
            for line in info_file:
                if "=" in line:
                    key, value = line.rstrip("\n").split("=", 1)
                    values.setdefault(key, value)
    return values


def read_benchmark_args(run_dir):
    script_path = os.path.join(run_dir, "launch_script.rcS")
    if os.path.exists(script_path):
        with open(script_path, errors="replace") as script_file:
            for line in script_file:
                match = re.match(r"benchmark_options='(.*)'", line.strip())
                if match:
                    return match.group(1)
    return ""


def has_visualizer(run_dir, run_info):
    description = run_info.get("config_description_abbrev", "")
    return int("Visual" in description
               or "Visual" in run_dir
               or "visualizer" in description.lower())


def make_row(index_row, run_dir, stats):
    aborts_by_group, total_aborts = abort_counts_by_column(stats)
    consumers = int(sum_over_cpus(stats, "htm_consumers_tx", "total"))
    consumer_commits = int(sum_over_cpus(stats, "htm_consumers_tx", "commit_m")
                           + sum_over_cpus(stats, "htm_consumers_tx", "commit_nm"))
    run_info = read_key_value_file(os.path.join(run_dir, "simulate.info"))

    row = {
        "bench": index_row["bench"],
        "config": index_row["config"],
        "ncpus": int(index_row["ncpus"]),
        "seed": int(index_row["seed"]),
        "sim_ms": round_sim_ms(stats["simSeconds"]),
        "host_min": round(stats.get("hostSeconds", 0) / 60, 1),
        "sim_insts": int(stats["simInsts"]),
        "commits": int(sum_over_cpus(stats, "htm_committed_tx_xid", "samples")),
        "fl_acq": int(stats.get("system.htm.flAcquisitions", 0)),
        "aborts_total": total_aborts,
        "fwd_consumers": consumers,
        "fwd_consumer_commits": consumer_commits,
        "fwd_commit_rate": round(consumer_commits / consumers, 3) if consumers else "",
        "batch": index_row["batch"],
        "size": index_row["size"],
        "isocheck": index_row["isocheck"],
        "exitroi": index_row["exitroi"],
        "status": index_row["status"],
        "bench_args": read_benchmark_args(run_dir),
        "visualizer": has_visualizer(run_dir, run_info),
        "_sim_ms_full": stats["simSeconds"] * 1000,  # not in CSV
    }
    for group in ABORT_COLUMN_GROUPS:
        row["aborts_" + group] = aborts_by_group[group]
    for group, percent in percent_by_group(stats).items():
        row["pct_" + group] = round(percent, 1)
    return row


def build_rows(results_dir):
    """Return (rows, skipped runs)."""
    rows = []
    skipped = []
    with open(VALIDATION_CSV, newline="") as index_file:
        index_rows = list(csv.DictReader(index_file))

    for index_row in index_rows:
        index_row = {key: (value or "").strip() for key, value in index_row.items()}
        run_label = (index_row["batch"], index_row["bench"], index_row["config"],
                     index_row["ncpus"], index_row["status"])
        run_dir = os.path.join(results_dir, index_row["path"])
        stats_path = os.path.join(run_dir, "stats.txt")

        if index_row["status"] not in USABLE_STATUSES:
            skipped.append(run_label + ("status",))
            continue
        if not os.path.exists(stats_path):
            skipped.append(run_label + ("no stats.txt",))
            continue
        stats = parse_stats(stats_path)
        if "simSeconds" not in stats:
            skipped.append(run_label + ("no simSeconds",))
            continue

        rows.append(make_row(index_row, run_dir, stats))
    return rows, skipped


def add_speedups(rows):
    # references: PASS, exitroi 1, no visualizer
    reference_times = {}
    for row in rows:
        if row["visualizer"] or row["status"] != "PASS" or row["exitroi"] != "1":
            continue
        key = (row["config"], row["bench"], row["size"], row["ncpus"], row["seed"])
        reference_times.setdefault(key, row["_sim_ms_full"])

    for row in rows:
        time = row["_sim_ms_full"]
        bench, size, ncpus = row["bench"], row["size"], row["ncpus"]
        reference_keys = {
            "speedup_vs_seq": ("SEQ", bench, size, 1, 0),
            "speedup_vs_gl": ("GL", bench, size, ncpus, row["seed"]),
            "speedup_vs_sgl": ("SGL", bench, size, ncpus, 0),
        }
        for column, key in reference_keys.items():
            reference_time = reference_times.get(key)
            row[column] = float("%.3g" % (reference_time / time)) if reference_time and time else ""


def main():
    parser = argparse.ArgumentParser(description="Build the per-run results table (CSV).")
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT), help="output CSV path")
    parser.add_argument("--results", default=str(DEFAULT_RESULTS_DIR),
                        help="folder holding the gem5 run folders")
    args = parser.parse_args()

    rows, skipped = build_rows(args.results)
    add_speedups(rows)
    rows.sort(key=lambda row: (row["bench"], row["size"], row["config"],
                               row["ncpus"], row["seed"], row["batch"]))

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", newline="") as out_file:
        writer = csv.DictWriter(out_file, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    print("wrote %d rows to %s; skipped %d" % (len(rows), args.out, len(skipped)), file=sys.stderr)
    for skipped_run in skipped:
        print("skip", *skipped_run, file=sys.stderr)


if __name__ == "__main__":
    main()
