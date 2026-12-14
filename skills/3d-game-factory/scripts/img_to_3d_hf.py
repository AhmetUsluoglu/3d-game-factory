#!/usr/bin/env python3
"""
img_to_3d_hf.py — Free Image-to-3D converter using Hugging Face Spaces.

Supports automatic fallback across active free ZeroGPU Spaces:
  1. trellis-community/TRELLIS (textured PBR .glb — works best with free HF_TOKEN)
  2. tencent/Hunyuan3D-2.1     (textured PBR .glb — requires HF PRO or high ZeroGPU quota)
  3. frogleo/Image-to-3D       (fast untextured .glb + .obj — works even anonymously)

Usage:
  uv run --with gradio_client,trimesh python scripts/img_to_3d_hf.py \
    --image ./hero.png --out ./out --name hero
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

from gradio_client import Client, handle_file


def extract_local_path(obj):
    if isinstance(obj, str) and Path(obj).exists():
        return obj
    if isinstance(obj, dict):
        for k in ("value", "path", "video", "name"):
            v = obj.get(k)
            if isinstance(v, str) and Path(v).exists():
                return v
            if isinstance(v, dict):
                nested = extract_local_path(v)
                if nested:
                    return nested
    return None


def try_trellis(img_path: Path, out_dir: Path, name: str, hf_token: str | None):
    print("[1/3] Trying trellis-community/TRELLIS (textured PBR GLB)...", flush=True)
    client = Client("trellis-community/TRELLIS", token=hf_token)
    try:
        client.predict(api_name="/start_session")
    except Exception:
        pass
    prep = client.predict(image=handle_file(str(img_path)), api_name="/preprocess_image")
    prep_path = extract_local_path(prep) or str(img_path)
    res = client.predict(
        image=handle_file(prep_path),
        multiimages=[],
        seed=42,
        ss_guidance_strength=7.5,
        ss_sampling_steps=12,
        slat_guidance_strength=3.0,
        slat_sampling_steps=12,
        multiimage_algo="stochastic",
        mesh_simplify=0.95,
        texture_size=1024,
        api_name="/generate_and_extract_glb",
    )
    saved = {}
    if isinstance(res, (list, tuple)):
        vid = extract_local_path(res[0]) if len(res) > 0 else None
        if vid:
            dst_v = out_dir / f"{name}_turntable.mp4"
            shutil.copy2(vid, dst_v)
            saved["video"] = dst_v
        for item in reversed(res[1:]):
            p = extract_local_path(item)
            if p and p.endswith(".glb"):
                dst_g = out_dir / f"{name}.glb"
                shutil.copy2(p, dst_g)
                saved["glb"] = dst_g
                saved["textured"] = True
                return "trellis-community/TRELLIS", saved
    raise RuntimeError(f"TRELLIS did not return a .glb file: {res}")


def try_hunyuan21(img_path: Path, out_dir: Path, name: str, hf_token: str | None):
    print("[2/3] Trying tencent/Hunyuan3D-2.1 (textured PBR GLB)...", flush=True)
    client = Client("tencent/Hunyuan3D-2.1", token=hf_token)
    res = client.predict(
        image=handle_file(str(img_path)),
        mv_image_front=None,
        mv_image_back=None,
        mv_image_left=None,
        mv_image_right=None,
        steps=30,
        guidance_scale=5.0,
        seed=1234,
        octree_resolution=256,
        check_box_rembg=True,
        num_chunks=8000,
        randomize_seed=False,
        api_name="/generation_all",
    )
    saved = {}
    if isinstance(res, (list, tuple)):
        for idx, item in enumerate(res[:2]):
            p = extract_local_path(item)
            if p:
                ext = Path(p).suffix or ".glb"
                dst = out_dir / (f"{name}{ext}" if idx == 1 else f"{name}_white{ext}")
                shutil.copy2(p, dst)
                if idx == 1:
                    saved["glb"] = dst
                    saved["textured"] = True
                else:
                    saved.setdefault("glb", dst)
        if "glb" in saved:
            return "tencent/Hunyuan3D-2.1", saved
    raise RuntimeError(f"Hunyuan3D-2.1 returned no mesh: {res}")


def try_frogleo(img_path: Path, out_dir: Path, name: str, hf_token: str | None, faces: int):
    print("[3/3] Trying frogleo/Image-to-3D (fast free mesh GLB + OBJ)...", flush=True)
    client = Client("frogleo/Image-to-3D", token=hf_token)
    res = client.predict(
        image=handle_file(str(img_path)),
        steps=5,
        guidance_scale=5.5,
        seed=1234,
        octree_resolution=256,
        num_chunks=8000,
        target_face_num=faces,
        randomize_seed=False,
        api_name="/gen_shape",
    )
    saved = {"textured": False}
    if isinstance(res, (list, tuple)):
        for item in res:
            p = extract_local_path(item)
            if p and p.endswith(".obj"):
                dst_o = out_dir / f"{name}.obj"
                shutil.copy2(p, dst_o)
                saved["obj"] = dst_o
            elif p and p.endswith(".glb"):
                dst_g = out_dir / f"{name}.glb"
                shutil.copy2(p, dst_g)
                saved["glb"] = dst_g
            elif isinstance(item, str) and item.startswith("/static/") and item.endswith(".glb"):
                url = f"https://frogleo-image-to-3d.hf.space{item}"
                dst_g = out_dir / f"{name}.glb"
                urllib.request.urlretrieve(url, dst_g)
                saved["glb"] = dst_g
            elif isinstance(item, str) and item.startswith("/static/") and item.endswith(".obj") and "obj" not in saved:
                url = f"https://frogleo-image-to-3d.hf.space{item}"
                dst_o = out_dir / f"{name}.obj"
                urllib.request.urlretrieve(url, dst_o)
                saved["obj"] = dst_o
    if "glb" in saved or "obj" in saved:
        return "frogleo/Image-to-3D", saved
    raise RuntimeError(f"frogleo/Image-to-3D returned no mesh: {res}")


def export_mixamo_zip(saved: dict, out_dir: Path, name: str):
    """Ensure an OBJ + compact .zip exist for Mixamo upload."""
    import trimesh

    obj_path = saved.get("obj")
    glb_path = saved.get("glb")
    if not obj_path and glb_path:
        scene = trimesh.load(str(glb_path))
        obj_path = out_dir / f"{name}.obj"
        scene.export(str(obj_path))
        saved["obj"] = obj_path

    if obj_path and Path(obj_path).exists():
        zip_path = out_dir / f"{name}_mixamo.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(obj_path, Path(obj_path).name)
        saved["mixamo_zip"] = zip_path


def inspect_mesh(mesh_path: Path):
    import trimesh

    obj = trimesh.load(str(mesh_path))
    if isinstance(obj, trimesh.Scene):
        meshes = list(obj.geometry.values())
        verts = sum(len(m.vertices) for m in meshes)
        faces = sum(len(m.faces) for m in meshes)
        bounds = obj.bounds.tolist()
    else:
        verts = len(obj.vertices)
        faces = len(obj.faces)
        bounds = obj.bounds.tolist()
    print(f"MESH_STATS vertices={verts:,} faces={faces:,} size_kb={mesh_path.stat().st_size / 1024:.1f} bounds={bounds}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Convert a 2D character/prop image to a 3D GLB/OBJ on free Hugging Face Spaces.")
    parser.add_argument("--image", required=True, help="Path to input 2D image (pure white background A-pose for characters).")
    parser.add_argument("--out", required=True, help="Output directory for generated 3D assets.")
    parser.add_argument("--name", default="character", help="Base output filename (default: character).")
    parser.add_argument("--provider", choices=["auto", "trellis", "hunyuan21", "frogleo"], default="auto", help="Specific HF Space or auto fallback.")
    parser.add_argument("--faces", type=int, default=40000, help="Target face count for frogleo fallback (default: 40000).")
    parser.add_argument("--skip-zip", action="store_true", help="Skip creating Mixamo upload .zip (useful for static props).")
    args = parser.parse_args()

    img_path = Path(args.image).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    if not img_path.exists():
        print(f"ERROR: Input image not found: {img_path}", file=sys.stderr)
        sys.exit(1)
    out_dir.mkdir(parents=True, exist_ok=True)

    hf_token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN") or None
    if hf_token:
        print("Using HF_TOKEN from environment (unlocks higher ZeroGPU quota & textured PBR models).", flush=True)
    else:
        print("No HF_TOKEN set — running anonymously (set HF_TOKEN for textured TRELLIS/Hunyuan3D output).", flush=True)

    providers = {
        "trellis": lambda: try_trellis(img_path, out_dir, args.name, hf_token),
        "hunyuan21": lambda: try_hunyuan21(img_path, out_dir, args.name, hf_token),
        "frogleo": lambda: try_frogleo(img_path, out_dir, args.name, hf_token, args.faces),
    }
    order = ["trellis", "hunyuan21", "frogleo"] if args.provider == "auto" else [args.provider]

    errors = []
    for key in order:
        try:
            space, saved = providers[key]()
            if not args.skip_zip:
                export_mixamo_zip(saved, out_dir, args.name)
            mesh_to_check = saved.get("glb") or saved.get("obj")
            if mesh_to_check:
                inspect_mesh(Path(mesh_to_check))
            print(f"SUCCESS space={space} textured={saved.get('textured', False)}", flush=True)
            for k, v in saved.items():
                if k != "textured":
                    print(f"  {k}: {v}", flush=True)
            sys.exit(0)
        except Exception as e:
            print(f"Provider '{key}' failed: {e}", flush=True)
            errors.append((key, str(e)))

    print("ALL PROVIDERS FAILED:", errors, file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
