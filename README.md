# PNG Cutout Maker

**Turn transparent PNGs into solid 3D meshes directly in Blender.**

PNG Cutout Maker traces a PNG's alpha silhouette and creates a solid, UV-mapped cutout. It is made for quickly building shaped props, signs, labels, and similar pieces without manually tracing vertices or converting an image to SVG.

## Features

- Automatically trace transparent PNG outlines.
- Set image width and cutout thickness.
- Adjust alpha cutoff, trace tolerance, contour smoothing, and small-gap cleanup.
- Preserve transparent holes in the outline.
- Pack the source image into the .blend file.
- Add image-driven bump and shader displacement. The PNG's luminance is used as height, with an invert control and displacement scale from 0.001 to 0.04.
- Rebuild older cutouts in place to restore the clean face before adding shader detail.
- Apply the selected object's modifiers for export.

![PNG Cutout Maker preview](https://assets.superhivemarket.com/cache/6ce24661e9c38dd744edbd4603d241b9.png)

## Install

Install the add-on ZIP through Blender Preferences using **Install from Disk**, then enable PNG Cutout Maker. In the 3D Viewport, press **N**, open **PNG Cutout**, and choose **Import PNG Cutout**.

## Height and bump

Select a cutout and click **Add Height + Bump**. The add-on rebuilds a clean face in place when the cutout has no saved flat base, then connects grayscale image height to both bump and shader displacement. Bump Normal feeds the surface shader. Use **Displacement scale** and **Invert Height** in the panel.

The editable front stays a single face for cutouts without interior transparent holes. A render-only adaptive subdivision modifier supplies geometry for Cycles displacement while staying out of the viewport mesh. True shader displacement requires Cycles. Silhouettes with transparent holes need a tessellated cap to preserve the openings.

**Convert Displacement to Mesh** is a separate optional geometry conversion. It tessellates the face. The standard panel has no bevel control; **Apply Modifiers** applies the selected mesh's modifier stack.

## Compatibility

The add-on declares Blender 4.2 as its minimum. It has been tested on Blender 5.3.

## Sharing and support

I originally built PNG Cutout Maker to speed up my workflow on a personal project. I’m sharing it for free in case it helps other artists. I’m not planning to develop it as a commercial product, so updates and ongoing support aren’t guaranteed.

## Development

See [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md) for implementation requirements and verification notes.
