# Development Notes

## Current working version

PNG Cutout Maker 1.9.1 is the working baseline. The add-on is written for Blender 4.2 and later; Blender 5.3 is the only version verified so far. `__init__.py` is the repository add-on entry point and `blender_manifest.toml` holds the extension metadata.

## Required cutout and surface behavior

- Trace PNG transparency into a solid, UV-mapped mesh.
- Keep the normal shader-detail workflow on the selected cutout; do not create a visible duplicate.
- Preserve or restore the recorded flat base mesh when available.
- Convert the source image color to grayscale luminance for height. Feed that height into both the Bump node and the material Displacement node. Feed Bump Normal into the surface shader Normal input.
- Keep an invert control that flips the height direction and a displacement scale range of 0.001–0.04.
- Set the material displacement mode to `BOTH` (displacement and bump). Cycles is needed for true shader displacement.
- Do not add a face grid or subdivision to the standard shader workflow. The optional **Convert Displacement to Mesh** action is the only workflow that tessellates the face.
- Do not restore bevel UI or legacy image-displacement controls unless requested. **Apply Modifiers** applies the selected mesh's modifier stack.

## Verification status

The 1.9.1 source passed `python -m py_compile`. A disposable Blender object check confirmed that **Add Height + Bump** restored a saved four-vertex flat face, removed the three legacy detail/displacement modifiers, wired grayscale height to bump and displacement, connected bump normal to the shader, retained inversion, and set `BOTH`. No user `.blend` file was changed or saved during that check.

This verification was on temporary data, not on the user's live sign. The live Blender GUI must reload the add-on before using the updated operator. The correct GUI scene should be confirmed before using Blender MCP; a prior MCP connection reached an empty default scene.

## Change discipline

Test geometry, modifier, and shader work on temporary data first. Preserve original assets. Do not replace or save a user's `.blend` without their instruction. When a verified behavior changes, update this note and the user-facing README together.
