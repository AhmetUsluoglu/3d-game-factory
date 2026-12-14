#!/usr/bin/env python3
"""
blender_qa_render.py — Headless Blender QA verifier for 3D game GLBs.

Inspects raw glTF metadata (animations, joints, file size) and renders:
  - Animated characters: 4-pose action strip (Idle, Walk, Run, Jump or first 4 clips)
  - Static props: 4-angle studio turnaround (Front, 3/4, Side, Back)

Usage:
  blender --background --python scripts/blender_qa_render.py -- \
    --glb ./hero_animated.glb --out ./qa
"""

import argparse
import json
import math
import struct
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
    p = argparse.ArgumentParser(description="Verify a GLB and render 4 QA preview PNGs.")
    p.add_argument("--glb", required=True, help="Path to .glb file.")
    p.add_argument("--out", required=True, help="Directory to write QA PNGs.")
    p.add_argument("--res", type=int, default=480, help="Square render resolution (default: 480).")
    p.add_argument("--samples", type=int, default=20, help="Cycles samples (default: 20).")
    return p.parse_args(argv)


def inspect_glb_header(glb_path: Path):
    raw = glb_path.read_bytes()
    json_len = struct.unpack_from("<I", raw, 12)[0]
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    anims = [(a.get("name"), len(a.get("channels", []))) for a in gltf.get("animations", [])]
    skins = [len(s.get("joints", [])) for s in gltf.get("skins", [])]
    meshes = len(gltf.get("meshes", []))
    print(f"GLB_QA size_kb={glb_path.stat().st_size / 1024:.1f} meshes={meshes} skins_joints={skins} animations={anims}")
    return anims


def setup_studio(center: Vector, max_dim: float, res: int, samples: int):
    cam_data = bpy.data.cameras.new("QACam")
    cam_data.lens = 55
    cam = bpy.data.objects.new("QACam", cam_data)
    bpy.context.collection.objects.link(cam)
    bpy.context.scene.camera = cam

    def add_light(name, offset, energy, color):
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = energy * (max_dim / 1.8) ** 2
        ld.color = color
        ld.size = max_dim * 1.4
        lo = bpy.data.objects.new(name, ld)
        bpy.context.collection.objects.link(lo)
        lo.location = center + Vector(offset) * max_dim
        lo.rotation_euler = (center - lo.location).to_track_quat("-Z", "Y").to_euler()

    add_light("Key", (1.4, -1.6, 1.4), 200, (1.0, 0.96, 0.92))
    add_light("Fill", (-1.6, -1.0, 0.5), 90, (0.72, 0.86, 1.0))
    add_light("Rim", (-0.6, 1.6, 1.2), 160, (0.45, 0.86, 1.0))

    world = bpy.data.worlds.new("QAWorld")
    bpy.context.scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.06, 0.07, 0.10, 1.0)
        bg.inputs["Strength"].default_value = 0.55

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.image_settings.file_format = "PNG"
    return cam, scene


def main():
    args = parse_args()
    glb_path = Path(args.glb).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    anims = inspect_glb_header(glb_path)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb_path))

    armatures = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("No meshes imported from GLB")

    if armatures and anims:
        arm = armatures[0]
        if not arm.animation_data:
            arm.animation_data_create()
        for tr in arm.animation_data.nla_tracks:
            tr.mute = True

        # Measure evaluated height on first action
        first_act = bpy.data.actions.get(anims[0][0]) or bpy.data.actions[0]
        arm.animation_data.action = first_act
        bpy.context.scene.frame_set(1)
        bpy.context.view_layer.update()

        deps = bpy.context.evaluated_depsgraph_get()
        xs, ys, zs = [], [], []
        for m in meshes:
            ev = m.evaluated_get(deps)
            for v in ev.data.vertices:
                wc = ev.matrix_world @ v.co
                xs.append(wc.x); ys.append(wc.y); zs.append(wc.z)
        center = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2))
        max_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
        print(f"EVAL_BOUNDS height={max(zs)-min(zs):.2f}m center={tuple(round(c,2) for c in center)}")

        cam, scene = setup_studio(center, max_dim, args.res, args.samples)
        dist = max_dim * 2.05
        angle = math.radians(32)
        cam.location = (center.x + math.sin(angle) * dist, center.y - math.cos(angle) * dist, center.z + max_dim * 0.08)
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()

        # Render up to 4 clips at midpoint frame
        for clip_name, _ in anims[:4]:
            act = bpy.data.actions.get(clip_name)
            if not act:
                continue
            arm.animation_data.action = act
            f0, f1 = act.frame_range
            mid_f = int(f0 + (f1 - f0) * 0.35)
            scene.frame_set(mid_f)
            bpy.context.view_layer.update()
            out_png = out_dir / f"qa_pose_{clip_name.lower()}.png"
            scene.render.filepath = str(out_png)
            bpy.ops.render.render(write_still=True)
            print(f"SAVED:{out_png}")
    else:
        # Static prop 4-angle turnaround
        deps = bpy.context.evaluated_depsgraph_get()
        xs, ys, zs = [], [], []
        for m in meshes:
            ev = m.evaluated_get(deps)
            for v in ev.data.vertices:
                wc = ev.matrix_world @ v.co
                xs.append(wc.x); ys.append(wc.y); zs.append(wc.z)
        center = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2))
        max_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
        cam, scene = setup_studio(center, max_dim, args.res, args.samples)
        dist = max_dim * 2.1

        for label, deg in [("front", 0), ("three_quarter", 40), ("side", 90), ("back", 180)]:
            rad = math.radians(deg)
            cam.location = (center.x + math.sin(rad) * dist, center.y - math.cos(rad) * dist, center.z + max_dim * 0.1)
            cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
            out_png = out_dir / f"qa_angle_{label}.png"
            scene.render.filepath = str(out_png)
            bpy.ops.render.render(write_still=True)
            print(f"SAVED:{out_png}")


if __name__ == "__main__":
    main()
