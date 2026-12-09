"""W07c/T54: public-only fixture tests; no Store or inference is used."""
import copy
import hashlib
import json
from pathlib import Path
import shutil

import jsonschema
import pytest

from hive import pantheon_projection as P
from hive.pantheon_contracts import MARKERS, READINESS, load_capabilities
from hive.slot_registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "build/unified-v4-20261208/public-evidence"
DAY = "2026-12-08"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()
    path.write_bytes(raw)
    return sha(raw)


@pytest.fixture
def public(tmp_path):
    target = tmp_path / "public"
    shutil.copytree(PUBLIC, target)
    return target


def build(public, **kw):
    return P.build_projection(public, as_of=DAY, **kw)


def snapshot(public):
    return {str(p.relative_to(public)): p.read_bytes() for p in public.rglob("*") if p.is_file()}


def row(public, section="capabilities", rid="hive:cap:C02", value="REJECTED"):
    p = build(public)
    r = copy.deepcopy(next(r for r in p["status"][section] if r["id"] == rid))
    r.pop("evidence")
    r["readiness" if section in ("capabilities", "system_areas", "recipe_templates") else "disposition" if section == "gaps" else "state"] = value
    r["scope"] = {"kind": "trial", "regime": "public_fixture", "profile": "profile.cpu"}
    r["as_of"] = DAY
    if "tested" in r:
        r.update(verifier="hive:verifier:public_check@v1", tested=3, held_out=None)
    return r


def publication(public, claims, *, select=True, note="TESTPROJECTION"):
    """Synthetic publication boundary, explicitly selected by public pointers."""
    note_path = f"updates/{note}.md"
    note_sha = sha(b"Synthetic public engineering receipt; no actual qualification.\n")
    (public / note_path).write_bytes(b"Synthetic public engineering receipt; no actual qualification.\n")
    index_path = public / "updates/index.json"
    index = json.loads(index_path.read_bytes())
    index["entries"].append({"id": note, "path": note_path, "sha256": note_sha})
    write_json(index_path, index)
    receipt_path = f"implementation/{note}.public-projection-receipt.json"
    receipt_sha = write_json(public / receipt_path, {"schema": P.RECEIPT_SCHEMA, "note_id": "note:" + note, "claims": claims})
    manifest_path = f"implementation/{note}-publication.json"
    manifest_sha = write_json(public / manifest_path, {"schema": "hive-publication-v1", "as_of": DAY,
        "files": {note_path: {"sha256": note_sha}, receipt_path: {"sha256": receipt_sha}}})
    if select:
        status_path = public / "CURRENT_STATUS.json"
        status = json.loads(status_path.read_bytes())
        status["synthetic_test_receipt"] = {"note_id": note, "publication_manifest": manifest_path}
        write_json(status_path, status)
    return {"note_id": "note:" + note, "manifest": manifest_path, "sha256": manifest_sha}


def query(*evidence):
    return lambda: {"schema": P.QUERY_SCHEMA, "evidence": list(evidence)}


def test_seed_complete_enums_registry_and_schema(public):
    p = build(public)
    assert p["enums"] == {"markers": list(MARKERS), "readiness": list(READINESS)}
    reg = p["registry"]
    assert {r["id"] for group in ("positions", "places", "domains") for r in reg[group]} == set(load_registry().by_canonical)
    assert [len(reg[k]) for k in ("positions", "places", "domains", "capabilities", "system_areas", "recipe_templates", "editions")] == [21, 14, 9, 26, 11, 10, 3]
    caps = load_capabilities()
    for group, source in (("capabilities", "capabilities"), ("system_areas", "system_areas"), ("recipe_templates", "templates")):
        assert {r["id"] for r in p["status"][group]} == {r["id"] for r in caps[source]}
    assert {r["id"] for r in p["status"]["milestones"]} == {f"hive:ms:MS{i}" for i in range(1, 5)}
    assert {r["id"] for r in p["status"]["gaps"]} == {f"hive:gap:N{i:02d}" for i in range(1, 7)}
    assert {r["id"] for r in p["status"]["profiles"]} == set(P.PROFILES)
    assert {r["id"] for r in p["status"]["device_roles"]} == set((*P.DEVICE_ROLES, *P.DEVICE_CHILDREN))
    for _, r, _ in P._all_rows(p["status"]):
        assert r["scope"] is r["as_of"] is None and r["evidence"] == []
        if "tested" in r:
            assert r["tested"] is r["held_out"] is None
    schema = json.loads((ROOT / "schemas/public-projection-v1.json").read_bytes())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(p)


