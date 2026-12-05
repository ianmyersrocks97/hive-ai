"""Frozen independent source oracle; only existing mocked resident checks run.
No model requests, service mutation or canonical-store access.
"""
import argparse
import ast
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

import pytest

parser = argparse.ArgumentParser()
parser.add_argument("repository", type=Path)
parser.add_argument("--target-file", type=Path)
args = parser.parse_args()
sys.path.insert(0, str(args.repository.resolve() / "src"))
from hive import m2_model as M, resource_leases as RL
if args.target_file:
    spec = importlib.util.spec_from_file_location("hive._p12_target", args.target_file)
    RL = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(RL)

here = Path(__file__).resolve().parent
tests = ast.parse((here / "resident-tests.frozen.py").read_text(encoding="utf-8"))
names = {"test_readonly_probe_requires_exact_idle_inventory_and_pinned_sdk_config",
         "test_readonly_probe_roundtrips_utf8_paths_and_sdk_config_on_non_utf8_locale"}
selected = [node for node in tests.body if isinstance(node, ast.FunctionDef) and node.name in names]
assert len(selected) == 2
scope = {"json": json, "pytest": pytest, "M": M, "RL": RL,
         "REAL_SNAPSHOT": RL._resident_snapshot, "MODELS": ["ornith-1.0-9b", "qwen35-9b-antidoom"]}
exec(compile(ast.Module(body=selected, type_ignores=[]), "frozen-resident-oracle", "exec"), scope)

cases = []
for name, bad in (("ascii", None), ("traversal-refusal", "traversal"), ("wrong-size-refusal", "wrong-size"),
                  ("config-mismatch-refusal", "config-mismatch"), ("unicode-path-and-config", "unicode")):
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="hive-p12-oracle-") as folder, pytest.MonkeyPatch.context() as mp, patch("shutil.which", side_effect=lambda name: name):
            env = (Path(folder) / "canonical-not-created", {}, {})
            if bad == "unicode":
                scope["test_readonly_probe_roundtrips_utf8_paths_and_sdk_config_on_non_utf8_locale"](env, mp)
            else:
                scope["test_readonly_probe_requires_exact_idle_inventory_and_pinned_sdk_config"](env, mp, bad)
        cases.append({"case": name, "passed": True, "wall_s": time.monotonic() - started})
    except Exception as exc:
        cases.append({"case": name, "passed": False, "wall_s": time.monotonic() - started, "error": f"{type(exc).__name__}: {exc}"})
passed = all(row["passed"] for row in cases)
print(json.dumps({"passed": passed, "cases": cases, "model_calls": 0, "canonical_store_access": False}, indent=2))
sys.exit(0 if passed else 1)
