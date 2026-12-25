# Changelog

## [Unreleased]

### Version 1.0.0b1 (beta)
- **Changed:** the plugin moves to beta (`1.0.0b1`).

### Fixed
- Non-finite numbers or oversized cells in `participants.tsv` no longer break indexing or item responses.
- A failing dataset index no longer turns a promotion into a 500 nor skips the NIfTI ingest.
- Concurrent promotions of the same staging folder are refused with 409; a claim older than 30 minutes
  is considered abandoned.
- An extremely nested `dataset_description.json` is reported as invalid instead of returning 500.
