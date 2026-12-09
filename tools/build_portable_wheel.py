"""Assemble a pure-Python wheel when setuptools' optional wheel backend is absent.

First run ``python setup.py build_py --build-lib <build-lib>``. That command
copies canonical source/config inputs into the package build tree. This helper
only writes the standard wheel ZIP metadata and RECORD; it does not install
dependencies or copy configuration files itself.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-lib", type=Path, default=Path("build/wheel-build"))
    parser.add_argument("--wheel-dir", type=Path, default=Path("dist"))
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    build_lib = args.build_lib if args.build_lib.is_absolute() else root / args.build_lib
    wheel_dir = args.wheel_dir if args.wheel_dir.is_absolute() else root / args.wheel_dir
    egg = root / "src" / "hive_local.egg-info"
    metadata = egg / "PKG-INFO"
    entry_points = egg / "entry_points.txt"
    if not metadata.is_file() or not entry_points.is_file():
        parser.error("run setuptools build_py first so egg-info and package files exist")

    dist_info = build_lib / "hive_local-0.4.0.dev1.dist-info"
    dist_info.mkdir(parents=True, exist_ok=True)
    (dist_info / "METADATA").write_bytes(metadata.read_bytes())
    (dist_info / "entry_points.txt").write_bytes(entry_points.read_bytes())
    (dist_info / "WHEEL").write_text(
        "Wheel-Version: 1.0\nGenerator: build_portable_wheel.py\n"
        "Root-Is-Purelib: true\nTag: py3-none-any\n",
        encoding="utf-8",
    )

    wheel_dir.mkdir(parents=True, exist_ok=True)
    output = wheel_dir / "hive_local-0.4.0.dev1-py3-none-any.whl"
    files = sorted(p for p in build_lib.rglob("*") if p.is_file() and p.name != "RECORD")
    rows = []
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in files:
            name = path.relative_to(build_lib).as_posix()
            data = path.read_bytes()
            archive.writestr(name, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
            rows.append((name, f"sha256={digest}", str(len(data))))
        record = f"{dist_info.name}/RECORD"
        rows.append((record, "", ""))
        table = io.StringIO(newline="")
        csv.writer(table, lineterminator="\n").writerows(rows)
        archive.writestr(record, table.getvalue())
    print(output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
