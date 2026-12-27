# Changelog

## Unreleased

### Added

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
