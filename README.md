# 3D Game Factory — Open-Source Agent Skill

> **Text prompt → 2D A-Pose Concept → Free 3D Mesh (Hugging Face) → Auto-Rig & Mocap Animations (Adobe Mixamo) → Single Normalized GLB (Blender) → Playable 3D Game (Three.js / Godot 4) — for $0.**

![3D Game Factory Pipeline Showcase](assets/showcase_pipeline.png)

An open-source **Agent Skill** + standalone CLI toolkit that lets **Claude Code**, **Antigravity / Gemini**, **Codex**, **Cursor**, and **T3 Code** autonomously build animated 3D characters, static 3D props, and ready-to-play 3D games without paid 3D subscriptions.

---

## Install as an Agent Skill

```bash
npx skills add AhmetUsluoglu/3d-game-factory
```

Or clone directly into your agent's skills directory:
```bash
git clone https://github.com/AhmetUsluoglu/3d-game-factory.git
cp -r 3d-game-factory/skills/3d-game-factory ~/.claude/skills/
```

Once installed, just ask your agent:
> *"Use the `3d-game-factory` skill to create a stylized sci-fi explorer character with Idle, Walk, Run, Jump animations and launch a playable 3D arena demo."*

---

## Pipeline Overview

```mermaid
flowchart LR
    A["1. 2D Concept<br/>A-Pose on #FFFFFF<br/>(Nano Banana / FLUX / GPT)"] --> B["2. Free Image → 3D<br/>Hugging Face Spaces<br/>(TRELLIS / Hunyuan3D / frogleo)"]
    B --> C["3. Auto-Rig + Mocap<br/>Adobe Mixamo via<br/>Playwright MCP"]
    C --> D["4. Package & QA<br/>Blender Headless CLI<br/>1.8m GLB + Draco + Renders"]
    D --> E["5. Playable 3D Game<br/>Three.js Starter / Godot 4<br/>WASD + Touch + Web Audio"]
```

## What's Inside

| Component | Path | What it does |
|---|---|---|
| **Agent Skill** | [`skills/3d-game-factory/SKILL.md`](skills/3d-game-factory/SKILL.md) | Step-by-step instructions for any AI coding agent (Characters, Props, QA, Game Launch). |
| **Free HF Image→3D** | [`scripts/img_to_3d_hf.py`](skills/3d-game-factory/scripts/img_to_3d_hf.py) | Converts 2D images to `.glb`/`.obj` + Mixamo `.zip` across free Hugging Face ZeroGPU Spaces with automatic fallback (`trellis-community/TRELLIS` → `tencent/Hunyuan3D-2.1` → `frogleo/Image-to-3D`). |
| **Mixamo Auto-Rig & Mocap** | [`scripts/mixamo_rig_and_anim.py`](skills/3d-game-factory/scripts/mixamo_rig_and_anim.py) | Uploads zipped mesh via HTML5 `DataTransfer`, places symmetrical markers, runs Auto-Rig, and downloads any animation list (`idle,walk,run,jump,attack,hit,death,roll`) with automatic `In Place` toggle. |
| **Blender GLB Packager** | [`scripts/blender_merge_glb.py`](skills/3d-game-factory/scripts/blender_merge_glb.py) | Merges all Mixamo FBX clips into ONE GLB with NLA tracks, fixes Mixamo's `0.01` cm scale to exact real-world height (`1.8m`), preserves PBR textures, supports `--draco` compression and `--prop` bottom-center normalization. |
| **Blender Visual QA** | [`scripts/blender_qa_render.py`](skills/3d-game-factory/scripts/blender_qa_render.py) | Inspects glTF JSON channels/joints and renders 4 Cycles studio PNGs (4 animation poses or 4 prop angles) for automated visual verification. |
| **Playable Three.js Starter** | [`templates/threejs-starter/index.html`](skills/3d-game-factory/templates/threejs-starter/index.html) | Zero-build single-file 3D game: 3rd-person orbit camera, `WASD` + `Shift` + `Space` + `E` attack, smooth `AnimationMixer` crossfades, Draco support, pillar collisions, mobile touch joystick, and procedural Web Audio SFX. |

---

## Requirements ($0 Stack)

- **Python 3.10+** & [`uv`](https://docs.astral.sh/uv/)
- **Blender 4.0+** (`blender` available in `PATH`)
- **Free Hugging Face Token (`HF_TOKEN`)** *(optional, recommended)*: Unlocks higher ZeroGPU quota and **textured PBR** `.glb` output on `trellis-community/TRELLIS` / `Hunyuan3D-2.1`. Works anonymously without a token via `frogleo/Image-to-3D` (untextured geometry).
- **Free Adobe Mixamo account + Playwright MCP Extension** *(for automated rigging)*: Sign into `mixamo.com` once in Chrome and set `PLAYWRIGHT_MCP_EXTENSION_TOKEN`.

---

## Manual CLI Quickstart

```bash
SKILL=skills/3d-game-factory

# 1. Convert an A-pose character image to 3D on free Hugging Face Spaces
export HF_TOKEN="hf_..." # optional (enables textured PBR models)
uv run --with gradio_client,trimesh python $SKILL/scripts/img_to_3d_hf.py \
  --image ./hero_2d.png --out ./work/mesh --name hero

# 2. Auto-rig & download Idle, Walk, Run, Jump animations from Mixamo
export PLAYWRIGHT_MCP_EXTENSION_TOKEN="..."
python3 $SKILL/scripts/mixamo_rig_and_anim.py \
  --input ./work/mesh/hero_mixamo.zip --out ./work/mixamo_fbx --anims idle,walk,run,jump

# 3. Merge into one normalized 1.8m Draco-compressed GLB in headless Blender
blender --background --python $SKILL/scripts/blender_merge_glb.py -- \
  --fbx-dir ./work/mixamo_fbx --out ./game/assets/hero_animated.glb --height 1.8 --draco

# 4. Run visual QA (renders 4 pose screenshots + prints skeleton/clip stats)
blender --background --python $SKILL/scripts/blender_qa_render.py -- \
  --glb ./game/assets/hero_animated.glb --out ./work/qa

# 5. Copy the Three.js starter and play!
cp $SKILL/templates/threejs-starter/index.html ./game/index.html
python3 -m http.server 8765 --bind 127.0.0.1 --directory ./game
```

Open `http://127.0.0.1:8765/` and play immediately!

---

## Static Props (Buildings, Trees, Lanterns, Weapons)

Props don't need rigging — skip Mixamo and run `--prop` mode:

```bash
uv run --with gradio_client,trimesh python $SKILL/scripts/img_to_3d_hf.py \
  --image ./lantern.png --out ./work/props --name lantern --skip-zip

blender --background --python $SKILL/scripts/blender_merge_glb.py -- \
  --prop ./work/props/lantern.glb --out ./game/assets/lantern.glb --height 0.9 --draco
```

## License

MIT — build, remix, and ship your own 3D games freely.
