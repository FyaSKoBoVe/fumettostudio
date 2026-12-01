# Fumetto Studio User Manual

A step-by-step guide to creating comics from photographs and preparing them for
print. Each section corresponds to an area of the application.

> **Quick start:** *File → New* → choose page size and margins → apply a layout
> template → drag photos into panels → choose effects → add speech balloons and
> text → *Preview/Export → Export PDF*.

---

## 1. First launch

| System | Start the application |
|---|---|
| Windows | `python main.py` or `dist\FumettoStudio\FumettoStudio.exe` |
| macOS | `python main.py` or `dist/FumettoStudio.app` |
| Linux | `python main.py` or `dist/FumettoStudio/FumettoStudio` |

At startup, the app looks for fonts in `assets/fonts` and also loads fonts you
have installed. To install additional TTF/OTF fonts, choose **Text → Install
fonts…**, select one or more files, and they will immediately be available in
the font lists. Installed fonts remain available on future launches. To
download missing bundled fonts, run `python tools/download_fonts.py`.

The interface opens in Italian by default. Choose **English** or **Italian**
from **View → Language**; your choice is saved for future launches. Changing
the interface language does not translate or modify your comic content or
project data.

**The main window** has four areas:

* **Tools** (upper left): add elements, choose templates, and manage guides.
* **Pages and layers** (lower left): page thumbnails and layer controls.
* **Canvas** (center): the page in millimetres, with print guides.
* **Properties** and **Effects** (right): settings for the selected element.

At the bottom you can see the cursor position in mm, zoom, and status messages.

---

## 2. Create a comic: page size and margins

1. Choose **File → New** (`Ctrl+N`).
2. In **Properties** (with nothing selected, page settings are shown), choose:
   * **Format**: A4, A5, A3, US Comic (6.625 × 10.25 in), Manga B6, Square, or
     *Custom* (width and height in mm).
   * **Orientation**: portrait or landscape.
   * **Width mm / Height mm**: the actual page dimensions; editable for a
     *Custom* format.
   * **Margin**: distance from the trim edge for content (typically 10 mm).
   * **Safe area**: distance text and balloons should stay from the edge (8 mm).
   * **Bleed**: how far artwork extends beyond the trim edge (3 mm).
   * **Gutter**: spacing between panels (4 mm).
3. In **Background**, choose an image to fill the page. It is saved with the
   project. Guides, grid, and margins remain visible above the background.
4. Enable the guides you need: **Bleed** (`Ctrl+B`), **Safe area** (`Ctrl+M`),
   **Margins**, and **Grid**. With **Snap** enabled, elements snap to guides,
   margins, and object edges; they snap to the grid only when it is visible.

**Tip:** set margins and bleed *before* arranging panels; templates use them.

---

## 3. Panel layouts

### Ready-made templates
Choose a template in the **Tools** panel and click **Apply**. Panels created by
a template are locked to prevent accidental movement; unlock them in **Properties**,
the **Layers** panel, or with `Ctrl+L`. Built-in and personal layouts include
Classic 1–9, Open Layout, Dynamic Action, Narrative Structure, Horizontal Flow,
Offset Grid, Manga Style, Manga Style 2, Oblique x3, and Oblique x4. Templates
adapt to the page format and respect gutters and margins.

### Save your own named template
1. Arrange the panels as desired (move, resize, or rotate them).
2. Choose **Insert → Page templates → Save layout as template…**
   (`Ctrl+Shift+T`).
3. Enter a **name**, choose whether to include the title/banner, and confirm.
4. The template appears with a ★ in the **Tools** panel, the **Insert** menu,
   and **Manage templates** (`Ctrl+Alt+T`). There you can rename, duplicate,
   delete, export, or import `.fumtpl` files to share with collaborators.
   Templates preserve positions, sizes, rotations, and polygon shapes. When
   applied to a different page format, layouts are scaled proportionally to the
   usable page area.

