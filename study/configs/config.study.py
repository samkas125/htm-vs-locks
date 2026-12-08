#!/usr/bin/python3
"""
Config file for the CHATS artifact's job generator (gem5_gen_scripts.py).
Defines the designs we compare and creates one gem5 job per combination of
design, benchmark, core count and seed.

Environment variables:
    CONFIGS     designs to run, names from DESIGNS       default: HTM
    BENCHES     STAMP benchmarks                         default: kmeans-l,kmeans-h
    SIZE        small or medium                          default: medium
    NCPUS       core counts                              default: 16
    SEEDS       random seeds                             default: 0
    ISOCHECK    1 = HTM isolation checker (not CHATS)    default: 0
    EXITROI     0 = keep running after the measured region
    MEM         memory model; use DDR4_2400_8x8 with EXITROI=0
    VIS         1 = write the HTM visualizer trace
    OUTPUT_DIR  folder for the run folders

Example, inside the artifact's Docker container:
    cd /gem5/gem5_path/scripts/run-scripts
    CONFIGS=HTM,CHATS BENCHES=kmeans-h NCPUS=1,8,16 \\
        python3 gem5_gen_scripts.py --config-file /gem5/study/configs/config.study.py --enqueue

gem5 cache names: L0 is the L1 data cache, L1 is the private L2.
"""
import os

import templates
from gem5_run import configs_set, configs_update, configs_vary, Vary, get_benchmarks
from options import *


def read_list(env_var, default):
    value = os.getenv(env_var, default)
    return [item.strip() for item in value.split(",") if item.strip()]


def read_ints(env_var, default):
    return [int(item) for item in read_list(env_var, default)]


def env_flag(env_var, default):
    return os.getenv(env_var, default) == "1"


# shared settings
configs_set(templates.base)
configs_update(templates.model_final)
configs_update(templates.htm_cfg2_l0rsetevict)

configs_update({
    cpu_model: "DerivO3CPU",
    enable_kvm: os.getenv("KVM_ACTIVE", "true").lower() == "true",
    work_warmup_active: False,
    build_type: "opt",
    htm_visualizer: env_flag("VIS", "0"),
    htm_isolation_checker: env_flag("ISOCHECK", "0"),
    exit_at_roi_end: env_flag("EXITROI", "1"),
    htm_precise_read_set_tracking: True,
    htm_reload_if_stale: True,
    htm_l0_downgrade_on_l1_gets: True,
    htm_trans_aware_l0_replacements: True,
    htm_trans_aware_l1_replacements: True,
    disable_transparent_hugepages: True,
    rm_ckpt_after_sim: True,
})

if os.getenv("MEM"):
    configs_update({memory_type: os.getenv("MEM")})

# baseline HTM
configs_update({
    htm_binary_suffix: ".htm.fallbacklock",
    htm_disable_speculation: False,
    htm_lazy_vm: True,                   # lazy versioning
    htm_eager_cd: True,                  # eager conflict detection
    htm_conflict_resolution: "requester_wins",
    htm_max_retries: 6,                  # then fallback lock
    htm_allow_early_value_forwarding: False,
    htm_allow_read_set_l0_cache_evictions: True,
    htm_allow_read_set_l1_cache_evictions: False,
    htm_allow_read_set_l2_cache_evictions: False,
    htm_allow_write_set_l0_cache_evictions: False,
    htm_allow_write_set_l1_cache_evictions: False,
    htm_allow_write_set_l2_cache_evictions: False,
})


# designs (only options that differ from the baseline)
LOCK_DISK_IMAGE = "/gem5/gem5_path/x86_64/disks/benchmarks-x86_64-study.img"  # has lock binaries


def lock_binary(suffix):
    return {htm_binary_suffix: suffix, benchmarks_disk_image: LOCK_DISK_IMAGE}


RS = {
    htm_conflict_resolution: "requester_stalls_cda_base",
    htm_max_retries: 64,
}

