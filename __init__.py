bl_info = {
    "name": "PNG Cutout Maker",
    "author": "Codex",
    "version": (1, 2, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > PNG Cutout",
    "description": "Create solid, UV-mapped cutouts from PNG alpha",
    "category": "Import-Export",
}

import math
from collections import defaultdict
import bpy
import bmesh
import numpy as np
from mathutils import Matrix
from bpy_extras.io_utils import ImportHelper
from bpy.props import BoolProperty, FloatProperty, PointerProperty, StringProperty


def signed_area(points):
    return sum(a[0]*b[1]-b[0]*a[1]
               for a, b in zip(points, points[1:]+points[:1])) / 2


def simplify(points, tolerance):
    """Iterative Ramer-Douglas-Peucker, avoiding recursion on large images."""
    if len(points) < 3:
        return points
    p = np.asarray(points, dtype=np.float64)
    keep = {0, len(p)-1}
    stack = [(0, len(p)-1)]
    while stack:
        a, b = stack.pop()
        if b-a < 2:
            continue
        v = p[b]-p[a]
        q = p[a+1:b]
        t = np.clip(((q-p[a]) @ v) / max(float(v @ v), 1e-12), 0, 1)
        d = np.linalg.norm(q-(p[a]+t[:, None]*v), axis=1)
        k = int(np.argmax(d))
        if d[k] > tolerance:
            k += a+1
            keep.add(k)
            stack.extend(((a, k), (k, b)))
    return [tuple(p[i]) for i in sorted(keep)]


def smooth_closed_loop(loop, radius):
    """Gaussian smoothing in arc length, measured in source-image pixels."""
    if radius <= 0:
        return loop
    p = np.asarray(loop, dtype=np.float64)
    closed = np.vstack((p, p[:1]))
    lengths = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    distance = np.concatenate(([0.0], np.cumsum(lengths)))
    if distance[-1] < 4:
        return loop
    samples = np.linspace(0, distance[-1], max(8, int(math.ceil(distance[-1]))), endpoint=False)
    q = np.column_stack([np.interp(samples, distance, closed[:, axis]) for axis in range(2)])
    sigma = min(radius, distance[-1]/16)
    half = max(1, int(math.ceil(3*sigma)))
    x = np.arange(-half, half+1, dtype=np.float64)
    kernel = np.exp(-0.5*(x/max(sigma, 0.1))**2)
    kernel /= kernel.sum()
    padded = np.pad(q, ((half, half), (0, 0)), mode="wrap")
    result = np.column_stack([np.convolve(padded[:, axis], kernel, mode="valid") for axis in range(2)])
    return [tuple(v) for v in result]


def trace_loops(mask, tolerance, smoothing):
    pad = np.pad(mask, 1)
    boundaries = [mask & ~pad[:-2, 1:-1], mask & ~pad[1:-1, 2:],
                  mask & ~pad[2:, 1:-1], mask & ~pad[1:-1, :-2]]
    offsets = [((0,0),(1,0)), ((1,0),(1,1)),
               ((1,1),(0,1)), ((0,1),(0,0))]
    edges = defaultdict(list)
    for boundary, (start, end) in zip(boundaries, offsets):
        ys, xs = np.where(boundary)
        for x, y in zip(xs.tolist(), ys.tolist()):
            edges[(x+start[0], y+start[1])].append((x+end[0], y+end[1]))
    loops = []
    while edges:
        first = next(iter(edges))
        point = first
        loop = []
        while point in edges:
            loop.append(point)
            following = edges[point].pop()
            if not edges[point]:
                del edges[point]
            point = following
            if point == first:
                break
        if point != first or len(loop) < 3 or abs(signed_area(loop)) < 4:
            continue
        loop = smooth_closed_loop(loop, smoothing)
        split = max(range(1, len(loop)),
                    key=lambda i: (loop[i][0]-loop[0][0])**2+(loop[i][1]-loop[0][1])**2)
        simple = simplify(loop[:split+1], tolerance)[:-1]
        simple += simplify(loop[split:]+loop[:1], tolerance)[:-1]
        if len(simple) >= 3:
            loops.append(simple)
    return loops


def make_materials(image):
    front = bpy.data.materials.new(image.name + " - print")
    front.use_nodes = True
    tree = front.node_tree
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.location = (-400, 150)
    tree.nodes.active = tex
    tree.links.new(tex.outputs["Color"], tree.nodes.get("Principled BSDF").inputs["Base Color"])
    edge = bpy.data.materials.new("Cutout - plywood edge")
    edge.diffuse_color = (0.32, 0.16, 0.065, 1)
    edge.use_nodes = True
    bsdf = edge.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = edge.diffuse_color
    bsdf.inputs["Roughness"].default_value = 0.75
    return front, edge


def create_cutout(context, image, width, thickness, bevel, threshold, tolerance, smoothing, holes):
    w, h = image.size
    if not w or not h:
        raise ValueError("Image has no pixels")
    pixels = np.empty(w*h*4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    stride = max(1, math.ceil(max(w, h)/4096))
    mask = pixels.reshape(h, w, 4)[::stride, ::stride, 3] >= threshold
    del pixels
    if not mask.any() or mask.all():
        raise ValueError("PNG must contain transparent and visible pixels")
    loops = trace_loops(mask, tolerance/stride, smoothing)
    if not loops:
        raise ValueError("No usable outline found")
    if not holes:
        loops = [p for p in loops if signed_area(p) > 0]
    rows, cols = mask.shape
    height = width*h/w
    curve = bpy.data.curves.new("Temporary outline", "CURVE")
    curve.dimensions = "2D"
    curve.fill_mode = "BOTH"
    curve.extrude = thickness/2
    for loop in loops:
        spline = curve.splines.new("POLY")
        spline.points.add(len(loop)-1)
        for point, (x, y) in zip(spline.points, loop):
            point.co = ((x/cols-.5)*width, (y/rows-.5)*height, 0, 1)
        spline.use_cyclic_u = True
    temp = bpy.data.objects.new("Temporary outline", curve)
    context.collection.objects.link(temp)
    try:
        context.view_layer.update()
        evaluated = temp.evaluated_get(context.evaluated_depsgraph_get())
        mesh = bpy.data.meshes.new_from_object(evaluated)
    finally:
        bpy.data.objects.remove(temp, do_unlink=True)
        bpy.data.curves.remove(curve)
    mesh.name = image.name + " - cutout"
    mesh.transform(Matrix.Rotation(math.pi/2, 4, "X"))
    # Curve tessellation separates cap and wall vertices. Weld them for export.
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=max(width*1e-7, 1e-8))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    if not mesh.polygons:
        bpy.data.meshes.remove(mesh)
        raise ValueError("Outline could not be filled")
    obj = bpy.data.objects.new(image.name.rsplit(".", 1)[0] + " - solid", mesh)
    context.collection.objects.link(obj)
    obj.location = context.scene.cursor.location
    front, edge = make_materials(image)
    mesh.materials.append(front)
    mesh.materials.append(edge)
    for layer in list(mesh.uv_layers):
        mesh.uv_layers.remove(layer)
    uv = mesh.uv_layers.new(name="PNG UV")
    uv.active_render = True
    for poly in mesh.polygons:
        poly.material_index = 0 if poly.normal.y < -0.9 else 1
        poly.use_smooth = abs(poly.normal.y) < 0.9
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            uv.data[li].uv = (co.x/width+.5, co.z/height+.5)
    if bevel > 0:
        mod = obj.modifiers.new("Soft cut edges", "BEVEL")
        mod.width = bevel
        mod.segments = 4
        mod.harden_normals = True
        mod.limit_method = "ANGLE"
        mod.material = 1
        mod.use_clamp_overlap = True
    for old in context.selected_objects:
        old.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def draw_options(layout, settings):
    for name in ("width", "thickness", "bevel", "threshold", "tolerance",
                 "smoothing", "holes", "pack"):
        layout.prop(settings, name)


class PNGCUTOUT_PG_settings(bpy.types.PropertyGroup):
    width: FloatProperty(name="Image width (m)", default=2, min=0.001, max=1000)
    thickness: FloatProperty(name="Thickness (mm)", default=12, min=0.01, max=1000)
    bevel: FloatProperty(name="Bevel (mm)", default=1, min=0, max=100)
    threshold: FloatProperty(name="Alpha cutoff", default=0.5, min=0.01, max=1)
    tolerance: FloatProperty(name="Trace tolerance (pixels)", default=0.35, min=0.1, max=10)
    smoothing: FloatProperty(name="Smooth radius (pixels)", default=8, min=0, max=100)
    holes: BoolProperty(name="Keep transparent holes", default=True)
    pack: BoolProperty(name="Pack image in blend", default=True)


class PNGCUTOUT_OT_import(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.png_cutout"
    bl_label = "Import PNG Cutout"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".png"
    filter_glob: StringProperty(default="*.png", options={"HIDDEN"})
    width: FloatProperty(name="Image width (m)", default=2, min=0.001, max=1000)
    thickness: FloatProperty(name="Thickness (mm)", default=12, min=0.01, max=1000)
    bevel: FloatProperty(name="Bevel (mm)", default=1, min=0, max=100)
    threshold: FloatProperty(name="Alpha cutoff", default=0.5, min=0.01, max=1)
    tolerance: FloatProperty(name="Trace tolerance (pixels)", default=0.35, min=0.1, max=10)
    smoothing: FloatProperty(name="Smooth radius (pixels)", default=8, min=0, max=100)
    holes: BoolProperty(name="Keep transparent holes", default=True)
    pack: BoolProperty(name="Pack image in blend", default=True)

    def draw(self, context):
        draw_options(self.layout, self)

    def execute(self, context):
        if context.mode != "OBJECT":
            self.report({"ERROR"}, "Switch to Object Mode first")
            return {"CANCELLED"}
        try:
            image = bpy.data.images.load(self.filepath, check_existing=True)
            create_cutout(context, image, self.width, self.thickness/1000,
                          self.bevel/1000, self.threshold, self.tolerance,
                          self.smoothing, self.holes)
            if self.pack and not image.packed_file:
                image.pack()
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PNGCUTOUT_PT_panel(bpy.types.Panel):
    bl_label = "PNG Cutout Maker"
    bl_idname = "PNGCUTOUT_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PNG Cutout"

    def draw(self, context):
        settings = context.scene.png_cutout_settings
        draw_options(self.layout, settings)
        op = self.layout.operator(PNGCUTOUT_OT_import.bl_idname, icon="IMAGE_DATA")
        for name in ("width", "thickness", "bevel", "threshold", "tolerance",
                     "smoothing", "holes", "pack"):
            setattr(op, name, getattr(settings, name))


classes = (PNGCUTOUT_PG_settings, PNGCUTOUT_OT_import, PNGCUTOUT_PT_panel)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.png_cutout_settings = PointerProperty(type=PNGCUTOUT_PG_settings)


def unregister():
    del bpy.types.Scene.png_cutout_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
