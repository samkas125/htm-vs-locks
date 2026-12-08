#!/usr/bin/env python3
"""
Print facts about the HTM visualizer timelines, as Markdown.

Input:  data/visualizer/*.txt, one trace per run (one state character per CPU
        per line, then tick, cycle and a CPU id list).
Output: per trace, to stdout: finish cycle per CPU, long stretches in state C,
        runs of state S, state symbols, commit and abort counts.

Example:
    python3 scripts/timeline_facts.py > timeline_facts.md
"""
import re
from pathlib import Path

TRACE_DIR = Path(__file__).resolve().parent.parent / "data" / "visualizer"

TRACES = [
    ("vis_chats.txt", "HTM (forwarding), vacation-l, 8 cores, seed 0"),
    ("vis_chats_nofwd.txt", "HTM (forwarding, fwd off), vacation-l, 8 cores"),
    ("vis_chats_no_prio.txt", "HTM (forwarding, no priority), vacation-l, 8 cores"),
    ("vis_chats_Rtry6.txt", "HTM (forwarding, 6 retries), vacation-l, 8 cores"),
    ("vis_chats_vach.txt", "HTM (forwarding), vacation-h, 8 cores"),
    ("vis_chats_vacl16_s0.txt", "HTM (forwarding), vacation-l, 16 cores, seed 0"),
    ("vis_chats_vacl16_s1.txt", "HTM (forwarding), vacation-l, 16 cores, seed 1"),
]

LONG_INTERVAL_CYCLES = 100000

TRANSACTIONAL_STATES = set("$CxXcLS")

LINE_PATTERN = re.compile(r"^(.*?)\s+(\d{6,})\s+(\d+)\s+\[(.*)\]\s*$")


class TraceLine:
    def __init__(self, line_number, states, tick, cycle, text):
        self.line_number = line_number
        self.states = states
        self.tick = tick
        self.cycle = cycle
        self.text = text


def parse_trace(path):
    with open(path) as trace_file:
        raw_lines = trace_file.read().split("\n")
    lines = []
    for line_number, text in enumerate(raw_lines, 1):
        match = LINE_PATTERN.match(text)
        if not match:
            continue
        states = match.group(1).split()
        lines.append(TraceLine(line_number, states, int(match.group(2)),
                               int(match.group(3)), text))
    return lines


def intervals_in_state(lines, cpu, state, keep_unfinished):
    """Return (first_index, end_index, exit_state) per stretch of `state` on a CPU."""
    intervals = []
    start = None
    for index, line in enumerate(lines):
        current = line.states[cpu]
        if current == state and start is None:
            start = index
        elif current != state and start is not None:
            intervals.append((start, index, current))
            start = None
    if start is not None and keep_unfinished:
        intervals.append((start, len(lines) - 1, "END"))
    return intervals


def format_lines(lines, start, end):
    return "\n".join(f"{line.line_number:>6}: {line.text}"
                     for line in lines[max(start, 0):end])


def end_of_work_per_cpu(lines, num_cpus):
    """Return {cpu: cycle of the first `+` after its last transactional state}."""
    end_of_work = {}
    for cpu in range(num_cpus):
        last_transactional = max(
            (i for i, line in enumerate(lines) if line.states[cpu] in TRANSACTIONAL_STATES),
            default=-1)
        for index in range(last_transactional + 1, len(lines)):
            if lines[index].states[cpu] == "+":
                end_of_work[cpu] = lines[index].cycle
                break
    return end_of_work


def describe_long_interval(lines, num_cpus, cpu, start_index, end_index, exit_state):
    start_cycle = lines[start_index].cycle
    end_cycle = lines[end_index].cycle
    print(f"### CPU{cpu} C {start_cycle} -> {end_cycle}, length {end_cycle - start_cycle}, exits into `{exit_state}`")

    last_stall_cycle = None
    for index in range(start_index - 1, -1, -1):
        if lines[index].states[cpu] == "S":
            last_stall_cycle = lines[index].cycle
            break
    state_before = lines[start_index - 1].states[cpu] if start_index > 0 else None
    print(f"- State just before entering C: `{state_before}`. "
          f"Last 'S' on this CPU before C: {last_stall_cycle if last_stall_cycle else 'none'}.")

    recent_states = [(lines[index].states[cpu], lines[index].cycle)
                     for index in range(start_index - 1, max(start_index - 7, -1), -1)]
    print(f"- CPU{cpu} states before C (most recent first): "
          + ", ".join(f"{state}@{cycle}" for state, cycle in recent_states))

    print("- Other CPUs' changes in the 200 cycles before exit:")
    found_change = False
    for index in range(end_index, 0, -1):
        if end_cycle - lines[index].cycle > 200:
            break
        for other in range(num_cpus):
            before = lines[index - 1].states[other]
            after = lines[index].states[other]
            if other != cpu and before != after and lines[index].cycle <= end_cycle:
                found_change = True
                print(f"  - CPU{other} {before}->{after} at cycle {lines[index].cycle}, "
                      f"{end_cycle - lines[index].cycle} cycles before")
    if not found_change:
        print("  - none")

    print("```\n" + format_lines(lines, end_index - 8, end_index)
          + "\n--- exit line is the first below ---\n"
          + format_lines(lines, end_index, end_index + 4) + "\n```\n")


