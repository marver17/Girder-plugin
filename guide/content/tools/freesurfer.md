# FreeSurfer (recon-all)

Cortical and subcortical reconstruction. Runs on a session, or on a subject without sessions. Needs a valid `freesurfer_license.txt` on the worker.
Source: `hive-worker/hive_worker/manifests/freesurfer.yaml`.

**Main parameters** (Python name, flag, default). Full list: `h.freesurfer.usage()`.

| Parameter | Flag | Default | Note |
|---|---|---|---|
| `directive` | (stage) | `-all` | Stages: `-autorecon1`, `-autorecon2`, `-autorecon2-cp`, `-autorecon2-wm`, `-autorecon3`, ... Later stages need the subject folder kept on the worker (`keep_subject_dir`) |
| `openmp` | `-openmp` | 4 | Threads, 1 to 32, capped at the container CPUs |
| `hemi` | `-hemi` | both | lh or rh |
| `three_t` | `-3T` | false | 3T data |
| `hires` | `-hires` | false | Native high resolution |
| `mprage` | `-mprage` | false | MP-RAGE protocol |
| `parallel` | `-parallel` | false | Hemispheres in parallel |
| `flags` | (list) | empty | Advanced flags, for example `-qcache` |
| `timeout` | (manifest) | 36000 s | A full `-all` run takes hours |

**Memory:** the manifest (v5) asks for 30 GiB (the peak of `recon-all` 8.1 is about 26 GiB). A worker with a lower limit
gets no FreeSurfer job.

**Input files:** three roles, each with its flag in recon-all:

- `t1w` (`-i`): the server takes the T1w when there is only one. With several, choose with `selection`
  ([Several images for one input](../user/launch-tool.md#several-images-for-one-input)) or pass the ids, up to 10:
  `t1w=[id1, id2]`.
- `t2w` (`-T2`): the server takes the T2w when there is only one; with several, choose as above. Pass `t2w="none"` to
  run without it.
- `flair` (`-FLAIR`): **not used unless you pass it.** The server does not pick a FLAIR by itself. To run with a FLAIR,
  pass `flair=<id>` (a file id, or an item id with one NIfTI file).

!!! warning "FLAIR is not automatic"
    A run without `flair=` is a T1w (and T2w, if present) reconstruction. It does not use the FLAIR of the session.
    The web form, under **Files to process**, offers one or more **T1w** files (Ctrl or Cmd click), one **T2w** and one
    **FLAIR**. **FLAIR** starts empty: choose it to use it, and set **T2w** to *none*, because only one of the two can
    refine the pial surface.

## Other FreeSurfer commands

The FreeSurfer 8.1.0 worker also offers these commands. Each one needs **Test** and **Approve** in **Workers** before
it can be launched, and writes to its own folder, `derivatives/<tool>/`.

| Tool | Command | Images | Result |
|---|---|---|---|
| `fs-synthstrip` | `mri_synthstrip` | T1w, T2w or FLAIR | Skull-stripped image and brain mask |
| `fs-synthseg` | `mri_synthseg` | T1w, T2w or FLAIR | Segmentation, volumes, quality scores |
| `fs-synthsr` | `mri_synthsr` | T1w, T2w or FLAIR | Synthetic 1 mm MP-RAGE (not an acquisition) |
| `fs-hypothalamus` | `mri_segment_hypothalamic_subunits` | T1w | Hypothalamic subunits and volumes |
| `fs-sclimbic` | `mri_sclimbic_seg` | T1w | Subcortical limbic structures |
| `fs-nu-correct` | `mri_nu_correct.mni` | T1w | Bias field corrected image |
| `fs-easyreg` | `mri_easyreg` | T2w or FLAIR, and T1w | Image registered to the T1w, fields |
| `fs-samseg` | `samseg` | T1w, optional T2w and FLAIR | The output folder of `samseg`, FreeSurfer names |
| `fs-recon-clinical` | `recon-all-clinical.sh` | T1w, T2w or FLAIR | Subject folder, as recon-all |
| `fs-robust-register` | `mri_robust_register` | T2w or FLAIR, and T1w | Transform (`.lta`) and registered image |

`h.fs_synthstrip.usage()` or `girder-bids tools fs-synthstrip` lists the parameters.

!!! warning "To verify"
    None of these commands was run yet. Options come from the help of each command; some output names, memory and
    times still need a real run.

**Output:** `derivatives/freesurfer-<variant>/` in the nearest BIDS dataset above the session (or `derivatives/freesurfer/` with default parameters and no variant ([Variants](../user/variants.md))), with the subject folders. A subject without sessions has a `sub-XX/` folder with no `ses-` level. The client downloads them as a SUBJECTS_DIR. See [Variants](../user/variants.md).

```python
run = h.freesurfer.recon_all(ses, directive="-all", openmp=8, three_t=True, flags=["-qcache"])
print(run.command())   # indicative command; the worker composes the real one
```

!!! warning "To verify"
    No FreeSurfer job was run for this guide (it takes hours). The parameter list comes from the approved manifest.
