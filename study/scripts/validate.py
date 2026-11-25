#!/usr/bin/env python3
"""
Independent correctness check of every gem5 run folder under a results dir.
Writes <results_dir>/validation.csv (one row per run) and prints a report.
Asks Slurm for queued jobs; if that fails (e.g. on a laptop), assumes none.

    sudo python3 scripts/validate.py [results_dir]    default: the repo's results/

Per-run checks (status PASS / WARN / FAIL / RUNNING / QUEUED / EXPECTED):
  C1 completed      stats.txt has simSeconds, and stdout says the ROI (or the
                    program, for EXITROI=0 runs) finished
  C2 no sim errors  no panic / fatal / assert / segfault in simerr or stderr.
                    CHATS + isolation checker panics are EXPECTED (forwarding
                    deliberately reads uncommitted data; the checker flags it)
  C3 settings       the options gem5 ran with match exactly one named config
  C4 threads        benchmark launched with as many threads as simulated cores
  C5 accounting     summed per-core cycles / (cores x simulated seconds) gives
                    the same clock frequency as every other run (within 2%)
  C6 exit code      EXITROI=0 runs: the benchmark exited with status 0
Cross-run checks:
  X1 same work      at each (benchmark, size, cores, seed), every config ran the
                    same number of critical sections: HTM commits + fallback-lock
                    acquisitions (GL: lock acquisitions) are equal. SGL/SEQ/PCL
                    never run xbegin and their locks are not counted by any stat
                    (commits = 0, flAcquisitions = 0), so they are left out of
                    this comparison (listed with a note)
  X2 output         EXITROI=0 runs print the same program output as the 1-core
                    global-lock reference (timings removed, numbers within 1e-4)
  X3 plausibility   speedup over the global lock <= 1.1 x cores; at 1 core,
                    HTM within 25% of the global lock (not applied to the lock-only
                    binaries SGL/SEQ/PCL); SEQ is only valid at 1 core
"""
import csv
import os
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median

REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_RESULTS_DIR = os.path.join(REPO_DIR, "results")

SIM_ERROR_PATTERN = re.compile(r"\b(panic|fatal)\b|assert|Segmentation|segfault", re.I)
NUMBER_PATTERN = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")

DEFAULT_DISK_IMAGE = "/gem5/gem5_path/x86_64/disks/benchmarks-x86_64.img"
LOCK_DISK_IMAGE = "/gem5/gem5_path/x86_64/disks/benchmarks-x86_64-study.img"

# never execute xbegin
LOCK_ONLY_DESIGNS = ("SGL", "SEQ", "PCL")

# forward uncommitted data
FORWARDING_DESIGNS = ("CHATS", "CHATS_R6", "CHATS_NOPRIO")

# in simulate.info
COMMON_OPTIONS = {
    "htm_eager_cd": "True",
    "cpu_model": "DerivO3CPU",
    "protocol": "MESI_Three_Level_HTM_umu",
}

# every design is this plus changes
BASELINE_OPTIONS = {
    "htm_binary_suffix": ".htm.fallbacklock",
    "benchmarks_disk_image": DEFAULT_DISK_IMAGE,
    "cache_l1d_size": "1310720",
    "cache_l1d_assoc": "10",
    "htm_disable_speculation": "False",
    "htm_lazy_vm": "True",
    "htm_conflict_resolution": "requester_wins",
    "htm_max_retries": "6",
    "htm_allow_early_value_forwarding": "False",
    "htm_allow_read_set_l0_cache_evictions": "True",
    "htm_allow_read_set_l1_cache_evictions": "False",
    "htm_allow_read_set_l2_cache_evictions": "False",
    "htm_allow_write_set_l0_cache_evictions": "False",
    "htm_allow_write_set_l1_cache_evictions": "False",
    "htm_allow_write_set_l2_cache_evictions": "False",
}


def design_options(**changes):
    options = dict(BASELINE_OPTIONS)
    options.update({name: str(value) for name, value in changes.items()})
    return options


