"""Actual CLI subprocess surface on disposable fixture Stores, without models."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hive import slot_registry as SR

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "configs/pantheon-example"
PUBLIC = ROOT / "build/unified-v4-20261208/public-evidence"
# Match the existing runtime tests: tiny tools exercise behavior, not drive admission.
BOOT = "import sys\nfrom hive import disk_admission as d\nd.free_bytes = lambda p: 8 << 30\nfrom hive.cli import main\nraise SystemExit(main(sys.argv[1:]))\n"


class CLI:
    def __init__(self, tmp):
        self.tmp, self.store = tmp, tmp / "scratch-state"
        self.env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development", PYTHONIOENCODING="utf-8")

    def raw(self, *args):
        return subprocess.run([sys.executable, "-c", BOOT, "--store", str(self.store), "pantheon", *map(str, args)],
                              cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=120)

    def __call__(self, *args, rc=0):
        p = self.raw(*args)
        assert p.returncode == rc, (p.stdout, p.stderr)
        return json.loads(p.stdout) if rc == 0 else p.stderr

    def write(self, name, value):
        path = self.tmp / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def job(self, run=True):
        site = self.tmp / "site"
        shutil.copytree(EXAMPLE / "site", site)
        order = json.loads((EXAMPLE / "order.json").read_text())
        order["input"] = str(site)
        job = self("submit", "--task", EXAMPLE / "task.json", "--recipe", EXAMPLE / "recipe.json", "--order", self.write("order.json", order), "--intent-id", "surface-1")["job_id"]
        if run:
            self("run", job)
        return job


@pytest.fixture
def cli(tmp_path):
    return CLI(tmp_path)


def test_inventory_catalog_and_missing_store_are_read_only(cli):
    inventory = cli("verifier", "list")
    assert len(inventory["verifiers"]) == 3   # json-required-fields, exact-json-reference, operator-envelope-reference
    vid = inventory["verifiers"][0]["id"]
    assert cli("verifier", "describe", vid)["id"] == vid
    assert cli("catalog", "list")["count"] > 0
    assert cli("catalog", "query", "--max-params", "0")["count"] == 0
    assert cli("catalog", "query", "--require-license", "MIT")["count"] == 0
    for args in [("verifier", "status"), ("guide", "--job", "missing"), ("status", "missing"), ("list",)]:
        cli(*args, rc=2)
        assert not cli.store.exists()
    for args in [("verifier", "describe", "NONE"), ("verifier", "fabricate"), ("projection", "publish"), ("catalog", "download"), ("guide", "--level", "advanced")]:
        cli(*args, rc=2)
    assert not cli.store.exists()


def test_guide_all_editions_levels_packs_have_real_or_honest_controls(cli):
    authority = None
    reg = SR.load_registry()
    for pack in ("plain", "greek", "starship"):
        for edition, ceiling in reg.editions.items():
            for level in reg.levels:
                if reg.level_order(level) > reg.level_order(ceiling):
                    continue
                g = cli("guide", "--edition", edition, "--level", level, "--pack", pack)
                assert [c["id"] for c in g["controls"]] == list(SR.CONTROL_IDS)
                assert all(c["reach"] and (c["commands"] or c["support"] == "unsupported") for c in g["controls"])
                assert all(c["explanation"] for c in g["controls"])
                assert not g["progress"]["completed"] and not g["progress"]["submitted"]
                authority = authority or g["authority"]
                assert g["authority"] == authority
    p = cli.raw("tutorial", "--format", "text")
    assert p.returncode == 0 and p.stdout.startswith("HIVE offline guide:") and "Unsupported:" in p.stdout
    assert not cli.store.exists()


def test_ver_verifier_ref_and_restart_progress(cli):
    job = cli.job(run=False)
    g = cli("guide", "--job", job)
    assert g["progress"]["submitted"] and not g["progress"]["completed"]
    acceptance = cli.write("acceptance.json", {"kind": "json-required-fields", "required_fields": ["references"]})
    base = ["verify", job, "--step", "1", "--output-name", "audit.json", "--verifier", "verifier:json-required-fields@v1", "--acceptance", acceptance]
    artifacts_before = sorted(p.name for p in (cli.store / "artifacts").iterdir())
    cli(*base, rc=2)
    assert sorted(p.name for p in (cli.store / "artifacts").iterdir()) == artifacts_before
    assert cli("status", job)["state"] == "QUEUED"  # verify never runs the producer
    cli("run", job, "--max-steps", "1")
    assert cli("guide", "--job", job)["progress"]["accepted_steps"] == [1]
    cli("run", job)
    assert cli("guide", "--job", job)["progress"]["completed"]
    ver = cli(*base)
    assert "VER" in ver["claim"]["markers"]
    assert ver["claim"]["artifact_id"].endswith("/canonical-json")
    assert cli("verifier", "status", "--receipt", ver["id"])["verdicts"][0]["status"] == "active"
    assert cli(*base)["id"] == ver["id"]
    acceptance.write_text('{"kind":"json-required-fields","required_fields":["missing-synthetic-field"]}')
    ref = cli(*base)
    assert "REF" in ref["claim"]["markers"] and "VER" not in ref["claim"]["markers"]
    inspection = cli("inspect", job)
    out = next(o for o in inspection["steps"][0]["outputs"] if o["name"] == "audit.json")
    (cli.store / out["store_path"]).write_text("{}")
    assert cli("verifier", "status", "--receipt", ver["id"])["verdicts"][0]["status"] == "invalid"
    cli(*base, rc=2)
    assert not cli("guide", "--job", job)["progress"]["completed"]


def test_exact_reference_and_preflight_rejections_preserve_artifacts(cli):
    job = cli.job()
    inspected = cli("inspect", job)
    out = next(o for o in inspected["steps"][0]["outputs"] if o["name"] == "audit.json")
    reference = cli.write("reference.json", json.loads((cli.store / out["store_path"]).read_text()))
    acceptance = cli.write("exact.json", {"kind": "exact-json-reference", "reference_kind": "synthetic_fixture"})
    base = ["verify", job, "--step", "1", "--output-name", "audit.json", "--verifier", "verifier:exact-json-reference@v1", "--acceptance", acceptance, "--reference", reference, "--reference-kind", "synthetic_fixture"]
    ver = cli(*base)
    assert "VER" in ver["claim"]["markers"]
    existing = cli.write("existing-reference.json", {"kind": "exact-json-reference", "reference_kind": "owner_supplied_reference",
                         "reference_ref": ver["claim"]["scope"]["inputs"][0]["ref"]})
    assert "VER" in cli("verify", job, "--step", "1", "--output-name", "audit.json", "--verifier", "verifier:exact-json-reference@v1",
                        "--acceptance", existing, "--input-ref", ver["claim"]["scope"]["inputs"][0]["ref"])["claim"]["markers"]
    reference.write_text('{"deliberately":"different"}')
    assert "REF" in cli(*base)["claim"]["markers"]
    def artifacts():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (cli.store / "artifacts").iterdir()}
    before = artifacts()
    for bad in [{"kind": "exact-json-reference", "reference_kind": "synthetic_fixture", "outcome": "accepted"}, {"kind": "exact-json-reference", "reference_kind": "owner_supplied_reference"}]:
        acceptance.write_text(json.dumps(bad))
        cli(*base, rc=2)
        assert artifacts() == before
    acceptance.write_text('{"kind":"exact-json-reference","kind":"exact-json-reference"}')
    cli(*base, rc=2)
    assert artifacts() == before


def test_public_export_is_sanitized_unknown_and_failure_preserves_old(cli):
    target = cli.tmp / "projection.json"
    p = cli("projection", "export", "--output", target, "--public-evidence-root", PUBLIC, "--as-of", "2026-12-08")
    assert json.loads(target.read_text()) == p
    raw = target.read_text()
    assert str(cli.tmp) not in raw and "c5d" not in raw and "C:\\" not in raw
    assert all(r["readiness"] == "UNKNOWN" and r["tested"] is None for r in p["status"]["capabilities"])
    old = target.read_bytes()
    cli("projection", "export", "--output", target, "--public-evidence-root", PUBLIC, "--source-head", "pretend", rc=2)
    assert target.read_bytes() == old and not cli.store.exists()


def test_invalid_verification_input_does_not_create_missing_store(cli):
    acceptance = cli.write("acceptance.json", {"kind": "json-required-fields", "required_fields": ["references"]})
    base = ["verify", "missing", "--step", "1", "--output-name", "audit.json", "--verifier", "verifier:json-required-fields@v1", "--acceptance", acceptance]
    cli(*base, rc=2)
    assert not cli.store.exists()
    acceptance.write_text('{"kind":"json-required-fields","required_fields":[NaN]}')
    cli(*base, rc=2)
    assert not cli.store.exists()


def test_malformed_catalog_filter_rows_refused(cli):
    path = cli.write("bad-catalog.json", {"schema": "hive-pantheon-model-catalog-v1", "models": [{"model_id": "example/test", "category": 42}]})
    cli("catalog", "query", "--path", path, "--category", "test", rc=2)
    assert not cli.store.exists()
