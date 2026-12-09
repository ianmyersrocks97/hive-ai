"""Fixed bpy template/observer. Executed only by engine_tools, never model code."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ACCENTS = {"purple": (0.42, 0.055, 0.8, 1.0), "amber": (1.0, 0.36, 0.035, 1.0)}
SCALES = {"tight": 2.35, "wide": 5.6}
CAMERA_Z = {"tight": 3.55, "wide": 2.45}
LIGHTS = {
    "studio_softbox": [
        ("Key softbox", (-3, -4, 6), 850, 4, (0.85, 0.9, 1.0)),
        ("Fill softbox", (3, -2, 4), 250, 5, (0.85, 0.9, 1.0)),
    ],
    "studio_three_point": [
        ("Key softbox", (-3, -4, 6), 700, 4, (0.85, 0.9, 1.0)),
        ("Warm fill", (3, -2, 4), 450, 3, (1.0, 0.8, 0.6)),
        ("Rim light", (0, 3, 5), 900, 3, (0.55, 0.65, 1.0)),
    ],
}


def aim(obj, point):
    obj.rotation_euler = (Vector(point) - obj.location).to_track_quat("-Z", "Y").to_euler()


def material(name, color, metallic=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = 0.32
    return mat


def box(name, location, dimensions, mat, bevel=0.04):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(mat)
    if bevel:
        modifier = obj.modifiers.new("Soft machined edges", "BEVEL")
        modifier.width, modifier.segments = bevel, 3
        obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return obj


def build(r):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True
    scene.cycles.seed = r["seed"]
    scene.cycles.max_bounces = 3
    scene.render.threads_mode, scene.render.threads = "FIXED", 4
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 720, 1280, 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "AgX"
    scene.world = bpy.data.worlds.new("Studio world")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.018, 0.024, 0.04, 1)
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.3
    accent = material("Requested accent", ACCENTS[r["args"]["accent"]], 0.45)
    dark = material("Graphite", (0.028, 0.035, 0.055, 1), 0.35)
    floor = material("Studio floor", (0.055, 0.07, 0.105, 1), 0.15)
    image = bpy.data.images.load(r["asset"], check_existing=False)
    image.name = "Approved subject packed"
    image.pack()
    # Packed bytes are reusable after the staged source folder is removed.
    image.filepath = "//subject.png"
    width = min(2.45, 3.65 * image.size[0] / image.size[1])
    height = min(3.65, 2.45 * image.size[1] / image.size[0])
    center = 2.65
    box("Frame back", (0, 0.12, center), (width + 0.27, 0.20, height + 0.27), dark)
    for name, location, dimensions in [
        ("Accent left", (-width / 2 - 0.075, -0.045, center), (0.13, 0.16, height + 0.27)),
        ("Accent right", (width / 2 + 0.075, -0.045, center), (0.13, 0.16, height + 0.27)),
        ("Accent top", (0, -0.045, center + height / 2 + 0.075), (width, 0.16, 0.13)),
        ("Accent bottom", (0, -0.045, center - height / 2 - 0.075), (width, 0.16, 0.13)),
    ]:
        box(name, location, dimensions, accent, 0.025)
    # Plane local normal +Z becomes -Y, facing the camera; UVs retain source aspect.
    bpy.ops.mesh.primitive_plane_add(size=2, location=(0, -0.14, center), rotation=(math.pi / 2, 0, 0))
    subject = bpy.context.object
    subject.name = "Approved subject plane"
    subject.scale = (width / 2, height / 2, 1)
    mat = bpy.data.materials.new("Packed subject image")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    texture, emission, transparent, mix, output = [nodes.new(kind) for kind in ("ShaderNodeTexImage", "ShaderNodeEmission", "ShaderNodeBsdfTransparent", "ShaderNodeMixShader", "ShaderNodeOutputMaterial")]
    texture.image = image
    emission.inputs["Strength"].default_value = 0.9
    links.new(texture.outputs["Color"], emission.inputs["Color"])
    links.new(texture.outputs["Alpha"], mix.inputs[0])
    links.new(transparent.outputs[0], mix.inputs[1])
    links.new(emission.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], output.inputs["Surface"])
    subject.data.materials.append(mat)
    box("Display stem", (0, 0.16, 0.70), (0.22, 0.24, 1.30), dark)
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=1.15, depth=0.22, location=(0, 0.12, 0.15))
    bpy.context.object.name = "Studio plinth"
    bpy.context.object.data.materials.append(accent)
    box("Studio floor", (0, 0, -0.07), (200, 200, 0.1), floor, 0)
    for name, position, power, size, color in LIGHTS[r["action"]]:
        light = bpy.data.lights.new(name, "AREA")
        light.energy, light.shape, light.size, light.color = power, "DISK", size, color
        obj = bpy.data.objects.new(name, light)
        scene.collection.objects.link(obj)
        obj.location = position
        aim(obj, (0, 0, center))
    camera = bpy.data.objects.new("Studio camera", bpy.data.cameras.new("Studio camera"))
    scene.collection.objects.link(camera)
    # Portrait crops the lower body while preserving the crown and face. Wide
    # shows the full framed cutout, its stand and surrounding studio floor.
    camera.location = (0, -8, CAMERA_Z[r["args"]["framing"]])
    aim(camera, (0, 0, CAMERA_Z[r["args"]["framing"]]))
    camera.data.type, camera.data.ortho_scale = "ORTHO", SCALES[r["args"]["framing"]]
    scene.camera = camera
    scene["hive_composition"] = "framed-caller-studio"
    scene["hive_asset_sha256"] = r["asset_sha256"]
    scene["hive_action"] = r["action"]
    bpy.context.preferences.filepaths.save_version = 0
    bpy.context.preferences.filepaths.temporary_directory = str(Path(r["output"]) / ".engine-control" / "tmp")
    scene.render.filepath = "//preview.png"
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(r["output"]) / "scene.blend"), check_existing=False)
    bpy.ops.render.render(write_still=True)


def inspect(r):
    output = Path(r["output"])
    bpy.ops.wm.open_mainfile(filepath=str(output / "scene.blend"), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    failures = []
    def check(ok, text):
        if not ok:
            failures.append(text)
    check(scene.render.engine == "CYCLES" and scene.cycles.device == "CPU" and scene.cycles.samples == 12, "CPU Cycles render contract differs")
    check((scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage) == (720, 1280, 100), "Native dimensions differ")
    camera = scene.camera
    check(camera is not None and camera.name == "Studio camera" and camera.data.type == "ORTHO" and abs(camera.data.ortho_scale - SCALES[r["args"]["framing"]]) < 0.0001, "Saved camera framing differs")
    if camera:
        check((camera.location - Vector((0, -8, CAMERA_Z[r["args"]["framing"]]))).length < 0.0001, "Saved camera location differs")
        check((camera.rotation_euler.to_matrix() @ Vector((0, 0, -1)) - Vector((0, 1, 0))).length < 0.0001, "Saved camera aim differs")
    check(scene.cycles.seed == r["seed"], "Native seed differs")
    check(scene.get("hive_composition") == "framed-caller-studio" and scene.get("hive_asset_sha256") == r["asset_sha256"] and scene.get("hive_action") == r["action"], "Native composition identity differs")
    check(not bpy.data.libraries and not bpy.data.texts, "External libraries or embedded scripts found")
    actual_lights = {obj.name: obj for obj in scene.objects if obj.type == "LIGHT"}
    check(set(actual_lights) == {spec[0] for spec in LIGHTS[r["action"]]}, "Selected lighting setup differs")
    for name, position, power, size, color in LIGHTS[r["action"]]:
        obj = actual_lights.get(name)
        check(obj is not None and obj.data.type == "AREA" and abs(obj.data.energy - power) < 0.001 and abs(obj.data.size - size) < 0.001 and (obj.location - Vector(position)).length < 0.001 and all(abs(a-b) < 0.001 for a, b in zip(obj.data.color, color)), "Actual lighting properties differ: " + name)
    images = [image for image in bpy.data.images if image.type != "RENDER_RESULT"]
    check(len(images) == 1, "Unexpected image dependencies")
    image = bpy.data.images.get("Approved subject packed")
    packed_hash = hashlib.sha256(bytes(image.packed_file.data)).hexdigest() if image and image.packed_file else None
    check(packed_hash == r["asset_sha256"], "Packed image bytes differ or source remains external")
    check(image is not None and list(image.size) == r["source_dimensions"], "Packed image dimensions differ")
    subject = bpy.data.objects.get("Approved subject plane")
    check(subject is not None and subject.type == "MESH" and len(subject.material_slots) == 1, "Reusable subject plane missing")
    if subject and subject.type == "MESH":
        width = min(2.45, 3.65 * r["source_dimensions"][0] / r["source_dimensions"][1])
        height = min(3.65, 2.45 * r["source_dimensions"][1] / r["source_dimensions"][0])
        # Blender Object.dimensions are in the object's local axes; this plane's
        # local Y height rotates into studio Z, with its normal facing -Y.
        check((subject.location - Vector((0, -0.14, 2.65))).length < 0.0001 and abs(subject.dimensions.x - width) < 0.0001 and abs(subject.dimensions.y - height) < 0.0001 and (subject.rotation_euler.to_matrix() @ Vector((0, 0, 1)) - Vector((0, -1, 0))).length < 0.0001 and not subject.hide_render and len(subject.data.polygons) == 1 and bool(subject.data.uv_layers), "Subject plane geometry or UVs differ")
    if subject and subject.active_material and subject.active_material.use_nodes:
        nodes = subject.active_material.node_tree.nodes
        textures = [node for node in nodes if node.type == "TEX_IMAGE"]
        check(len(textures) == 1 and textures[0].image == image, "Subject material image dependency differs")
        links = {(link.from_node.type, link.from_socket.name, link.to_node.type, link.to_socket.name) for link in subject.active_material.node_tree.links}
        required = {("TEX_IMAGE", "Color", "EMISSION", "Color"), ("TEX_IMAGE", "Alpha", "MIX_SHADER", "Fac"), ("BSDF_TRANSPARENT", "BSDF", "MIX_SHADER", "Shader"), ("EMISSION", "Emission", "MIX_SHADER", "Shader"), ("MIX_SHADER", "Shader", "OUTPUT_MATERIAL", "Surface")}
        check(links == required, "Subject image shader is disconnected")
        mix = next((node for node in nodes if node.type == "MIX_SHADER"), None)
        check(mix is not None and mix.inputs[1].is_linked and mix.inputs[2].is_linked and mix.inputs[1].links[0].from_node.type == "BSDF_TRANSPARENT" and mix.inputs[2].links[0].from_node.type == "EMISSION", "Subject alpha shader order differs")
    else:
        check(False, "Subject material missing")
    accent = bpy.data.materials.get("Requested accent")
    color = list(accent.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value) if accent and accent.use_nodes else []
    check(len(color) == 4 and all(abs(a - b) < 0.0001 for a, b in zip(color, ACCENTS[r["args"]["accent"]])), "Actual accent material differs")
    for name in ("Accent left", "Accent right", "Accent top", "Accent bottom", "Studio plinth"):
        obj = bpy.data.objects.get(name)
        check(obj is not None and obj.active_material == accent and not obj.hide_render, "Accent geometry missing or material not assigned: " + name)
    check(scene.render.filepath == "//preview.png" and Path(bpy.path.abspath(scene.render.filepath)).resolve() == (output / "preview.png").resolve(), "Render target escapes action directory")
    facts = {"reopened_native": True, "blender_version": bpy.app.version_string, "dimensions": [scene.render.resolution_x, scene.render.resolution_y], "camera_scale": camera.data.ortho_scale if camera else None,
             "accent": r["args"]["accent"], "framing": r["args"]["framing"], "packed_asset_sha256": packed_hash, "image_dependencies": len(images),
             "native_seed": scene.cycles.seed, "lighting_action": r["action"], "lighting_objects": sorted(actual_lights), "cpu_only": scene.cycles.device == "CPU", "visual_review_pending": True,
             "subject_dimensions": list(subject.dimensions) if subject else None}
    result = {"ok": not failures, "discrepancy": "; ".join(failures), "facts": facts}
    (output / ".engine-control" / "native-observation.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 1:
        raise ValueError("Expected fixed engine request")
    request_path = Path(args[0]).resolve(strict=True)
    r = json.loads(request_path.read_text(encoding="utf-8"))
    output = Path(r["output"]).resolve(strict=True)
    if request_path.parent != output / ".engine-control" or r["mode"] not in {"execute", "observe"}:
        raise ValueError("Request is outside action control directory")
    if r["action"] not in LIGHTS or r["args"]["accent"] not in ACCENTS or r["args"]["framing"] not in SCALES:
        raise ValueError("Unadmitted fixed template arguments")
    if hashlib.sha256(Path(r["asset"]).read_bytes()).hexdigest() != r["asset_sha256"]:
        raise ValueError("Source hash changed before native execution")
    (build if r["mode"] == "execute" else inspect)(r)


if __name__ == "__main__":
    main()
