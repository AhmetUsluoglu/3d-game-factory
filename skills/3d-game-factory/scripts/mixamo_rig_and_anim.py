#!/usr/bin/env python3
"""
mixamo_rig_and_anim.py — Automated Adobe Mixamo Auto-Rig + Mocap FBX Downloader.

Connects silently to the user's logged-in Chrome via Playwright MCP Extension
(`@playwright/mcp --extension --background`, requiring PLAYWRIGHT_MCP_EXTENSION_TOKEN),
uploads a zipped .obj/.fbx character via HTML5 DataTransfer (avoiding extension
DOM.setFileInputFiles restrictions), places symmetrical anatomical markers, runs
Auto-Rig, and downloads a customizable set of Mixamo animations as FBX files.

Usage:
  PLAYWRIGHT_MCP_EXTENSION_TOKEN=... python3 scripts/mixamo_rig_and_anim.py \
    --input ./out/hero_mixamo.zip \
    --out ./out/mixamo_fbx \
    --anims idle,walk,run,jump
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

ANIM_PRESETS = {
    "idle": ("Idle", ["Idle", "Breathing Idle", "Happy Idle"], False),
    "walk": ("Walking", ["Walking", "Standard Walk", "Walk"], True),
    "run": ("Running", ["Running", "Fast Run", "Run"], True),
    "jump": ("Jump", ["Jump", "Jumping"], False),
    "attack": ("Sword And Shield Slash", ["Sword And Shield Slash", "Punching", "Melee Attack"], False),
    "hit": ("Hit Reaction", ["Hit Reaction", "Big Hit To Head"], False),
    "death": ("Falling Back Death", ["Falling Back Death", "Dying", "Death"], False),
    "roll": ("Stand To Roll", ["Stand To Roll", "Sprinting Forward Roll"], True),
}


class PlaywrightMCPClient:
    def __init__(self, token: str, mcp_cmd: list[str] | None = None):
        cmd = mcp_cmd or ["npx", "-y", "@playwright/mcp@latest", "--extension", "--background"]
        env = os.environ.copy()
        env["PLAYWRIGHT_MCP_EXTENSION_TOKEN"] = token
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
            bufsize=1,
        )
        self._id = 0
        self._lock = threading.Lock()
        self._pending: dict[int, tuple[threading.Event, list]] = {}
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

        self.rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "3d-game-factory-mixamo", "version": "1.0.0"},
            },
        )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, payload: dict):
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def _read_loop(self):
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            mid = msg.get("id")
            if mid is not None and mid in self._pending:
                ev, box = self._pending.pop(mid)
                box.append(msg)
                ev.set()

    def rpc(self, method: str, params: dict, timeout: float = 120.0) -> dict:
        with self._lock:
            self._id += 1
            mid = self._id
        ev = threading.Event()
        box: list = []
        self._pending[mid] = (ev, box)
        self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        if not ev.wait(timeout):
            self._pending.pop(mid, None)
            raise TimeoutError(f"MCP RPC timed out: {method}")
        return box[0]

    def call(self, name: str, arguments: dict | None = None, timeout: float = 120.0) -> str:
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        content = res.get("result", {}).get("content", [])
        return "\n".join(c.get("text", "") for c in content)

    def run_js(self, async_fn_code: str, timeout: float = 120.0) -> str:
        return self.call("browser_run_code_unsafe", {"code": async_fn_code}, timeout=timeout)

    def close(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()


def ensure_zip(input_path: Path, tmp_dir: Path) -> Path:
    if input_path.suffix.lower() == ".zip":
        return input_path
    zip_path = tmp_dir / f"{input_path.stem}_upload.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(input_path, input_path.name)
    return zip_path


def wait_for_fbx(downloads_dir: Path, before: dict[str, float], timeout_s: int = 60) -> Path:
    for _ in range(timeout_s // 2):
        time.sleep(2)
        for p in downloads_dir.glob("*.fbx"):
            if p.name not in before or p.stat().st_mtime > before[p.name]:
                if not (downloads_dir / (p.name + ".crdownload")).exists() and p.stat().st_size > 10000:
                    return p
    raise TimeoutError(f"Timed out waiting for downloaded .fbx in {downloads_dir}")


def main():
    parser = argparse.ArgumentParser(description="Auto-rig a 3D character on Adobe Mixamo and download FBX animations.")
    parser.add_argument("--input", required=True, help="Path to character .obj, .fbx, or .zip file (A-pose/T-pose facing forward).")
    parser.add_argument("--out", required=True, help="Output directory for downloaded .fbx animation files.")
    parser.add_argument("--anims", default="idle,walk,run,jump", help="Comma-separated animation presets or queries (default: idle,walk,run,jump).")
    parser.add_argument("--downloads-dir", default=str(Path.home() / "Downloads"), help="Browser downloads folder (default: ~/Downloads).")
    parser.add_argument("--skip-rig", action="store_true", help="Skip uploading/rigging if character is already loaded in Mixamo.")
    args = parser.parse_args()

    token = os.environ.get("PLAYWRIGHT_MCP_EXTENSION_TOKEN")
    if not token:
        print("ERROR: Set PLAYWRIGHT_MCP_EXTENSION_TOKEN env var from your Chrome Playwright Extension.", file=sys.stderr)
        sys.exit(1)

    in_path = Path(args.input).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    downloads_dir = Path(args.downloads_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if not args.skip_rig and not in_path.exists():
        print(f"ERROR: Input file not found: {in_path}", file=sys.stderr)
        sys.exit(1)

    pw = PlaywrightMCPClient(token=token)
    try:
        print("1) Opening Mixamo in Chrome background tab...", flush=True)
        pw.call("browser_navigate", {"url": "https://www.mixamo.com/"})
        time.sleep(3)
        snap = pw.call("browser_snapshot")
        if 'button "Log In"' in snap and 'button "Upload Character"' not in snap:
            print("ERROR: Mixamo is not signed in on Chrome. Sign into mixamo.com in Chrome once and re-run.", file=sys.stderr)
            sys.exit(2)

        if not args.skip_rig:
            zip_path = ensure_zip(in_path, out_dir)
            b64 = base64.b64encode(zip_path.read_bytes()).decode("ascii")
            print(f"2) Uploading {zip_path.name} ({len(b64) // 1024} KB b64) to Mixamo...", flush=True)

            upload_code = f"""async (page) => {{
              await page.getByRole('button', {{ name: /Upload Character/i }}).click();
              await page.waitForTimeout(1500);
              const b64 = {json.dumps(b64)};
              const result = await page.evaluate((data) => {{
                const bin = atob(data);
                const bytes = new Uint8Array(bin.length);
                for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                const file = new File([bytes], {json.dumps(zip_path.name)}, {{ type: 'application/zip' }});
                const dt = new DataTransfer();
                dt.items.add(file);
                const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
                if (!inputs.length) return 'no-file-input';
                const inp = inputs[inputs.length - 1];
                inp.files = dt.files;
                inp.dispatchEvent(new Event('change', {{ bubbles: true }}));
                return 'uploaded';
              }}, b64);
              return result;
            }}"""
            print("   Upload:", pw.run_js(upload_code)[:300], flush=True)

            # Wait for Orient screen
            for _ in range(30):
                time.sleep(3)
                s = pw.call("browser_snapshot")
                if 'heading "Orient"' in s or 'button "Next"' in s:
                    break

            print("3) Advancing past Orient and placing anatomical symmetry markers...", flush=True)
            rig_code = r"""async (page) => {
              await page.getByRole('button', { name: 'Next' }).click();
              await page.waitForTimeout(2500);
              const canvas = page.locator('.modal-dialog canvas, [role="dialog"] canvas').first();
              const c = await canvas.boundingBox();
              if (!c) throw new Error('Auto-rigger canvas not found');
              const cx = c.x + c.width * 0.5;
              async function drag(id, rx, ry) {
                const el = page.locator('#' + id);
                const b = await el.boundingBox();
                if (!b) throw new Error('Missing marker #' + id);
                await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
                await page.mouse.down();
                await page.mouse.move(cx + rx * c.width, c.y + ry * c.height, { steps: 12 });
                await page.mouse.up();
                await page.waitForTimeout(200);
              }
              // Proportional A-pose joint coordinates (Use Symmetry is ON by default)
              await drag('chin',    0.000, 0.168);
              await drag('rarm',   -0.180, 0.476);
              await drag('relbow', -0.125, 0.356);
              await drag('rknee',  -0.055, 0.728);
              await drag('groin',   0.000, 0.572);
              await page.waitForTimeout(500);
              await page.getByRole('button', { name: 'Next' }).click();
              return 'auto-rig-started';
            }"""
            print("   Markers:", pw.run_js(rig_code)[:300], flush=True)

            print("4) Waiting for Mixamo Auto-Rigger (~30-90s)...", flush=True)
            for _ in range(50):
                time.sleep(3)
                s = pw.call("browser_snapshot")
                if 'heading "Review"' in s:
                    break
            pw.run_js(
                r"""async (page) => {
                  await page.getByRole('button', { name: 'Next' }).click();
                  await page.waitForTimeout(1500);
                  const next2 = page.getByRole('button', { name: 'Next' });
                  if (await next2.isVisible().catch(() => false)) {
                    await next2.click();
                    await page.waitForTimeout(1500);
                  }
                  return 'confirmed';
                }"""
            )
            print("   Character rigged & confirmed!", flush=True)

        # Download requested animations
        anim_keys = [a.strip() for a in args.anims.split(",") if a.strip()]
        saved_files = []
        for key in anim_keys:
            if key.lower() in ANIM_PRESETS:
                query, candidates, in_place = ANIM_PRESETS[key.lower()]
            else:
                query, candidates, in_place = key, [key], False

            print(f"5) Downloading animation '{key}' (query={query}, in_place={in_place})...", flush=True)
            before = {p.name: p.stat().st_mtime for p in downloads_dir.glob("*.fbx")}
            url_query = query.replace(" ", "%20")
            dl_code = f"""async (page) => {{
              await page.goto('https://www.mixamo.com/#/?page=1&query={url_query}&type=Motion%2CMotionPack');
              await page.waitForTimeout(3500);
              const cands = {json.dumps(candidates)};
              const ps = page.locator('.product-animation p');
              const n = await ps.count();
              let chosen = null;
              for (const cand of cands) {{
                const re = new RegExp('^' + cand.replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&') + '$', 'i');
                for (let i = 0; i < Math.min(n, 24); i++) {{
                  const t = (await ps.nth(i).innerText()).trim();
                  if (re.test(t)) {{
                    await ps.nth(i).click();
                    chosen = t;
                    break;
                  }}
                }}
                if (chosen) break;
              }}
              if (!chosen && n > 0) {{
                chosen = (await ps.first().innerText()).trim();
                await ps.first().click();
              }}
              await page.waitForTimeout(4000);
              if ({'true' if in_place else 'false'}) {{
                const chk = page.locator('label', {{ hasText: /In Place/i }}).locator('input[type="checkbox"]');
                if (await chk.count() > 0 && !(await chk.isChecked())) {{
                  await chk.check();
                  await page.waitForTimeout(2000);
                }}
              }}
              await page.getByRole('button', {{ name: /^Download$/i }}).first().click();
              await page.waitForTimeout(1500);
              const modal = page.locator('.modal-dialog, [role="dialog"]').last();
              await modal.getByRole('button', {{ name: /^Download$/i }}).click();
              return 'chosen=' + chosen;
            }}"""
            print("   ", pw.run_js(dl_code)[:200], flush=True)
            src_fbx = wait_for_fbx(downloads_dir, before)
            dst_fbx = out_dir / f"{key.lower()}.fbx"
            shutil.copy2(src_fbx, dst_fbx)
            saved_files.append(dst_fbx)
            print(f"   SAVED {dst_fbx} ({dst_fbx.stat().st_size / 1024:.1f} KB)", flush=True)
            time.sleep(1.5)

        print(f"SUCCESS: Downloaded {len(saved_files)} animations into {out_dir}")
    finally:
        pw.close()


if __name__ == "__main__":
    main()
