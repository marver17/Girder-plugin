# Changelog

## [Unreleased]

### Added
- `GET bids_import/datasets` returns a `summary` for each dataset (subjects, sessions, images per datatype,
  raw data size, last validation), limited to what you can read; `summary=false` leaves it out.

### Fixed
- The structure check warns about truncated or corrupt `.nii.gz` files (`CORRUPT_GZIP`) (#90).

## [1.0.0b1] - 2026-12-25 (beta)

- **Changed:** the plugin moves to beta (`1.0.0b1`).

### Fixed
- Non-finite numbers or oversized cells in `participants.tsv` no longer break indexing or item responses.
- A failing dataset index no longer turns a promotion into a 500 nor skips the NIfTI ingest.
- Concurrent promotions of the same staging folder are refused with 409; a claim older than 30 minutes
  is considered abandoned.
- An extremely nested `dataset_description.json` is reported as invalid instead of returning 500.
