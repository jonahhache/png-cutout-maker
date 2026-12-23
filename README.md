# PNG Cutout Maker

**Turn transparent PNGs into solid 3D meshes directly in Blender.**

PNG Cutout Maker automatically traces the transparent outline of your image and creates an extruded mesh with UV mapping. Generate custom props without manually tracing vertices or converting images to SVG.

### Features

- Automatic PNG alpha tracing
- Adjustable thickness and UV mapping
- Smooth radius and an editable bevel modifier to soften cut edges
- Optional preservation of transparent holes

![PNG Cutout Maker preview](https://assets.superhivemarket.com/cache/6ce24661e9c38dd744edbd4603d241b9.png)

![Soft cut edges bevel modifier](docs/soft-cut-edges.png)

Tested on Blender 5.3.

I originally built PNG Cutout Maker to speed up my workflow on a personal project. I’m sharing it for free in case it helps other artists.

I’m not planning to develop this into a commercial product. Updates and ongoing support aren’t guaranteed.

## Install

1. Download the ZIP from [Releases](https://github.com/jonahhache/png-cutout-maker/releases).
2. In Blender, open **Edit → Preferences → Add-ons → Install from Disk**.
3. Select the ZIP without extracting it and enable the add-on if prompted.
4. In the 3D Viewport, press **N**, open **PNG Cutout**, and choose **Import PNG Cutout**.

In version 1.3, select a cutout in Object Mode and click **Load Selected Settings** in **N → PNG Cutout**. Width, thickness and bevel then update the selected cutout as you adjust them. For alpha cutoff, trace tolerance, smoothing and transparent holes, click **Retrace Selected Cutout** after changing the values. Retracing replaces the mesh, so save a copy first if you have edited its geometry manually.

Version 1.4 interpolates the PNG alpha boundary for smoother contours. Start with an alpha cutoff of 0.5, a trace tolerance of 0.5 pixels and a smooth radius of 1.5 pixels. Use **Retrace Selected Cutout** to apply the new tracing to an existing cutout. Large smoothing radii can erase small details.

Version 1.5 adds **Clean gaps (pixels)** to close narrow alpha cracks before tracing. Try 3–6 pixels for noisy borders, then retrace. Larger values can close intentional small openings. Beveling now targets the front and back rims, with overlap clamping enabled.

Version 1.7 adds **Add Bevel Modifier** and **Apply Modifiers**. The first creates a native Blender Bevel modifier on the cutout rims. Adjust width, segments and overlap clamping in the sidebar. The second applies the selected mesh's entire modifier stack in order for export. Blender displays a waiting message during application.

Overlap clamping is off for newly added cutout bevels so the requested width is visible. Large widths can produce intersecting geometry. Enable **Clamp overlap** or reduce the width if needed. Save before applying a dense stack. The waiting message cannot prevent memory exhaustion.

Version 1.7.2 fixes the Apply Modifiers waiting handler on Blender 5.3.

Version 1.8 adds **Surface Detail**. **Add Weighted Normals** creates a native Weighted Normal modifier with adjustable face weighting. This changes shading without changing the silhouette. **Add Image Displacement** adds simple subdivision and a Displace modifier using the source PNG's luminance. Set **Displacement strength (mm)**, the neutral level and detail levels in the sidebar. The front face is weighted for displacement, fading toward the back. You can choose a separate grayscale height image.

Increasing detail levels can greatly increase memory use. Save before applying the modifier stack. For a color illustration, a dedicated grayscale height map usually gives more predictable relief.

With no cutout selected, the sidebar values are used for the next import. Pack image controls packing on import.

## Controls

- Image width in meters
- Thickness and bevel in millimeters
- Alpha cutoff and trace tolerance
- Smooth radius in pixels
- Optional transparent hole preservation and image packing

The front receives the image texture and UVs. The back and sides use a separate, editable plywood material.

## Compatibility and support

The extension declares Blender 4.2 as its minimum version. Versions other than 5.3 have not been tested.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
