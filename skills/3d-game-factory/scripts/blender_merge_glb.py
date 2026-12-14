#!/usr/bin/env python3
"""
blender_merge_glb.py — Headless Blender pipeline to package Mixamo FBX animations
or static 3D props into normalized, game-ready GLB files.

Character mode (merges multiple Mixamo FBX files into one GLB with NLA tracks):
  blender --background --python scripts/blender_merge_glb.py -- \
    --fbx-dir ./mixamo_fbx --out ./hero_animated.glb --height 1.8 --draco

Prop mode (normalizes a static prop GLB/OBJ with bottom-center pivot at Y=0):
  blender --background --python scripts/blender_merge_glb.py -- \
    --prop ./lantern_raw.glb --out ./lantern.glb --height 0.9 --draco
"""

import argparse
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    p = argparse.ArgumentParser(description="Package Mixamo FBX animations or static props into normalized GLB.")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fbx-dir", help="Directory containing Mixamo FBX files (e.g. idle.fbx, walk.fbx, run.fbx, jump.fbx).")
    mode.add_argument("--prop", help="Single static prop .glb or .obj to normalize.")
    p.add_argument("--out", required=True, help="Output .glb path.")
    p.add_argument("--height", type=float, default=1.80, help="Target real-world height in meters (default: 1.80).")
    p.add_argument("--draco", action="store_true", help="Enable Draco mesh compression for smaller web builds.")
    p.add_argument("--keep-materials", action="store_true", help="Preserve existing materials even if untextured.")
    p.add_argument("--base-color", default="0.76,0.78,0.84", help="Fallback clay RGB color if mesh has no image texture.")
    return p.parse_args(argv)


def has_image_texture(obj) -> bool:
    for slot in obj.material_slots:
        mat = slot.material
        if not mat or not mat.use_nodes or not mat.node_tree:
            continue
        for node in mat.node_tree.nodes:
            if node.type == "TEX_IMAGE" and node.image is not None:
                return True
    return False


def apply_fallback_material(meshes, rgb_str: str, keep_materials: bool):
    r, g, b = [float(x.strip()) for x in rgb_str.split(",")]
    fallback_mat = None
    for m in meshes:
        bpy.context.view_layer.objects.active = m
        m.select_set(True)
        bpy.ops.object.shade_smooth()
        m.select_set(False)
        if keep_materials or has_image_texture(m):
            continue
        if fallback_mat is None:
            fallback_mat = bpy.data.materials.new("StylizedClayMat")
            fallback_mat.use_nodes = True
            bsdf = fallback_mat.node_tree.nodes.get("Principled BSDF")
            if bsdf:
                bsdf.inputs["Base Color"].default_value = (r, g, b, 1.0)
                bsdf.inputs["Roughness"].default_value = 0.45
                if "Metallic" in bsdf.inputs:
                    bsdf.inputs["Metallic"].default_value = 0.08
        m.data.materials.clear()
        m.data.materials.append(fallback_mat)


