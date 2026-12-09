"""Operator-only bridge to the frozen owned sprite worker; no model dispatch."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PROVIDER = Path("C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203")
PYTHON = Path("C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe")
PINS = {'assets/corgi-native.png': '2c1d37072fd76ade38e376d35fc91529cd5c392fcdbb78a36129a8b0d042aa08', 'assets/heart-clean-4x-12.png': '7fc4d5d620ed01b2ddc1e4c8e6a93faac6d474239322d41374a67c02ca165bdd', 'assets/heart-clean-4x-8.png': 'f309ae9d057035fa082ea0282d332f7ce8493dd1961c5bee0fcfa83cb6f324bc', 'assets/heart-damaged-4x-12.png': '974de72cdfe61f3428af8ee574984c95fec42434920acbe9e28eeafbf1da5cd6', 'assets/heart-damaged-4x-8.png': '9716a19f5d357c05d98ead195cfab9cf84d1cbbcf2727c626e09bf4188ecad05', 'assets/heart-native-12.png': 'a90273c714e00ce56ed233c39b4f28e3574c5862d00285b98d9a4e3d5d9ae868', 'assets/heart-native-8.png': 'af3992c0215549b1efeb53db3024f2199717a1c9da385f63e874ecaac4709d38', 'assets/mom-pursuer-native.png': '57a1d0ad406221624bbbb1e0d30aa3650b3040e91751eaa693f646ba44c341b7', 'assets/player-saucer-native.png': '191523d56e181e5d9d2f12ba91278b7840a45360fedb684e99071ee697c423cd', 'tools/sprite.py': 'f0a86e38a61058d9a7eebbe2a6cea28c14c47d6b6c0943dd3eb21d4f5d4e35de', 'inputs/sprite-clean-12.json': '5a64b8e26872b27d5bd2b979c63bcca0241783d71f608a3558b460553f029d6c', 'inputs/sprite-clean-8.json': 'c8ffe74237f048a4c97b8bc60b46c7615e4be64fce588962e2c1983513ed0fd7', 'inputs/sprite-damaged-12.json': 'de16c1cbe5a9861945a7a4a5e79a27bdf43a91a64d8ebf8777c37cf8901734a2', 'inputs/sprite-damaged-8.json': '7e47fa0babcc7dbf1907468e3b43b764227dba0bdbdf78a1a8244f609237282c'}
OUTPUTS = ("pickup.png", "preview-corgi-native.png", "preview-player-saucer-native.png", "report.json")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def provider():
    import PIL
    if PIL.__version__ != "12.3.0":
        raise ValueError("Pillow 12.3.0 required")
    for name, sha in PINS.items():
        p = PROVIDER / name
        if p.is_symlink() or digest(p) != sha:
            raise ValueError("Frozen provider changed: " + name)
    return PROVIDER


def contract(packet):
    if packet.get("action") != "recover" or packet.get("args", {}):
        raise ValueError("Only recover with empty args is admitted")
    source = Path(packet["input"])
    recipe_path = source / "recipe.json"
    if source.is_symlink() or recipe_path.is_symlink() or recipe_path.stat().st_size > 4096:
        raise ValueError("Unsafe recipe")
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    root = provider()
    if not any(recipe == json.loads((root / name).read_text()) for name in PINS if name.startswith("inputs/")):
        raise ValueError("Recipe is not one of the four frozen contracts")
    artifact = Path(packet["artifact"])
    if artifact.name != "sprite-receipt.json" or artifact.is_symlink():
        raise ValueError("Expected declared sprite-receipt.json artifact")
    artifact.parent.mkdir(parents=True, exist_ok=True)
    return root, recipe, artifact


def execute(packet):
    root, recipe, artifact = contract(packet)
    # Existing worker intentionally limits writes to its frozen staging root.
    with tempfile.TemporaryDirectory(prefix="workorder-sprite-", dir=root) as scratch:
        out = Path(scratch)
        (out / "recipe.json").write_text(json.dumps(recipe))
        subprocess.run([str(PYTHON), str(root / "tools/sprite.py"), str(out / "recipe.json"), str(out)],
                       check=True, capture_output=True, timeout=20)
        for name in OUTPUTS:
            target = artifact.parent / name
            if target.is_symlink():
                raise ValueError("Linked output refused")
            shutil.copyfile(out / name, target)
    artifact.write_text(json.dumps({"schema": "mom-work-sprite-v1", "recipe": recipe,
        "outputs": {name: digest(artifact.parent / name) for name in OUTPUTS}}, sort_keys=True))
    return {"produced": str(artifact), "worker": "owned-staged-sprite"}


def observe(packet):
    from PIL import Image
    root, recipe, artifact = contract(packet)
    saved = json.loads(artifact.read_text())
    if saved.get("recipe") != recipe or saved.get("schema") != "mom-work-sprite-v1":
        raise ValueError("Receipt contract mismatch")
    expected_hashes = {}
    for name in OUTPUTS:
        p = artifact.parent / name
        if p.is_symlink() or p.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Unsafe output")
        expected_hashes[name] = digest(p)
    if saved.get("outputs") != expected_hashes:
        raise ValueError("Delivered artifact changed")
    with Image.open(root / "assets" / recipe["control"]) as image:
        control = image.convert("RGBA")
    with Image.open(artifact.parent / "pickup.png") as image:
        actual = image.convert("RGBA")
    if actual.size != control.size or actual.tobytes() != control.tobytes():
        raise ValueError("Pickup differs from exact RGBA control")
    for name in ("corgi-native.png", "player-saucer-native.png"):
        with Image.open(root / "assets" / name) as image:
            expected = image.convert("RGBA")
        expected.alpha_composite(control, (expected.width-control.width-18, 18))
        with Image.open(artifact.parent / ("preview-" + name)) as image:
            actual = image.convert("RGBA")
        if actual.size != expected.size or actual.tobytes() != expected.tobytes():
            raise ValueError("Consumer preview pixels differ")
    report = json.loads((artifact.parent / "report.json").read_text())
    if report.get("control_exact") is not True or report.get("alpha_differences") != 0 or report.get("source_sha256") != recipe["source_sha256"]:
        raise ValueError("Worker report mismatch")
    return {"ok": True, "discrepancy": "", "facts": {"exact_rgba": True, "consumers": 2, "reopened": list(OUTPUTS)}}


def main():
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in {"execute", "observe"}:
            raise ValueError("Expected execute or observe")
        raw = sys.stdin.buffer.read(8193)
        if len(raw) > 8192:
            raise ValueError("Packet exceeds 8192 bytes")
        packet = json.loads(raw)
        print(json.dumps((execute if sys.argv[1] == "execute" else observe)(packet)))
    except Exception as exc:
        print(json.dumps({"ok": False, "discrepancy": str(exc), "facts": {}}))
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
