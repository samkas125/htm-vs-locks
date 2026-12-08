# When Does HTM Beat Locks?

15-418 final project by Samatva Kasat and Pritha Tiwari. Compares hardware
transactional memory (HTM) designs with lock-based versions of STAMP `kmeans`
and `vacation`, simulated in gem5.

Only this `study/` folder is ours. The rest of the repo is the CHATS artifact
(https://github.com/nikiitin/MICRO24-521, commit `18ac4e3`), unchanged: we did
not modify gem5, the coherence protocol or the artifact's scripts.

## Layout

| Path | Contents |
|---|---|
| `configs/config.study.py` | Designs and job generator config |
| `stamp-pcl/` | Per-cluster-lock kmeans and how the lock binaries were built |
| `scripts/validate.py` | Checks every run folder, writes `results/validation.csv` |
| `scripts/extract_results.py` | Builds `data/results_all.csv` from the run folders |
| `scripts/make_figures.py` | Report figures, into `figures/` |
| `scripts/make_appendix.py` | Appendix tables, into `appendix/` |
| `scripts/timeline_facts.py` | Facts from the visualizer traces |
| `scripts/cmp.py` | Checks PCL kmeans output against the sequential build |
| `scripts/names.py` | Report names for the design ids |
| `data/` | `validation.csv`, `results_all.csv`, visualizer traces |

## Design names

The report and figures use readable names. The code, configs and CSVs use the
short ids (`scripts/names.py` maps them).

| Id | Name in report |
|---|---|
| `SEQ` | SEQ (sequential) |
| `SGL` | SGL (single global lock) |
| `GL` | GL (lock via HTM fallback) |
| `PCL` | PCL (per-cluster locks) |
| `HTM` | HTM (requester-wins) |
| `RS` | HTM (requester-stalls) |
| `CHATS` | HTM (forwarding) |
| `CHATS_NOFWD` | HTM (forwarding, fwd off) |
| `CHATS_NOPRIO` | HTM (forwarding, no priority) |
| `CHATS_R6` | HTM (forwarding, 6 retries) |
| `STRICT` | HTM (strict tracking) |
| `OVF1` | HTM (overflow tracking) |
| `HTM_L1S` | HTM (requester-wins), 128 KiB L1 |
| `OVF1_L1S` | HTM (overflow tracking), 128 KiB L1 |

## Running

Simulations use the artifact's Docker setup, at commit `18ac4e3`. Inside the
container:

```
cd /gem5/gem5_path/scripts/run-scripts
CONFIGS=HTM,CHATS BENCHES=kmeans-h NCPUS=1,8,16 \
    python3 gem5_gen_scripts.py --config-file /gem5/study/configs/config.study.py --enqueue
```

See the docstring of `config.study.py` for all settings. Runs go to the
repo's `results/`.

The SGL, SEQ and PCL designs need lock binaries that are not in this repo.
Build them and add them to a copy of the disk image as in `stamp-pcl/BUILD.md`.

Analysis, from this folder:

```
pip install -r scripts/requirements.txt
python3 scripts/validate.py
cp ../results/validation.csv data/
python3 scripts/extract_results.py
python3 scripts/make_figures.py
python3 scripts/make_appendix.py
```

`make_figures.py` and `timeline_facts.py` need only `data/`. The others also
need the run folders in `results/`.