CHATS = {
    htm_conflict_resolution: "requester_loses",
    htm_max_retries: 32,
    htm_allow_early_value_forwarding: True,
    htm_fwd_mechanism: "WN_DM",
    htm_prio_mechanism: "numeric",
    htm_allowed_data_fwd: "no_write_in_flight",
    htm_fwd_cycle_solve_strategy: "abort",
    htm_max_consumed_blocks: 16,
    htm_cycles_to_validate: 50,
}

OVF1 = {htm_allow_read_set_l1_cache_evictions: True}
SMALL_L1 = {cache_l1d_size: 128 * 1024, cache_l1d_assoc: 8}

HYBRID_STALL = {
    htm_conflict_resolution: "requester_stalls_cda_hybrid",
    htm_max_retries: 64,
}

EAGER_VERSIONING = {
    htm_lazy_vm: False,
    htm_allow_write_set_l0_cache_evictions: True,   # required by gem5
    htm_allow_write_set_l1_cache_evictions: True,
    htm_allow_write_set_l2_cache_evictions: True,
}

DESIGNS = {
    # locks
    "SEQ": lock_binary(".htm.empty"),    # 1 core only
    "SGL": lock_binary(".htm.sgl"),
    "PCL": lock_binary(".htm.pcl"),
    "GL": {htm_disable_speculation: True},   # always fallback lock

    # conflict resolution
    "HTM": {},   # HTM (requester-wins)
    "RS": RS,   # HTM (requester-stalls)
    "CHATS": CHATS,   # HTM (forwarding)

    # HTM (forwarding) ablations
    "CHATS_NOFWD": {   # HTM (forwarding, fwd off)
        htm_conflict_resolution: "requester_loses",
        htm_max_retries: 32,
        htm_allow_early_value_forwarding: False,
        htm_prio_mechanism: "numeric",
    },
    "CHATS_R6": {**CHATS, htm_max_retries: 6},   # HTM (forwarding, 6 retries)
    "CHATS_NOPRIO": {**CHATS, htm_prio_mechanism: "no_prio"},   # HTM (forwarding, no priority)

    # read-set capacity
    "STRICT": {htm_allow_read_set_l0_cache_evictions: False},   # HTM (strict tracking)
    "OVF1": OVF1,   # HTM (overflow tracking)
    "HTM_L1S": SMALL_L1,   # HTM (requester-wins), 128 KiB L1
    "OVF1_L1S": {**OVF1, **SMALL_L1},   # HTM (overflow tracking), 128 KiB L1
    "OVERFLOW": {**OVF1, htm_allow_read_set_l2_cache_evictions: True},   # crashes gem5

    # versioning (all crash gem5)
    "EL": {**HYBRID_STALL, **OVF1},
    "EE": {**HYBRID_STALL, **EAGER_VERSIONING, **OVF1,
           htm_allow_read_set_l2_cache_evictions: True},
    "EE_RW": EAGER_VERSIONING,
    "EE_RS": {**RS, **EAGER_VERSIONING},
}


chosen_designs = read_list("CONFIGS", "HTM")
unknown_designs = [name for name in chosen_designs if name not in DESIGNS]
if unknown_designs:
    raise SystemExit(f"Unknown CONFIGS {unknown_designs}; choose from {list(DESIGNS)}")
configs_vary(*[DESIGNS[name] for name in chosen_designs])

configs_update({
    num_cpus: Vary(*read_ints("NCPUS", "16")),
    benchmark: Vary(*get_benchmarks(suite="stamp",
                                    size=os.getenv("SIZE", "medium"),
                                    name=read_list("BENCHES", "kmeans-l,kmeans-h"))),
    random_seed: Vary(*read_ints("SEEDS", "0")),
})

output_dir = os.getenv("OUTPUT_DIR")
if output_dir:
    configs_update({output_directory_base: os.path.realpath(output_dir)})
