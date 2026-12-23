bl_info = {
    "name": "PNG Cutout Maker",
    "author": "Codex",
    "version": (1, 8, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > PNG Cutout",
    "description": "Create solid, UV-mapped cutouts from PNG alpha",
    "category": "Import-Export",
}

import math
import blf
import time
from collections import defaultdict
import bpy
import bmesh
import numpy as np
from mathutils import Matrix
from bpy_extras.io_utils import ImportHelper
from bpy.props import BoolProperty, FloatProperty, IntProperty, PointerProperty, StringProperty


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


def trace_alpha(alpha, threshold, tolerance, smoothing):
    """March through interpolated alpha contours at pixel centers."""
    a = np.pad(alpha, 1)
    bl, br, tr, tl = a[:-1, :-1], a[:-1, 1:], a[1:, 1:], a[1:, :-1]
    level = min(float(threshold), 1.0 - 1e-5)
    cases = ((bl >= level).astype(np.uint8) + 2*(br >= level)
             + 4*(tr >= level) + 8*(tl >= level)).astype(np.uint8)
    # Directed segments keep the opaque region on the left.
    table = {1: ((0,3),), 2: ((1,0),), 3: ((1,3),), 4: ((2,1),),
             5: ((0,3),(2,1)), 6: ((2,0),), 7: ((2,3),),
             8: ((3,2),), 9: ((0,2),), 10: ((1,0),(3,2)),
             11: ((1,2),), 12: ((3,1),), 13: ((0,1),), 14: ((3,0),)}
    links = {}
    points = {}
    def edge(x, y, e):
        # Shared edge keys ensure neighboring cells join exactly.
        key = ((x,y,0), (x+1,y,1), (x,y+1,0), (x,y,1))[e]
        if key not in points:
            u,v,axis = key
            start = float(a[v,u])
            end = float(a[v+(axis==1),u+(axis==0)])
            t = (level-start)/(end-start) if end != start else 0.5
            points[key] = (u-0.5+(t if axis==0 else 0),
                           v-0.5+(t if axis==1 else 0))
        return key
    ys, xs = np.where((cases != 0) & (cases != 15))
    for y,x in zip(ys.tolist(), xs.tolist()):
        for start,end in table[int(cases[y,x])]:
            links[edge(x,y,start)] = edge(x,y,end)
    loops = []
    while links:
        first = next(iter(links))
        key = first
        loop = []
        while key in links:
            loop.append(points[key])
            key = links.pop(key)
            if key == first:
                break
        if key != first or len(loop) < 3 or abs(signed_area(loop)) < 4:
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


def mark_rim_edges(mesh):
    """Bevel only the cap-to-wall rims, leaving the silhouette corners alone."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.normal_update()
    weight = bm.edges.layers.float.get("bevel_weight_edge")
    if weight is None:
        weight = bm.edges.layers.float.new("bevel_weight_edge")
    for edge in bm.edges:
        normals = [abs(f.normal.y) for f in edge.link_faces]
        edge[weight] = 1.0 if len(normals) == 2 and max(normals) > 0.99 and min(normals) < 0.1 else 0.0
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def cutout_bevel(obj):
    for name in ("Cutout Bevel", "Soft cut edges"):
        mod = obj.modifiers.get(name)
        if mod and mod.type == "BEVEL":
            return mod
    return None


def add_cutout_bevel(obj, width):
    mark_rim_edges(obj.data)
    mod = obj.modifiers.new("Cutout Bevel", "BEVEL")
    mod.width = width
    mod.segments = 4
    mod.profile = 0.5
    mod.limit_method = "WEIGHT"
    mod.material = 1
    mod.harden_normals = True
    mod.use_clamp_overlap = False
    return mod


def close_alpha_gaps(alpha, radius):
    """Grayscale morphological closing removes narrow transparent cracks."""
    radius = int(radius)
    if radius <= 0:
        return alpha
    result = alpha
    for operation, pad_value in ((np.maximum, 0), (np.minimum, 1)):
        for axis in (0, 1):
            pads = [(0, 0), (0, 0)]
            pads[axis] = (radius, radius)
            padded = np.pad(result, pads, constant_values=pad_value)
            out = result.copy()
            for shift in range(2*radius+1):
                part = (padded[shift:shift+result.shape[0], :] if axis == 0
                        else padded[:, shift:shift+result.shape[1]])
                operation(out, part, out=out)
            result = out
    return result


def create_cutout(context, image, width, thickness, bevel, threshold, tolerance, smoothing, holes, cleanup=3):
    w, h = image.size
    if not w or not h:
        raise ValueError("Image has no pixels")
    pixels = np.empty(w*h*4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    stride = max(1, math.ceil(max(w, h)/4096))
    alpha = pixels.reshape(h, w, 4)[::stride, ::stride, 3].copy()
    del pixels
    mask = alpha >= threshold
    if not mask.any() or mask.all():
        raise ValueError("PNG must contain transparent and visible pixels")
    alpha = close_alpha_gaps(alpha, max(1, round(cleanup/stride)) if cleanup else 0)
    loops = trace_alpha(alpha, threshold, tolerance/stride, smoothing/stride)
    if cleanup:
        # Discard tiny enclosed pinholes while keeping the outer silhouette.
        loops = [p for p in loops if signed_area(p) > 0
                 or abs(signed_area(p)) > max(4, (cleanup/stride*2)**2)]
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
    obj["png_cutout_image"] = image.name
    obj["png_cutout_width"] = width
    obj["png_cutout_thickness"] = thickness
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
        add_cutout_bevel(obj, bevel)
    for old in context.selected_objects:
        old.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def draw_options(layout, settings):
    for name in ("width", "thickness", "bevel", "threshold", "tolerance",
                 "smoothing", "cleanup", "holes", "pack"):
        layout.prop(settings, name)


def identify_cutout(obj):
    if not obj or obj.type != "MESH":
        return False
    if "png_cutout_image" in obj:
        return True
    # Recognize objects generated by versions 1.1 and 1.2.
    if not obj.data.name.endswith(" - cutout") or not obj.data.materials:
        return False
    mat = obj.data.materials[0]
    if not mat or not mat.use_nodes or not mat.name.endswith(" - print"):
        return False
    image = next((n.image for n in mat.node_tree.nodes
                  if n.type == "TEX_IMAGE" and n.image), None)
    if not image or not obj.data.vertices:
        return False
    coords = [v.co for v in obj.data.vertices]
    obj["png_cutout_image"] = image.name
    obj["png_cutout_width"] = max(v.x for v in coords) - min(v.x for v in coords)
    obj["png_cutout_thickness"] = max(v.y for v in coords) - min(v.y for v in coords)
    return True


_syncing = False
_apply_handlers = set()


def update_selected_dimensions(settings, context, field):
    """Update the active cutout only. Tracing is done explicitly."""
    if _syncing:
        return
    obj = context.active_object if context else None
    if not identify_cutout(obj) or obj.mode != "OBJECT":
        return
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    width = float(obj.get("png_cutout_width", 0))
    thickness = float(obj.get("png_cutout_thickness", 0))
    if width <= 0 or thickness <= 0:
        return
    new_width = settings.width if field == "width" else width
    new_thickness = settings.thickness / 1000 if field == "thickness" else thickness
    sx = new_width / width
    sy = new_thickness / thickness
    for vertex in obj.data.vertices:
        vertex.co.x *= sx
        vertex.co.z *= sx
        vertex.co.y *= sy
    obj.data.update()
    obj["png_cutout_width"] = new_width
    obj["png_cutout_thickness"] = new_thickness
    if field != "bevel":
        return
    mod = cutout_bevel(obj)
    if not mod and settings.bevel > 0:
        mod = add_cutout_bevel(obj, settings.bevel / 1000)
    if mod:
        if mod.name == "Soft cut edges":
            mod.use_clamp_overlap = False
        if mod.limit_method != "WEIGHT":
            mark_rim_edges(obj.data)
        mod.name = "Cutout Bevel"
        mod.limit_method = "WEIGHT"
        mod.profile = 0.5
        mod.width = settings.bevel / 1000
        mod.show_viewport = settings.bevel > 0
        mod.show_render = settings.bevel > 0


def update_width(settings, context):
    update_selected_dimensions(settings, context, "width")


def update_thickness(settings, context):
    update_selected_dimensions(settings, context, "thickness")


def update_bevel(settings, context):
    update_selected_dimensions(settings, context, "bevel")


def displacement_strength_get(settings):
    obj = bpy.context.active_object
    mod = obj.modifiers.get("Cutout Displacement") if obj and obj.type == "MESH" else None
    return mod.strength * 1000 if mod else 1


def displacement_strength_set(settings, value):
    obj = bpy.context.active_object
    mod = obj.modifiers.get("Cutout Displacement") if obj and obj.type == "MESH" else None
    if mod:
        mod.strength = value / 1000


class PNGCUTOUT_PG_settings(bpy.types.PropertyGroup):
    displacement_strength: FloatProperty(name="Displacement strength (mm)", min=-100, max=100,
                                        get=displacement_strength_get, set=displacement_strength_set)
    width: FloatProperty(name="Image width (m)", default=2, min=0.001, max=1000, update=update_width)
    thickness: FloatProperty(name="Thickness (mm)", default=12, min=0.01, max=1000, update=update_thickness)
    bevel: FloatProperty(name="Bevel width (mm)", default=1, min=0, max=100, update=update_bevel)
    threshold: FloatProperty(name="Alpha cutoff", default=0.5, min=0.01, max=1)
    tolerance: FloatProperty(name="Trace tolerance (pixels)", default=0.35, min=0.1, max=10)
    smoothing: FloatProperty(name="Smooth radius (pixels)", default=8, min=0, max=100)
    cleanup: IntProperty(name="Clean gaps (pixels)", default=3, min=0, max=20)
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
    cleanup: IntProperty(name="Clean gaps (pixels)", default=3, min=0, max=20)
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
            obj = create_cutout(context, image, self.width, self.thickness/1000,
                                self.bevel/1000, self.threshold, self.tolerance,
                                self.smoothing, self.holes, self.cleanup)
            for field in ("threshold", "tolerance", "smoothing", "cleanup", "holes", "pack"):
                obj["png_cutout_" + field] = getattr(self, field)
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
        self.layout.label(text="Selected cutout or next import")
        draw_options(self.layout, settings)
        self.layout.operator("object.png_cutout_load", text="Load Selected Settings")
        self.layout.operator("object.png_cutout_retrace", text="Retrace Selected Cutout")
        self.layout.operator("object.png_cutout_add_bevel", text="Add Bevel Modifier", icon="MOD_BEVEL")
        mod = cutout_bevel(context.active_object) if context.active_object and context.active_object.type == "MESH" else None
        if mod:
            self.layout.prop(mod, "segments", text="Bevel segments")
            self.layout.prop(mod, "use_clamp_overlap", text="Clamp overlap")
        obj = context.active_object
        normal = obj.modifiers.get("Cutout Weighted Normals") if obj and obj.type == "MESH" else None
        displace = obj.modifiers.get("Cutout Displacement") if obj and obj.type == "MESH" else None
        box = self.layout.box()
        box.label(text="Surface Detail")
        box.operator("object.png_cutout_add_normals", text="Add Weighted Normals")
        if normal:
            box.prop(normal, "weight", text="Face weighting")
        box.operator("object.png_cutout_add_displacement", text="Add Image Displacement")
        if displace:
            box.prop(context.scene.png_cutout_settings, "displacement_strength")
            box.prop(displace, "mid_level", text="Neutral level")
            if displace.texture:
                box.prop(displace.texture, "image", text="Height image")
            detail = obj.modifiers.get("Cutout Detail")
            if detail:
                box.prop(detail, "levels", text="Detail levels")
        self.layout.operator("object.png_cutout_apply_modifiers", text="Apply Modifiers", icon="CHECKMARK")
        self.layout.label(text="Width, thickness and bevel update live")
        op = self.layout.operator(PNGCUTOUT_OT_import.bl_idname, icon="IMAGE_DATA")
        for name in ("width", "thickness", "bevel", "threshold", "tolerance",
                     "smoothing", "cleanup", "holes", "pack"):
            setattr(op, name, getattr(settings, name))


class PNGCUTOUT_OT_add_normals(bpy.types.Operator):
    bl_idname = "object.png_cutout_add_normals"
    bl_label = "Add Weighted Normals"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.mode == "OBJECT" and context.active_object
                    and context.active_object.type == "MESH")

    def execute(self, context):
        obj = context.active_object
        if obj.modifiers.get("Cutout Weighted Normals"):
            self.report({"INFO"}, "Weighted normals already present")
            return {"CANCELLED"}
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        # Smooth faces while retaining sharp changes at the cutout rim.
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.normal_update()
        for face in bm.faces:
            face.smooth = True
        for edge in bm.edges:
            if len(edge.link_faces) == 2:
                edge.smooth = edge.calc_face_angle(0) < math.radians(30)
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
        mod = obj.modifiers.new("Cutout Weighted Normals", "WEIGHTED_NORMAL")
        mod.keep_sharp = True
        mod.weight = 50
        return {"FINISHED"}


class PNGCUTOUT_OT_add_displacement(bpy.types.Operator):
    bl_idname = "object.png_cutout_add_displacement"
    bl_label = "Add Image Displacement"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.mode == "OBJECT" and context.active_object
                    and context.active_object.type == "MESH")

    def execute(self, context):
        obj = context.active_object
        if not identify_cutout(obj):
            self.report({"ERROR"}, "Select a PNG cutout with a source image")
            return {"CANCELLED"}
        if obj.modifiers.get("Cutout Displacement"):
            self.report({"INFO"}, "Image displacement already present")
            return {"CANCELLED"}
        image = bpy.data.images.get(obj["png_cutout_image"])
        if not image or not obj.data.uv_layers:
            self.report({"ERROR"}, "Source image and UV map are required")
            return {"CANCELLED"}
        # Simple subdivision adds sampling density without rounding the outline.
        detail = obj.modifiers.new("Cutout Detail", "SUBSURF")
        detail.subdivision_type = "SIMPLE"
        detail.levels = 2
        detail.render_levels = 2
        tex = bpy.data.textures.new(image.name + " - displacement", type="IMAGE")
        tex.image = image
        mod = obj.modifiers.new("Cutout Displacement", "DISPLACE")
        mod.texture = tex
        mod.texture_coords = "UV"
        mod.uv_layer = obj.data.uv_layers.active.name
        mod.strength = 0.001
        mod.mid_level = 0.5
        # Fade from the front face toward the back across the side walls.
        ymin = min(v.co.y for v in obj.data.vertices)
        epsilon = max(obj.dimensions.y * 1e-5, 1e-7)
        front = [v.index for v in obj.data.vertices if abs(v.co.y - ymin) <= epsilon]
        if front:
            group = obj.vertex_groups.new(name="Cutout Front")
            group.add(front, 1.0, "REPLACE")
            mod.vertex_group = group.name
        # Keep the shading modifier after the geometry modifiers.
        normal = obj.modifiers.get("Cutout Weighted Normals")
        if normal:
            obj.modifiers.move(list(obj.modifiers).index(normal), len(obj.modifiers)-1)
        return {"FINISHED"}


class PNGCUTOUT_OT_add_bevel(bpy.types.Operator):
    bl_idname = "object.png_cutout_add_bevel"
    bl_label = "Add Bevel Modifier"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.mode == "OBJECT" and context.active_object
                    and context.active_object.type == "MESH")

    def execute(self, context):
        obj = context.active_object
        existing = cutout_bevel(obj)
        if existing and existing.name == "Soft cut edges":
            if obj.data.users > 1:
                obj.data = obj.data.copy()
            mark_rim_edges(obj.data)
            existing.name = "Cutout Bevel"
            existing.limit_method = "WEIGHT"
            existing.use_clamp_overlap = False
            return {"FINISHED"}
        if existing:
            self.report({"INFO"}, "Cutout Bevel already exists")
            return {"CANCELLED"}
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        width = max(context.scene.png_cutout_settings.bevel / 1000, 0.001)
        add_cutout_bevel(obj, width)
        return {"FINISHED"}


class PNGCUTOUT_OT_apply_modifiers(bpy.types.Operator):
    bl_idname = "object.png_cutout_apply_modifiers"
    bl_label = "Apply Modifiers"
    bl_description = "Apply the selected mesh's modifier stack for export"
    bl_options = {"REGISTER", "UNDO"}
    _timer = None
    _handler = None
    _deadline = 0

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(context.mode == "OBJECT" and obj and obj.type == "MESH" and obj.modifiers)

    def execute(self, context):
        obj = context.active_object
        if obj.data.shape_keys:
            self.report({"ERROR"}, "Apply shape keys before applying modifiers")
            return {"CANCELLED"}
        try:
            if obj.data.users > 1:
                obj.data = obj.data.copy()
            with context.temp_override(object=obj, active_object=obj):
                for name in [m.name for m in obj.modifiers]:
                    result = bpy.ops.object.modifier_apply(modifier=name)
                    if "FINISHED" not in result:
                        raise RuntimeError("Could not apply " + name)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}

    def draw_wait(self):
        font = 0
        blf.size(font, 22)
        blf.position(font, 32, 64, 0)
        blf.draw(font, "Please wait — applying modifiers...")

    def invoke(self, context, event):
        if not context.window or not context.area or context.area.type != "VIEW_3D":
            return self.execute(context)
        self._handler = bpy.types.SpaceView3D.draw_handler_add(
            self.draw_wait, (), "WINDOW", "POST_PIXEL")
        _apply_handlers.add(self._handler)
        self._timer = context.window_manager.event_timer_add(0.35, window=context.window)
        self._deadline = time.monotonic() + 0.35
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type != "TIMER" or time.monotonic() < self._deadline:
            return {"RUNNING_MODAL"}
        try:
            return self.execute(context)
        finally:
            self.cleanup(context)

    def cleanup(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        if self._handler in _apply_handlers:
            bpy.types.SpaceView3D.draw_handler_remove(self._handler, "WINDOW")
            _apply_handlers.discard(self._handler)
            self._handler = None
        if context.area:
            context.area.tag_redraw()

    def cancel(self, context):
        self.cleanup(context)


class PNGCUTOUT_OT_load(bpy.types.Operator):
    bl_idname = "object.png_cutout_load"
    bl_label = "Load Selected Settings"

    def execute(self, context):
        global _syncing
        obj = context.active_object
        if not identify_cutout(obj):
            self.report({"WARNING"}, "Select a PNG cutout first")
            return {"CANCELLED"}
        s = context.scene.png_cutout_settings
        _syncing = True
        try:
            s.width = obj["png_cutout_width"]
            s.thickness = obj["png_cutout_thickness"] * 1000
            mod = cutout_bevel(obj)
            s.bevel = mod.width * 1000 if mod and mod.show_viewport else 0
            for field in ("threshold", "tolerance", "smoothing", "cleanup", "holes", "pack"):
                if "png_cutout_" + field in obj:
                    setattr(s, field, obj["png_cutout_" + field])
        finally:
            _syncing = False
        return {"FINISHED"}


class PNGCUTOUT_OT_retrace(bpy.types.Operator):
    bl_idname = "object.png_cutout_retrace"
    bl_label = "Retrace Selected Cutout"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.active_object
        if context.mode != "OBJECT" or not identify_cutout(obj):
            self.report({"WARNING"}, "Select a PNG cutout in Object Mode")
            return {"CANCELLED"}
        image = bpy.data.images.get(obj["png_cutout_image"])
        if not image:
            self.report({"ERROR"}, "Source image is missing")
            return {"CANCELLED"}
        s = context.scene.png_cutout_settings
        try:
            temp = create_cutout(context, image, s.width, s.thickness / 1000,
                                 s.bevel / 1000, s.threshold, s.tolerance,
                                 s.smoothing, s.holes, s.cleanup)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        old_mesh = obj.data
        new_mesh = temp.data
        generated_materials = list(new_mesh.materials)
        materials = list(old_mesh.materials)
        if materials:
            new_mesh.materials.clear()
            for mat in materials:
                new_mesh.materials.append(mat)
        obj.data = new_mesh
        bpy.data.objects.remove(temp, do_unlink=True)
        if old_mesh.users == 0:
            bpy.data.meshes.remove(old_mesh)
        for mat in generated_materials:
            if mat.users == 0:
                bpy.data.materials.remove(mat)
        obj["png_cutout_width"] = s.width
        obj["png_cutout_thickness"] = s.thickness / 1000
        for field in ("threshold", "tolerance", "smoothing", "cleanup", "holes", "pack"):
            obj["png_cutout_" + field] = getattr(s, field)
        for other in context.selected_objects:
            other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {"FINISHED"}


classes = (PNGCUTOUT_PG_settings, PNGCUTOUT_OT_import, PNGCUTOUT_OT_add_bevel,
           PNGCUTOUT_OT_add_normals, PNGCUTOUT_OT_add_displacement, PNGCUTOUT_OT_apply_modifiers, PNGCUTOUT_OT_load,
           PNGCUTOUT_OT_retrace, PNGCUTOUT_PT_panel)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.png_cutout_settings = PointerProperty(type=PNGCUTOUT_PG_settings)


def unregister():
    for handler in tuple(_apply_handlers):
        bpy.types.SpaceView3D.draw_handler_remove(handler, "WINDOW")
        _apply_handlers.discard(handler)
    del bpy.types.Scene.png_cutout_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