def test_published_snapshot_pins_and_exact_inventory_ids(public):
    receipt = json.loads((public / "source-receipt.json").read_bytes())
    assert receipt["current_live_state_verified"] is False
    for path, pin in receipt["files"].items():
        assert sha((public / path).read_bytes()) == pin["sha256"]
    p = build(public)
    inv = json.loads((public / p["inventory_ref"]["path"]).read_bytes())
    assert [r["id"] for r in inv["capability_rows"]] == [f"{chr(65+i//8)}{i+1:02d}" for i in range(48)]
    assert sha((public / p["inventory_ref"]["path"]).read_bytes()) == p["inventory_ref"]["sha256"]


def test_readonly_query_and_export_determinism(public, tmp_path):
    before = snapshot(public)
    target = tmp_path / "projection.json"
    query_source = lambda: {"schema": "hive-receipt-status-v1", "private_path": "C:/private/evaluator",
                            "readiness": "QUALIFIED_SCOPED", "per_case": [{"secret": "DO_NOT_EXPORT"}]}
    P.export_projection(target, public, status_source=query_source, as_of=DAY)
    first = target.read_bytes()
    P.export_projection(target, public, status_source=query_source, as_of=DAY)
    assert target.read_bytes() == first
    assert b"DO_NOT_EXPORT" not in first and b"C:/private" not in first and b"per_case" not in first
    assert snapshot(public) == before
    assert all(r["readiness"] == "UNKNOWN" for r in json.loads(first)["status"]["capabilities"])
    with pytest.raises(P.ProjectionError):
        build(public, status_source={"readiness": "QUALIFIED_SCOPED"})


def test_authenticated_negative_and_revoked_results_retained(public):
    claims = [{"section": "capabilities", "row": row(public, value=value)} for value in ("REJECTED", "REVOKED", "INCONCLUSIVE", "BLOCKED")]
    evidence = publication(public, claims)
    before = snapshot(public)
    p = build(public, status_source=query(evidence))
    results = [r for r in p["status"]["capabilities"] if r["id"] == "hive:cap:C02"]
    assert [r["readiness"] for r in results] == ["REJECTED", "REVOKED", "INCONCLUSIVE", "BLOCKED"]
    assert all(r["scope"] and r["as_of"] == DAY and r["evidence"] == [evidence] for r in results)
    assert snapshot(public) == before
    assert P.validate_projection(p, public) == p
    p["status"]["capabilities"].remove(results[0])
    with pytest.raises(P.ProjectionError, match="outcome omitted"):
        P.validate_projection(p, public)


def test_counterfeit_handfed_readiness_cannot_override_receipt(public):
    evidence = publication(public, [{"section": "capabilities", "row": row(public, value="REJECTED")}])
    p = build(public, status_source=query(evidence))
    r = next(r for r in p["status"]["capabilities"] if r["id"] == "hive:cap:C02")
    r["readiness"] = "QUALIFIED_SCOPED"
    with pytest.raises(P.ProjectionError, match="authenticated scoped"):
        P.validate_projection(p, public)


