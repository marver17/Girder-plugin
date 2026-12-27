# MRIQC

Image quality metrics for T1w, T2w, BOLD and DWI. Runs on a session, or on a subject without sessions (its datatype folders, such as `anat/`). Source: `hive-worker/hive_worker/manifests/mriqc.yaml`.

**Parameters** (Python name, command-line flag, default). Read the live list with `h.mriqc.usage()` or
`girder-bids tools mriqc`.

| Parameter | Flag | Default | Note |
|---|---|---|---|
| `modality` | (filter) | all | One or a list of T1w, T2w, bold, dwi |
| `nprocs` | `--nprocs` | all CPUs of the container | Parallel processes, 1 to 128 |
| `omp_nthreads` | `--omp-nthreads` | (empty) | Threads per process |
| `mem_gb` | `--mem-gb` | 90% of container memory, in whole GB | Memory limit. Use a whole number: MRIQC rejects decimals |
| `species` | `--species` | human | human or rat |
| `fd_thres` | `--fd_thres` | 0.2 mm | BOLD outlier threshold |
| `despike`, `deoblique`, `ants_float`, `fft_spikes_detector`, `verbose_reports` | boolean flags | see usage | BOLD and report options |
| `random_seed` | `--random-seed` | (empty) | Fix it to repeat a run |
| `timeout` | (manifest) | 1800 s | 5 to 30 minutes typical |

**Output:** `derivatives/mriqc-<variant>/` in the nearest BIDS dataset above the session, or `derivatives/mriqc/` with default parameters and no variant ([Variants](../user/variants.md)). Metrics in `results()`, reports at the root of the download. See [Variants](../user/variants.md).
On a subject without sessions the names have no `ses-`: the report `sub-01_T1w.html` is at the root of `derivatives/mriqc/` (or `derivatives/mriqc-<variant>/`), the metrics in `sub-01/anat/`.

**Memory:** the manifest (v7) asks for 12 GiB. A worker with a lower limit gets no MRIQC job.

**Limits:** long BOLD series take longer; `start_idx` and `stop_idx` are deprecated in MRIQC.

```python
run = h.mriqc.run(ses, modality=["T1w", "T2w"])   # needs the manifest to allow a list (it does)
```

!!! warning "To verify"
    The example launch above was not run. The parameter table comes from the approved manifest on the development
    stack.
