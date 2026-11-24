#!/usr/bin/env python3
"""
Check that the per-cluster-lock kmeans (htm.pcl) matches the unsynchronized
1-thread kmeans (htm.empty) at 4 and 8 threads, for 15 and 40 clusters.

Run from the folder with the binaries and inputs/. Prints one line per run;
maxdiff should be ~0.

    python3 cmp.py
"""
import re
import subprocess

REFERENCE_BINARY = "kmeans.x86_64.htm.empty"
LOCK_BINARY = "kmeans.x86_64.htm.pcl"
INPUT_FILE = "inputs/random-n2048-d16-c16.txt"
TIMEOUT_SECONDS = "60"

# (threads, repeats)
THREAD_COUNTS_AND_REPEATS = ((1, 1), (4, 5), (8, 5))
CLUSTER_COUNTS = (15, 40)


def run_kmeans(binary, threads, clusters):
    """Return (cluster center rows, status); rows is None on failure."""
    command = ["timeout", TIMEOUT_SECONDS, "./" + binary,
               "-p%d" % threads, "-m%d" % clusters, "-n%d" % clusters,
               "-t0.05", "-i", INPUT_FILE]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except Exception:
        return None, "err"
    if result.returncode != 0:
        return None, "rc=%d" % result.returncode

    # cluster number, then 16+ coordinates
    rows = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 17 and re.fullmatch(r"\d+", fields[0]):
            try:
                rows.append([float(value) for value in fields[1:]])
            except ValueError:
                pass
    return rows, "ok"


def max_difference(rows, reference_rows):
    if len(rows) != len(reference_rows):
        return "rowcount %d" % len(rows)
    return max(abs(value - ref_value)
               for row, ref_row in zip(rows, reference_rows)
               for value, ref_value in zip(row, ref_row))


for cluster_count in CLUSTER_COUNTS:
    reference_rows, status = run_kmeans(REFERENCE_BINARY, 1, cluster_count)
    print("m=%d ref rows=%d %s" % (cluster_count, len(reference_rows or []), status))
    for threads, repeats in THREAD_COUNTS_AND_REPEATS:
        for repeat in range(repeats):
            rows, status = run_kmeans(LOCK_BINARY, threads, cluster_count)
            if rows is None:
                print(cluster_count, threads, repeat, "FAIL", status)
                continue
            print(cluster_count, threads, repeat, "maxdiff", max_difference(rows, reference_rows))
