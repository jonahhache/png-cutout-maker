bl_info = {
    "name": "PNG Cutout Maker Public",
    "author": "Codex",
    "version": (1, 9, 1),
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
from mathutils.geometry import delaunay_2d_cdt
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
    mod.use_clamp_overlap = True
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


def build_cutout_mesh(context, image, width, thickness, threshold, tolerance,
                      smoothing, holes, cleanup):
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
        loops = [p for p in loops if signed_area(p) > 0
                 or abs(signed_area(p)) > max(4, (cleanup/stride*2)**2)]
    if not holes:
        loops = [p for p in loops if signed_area(p) > 0]
    if not loops:
        raise ValueError("No usable outline found")

    rows, cols = mask.shape
    height = width*h/w
    if all(signed_area(loop) > 0 for loop in loops):
        # A single cap polygon per disconnected opaque island: do not expose
        # the curve tessellator's internal triangles as editable face edges.
        vertices, faces = [], []
        half_depth = thickness/2
        for loop in loops:
            count = len(loop)
            start = len(vertices)
            points = [((x/cols-.5)*width, (y/rows-.5)*height)
                      for x, y in loop]
            vertices.extend((x, -half_depth, z) for x, z in points)
            vertices.extend((x, half_depth, z) for x, z in points)
            front = list(range(start, start+count))
            back = list(range(start+count, start+2*count))
            faces.extend((front, list(reversed(back))))
            for i in range(count):
                nxt = (i+1) % count
                faces.append((front[i], front[nxt], back[nxt], back[i]))
        mesh = bpy.data.meshes.new(image.name + " - cutout")
        mesh.from_pydata(vertices, [], faces)
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(mesh)
        bm.free()
    else:
        # Blender mesh polygons cannot represent a cap with holes. Keep the
        # existing curve tessellation only for silhouettes that contain holes.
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
        mesh.transform(Matrix.Rotation(math.pi/2, 4, "X"))
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=max(width*1e-7, 1e-8))
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(mesh)
        bm.free()

    mesh.name = image.name + " - cutout"
    mesh.update()
    if not mesh.polygons:
        bpy.data.meshes.remove(mesh)
        raise ValueError("Outline could not be filled")
    uv = mesh.uv_layers.new(name="PNG UV")
    uv.active_render = True
    for poly in mesh.polygons:
        poly.material_index = 0 if poly.normal.y < -0.9 else 1
        poly.use_smooth = abs(poly.normal.y) < 0.9
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            uv.data[li].uv = (co.x/width+.5, co.z/height+.5)
    return mesh