def count_commits_and_aborts(lines, num_cpus):
    """Return per-CPU lists: commits (C->%), aborts (into x/X), lock completions (L->%)."""
    commits = [0] * num_cpus
    aborts = [0] * num_cpus
    lock_completions = [0] * num_cpus
    for index in range(1, len(lines)):
        for cpu in range(num_cpus):
            before = lines[index - 1].states[cpu]
            after = lines[index].states[cpu]
            if before == "C" and after == "%":
                commits[cpu] += 1
            if before == "L" and after == "%":
                lock_completions[cpu] += 1
            if after in "xX" and before not in "xX":
                aborts[cpu] += 1
    return commits, aborts, lock_completions


def describe_trace(file_name, description):
    lines = parse_trace(TRACE_DIR / file_name)
    num_cpus = len(lines[0].states)
    print(f"## {file_name}\n\nConfig: {description}. Parsed {len(lines)} lines, {num_cpus} CPUs.\n")

    end_of_work = end_of_work_per_cpu(lines, num_cpus)
    finish_order = sorted(end_of_work.items(), key=lambda item: item[1])
    print(f"1. Total cycles (last line): {lines[-1].cycle}. End of work per CPU "
          "(first `+` after its last transactional-state line): "
          + ", ".join(f"CPU{cpu}@{cycle}" for cpu, cycle in finish_order) + ".")
    if len(finish_order) >= 2:
        last_cpu, last_cycle = finish_order[-1]
        second_last_cpu, second_last_cycle = finish_order[-2]
        print(f"   Last CPU to reach `+`: CPU{last_cpu} at {last_cycle}; "
              f"all others have reached `+` by {second_last_cycle} (CPU{second_last_cpu}).")
    print("")

    c_intervals = {cpu: intervals_in_state(lines, cpu, "C", keep_unfinished=True)
                   for cpu in range(num_cpus)}

    def longest_summary(cpu):
        if not c_intervals[cpu]:
            return f"CPU{cpu}: none"
        start, end, exit_state = max(
            c_intervals[cpu], key=lambda interval: lines[interval[1]].cycle - lines[interval[0]].cycle)
        start_cycle, end_cycle = lines[start].cycle, lines[end].cycle
        return f"CPU{cpu}: {start_cycle}-{end_cycle} ({end_cycle - start_cycle}) -> {exit_state}"

    print("Longest `C` interval per CPU (start, end, length, exit): "
          + "; ".join(longest_summary(cpu) for cpu in range(num_cpus)) + "\n")

    long_intervals = [(cpu, interval) for cpu in range(num_cpus) for interval in c_intervals[cpu]
                      if lines[interval[1]].cycle - lines[interval[0]].cycle > LONG_INTERVAL_CYCLES]
    print(f"2. `C` intervals > {LONG_INTERVAL_CYCLES}: "
          + ("none" if not long_intervals else str(len(long_intervals))) + "\n")
    for cpu, (start_index, end_index, exit_state) in long_intervals:
        describe_long_interval(lines, num_cpus, cpu, start_index, end_index, exit_state)

    stall_runs = []
    for cpu in range(num_cpus):
        for start, end, next_state in intervals_in_state(lines, cpu, "S", keep_unfinished=False):
            stall_runs.append((cpu, lines[start].cycle, lines[end].cycle, next_state))
    stall_runs.sort(key=lambda run: run[1])
    print(f"4. `S` runs (CPU, first cycle in S, cycle it leaves S, next state): {len(stall_runs)}: "
          + (", ".join(f"CPU{cpu} {first}-{last} (->{next_state})"
                       for cpu, first, last, next_state in stall_runs) if stall_runs else "none")
          + "\n")

    symbols = sorted({state for line in lines for state in line.states})
    print("   State symbols present in file: " + " ".join(symbols) + "\n")

    commits, aborts, lock_completions = count_commits_and_aborts(lines, num_cpus)
    print("5. Counts (commit = line where CPU goes `C`->`%`; "
          "abort = line where CPU goes from a non-x/X state into x/X):")
    print(f"   commits per CPU: {commits} total {sum(commits)}; aborts per CPU: {aborts} total {sum(aborts)}; "
          f"extra `L`->`%` (lock-held completion, not counted as commit) per CPU: "
          f"{lock_completions} total {sum(lock_completions)}\n")
    print("---\n")


def main():
    for file_name, description in TRACES:
        describe_trace(file_name, description)


if __name__ == "__main__":
    main()
