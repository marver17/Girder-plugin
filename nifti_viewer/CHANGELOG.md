# Changelog

All notable changes to the **girder-nifti-viewer** plugin are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed
- **Security:** `ProtocolName` and `SeriesDescription` (free text) are no longer searchable; they are still shown in the
  image metadata to whoever can read the item (#52).

### Fixed
- Side-by-side panels of different subjects: the linked cursor follows the same relative position along the anatomical
  axes of each field of view, even when the volumes have different orientations (for example a FreeSurfer `.mgz` next to a RAS NIfTI). Before, the position was
  matched on voxel indices, which could mirror left and right and swap axes.

## [1.1.0b2] - 2026-12-26 (beta)

### Fixed
- Rotating the 3D view is smoother: while dragging, the viewer draws once per frame instead of several times per mouse
  move.
- The bundled FreeSurfer color table keeps only FreeSurfer's own labels (sections citing other sources removed) and
  ships with `FreeSurferColorLUT.LICENSE.txt` (FreeSurfer Software License, Part B).
- The orientation letters (A, R, …) no longer sit on the image at mid-edge: they go to the top-left corner of each
  slice (first letter = left edge of the screen, second = top edge, e.g. `RA`). They can be hidden with
  **Orientation labels (L)** in the viewer and with the **Labels** button on the item page; the choice is remembered
  on reload (browser storage, key `girder.nifti_viewer.orientationLabels`). The item page does not use the L key.
- Adding a third panel no longer replaces the "Not available for …" notice: the viewer's notices stack on one line.
- Reloading `#nifti/compare` now highlights the **Viewer** entry of the menu.

## [1.1.0b1] - 2026-12-25 (beta)

- **Changed:** the next version is `1.1.0b1` (beta): the single viewer with linked panels is a large change over
  `1.0.0`. The rest of the suite moves to `1.0.0b1`.

### Added
- **Viewer** entry in the left menu (signed-in users): the viewer opens empty and asks to choose a NIfTI or MGZ
  item (Girder's folder browser, other files refused); after the choice it works as when opened from an item.
- QC review mode (`#nifti/review?set=&case=`): the cases of a BIDS Hive QC set, one at a time, with an outcome panel
  (1/2/3 pass/fail/review, reasons, note, Save with Ctrl+Enter), file names and the radiological convention always
  visible, the outcome locked until the required layers are loaded, flicker of the overlays (F), Space/Z for the
  next/previous case. Other images, subjects, drag and drop and LUT items cannot be opened while reviewing. The data
  come from a source registered by another plugin (`registerReviewSource`).

### Changed
- With 3 or 4 panels the viewer switches to the axial plane (**4 views** brings all planes back).
- The "research results, not a diagnosis" notice follows one rule: it is shown when a label map or a derivative is
  among the displayed layers.
- **Open image** lists each image with its folder; `ribbon.mgz`, `lh.ribbon.mgz` and `rh.ribbon.mgz` are FreeSurfer
  labels. A panel opened while the window is hidden gets the common scale at once.
- Layer viewer and side-by-side view are now **one viewer** with 1 to 4 panels. The column on the right acts on the
  active panel (highlighted, "(active)"), so label maps, legend, LUT, surfaces and the subject selector work side by
  side too. The **Side by side** and **Single view** buttons are gone: **Open image** adds a panel, the X closes it.
  Old `items=`, `layers=` and `panels=` links still open.
- Panels share the **scale in mm**, zoom, pan and cursor.
- P/N and the subject selector move all panels of the current subject.
- FreeSurfer surfaces are drawn in every panel. Over an oblique base they can now be switched on: the slices are then
  drawn in scanner space, and a note says so.
- The viewer fits the window height: at 1280x720 the 3D tile is no longer cut off.
- Layer viewer: one **Open image** dialog (key O, or the button in the right column)
  replaces the subject pickers and the "Add layer" menus of the panels. It offers
  **New panel** and **Overlay on panel N** (N is the active panel: the one you last clicked, highlighted and numbered);
  with one panel the second action reads **Overlay on this view**. It lists every image with its type (image, labels,
  FreeSurfer labels) and opens on the subject and session of the active panel.
- Item page: **Open in viewer** replaces **Add layer**; `.mgz` items have the same button (it was "Open in layer viewer").
- Layer viewer: the legend toggle reads "Show legend (N)" / "Collapse legend (N)" (it was "Labels" / "Hide labels");
  **Show all** makes every label visible again and clears the search.
- Layer viewer, surfaces as in freeview: the Surfaces group lists every FreeSurfer surface of the session, whatever the
  base. A surface with a valid `cras` in its footer is drawn in scanner coordinates over any axis-aligned base (for
  example the raw `T1w`), with a note on when that is correct; one without `cras` still needs a FreeSurfer volume of
  its own recon as base. Surfaces start on only over a volume of their recon; none over an oblique base (note).
- Layer viewer: a click without dragging in the 3D render moves the crosshair to the point (surface or volume), as in
  freeview; dragging still rotates. The mouse wheel over the viewer no longer scrolls the page.

### Fixed
- Layer viewer: P/N skips the subjects and sessions that have none of the displayed volumes and says how many it
  skipped (at most 50 per key press). It used to stop on the first one. A search that reaches the limit resumes from
  the last subject checked on the next press; a second press during the search cancels it.
- Open image dialog: the subject picker follows the subject and session chosen in it (the list reloads and the
  previous one is no longer shown); "New panel" is refused, with the reason, for label images in the single view and
  at the layer limit of the side-by-side view.
- Layer viewer: the canvas shows "Open an image to start", "Loading…" or the reason a layer did not load, instead of
  NiiVue's "loading ..." that stayed forever. Error messages no longer end with ".)." (double punctuation).
- Side-by-side view: a notice says "Surfaces are not shown in side by side" when surfaces are on in the single view.
- Layer viewer: "Window" and "Level" no longer wrap; the voxel and mm³ columns of the legend stay on one line.

### Added
- Layer viewer: label legend for label layers (search by name or index, Show/Hide matches, "Show only matches",
  `unknown N` always shown, click a name to isolate the label and go to its nearest voxel, voxel and mm³ per label,
  export TSV with `voxel count, not aseg.stats`). Hidden labels stay out of the URL.
- Layer viewer: a label table (LUT) can be chosen from a Girder item (`lutItemId` in the URL, per layer); dseg.tsv is
  also looked up in parent folders (BIDS inheritance). Invalid tables show the reason and the skipped lines.
- Layer viewer: with outline on, hidden labels use a masked copy of the volume (NiiVue draws the outline even at alpha 0).
- Layer viewer: the label legend is not built above 2000 distinct values ("Too many distinct values for a label
  legend (N)"); the buttons have fixed `Hide <name>` / `Isolate <name>` labels and report their state with `aria-pressed`.
- Layer viewer: a dseg.tsv found in a parent folder is looked up by BIDS name (`desc-aseg_dseg.tsv`, `dseg.tsv`) up to the
  dataset root; a file that exists but cannot be read is reported as a warning, not skipped silently.
- Layer viewer (`#nifti/compare?items=<id1>,<id2>,...`, first item is the base): NIfTI/MGZ overlays,
  label maps (FreeSurfer LUT, generic, BIDS `*_dseg.tsv`), multiplanar/3D views, "Open image" button.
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
- Side-by-side view (`#nifti/compare?panels=...`): up to 4 panels with their own images, added from the Open image
  dialog. The cursor is shared in mm for the same subject (with a warning if the sessions differ) or
  for the same template space (MNI, fsaverage, ...); otherwise it follows the relative position of each volume,
  with a warning that names the other subject. Candidates show their path in the dataset. "Side by side" in the
  layer viewer, "Close panel" and "Single view". Surfaces (a notice says so), remembered layers and the 3D render
  are not in the panels yet (the 3D button is disabled there; 3D stays in the single view).

### Fixed
- Layer viewer: FreeSurfer surfaces in the 3D view are drawn whole and seen through the volume (they showed only
  the slice-plane outlines); 2D views keep the outlines. Label layers with non-integer scaling are coloured by their
  rounded values, as in the legend. The 3D tile of the 4-views grid shows the whole surfaces too.
- Layer viewer: labels with scale (slope/inter not 1/0) on uint8/int16/uint16 are read as scaled values, so the
  legend, the mask of hidden labels and the cursor agree; a float label rounds the same way everywhere.
- Layer viewer: the LUT chosen from an item stays when switching subject or session.
- Layer viewer: hidden labels and isolation reset when the LUT or the layer type changes, and isolation ends when the
  4D frame changes (the hidden labels of before come back).
- Layer viewer: redrawing the layer list keeps the legend scroll position and the keyboard focus.
- Layer viewer: TSV export protects names that start with a quote followed by a formula (`"=...`).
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
