# PNG Cutout Maker

Create solid, UV-mapped meshes from transparent PNGs in Blender. The add-on traces the alpha silhouette and adds adjustable thickness and bevels.

## Install

1. Download the ZIP from [Releases](https://github.com/jonahhache/png-cutout-maker/releases).
2. In Blender, open **Edit → Preferences → Add-ons → Install from Disk**.
3. Select the ZIP without extracting it and enable the add-on if prompted.
4. In the 3D Viewport, press **N**, open **PNG Cutout**, and choose **Import PNG Cutout**.

## Controls

- Image width in meters
- Thickness and bevel in millimeters
- Alpha cutoff and trace tolerance
- Smooth radius in pixels
- Optional transparent hole preservation and image packing

The front receives the image texture and UVs. The back and sides use a separate, editable plywood material.

## Compatibility and support

Tested on Blender 5.3. The extension declares Blender 4.2 as its minimum version, but earlier versions have not been tested.

I made this to speed up my workflow on a project and am sharing it for free. I have no plans to turn it into a commercial product. Ongoing updates and support are not guaranteed.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
