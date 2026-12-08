# When Does HTM Beat Locks?

15-418 final project. Compares hardware transactional memory (HTM) designs with
lock-based versions of STAMP `kmeans` and `vacation`, simulated with the CHATS
gem5 artifact this repo is forked from.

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
| `data/` | `validation.csv`, `results_all.csv`, visualizer traces |

## Running

Simulations use the artifact's Docker setup. Inside the container:

```
cd /gem5/gem5_path/scripts/run-scripts
CONFIGS=HTM,CHATS BENCHES=kmeans-h NCPUS=1,8,16 \
    python3 gem5_gen_scripts.py --config-file /gem5/study/configs/config.study.py --enqueue
```

See the docstring of `config.study.py` for all settings. Runs go to the
repo's `results/`.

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
