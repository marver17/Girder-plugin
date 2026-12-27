# Changelog

## Unreleased

### Added

- `selection=` (`--selection`) for tools with one image per input, `<role>="none"` to leave an optional input empty,
  and the `AmbiguousInputs` error.
- Suites of commands: `h.<suite>` lists them, `h.<suite>.<Command>.run(...)` launches one; `girder-bids tools` groups
  by suite. `h.<tool>` is unchanged.
- `girder-bids cancel ID` (job or batch). `girder-bids job ID` and `h.job(ID)` accept a batch id; new `h.batch(ID)` (#72).
- `girder-bids run` and `job` print subject/session, folder and job id of each job of a batch; `--mask` hides the
  labels (#72). A tool parameter called `mask` can only be passed from Python.
- `Dataset.name` (#76).

### Changed

- `h.datasets()` and `girder-bids datasets` leave out derivative datasets (`datasetType="derivative"` lists them) (#76).
- `girder-bids download-derivatives` exits with 1 when only metadata and logs, or nothing, were downloaded (#76).
- `girder-bids tools TOOL` shows command-line options instead of the Python signature (#76).
- `usage()` shows `h.<tool>.run(...)` (#87).

### Fixed

- `job ID --wait` (and `wait()`) on a job whose session folder was deleted reports the job status and that the folder
  no longer exists, instead of `400 Invalid folder id` (#78).
- `download_derivatives` finds `derivatives/<tool>/` also when it records the default parameters as a variant (#96).

## 1.0.0b2 - 2026-12-26

### Fixed

- `girder-bids job <id>` (text and `--json`, field `message`) and the `wait()` timeout say why a job is still queued
  (who launched it and administrators only). New `Run.queue_reason()` (#80).
- `Run.download()` (and `Batch.download()`) includes the `README` of the derivative, as `download_derivatives()` (#82).
- `wait()` (job and batch) and `status()` no longer stop at the first transient error of Girder. HTTP 500, 502,
  503 and 504, connection errors, read timeouts and broken chunked responses are retried with growing waits (5, 10,
  20, 40, then 60 s), with a warning per retry. 4xx errors and SSL certificate errors raise at once. The budget
  `wait(..., retry_for=900)` (seconds, measured on the clock from the first error, reset by each good answer; `0`
  disables it) applies per request, and the `timeout` of `wait()` is respected during retries. After the budget the
  error is `GirderUnavailable`, a subclass of `GirderBidsError`. The jobs keep running on the server meanwhile.
- Launching, cancelling and downloading are never retried. `girder-bids job <id>` without `--wait` reads the status
  once, without retries. A batch whose job failed is reported as `BatchFailed` even if Girder is down at that moment.
- A `wait()` timeout on a job that is still queued says so ("no worker has taken it yet") instead of "keeps
  running" (#73).
- `girder-bids` error messages show CLI commands (`--force`, `--replace`, `girder-bids job ID`) instead of Python
  calls, and no longer end with a double period (#74).

## 1.0.0b1 - 2026-12-25

### Added

- Datasets without sessions: `Subject.units()` and `Dataset.units()` return the sessions, or the subject itself when
  it has data folders and no `ses-*` folder. Such a unit can be launched, waited for and downloaded like a session;
  its `label` is `None`.

### Changed

- Only `sub-<label>` and `ses-<label>` folders (with a hyphen) are recognised, as on the server: `sub_01` and
  `ses_01` are no longer listed.
- `connect(api_key=...)` sends the key in the request body instead of the query string, so it no longer appears
  in HTTP access logs.
