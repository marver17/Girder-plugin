# LST-AI

MS white matter lesion segmentation from T1w and FLAIR. **Research result, not a diagnosis.** Runs on a session, or on a subject without sessions (files then have no `ses-` in their folder or name).
Source: `hive-worker/hive_worker/manifests/lstai.yaml` (manifest v3 on the development stack).

**Parameters** (Python name, flag, default). Full list: `h.lstai.usage()`.

| Parameter | Flag | Default | Note |
|---|---|---|---|
| `device` | `--device` | cpu | `cpu`, or `0` for the first GPU of the worker |
| `threshold` | `--threshold` | 0.5 | 0.1 to 0.9; lower is more sensitive |
| `lesion_threshold` | `--lesion_threshold` | 0 | Minimum lesion size in mm³ |
| `clipping_min`, `clipping_max` | (python) | 0.5, 99.5 | Percentiles |
| `fast_mode` | `--fast-mode` | false | Faster skull stripping |
| `stripped` | `--stripped` | false | Inputs already skull stripped |
| `segment_only` | `--segment_only` | false | No regional mask, no per-region statistics |
| `probability_map` | `--probability_map` | false | Save probability maps |
| `threads` | `--threads` | container CPUs | 1 to 32 |
| `timeout` | (manifest) | 14400 s | Minutes on GPU, possibly hours on CPU |

**Input files:** `t1w` (`--t1`), `flair` (`--flair`).

**Output:** `derivatives/lstai-<variant>/` in the nearest BIDS dataset above the session (or `derivatives/lstai/` with default parameters and no variant ([Variants](../user/variants.md))). The result is a lesion mask in FLAIR space and its statistics. See [Variants](../user/variants.md).

!!! warning "To verify"
    No LST-AI job was run for this guide. The manifest v3 is approved on the development stack; check its outputs
    on a real run before you describe them.

## Memory

The manifest asks for 16 GiB. A worker with a lower limit gets no LST-AI job.
