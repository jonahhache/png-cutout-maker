# Development Notes

## Current working version

PNG Cutout Maker 1.9.1 is the current working baseline. The add-on declares Blender 4.2 as its minimum; Blender 5.3 is the version verified here. `__init__.py` is the repository entry point and `blender_manifest.toml` contains the extension metadata.

## Required cutout and surface behavior

- Trace PNG transparency into a solid, UV-mapped mesh.
- For silhouettes without interior transparent holes, create each opaque island as one front n-gon and one back n-gon with side quads. Do not expose internal cap triangles in the editable mesh.
- Silhouettes with transparent holes require a tessellated cap to preserve those holes.
- Keep the normal shader-detail workflow on the selected cutout; do not create a visible duplicate.
- Preserve a recorded flat base when available. If it is absent, rebuild the face in place from the source image and stored cutout settings.
- Convert source image color to grayscale luminance for height. Feed height into Bump Height and Material Displacement Height, and feed Bump Normal into the surface shader Normal input.
- Keep the invert control and displacement scale range 0.001–0.04.
- Set the material displacement mode to `BOTH` (displacement and bump).
- Use a `SIMPLE` adaptive Subdivision modifier for Cycles render displacement only. Keep it disabled in the viewport and edit mode so it does not add editable face lines. Cycles is required for true shader displacement.
- Do not add a face grid to the standard editable mesh. **Convert Displacement to Mesh** is the separate conversion path that tessellates the cap.
- Do not restore bevel UI or legacy image-displacement controls unless requested. **Apply Modifiers** applies the selected mesh's modifier stack.

## Verification status

- `python -m py_compile png_cutout_maker.py` passed.
- Blender 5.3 factory-startup QA created a temporary cutout and confirmed a single 18-loop front n-gon. It then replaced that cap with triangulated data, removed the recorded base pointer, and ran **Add Height + Bump**. The operator rebuilt the one-face cap in place without adding an object.
- The same check confirmed grayscale height, bump normal routing, material mode `BOTH`, and a render-only adaptive subdivision modifier (`SIMPLE`, adaptive enabled, viewport disabled).
- These checks used disposable data, not the user's live project. The user's .blend was not changed or saved. The Blender GUI must reload the add-on before the corrected action is available.

## Change discipline

Test geometry, modifier, and shader work on temporary data first. Preserve original assets. Do not replace or save a user's `.blend` without their instruction. When verified behavior changes, update these notes and the user-facing README together.
