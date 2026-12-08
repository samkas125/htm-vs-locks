#!/usr/bin/env python3
"""
Builds the report appendix tables A-D (Markdown and CSV).

Inputs: results_all.csv, validation.csv, config.study.py and validate.py
(both partly executed), simulate.info and config.ini of the saved runs.
Output: appendix/ (A_*, B_*, C_*, D_* files).

    python3 scripts/make_appendix.py [results_dir]    default: the repo's results/
"""
import ast
import csv
import glob
import os
import random
import re
import sys
from collections import Counter, defaultdict

from names import DESIGN_NAMES

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.path.dirname(PROJECT_DIR)
RESULTS_DIR = sys.argv[1] if len(sys.argv) > 1 else f"{REPO_DIR}/results"

RESULTS_CSV = f"{PROJECT_DIR}/data/results_all.csv"
VALIDATION_CSV = f"{PROJECT_DIR}/data/validation.csv"
OUTPUT_DIR = f"{PROJECT_DIR}/appendix"
CONFIG_FILE = f"{PROJECT_DIR}/configs/config.study.py"
VALIDATE_FILE = f"{PROJECT_DIR}/scripts/validate.py"

DESIGN_ORDER = ["SEQ", "SGL", "GL", "PCL", "HTM", "RS", "CHATS", "CHATS_NOFWD", "CHATS_NOPRIO",
                "CHATS_R6", "STRICT", "OVF1", "HTM_L1S", "OVF1_L1S"]
SIZE_ORDER = {"small": 0, "medium": 1}


def design_sort_key(design):
    if design in DESIGN_ORDER:
        return (DESIGN_ORDER.index(design), "")
    return (len(DESIGN_ORDER), design)


def result_sort_key(row):
    return (row["bench"], SIZE_ORDER.get(row["size"], 9), design_sort_key(row["config"]),
            int(row["ncpus"]), int(row["seed"]))