def merge_character(fbx_dir: Path, out_glb: Path, target_height: float, draco: bool, keep_materials: bool, base_color: str):
    fbx_files = sorted(fbx_dir.glob("*.fbx"))
    if not fbx_files:
        raise RuntimeError(f"No .fbx files found in {fbx_dir}")

    # Prefer idle.fbx as the base mesh/rig if present
    fbx_files.sort(key=lambda p: (0 if p.stem.lower() == "idle" else 1, p.stem.lower()))

    bpy.ops.wm.read_factory_settings(use_empty=True)

    base_fbx = fbx_files[0]
    base_name = base_fbx.stem.replace("_", " ").title().replace(" ", "")
    print(f"[Base] Importing {base_fbx.name} as clip '{base_name}'")
    bpy.ops.import_scene.fbx(filepath=str(base_fbx), automatic_bone_orientation=False)

    armatures = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not armatures:
        raise RuntimeError(f"No armature found in {base_fbx}")
    base_arm = armatures[0]
    base_arm.name = "CharacterArmature"

    # Measure evaluated character height on frame 1 and scale armature uniformly to target_height
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    zs = []
    for m in meshes:
        ev = m.evaluated_get(deps)
        for v in ev.data.vertices:
            zs.append((ev.matrix_world @ v.co).z)
    raw_h = max(zs) - min(zs) if zs else 0.0
    if raw_h > 0:
        factor = target_height / raw_h
        base_arm.scale = (base_arm.scale.x * factor, base_arm.scale.y * factor, base_arm.scale.z * factor)
        bpy.context.view_layer.update()
        print(f"Normalized height: {raw_h:.4f}m -> {target_height:.2f}m (factor={factor:.3f})")

    apply_fallback_material(meshes, base_color, keep_materials)

    if not base_arm.animation_data:
        base_arm.animation_data_create()

    if base_arm.animation_data.action:
        act = base_arm.animation_data.action
        act.name = base_name
        act.use_fake_user = True
        track = base_arm.animation_data.nla_tracks.new()
        track.name = base_name
        strip = track.strips.new(base_name, int(act.frame_range[0]), act)
        strip.name = base_name
        base_arm.animation_data.action = None
        print(f"  + Added clip '{base_name}' frames={act.frame_range[:]}")

    for fbx_path in fbx_files[1:]:
        clip_name = fbx_path.stem.replace("_", " ").title().replace(" ", "")
        before_objs = set(bpy.data.objects)
        before_acts = set(bpy.data.actions)

        bpy.ops.import_scene.fbx(filepath=str(fbx_path), automatic_bone_orientation=False)

        new_objs = [o for o in bpy.data.objects if o not in before_objs]
        new_acts = [a for a in bpy.data.actions if a not in before_acts]

        chosen_act = None
        for o in new_objs:
            if o.type == "ARMATURE" and o.animation_data and o.animation_data.action:
                chosen_act = o.animation_data.action
                break
        if not chosen_act and new_acts:
            chosen_act = new_acts[0]

        if chosen_act:
            chosen_act.name = clip_name
            chosen_act.use_fake_user = True
            track = base_arm.animation_data.nla_tracks.new()
            track.name = clip_name
            strip = track.strips.new(clip_name, int(chosen_act.frame_range[0]), chosen_act)
            strip.name = clip_name
            print(f"  + Added clip '{clip_name}' frames={chosen_act.frame_range[:]}")
        else:
            print(f"  ! Warning: no animation found in {fbx_path.name}")

        for o in new_objs:
            bpy.data.objects.remove(o, do_unlink=True)

    bpy.ops.outliner.orphans_purge(do_recursive=True)
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_animations=True,
        export_nla_strips=True,
        export_nla_strips_merged_animation_name="",
        export_animation_mode="NLA_TRACKS",
        export_skins=True,
        export_yup=True,
        export_draco_mesh_compression_enable=draco,
    )
    print(f"SUCCESS_GLB:{out_glb} size_kb={out_glb.stat().st_size / 1024:.1f}")


def normalize_prop(prop_path: Path, out_glb: Path, target_height: float, draco: bool, keep_materials: bool, base_color: str):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ext = prop_path.suffix.lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(prop_path))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(prop_path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(prop_path))
    else:
        raise RuntimeError(f"Unsupported prop format: {ext}")

    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("No meshes found in prop file")

    deps = bpy.context.evaluated_depsgraph_get()
    xs, ys, zs = [], [], []
    for m in meshes:
        ev = m.evaluated_get(deps)
        for v in ev.data.vertices:
            wc = ev.matrix_world @ v.co
            xs.append(wc.x); ys.append(wc.y); zs.append(wc.z)

    min_v = Vector((min(xs), min(ys), min(zs)))
    max_v = Vector((max(xs), max(ys), max(zs)))
    raw_h = max_v.z - min_v.z
    cx = (min_v.x + max_v.x) * 0.5
    cy = (min_v.y + max_v.y) * 0.5
    scale = (target_height / raw_h) if raw_h > 0 else 1.0

    # Pivot at bottom-center (Z=0 in Blender -> Y=0 in glTF)
    for m in meshes:
        m.location.x = (m.location.x - cx) * scale
        m.location.y = (m.location.y - cy) * scale
        m.location.z = (m.location.z - min_v.z) * scale
        m.scale = (m.scale.x * scale, m.scale.y * scale, m.scale.z * scale)

    apply_fallback_material(meshes, base_color, keep_materials)

    out_glb.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_yup=True,
        export_draco_mesh_compression_enable=draco,
    )
    print(f"SUCCESS_PROP_GLB:{out_glb} size_kb={out_glb.stat().st_size / 1024:.1f}")


def main():
    args = parse_args()
    out_glb = Path(args.out).expanduser().resolve()
    if args.fbx_dir:
        merge_character(Path(args.fbx_dir).expanduser().resolve(), out_glb, args.height, args.draco, args.keep_materials, args.base_color)
    else:
        normalize_prop(Path(args.prop).expanduser().resolve(), out_glb, args.height, args.draco, args.keep_materials, args.base_color)


if __name__ == "__main__":
    main()
