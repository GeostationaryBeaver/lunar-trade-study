# Speed: measurements and prototypes

For the [performance task](../../docs/tasks/performance.md). `bench.py` times and checks the prototypes in `kernels.py` against `src/`. They need `numba`, which is not in `requirements.txt`.

`config40.yaml` has 40 satellites, and its users are still 500 km from the site. Eight of them sit 0.01° in RAAN from where older timings had them, because the loader rejects satellites that start in the same place.

Measured 2026-12-31 with held ISLs. Milliseconds at 15 / 40 satellites, 11,803 timesteps, Numba on 11 threads unless marked serial. Runs vary by up to about 30%.

| Hot spot | `src/` now | NumPy | Numba |
|---|---|---|---|
| User visibility | 1487 / 3016 | 25 / 57 | 1.8 / 4.0 |
| ISL pair check | 4140 / 28649 | 32 / 261 | 1.0 / 10.2 |
| ISL capacity | 1790 / 7211 | 9 / 71 | 1.4 / 9.3 |
| Steps in view (once per design) | 27 / 46 | not tried | 1.0 / 18, serial |
| Link selection | 493 / 3184 | not tried | 9.2 / 44, serial |
| Routing | 465 / 662 | not tried | 3.2 / 14 |
| PNT | 944 / 1788 | 8.6 / 17 | 0.3 / 0.5 |

- **Whole Monte Carlo sample, geometry reused:** 6.29 s to 17 ms at 15 satellites (geometry once: 139 ms); 16.79 s to 92 ms at 40 (geometry once: 313 ms). On one thread: 30 ms and 176 ms.
- **Link selection is serial,** because each step starts from the links held before. Use the cores by running samples in parallel instead.
- **Order of work:** with 3 samples and a saved ISL file, visibility takes 40%, ISL capacity 19%, PNT 12%, routing 6.6%, link selection 6.2%, DTE rates 5%. [SPEED-01](../../docs/tasks/performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba) turns this into steps.
- **Compile cost:** about 4 s for the first full evaluation in a process.
- **Scarce terminals stay slow.** The repair step in link selection is still Python. At 40 satellites and 1,181 timesteps, a sample takes 8 ms with 3 terminals each, 103 ms with 2, and 8.5 s with 1. Compile the repair only if such designs are swept.
- **Mixed ISL types** that can't link to each other never form one network, so links are chosen again at every step. Results stay right and switching stays low, but it is slower.
- **Memory:** 80,025 timesteps at 40 satellites peak at 2.8 GB.
- **From the older, pre-refactor tests, not rerun:**
  - GPU: the pair check at 40 satellites and 80k steps took 36 ms with Numba, 267 ms with PyTorch on the Mac GPU.
  - Processes: 40 designs × 20 samples took 7.1 s in one multi-threaded process and 3.1 s with 10 workers, plus 3–4 s of startup. Use one Numba thread per worker.