def test_scoped_claims_cover_every_status_kind_and_profile_panel(public):
    groups = (("system_areas", "hive:sys:SYS01", "BLOCKED"),
              ("recipe_templates", "hive:rcp:RCP01", "REVOKED"),
              ("milestones", "hive:ms:MS1", "INCONCLUSIVE"),
              ("gaps", "hive:gap:N01", "partial"),
              ("device_roles", "hive:rtx:RT-X01", "REJECTED"))
    claims = [{"section": section, "row": row(public, section, rid, value)} for section, rid, value in groups]
    panel = copy.deepcopy(build(public)["status"]["profiles"][0]["edition_panels"][0])
    panel.pop("evidence")
    panel.update(state="BLOCKED", as_of=DAY, scope={"kind": "profile", "regime": "public_fixture", "profile": P.PROFILES[0]})
    claims.append({"section": "profiles", "profile": P.PROFILES[0], "row": panel})
    evidence = publication(public, claims)
    p = build(public, status_source=query(evidence))
    for section, rid, value in groups:
        r = next(r for r in p["status"][section] if r["id"] == rid)
        assert r["evidence"] == [evidence] and value in r.values()
    assert any(r["state"] == "BLOCKED" for r in p["status"]["profiles"][0]["edition_panels"])
    schema = json.loads((ROOT / "schemas/public-projection-v1.json").read_bytes())
    jsonschema.Draft202012Validator(schema).validate(p)


@pytest.mark.parametrize("pin", ["manifest", "receipt", "note", "inventory"])
def test_missing_digest_never_means_skip_integrity_check(public, pin):
    evidence = publication(public, [{"section": "capabilities", "row": row(public)}])
    if pin == "manifest":
        evidence["sha256"] = None
    elif pin == "inventory":
        p = public / "implementation/cohesive-20261206-publication.json"
        m = json.loads(p.read_bytes())
        m["files"]["implementation/cohesive-20261206/capability-inventory.json"].pop("sha256")
        write_json(p, m)
    else:
        path = public / evidence["manifest"]
        manifest = json.loads(path.read_bytes())
        target = "implementation/TESTPROJECTION.public-projection-receipt.json" if pin == "receipt" else "updates/TESTPROJECTION.md"
        manifest["files"][target].pop("sha256")
        if pin == "note":
            index_path = public / "updates/index.json"
            index = json.loads(index_path.read_bytes())
            next(n for n in index["entries"] if n["id"] == "TESTPROJECTION").pop("sha256")
            write_json(index_path, index)
        evidence["sha256"] = write_json(path, manifest)
    with pytest.raises(P.ProjectionError):
        build(public, status_source=query(evidence))


def test_dropped_manifest_not_published_authority(public):
    evidence = publication(public, [{"section": "capabilities", "row": row(public)}], select=False)
    with pytest.raises(P.ProjectionError, match="publication pointers"):
        build(public, status_source=query(evidence))


@pytest.mark.parametrize("mutation", [
    lambda p: p["status"]["capabilities"].pop(),
    lambda p: p["status"]["milestones"].pop(),
    lambda p: p["status"]["gaps"].pop(),
    lambda p: p["status"]["profiles"][0]["edition_panels"].pop(),
    lambda p: p["status"]["device_roles"].pop(),
    lambda p: p["enums"]["readiness"].append("PASS"),
    lambda p: p["registry"]["positions"][0].update(pack="Zeus"),
    lambda p: p.update(private_path="C:/private/evaluator"),
    lambda p: p["status"]["capabilities"][0].update(tested=0),
    lambda p: p["status"]["capabilities"][0].update(readiness="AVAILABLE"),
    lambda p: p["status"]["capabilities"][0].update(device_id="phone-secret"),
])
def test_invalid_shape_coverage_or_unmeasured_value_rejected(public, mutation):
    p = build(public)
    mutation(p)
    with pytest.raises(P.ProjectionError):
        P.validate_projection(p, public)