EXPECTED_DESIGNS = {
    "GL": design_options(htm_disable_speculation=True),
    "HTM": design_options(),
    # lock-only binaries
    "SGL": design_options(htm_binary_suffix=".htm.sgl", benchmarks_disk_image=LOCK_DISK_IMAGE),
    "SEQ": design_options(htm_binary_suffix=".htm.empty",  # 1 core only
                          benchmarks_disk_image=LOCK_DISK_IMAGE),
    "PCL": design_options(htm_binary_suffix=".htm.pcl", benchmarks_disk_image=LOCK_DISK_IMAGE),
    "RS": design_options(htm_conflict_resolution="requester_stalls_cda_base",
                         htm_max_retries=64),
    "CHATS": design_options(htm_conflict_resolution="requester_loses", htm_max_retries=32,
                            htm_allow_early_value_forwarding=True, htm_fwd_mechanism="WN_DM",
                            htm_prio_mechanism="numeric",
                            htm_allowed_data_fwd="no_write_in_flight",
                            htm_fwd_cycle_solve_strategy="abort", htm_max_consumed_blocks=16,
                            htm_cycles_to_validate=50),
    # CHATS variants
    "CHATS_NOFWD": design_options(htm_conflict_resolution="requester_loses", htm_max_retries=32,
                                  htm_prio_mechanism="numeric"),
    "CHATS_R6": design_options(htm_conflict_resolution="requester_loses", htm_max_retries=6,
                               htm_allow_early_value_forwarding=True, htm_fwd_mechanism="WN_DM",
                               htm_prio_mechanism="numeric",
                               htm_allowed_data_fwd="no_write_in_flight",
                               htm_fwd_cycle_solve_strategy="abort", htm_max_consumed_blocks=16,
                               htm_cycles_to_validate=50),
    "CHATS_NOPRIO": design_options(htm_conflict_resolution="requester_loses", htm_max_retries=32,
                                   htm_allow_early_value_forwarding=True,
                                   htm_fwd_mechanism="WN_DM", htm_prio_mechanism="no_prio",
                                   htm_allowed_data_fwd="no_write_in_flight",
                                   htm_fwd_cycle_solve_strategy="abort",
                                   htm_max_consumed_blocks=16, htm_cycles_to_validate=50),
    "STRICT": design_options(htm_allow_read_set_l0_cache_evictions=False),
    "OVF1": design_options(htm_allow_read_set_l1_cache_evictions=True),
    # 128 KiB 8-way L1d
    "HTM_L1S": design_options(cache_l1d_size=131072, cache_l1d_assoc=8),
    "OVF1_L1S": design_options(htm_allow_read_set_l1_cache_evictions=True,
                               cache_l1d_size=131072, cache_l1d_assoc=8),
    "OVERFLOW": design_options(htm_allow_read_set_l1_cache_evictions=True,
                               htm_allow_read_set_l2_cache_evictions=True),
    "EL": design_options(htm_conflict_resolution="requester_stalls_cda_hybrid",
                         htm_max_retries=64, htm_allow_read_set_l1_cache_evictions=True),
    "EE": design_options(htm_conflict_resolution="requester_stalls_cda_hybrid",
                         htm_max_retries=64, htm_lazy_vm=False,
                         htm_allow_read_set_l1_cache_evictions=True,
                         htm_allow_read_set_l2_cache_evictions=True,
                         htm_allow_write_set_l0_cache_evictions=True,
                         htm_allow_write_set_l1_cache_evictions=True,
                         htm_allow_write_set_l2_cache_evictions=True),
    "EE_RW": design_options(htm_lazy_vm=False,
                            htm_allow_write_set_l0_cache_evictions=True,
                            htm_allow_write_set_l1_cache_evictions=True,
                            htm_allow_write_set_l2_cache_evictions=True),
    "EE_RS": design_options(htm_conflict_resolution="requester_stalls_cda_base",
                            htm_max_retries=64, htm_lazy_vm=False,
                            htm_allow_write_set_l0_cache_evictions=True,
                            htm_allow_write_set_l1_cache_evictions=True,
                            htm_allow_write_set_l2_cache_evictions=True),
    # first attempts, no L2 write-set evictions
    "EE_RW_v1": design_options(htm_lazy_vm=False,
                               htm_allow_write_set_l0_cache_evictions=True,
                               htm_allow_write_set_l1_cache_evictions=True),
    "EE_RS_v1": design_options(htm_conflict_resolution="requester_stalls_cda_base",
                               htm_max_retries=64, htm_lazy_vm=False,
                               htm_allow_write_set_l0_cache_evictions=True,
                               htm_allow_write_set_l1_cache_evictions=True),
}

