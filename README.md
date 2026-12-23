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

In version 1.2, the size, smoothing, bevel, and other controls are displayed directly in the **PNG Cutout** sidebar above the import button. You can also adjust them in the import file browser.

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
