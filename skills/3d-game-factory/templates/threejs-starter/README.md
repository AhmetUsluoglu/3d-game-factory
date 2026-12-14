# Three.js Playable 3D Game Starter

Zero-build, single-file Three.js starter ready for characters and props produced by **3D Game Factory**.

## Quickstart
1. Place your merged `hero_animated.glb` inside `./assets/hero_animated.glb`.
2. Serve locally:
   ```bash
   python3 -m http.server 8765 --bind 127.0.0.1
   ```
3. Open `http://127.0.0.1:8765/`.

## Controls
- **W / A / S / D** or **Arrow Keys**: Walk
- **Shift**: Run
- **Space**: Jump
- **E**: Trigger `Attack` animation (if included in your GLB)
- **Mouse Drag**: Orbit 3rd-person camera
- **Mobile**: Automatic virtual joystick + RUN / JUMP touch buttons

## Adding Props & Enemies
Edit `GAME_CONFIG` at the top of `index.html`:
```js
props: [
  { path: './assets/lantern.glb', x: 5, z: -4, rotY: 0.4, colliderRadius: 0.6 },
],
```