# designs that crash gem5
DROPPED_DESIGNS = {
    "EL": "protocol assert (L1cache.sm:603)",
    "OVERFLOW": "protocol panic (Invalid transition)",
    "EE": "protocol panic (Invalid transition): eager versioning unusable in this build",
    "EE_RW": "protocol panic (Invalid transition): eager versioning unusable in this build",
    "EE_RS": "protocol panic (Invalid transition): eager versioning unusable in this build",
    "EE_RW_v1": "config error (eager needs L2 write-set evictions); superseded by EE_RW",
    "EE_RS_v1": "config error (eager needs L2 write-set evictions); superseded by EE_RS",
}

# (design, benchmark prefix) -> reason
KNOWN_BENCHMARK_FAILURES = {
    ("STRICT", "vacation"): "isolation check failed on vacation-h",
}

# a status only moves to a worse one
STATUS_SEVERITY = {"PASS": 0, "EXPECTED": 1, "KNOWN": 1, "WARN": 2,
                   "QUEUED": 3, "RUNNING": 3, "SKIPPED": 3, "FAIL": 4}

# worst first
STATUS_REPORT_ORDER = {"FAIL": 0, "WARN": 1, "KNOWN": 2, "EXPECTED": 2, "RUNNING": 3,
                       "QUEUED": 4, "SKIPPED": 5, "PASS": 6}


@dataclass(eq=False)
class Run:
    folder: str
    path: str  # relative to results dir
    batch: str
    benchmark: str
    size: str
    num_cpus: int
    seed: str
    isolation_checker: bool
    exit_at_roi_end: bool
    sim_seconds: float
    cycles_in_region: float
    work: float  # HTM commits + fallback-lock acquisitions
    info: dict  # simulate.info
    launch: dict  # launch_script.rcS
    design: str = "?"
    status: str = "PASS"
    notes: list = field(default_factory=list)


def read_key_values(path):
    values = {}
    if os.path.exists(path):
        with open(path, errors="replace") as f:
            for line in f:
                if "=" in line:
                    key, value = line.rstrip("\n").split("=", 1)
                    values[key.strip()] = value.strip().strip("'")
    return values


def read_text(path):
    if not os.path.exists(path):
        return ""
    with open(path, errors="replace") as f:
        return f.read()


def read_slurm_states():
    """Job id -> state; empty if Slurm is unreachable."""
    try:
        output = subprocess.run(["docker", "exec", "slurmctld", "squeue", "-h", "-o", "%i %T"],
                                capture_output=True, text=True, timeout=30).stdout
        return dict(line.split() for line in output.splitlines() if line.strip())
    except Exception:
        return {}


def read_stats(path):
    stats = {"sim_seconds": None, "cycles_in_region": 0.0, "commits": 0.0,
             "fallback_lock_acquisitions": 0.0}
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return stats
    with open(path) as f:
        for line in f:
            fields = line.split()
            if len(fields) < 2:
                continue
            name = fields[0]
            try:
                value = float(fields[1])
            except ValueError:
                continue
            if name == "simSeconds" and stats["sim_seconds"] is None:
                stats["sim_seconds"] = value
            elif name == "system.htm.cyclesInRegion::total":
                stats["cycles_in_region"] += value  # all cores
            elif name == "system.htm.flAcquisitions":
                stats["fallback_lock_acquisitions"] = value
            elif ".xact_mgr.htm_committed_tx_xid::samples" in name:
                stats["commits"] += value
    return stats


