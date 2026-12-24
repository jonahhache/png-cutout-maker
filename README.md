# PNG Cutout Maker

**Turn transparent PNGs into solid 3D meshes directly in Blender.**

PNG Cutout Maker traces a PNG's alpha silhouette and builds a solid, UV-mapped cutout. It is intended for quickly making shaped props, signs, labels, and similar assets without manually tracing vertices or converting the image to SVG.

## Features

- Automatically trace transparent PNG outlines.
- Set the cutout width and thickness.
- Adjust alpha cutoff, trace tolerance, contour smoothing, and small-gap cleanup.
- Preserve transparent holes in the outline.
- Pack the source image into the .blend file.
- Add image-driven bump and shader displacement while retaining the flat face mesh. The image is converted to grayscale for height, with an invert control and a subtle displacement scale from 0.001 to 0.04.
- Optionally convert the shader displacement into mesh geometry. This conversion tessellates the face; it is separate from the flat-face shader workflow.
- Apply the selected object's modifiers for export.

![PNG Cutout Maker preview](https://assets.superhivemarket.com/cache/6ce24661e9c38dd744edbd4603d241b9.png)

## Install

Install the add-on ZIP through Blender Preferences using **Install from Disk**, then enable PNG Cutout Maker. In the 3D Viewport, press **N**, open **PNG Cutout**, and choose **Import PNG Cutout**.

## Height and bump

Select a cutout and click **Add Height + Bump**. The tool configures image-derived grayscale height for both bump and material displacement and connects the bump normal to the shader. Use **Displacement scale** and **Invert Height** in the panel. True shader displacement requires a render engine and material configuration that support it; the panel notes that Cycles is needed. The face stays flat in this workflow. **Convert Displacement to Mesh** is an optional geometry conversion and may create a denser, triangulated face.

The standard panel does not include a bevel control. The **Apply Modifiers** button applies the selected mesh's modifier stack.

## Compatibility

The add-on declares Blender 4.2 as its minimum. It has been tested on Blender 5.3.

## Sharing and support

I originally built PNG Cutout Maker to speed up my workflow on a personal project. I’m sharing it for free in case it helps other artists. I’m not planning to develop this into a commercial product, so updates and ongoing support aren’t guaranteed.

## Development

See [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md) for the current implementation requirements and verification notes.