@pytest.mark.parametrize("path", ["../private.json", "/private.json", "C:/private.json", "implementation/../x.json", "implementation//x.json", "implementation/private/x.json", "implementation/evaluator/x.json", "implementation/private-store/x.json", "implementation/data/private_results.json", "implementation/.hive/x.json", "implementation\\x.json"])
def test_private_traversal_absolute_and_noncanonical_paths_rejected(public, path):
    with pytest.raises(P.ProjectionError):
        P._read(P._root(public), path)


@pytest.mark.parametrize("change", ["hash", "note", "missing", "receipt_hash", "note_hash"])
def test_missing_or_tampered_evidence_rejected(public, change):
    evidence = publication(public, [{"section": "capabilities", "row": row(public)}])
    if change == "hash":
        evidence["sha256"] = "0" * 64
    elif change == "note":
        evidence["note_id"] = "note:MISSING"
    elif change == "missing":
        (public / evidence["manifest"]).unlink()
    elif change == "note_hash":
        (public / "updates/TESTPROJECTION.md").write_text("changed")
    else:
        (public / "implementation/TESTPROJECTION.public-projection-receipt.json").write_text("{}")
    with pytest.raises(P.ProjectionError):
        build(public, status_source=query(evidence))


@pytest.mark.parametrize("field,value", [
    ("scope", {"kind": "trial", "regime": "public_fixture", "private_path": "C:/private"}),
    ("scope", {"kind": "trial", "regime": "secret-device"}),
    ("scope", {"kind": "trial", "regime": "public_fixture", "profile": "profile.ian_phone_123"}),
    ("scope", "arbitrary private metadata"),
    ("as_of", "2026-02-30"),
    ("as_of", "2027-01-01"),
    ("verifier", "C:/private/evaluator.py"),
    ("tested", True),
    ("tested", -1),
])
def test_malicious_receipt_metadata_or_dates_rejected(public, field, value):
    r = row(public)
    r[field] = value
    evidence = publication(public, [{"section": "capabilities", "row": r}])
    with pytest.raises(P.ProjectionError):
        build(public, status_source=query(evidence))


def test_manifest_cannot_select_private_receipt_path(public):
    evidence = publication(public, [])
    path = public / evidence["manifest"]
    manifest = json.loads(path.read_bytes())
    manifest["files"]["implementation/private/secret.public-projection-receipt.json"] = {"sha256": "0" * 64}
    evidence["sha256"] = write_json(path, manifest)
    with pytest.raises(P.ProjectionError, match="private public path"):
        build(public, status_source=query(evidence))


def test_symlink_and_windows_reparse_points_rejected(public, tmp_path, monkeypatch):
    target = tmp_path / "linked-public"
    try:
        target.symlink_to(public, target_is_directory=True)
    except OSError:
        pass
    else:
        with pytest.raises(P.ProjectionError, match="linked public root"):
            build(target)
    real = Path.lstat
    link = public / "implementation/cohesive-20261206/capability-inventory.json"
    def lstat(path, *args, **kwargs):
        observed = real(path, *args, **kwargs)
        if path == link:
            class Reparse:
                st_mode = observed.st_mode
                st_file_attributes = 0x400
            return Reparse()
        return observed
    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(P.ProjectionError, match="linked public evidence"):
        build(public)


def test_atomic_export_failure_preserves_existing_target(public, tmp_path, monkeypatch):
    target = tmp_path / "projection.json"
    target.write_bytes(b"prior valid publication")
    with pytest.raises(P.ProjectionError):
        P.export_projection(target, public, as_of="not-a-date")
    assert target.read_bytes() == b"prior valid publication"
    def fail(*args):
        raise OSError("simulated replace failure")
    monkeypatch.setattr(P.os, "replace", fail)
    with pytest.raises(OSError):
        P.export_projection(target, public, as_of=DAY)
    assert target.read_bytes() == b"prior valid publication"
    assert not list(tmp_path.glob(".projection-*.tmp"))
    with pytest.raises(P.ProjectionError, match="overlaps evidence"):
        P.export_projection(public / "CURRENT_STATUS.json", public, as_of=DAY)