def read_program_output(run_folder):
    """Benchmark output lines, without simulator chatter and timings."""
    text = read_text(os.path.join(run_folder, "system.pc.com_1.device"))
    if not text.strip():
        # then stdout copy
        blocks = re.findall(r"#### Simulated terminal Begin ####(.*?)#### Simulated terminal End",
                            read_text(os.path.join(run_folder, "stdout")), re.S)
        text = blocks[-1] if blocks else ""
    kept = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "/gem5", "cwd:", "Running:", "oading new script")):
            continue
        if re.search(r"\btime\b|elapsed|seconds|Launch script done", line, re.I):
            continue
        kept.append(line)
    return kept


def read_exit_code(run_folder):
    text = (read_text(os.path.join(run_folder, "system.pc.com_1.device"))
            + read_text(os.path.join(run_folder, "stdout")))
    matches = re.findall(r"Launch script done \(\$\?=(\d+)\)", text)
    return int(matches[-1]) if matches else None


def outputs_match(reference, output, tolerance=1e-4):
    """(True, "") or (False, reason); numbers may differ by `tolerance`."""
    if len(reference) != len(output):
        return False, f"{len(reference)} vs {len(output)} lines"
    for line_number, (ref_line, out_line) in enumerate(zip(reference, output), start=1):
        if NUMBER_PATTERN.sub("#", ref_line) != NUMBER_PATTERN.sub("#", out_line):
            return False, f"line {line_number} differs: '{ref_line[:60]}' vs '{out_line[:60]}'"
        for ref_text, out_text in zip(NUMBER_PATTERN.findall(ref_line),
                                      NUMBER_PATTERN.findall(out_line)):
            ref_number, out_number = float(ref_text), float(out_text)
            if abs(ref_number - out_number) > tolerance * max(1.0, abs(ref_number), abs(out_number)):
                return False, f"line {line_number}: {ref_number} vs {out_number}"
    return True, ""


def find_matching_designs(info):
    return [name for name, options in EXPECTED_DESIGNS.items()
            if all(info.get(key) == value for key, value in options.items())
            and all(info.get(key) == value for key, value in COMMON_OPTIONS.items())]


def load_run(folder, results_dir):
    info = read_key_values(os.path.join(folder, "simulate.info"))
    launch = read_key_values(os.path.join(folder, "launch_script.rcS"))
    simulate_text = read_text(os.path.join(folder, "simulate"))

    # both come from the run script
    image_match = re.search(r"--disk-image=(\S*benchmarks[^\s)]*\.img)", simulate_text)
    info["benchmarks_disk_image"] = image_match.group(1) if image_match else DEFAULT_DISK_IMAGE
    exit_match = re.search(r"^exit_at_roi_end=(\w+)", simulate_text, re.M)
    exit_at_roi_end = (exit_match.group(1) if exit_match else "True") == "True"

    stats = read_stats(os.path.join(folder, "stats.txt"))
    path = os.path.relpath(folder, results_dir)
    parts = path.split(os.sep)
    run = Run(
        folder=folder,
        path=path,
        batch=parts[1] if parts[0] == "study" and len(parts) > 1 else parts[0],
        benchmark=info.get("benchmark_full_name", "").replace("stamp.", ""),
        size=info.get("benchmark_size", ""),
        num_cpus=int(info.get("num_cpus", "0") or 0),
        seed=info.get("random_seed", "0"),
        isolation_checker="--htm-isolation-checker" in simulate_text,
        exit_at_roi_end=exit_at_roi_end,
        sim_seconds=stats["sim_seconds"],
        cycles_in_region=stats["cycles_in_region"],
        work=stats["commits"] + stats["fallback_lock_acquisitions"],
        info=info,
        launch=launch,
    )

    matches = find_matching_designs(info)
    if len(matches) == 1:
        run.design = matches[0]
    elif matches:
        run.design = "/".join(matches)
    return run


