# Changelog

## Unreleased

### Added

- `advanced` is not part of the manifest digest (update Girder together with the workers); technical parameters of the
  MRIQC and FreeSurfer manifests are marked `advanced` (press **Update** after Test on the admin page).
- **Requires Test + Approve:** the digest of the `fs-*` commands changed: **Test + Approve dei comandi fs-\***.
- FreeSurfer suite: ten more commands (`fs-*`) in the FreeSurfer image.
- Sidecar of an output named `_space-<modality>_` points to the input of that modality; transforms (`_from-`) have no
  `SpatialReference`. `.stats` and `.csv` at the root of an output folder are listed with the statistics.
- **Requires Test + Approve:** the FreeSurfer manifest declares `suite: freesurfer`, so its digest changed.
- **Fixed (data loss):** tools on the same session shared one working folder, removed at start and end: another
  command could delete a kept recon-all subject. The folder now carries the tool name, and only tools that declare
  `keep_subject_dir` use `DIADEMA_SUBJECTS_DIR`. Subjects kept by the previous version are moved on resume.
- The FreeSurfer image offers the manifests in `/opt/freesurfer-manifests` (`WORKER_MANIFEST_DIR`), no longer
  `WORKER_TOOLS=freesurfer`.
- Suite groups `statistics` and `conversion`; output extensions `.mgz .stats .annot .label .lta .csv`.
- `WORKER_MANIFEST_DIR`: the manifests of a tool or suite image; the worker offers only those.
- Manifest fields `suite` and `advanced`, wider `cli` names, `{entities}` and `{suffix}` in output names, more output
  extensions; `results.files` uploads to the datatype of the input. Update Girder before the workers.
- `OMP_NUM_THREADS`, `ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS`, `MKL_NUM_THREADS` and `OPENBLAS_NUM_THREADS` follow the
  CPU limit of the container for the commands of a suite (manifest with `suite` and no `limit: cpus` parameter),
  unless the image or the deployment sets them. Existing tools are unchanged.
- The job log (and the tool log among the derivatives) starts the tool output with the command actually run
  (`Command: ...`): subject and session labels are masked (`***`) and the working folders are replaced by
  `{input_dir}`, `{output_dir}`, `{work_dir}`.
- Peak memory of the container in the job log and in the provenance (#66).

### Fixed

- The tool log saved with the derivatives has no terminal colour codes (#75).
- Without a memory limit on the container the log says "not detected" instead of
  "limit unknown" (#75, #85).
- The worker collects the zombie processes left by a cancelled tool (#84).
- Tool version: longer timeout, one retry and `WORKER_TOOL_VERSION` of the image as fallback (#67).
- A log update lost for a network or server error is sent again (#68).
- MRIQC without an approved manifest gets CPU and memory limits from the container.