### Create panels manually
* **▭ Panel** (Tools or `Ctrl+Shift+V`) adds a panel. Empty panels show their
  name as an editor placeholder; rename them in **Properties**. Placeholders
  are not included in exports or printouts.
* Drag to move a panel. Use the side handles in **R** mode to resize it.
* Select multiple panels and choose **Group** to transform them together. The
  selection outline covers the whole group; eight handles (corners and sides)
  resize its elements consistently. The operation can be undone. The same
  handles are available for a single element. The cursor changes to an open
  hand over a handle and a closed hand while dragging.
* **Top/bottom slant** in **Properties** makes a panel oblique.
* **Make polygonal (draggable vertices)**: press **R** to show red vertex
  handles, then drag them to create diagonal, pointed, or irregular shapes.
  Choose **Reset to rectangle** to revert.
* **Border**: set width in pt, colour, **Straight** or **Freehand** style, and
  rounded corners.

---

## 4. Add photographs

* Drag an image from the file manager onto the canvas. If dropped inside a
  panel, it fills that panel; otherwise it is placed in an empty panel.
* Or choose **Insert → Photo…** (`Ctrl+I`) and select a panel.
* Supported formats: JPG, PNG, TIFF, BMP, and WEBP (including EXIF rotation).

**Framing** (**Properties → Photo**):
* **Fit**: *Fill panel* (crop), *Full image* (letterbox), or *Fit* (stretch).
* **Zoom**, **Offset X/Y** (mm), **Rotation**, and **Flip**.
* **✂ Crop/resize** (or press **R**): drag the panel edges and the photo inside
  it. Press **Enter/Esc** to exit.
* **Reset photo position** restores the original placement.

> If the photo resolution is too low for the print DPI, a status-bar warning
> shows the **effective DPI**.

---

## 5. Drawing effects

Select an image and open the **Effects** tab (right side) or press
`Ctrl+Shift+F`. Effects can be applied to panel photos, speech-balloon images,
and banners. To edit the page background, deselect canvas elements; if a
background image exists, its controls are shown.

* **Effect**: None, Cartoon and Adaptive Cartoon, Flat Colours, Pencil Sketch
  and Coloured Pencil, Ink, Watercolour, Oil Painting, Pop Art/Halftone, CMYK
  Colour Halftone, Manga Halftone, Mezzotint, Vintage Print, Cel Shading,
  Cross-hatching, and Noir.
* **Colour mode**: colour, black and white, or sepia.
* **Presets**: classic looks, Adaptive Cartoon, Flat Colours, CMYK Halftone,
  Coloured Pencil, Mezzotint, and Vintage Print.
* **My configurations**: save current settings under a name, then select and
  **Apply** them to other images.

Adjust intensity, outlines, colours, threshold, halftone, hatching, blur,
contrast, brightness, and saturation. Effects are non-destructive and are
preserved in the project. Configurations are available to the current user
across projects; save again with the same name to update one, or delete it.

The preview updates in real time using a lightweight version of the photo.
**When exporting**, the original photo is processed at 300/600 DPI with the
same scaled parameters, producing the same composition at higher detail.

In the **Motion Lines** tab, **Radial** and **Zoom to center** effects taper
lines toward the focal point and widen them toward the edge. **Thickness
increase** controls how much wider the outer end becomes.

---

## 6. Speech balloons, captions, and text

### Speech balloons
1. Choose **💬 Speech balloon** or **Insert → Speech balloon** to add one.
2. Double-click to enter text; **Enter** starts a new line.
3. Set **Type** in **Properties**: rectangle, oval (dialogue), cloud
   (thought), dashed (whisper), shout/explosion, narrative caption, or
   radio/phone.
4. **Tail**: drag its handle (Shift-click the balloon), or use **Tail X/Y**,
   **Width**, and **Curve**.
5. Set fill, border, transparency, padding, corners, rotation, font, size,
   bold, italic, and uppercase.