def create_cutout(context, image, width, thickness, bevel, threshold, tolerance, smoothing, holes, cleanup=3):
    mesh = build_cutout_mesh(context, image, width, thickness, threshold,
                             tolerance, smoothing, holes, cleanup)
    obj = bpy.data.objects.new(image.name.rsplit(".", 1)[0] + " - solid", mesh)
    context.collection.objects.link(obj)
    obj.location = context.scene.cursor.location
    obj["png_cutout_image"] = image.name
    obj["png_cutout_width"] = width
    obj["png_cutout_thickness"] = thickness
    front, edge = make_materials(image)
    mesh.materials.append(front)
    mesh.materials.append(edge)
    base_mesh = mesh.copy()
    base_mesh.name = image.name + " - flat cutout base"
    base_mesh.use_fake_user = True
    obj["png_cutout_base_mesh"] = base_mesh.name
    if bevel > 0:
        add_cutout_bevel(obj, bevel)
    for old in context.selected_objects:
        old.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def draw_options(layout, settings):
    for name in ("width", "thickness", "threshold", "tolerance",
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
def update_width(settings, context):
    update_selected_dimensions(settings, context, "width")


def update_thickness(settings, context):
    update_selected_dimensions(settings, context, "thickness")


def displacement_strength_get(settings):
    obj = bpy.context.active_object
    mod = obj.modifiers.get("Cutout Displacement") if obj and obj.type == "MESH" else None
    return mod.strength * 1000 if mod else 1


def displacement_strength_set(settings, value):
    obj = bpy.context.active_object
    mod = obj.modifiers.get("Cutout Displacement") if obj and obj.type == "MESH" else None
    if mod:
        mod.strength = value / 1000


def height_material():
    obj = bpy.context.active_object
    if not obj or obj.type != "MESH" or not obj.data.materials:
        return None
    mat = obj.data.materials[0]
    if mat and mat.use_nodes and mat.node_tree.nodes.get("Cutout Height Displacement"):
        return mat
    return None


def ensure_height_invert(mat):
    tree = mat.node_tree
    node = tree.nodes.get("Cutout Height Invert")
    if node:
        return node
    disp = tree.nodes.get("Cutout Height Displacement")
    bump = tree.nodes.get("Cutout Surface Bump")
    if not disp or not disp.inputs["Height"].is_linked:
        return None
    height = disp.inputs["Height"].links[0].from_socket
    node = tree.nodes.new("ShaderNodeInvert")
    node.name = "Cutout Height Invert"
    node.label = "Invert height"
    node.location = (disp.location.x - 220, disp.location.y)
    node.inputs["Fac"].default_value = 0
    tree.links.new(height, node.inputs["Color"])
    tree.links.new(node.outputs["Color"], disp.inputs["Height"])
    if bump:
        tree.links.new(node.outputs["Color"], bump.inputs["Height"])
    return node


def height_scale_get(settings):
    mat = height_material()
    return mat.node_tree.nodes["Cutout Height Displacement"].inputs["Scale"].default_value if mat else .001


def height_scale_set(settings, value):
    mat = height_material()
    if mat:
        mat.node_tree.nodes["Cutout Height Displacement"].inputs["Scale"].default_value = value


def height_invert_get(settings):
    mat = height_material()
    node = mat.node_tree.nodes.get("Cutout Height Invert") if mat else None
    return bool(node and node.inputs["Fac"].default_value > .5)


def height_invert_set(settings, value):
    mat = height_material()
    node = ensure_height_invert(mat) if mat else None
    if node:
        node.inputs["Fac"].default_value = 1 if value else 0


def ensure_render_displacement(obj):
    name = "Cutout Adaptive Displacement"
    mod = obj.modifiers.get(name)
    if mod and mod.type != "SUBSURF":
        obj.modifiers.remove(mod)
        mod = None
    if not mod:
        mod = obj.modifiers.new(name, "SUBSURF")
    if not hasattr(mod, "use_adaptive_subdivision"):
        obj.modifiers.remove(mod)
        raise RuntimeError("This Blender version does not support adaptive displacement")
    mod.subdivision_type = "SIMPLE"
    mod.use_adaptive_subdivision = True
    mod.adaptive_space = "PIXEL"
    mod.adaptive_pixel_size = 4.0
    # Keep the editable cap as a single face; subdivide only for Cycles render.
    mod.show_viewport = False
    mod.show_render = True
    mod.show_in_editmode = False
    return mod


class PNGCUTOUT_PUBLIC_PG_settings(bpy.types.PropertyGroup):
    height_scale: FloatProperty(name="Displacement scale", min=.001, max=.04,
                                soft_min=.001, soft_max=.04, precision=4,
                                get=height_scale_get, set=height_scale_set)
    height_invert: BoolProperty(name="Invert Height", get=height_invert_get, set=height_invert_set)
    displacement_strength: FloatProperty(name="Displacement strength (mm)", min=-100, max=100,
                                        get=displacement_strength_get, set=displacement_strength_set)
    width: FloatProperty(name="Image width (m)", default=2, min=0.001, max=1000, update=update_width)
    thickness: FloatProperty(name="Thickness (mm)", default=12, min=0.01, max=1000, update=update_thickness)
    threshold: FloatProperty(name="Alpha cutoff", default=0.5, min=0.01, max=1)
    tolerance: FloatProperty(name="Trace tolerance (pixels)", default=0.35, min=0.1, max=10)
    smoothing: FloatProperty(name="Smooth radius (pixels)", default=8, min=0, max=100)
    cleanup: IntProperty(name="Clean gaps (pixels)", default=3, min=0, max=20)
    holes: BoolProperty(name="Keep transparent holes", default=True)
    pack: BoolProperty(name="Pack image in blend", default=True)


class PNGCUTOUT_PUBLIC_OT_import(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.png_cutout_public"
    bl_label = "Import PNG Cutout"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".png"
    filter_glob: StringProperty(default="*.png", options={"HIDDEN"})
    width: FloatProperty(name="Image width (m)", default=2, min=0.001, max=1000)
    thickness: FloatProperty(name="Thickness (mm)", default=12, min=0.01, max=1000)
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
                                0.0, self.threshold, self.tolerance,
                                self.smoothing, self.holes, self.cleanup)
            for field in ("threshold", "tolerance", "smoothing", "cleanup", "holes", "pack"):
                obj["png_cutout_" + field] = getattr(self, field)
            if self.pack and not image.packed_file:
                image.pack()
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PNGCUTOUT_PUBLIC_PT_panel(bpy.types.Panel):
    bl_label = "PNG Cutout Maker"
    bl_idname = "PNGCUTOUT_PUBLIC_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PNG Cutout"

    def draw(self, context):
        settings = context.scene.png_cutout_public_settings
        self.layout.label(text="Selected cutout or next import")
        draw_options(self.layout, settings)
        self.layout.operator("object.png_cutout_public_load", text="Load Selected Settings")
        self.layout.operator("object.png_cutout_public_retrace", text="Retrace Selected Cutout")
        obj = context.active_object
        normal = obj.modifiers.get("Cutout Weighted Normals") if obj and obj.type == "MESH" else None
        box = self.layout.box()
        box.label(text="Surface Detail")
        box.operator("object.png_cutout_public_relief_preview", text="Add Height + Bump")
        relief = None
        if obj and obj.type == "MESH" and obj.data.materials:
            mat = obj.data.materials[0]
            if mat and mat.use_nodes:
                relief = mat.node_tree.nodes.get("Cutout Height Displacement")
        if relief:
            box.prop(context.scene.png_cutout_public_settings, "height_scale")
            box.prop(context.scene.png_cutout_public_settings, "height_invert")
            bump = mat.node_tree.nodes.get("Cutout Surface Bump")
            if bump:
                box.prop(bump.inputs["Strength"], "default_value", text="Bump strength")
                box.prop(bump.inputs["Distance"], "default_value", text="Bump distance")
            box.label(text="Shader displacement + bump; flat face preserved")
            box.label(text="Cycles needed for true displacement")
            box.operator("object.png_cutout_public_bake_height", text="Convert Displacement to Mesh")
        box.operator("object.png_cutout_public_add_normals", text="Add Weighted Normals")
        if normal:
            box.prop(normal, "weight", text="Face weighting")
        self.layout.operator("object.png_cutout_public_apply_modifiers", text="Apply Modifiers", icon="CHECKMARK")
        self.layout.label(text="Width and thickness update live")
        op = self.layout.operator(PNGCUTOUT_PUBLIC_OT_import.bl_idname, icon="IMAGE_DATA")
        for name in ("width", "thickness", "threshold", "tolerance",
                     "smoothing", "cleanup", "holes", "pack"):
            setattr(op, name, getattr(settings, name))


class PNGCUTOUT_PUBLIC_OT_bake_height(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_bake_height"
    bl_label = "Bake Height to Mesh"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return bool(context.mode == "OBJECT" and obj and obj.type == "MESH"
                    and obj.data.materials)

    def execute(self, context):
        source = context.active_object
        front = source.data.materials[0]
        if not front or not front.use_nodes:
            self.report({"ERROR"}, "Height material missing")
            return {"CANCELLED"}
        tree = front.node_tree
        disp = tree.nodes.get("Cutout Height Displacement")
        invert = tree.nodes.get("Cutout Height Invert")
        bw = next((n for n in tree.nodes if n.type == "RGBTOBW"
                   and disp and any((l.to_node == disp and l.to_socket.name == "Height")
                                    or (invert and l.to_node == invert)
                                    for l in n.outputs["Val"].links)), None)
        tex = next((n for n in tree.nodes if n.type == "TEX_IMAGE" and n.image), None)
        if not disp or not bw or not tex or not source.data.uv_layers.active:
            self.report({"ERROR"}, "Create a height preview first")
            return {"CANCELLED"}
        image = tex.image
        width, height = image.size
        if not width or not height:
            self.report({"ERROR"}, "Height image has no pixels")
            return {"CANCELLED"}
        # Bake the evaluated perimeter bevel before sampling relief.
        temp = source.copy()
        temp.data = source.data
        context.collection.objects.link(temp)
        try:
            for mod in list(temp.modifiers):
                if mod.type != "BEVEL" and mod.name != "Cutout Relief Detail":
                    temp.modifiers.remove(mod)
            context.view_layer.update()
            dg = context.evaluated_depsgraph_get()
            mesh = bpy.data.meshes.new_from_object(temp.evaluated_get(dg),
                                                  preserve_all_data_layers=True, depsgraph=dg)
        finally:
            bpy.data.objects.remove(temp, do_unlink=True)
        mat = None
        try:
            refine_relief_front(mesh)
            uv = mesh.uv_layers.active.data
            ids, coords = [], []
            for face in mesh.polygons:
                if face.material_index == 0 and face.normal.y < -.999:
                    for li in face.loop_indices:
                        ids.append(mesh.loops[li].vertex_index)
                        coords.append(tuple(uv[li].uv))
            if not ids:
                raise ValueError("No planar front face found")
            ids = np.asarray(ids, dtype=np.int32)
            coords = np.asarray(coords, dtype=np.float32)
            unique, first = np.unique(ids, return_index=True)
            coords = coords[first]
            pixels = np.empty(width * height * 4, dtype=np.float32)
            image.pixels.foreach_get(pixels)
            rgb = pixels.reshape(height, width, 4)[:, :, :3]
            x = np.clip(coords[:, 0] * width - .5, 0, width - 1)
            y = np.clip(coords[:, 1] * height - .5, 0, height - 1)
            x0, y0 = x.astype(int), y.astype(int)
            x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
            fx, fy = (x - x0)[:, None], (y - y0)[:, None]
            sample = ((1-fy) * ((1-fx)*rgb[y0, x0] + fx*rgb[y0, x1])
                      + fy * ((1-fx)*rgb[y1, x0] + fx*rgb[y1, x1]))
            luminance = sample @ np.array([.2126, .7152, .0722])
            if invert and invert.inputs["Fac"].default_value > .5:
                luminance = 1 - luminance
            bm = bmesh.new()
            bm.from_mesh(mesh)
            boundary = [(tuple(e.verts[0].co), tuple(e.verts[1].co))
                        for e in bm.edges if len({f.material_index for f in e.link_faces}) > 1]
            bm.free()
            positions = np.asarray([tuple(mesh.vertices[int(i)].co) for i in unique])
            fade = np.ones(len(unique))
            if boundary:
                segments = np.asarray(boundary)
                a = segments[:, 0, :][:, [0, 2]]
                v = segments[:, 1, :][:, [0, 2]] - a
                denom = np.maximum((v*v).sum(axis=1), 1e-15)
                span = float(np.ptp(positions[:, 0]))
                fade_width = max(span * .01, 1e-6)
                for start in range(0, len(unique), 256):
                    q = positions[start:start+256, :][:, [0, 2]][:, None, :] - a
                    t = np.clip((q*v).sum(axis=2) / denom, 0, 1)
                    distance = np.sqrt(((q-t[:, :, None]*v)**2).sum(axis=2).min(axis=1))
                    f = np.clip(distance / fade_width, 0, 1)
                    fade[start:start+256] = f*f*(3-2*f)
            amount = (luminance - disp.inputs["Midlevel"].default_value)
            amount *= disp.inputs["Scale"].default_value * fade
            for i, delta in zip(unique, amount):
                mesh.vertices[int(i)].co.y -= float(delta)
            mesh.update()
            for face in mesh.polygons:
                if face.material_index == 0:
                    face.use_smooth = True
            mesh.update()
            mat = front.copy()
            mat.name = "Cutout Baked Height"
            mesh.materials[0] = mat
            output = next(n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
            for link in list(output.inputs["Displacement"].links):
                mat.node_tree.links.remove(link)
            baked_node = mat.node_tree.nodes.get("Cutout Height Displacement")
            if baked_node:
                mat.node_tree.nodes.remove(baked_node)
            mat.displacement_method = "BUMP"
            source.data = mesh
            for mod in list(source.modifiers):
                if mod.type == "BEVEL" or mod.name in {"Cutout Relief Detail", "Cutout Weighted Normals"}:
                    source.modifiers.remove(mod)
        except Exception as exc:
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
            if mat and mat.users == 0:
                bpy.data.materials.remove(mat)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def refine_relief_front(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.normal_update()
        initial_span = max(v.co.x for v in bm.verts) - min(v.co.x for v in bm.verts)
        boundary_spacing = max(initial_span / 384, 1e-6)
        for _ in range(12):
            cap_faces = [f for f in bm.faces if f.material_index == 0 and f.normal.y < -.999]
            cap_set = set(cap_faces)
            rim_edges = [e for e in bm.edges
                         if any(f in cap_set for f in e.link_faces)
                         and not all(f in cap_set for f in e.link_faces)]
            long_rim_edges = [e for e in rim_edges if e.calc_length() > boundary_spacing]
            if not long_rim_edges:
                break
            if len(bm.verts) + len(long_rim_edges) > 150000:
                break
            bmesh.ops.subdivide_edges(bm, edges=long_rim_edges, cuts=1,
                                      use_grid_fill=True)
            bm.normal_update()
        faces = [f for f in bm.faces if f.material_index == 0 and f.normal.y < -.999]
        if not faces:
            raise ValueError("No planar front face found")
        face_set = set(faces)
        boundary = [e for e in bm.edges
                    if any(f in face_set for f in e.link_faces)
                    and not all(f in face_set for f in e.link_faces)]
        if not boundary:
            raise ValueError("Could not find the PNG silhouette and hole boundaries")

        bm.verts.ensure_lookup_table()
        bm.verts.index_update()
        adjacency = {}
        for edge in boundary:
            a, b = edge.verts
            adjacency.setdefault(a, []).append(b)
            adjacency.setdefault(b, []).append(a)
        if any(len(neighbors) != 2 for neighbors in adjacency.values()):
            raise ValueError("The PNG boundary is not a set of closed loops")
        loops, unseen = [], set(adjacency)
        while unseen:
            start = min(unseen, key=lambda v: v.index)
            loop, previous, current = [], None, start
            while True:
                loop.append(current)
                unseen.discard(current)
                neighbors = adjacency[current]
                following = neighbors[0] if neighbors[0] is not previous else neighbors[1]
                previous, current = current, following
                if current is start:
                    break
                if current not in unseen:
                    raise ValueError("The PNG boundary contains a broken loop")
            loops.append(loop)

        xmin = min(v.co.x for loop in loops for v in loop)
        xmax = max(v.co.x for loop in loops for v in loop)
        zmin = min(v.co.z for loop in loops for v in loop)
        zmax = max(v.co.z for loop in loops for v in loop)
        span_x, span_z = xmax-xmin, zmax-zmin
        if span_x <= 1e-8 or span_z <= 1e-8:
            raise ValueError("The PNG front face has no usable area")

        def loop_area(points):
            return sum(a[0] * b[1] - b[0] * a[1]
                       for a, b in zip(points, points[1:] + points[:1])) * .5

        def point_in_loop(x, z, points):
            inside = False
            for a, b in zip(points, points[1:] + points[:1]):
                if (a[1] > z) != (b[1] > z):
                    hit_x = (b[0]-a[0]) * (z-a[1]) / (b[1]-a[1]) + a[0]
                    if x < hit_x:
                        inside = not inside
            return inside

        loop_points = [[(v.co.x, v.co.z) for v in loop] for loop in loops]
        cdt_loops = []
        for i, points in enumerate(loop_points):
            probe = points[0]
            depth = sum(point_in_loop(probe[0], probe[1], other)
                        for j, other in enumerate(loop_points) if j != i)
            wants_ccw = depth % 2 == 0
            is_ccw = loop_area(points) > 0
            ordered = list(loops[i])
            if wants_ccw != is_ccw:
                ordered.reverse()
            cdt_loops.append(ordered)

        def make_grid(resolution):
            rz = max(2, round(resolution * span_z / span_x))
            step_x, step_z = span_x / resolution, span_z / rz
            points = []
            for iz in range(1, rz):
                z = zmin + step_z * iz
                crossings = []
                for loop in loop_points:
                    for a, b in zip(loop, loop[1:] + loop[:1]):
                        if (a[1] > z) != (b[1] > z):
                            crossings.append((b[0]-a[0]) * (z-a[1]) / (b[1]-a[1]) + a[0])
                crossings.sort()
                for left, right in zip(crossings[::2], crossings[1::2]):
                    first = max(1, math.floor((left-xmin) / step_x) + 1)
                    last = min(resolution-1, math.ceil((right-xmin) / step_x) - 1)
                    for ix in range(first, last+1):
                        x = xmin + step_x * ix
                        if left < x < right:
                            points.append((x, z))
            return points, rz

        resolution_x = 384
        grid_points, resolution_z = make_grid(resolution_x)
        boundary_verts = sorted(adjacency, key=lambda v: v.index)
        if len(boundary_verts) + len(grid_points) > 150000:
            factor = math.sqrt(150000 / (len(boundary_verts) + len(grid_points)))
            resolution_x = max(64, int(resolution_x * factor))
            grid_points, resolution_z = make_grid(resolution_x)
        if len(boundary_verts) + len(grid_points) > 150000:
            raise ValueError("PNG boundary is too detailed for the relief mesh safety limit")

        coords = [(v.co.x, v.co.z) for v in boundary_verts] + grid_points
        indices = {v: i for i, v in enumerate(boundary_verts)}
        constraints = [(indices[e.verts[0]], indices[e.verts[1]]) for e in boundary]
        loop_faces = [[indices[v] for v in loop] for loop in cdt_loops]
        cdt_coords, _, triangles, original_vertices, *_ = delaunay_2d_cdt(
            coords, constraints, loop_faces, 3, 1e-8)
        triangles = [tri for tri in triangles if len(tri) == 3]
        if not triangles:
            raise ValueError("Could not triangulate the PNG front face")

        old_front = list(faces)
        bmesh.ops.delete(bm, geom=old_front, context="FACES")
        loose_edges = [e for e in bm.edges if not e.link_faces]
        if loose_edges:
            bmesh.ops.delete(bm, geom=loose_edges, context="EDGES")
        loose_verts = [v for v in bm.verts if not v.link_edges]
        if loose_verts:
            bmesh.ops.delete(bm, geom=loose_verts, context="VERTS")
        bm.verts.ensure_lookup_table()

        input_vertex_map = list(boundary_verts)
        front_y = sum(v.co.y for v in boundary_verts) / len(boundary_verts)
        input_vertex_map.extend(bm.verts.new((x, front_y, z)) for x, z in grid_points)
        vertex_map = {}
        for i, source_ids in enumerate(original_vertices):
            if source_ids:
                vertex_map[i] = input_vertex_map[source_ids[0]]
            else:
                vertex_map[i] = bm.verts.new((cdt_coords[i][0], front_y, cdt_coords[i][1]))
        bm.verts.ensure_lookup_table()
        uv_layer = bm.loops.layers.uv.active
        new_faces = []
        for tri in triangles:
            try:
                face = bm.faces.new([vertex_map[i] for i in tri])
            except ValueError:
                continue
            if face.normal.y > 0:
                face.normal_flip()
            face.material_index = 0
            face.smooth = True
            if uv_layer:
                for loop in face.loops:
                    loop[uv_layer].uv = (loop.vert.co.x / span_x + .5,
                                         loop.vert.co.z / span_z + .5)
            new_faces.append(face)
        if not new_faces:
            raise ValueError("Could not build the PNG relief surface")
        bm.normal_update()
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.update()
    for face in mesh.polygons:
        if face.material_index == 0 and face.normal.y < -.999:
            face.use_smooth = True
    mesh.update()


class PNGCUTOUT_PUBLIC_OT_relief_preview(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_relief_preview"
    bl_label = "Add Height + Bump"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.mode == "OBJECT" and context.active_object
                    and context.active_object.type == "MESH")

    def execute(self, context):
        source = context.active_object
        if not identify_cutout(source) or not source.data.materials:
            self.report({"ERROR"}, "Select a PNG cutout")
            return {"CANCELLED"}
        base_name = source.get("png_cutout_base_mesh")
        base_mesh = bpy.data.meshes.get(base_name) if base_name else None
        if base_mesh and base_mesh != source.data:
            source.data = base_mesh
        if not source.data.materials:
            self.report({"ERROR"}, "Cutout base mesh has no material")
            return {"CANCELLED"}
        front = source.data.materials[0]
        if not front or not front.use_nodes:
            self.report({"ERROR"}, "Cutout image material is missing")
            return {"CANCELLED"}
        image = next((n.image for n in front.node_tree.nodes
                      if n.type == "TEX_IMAGE" and n.image), None)
        if not image:
            self.report({"ERROR"}, "Source image is missing")
            return {"CANCELLED"}
        if not base_mesh:
            try:
                flat_mesh = build_cutout_mesh(
                    context, image,
                    float(source.get("png_cutout_width", 2.0)),
                    float(source.get("png_cutout_thickness", 0.012)),
                    float(source.get("png_cutout_threshold", .5)),
                    float(source.get("png_cutout_tolerance", .35)),
                    float(source.get("png_cutout_smoothing", 8.0)),
                    bool(source.get("png_cutout_holes", True)),
                    int(source.get("png_cutout_cleanup", 3)))
                for material in source.data.materials:
                    flat_mesh.materials.append(material)
                base_mesh = flat_mesh.copy()
                base_mesh.name = source.name + " - flat cutout base"
                base_mesh.use_fake_user = True
                source.data = flat_mesh
                source["png_cutout_base_mesh"] = base_mesh.name
            except Exception as exc:
                self.report({"ERROR"}, f"Could not rebuild the flat cutout face: {exc}")
                return {"CANCELLED"}
        mat = front
        try:
            if front.users > 1:
                mat = front.copy()
                mat.name = "Cutout Height + Bump"
                source.data.materials[0] = mat
            tree = mat.node_tree
            bs = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
            output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
            tex = next(n for n in tree.nodes if n.type == "TEX_IMAGE" and n.image == image)
            bw = tree.nodes.get("Cutout Height Luminance") or tree.nodes.new("ShaderNodeRGBToBW")
            bw.name = "Cutout Height Luminance"
            bw.location = (tex.location.x + 220, tex.location.y - 180)
            for link in list(bw.inputs["Color"].links):
                tree.links.remove(link)
            tree.links.new(tex.outputs["Color"], bw.inputs["Color"])
            bump = tree.nodes.get("Cutout Surface Bump") or tree.nodes.new("ShaderNodeBump")
            bump.name = "Cutout Surface Bump"
            bump.location = (bs.location.x - 220, bs.location.y - 220)
            bump.inputs["Strength"].default_value = max(bump.inputs["Strength"].default_value, .25)
            bump.inputs["Distance"].default_value = max(bump.inputs["Distance"].default_value, .0005)
            disp = tree.nodes.get("Cutout Height Displacement") or tree.nodes.new("ShaderNodeDisplacement")
            disp.name = "Cutout Height Displacement"
            disp.location = (bs.location.x, bs.location.y - 450)
            disp.inputs["Midlevel"].default_value = .5
            disp.inputs["Scale"].default_value = max(disp.inputs["Scale"].default_value, .001)
            invert = ensure_height_invert(mat)
            height = invert.outputs["Color"] if invert else bw.outputs["Val"]
            for socket in (bump.inputs["Height"], disp.inputs["Height"],
                           bs.inputs["Normal"], output.inputs["Displacement"]):
                for link in list(socket.links):
                    tree.links.remove(link)
            tree.links.new(height, bump.inputs["Height"])
            tree.links.new(bump.outputs["Normal"], bs.inputs["Normal"])
            tree.links.new(height, disp.inputs["Height"])
            tree.links.new(disp.outputs["Displacement"], output.inputs["Displacement"])
            for mod in list(source.modifiers):
                if mod.name in {"Cutout Detail", "Cutout Displacement", "Cutout Relief Detail"}:
                    source.modifiers.remove(mod)
            ensure_render_displacement(source)
            mat.displacement_method = "BOTH"
        except Exception as exc:
            if mat and mat.users == 0:
                bpy.data.materials.remove(mat)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class PNGCUTOUT_PUBLIC_OT_add_normals(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_add_normals"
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


class PNGCUTOUT_PUBLIC_OT_add_displacement(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_add_displacement"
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


class PNGCUTOUT_PUBLIC_OT_apply_modifiers(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_apply_modifiers"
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


class PNGCUTOUT_PUBLIC_OT_load(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_load"
    bl_label = "Load Selected Settings"

    def execute(self, context):
        global _syncing
        obj = context.active_object
        if not identify_cutout(obj):
            self.report({"WARNING"}, "Select a PNG cutout first")
            return {"CANCELLED"}
        s = context.scene.png_cutout_public_settings
        _syncing = True
        try:
            s.width = obj["png_cutout_width"]
            s.thickness = obj["png_cutout_thickness"] * 1000
            for field in ("threshold", "tolerance", "smoothing", "cleanup", "holes", "pack"):
                if "png_cutout_" + field in obj:
                    setattr(s, field, obj["png_cutout_" + field])
        finally:
            _syncing = False
        return {"FINISHED"}


class PNGCUTOUT_PUBLIC_OT_retrace(bpy.types.Operator):
    bl_idname = "object.png_cutout_public_retrace"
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
        s = context.scene.png_cutout_public_settings
        try:
            temp = create_cutout(context, image, s.width, s.thickness / 1000,
                                 0.0, s.threshold, s.tolerance,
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


classes = (PNGCUTOUT_PUBLIC_PG_settings, PNGCUTOUT_PUBLIC_OT_import,
           PNGCUTOUT_PUBLIC_OT_relief_preview, PNGCUTOUT_PUBLIC_OT_bake_height, PNGCUTOUT_PUBLIC_OT_add_normals, PNGCUTOUT_PUBLIC_OT_apply_modifiers, PNGCUTOUT_PUBLIC_OT_load,
           PNGCUTOUT_PUBLIC_OT_retrace, PNGCUTOUT_PUBLIC_PT_panel)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.png_cutout_public_settings = PointerProperty(type=PNGCUTOUT_PUBLIC_PG_settings)


def unregister():
    for handler in tuple(_apply_handlers):
        bpy.types.SpaceView3D.draw_handler_remove(handler, "WINDOW")
        _apply_handlers.discard(handler)
    del bpy.types.Scene.png_cutout_public_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