def load_runs(results_dir):
    runs = []
    for folder, subfolders, filenames in os.walk(results_dir):
        if "simulate.info" not in filenames:
            continue
        subfolders[:] = []  # no runs inside runs
        runs.append(load_run(folder, results_dir))
    return runs


def lower_status(run, status, note):
    """Add a note; move to `status` only if worse."""
    if STATUS_SEVERITY[status] > STATUS_SEVERITY[run.status]:
        run.status = status
    run.notes.append(note)


def check_run(run, slurm_states):
    stdout = read_text(os.path.join(run.folder, "stdout"))
    errors = (read_text(os.path.join(run.folder, "simerr"))
              + read_text(os.path.join(run.folder, "stderr")))
    error_lines = [line.strip() for line in errors.splitlines() if SIM_ERROR_PATTERN.search(line)]
    job_id = read_text(os.path.join(run.folder, "job_id")).strip()
    slurm_state = slurm_states.get(job_id)
    was_reaped = os.path.exists(os.path.join(run.folder, "reaped"))
    if run.exit_at_roi_end:
        finished = "Simulation completed" in stdout
    else:
        finished = read_exit_code(run.folder) is not None or was_reaped

    # C3
    if run.design == "?":
        lower_status(run, "FAIL", "C3 settings match no named config")
    elif "/" in run.design:
        lower_status(run, "FAIL", f"C3 settings ambiguous ({run.design})")

    # X3
    if run.design == "SEQ" and run.num_cpus != 1:
        lower_status(run, "WARN",
                     f"X3 SEQ has no synchronization; only valid at 1 core (ran {run.num_cpus})")

    # C2 and C1
    if error_lines:
        check_sim_errors(run, error_lines)
    elif run.sim_seconds is None or not finished:
        check_completion(run, stdout, slurm_state)

    # C4
    options = run.launch.get("benchmark_options", "")
    thread_match = re.search(r"-[pct](\d+)\b", options)
    if not thread_match or int(thread_match.group(1)) != run.num_cpus:
        lower_status(run, "FAIL", f"C4 benchmark threads '{options[:40]}' != {run.num_cpus} cores")

    # C6
    if not run.exit_at_roi_end and run.status in ("PASS", "WARN"):
        exit_code = read_exit_code(run.folder)
        if exit_code is None and was_reaped:
            run.notes.append("C6 exit code not observed (stopped once its output was complete)")
        elif exit_code != 0:
            lower_status(run, "FAIL", f"C6 benchmark exit code {exit_code}")


def check_sim_errors(run, error_lines):
    known_failure = next((reason for (design, benchmark_prefix), reason
                          in KNOWN_BENCHMARK_FAILURES.items()
                          if run.design == design and run.benchmark.startswith(benchmark_prefix)),
                         None)
    isolation_error = any("isolation check failed" in line.lower() for line in error_lines)
    if run.design in FORWARDING_DESIGNS and run.isolation_checker and isolation_error:
        lower_status(run, "EXPECTED", "C2 isolation checker vs CHATS forwarding (expected, not a bug)")
    elif run.design in DROPPED_DESIGNS:
        lower_status(run, "KNOWN",
                     f"C2 {run.design} dropped from the study: {DROPPED_DESIGNS[run.design]}")
    elif known_failure:
        lower_status(run, "KNOWN", f"C2 {run.design} known failure: {known_failure}")
    elif (not run.exit_at_roi_end and run.info.get("memory_type") == "DRAMsim3"
          and any("dramsim3" in line for line in error_lines)):
        lower_status(run, "KNOWN",
                     "C2 DRAMsim3 assert after the ROI; output check rerun on DDR4 (P1g/P1h)")
    else:
        lower_status(run, "FAIL", "C2 " + error_lines[0][:110])


