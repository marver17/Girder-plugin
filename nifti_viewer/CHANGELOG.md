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
- Layer viewer: FreeSurfer surfaces (`lh/rh.white` yellow, `lh/rh.pial` red) as outlines on the slices, from
  `derivatives/*/…/surf/` of the same subject and session. Shown only over the base `T1.mgz` when it is aligned
  to the axes; the `c_ras` offset is taken from the base when the file footer has none. A "Surfaces" group
  lists them; the URL keeps the visible ones in `surfaces=`. Only the surfaces of the base's own `<recon>/surf`
  folder; the base must be a FreeSurfer volume (`T1`, `brainmask`, `wm`, ...) aligned to the axes.
- Layer viewer: warning and surfaces off by default when WebGL runs in software (SwiftShader, llvmpipe).

### Fixed
- int32/float label maps (e.g. `aparc+aseg.mgz`) drawn with wrong colours, filled and outlined: integer
  values are converted to 16 bit.
- The volume cache is limited by decoded memory (1.5 GB), not by compressed file size.
- A shared link is no longer rewritten without the layers that failed to load.
- Non-finite header or sidecar numbers are stored as null (they made item listing and search return 500).
  Items already stored with non-finite values need `parseNifti` again (or a re-ingest of their folder).

### Security
- Only the NIfTI header is read (no full copy to disk); JSON sidecars over 1 MB are ignored.
- `parseNifti` returns the permission-filtered item, and its errors no longer expose server paths.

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
