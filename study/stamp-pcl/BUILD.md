# Building the lock-based STAMP kmeans binaries

Per-cluster-lock (PCL) kmeans:

| File | Purpose |
|---|---|
| `normal_pcl.c` | `kmeans/normal.c` with one spinlock per cluster instead of a transaction |
| `normal_pcl.diff` | `diff -u` of `normal.c` vs `normal_pcl.c` |
| `Makefile.htm.pcl` | Builds `kmeans.x86_64.htm.pcl` |

Binaries are x86_64, static, built natively with host `gcc` (same toolchain as
the binaries on the benchmarks disk image). No Docker.

## Requirements

- STAMP source tree: copy of `benchmarks-htm` from the disk image, without `*.o`. Build in `stamp/<benchmark>/`.
- `stamp/gem5` link to a directory with gem5 `util`, `include` and `src`.
  - Makefiles take `GEM5_ROOT` from `realpath(../gem5)`.
  - `util/m5/build/x86/out/libm5.a` must exist.
  - `src` is needed: `annotated_regions.h` is a relative symlink into it.
- `libs/handlers` sources from the artifact's gem5 tree, not the disk image (its copy lacks `annotated_regions.h`, which `m5iface.c` includes).

## 1. Abort-handler libraries

Each benchmark links `libaborthandlers-<HANDLER>.a`. Build three (`pcl` reuses `empty`):

```
export X86_CROSS_GCC_PREFIX=""
cd <STAMP root>/../gem5/gem5_path/benchmarks/benchmarks-htm/libs/handlers
for h in fallbacklock sgl empty; do
    make -j2 libaborthandlers ARCH=x86_64 HANDLER=$h
done
```

`Makefile.htm.common` also builds a missing library automatically.

## 2. PCL binary

Copy `normal_pcl.c` and `Makefile.htm.pcl` into the STAMP `kmeans` folder
(plus `Defines.common.mk` if changed), then:

```
export X86_CROSS_GCC_PREFIX=""
cd <STAMP root>/kmeans
make -j2 -f Makefile.htm.pcl ARCH=x86_64
```

- Output: `kmeans.x86_64.htm.pcl` (1825552 bytes).
- The makefile swaps `normal.c` for `normal_pcl.c` and links `libaborthandlers-empty.a` (`HANDLER = empty`).
- Build printed only the existing unused-result warnings.

## 3. Other lock binaries

Same folder, standard makefiles:

```
make -j2 -f Makefile.htm.sgl ARCH=x86_64      # kmeans.x86_64.htm.sgl
make -j2 -f Makefile.htm.empty ARCH=x86_64    # kmeans.x86_64.htm.empty
```

- The `empty` build is the SEQ binary: no synchronization, valid at 1 core only.
- It is the sequential baseline and the reference for the check below.
- `vacation` was built the same way, from the `vacation` folder.

## 4. Correctness check

Run `study/scripts/cmp.py` from the `kmeans` build folder (copy it there).

- Compares the cluster centers printed by the PCL binary with those from `kmeans.x86_64.htm.empty` run with `-p1`.
- Runs both from the `kmeans` folder with `-t0.05 -i inputs/random-n2048-d16-c16.txt`.
- Reports the largest difference between printed centers.

Native smoke run of the SGL and `empty` binaries:

```
./kmeans.x86_64.htm.sgl -p4 -m15 -n15 -t0.05 -i inputs/random-n2048-d16-c16.txt
```

`vacation`: `-c1 -n1 -q90 -u98 -r1024 -t64`. The m5 operations do not fault natively, so the binaries run outside gem5.

## 5. gem5

The binaries went only into a copy of the disk image, `benchmarks-x86_64-study.img`. The original image is unchanged.
