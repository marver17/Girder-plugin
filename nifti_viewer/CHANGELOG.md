# Changelog

All notable changes to the **girder-nifti-viewer** plugin are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Layer viewer (`#nifti/compare?items=<id1>,<id2>,...`, first item is the base): NIfTI/MGZ overlays,
  label maps (FreeSurfer LUT, generic, BIDS `*_dseg.tsv`), multiplanar/3D views, "Add layer" button.
- Layer viewer: subject/session selector with search and previous/next (keys P/N); layers are matched by BIDS
  name in the new session; layers missing there are remembered and come back. The 4D frame is in the URL.
- Layer viewer: double click to enlarge a view, optional 3D render, crosshair/interpolation/top-layer keys,
  collapsible layer cards, 4D frame selector, parallel loading and one redraw per frame.

### Fixed
- int32/float label maps (e.g. `aparc+aseg.mgz`) drawn with wrong colours, filled and outlined: integer
  values are converted to 16 bit.
- The volume cache is limited by decoded memory (1.5 GB), not by compressed file size.
- A shared link is no longer rewritten without the layers that failed to load.

## [1.0.0] - 2026-06-30

First stable release.

### Added
- NIfTI viewer for Girder with BIDS-aware browsing.
- Advanced metadata search over neuroimaging items.

### Changed
- Reconciled the package version (previously inconsistent between `setup.py`
  and `pyproject.toml`) to a single source of truth.

### Fixed
- Escaped the search regular expression to avoid ReDoS.
- Made upload parsing non-blocking.
- Removed the dead integration toward the deprecated `nifti_qc` plugin.
