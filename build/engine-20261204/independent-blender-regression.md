# Independent Blender regression — PASS

Read-only canonical job records identify A `wo-a516e51bf652205b` and B `wo-79b40baf7e094a85` as VERIFIED. Their full saved output manifests matched before and after this check. The approved cutout SHA-256 matched its input spec and the same hash reopened from the packed Blender image: `db1e69fb7e51d363995c8bdf732c9597fa794198c95c2f36e4cb205ee6dd33fc`.

To avoid writing any accepted files or canonical control/lock state, copied each saved `scene.blend` and `preview.png` byte for byte into this check's own directory and ran the existing trusted native observer (`src/hive/blender_scene.py`) on each copy. Both copies matched accepted scene and preview hashes after inspection. The full commands, per-run observation receipts, logs and hashes are in `build/engine-20261204/autonomous/independent-blender-cea8be30/summary.json` and the referenced case directories.

- A: Blender 4.5.10 LTS exit 0, 2.828 seconds, observer PASS; purple/tight, orthographic camera scale 2.35.
- B: Blender 4.5.10 LTS exit 0, 0.719 seconds, observer PASS; amber/wide, orthographic camera scale 5.6.

Each subprocess used `--background --factory-startup --disable-autoexec --threads 4 --python-exit-code 23 --python src/hive/blender_scene.py -- <case>/.engine-control/observe-request.json`. The observer validates saved camera position and aim, both softbox light objects and their properties, accent and subject material wiring, geometry, the one packed image and its hash, CPU Cycles render settings, and 720×1280 resolution. No new visual review was performed; existing accepted previews were not modified. This directly reruns the native observer on identical copies, not the wrapper's lock/write path or a new model-driven production job. No model calls were made.