def check_completion(run, stdout, slurm_state):
    """C1: no errors but unfinished; is it still in Slurm?"""
    cancelled_reason = read_text(os.path.join(run.folder, "cancelled_reason")).strip()
    if cancelled_reason and slurm_state is None:
        run.status = "SKIPPED"
        run.notes.append("stopped on purpose: " + cancelled_reason)
    elif slurm_state == "PENDING":
        run.status = "QUEUED"
    elif slurm_state in ("RUNNING", "COMPLETING", "CONFIGURING"):
        run.status = "RUNNING"
    elif slurm_state is None and not stdout.strip():
        run.status = "SKIPPED"
        run.notes.append("never started (cancelled or held)")
    elif slurm_state:
        run.status = "QUEUED"
        run.notes.append(f"Slurm state {slurm_state}")
    else:
        lower_status(run, "FAIL", "C1 started but did not finish, and is no longer queued")


def check_clock_consistency(finished_runs):
    """C5: returns the median frequency, or None."""
    frequencies = {run: run.cycles_in_region / (run.num_cpus * run.sim_seconds)
                   for run in finished_runs if run.cycles_in_region}
    if not frequencies:
        return None
    median_frequency = median(frequencies.values())
    for run in finished_runs:
        frequency = frequencies.get(run)
        if frequency is None:
            lower_status(run, "WARN", "C5 no cyclesInRegion stats")
        elif abs(frequency / median_frequency - 1) > 0.02:
            lower_status(run, "WARN", f"C5 cycle accounting implies {frequency / 1e9:.2f} GHz "
                                      f"vs {median_frequency / 1e9:.2f} GHz typical")
    return median_frequency


def check_same_work(finished_runs):
    """X1: returns (key, work by design, left-out designs) per group, for the report."""
    groups = defaultdict(list)
    for run in finished_runs:
        groups[(run.benchmark, run.size, run.num_cpus, run.seed)].append(run)
    report_rows = []
    for key, group in sorted(groups.items()):
        work_by_design = {run.design: int(run.work) for run in group
                          if run.design not in LOCK_ONLY_DESIGNS}
        left_out = sorted({run.design for run in group if run.design in LOCK_ONLY_DESIGNS})
        if not work_by_design:
            continue
        if len(set(work_by_design.values())) > 1:
            typical = median(work_by_design.values())
            for run in group:
                if abs(run.work - typical) > 0.005 * typical:
                    lower_status(run, "WARN", f"X1 critical sections {int(run.work)} "
                                              f"vs {int(typical)} for the others")
        report_rows.append((key, work_by_design, left_out))
    return report_rows


def check_speedups(finished_runs):
    """X3: speedup over GL must be plausible."""
    global_lock_time = {(run.benchmark, run.size, run.num_cpus, run.seed): run.sim_seconds
                        for run in finished_runs if run.design == "GL"}
    for run in finished_runs:
        baseline_time = global_lock_time.get((run.benchmark, run.size, run.num_cpus, run.seed))
        if baseline_time and run.design != "GL":
            speedup = baseline_time / run.sim_seconds
            lock_only_single_core = run.design in LOCK_ONLY_DESIGNS and run.num_cpus == 1
            if speedup > 1.1 * run.num_cpus and not lock_only_single_core:
                lower_status(run, "WARN", f"X3 speedup {speedup:.1f}x over GL "
                                          f"exceeds 1.1 x {run.num_cpus} cores")
            if (run.num_cpus == 1 and abs(speedup - 1) > 0.25
                    and run.design not in LOCK_ONLY_DESIGNS):
                lower_status(run, "WARN", f"X3 1-core run differs from GL by "
                                          f"{abs(speedup - 1) * 100:.0f}%")