def read_csv_rows(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def write_text(path, text):
    with open(path, "w") as f:
        f.write(text)


def escape_cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def markdown_table(header, rows):
    lines = ["| " + " | ".join(escape_cell(h) for h in header) + " |",
             "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(escape_cell(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def visualizer_label(row):
    return "yes" if row["visualizer"] == "1" else "no"


def is_successful_run(row):
    return row["status"] == "PASS" and row["exitroi"] == "1"


# (title, results_all.csv column)
TABLE_A_COLUMNS = [
    ("benchmark", "bench"), ("input size", "size"), ("design", "config"), ("cores", "ncpus"),
    ("seed", "seed"), ("simulated time (ms)", "sim_ms"), ("speedup vs SEQ", "speedup_vs_seq"),
    ("speedup vs SGL", "speedup_vs_sgl"), ("% useful", "pct_useful"), ("% aborted", "pct_aborted"),
    ("% waiting for lock", "pct_wait"), ("% stalled", "pct_stalled"), ("% in lock", "pct_inlock"),
    ("% barrier", "pct_barrier"), ("commits", "commits"), ("fallback-lock acquisitions", "fl_acq"),
    ("conflict aborts", "aborts_conflict"), ("capacity aborts", "aborts_capacity"),
    ("fallback-lock aborts", "aborts_fallbacklock"), ("total aborts", "aborts_total"),
    ("forwarding consumers", "fwd_consumers"), ("batch", "batch"),
]
# columns left out of the .md
TABLE_A_MARKDOWN_COLUMNS = [column for column in TABLE_A_COLUMNS
                            if column[1] not in ("batch", "fwd_consumers", "bench", "size")]


def build_table_a(results):
    table_rows = sorted([row for row in results if is_successful_run(row)], key=result_sort_key)

    write_csv(f"{OUTPUT_DIR}/A_complete_results.csv",
              [title for title, _ in TABLE_A_COLUMNS] + ["visualizer"],
              [[row[column] for _, column in TABLE_A_COLUMNS] + [visualizer_label(row)]
               for row in table_rows])

    markdown = ["# Table A: complete results\n",
                "Rows: results_all.csv with status PASS and exitroi 1. Blank cells are blank in the source (speedups not computed). "
                "'vis' = visualizer run. Columns batch and forwarding consumers are in the .csv only.\n"]
    rows_by_benchmark = defaultdict(list)
    for row in table_rows:
        rows_by_benchmark[(row["bench"], row["size"])].append(row)
    for (benchmark, size), rows in rows_by_benchmark.items():
        markdown.append(f"\n## {benchmark}, size {size} ({len(rows)} runs)\n")
        markdown.append(markdown_table(
            [title for title, _ in TABLE_A_MARKDOWN_COLUMNS] + ["vis"],
            [[row[column] for _, column in TABLE_A_MARKDOWN_COLUMNS] + [visualizer_label(row)]
             for row in rows]))
    write_text(f"{OUTPUT_DIR}/A_complete_results.md", "\n".join(markdown))
    return table_rows


def spot_check_table_a(results, table_a_rows):
    written_rows = read_csv_rows(f"{OUTPUT_DIR}/A_complete_results.csv")
    assert len(written_rows) == len(table_a_rows)
    source_rows = defaultdict(list)
    for row in results:
        source_rows[(row["bench"], row["size"], row["config"], row["ncpus"], row["seed"],
                     row["batch"])].append(row)
    for written in random.sample(written_rows, 5):
        candidates = source_rows[(written["benchmark"], written["input size"], written["design"],
                                  written["cores"], written["seed"], written["batch"])]
        candidates = [row for row in candidates if is_successful_run(row)]
        assert candidates, written
        assert any(all(written[title] == row[column] for title, column in TABLE_A_COLUMNS)
                   and written["visualizer"] == visualizer_label(row)
                   for row in candidates), written
    print("spot-check of 5 random Table A rows against results_all.csv: OK")


SEED_SPREAD_HEADER = ["benchmark", "size", "design", "cores", "n seeds", "mean sim ms", "min", "max",
                      "spread % = (max-min)/min*100", "per-seed sim ms", "note"]
REPEAT_RUN_HEADER = ["benchmark", "size", "design", "cores", "seed", "batch", "visualizer", "sim ms",
                     "total aborts"]


def build_seed_spread_rows(results):
    runs = [row for row in results if is_successful_run(row) and row["visualizer"] != "1"]
    runs_by_cell = defaultdict(lambda: defaultdict(list))
    for row in runs:
        cell = (row["bench"], row["size"], row["config"], row["ncpus"])
        runs_by_cell[cell][row["seed"]].append(row)

    def cell_sort_key(cell):
        return (cell[0], SIZE_ORDER.get(cell[1], 9), design_sort_key(cell[2]), int(cell[3]))

    spread_rows = []
    for cell in sorted(runs_by_cell, key=cell_sort_key):
        runs_by_seed = runs_by_cell[cell]
        if len(runs_by_seed) < 2:
            continue
        time_by_seed = {}
        notes = []
        for seed in sorted(runs_by_seed, key=int):
            seed_runs = runs_by_seed[seed]
            time_by_seed[seed] = float(seed_runs[0]["sim_ms"])
            if len(seed_runs) > 1:
                batch_times = ", ".join(run["batch"] + "=" + run["sim_ms"] for run in seed_runs)
                notes.append(f"seed {seed} appears in {len(seed_runs)} batches ({batch_times}); "
                             f"kept {seed_runs[0]['batch']} (first in results_all.csv)")
        times = list(time_by_seed.values())
        mean, fastest, slowest = sum(times) / len(times), min(times), max(times)
        spread_percent = (slowest - fastest) / fastest * 100
        per_seed = "; ".join(f"s{seed}={time:g}" for seed, time in time_by_seed.items())
        spread_rows.append([*cell, len(times), f"{mean:.4g}", f"{fastest:g}", f"{slowest:g}",
                            f"{spread_percent:.2f}", per_seed, " | ".join(notes)])
    return spread_rows


def build_repeat_run_rows(results):
    runs_by_key = defaultdict(list)
    for row in results:
        if is_successful_run(row):
            key = (row["bench"], row["size"], row["config"], row["ncpus"], row["seed"])
            runs_by_key[key].append(row)
    repeated = {key: rows for key, rows in runs_by_key.items() if len(rows) > 1}

    def key_sort_key(key):
        return (key[0], SIZE_ORDER.get(key[1], 9), design_sort_key(key[2]), int(key[3]), int(key[4]))

    repeat_rows = []
    for key in sorted(repeated, key=key_sort_key):
        for row in repeated[key]:
            repeat_rows.append([*key, row["batch"], visualizer_label(row), row["sim_ms"],
                                row["aborts_total"]])
    return repeat_rows


def build_table_b(results):
    spread_rows = build_seed_spread_rows(results)
    repeat_rows = build_repeat_run_rows(results)

    with open(f"{OUTPUT_DIR}/B_seed_spread.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["section"] + SEED_SPREAD_HEADER)
        for row in spread_rows:
            writer.writerow(["seed_spread"] + row)
        writer.writerow([])
        writer.writerow(["section"] + REPEAT_RUN_HEADER)
        for row in repeat_rows:
            writer.writerow(["repeat_run"] + row)

    markdown = ["# Table B: variation across seeds\n",
                "## B1. Seed spread (PASS, exitroi 1, non-visualizer runs; cells with 2 or more distinct seeds)\n",
                markdown_table(SEED_SPREAD_HEADER, spread_rows),
                "\n## B2. Repeat runs (same bench, size, design, cores, seed run more than once; visualizer runs included)\n",
                markdown_table(REPEAT_RUN_HEADER, repeat_rows)]
    write_text(f"{OUTPUT_DIR}/B_seed_spread.md", "\n".join(markdown))
    return len(spread_rows), len(repeat_rows)


def read_checks_from_docstring(validate_source):
    """Returns (id, name, description) for each check C1-X3."""
    docstring = ast.get_docstring(ast.parse(validate_source))
    check_pattern = (r"^\s*((?:C|X)[1-6])\s+(.+?)\s{2,}(.*?)"
                     r"(?=^\s*(?:C|X)[1-6]\s|^Cross-run|\Z)")
    checks = re.findall(check_pattern, docstring, re.M | re.S)
    return [(check_id, name, " ".join(description.split())) for check_id, name, description in checks]


def build_table_c(validation_rows, checks):
    status_counts = Counter(row["status"] for row in validation_rows)
    benchmarks = sorted({row["bench"] for row in validation_rows})
    designs = sorted({row["config"] for row in validation_rows}, key=design_sort_key)
    statuses_by_cell = defaultdict(Counter)
    for row in validation_rows:
        statuses_by_cell[(row["config"], row["bench"])][row["status"]] += 1
    explained_counts = Counter()
    for row in validation_rows:
        if row["status"] in ("KNOWN", "EXPECTED"):
            explained_counts[(row["config"], row["batch"], row["status"], row["notes"])] += 1
    explained_items = sorted(explained_counts.items(),
                             key=lambda item: (design_sort_key(item[0][0]), item[0][1], item[0][3]))

    csv_rows = [["overall_status", status, count, "", "", ""]
                for status, count in sorted(status_counts.items())]
    csv_rows.append(["overall_status", "TOTAL (excl. SKIPPED)", sum(status_counts.values()), "", "", ""])
    for design in designs:
        for benchmark in benchmarks:
            counts = statuses_by_cell[(design, benchmark)]
            if counts:
                csv_rows.append(["pivot", design, benchmark, counts["PASS"], counts["KNOWN"],
                                 counts["EXPECTED"]])
    for (design, batch, status, note), count in explained_items:
        csv_rows.append(["known_expected", design, batch, status, count, note])
    write_csv(f"{OUTPUT_DIR}/C_correctness.csv", ["section", "a", "b", "c", "d", "e"], csv_rows)

    def design_benchmark_cell(design, benchmark):
        counts = statuses_by_cell[(design, benchmark)]
        if not counts:
            return ""
        return "{}/{}/{}".format(counts["PASS"], counts["KNOWN"], counts["EXPECTED"])

    unexpected_statuses = {"WARN", "FAIL", "RUNNING", "QUEUED"} & set(status_counts)
    markdown = [
        "# Table C: correctness (validation.csv, SKIPPED rows excluded)\n",
        "## C1. Status counts\n",
        markdown_table(["status", "runs"],
                       sorted(status_counts.items()) + [("total", sum(status_counts.values()))]),
        "\n## C2. Design x benchmark (PASS / KNOWN / EXPECTED)\n",
        markdown_table(["design"] + benchmarks,
                       [[design] + [design_benchmark_cell(design, benchmark) for benchmark in benchmarks]
                        for design in designs]),
        "\n## C3. KNOWN and EXPECTED rows, one line per (design, batch, note)\n",
        markdown_table(["design", "batch", "status", "runs", "note"],
                       [[design, batch, status, count, note]
                        for (design, batch, status, note), count in explained_items]),
        "\n## C4. Status definitions and checks (from validate.py)\n",
        "validate.py re-reads the raw run folders and checks them against what each configuration is supposed to be. "
        "Its docstring lists the statuses PASS / WARN / FAIL / RUNNING / QUEUED / EXPECTED. "
        "Definitions below are taken from the docstring and the code (the docstring does not define KNOWN or SKIPPED; those come from the code):\n",
        "- PASS: all per-run and cross-run checks below passed.",
        "- EXPECTED: sim-error check C2 tripped, but the cause is known and not a bug. Note text in validation.csv: "
        "'C2 isolation checker vs CHATS forwarding (expected, not a bug)'; docstring: \"CHATS + isolation checker panics are EXPECTED (forwarding deliberately reads uncommitted data; the checker flags it)\".",
        "- KNOWN: C2 failure in a design dropped from the study as broken, a known failing (design, benchmark), or a DRAMsim3 assert after the ROI (code in validate.py: DROPPED, KNOWN_BENCH).",
        "- SKIPPED: run stopped on purpose or never started (code in validate.py); not counted here.",
        "- WARN / FAIL / RUNNING / QUEUED: defined in the docstring; none occur in validation.csv"
        + (" (some occur; see counts)." if unexpected_statuses else "."),
        "\nChecks (quoted from the validate.py docstring):\n",
        markdown_table(["check", "name", "meaning"], checks)]
    write_text(f"{OUTPUT_DIR}/C_correctness.md", "\n".join(markdown))
    return len(csv_rows)


# gem5 option names, turned into strings
OPTION_NAME_PATTERN = re.compile(
    r"(htm_|cache_|benchmarks_disk_image|memory_type|cpu_model|num_cpus|benchmark$|random_seed)")


class OptionNamesToStrings(ast.NodeTransformer):
    def visit_Name(self, node):
        if OPTION_NAME_PATTERN.match(node.id):
            return ast.copy_location(ast.Constant(node.id), node)
        return node


def read_config_study(config_path):
    """Runs config.study.py up to DESIGNS. Returns (designs, shared_options).

    Non-literal shared values (e.g. from env vars) are shown as "<source>".
    """
    with open(config_path) as f:
        tree = ast.parse(f.read())

    known_names = {"os": os}
    shared_options = {}
    for node in tree.body:
        if "DESIGNS" in known_names:
            break
        if isinstance(node, (ast.Assign, ast.FunctionDef)):
            module = OptionNamesToStrings().visit(ast.Module([node], []))
            exec(compile(ast.fix_missing_locations(module), "<config>", "exec"), known_names)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            # shared settings
            if ast.unparse(call.func) == "configs_update" and isinstance(call.args[0], ast.Dict):
                for key, value in zip(call.args[0].keys, call.args[0].values):
                    if key is None:
                        continue  # ** entry
                    option = key.id if isinstance(key, ast.Name) else ast.unparse(key)
                    try:
                        shared_options[option] = ast.literal_eval(value)
                    except Exception:
                        shared_options[option] = "<" + ast.unparse(value) + ">"
    return known_names["DESIGNS"], shared_options


def load_validate_tables(validate_source):
    """Returns (expected, dropped, baseline) option tables."""
    wanted = ("DEFAULT_DISK_IMAGE", "LOCK_DISK_IMAGE", "COMMON_OPTIONS", "BASELINE_OPTIONS",
              "EXPECTED_DESIGNS", "DROPPED_DESIGNS")
    namespace = {}
    for node in ast.parse(validate_source).body:
        is_wanted_table = (isinstance(node, ast.Assign) and node.targets[0].id in wanted)
        is_option_helper = isinstance(node, ast.FunctionDef) and node.name == "design_options"
        if is_wanted_table or is_option_helper:
            exec(compile(ast.Module([node], []), "<validate.py>", "exec"), namespace)
    return namespace["EXPECTED_DESIGNS"], namespace["DROPPED_DESIGNS"], namespace["BASELINE_OPTIONS"]


def read_key_value_file(path):
    values = {}
    with open(path, errors="replace") as f:
        for line in f:
            if "=" in line:
                key, value = line.rstrip("\n").split("=", 1)
                values[key] = value
    return values


def format_size(size_in_bytes):
    if int(size_in_bytes) < 1 << 20:
        return f"{int(size_in_bytes) / 1024:g} KiB"
    return f"{int(size_in_bytes) / (1 << 20):g} MiB"


def read_ini_section(ini_text, section_name):
    match = re.search(r"^\[" + re.escape(section_name) + r"\]\n(.*?)(?=^\[|\Z)", ini_text,
                      re.M | re.S)
    return dict(line.split("=", 1) for line in match.group(1).splitlines() if "=" in line)


DESIGN_DESCRIPTIONS = {
    "GL": "Same HTM binary; simulator makes every xbegin abort ('disabled'), so every critical section takes the fallback global lock.",
    "HTM": "Baseline HTM: lazy versioning, eager conflict detection, requester wins, 6 retries then fallback lock.",
    "SGL": "Lock-only binary (.htm.sgl): single global spinlock, never executes xbegin.",
    "SEQ": "No synchronization at all (.htm.empty); only valid at 1 core (sequential baseline).",
    "PCL": "Per-cluster-lock kmeans (normal_pcl.c on the empty handler, .htm.pcl); never executes xbegin.",
    "RS": "Requester stalls (cda_base) conflict resolution, 64 retries.",
    "CHATS": "Requester loses + early value forwarding (WN_DM), numeric priority, 32 retries, up to 16 consumed blocks, 50 cycles to validate.",
    "CHATS_NOFWD": "CHATS with early forwarding off (forwarding-only options dropped); still requester loses, numeric priority, 32 retries.",
    "CHATS_NOPRIO": "CHATS with priority mechanism no_prio instead of numeric.",
    "CHATS_R6": "CHATS with 6 retries instead of 32.",
    "STRICT": "Baseline HTM but read-set lines may not be evicted from L0 (any eviction aborts).",
    "OVF1": "Baseline HTM but read-set lines may also be evicted from L1 (tracked at the shared L2).",
    "HTM_L1S": "Baseline HTM with a smaller private L1d (128 KiB, 8-way); L0d unchanged.",
    "OVF1_L1S": "OVF1 with a smaller private L1d (128 KiB, 8-way).",
    "OVERFLOW": "OVF1 plus read-set evictions from L2 as well.",
    "EL": "Lazy versioning, requester stalls (cda_hybrid), 64 retries, read-set L1 evictions allowed.",
    "EE": "Eager versioning, requester stalls (cda_hybrid), 64 retries, read-set L1/L2 and write-set L0/L1/L2 evictions allowed.",
    "EE_RW": "Eager versioning with the HTM baseline's requester-wins and 6 retries; write-set L0/L1/L2 evictions allowed.",
    "EE_RS": "Eager versioning with RS settings (cda_base, 64 retries); write-set L0/L1/L2 evictions allowed.",
}
# crash gem5
BROKEN_DESIGNS = ["EL", "EE", "EE_RW", "EE_RS", "OVERFLOW"]
# only in validate.py
FIRST_ATTEMPT_DESIGNS = {
    "EE_RW_v1": "First attempt at EE_RW, without L2 write-set evictions (config error); superseded by EE_RW.",
    "EE_RS_v1": "First attempt at EE_RS, without L2 write-set evictions (config error); superseded by EE_RS.",
}
PARENT_DESIGN = {"CHATS_NOFWD": "CHATS", "CHATS_NOPRIO": "CHATS", "CHATS_R6": "CHATS",
                 "OVF1": "HTM", "STRICT": "HTM", "HTM_L1S": "HTM", "OVF1_L1S": "OVF1"}
TABLE_D_DESIGN_ORDER = (["GL", "HTM", "SGL", "SEQ", "PCL", "RS", "CHATS", "CHATS_NOFWD",
                         "CHATS_NOPRIO", "CHATS_R6", "STRICT", "OVF1", "HTM_L1S", "OVF1_L1S"]
                        + BROKEN_DESIGNS)

DESIGN_TABLE_HEADER = ["design", "name in report", "status", "options set explicitly in CFG entry", "binary suffix",
                       "differs from", "description"]


def find_options_mismatches(designs, expected_designs, validate_baseline, shared_options):
    mismatches = []
    for design, options in designs.items():
        expected = {name: value for name, value in expected_designs[design].items()
                    if validate_baseline.get(name) != value}
        actual = {name: str(value) for name, value in options.items()
                  if str(shared_options.get(name, validate_baseline.get(name))) != str(value)}
        if expected != actual:
            mismatches.append((design, expected, actual))
    return mismatches


def build_design_rows(designs, expected_designs, dropped_designs, validate_baseline, shared_options):
    baseline_suffix = shared_options["htm_binary_suffix"]

    def baseline_value(option):
        return shared_options.get(option, validate_baseline.get(option))

    rows = []
    for design in TABLE_D_DESIGN_ORDER + list(FIRST_ATTEMPT_DESIGNS):
        note = ""
        if design in FIRST_ATTEMPT_DESIGNS:
            options = {name: value for name, value in expected_designs[design].items()
                       if validate_baseline.get(name) != value}
            status = "not usable: crashes / fails checker (" + dropped_designs[design] + ")"
            description = FIRST_ATTEMPT_DESIGNS[design]
            note = "options listed are those differing from the baseline (taken from validate.py EXPECTED; not in config.study.py CFG)"
        else:
            options = designs[design]
            if design in BROKEN_DESIGNS:
                status = "not usable: crashes / fails checker (" + dropped_designs[design] + ")"
            else:
                status = "usable"
            description = DESIGN_DESCRIPTIONS[design]

        option_texts = []
        for name, value in options.items():
            is_baseline = str(baseline_value(name)) == str(value)
            option_texts.append(f"{name}={value}" + (" (= baseline)" if is_baseline else ""))
        options_text = "; ".join(option_texts) or "(none: empty CFG entry)"
        if design == "CHATS_NOFWD":
            options_text += "  [forwarding-only options (fwd_mechanism, allowed_data_fwd, cycle_solve_strategy, max_consumed_blocks, cycles_to_validate) not set]"
        if note:
            options_text += "  [" + note + "]"

        differs_from = ""
        if design in PARENT_DESIGN:
            parent_options = designs[PARENT_DESIGN[design]]
            changes = [f"{name}={value}" for name, value in options.items()
                       if str(parent_options.get(name, baseline_value(name))) != str(value)
                       or name not in parent_options and str(baseline_value(name)) != str(value)]
            changes += [f"{name} not set" for name in parent_options if name not in options]
            differs_from = PARENT_DESIGN[design] + ": " + "; ".join(changes)

        rows.append([design, DESIGN_NAMES.get(design, ""), status, options_text,
                     options.get("htm_binary_suffix", baseline_suffix), differs_from, description])
    return rows


BASELINE_RUN_VALUES = {
    "htm_conflict_resolution": "requester_wins",
    "htm_max_retries": "6",
    "htm_lazy_vm": "True",
    "htm_allow_early_value_forwarding": "False",
    "htm_disable_speculation": "False",
    "htm_allow_read_set_l1_cache_evictions": "False",
    "htm_allow_read_set_l0_cache_evictions": "True",
    "cache_l1d_size": "1310720",
    "htm_binary_suffix": ".htm.fallbacklock",
    "num_cpus": "16",
}


def is_baseline_htm_run(info):
    return all(info.get(name) == value for name, value in BASELINE_RUN_VALUES.items())


def build_system_rows(reference_info, config_ini_text, all_infos):
    cpu_section = read_ini_section(config_ini_text, "system.cpu00")
    branch_predictor = read_ini_section(config_ini_text, "system.cpu00.branchPred")
    cpu_clock = read_ini_section(config_ini_text, "system.cpu_clk_domain")["clock"]
    system_clock = read_ini_section(config_ini_text, "system.clk_domain")["clock"]
    ruby_clock = read_ini_section(config_ini_text, "system.ruby.clk_domain")["clock"]
    system_section = read_ini_section(config_ini_text, "system")
    network = read_ini_section(config_ini_text, "system.ruby.network")
    core_settings = dict(item.split("=") for item in ast.literal_eval(reference_info["cpu_confs"]))
    router_count = len(network["routers"].split())
    core_clock_ghz = 1e12 / int(cpu_clock) / 1e9  # period in ps

    l2_sizes = {(info["num_cpus"], info["cache_l2_num_caches"],
                 int(info["cache_l2_num_caches"]) * int(info["cache_l2_size_per_cache"]))
                for info in all_infos.values()}
    l2_note = "bank count and size by core count (cores, banks, total bytes): " + "; ".join(
        f"{cores}, {banks}, {total}"
        for cores, banks, total in sorted(l2_sizes, key=lambda item: int(item[0])))

    info = reference_info
    return [
        ["Core model", f"{info['cpu_model']} (gem5 {cpu_section['type']}), out-of-order, 1 hardware thread/core", "simulate.info, config.ini"],
        ["Core count", f"{info['num_cpus']} in the 16-core runs (study uses 1, 2, 4, 8, 16)", "simulate.info"],
        ["Core clock", f"{core_clock_ghz:g} GHz (cpu_clk_domain clock={cpu_clock} ps)", "config.ini"],
        ["System clock / Ruby clock", f"system clk_domain clock={system_clock} ps; ruby clk_domain clock={ruby_clock} ps", "config.ini"],
        ["Fetch / decode / rename width", f"{core_settings['fetchWidth']} / {core_settings['decodeWidth']} / {core_settings['renameWidth']}", "cpu_confs"],
        ["Dispatch / issue / writeback width", f"{core_settings['dispatchWidth']} / {core_settings['issueWidth']} / {core_settings['wbWidth']}", "cpu_confs"],
        ["Commit width", core_settings["commitWidth"], "cpu_confs"],
        ["ROB / IQ entries", f"{core_settings['numROBEntries']} / {core_settings['numIQEntries']}", "cpu_confs"],
        ["Load queue / store queue entries", f"{core_settings['LQEntries']} / {core_settings['SQEntries']}", "cpu_confs"],
        ["Physical int / float registers", f"{cpu_section['numPhysIntRegs']} / {cpu_section['numPhysFloatRegs']}", "config.ini"],
        ["Branch predictor", f"{core_settings['branchPred']} (BTB {branch_predictor['BTBEntries']} entries, RAS {branch_predictor['RASSize']})", "cpu_confs, config.ini"],
        ["Cache set name", info["cache_name"], "simulate.info"],
        ["Cache line size", f"{system_section['cache_line_size']} B", "config.ini"],
        ["L0I (gem5 L0; conventional L1I)", f"{format_size(info['cache_l0i_size'])}, {info['cache_l0i_assoc']}-way", "simulate.info"],
        ["L0D (gem5 L0; conventional L1D)", f"{format_size(info['cache_l0d_size'])}, {info['cache_l0d_assoc']}-way; tag {info['cache_l0_tag_access_latency']} cyc, data {info['cache_l0_data_access_latency']} cyc", "simulate.info"],
        ["L1I (gem5 L1; conventional private L2, instr.)", f"{format_size(info['cache_l1i_size'])}, {info['cache_l1i_assoc']}-way", "simulate.info"],
        ["L1D (gem5 L1; conventional private L2, data)", f"{format_size(info['cache_l1d_size'])}, {info['cache_l1d_assoc']}-way (HTM_L1S / OVF1_L1S: 128 KiB, 8-way); tag {info['cache_l1_tag_access_latency']} cyc, data {info['cache_l1_data_access_latency']} cyc", "simulate.info, config.study.py"],
        ["L2 (gem5 L2; conventional shared LLC)", f"{info['cache_l2_num_caches']} banks x {format_size(info['cache_l2_size_per_cache'])} = {format_size(int(info['cache_l2_num_caches']) * int(info['cache_l2_size_per_cache']))} total at 16 cores ({l2_note}), {info['cache_l2_assoc']}-way; tag {info['cache_l2_tag_access_latency']} cyc, data {info['cache_l2_data_access_latency']} cyc", "simulate.info"],
        ["Controller latencies (config.ini)", "L0: mandatory_queue_latency=1; L1: to_l2_latency=1; L2: l2_request_latency=2, l2_response_latency=2, to_l1_latency=1", "config.ini"],
        ["Prefetcher", f"enable_prefetch={info['enable_prefetch']}", "simulate.info"],
        ["Coherence protocol", info["protocol"], "simulate.info"],
        ["Network", f"{info['network_model']}, topology {info['network_topology']}, flit size {network['ni_flit_size']} B, {network['number_of_virtual_networks']} virtual networks, {router_count} routers", "simulate.info, config.ini"],
        ["Memory model", f"{info['memory_type']} ({os.path.basename(info['dramsim3_ini'])}); default, overridden by MEM=DDR4_2400_8x8 only in EXITROI=0 output runs", "simulate.info, config.study.py"],
        ["Memory size", f"{info['memory_size']} (mem_ranges {system_section['mem_ranges']})", "simulate.info, config.ini"],
        ["Mode", f"{info['simulation_mode']}, mem_mode={system_section['mem_mode']}, KVM fast-forward to ROI (enable_kvm per config.study.py)", "simulate.info, config.ini"],
    ]


def build_benchmark_command_rows(results):
    cores_by_arguments = defaultdict(lambda: defaultdict(set))
    for row in results:
        if row["status"] == "PASS" and row["bench_args"]:
            cores_by_arguments[(row["bench"], row["size"])][row["bench_args"]].add(int(row["ncpus"]))
    rows = []
    for benchmark_size in sorted(cores_by_arguments,
                                 key=lambda item: (item[0], SIZE_ORDER.get(item[1], 9))):
        by_arguments = cores_by_arguments[benchmark_size]
        for arguments, core_counts in sorted(by_arguments.items(), key=lambda item: min(item[1])):
            rows.append([benchmark_size[0], benchmark_size[1],
                         ",".join(map(str, sorted(core_counts))), arguments])
    return rows


def build_table_d(results, validate_source):
    designs, shared_options = read_config_study(CONFIG_FILE)
    expected_designs, dropped_designs, validate_baseline = load_validate_tables(validate_source)

    mismatches = find_options_mismatches(designs, expected_designs, validate_baseline, shared_options)
    print("config.study.py vs validate.py EXPECTED overrides mismatches:", len(mismatches))
    for mismatch in mismatches:
        print("   ", mismatch)

    for design in TABLE_D_DESIGN_ORDER:
        assert design in designs and design in DESIGN_DESCRIPTIONS, design
    design_rows = build_design_rows(designs, expected_designs, dropped_designs, validate_baseline,
                                    shared_options)
    write_csv(f"{OUTPUT_DIR}/D_designs.csv", DESIGN_TABLE_HEADER, design_rows)

    # saved runs
    infos = {path: read_key_value_file(path)
             for path in glob.glob(f"{RESULTS_DIR}/study/**/simulate.info", recursive=True)}
    baseline_run_path = next(path for path, info in sorted(infos.items()) if is_baseline_htm_run(info))
    baseline_run_name = os.path.relpath(baseline_run_path, RESULTS_DIR)
    baseline_run_info = read_key_value_file(baseline_run_path)

    reference_path = f"{RESULTS_DIR}/study/P9i-chats-vis16/0/simulate.info"
    reference_info = infos[reference_path]
    machine_prefixes = ("cache_l", "network_", "memory_", "cpu_", "dramsim3", "enable_prefetch",
                        "protocol", "cache_name")
    machine_options = [name for name in reference_info if name.startswith(machine_prefixes)]
    values_by_option = {name: {info.get(name) for info in infos.values()}
                        for name in machine_options}
    varying_options = {name: sorted(values)
                       for name, values in values_by_option.items() if len(values) > 1}
    print("machine params that vary across", len(infos), "simulate.info files:",
          {name: values for name, values in varying_options.items() if name not in ("cpu_name",)})

    with open(reference_path.replace("simulate.info", "config.ini")) as f:
        config_ini_text = f.read()
    system_rows = build_system_rows(reference_info, config_ini_text, infos)
    write_csv(f"{OUTPUT_DIR}/D_system.csv", ["parameter", "value", "source"], system_rows)

    command_rows = build_benchmark_command_rows(results)
    write_csv(f"{OUTPUT_DIR}/D_bench_cmds.csv", ["benchmark", "size", "cores", "bench_args"],
              command_rows)

    resolved_prefixes = ("htm_", "cache_", "benchmark_binary", "random")
    write_csv(f"{OUTPUT_DIR}/D_baseline.csv", ["option", "value", "source"],
              [[name, value, "config.study.py configs_update"]
               for name, value in shared_options.items()]
              + [[name, value, "simulate.info of " + baseline_run_name]
                 for name, value in baseline_run_info.items() if name.startswith(resolved_prefixes)])

    baseline_suffix = shared_options["htm_binary_suffix"]
    markdown = [
        "# Table D: design configurations and simulated system\n",
        f"Source: configs/config.study.py; cross-checked against validate.py EXPECTED ({len(mismatches)} mismatches).\n",
        "## D1. Designs (overrides relative to the shared baseline; designs without 'htm_binary_suffix' use the baseline suffix "
        f"{baseline_suffix})\n",
        markdown_table(DESIGN_TABLE_HEADER, design_rows),
        "\n## D2. Baseline options (config.study.py `configs_update` block above `DESIGNS`)\n",
        "Before this block the file applies `templates.base`, `templates.model_final` and `templates.htm_cfg2_l0rsetevict` "
        "(the templates module was not available; the fully resolved options of a baseline run are in D2b). "
        "Values shown as <...> are computed from environment variables when a batch is launched.\n",
        markdown_table(["option", "value"], [[name, value] for name, value in shared_options.items()]),
        f"\n### D2b. Resolved options of a baseline HTM run ({baseline_run_name}, simulate.info)\n",
        markdown_table(["option", "value"],
                       [[name, value] for name, value in baseline_run_info.items()
                        if name.startswith(("htm_", "benchmark_binary", "random"))]),
        "\n## D3. Simulated system (run P9i-chats-vis16/0, 16 cores; cache and core parameters identical in all simulate.info files except where noted)\n",
        markdown_table(["parameter", "value", "source"], system_rows),
        "\nParameters that differ between simulate.info files (excluding cpu_name): "
        + (", ".join(f"{name}: {values}" for name, values in varying_options.items()
                     if name != "cpu_name") or "none") + "\n",
        "\n## D4. Benchmark command lines (bench_args in results_all.csv, status PASS)\n",
        markdown_table(["benchmark", "size", "cores", "bench_args"], command_rows)]
    write_text(f"{OUTPUT_DIR}/D_designs.md", "\n".join(markdown))
    return {"D designs": len(design_rows), "D baseline opts": len(shared_options),
            "D system": len(system_rows), "D bench cmds": len(command_rows)}


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    results = read_csv_rows(RESULTS_CSV)
    validation_rows = [row for row in read_csv_rows(VALIDATION_CSV) if row["status"] != "SKIPPED"]
    row_counts = {}

    table_a_rows = build_table_a(results)
    row_counts["A"] = len(table_a_rows)
    spot_check_table_a(results, table_a_rows)

    row_counts["B1"], row_counts["B2"] = build_table_b(results)

    with open(VALIDATE_FILE) as f:
        validate_source = f.read()
    checks = read_checks_from_docstring(validate_source)
    row_counts["C"] = build_table_c(validation_rows, checks)
    assert len(checks) == 9, checks

    row_counts.update(build_table_d(results, validate_source))

    print("row counts:", row_counts)
    for path in sorted(glob.glob(f"{OUTPUT_DIR}/*")):
        with open(path) as f:
            print(os.path.basename(path), sum(1 for _ in f), "lines")


if __name__ == "__main__":
    main()
