# Viewer

**You need:** a NIfTI item (or a `.mgz` item) in a dataset you can read.

The NIfTI viewer (NiiVue based) opens images and derivatives in the browser. It shows one to four panels. Each panel
holds a base image with its overlays, label maps and surfaces, and the BIDS metadata of the file is read from the
dataset.

## Open an image

1. Open an item in a session, then click **Open in viewer** on the item page. You should see one panel, with the base
   image and the orientation labels. Or click **Viewer** in the left menu: the **Choose an image** dialog opens; browse
   to a `.nii`, `.nii.gz` or `.mgz` item, select it and click **Open** (other files are refused with
   "Select a .nii, .nii.gz or .mgz item."). If you close the dialog, click **Choose an image…** in the right column.
2. Press **O**, or click **Open image…** in the right column. The dialog lists the images of the same subject and session,
   and the derivatives you can read. Each line reads **name — type — folder**, for example
   `aseg.mgz — Labels (FreeSurfer LUT) — derivatives/freesurfer/sub-mni_ses-01/mri`. The types are **Image**,
   **Labels (FreeSurfer LUT)** and **Labels (generic)**. Type in the **Filter by name or folder** box to narrow the list.
3. Select an image and click **New panel**. You should see a second panel beside the first one.
4. To draw an image over the active panel instead, click **Overlay on panel N**. With one panel, the button reads
   **Overlay on this view**.

The dialog opens on the subject and session of the active panel. It never removes the images already shown.

![Viewer with three panels: the view is Axial and a notice explains it](../img/user-viewer-three-panels.jpg)

*Three panels of the synthetic subject `sub-mni`, session `ses-01`. Panel 2 is a label map, so the research notice shows.*

## Panels

- The viewer has 1 to 4 panels, with up to 8 layers in each panel and 16 in total.
- With **3 or 4 panels** the view switches to the **Axial** plane, and a blue notice says so: *Showing the axial plane with
  3 or more panels: choose "4 views" to see all planes.* Choose **4 views** to see the three planes again; the notice
  goes away when you choose another view (**4 views**, **Axial**, **Coronal**, **Sagittal**).
- **Active panel**: the one you last clicked. It has a blue border and "(active)" in its title. You can also make a
  panel active from the keyboard: Tab to its canvas.
- The right column acts on the active panel: its layers, the label legend, the colour table and the surfaces.
- Close a panel with the **X** in its header.
- All panels share the scale in millimetres, the zoom and the pan. Each panel has its own cursor readout.
- Same subject: the cursor and the centre of the view are shared. Different subjects: the cursor follows the relative
  position in each volume along the anatomical axes (left stays left, also between a FreeSurfer `.mgz` and a NIfTI),
  not the millimetre position (no registration is applied), and a warning says so.

!!! info "Research notice"
    The line **research results, not a diagnosis** appears above the toolbar only when a label map or a derivative is one
    of the displayed layers. An image alone does not show it. In QC review mode the line is always shown.

!!! warning "To verify"
    The keyboard focus of the panels and the layout at 1280x720 were not checked on screen. The blue border and
    "(active)" title were seen on the stack.

## Move in the viewer

| Input | Action |
|---|---|
| Left click or drag | Move the cursor |
| Wheel | Scroll the slices, in every panel |
| Right drag | Pan (all panels) |
| Zoom buttons in the toolbar | Zoom (all panels) |
| Shift + drag, or middle drag | Window (horizontal) and level (vertical) of the base image |
| Arrow keys | Move the cursor in the plane under the pointer |
| PageUp, PageDown | Next or previous slice of that plane |
| C | Show or hide the crosshair |
| I | Linear or nearest-neighbour interpolation |
| V | Show or hide the top layer (before and after comparison) |
| L | Show or hide the orientation labels (all panels) |
| O | Open an image |
| P, N | Previous or next subject or session |

The 3D view is available with one panel only. With two or more panels, the **3D** button is disabled; its tooltip says
to close the other panels first.

## Orientation labels

Each slice shows two letters in its top-left corner, for example `RA`. They describe the edges of the screen, not the
orientation code of the image:

- The first letter is the edge on the **left** of the slice. `R` means the patient's right is on the left of the screen
  (radiological convention).
- The second letter is the edge at the **top** of the slice. `A` means anterior is at the top.

The letters follow the view you see, so they change with the plane (Axial, Coronal, Sagittal). Use them to check which
way the slice is turned. Do not read them as the orientation stored in the file header.

To hide the letters:

- In the **Compare** view (`#nifti/compare`), clear the **Orientation labels (L)** box in the toolbar, or press **L**.
  The change applies to all panels.
- On the NIfTI item page, click the **Labels** button next to **Auto Contrast**. The button is pressed while the
  letters are shown. Click it again to switch them back. The **L** key does not work on this page.

The viewer remembers your choice in the browser, also after a reload.

## Subject and session

**P** and **N**, and the subject selector, move every panel of the current subject to the previous or next subject or
session. The selector searches by part of the `sub-` label and has a session menu.

- Panels that belong to another subject stay where they are, and a notice says which ones.
- A panel whose images are missing in the new session stays empty. Its images come back when you move to a session
  that has them.
- Surfaces are drawn in every panel, for the subject and session of that panel.

## Oblique images

Some base images are oblique: their header is not aligned with the axes. On an oblique base:

- the shared centre of the view is approximate, not the scanner position;
- FreeSurfer surfaces can be switched on. The slices are then drawn in scanner space, and the viewer shows a note that
  says so.

!!! warning "To verify"
    The oblique behaviour was read from the viewer code, not checked on an oblique image.

## 3D view and colour table

- Rotating the 3D view is smooth: the viewer draws once per screen frame while you drag.
- The bundled FreeSurfer colour table has only FreeSurfer's own labels. Its license is in
  `FreeSurferColorLUT.LICENSE.txt`, shipped with the plugin (FreeSurfer Software License, Part B).

## Older links

Links that open the layer viewer (`items=`, `layers=`) and the side-by-side view (`panels=`) still open. The
**Side by side** and **Single view** buttons are gone: use **Open image** and the **X** of each panel instead.
The old `panels=` links open the same single viewer with panels.

## Notes

- The viewer shows only what the current user can read.
- Derived images carry their provenance; check it before you draw conclusions.
