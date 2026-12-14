---
name: 3d-game-factory
description: >-
  End-to-end $0 open-source pipeline to create playable 3D games from text prompts:
  generate A-pose characters or props, convert 2D images to 3D GLB/OBJ on free Hugging Face Spaces,
  auto-rig & download mocap animations via Adobe Mixamo, merge & normalize into a single game-ready GLB in Blender,
  visually QA every animation, and ship a playable Three.js (or Godot 4) 3D game.
  Use when asked to create a 3D game, generate an animated 3D character, build 3D props, or automate a 3D asset pipeline.
---

# 3D Game Factory (Zero-Cost End-to-End 3D Game Skill)

Build complete, playable 3D games from scratch with **$0 in paid 3D subscriptions**.
Works with **Claude Code**, **Antigravity / Gemini**, **Codex**, **Cursor**, and **T3 Code**.

## Prerequisites
- **Python 3.10+** + [`uv`](https://docs.astral.sh/uv/) (installs `gradio_client` and `trimesh` on the fly)
- **Blender 4.0+** (`blender` in `PATH`) for headless GLB merging, scaling, Draco compression, and QA renders
- **Optional (Recommended for textured PBR 3D):** Free `HF_TOKEN` env var from `huggingface.co/settings/tokens`
- **Optional (For Mixamo Auto-Rig + Mocap):** Free Adobe Mixamo session in Chrome + `@playwright/mcp --extension --background` with `PLAYWRIGHT_MCP_EXTENSION_TOKEN`

## Directory Layout (Bundled With This Skill)
- `scripts/img_to_3d_hf.py` — Free Hugging Face Image→3D (`TRELLIS`, `Hunyuan3D-2.1`, `frogleo/Image-to-3D` auto-fallback)
- `scripts/mixamo_rig_and_anim.py` — Automated Mixamo upload, symmetry marker placement, Auto-Rig, and multi-animation FBX download
- `scripts/blender_merge_glb.py` — Merges Mixamo FBXs into one normalized `1.8m` GLB (or normalizes static props with bottom-center pivot)
- `scripts/blender_qa_render.py` — Verifies GLB animations/joints and renders 4 visual QA screenshots
- `templates/threejs-starter/index.html` — Zero-build playable 3D Three.js game template (3rd-person camera, WASD + Shift + Space + Attack + Mobile touch + Web Audio SFX)

---

## Workflow A: Create a Playable Animated Character (Humanoid)

### Step 1 — Generate an Image-to-3D-Ready Character Image
Use your available image generation tool (e.g., Nano Banana / Gemini Image / GPT Image / FLUX) with these **strict technical constraints**:
- **Pose:** Clean symmetrical **A-pose** facing directly forward (arms angled ~35° away from torso, legs slightly apart, open fingers) — essential for clean Mixamo auto-rigging.
- **Framing:** Full body head-to-toe centered with generous white margin on all 4 sides, **zero cropping**.
- **Background & Lighting:** Pure flat `#FFFFFF` background, zero floor, zero cast shadows, soft even studio lighting, square 1:1 aspect ratio.
- Save to `<work_dir>/hero_2d.png`.

### Step 2 — Convert 2D Image to 3D Mesh (Free on Hugging Face)
```bash
uv run --with gradio_client,trimesh python <skill_dir>/scripts/img_to_3d_hf.py \
  --image <work_dir>/hero_2d.png \
  --out <work_dir>/mesh \
  --name hero
```
- With `HF_TOKEN` set, tries **textured PBR** Spaces (`trellis-community/TRELLIS`, `tencent/Hunyuan3D-2.1`) first.
- Without `HF_TOKEN`, automatically falls back to `frogleo/Image-to-3D` and exports `hero.glb`, `hero.obj`, and a compact `hero_mixamo.zip`.

### Step 3 — Auto-Rig & Download Mocap Animations on Mixamo
```bash
python3 <skill_dir>/scripts/mixamo_rig_and_anim.py \
  --input <work_dir>/mesh/hero_mixamo.zip \
  --out <work_dir>/mixamo_fbx \
  --anims idle,walk,run,jump
```
- Supported built-in presets: `idle`, `walk` (In Place), `run` (In Place), `jump`, `attack`, `hit`, `death`, `roll` — or pass any custom Mixamo animation search term.
- **Important gotcha (already handled by script):** Chrome's Playwright extension blocks `DOM.setFileInputFiles`, so the script uploads via HTML5 `DataTransfer` inside the page and uses Mixamo query URLs to avoid stale search clicks.
- **Fallback if user has no Mixamo session:** Skip Step 3 and either let the user upload `hero_mixamo.zip` to `mixamo.com` manually (2 min) or build a simple procedural rig in Blender.

### Step 4 — Merge All Animations Into ONE Normalized Game-Ready GLB
Mixamo exports characters in centimeter scale (`0.01`), which makes raw meshes appear 2 cm tall if not normalized! Always run `blender_merge_glb.py`:
```bash
blender --background --python <skill_dir>/scripts/blender_merge_glb.py -- \
  --fbx-dir <work_dir>/mixamo_fbx \
  --out <work_dir>/hero_animated.glb \
  --height 1.80 \
  --draco
```
- Preserves PBR image textures automatically if present; applies a clean stylized clay material if untextured.
- Use `--draco` for ~70% smaller web downloads (enable `DRACOLoader` in Three.js) or omit `--draco` for maximum zero-config compatibility.

### Step 5 — Visual QA Verification (Never Skip!)
```bash
blender --background --python <skill_dir>/scripts/blender_qa_render.py -- \
  --glb <work_dir>/hero_animated.glb \
  --out <work_dir>/qa
```
Inspect the 4 rendered `qa_pose_*.png` images to verify:
1. Character height is ~`1.8m` (not microscopic or giant).
2. All expected clips (`Idle`, `Walk`, `Run`, `Jump`, …) exist and deform cleanly without limb explosions.

---

## Workflow B: Create Static 3D Props & Environment Assets
For buildings, crates, trees, lanterns, rocks, weapons, or vehicles (no Mixamo needed):
1. Generate a 3/4-view image on a pure `#FFFFFF` background.
2. Run `img_to_3d_hf.py --image prop.png --out ./props --name lantern --skip-zip`.
3. Normalize scale & set bottom-center pivot (`Y = 0`) in Blender:
```bash
blender --background --python <skill_dir>/scripts/blender_merge_glb.py -- \
  --prop ./props/lantern.glb \
  --out ./game/assets/lantern.glb \
  --height 0.9
```
4. Verify with `blender_qa_render.py` (automatically renders a 4-angle studio turnaround for static props).

---

## Workflow C: Launch a Playable 3D Game Immediately
1. Copy `<skill_dir>/templates/threejs-starter/index.html` into `<game_dir>/index.html`.
2. Copy `<work_dir>/hero_animated.glb` (without `--draco`, or configure `DRACOLoader` if `--draco` was used) into `<game_dir>/assets/hero_animated.glb`.
3. Edit `GAME_CONFIG` at the top of `index.html` to customize character path, props, arena theme, movement speed, and objectives.
4. Serve locally and test:
```bash
python3 -m http.server 8765 --bind 127.0.0.1 --directory <game_dir>
```
Open `http://127.0.0.1:8765/` — play with `W/A/S/D`, `Shift` (sprint), `Space` (jump), `E` / click (attack), mouse drag (orbit camera), or on-screen touch controls on mobile.

### Scaling Up to a Full Game
- **Physics & Collisions:** Add `Rapier3D` (`@dimforge/rapier3d-compat`) for real character controllers, slopes, and rigid bodies.
- **Enemies & NPCs:** Run Workflow A again with `--anims idle,walk,run,attack,hit,death` and drive them with a simple finite state machine (`patrol -> chase -> attack -> stagger`).
- **Godot 4 Export:** Drop `hero_animated.glb` and prop `.glb` files straight into a Godot 4 project — all NLA tracks import automatically into Godot's `AnimationPlayer`!
