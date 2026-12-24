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
- Side-by-side view (`#nifti/compare?panels=...`): up to 4 panels with their own images, each with a subject/session
  picker to add volumes. The cursor is shared in mm for the same subject (with a warning if the sessions differ) or
  for the same template space (MNI, fsaverage, ...); otherwise it follows the relative position of each volume,
  with a warning that names the other subject. Candidates show their path in the dataset. "Side by side" in the
  layer viewer, "Add panel", "Close panel" and "Single view". Surfaces, labels, remembered layers and the 3D render
  are not in the panels yet (the 3D button is disabled there; 3D stays in the single view).

### Fixed
- Side by side: closing a panel while its volumes load no longer breaks it; the last filled panel closed leaves
  the link without the closed panel; the same item cannot be added twice to a panel; a failed load clears the
  panel status; the 4D arrows, M, V and double click work per panel as in the single viewer.
- int32/float label maps (e.g. `aparc+aseg.mgz`) drawn with wrong colours, filled and outlined: integer
  values are converted to 16 bit.
- The volume cache is limited by decoded memory (1.5 GB), not by compressed file size.
- A shared link is no longer rewritten without the layers that failed to load.
- Non-finite header or sidecar numbers are stored as null (they made item listing and search return 500).
  Items already stored with non-finite values need `parseNifti` again (or a re-ingest of their folder).

### Changed
- Layer viewer: the rendering code shared with the side-by-side view (label conversion, layer style, cursor text)
  moved to `utils/render.js`; `loadLayer` in `models/layerSources.js`. No change in behaviour.
- The subject picker takes a `keys` option: the P/N keys are off for the picker inside a side-by-side panel.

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