### Panel captions
In a panel's **Caption** section, enable the caption and set automatic or manual
height, font, text and background colours, border, and alignment.

### Free text (onomatopoeia)
Choose **T Text** (`Ctrl+Shift+T`) and enter text such as “BOOM!”. Choose a
font (Bangers works well), outline, shadow, curve, positive or negative letter
spacing, rotation, line spacing, and uppercase.

---

## 7. Title and banner

In the page's **Properties → Page title** section, enable the title and set a
cover-style **banner**, font, colour, outline, shadow, width/height, and
rotation. Titles are per-page: you can show one only on the first page or use
a different title on each page.

If you add an image to the banner, choose **cover**, **contain**, or **stretch**
and adjust zoom, X/Y offset, rotation, and flip in **Properties**. **Reset
banner image** clears these transformations.

---

## 8. Stickers

In the **Stickers** tab, next to **Motion Lines**, choose a sheet such as
**ModernComics**, **BronzeAge**, **SilverAge**, or **SteamPunk**. Double-click
the desired preview to insert it in the center of the page's usable area.
Stickers retain transparency and can be moved and resized on the canvas. Set
width, height, and rotation in **Properties**. Insertion can be undone, and the
sticker is preserved in the project and in exports/printouts.

To change its appearance, select it and choose **Colour** or **Black and
white** under **Properties → Appearance → Colour mode**. This choice is saved
with the project and used in previews and printouts. **Contrast** and
**Brightness** can also be adjusted from -100 to +100.

---

## 9. Pages, layers, and undo

* **Pages** (lower left): `+` adds, `⧉` duplicates, `−` deletes. Drag
  thumbnails to reorder pages.
* **Layers**: background → panels → photos → effects → elements outside panels
  → balloons → text → title. Checkboxes toggle **visibility** and **lock**;
  arrows change the selected layer's order. Context-menu depth commands also
  order panels and balloons relative to each other.
* **Edit → Align panels**: align left/right/top/bottom, center horizontally or
  vertically, or distribute horizontally/vertically. Selected panels are
  aligned or distributed within the usable page margins. With no selection,
  the command applies to all unlocked panels. Distribution uses the margins as
  endpoints and creates equal gaps; at least three unlocked panels are
  required. Actions can be undone with `Ctrl+Z`.
* **Align to first selected**: with at least two panels selected, align the
  other panels' edges or centers to the first selected panel. **Spacing between
  panels** sets the free space in mm between edges, horizontally or vertically;
  the first selected panel stays in place and spatial order is preserved.
  These commands are also available on the second toolbar row.
* **Undo/Redo**: `Ctrl+Z` / `Ctrl+Y`, with unlimited history.

---

## 10. Save the project

**File → Save** (`Ctrl+S`) creates a `.fum` file and a neighbouring
`project_name.assets/` folder containing copies of the photos. The project can
still be opened if the original images are moved, provided the `.fum` and its
`.assets` folder stay together. Copy both to move or archive a project. Use
**Save as** (`Ctrl+Shift+S`) to make a copy.

---

## 11. Export for print

**File → Preview/Export** (`Ctrl+P`) opens the preview and export options:

| Option | Recommendation |
|---|---|
| **Resolution** | 300 DPI for printed comics; 600 DPI only if requested; 150 DPI for drafts |
| **Colour mode** | RGB or greyscale; CMYK is available as an informational reference |
| **ICC profile** | Reference profile; preview, PDF, and print use the same RGB/greyscale rendering |
| **JPEG quality** | 90–95 (or lossless for black and white) |
| **Bleed / crop marks** | Enable these to prepare the PDF for trimming |
| **Current page only** | Correct one page without exporting the whole comic again |

Estimated **file size** and **time** appear below the options.

* **Export PDF…** creates a multipage comic with exact dimensions in mm and
  the same composition as print, rasterized at the chosen resolution.