def check_program_output(runs):
    """X2: compare with the 1-core GL output."""
    references = {}
    for run in runs:
        if (not run.exit_at_roi_end and run.design == "GL" and run.num_cpus == 1
                and read_exit_code(run.folder) == 0):
            references[(run.benchmark, run.size)] = read_program_output(run.folder)
    for run in runs:
        if run.exit_at_roi_end or run.status not in ("PASS", "WARN"):
            continue
        reference = references.get((run.benchmark, run.size))
        if reference is None:
            run.notes.append("X2 waiting for 1-core reference")
            continue
        output = read_program_output(run.folder)
        if not output:
            lower_status(run, "WARN", "X2 program printed nothing comparable")
            continue
        same, reason = outputs_match(reference, output)
        if same:
            run.notes.append(f"X2 output matches reference ({len(output)} lines)")
        else:
            lower_status(run, "FAIL", "X2 output differs from 1-core reference: " + reason)


def print_report(runs, median_frequency, work_report_rows):
    runs.sort(key=lambda run: (STATUS_REPORT_ORDER[run.status], run.batch, run.benchmark,
                               run.num_cpus, run.design))
    counts = defaultdict(int)
    for run in runs:
        counts[run.status] += 1
    statuses = ["PASS", "WARN", "FAIL", "KNOWN", "EXPECTED", "RUNNING", "QUEUED", "SKIPPED"]
    print("VALIDATION  " + "  ".join(f"{status}={counts[status]}" for status in statuses))
    if median_frequency:
        print(f"(cycle accounting clock: {median_frequency / 1e9:.3f} GHz median)")
    print()

    # skip plain PASS and pending, unless X2 note
    for run in runs:
        is_quiet_status = run.status in ("PASS", "RUNNING", "QUEUED", "SKIPPED")
        if is_quiet_status and not any(note.startswith("X2") for note in run.notes):
            continue
        print(f"{run.status:8} {run.batch[:18]:18} {run.benchmark:10} {run.size[:6]:6} "
              f"{run.design:8} {run.num_cpus:>2}c s{run.seed}  " + " | ".join(run.notes))

    print("\nX1 critical sections per (bench, size, cores, seed):")
    for (benchmark, size, num_cpus, seed), work_by_design, left_out in work_report_rows:
        flag = "" if len(set(work_by_design.values())) == 1 else "   <-- differs"
        note = (f"   (not counted, no xbegin/lock stat: {','.join(left_out)})" if left_out else "")
        work_text = ", ".join(f"{design}={work}" for design, work in sorted(work_by_design.items()))
        print(f"  {benchmark:10} {size:6} {num_cpus:>2}c s{seed}: " + work_text + flag + note)


def write_csv(runs, csv_path):
    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["status", "batch", "bench", "size", "config", "ncpus", "seed",
                         "isocheck", "exitroi", "sim_ms", "work", "notes", "path"])
        for run in runs:
            writer.writerow([run.status, run.batch, run.benchmark, run.size, run.design,
                             run.num_cpus, run.seed, int(run.isolation_checker),
                             int(run.exit_at_roi_end),
                             round(run.sim_seconds * 1e3, 4) if run.sim_seconds else "",
                             int(run.work), " | ".join(run.notes), run.path])


def main():
    results_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_RESULTS_DIR
    slurm_states = read_slurm_states()
    runs = load_runs(results_dir)

    for run in runs:
        check_run(run, slurm_states)

    finished_runs = [run for run in runs
                     if run.status in ("PASS", "WARN") and run.sim_seconds and run.exit_at_roi_end]
    median_frequency = check_clock_consistency(finished_runs)
    work_report_rows = check_same_work(finished_runs)
    check_speedups(finished_runs)
    check_program_output(runs)

    print_report(runs, median_frequency, work_report_rows)
    csv_path = os.path.join(results_dir, "validation.csv")
    write_csv(runs, csv_path)
    print(f"\n{len(runs)} runs checked. Details: {csv_path}")


if __name__ == "__main__":
    main()
