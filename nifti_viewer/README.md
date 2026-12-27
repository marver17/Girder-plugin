# NIfTI Viewer Plugin for Girder

[![Version](https://img.shields.io/badge/version-1.0.0-blue.svg)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)

A plugin for viewing and analyzing NIfTI (Neuroimaging Informatics Technology Initiative) files in Girder, with full BIDS metadata support.

## Features

### Backend
- **Automatic parsing** of NIfTI files (.nii, .nii.gz) on upload
- **Complete NIfTI metadata extraction**: dimensions, voxel size, data type, orientation, units, affine matrices
- **Full BIDS support**: parsing of JSON sidecar files with DICOM/BIDS metadata
- **Advanced metadata search**: full-text search across 35+ metadata fields
  - NIfTI header fields (orientation, datatype, dimensions, spacing, units, etc.)
  - BIDS JSON metadata (ProtocolName, Manufacturer, SeriesDescription, etc.)
  - File names
- **REST API** for manual parsing and metadata retrieval
- **Automatic tracking** of NIfTI and JSON file associations

### Frontend
- **Interactive 3D/2D viewer** based on [Niivue](https://github.com/niivue/niivue)
- **Multi-planar visualization**: axial, coronal, sagittal with real-time orientation switching
- **Advanced windowing controls**:
  - Manual window level and width adjustment
  - Predefined presets (brain, bone, lung, soft tissue)
  - Auto-levels with percentile calculation
- **Advanced navigation**:
  - Slider for slice navigation
  - Mouse wheel support for zoom and slice navigation
  - Playback controls with adjustable speed
- **Complete metadata display**:
  - NIfTI header metadata
  - Formatted BIDS JSON metadata
  - Real-time volume information
- **Responsive** and modern interface

### Metadata Search

The plugin offers a dedicated "**NIfTI metadata search**" mode accessible from Girder's search bar.

**Search examples:**
- `T1` - Find all T1 scans (from file names and sequence name)
- `MPRAGE` - Find MPRAGE sequences (from file names and sequence name)
- `Siemens` - Find scans by scanner manufacturer
- `RAS` - Find by anatomical orientation
- `256` - Find scans with specific dimensions
- `3.0` - Find 3T scans

**Searchable fields:**
- **NIfTI Header**: orientation, datatype, dimensions, pixelSpacing, units, time_units, file_type
- **BIDS JSON**: SequenceName, Manufacturer, ManufacturersModelName, MagneticFieldStrength, ImageType, and more
- **File names**: also searches in .nii/.nii.gz/.json file names

Search is **case-insensitive** and supports **partial matches** (substring).

`ProtocolName` and `SeriesDescription` are free text and are not searchable: they are only shown in the image
metadata to whoever has READ access to the item, so make sure they contain no patient identifiers.

## Requirements

- **Girder**: >= 4.0.0
- **Python**: >= 3.8
- **Node.js**: >= 14 (for frontend build)
- **npm**: >= 6

### Python Dependencies
- nibabel >= 4.0.0
- numpy >= 1.20.0

## Installation

### Method 1: Automatic Installation (Recommended)

This method installs the backend and automatically builds the frontend:

```bash
# Clone the repository (or copy the files)
cd /path/to/project/nifti_viewer

# Install with automatic frontend build
pip install .

# Restart Girder
girder serve
```

The frontend will be automatically built during installation.

### Method 2: Developer Installation (Editable)

For active development with code modifications:

```bash
# Install in editable mode
pip install -e .

# Build the frontend
cd girder_nifti_viewer/web_client
npm install
npm run build
cd ../..

# Restart Girder
girder serve
```

### Method 3: Manual Installation (Legacy)

```bash
# 1. Install the backend
pip install -e .

# 2. Build the frontend
cd girder_nifti_viewer/web_client
npm install
npm run build

# 3. Restart Girder
girder serve
```

## Usage

### Upload NIfTI Files

1. Upload `.nii` or `.nii.gz` files to a Girder item
2. Metadata parsing happens **automatically**
3. Optionally, upload a JSON sidecar file with the same base name (e.g., `brain.nii.gz` + `brain.json`)

### Manual Parsing

If a file is not automatically processed:

1. Open the item in Girder
2. Click the **"Parse NIfTI"** button in the actions menu
3. Metadata will be extracted and the viewer will appear

### Metadata Search

1. Go to Girder's search bar
2. Select **"NIfTI metadata search"** from the mode dropdown
3. Enter your query (e.g., "T1", "MPRAGE", "Siemens")
4. Results will appear in real-time

### Layer viewer

Use **Open in viewer** on the page of an item (also for `.mgz` items), or open
`#nifti/compare?items=<itemId>,<itemId>` (first item is the base, at most 8). In the layer viewer, **Open image** (key O)
adds another volume: the images offered are those of the same folder, BIDS session and `derivatives/*/` folders that
the current user can read, each with its type. P/N moves to the previous or next subject or session; it skips those
that have none of the displayed volumes and says how many it skipped.

### Panels (side by side)

The viewer shows 1 to 4 panels. **Open image** (O) offers **New panel** (the image appears beside the others) and
**Overlay on panel N** (drawn over the active panel); the X in a panel header closes it. The **active panel** is the
one you last clicked: it has a blue border and "(active)" in its title, and the column on the right (layers, label
legend, LUT, surfaces) acts on it. Each panel shows its own cursor readout. Limits: 4 panels, 8 layers per panel, 16 in
total. Every layer kind works in a panel, label maps included.

- **Linked scale**: all panels use the same pixels per millimetre; zoom (toolbar) and pan (right drag) apply to all.
  The wheel still scrolls slices.
- Same subject (or the same `space-`): the cursor and the view centre are shared in mm.
- Different subjects: the cursor follows the relative position along the anatomical axes of each volume, and a
  warning says so.
- P/N and the subject selector move every panel of the current subject; panels of another subject stay, and a notice
  says which. A panel whose images are missing in the new session stays empty and gets them back later.
- Surfaces work in every panel, those of that panel's subject and session.
- The 3D view is available with one panel only.
- When a third panel is added (or a link without `view=` opens 3 or 4), the panels switch to the axial plane so the
  images stay readable; **4 views** brings the three planes back.

With two or more panels the link is `#nifti/compare?panels=<id,id:layers>|<id>:<layers>&view=<n>&at=<x,y,z>`
(`&surfaces=<ids>` when surfaces were chosen), with panels separated by `|` and layers written as in `layers=`.
With one panel the link keeps the `items=` form.

Controls on the canvas:

| Input | Action |
|---|---|
| Left click / drag | Move the cursor |
| Wheel | Scroll slices |
| Right drag | Pan (zoom with the toolbar buttons) |
| Shift + drag, or middle drag | Window (horizontal) and level (vertical) of the base image |
| Arrow keys | Move the cursor in the plane under the pointer |
| PageUp / PageDown | Next / previous slice of that plane |
| N / P | Next / previous session or subject |
| C | Show / hide the crosshair |
| I | Linear / nearest-neighbour interpolation |
| V | Show / hide the top layer (before/after comparison) |
| Double click | Enlarge a view of the grid, again to go back |

Letter keys follow the keyboard layout and are ignored while typing in a field. The toolbar can also remove
the 3D render from the grid; zoom buttons keep the point under the crosshair still. Layer cards can be
collapsed; 4D volumes have a frame selector (`frame 1/N`, kept in the URL).

**Use the finest volume as the base** (bottom of the list): overlays are resampled on the base grid.
If a layer of a shared link cannot be loaded (e.g. no access), the address is left untouched so that the
link still works once access is granted.

Inside a BIDS dataset the **subject selector** (search by part of the `sub-*` label, session menu,
previous/next buttons) opens the same layers in another session: subjects and sessions follow the dataset folder
order, and layers are matched by BIDS name (same path and file name apart from `sub-`/`ses-`, so tool variants
stay distinct). Layers without a counterpart are listed in a notice and remembered: they come back, in their
place and with their settings, as soon as a later subject has them (kept in the page's memory, not in the URL,
so a reload forgets them). View, colormap, kind, opacity, visibility
and outline are kept; window/level is recomputed; the cursor is kept only between files with the same
`space-`. The browser Back button returns to the previous subject.

"Go to" takes `x y z` in mm (RAS) or voxel indices of the base file. The address bar keeps view, cursor
and per-layer display settings (item ids only, no patient data), so it can be shared.
**Label layers** (kind `labels` or `freesurfer`) have a legend under the layer card: search by name or index, show or
hide the matches, click a name to isolate it and go to its nearest voxel (click again to restore). Voxel and mm³
counts come from the file as it is (`voxel count, not aseg.stats`). A label table can be chosen from a Girder item
(a `dseg.tsv`, an ITK-SNAP label file or a FreeSurferColorLUT.txt; upload it to Girder first); it is stored as
`lutItemId` in the URL. Without a table, labels are named `Label N`. Labels absent from a table show as `unknown N`
and stay visible.

`constants/FreeSurferColorLUT.json` is extracted from FreeSurfer's `FreeSurferColorLUT.txt`.

**FreeSurfer surfaces.** The `lh.white`, `rh.white` (yellow) and `lh.pial`, `rh.pial` (red) files in a `surf/`
folder under `derivatives/<tool>/` of the same subject and session appear in a **Surfaces** group, drawn as
outlines on the slices. Only the surfaces in the `surf/` folder of the base's own `mri/` folder (same pipeline and variant) are
offered, and only when the base is one of `T1`, `orig`, `orig_nu`, `nu`, `norm`, `brain`, `brainmask`,
`brain.finalsurfs` or `wm` (`.mgz`), aligned to the axes; otherwise the group says so. The file header is
checked before drawing and files over 200 MB are refused before download. If the footer has no `cras` line, or
its `valid` is 0, the offset is computed from the base volume's centre. With software WebGL (SwiftShader, llvmpipe) a
warning appears and the surfaces start off. The URL keeps the visible surfaces in `surfaces=<id>,...`.

## REST API

### `POST /api/v1/item/{id}/parseNifti`

Performs manual parsing of a NIfTI item.

**Parameters:**
- `id` (path): Girder item ID

**Response:**
```json
{
  "_id": "...",
  "name": "brain_scan",
  "nifti": {
    "meta": {
      "dimensions": [256, 256, 170],
      "pixelSpacing": [1.0, 1.0, 1.0],
      "orientation": "RAS",
      "dataType": "float32",
      "json_metadata": {
        "ProtocolName": "T1_MPRAGE",
        "Manufacturer": "Siemens"
      }
    },
    "files": [...]
  }
}
```

## Metadata Structure

Metadata is saved in the item with the following structure:

```javascript
{
  "nifti": {
    "meta": {
      // NIfTI Header
      "dimensions": [256, 256, 170],
      "pixelSpacing": [1.0, 1.0, 1.0],
      "dataType": "float32",
      "orientation": "RAS",
      "units": "mm",
      "time_units": "sec",
      "file_type": "NIfTI-1",
      "qform_code": 1,
      "sform_code": 1,
      "affine": [[...], [...], [...], [...]],
      "voxelSize": 1.0,

      // BIDS JSON Metadata (if present)
      "json_metadata": {
        "RepetitionTime": 2.0,
        "EchoTime": 0.03,
        "ProtocolName": "T1_MPRAGE",
        "Manufacturer": "Siemens",
        "MagneticFieldStrength": 3.0,
        ...
      }
    },
    "files": [
      {
        "id": "file_id",
        "name": "brain.nii.gz",
        "size": 12345678,
        "created": "2025-12-07T..."
      }
    ]
  }
}
```

## Development

### Project Structure

```
nifti_viewer/
├── girder_nifti_viewer/           # Plugin source code
│   ├── __init__.py                # Python backend (parsing, API, search)
│   └── web_client/                # Frontend
│       ├── main.js                # Entry point, search registration
│       ├── views/
│       │   ├── NiftiView.js       # Main viewer controller
│       │   ├── NiftiSliceImageWidget.js  # Image rendering
│       │   └── NiftiFileModel.js  # File download and caching
│       ├── templates/             # Pug templates
│       ├── stylesheets/           # Stylus styles
│       └── constants/             # Configuration
├── plugin_tests/                  # Test suite
│   └── nifti_viewer_test.py
├── setup.py                       # Installation configuration
├── CHANGELOG.md                   # Change history
└── README.md                      # This file
```

### Running Tests

```bash
# Install test dependencies
pip install -e .[test]

# Run tests
pytest plugin_tests/
```

### Recompiling the Frontend

During development, after frontend modifications:

```bash
cd girder_nifti_viewer/web_client
npm run build
# Restart Girder
```

## BIDS Compatibility

The plugin fully supports the [BIDS (Brain Imaging Data Structure)](https://bids-specification.readthedocs.io/) standard:

- Automatic parsing of JSON sidecar files
- All common BIDS fields are indexed for search
- Formatted BIDS metadata display in the viewer

### Supported BIDS Fields

**Acquisition:**
- ProtocolName, SeriesDescription, SequenceName
- RepetitionTime, EchoTime, FlipAngle
- MagneticFieldStrength, ImageType

**Hardware:**
- Manufacturer, ManufacturersModelName
- DeviceSerialNumber, StationName, SoftwareVersions

**Institution:**
- InstitutionName, InstitutionAddress, InstitutionalDepartmentName

**Processing:**
- ConversionSoftware, ConversionSoftwareVersion

And many more...

## License

Apache Software License 2.0

## Acknowledgments

- [Niivue](https://github.com/niivue/niivue) - NIfTI rendering library
- [nibabel](https://nipy.org/nibabel/) - Python library for NIfTI parsing
- [BIDS](https://bids-specification.readthedocs.io/) - Brain Imaging Data Structure standard