* **Export CBZ…** creates an archive for comic readers with one JPEG (or PNG
  when **Lossless compression** is enabled) per page, numbered in document
  order. It uses the chosen resolution, colour mode, and quality; it does not
  include bleed or crop marks. **Current page only** exports just the current
  page.
* **Export page PNG…** creates a single PNG/JPG/TIFF image with **DPI stored
  in its metadata**.

**For the print shop:** provide the PDF (or CMYK TIFFs) and a note stating the
trimmed size, bleed, paper type, and whether the file is RGB or CMYK. Always
request a proof.

---

## 12. Print recommendations

* **Resolution**: 300 DPI is standard; a full-page A4 panel needs 2480 × 3508
  px. A 12 MP phone photo is sufficient for A4 at 300 DPI.
* **Bleed**: 3 mm. Photos and panels that reach the edge must extend beyond
  the trim; text and balloons should stay inside the **safe area**.
* **Text**: do not go below 6 pt. For black-and-white balloons, use a 45°
  halftone.
* **Colour**: for black and white, export greyscale at 600 DPI losslessly. For
  colour, ask the print shop for the correct ICC profile for the paper.
* **PDF**: reproduces the print composition at the selected resolution. For
  separate CMYK delivery, export pages as CMYK TIFFs.

---

## 13. Keyboard shortcuts

Use **File → Close project** (`Ctrl+W`) to close the current comic while
leaving the application open. The **Open project** dialog starts in your Home
folder the first time and remembers the last project folder. If a project has
unsaved changes, you can save, discard, or cancel before creating, opening, or
closing a project.

| Key | Action |
|---|---|
| `Ctrl+N` / `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S` | New / open / save / save as |
| `Ctrl+W` | Close project |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+D` / `Del` | Duplicate / delete element |
| `Ctrl+A` / `Ctrl+Shift+A` | Select all / deselect |
| **`← ↑ → ↓`** / `Shift` + arrow | Move selected elements 1 mm / 10 mm |
| **`R`** | Crop and resize (edges, polygon vertices, photos) |
| **`G`** / `Ctrl+Shift+G` | Add guide / delete all guides |
| `Ctrl+B` / `Ctrl+M` / `Ctrl+Shift+U` | Bleed / safe area / custom guides |
| `Ctrl+Shift+T` / `Ctrl+Alt+T` | Save layout as template / manage templates |
| `Ctrl+Shift+F` | Effects panel |
| `Ctrl+0` / `Ctrl+1` / mouse wheel | Fit / 1:1 / zoom |
| `Ctrl+P` / `Ctrl+Shift+E` | Preview/export / export page |

---

## 14. Troubleshooting

| Problem | Solution |
|---|---|
| Comic fonts are missing | Run `python tools/download_fonts.py`; install others with **Text → Install fonts…** |
| Photo looks blurry in print | Its resolution is too low. Check effective DPI; use a larger photo or smaller panel |
| PDF is too large | Lower JPEG quality (80–88) or use 300 DPI |
| Printed colours look different | Choose the correct ICC profile for the paper and request a proof |
| PDF details look soft | Increase export DPI; the PDF reproduces print as a raster image |
| App will not start on Linux | Install Qt libraries: `libxcb-cursor0 libxkbcommon0 libegl1` |

---

## 15. Where files are stored

| Item | Location |
|---|---|
| Project | Where you saved it, `.fum` extension (with its `.assets` folder) |
| Custom templates | `~/.config/FumettoStudio/templates.json` (Windows: `%APPDATA%\FumettoStudio`) |
| Bundled fonts | `assets/fonts` (beside the app or inside the bundle) |
| User-installed fonts | Fumetto Studio user data folder (**Text → Install fonts…**) |
| ICC profiles | `assets/icc` or system folders |
| Examples and proofs | `examples/` (project, PNG, and PDF generated by `tools/rendering_test.py`) |
