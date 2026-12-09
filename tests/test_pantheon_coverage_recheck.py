"""Independent recheck of the pure coverage-reconciliation module.

Reviewer-owned, synthetic scratch only. Expectations are written as literals or
recomputed from the raw packaged config files with plain ``json`` - never from
the producer's own output. No Store, network, model, service or git mutation.
"""
import ast
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from hive import pantheon_coverage as K

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"
PUBLIC = ROOT / "build/unified-v4-20261208/public-evidence/implementation/cohesive-20261206/capability-inventory.json"
PUBLIC_SHA = "3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b"
SECRET = "hunter2zzzSECRET"
PATHMARK = "pathmarkQQQ"

SCHEMA_REPORT = "hive-pantheon-coverage-v1"
SCHEMA_LINKS = "hive-pantheon-coverage-links-v1"
SCHEMA_SNAP = "hive-pantheon-registry-snapshot-v1"

CAPS = [f"hive:cap:C{i:02d}" for i in range(1, 27)]
SYSS = [f"hive:sys:SYS{i:02d}" for i in range(1, 12)]
# Literal exact-name hint table (from the review brief / reconciliation doc, checked
# against the packaged capability names). Everything else must stay unmapped.
HINTS = {"language": "C01", "language-micro": "C01", "coding": "C03", "routing": "C04",
         "classification": "C05", "embedding": "C06", "reranking": "C07", "extraction": "C08",
         "summarization": "C10", "translation": "C11", "vision-detection": "C12",
         "vision-classification": "C13", "segmentation": "C14", "vision-depth": "C15",
         "ocr": "C20", "speech-asr": "C23", "speech-tts": "C24"}


def env(**extra):
    return {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1",
            "HIVE_RESOURCE_FIXTURE": "1", "HIVE_RUNTIME_PROFILE": "development",
            "PYTHONIOENCODING": "utf-8", **extra}


def run(cwd, *args, module="hive", environ=None, timeout=90):
    return subprocess.run([sys.executable, "-B", "-m", module, *map(str, args)], cwd=cwd,
                          env=environ or env(), capture_output=True, text=True, timeout=timeout)


def raw(*parts):
    return json.loads(CONFIGS.joinpath(*parts).read_text(encoding="utf-8-sig"))


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def inv():
    return json.loads(PUBLIC.read_bytes().decode("utf-8-sig"))


def model_ids():
    return [m["model_id"] for m in raw("pantheon-model-catalog.json")["models"]]


def links(**changes):
    return {"schema": SCHEMA_LINKS, "authority_ref": "note:recheck", "inventory_links": [],
            "catalog_links": [], "registry_links": [], **changes}


def ver(n, **kw):
    return {"version": n, "statement_sha256": str(n) * 64, "impl_sha256": str(n) * 64,
            "contract_sha256": str(n) * 64, "provenance": None, **kw}


def cap(name, current, versions, revoked=()):
    return {"cap_id": "registry:cap:" + name, "current_version": current,
            "versions": versions, "chain_revoked_versions": list(revoked)}


def snap(caps=(), revs=(), store="recheck-store"):
    return {"schema": SCHEMA_SNAP, "as_of": "2026-12-08", "store_id": store,
            "capabilities": list(caps), "revocations": list(revs)}


def rev(cid="alpha", version=3, scope="global", store=None, statement=None, body=None):
    return {"cap_id": "registry:cap:" + cid, "version": version, "scope": scope,
            "store_id": store, "statement_sha256": statement, "impl_sha256": body}


@pytest.fixture(scope="module")
def baseline():
    return K.reconcile()


# --------------------------------------------------------------------- scope literals
def test_scope_counts_recomputed_from_raw_config_not_producer(baseline):
    assert baseline["schema"] == SCHEMA_REPORT and baseline["authority"] == "NONE"
    assert [r["id"] for r in baseline["coverage_rows"]] == CAPS + SYSS
    fixtures = {}
    for f in sorted((CONFIGS / "pantheon-fixtures").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8-sig"))
        fixtures[d["capability"]] = len(d["cases"])
    assert len(fixtures) == 6 and sum(fixtures.values()) == 52
    assert sorted(fixtures) == ["hive:cap:C02", "hive:cap:C03", "hive:cap:C07", "hive:cap:C08", "hive:cap:C09", "hive:cap:C20"]
    for r in baseline["coverage_rows"]:
        assert [f["case_count"] for f in r["fixtures"]] == ([fixtures[r["id"]]] if r["id"] in fixtures else [])
        assert [f["executed"] for f in r["fixtures"]] == [False] * len(r["fixtures"])
        assert len(r["tools"]) == (1 if r["id"] in fixtures else 0)
        assert len(r["scoped_verifier_candidates"]) == (3 if r["id"] in fixtures else 0)
        assert (r["readiness"], r["qualification"], r["verifier"]) == ("UNKNOWN", "UNKNOWN", "NONE")
    models = raw("pantheon-model-catalog.json")["models"]
    unhinted = [m for m in models if m.get("category") not in HINTS]
    assert (len(models), len(unhinted), sum(1 for m in models if m.get("conflicted"))) == (338, 97, 1)
    c = baseline["catalog"]
    assert (c["candidate_count"], c["conflict_count"], c["unmapped_category_count"], c["eligible_count"]) == (338, 1, 97, 0)
    assert c["installation_observed_count"] is None


def test_category_hints_follow_literal_exact_table_only(baseline):
    by_id = {m["model_id"]: m for m in raw("pantheon-model-catalog.json")["models"]}
    for cand in baseline["catalog"]["candidates"]:
        category = by_id[cand["model_id"]].get("category")
        want = "hive:cap:" + HINTS[category] if category in HINTS else None
        assert cand["metadata_hint_target"] == want, (cand["model_id"], category)
        assert cand["category_association"] == ("HINT_ONLY" if want else "UNMAPPED")
        assert cand["hint_scope"] == "descriptive_metadata_only" and cand["explicit_target"] is None
    hinted = {t for c in baseline["catalog"]["candidates"] if (t := c["metadata_hint_target"])}
    assert hinted == {"hive:cap:" + v for v in HINTS.values()}
    # Wake-word / VAD / pose categories are NOT silently folded into near capabilities.
    assert not {c["category"] for c in baseline["catalog"]["candidates"] if c["metadata_hint_target"]} & {"speech-wakeword", "speech-vad", "vision-pose", "reasoning", "multimodal", "science"}


def test_report_is_deterministic_and_serialisable(baseline):
    assert K.reconcile() == baseline and len(K.LIMITATIONS) == 7
    json.dumps(baseline, sort_keys=True, allow_nan=False)


DETACH = r'''
import copy, json
from hive import pantheon_coverage as K, pantheon_operators as O
registry_before = copy.deepcopy(O.list_tools())
report = K.reconcile()
def mutate(x):
    if isinstance(x, dict):
        for k in list(x):
            mutate(x[k])
        x["__m"] = 1
    elif isinstance(x, list):
        for y in list(x):
            mutate(y)
        x.append("__m")
mutate(report)
print(json.dumps({"registry_unchanged": O.list_tools() == registry_before,
                  "second_report_unchanged": "__m" not in json.dumps(K.reconcile())}))
'''


def test_returned_report_is_detached_from_operator_registry_state(tmp_path):
    """reconcile() documents a detached report; caller mutation must not reach shared operator metadata.

    Subprocess so a failure cannot poison other tests in this session.
    """
    p = subprocess.run([sys.executable, "-B", "-c", DETACH], cwd=tmp_path, env=env(), capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"registry_unchanged": True, "second_report_unchanged": True}


# --------------------------------------------------------------------- authority
def test_supplied_data_cannot_promote_anything():
    data = inv()
    for row in data["capability_rows"] + data["principle_rows"] + data["objective_rows"]:
        row.update(status="QUALIFIED", readiness="READY", eligible=True, verifier="exact")
    ids = model_ids()
    s = snap([cap("alpha", 3, [ver(1), ver(2), ver(3)])])
    mapping = links(inventory_links=[{"source": "inv:cap:A01", "target": "hive:cap:C03"}],
                    catalog_links=[{"model_id": ids[0], "target": "hive:cap:C03"}],
                    registry_links=[{"model_id": ids[0], "cap_id": "registry:cap:alpha"}])
    p = K.reconcile(inventory=data, links=mapping, registry_snapshot=s)
    text = json.dumps(p)
    assert "QUALIFIED" not in text and "READY" not in text
    for r in p["coverage_rows"]:
        assert (r["readiness"], r["qualification"], r["verifier"], r["registry_readiness"]) == ("UNKNOWN", "UNKNOWN", "NONE", "UNKNOWN")
    assert p["catalog"]["eligible_count"] == 0 and p["authority"] == "NONE"
    assert all(c["eligible"] is False and c["qualification"] == "UNKNOWN" for c in p["catalog"]["candidates"])
    first = p["catalog"]["candidates"][0]
    assert (first["explicit_target"], first["registry_cap_id"], first["registry_association"]) == ("hive:cap:C03", "registry:cap:alpha", "reported_link")
    assert p["registry"]["authority"] == "UNVERIFIED"
    assert [(c["reported_unrevoked_current_version"], c["eligible"], c["authority"]) for c in p["registry"]["capabilities"]] == [(3, False, "UNVERIFIED")]
    assert p["links"]["status"] == "supplied_unverified"
    c03 = next(r for r in p["coverage_rows"] if r["id"] == "hive:cap:C03")
    assert c03["inventory_refs"] == ["inv:cap:A01"] and c03["readiness"] == "UNKNOWN"


@pytest.mark.parametrize("where,change", [
    ("snap", lambda s: s.update(authority="VERIFIED")),
    ("snap", lambda s: s["capabilities"][0].update(eligible=True)),
    ("snap", lambda s: s["capabilities"][0]["versions"][0].update(authority="VERIFIED")),
    ("snap", lambda s: s["capabilities"][0]["versions"][0].update(provenance={"repo": "r", "revision": "v", "tree_sha256": "a" * 64, "verified": True})),
    ("links", lambda m: m.update(qualified=True)),
    ("links", lambda m: m["inventory_links"][0].update(qualification="READY")),
    ("links", lambda m: m["catalog_links"].append({"model_id": "x", "target": "hive:cap:C01", "eligible": True})),
    ("inv", lambda d: d.update(readiness="READY")),
    ("inv", lambda d: d.pop("later_addenda")),
])
def test_invented_authority_or_missing_fields_refused_on_every_input(where, change):
    s = snap([cap("alpha", 1, [ver(1)])])
    m = links(inventory_links=[{"source": "inv:cap:A01", "target": "hive:cap:C01"}])
    d = inv()
    change({"snap": s, "links": m, "inv": d}[where])
    with pytest.raises(K.CoverageError):
        K.reconcile(inventory=d, links=m, registry_snapshot=s)


# --------------------------------------------------------------------- namespaces / maps
@pytest.mark.parametrize("source,target", [("inv:cap:A01", "hive:cap:C01"), ("inv:cap:B09", "hive:sys:SYS11"),
                                           ("inv:cap:C17", "hive:cap:C26"), ("inv:cap:D25", "hive:sys:SYS01"),
                                           ("inv:cap:F48", "hive:cap:C20"), ("inv:cap:C20", "hive:cap:C03")])
def test_exact_range_semantics_accept_only_declared_inventory_ids(source, target):
    p = K.reconcile(inventory=inv(), links=links(inventory_links=[{"source": source, "target": target}]))
    assert [r["target"] for r in p["inventory"]["rows"] if r["association"] == "REPORTED_LINK"] == [target]
    assert [r["id"] for r in p["inventory"]["rows"] if r["target"]] == [source]


BAD_SOURCES = ["inv:cap:A09", "inv:cap:A00", "inv:cap:A49", "inv:cap:F49", "inv:cap:C25", "inv:cap:B08", "inv:cap:a01",
               "inv:cap:A1", "inv:cap:A001", " inv:cap:A01", "inv:cap:A01 ", "inv:cap:A01\n", "INV:CAP:A01", "A01",
               "hive:cap:C01", "inv:principle:P01", "inv:objective:01", "inv:ext:X12", "", None, 1, True, ["inv:cap:A01"], {"a": 1}]
BAD_TARGETS = ["hive:cap:C00", "hive:cap:C27", "hive:cap:C1", "hive:cap:c01", "HIVE:CAP:C01", "hive:cap:C01 ", "hive:cap:C01\n",
               "hive:sys:SYS00", "hive:sys:SYS12", "hive:sys:SYS1", "hive:sys:sys01", "hive:cap:SYS01", "hive:sys:C01",
               "C01", "SYS01", "inv:cap:A01", "registry:cap:alpha", "", None, 1, True, ["hive:cap:C01"], {"a": 1}]


@pytest.mark.parametrize("source", BAD_SOURCES, ids=repr)
def test_malformed_or_foreign_inventory_sources_refused(source):
    with pytest.raises(K.CoverageError):
        K.reconcile(inventory=inv(), links=links(inventory_links=[{"source": source, "target": "hive:cap:C01"}]))


@pytest.mark.parametrize("target", BAD_TARGETS, ids=repr)
def test_malformed_or_foreign_targets_refused_in_every_group(target):
    mid = model_ids()[0]
    for mapping in (links(inventory_links=[{"source": "inv:cap:A01", "target": target}]),
                    links(catalog_links=[{"model_id": mid, "target": target}])):
        with pytest.raises(K.CoverageError):
            K.reconcile(inventory=inv(), links=mapping)


def test_link_container_and_cardinality_edges_refused():
    mid, other = model_ids()[:2]
    row = {"source": "inv:cap:A01", "target": "hive:cap:C01"}
    s = snap([cap("alpha", 1, [ver(1)])])
    bad = [
        [], "x", 5, {}, links(extra=1),
        {k: v for k, v in links().items() if k != "registry_links"},
        links(schema="hive-pantheon-coverage-links-v2"), links(schema=None), links(schema=1),
        links(inventory_links={}), links(inventory_links="x"), links(inventory_links=None), links(catalog_links=[[]]),
        links(inventory_links=[{"source": "inv:cap:A01"}]),
        links(inventory_links=[{**row, "extra": 1}]),
        links(inventory_links=[row] * 2), links(inventory_links=[row, {**row, "target": "hive:cap:C02"}]),
        links(catalog_links=[{"model_id": mid, "target": "hive:cap:C01"}] * 2),
        links(catalog_links=[{"model_id": mid, "target": "hive:cap:C01"}, {"model_id": mid, "target": "hive:cap:C02"}]),
        links(registry_links=[{"model_id": mid, "cap_id": "registry:cap:alpha"}] * 2),
        links(registry_links=[{"model_id": mid, "cap_id": "registry:cap:missing"}]),
        links(registry_links=[{"model_id": "no/such-model", "cap_id": "registry:cap:alpha"}]),
        links(registry_links=[{"model_id": mid, "cap_id": "alpha"}]),
        links(inventory_links=[{"source": f"inv:cap:A{i:02d}", "target": "hive:cap:C01"} for i in (1, 2)] * 1025),
    ]
    for mapping in bad:
        with pytest.raises(K.CoverageError):
            K.reconcile(inventory=inv(), links=mapping, registry_snapshot=s)
    # Registry links need a supplied snapshot; catalog/registry model ids must be real raw ids.
    with pytest.raises(K.CoverageError):
        K.reconcile(links=links(registry_links=[{"model_id": mid, "cap_id": "registry:cap:alpha"}]))
    # Allowed many-to-one shapes stay explicit, ordered and non-promoting.
    p = K.reconcile(inventory=inv(), registry_snapshot=s, links=links(
        inventory_links=[{"source": "inv:cap:B09", "target": "hive:sys:SYS03"}, {"source": "inv:cap:A02", "target": "hive:sys:SYS03"}],
        catalog_links=[{"model_id": mid, "target": "hive:sys:SYS03"}, {"model_id": other, "target": "hive:sys:SYS03"}],
        registry_links=[{"model_id": mid, "cap_id": "registry:cap:alpha"}, {"model_id": other, "cap_id": "registry:cap:alpha"}]))
    row03 = next(r for r in p["coverage_rows"] if r["id"] == "hive:sys:SYS03")
    assert row03["inventory_refs"] == ["inv:cap:A02", "inv:cap:B09"]
    assert row03["catalog_explicit_model_ids"] == [mid, other]
    assert [c["registry_association"] for c in p["catalog"]["candidates"][:3]] == ["reported_link", "reported_link", "not_reconciled"]


@pytest.mark.parametrize("ref", ["", "note:", "note:a b", "NOTE:x", "note:../x", "note:a/b", "http://x", "note:token=1",
                                 "note:" + "a" * 81, "note:sk-" + "A" * 12, "note:\n", "note:\ud800", 5, None, ["note:x"]], ids=repr)
def test_authority_reference_strict_and_never_credential(ref):
    with pytest.raises(K.CoverageError):
        K.reconcile(links=links(authority_ref=ref))


def test_authority_reference_boundaries_accepted_and_echoed():
    for ref in ("note:A", "note:" + "a" * 80, "note:sk-" + "A" * 11, "note:x.y_z-1"):
        p = K.reconcile(links=links(authority_ref=ref))
        assert p["links"] == {"status": "supplied_unverified", "authority_ref": ref,
                              "sha256": hashlib.sha256(canon(links(authority_ref=ref))).hexdigest()}


# --------------------------------------------------------------------- inventory
def test_inventory_exact_namespaces_and_no_prose_import():
    d = inv()
    d["capability_rows"][0]["note"] = "PROSE-" + SECRET
    p = K.reconcile(inventory=d)
    assert SECRET not in json.dumps(p) and p["inventory"]["status"] == "supplied_historical_public"
    assert p["inventory"]["counts"] == {"capability_rows": 48, "principle_rows": 15, "objective_rows": 12, "conditional_extensions": 3}
    assert p["inventory"]["sha256"] == hashlib.sha256(canon(d)).hexdigest()
    assert [r["id"] for r in p["inventory"]["rows"]] == [f"inv:cap:{c}{n:02d}" for n, c in ((i, "ABCDEF"[(i - 1) // 8]) for i in range(1, 49))]
    assert all((r["target"], r["association"]) == (None, "UNMAPPED") for r in p["inventory"]["rows"])
    assert all(r["inventory_association"] == "UNMAPPED" and "inventory_association_not_supplied" in r["unresolved"] for r in p["coverage_rows"])


@pytest.mark.parametrize("mutate", [
    lambda d: d["capability_rows"].pop(),
    lambda d: d["capability_rows"].append({"id": "A01"}),
    lambda d: d["capability_rows"].append({"id": "G49"}),
    lambda d: d["capability_rows"][8].update(id="A09"),
    lambda d: d["capability_rows"][0].update(id=1),
    lambda d: d["capability_rows"][0].update(id="inv:cap:A01"),
    lambda d: d["capability_rows"].__setitem__(0, 5),
    lambda d: d["principle_rows"][0].update(id="P16"),
    lambda d: d["principle_rows"].pop(),
    lambda d: d["objective_rows"][0].update(id="1"),
    lambda d: d["objective_rows"][0].update(id="13"),
    lambda d: d["conditional_extensions"][0].update(id="X13"),
    lambda d: d["conditional_extensions"].append({"id": "X12"}),
    lambda d: d.update(schema="hive-public-capability-inventory-v2"),
    lambda d: d.update(as_of="2026-13-01"), lambda d: d.update(as_of="2026-1-1"), lambda d: d.update(as_of=20261206),
    lambda d: d.update(as_of="\uff12\uff10\uff12\uff16-12-06"),
    lambda d: d.update(source_inventory_sha256=d["source_inventory_sha256"].upper()),
    lambda d: d.update(source_inventory_sha256=d["source_inventory_sha256"][:-1]),
    lambda d: d.update(source_inventory_sha256=None),
    lambda d: d.update(capability_rows={}),
])
def test_inventory_mutations_refused(mutate):
    d = inv()
    mutate(d)
    with pytest.raises(K.CoverageError):
        K.reconcile(inventory=d)


@pytest.mark.parametrize("digest", ["A" * 64, "a" * 63, "g" * 64, "", 5, ["a" * 64]], ids=repr)
def test_supplied_inventory_digest_must_be_lowercase_hex64(digest):
    with pytest.raises(K.CoverageError):
        K.reconcile(inventory=inv(), inventory_sha256=digest)


# --------------------------------------------------------------------- registry bookkeeping
def test_absent_vs_empty_snapshot_are_distinct_and_honest():
    assert K.registry_bookkeeping() == {"status": "unknown", "authority": "NONE", "source_sha256": None, "as_of": None,
                                        "capabilities": None, "revocation_count": None, "duplicate_groups": None}
    empty = snap()
    p = K.registry_bookkeeping(empty)
    assert (p["status"], p["authority"], p["capabilities"], p["revocation_count"], p["duplicate_groups"]) == ("supplied_snapshot", "UNVERIFIED", [], 0, [])
    assert p["source_sha256"] == hashlib.sha256(canon(empty)).hexdigest() and p["as_of"] == "2026-12-08"
    reordered = json.loads(json.dumps(empty), object_pairs_hook=lambda kv: dict(reversed(kv)))
    assert K.registry_bookkeeping(reordered)["source_sha256"] == p["source_sha256"]
    assert K.registry_bookkeeping(snap(store="other-store"))["source_sha256"] != p["source_sha256"]


def test_rollback_current_none_and_chain_revocation_literals():
    def one(current, versions, revoked=(), revs=()):
        return K.registry_bookkeeping(snap([cap("alpha", current, versions, revoked)], revs))["capabilities"][0]
    a = one(3, [ver(1), ver(2), ver(3)], revoked=[2])
    assert (a["reported_current_version"], a["reported_unrevoked_current_version"], a["reported_revoked_versions"], a["reported_rollback_candidate"]) == (3, 3, [2], 1)
    a = one(None, [ver(1), ver(2)])            # registry doc: nothing current -> newest unrevoked
    assert (a["reported_current_version"], a["reported_unrevoked_current_version"], a["reported_rollback_candidate"]) == (None, None, 2)
    a = one(3, [ver(1), ver(2), ver(3)], revoked=[3, 2])
    assert (a["reported_unrevoked_current_version"], a["reported_rollback_candidate"]) == (None, 1)
    a = one(1, [ver(1)], revoked=[1])
    assert (a["reported_unrevoked_current_version"], a["reported_rollback_candidate"], a["reported_revoked_versions"]) == (None, None, [1])
    a = one(1, [ver(1)])
    assert a["reported_rollback_candidate"] is None
    a = one(2, [ver(1), ver(2)], revs=[rev(version=1)])
    assert (a["reported_unrevoked_current_version"], a["reported_rollback_candidate"]) == (2, None)
    # A revocation naming a version this snapshot never listed is carried, not invented into a candidate.
    a = one(2, [ver(1), ver(2)], revs=[rev(version=77)])
    assert a["reported_revoked_versions"] == [77] and a["reported_rollback_candidate"] == 1


def test_scoped_body_and_statement_revocation_semantics_literal():
    versions = [ver(1), ver(2, impl_sha256="b" * 64), ver(3, impl_sha256="b" * 64, statement_sha256="c" * 64)]
    def one(*revs, store="mine"):
        return K.registry_bookkeeping(snap([cap("alpha", 3, versions), cap("beta", 3, [ver(1), ver(2, impl_sha256="b" * 64), ver(3, impl_sha256="b" * 64)])],
                                           revs, store=store))["capabilities"]
    # global body revocation: same-body siblings inside the SAME capability only
    alpha, beta = one(rev(version=2, body="b" * 64))
    assert alpha["reported_revoked_versions"] == [2, 3] and beta["reported_revoked_versions"] == []
    # store-scoped body revocation for another Store never applies to this one
    alpha, _ = one(rev(version=2, scope="store", store="elsewhere", body="b" * 64))
    assert alpha["reported_revoked_versions"] == []
    alpha, _ = one(rev(version=2, scope="store", store="mine", body="b" * 64))
    assert alpha["reported_revoked_versions"] == [2, 3]
    # copied statement lineage revokes regardless of Store; same statement in another cap is untouched
    alpha, beta = one(rev(version=9, scope="store", store="elsewhere", statement="c" * 64))
    assert alpha["reported_revoked_versions"] == [3] and beta["reported_revoked_versions"] == []
    # a global revocation's statement digest is not a lineage revocation
    alpha, _ = one(rev(version=9, statement="c" * 64))
    assert alpha["reported_revoked_versions"] == [9]


def test_duplicate_groups_pairs_priority_and_eligibility_exclusion():
    prov = {"repo": "r", "revision": "v1", "tree_sha256": "d" * 64}
    same = "e" * 64
    caps = [cap("gamma", 1, [ver(1, contract_sha256=same)]), cap("alpha", 1, [ver(1, contract_sha256=same)]),
            cap("beta", 1, [ver(1, contract_sha256=same)]),
            cap("delta", 2, [ver(1, contract_sha256="1" * 64), ver(2, provenance=prov, contract_sha256="2" * 64)]),
            cap("eps", 1, [ver(1, provenance=prov, contract_sha256="3" * 64)]),
            cap("zeta", 2, [ver(1, contract_sha256=same), ver(2, contract_sha256="4" * 64)]),   # old version equals: not current
            cap("both", 1, [ver(1, provenance=prov, contract_sha256=same)])]
    p = K.registry_bookkeeping(snap(caps))
    ids = lambda a, b: ["registry:cap:" + a, "registry:cap:" + b]
    got = [(g["cap_ids"], g["match"]) for g in p["duplicate_groups"]]
    want = [(ids("alpha", "beta"), "contract_sha256"), (ids("alpha", "both"), "contract_sha256"), (ids("alpha", "gamma"), "contract_sha256"),
            (ids("beta", "both"), "contract_sha256"), (ids("beta", "gamma"), "contract_sha256"), (ids("both", "gamma"), "contract_sha256"),
            (ids("both", "delta"), "provenance"), (ids("both", "eps"), "provenance"), (ids("delta", "eps"), "provenance")]
    assert sorted(got) == sorted(want) and all(g[0] == sorted(g[0]) for g in got)
    shuffled = K.registry_bookkeeping(snap(list(reversed(caps))))
    assert [(g["cap_ids"], g["match"]) for g in shuffled["duplicate_groups"]] == got      # input order cannot change the report
    assert all(g["authority"] == "UNVERIFIED" for g in p["duplicate_groups"])
    assert not any("zeta" in c for g in p["duplicate_groups"] for c in g["cap_ids"])
    assert [c["cap_id"] for c in p["capabilities"]] == sorted(c["cap_id"] for c in p["capabilities"])
    # A revoked current version is no longer eligible-shaped, so it cannot be a duplicate.
    p = K.registry_bookkeeping(snap(caps[:3], [rev("beta", 1, scope="global")]))
    assert [g["cap_ids"] for g in p["duplicate_groups"]] == [ids("alpha", "gamma")]


@pytest.mark.parametrize("mutate", [
    lambda s: s["capabilities"][0]["versions"][0].update(version=True),
    lambda s: s["capabilities"][0]["versions"][0].update(version=0),
    lambda s: s["capabilities"][0]["versions"][0].update(version=-1),
    lambda s: s["capabilities"][0]["versions"][0].update(version=1000001),
    lambda s: s["capabilities"][0]["versions"][0].update(version=1.0),
    lambda s: s["capabilities"][0]["versions"].append(ver(1)),
    lambda s: s["capabilities"][0]["versions"][0].update(impl_sha256="A" * 64),
    lambda s: s["capabilities"][0]["versions"][0].update(contract_sha256="a" * 63),
    lambda s: s["capabilities"][0]["versions"][0].update(statement_sha256=None),
    lambda s: s["capabilities"][0].update(current_version=True),
    lambda s: s["capabilities"][0].update(current_version=2.0),
    lambda s: s["capabilities"][0].update(current_version=2),
    lambda s: s["capabilities"][0].update(chain_revoked_versions=[True]),
    lambda s: s["capabilities"][0].update(chain_revoked_versions=[1, 1]),
    lambda s: s["capabilities"][0].update(chain_revoked_versions=None),
    lambda s: s["capabilities"][0].update(cap_id="alpha"),
    lambda s: s["capabilities"][0].update(cap_id="registry:cap:"),
    lambda s: s["capabilities"][0].update(cap_id="registry:cap:a b"),
    lambda s: s["capabilities"][0].update(cap_id="registry:cap:" + "a" * 97),
    lambda s: s["capabilities"][0].update(cap_id="registry:cap:sk-" + "A" * 12),
    lambda s: s["capabilities"][0].update(cap_id="registry:cap:C:/Users/" + PATHMARK),
    lambda s: s["capabilities"].append(copy.deepcopy(s["capabilities"][0])),
    lambda s: s["capabilities"][0].update(versions=[ver(i) for i in range(1, 130)]),
    lambda s: s.update(capabilities=[cap(f"c{i}", None, []) for i in range(513)]),
    lambda s: s["capabilities"][0]["versions"][0].update(provenance={"repo": "r", "revision": "v"}),
    lambda s: s["capabilities"][0]["versions"][0].update(provenance={"repo": "", "revision": "v", "tree_sha256": "a" * 64}),
    lambda s: s["capabilities"][0]["versions"][0].update(provenance={"repo": "r" * 513, "revision": "v", "tree_sha256": "a" * 64}),
    lambda s: s["capabilities"][0]["versions"][0].update(provenance={"repo": "r", "revision": "v", "tree_sha256": "A" * 64}),
    lambda s: s["capabilities"][0]["versions"][0].update(provenance={"repo": "r", "revision": None, "tree_sha256": "a" * 64}),
    lambda s: s["revocations"].append(rev(version=True)),
    lambda s: s["revocations"].append(rev(version=0)),
    lambda s: s["revocations"].append(rev(scope="Global")),
    lambda s: s["revocations"].append(rev(scope="global", store="mine")),
    lambda s: s["revocations"].append(rev(scope="store", store=None)),
    lambda s: s["revocations"].append(rev(scope="store", store="a b")),
    lambda s: s["revocations"].append(rev(body="xyz")),
    lambda s: s["revocations"].append(rev(statement="A" * 64)),
    lambda s: s["revocations"].append(rev("unknown")),
    lambda s: s["revocations"].extend([rev(), rev()]),
    lambda s: s["revocations"].append({**rev(), "reason": "x"}),
    lambda s: s.update(revocations=[rev(version=i + 1) for i in range(2049)]),
    lambda s: s.update(store_id=""), lambda s: s.update(store_id="a/b"), lambda s: s.update(store_id="../x"),
    lambda s: s.update(store_id="a" * 97), lambda s: s.update(store_id=None),
    lambda s: s.update(as_of="2026-02-30"), lambda s: s.update(as_of="2026-12-8"), lambda s: s.update(as_of=None),
    lambda s: s.update(schema="hive-pantheon-registry-snapshot-v2"),
    lambda s: s.update(capabilities={}), lambda s: s.update(revocations=None), lambda s: s.pop("revocations"),
])
def test_malformed_snapshot_refused(mutate):
    s = snap([cap("alpha", 1, [ver(1)])])
    mutate(s)
    with pytest.raises(K.CoverageError):
        K.registry_bookkeeping(s)


def test_snapshot_identity_boundaries_accepted_and_private_values_never_exported():
    prov = {"repo": "C:/Users/" + PATHMARK + "/repo", "revision": "token=" + SECRET, "tree_sha256": "f" * 64}
    s = snap([cap("a" * 96, 1, [ver(1, provenance=prov)]), cap("sk-" + "A" * 11, None, [])], store="store-" + SECRET)
    before = copy.deepcopy(s)
    p = K.registry_bookkeeping(s)
    assert s == before and len(p["capabilities"]) == 2
    dumped = json.dumps(p)
    for leak in (SECRET, PATHMARK, "store-", "f" * 64, "1" * 64):
        assert leak not in dumped


# --------------------------------------------------------------------- bounded JSON files
def test_read_json_bounds_bom_and_digest(tmp_path):
    exact = tmp_path / "exact.json"
    body = b'{"k":"' + b"a" * (K.MAX_BYTES - 8) + b'"}'
    assert len(body) == K.MAX_BYTES
    exact.write_bytes(body)
    data, sha = K.read_json(exact)
    assert sha == hashlib.sha256(body).hexdigest() and len(data["k"]) == K.MAX_BYTES - 8
    over = tmp_path / "over.json"
    over.write_bytes(body + b" ")
    bom = tmp_path / "bom.json"
    payload = b"\xef\xbb\xbf" + PUBLIC.read_bytes()
    bom.write_bytes(payload)
    assert K.read_json(bom)[1] == hashlib.sha256(payload).hexdigest() and K.read_json(bom)[0] == inv()
    for name, content in {"over": body + b" ", "deep": b"[" * 60 + b"]" * 60, "dupnest": b'{"a":{"b":1,"b":2}}',
                          "inf": b'{"a": Infinity}', "ninf": b'{"a": -Infinity}', "big": b'{"a": 1e999}',
                          "latin": b'{"a": "\xe9"}', "utf16": b"\xff\xfe{}", "empty": b"", "nul": b'{"a":"\x00"}\x00',
                          "trail": b"{} {}", "bigint": b'{"a": ' + b"9" * 5000 + b"}"}.items():
        f = tmp_path / f"{name}.json"
        f.write_bytes(content)
        with pytest.raises(K.CoverageError):
            K.read_json(f)
    with pytest.raises(K.CoverageError):
        K.read_json(tmp_path)
    with pytest.raises(K.CoverageError):
        K.read_json("bad\x00name.json")
    lone = tmp_path / "lone.json"
    lone.write_bytes(b'{"schema": "\\ud800", "authority_ref": "\\ud800"}')
    data = K.read_json(lone)[0]
    for call in (lambda: K.reconcile(links=data), lambda: K.registry_bookkeeping(data), lambda: K.reconcile(inventory=data)):
        with pytest.raises(K.CoverageError):
            call()
    link = tmp_path / "symlink.json"
    try:
        os.symlink(exact, link)
    except (OSError, NotImplementedError):
        return
    with pytest.raises(K.CoverageError):
        K.read_json(link)


# --------------------------------------------------------------------- static purity
def test_module_static_purity_and_constant_error_messages():
    source = (ROOT / "src/hive/pantheon_coverage.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(("." * node.level) + (node.module or "") + ":" + ",".join(a.name for a in node.names))
    forbidden = {"socket", "subprocess", "sqlite3", "urllib", "http", "requests", "shutil", "tempfile", "glob", "os", "ctypes", "multiprocessing"}
    assert not forbidden & {i.split(":")[0] for i in imported}
    assert not any(i.startswith(".") and ("storage" in i or "capability_registry" in i or "selection" in i or "runtime" in i) for i in imported)
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not attrs & {"write_text", "write_bytes", "mkdir", "unlink", "rename", "replace", "touch", "glob", "rglob", "iterdir",
                        "scandir", "listdir", "walk", "connect", "Popen", "system", "rmtree", "chmod", "symlink_to", "write"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "open":
            assert [a.value for a in node.args if isinstance(a, ast.Constant)] == ["rb"]
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "open":
            raise AssertionError("bare open() in coverage module")
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_need":
            assert isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "CoverageError":
            # `_need` itself re-raises its own (constant-checked) reason argument.
            assert all(isinstance(a, ast.Constant) or (isinstance(a, ast.Name) and a.id == "reason") for a in node.args)


def test_cli_surface_exposes_only_three_explicit_inputs_and_no_store_option():
    import argparse
    parser = K.add_arguments(argparse.ArgumentParser())
    assert {a.dest for a in parser._actions} == {"help", "inventory", "mapping", "registry_snapshot"}
    assert not any("store" in o and o != "--registry-snapshot" for a in parser._actions for o in a.option_strings)


# --------------------------------------------------------------------- fresh CLI process
def snapshot_tree(base):
    out = {}
    for p in sorted([base, *base.rglob("*")]):
        st = p.stat()
        out[p.relative_to(base.parent).as_posix()] = (p.is_dir(), None if p.is_dir() else st.st_size, st.st_mtime_ns,
                                                      None if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def make_store(base):
    import sqlite3
    store = base / "store"
    (store / "artifacts").mkdir(parents=True)
    db = sqlite3.connect(store / "hive.sqlite3")
    db.execute("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT)")
    db.execute("INSERT INTO kv VALUES ('capability_registry.chain.registry:cap:alpha', 'sentinel')")
    db.commit()
    db.close()
    for name, content in {"hive.sqlite3-wal": b"wal-sentinel", "hive.sqlite3-shm": b"shm-sentinel", "hive.sqlite3-journal": b"journal-sentinel",
                          "STOP": b"stop-sentinel", "artifacts/a.json": b'{"x":1}'}.items():
        (store / name).write_bytes(content)
    old = 1_000_000_000
    for p in [*store.rglob("*"), store]:
        os.utime(p, (old, old))
    return store


def test_fresh_cli_is_read_only_for_existing_missing_and_default_store(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    store = make_store(tmp_path)
    store_before, cwd_before = snapshot_tree(store), sorted(p.name for p in cwd.iterdir())
    mapping, registry = cwd / "m.json", cwd / "r.json"
    mapping.write_text(json.dumps(links(inventory_links=[{"source": "inv:cap:C20", "target": "hive:cap:C03"}],
                                        registry_links=[{"model_id": model_ids()[0], "cap_id": "registry:cap:alpha"}])))
    registry.write_text(json.dumps(snap([cap("alpha", 1, [ver(1)])])))
    cwd_before = sorted(p.name for p in cwd.iterdir())
    outputs = []
    for args in ((), ("--inventory", PUBLIC), ("--inventory", PUBLIC, "--mapping", mapping, "--registry-snapshot", registry)):
        for prefix in (("--store", store), ("--store", tmp_path / "absent" / "deep"), ()):
            p = run(cwd, *prefix, "pantheon", "coverage", *args)
            assert p.returncode == 0 and p.stderr == "", p.stderr
            outputs.append((args, json.loads(p.stdout)))
        p = run(cwd, *args, module="hive.pantheon_coverage")
        assert p.returncode == 0 and p.stderr == ""
        outputs.append((args, json.loads(p.stdout)))
    for args, out in outputs:
        assert len(out["coverage_rows"]) == 37 and out["authority"] == "NONE"
    assert len({json.dumps(o, sort_keys=True) for a, o in outputs if len(a) == 0}) == 1
    assert len({json.dumps(o, sort_keys=True) for a, o in outputs if len(a) == 2}) == 1
    assert snapshot_tree(store) == store_before
    assert sorted(p.name for p in cwd.iterdir()) == cwd_before and not (cwd / ".hive").exists()
    assert not (tmp_path / "absent").exists()
    # Not a Store command: neither a command-local --store nor --registry-store is accepted.
    for extra in (("--store", store), ("--registry-store", store)):
        p = run(cwd, "pantheon", "coverage", *extra)
        assert p.returncode == 2 and p.stdout == ""
    assert snapshot_tree(store) == store_before and not (cwd / ".hive").exists()


def test_cli_matches_api_with_exact_file_digest_and_bom(tmp_path):
    bom = tmp_path / "inventory-bom.json"
    payload = b"\xef\xbb\xbf" + PUBLIC.read_bytes()
    bom.write_bytes(payload)
    mapping = tmp_path / "links.json"
    mapping.write_text(json.dumps(links(inventory_links=[{"source": "inv:cap:A01", "target": "hive:sys:SYS02"}])), encoding="utf-8")
    p = run(tmp_path, "pantheon", "coverage", "--inventory", bom, "--mapping", mapping)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["inventory"]["sha256"] == hashlib.sha256(payload).hexdigest()
    api = K.reconcile(inventory=inv(), inventory_sha256=hashlib.sha256(payload).hexdigest(),
                      links=json.loads(mapping.read_text(encoding="utf-8")))
    assert out == json.loads(json.dumps(api))
    assert next(r for r in out["coverage_rows"] if r["id"] == "hive:sys:SYS02")["inventory_refs"] == ["inv:cap:A01"]


AUDIT = r'''
import json, os, sys
events = []
WATCH = {"sqlite3.connect", "socket.connect", "socket.getaddrinfo", "socket.bind", "subprocess.Popen", "os.system", "os.exec",
         "os.spawn", "os.posix_spawn", "os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.truncate", "os.chmod", "os.scandir",
         "os.listdir", "shutil.copyfile", "shutil.rmtree", "shutil.move", "glob.glob", "ctypes.dlopen"}
def hook(event, args):
    if event in WATCH:
        events.append([event, [str(a) for a in args]])
    elif event == "open":
        events.append(["open", [str(args[0]), args[1] if isinstance(args[1], str) else None, args[2]]])
sys.addaudithook(hook)
from hive import cli
rc = cli.main(sys.argv[1:])
sys.stdout.flush()
sys.stderr.write("\n@@AUDIT@@" + json.dumps(events) + "\n")
sys.exit(rc)
'''


def test_audit_hook_shows_no_store_sqlite_network_process_scan_or_write(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    store = make_store(tmp_path)
    harness = tmp_path / "audit_harness.py"
    harness.write_text(AUDIT, encoding="utf-8")
    p = subprocess.run([sys.executable, "-B", str(harness), "--store", str(store), "pantheon", "coverage", "--inventory", str(PUBLIC)],
                       cwd=cwd, env=env(), capture_output=True, text=True, timeout=90)
    assert p.returncode == 0
    events = json.loads(p.stderr.split("@@AUDIT@@")[1])
    assert len(json.loads(p.stdout)["coverage_rows"]) == 37
    watched = [e for e in events if e[0] != "open"]
    assert not [e for e in watched if e[0] not in ("os.listdir", "os.scandir")], watched
    scratch = str(tmp_path).lower()
    assert not [e for e in watched if scratch in e[1][0].lower()]
    writeish = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
    opens = [e[1] for e in events if e[0] == "open"]
    assert opens
    for path, mode, flags in opens:
        assert not (mode and set(mode) & set("wax+")), (path, mode)
        assert not (isinstance(flags, int) and flags & writeish), (path, flags)
        assert str(store).lower() not in path.lower() and ".hive" not in path.lower()
    data_reads = {Path(p).resolve() for p, _, _ in opens if os.path.isabs(p) and not p.lower().endswith((".py", ".pyc", ".pyd", ".dll"))}
    allowed_root = CONFIGS.resolve()
    assert all(r == PUBLIC.resolve() or allowed_root in r.parents for r in data_reads), data_reads


@pytest.mark.parametrize("flag,name,content", [
    ("--mapping", "bad-syntax", '{"a": ' + SECRET + '}'),
    ("--mapping", "dup", '{"password=' + SECRET + '": 1, "password=' + SECRET + '": 2}'),
    ("--mapping", "nan", '{"' + SECRET + '": NaN}'),
    ("--mapping", "schema", json.dumps({"schema": SECRET})),
    ("--mapping", "cred-ref", json.dumps(links(authority_ref="note:token=" + SECRET))),
    ("--mapping", "extra", json.dumps({**links(), SECRET: True})),
    ("--mapping", "target", json.dumps(links(inventory_links=[{"source": "inv:cap:A01", "target": "C:/Users/" + PATHMARK + "/" + SECRET}]))),
    ("--registry-snapshot", "snapshot", json.dumps({"schema": SCHEMA_SNAP, SECRET: 1})),
    ("--registry-snapshot", "capid", json.dumps(snap([cap("C:/Users/" + PATHMARK + "/" + SECRET, 1, [ver(1)])]))),
    ("--registry-snapshot", "store", json.dumps(snap(store="C:/Users/" + PATHMARK + "/" + SECRET))),
    ("--inventory", "inventory", json.dumps({"schema": "token=" + SECRET})),
])
def test_cli_error_paths_do_not_echo_paths_or_secrets(tmp_path, flag, name, content):
    private = tmp_path / (PATHMARK + "-dir")
    private.mkdir()
    f = private / (name + "-" + SECRET + ".json")
    f.write_bytes(content.encode("utf-8"))
    cases = [("hive", ("pantheon", "coverage", flag, f)), ("hive.pantheon_coverage", (flag, f))]
    for module, args in cases:
        p = run(tmp_path, *args, module=module)
        assert p.returncode == 2 and p.stdout == "", (module, p.stdout[:200])
        assert len(p.stderr.strip().splitlines()) == 1 and "Traceback" not in p.stderr
        assert json.loads(p.stderr)["error"].startswith("CoverageError")
        for leak in (SECRET, PATHMARK, private.name, str(tmp_path), tmp_path.name):
            assert leak not in p.stderr, (module, leak)
    assert sorted(x.name for x in tmp_path.iterdir()) == [private.name] and sorted(x.name for x in private.iterdir()) == [f.name]


def test_cli_unreadable_inputs_refused_without_path_echo(tmp_path, capsys):
    private = tmp_path / (PATHMARK + "-dir")
    private.mkdir()
    big = private / ("big-" + SECRET + ".json")
    big.write_bytes(b'{"k":"' + b"a" * K.MAX_BYTES + b'"}')
    bad = private / "bad-utf8.json"
    bad.write_bytes(b'\xff\xfe {"' + SECRET.encode() + b'":1}')
    targets = (private, private / ("missing-" + SECRET + ".json"), big, bad)
    for target in targets:
        for flag in ("--inventory", "--mapping", "--registry-snapshot"):
            assert K.main([flag, str(target)]) == 2
            seen = capsys.readouterr()
            assert seen.out == "" and len(seen.err.strip().splitlines()) == 1
            for leak in (SECRET, PATHMARK, str(tmp_path), tmp_path.name):
                assert leak not in seen.err, (flag, target.name, leak)
    for target in targets:
        p = run(tmp_path, "pantheon", "coverage", "--mapping", target)
        assert p.returncode == 2 and p.stdout == "" and "Traceback" not in p.stderr
        for leak in (SECRET, PATHMARK, str(tmp_path), tmp_path.name):
            assert leak not in p.stderr, (target.name, leak)


# --------------------------------------------------------------------- installed-resource lookup (simulated wheel layout)
def test_installed_layout_lookup_ignores_cwd_decoys_and_matches_source(tmp_path):
    site = tmp_path / "site"
    shutil.copytree(ROOT / "src/hive", site / "hive", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    data = site / "hive" / "_data"
    data.mkdir()
    for name in ("slots.yaml", "pantheon-capabilities.yaml", "pantheon-verifiers.yaml", "pantheon-model-catalog.json",
                 "agent_context_policy.yaml", "capability_types.json"):
        if (CONFIGS / name).is_file():
            shutil.copy2(CONFIGS / name, data / name)
    for name in ("theme-packs", "pantheon-example", "pantheon-operator-example", "pantheon-trial-example", "pantheon-fixtures"):
        if (CONFIGS / name).is_dir():
            shutil.copytree(CONFIGS / name, data / name)
    cwd = tmp_path / "elsewhere"
    (cwd / "configs" / "pantheon-fixtures").mkdir(parents=True)
    (cwd / "configs" / "pantheon-model-catalog.json").write_text("{}", encoding="utf-8")
    (cwd / "configs" / "pantheon-capabilities.yaml").write_text("not: valid", encoding="utf-8")
    (cwd / "configs" / "pantheon-fixtures" / "pantheon.arith.json").write_text("[]", encoding="utf-8")
    installed_env = env(PYTHONPATH=str(site))
    probe = subprocess.run([sys.executable, "-B", "-c", "import hive.resources as r, hive; print(r._SOURCE_LAYOUT, hive.__file__)"],
                           cwd=cwd, env=installed_env, capture_output=True, text=True, timeout=60)
    assert probe.stdout.split()[0] == "False" and str(site) in probe.stdout
    inst = run(cwd, "pantheon", "coverage", environ=installed_env)
    src = run(cwd, "pantheon", "coverage")
    assert inst.returncode == src.returncode == 0, inst.stderr
    assert inst.stdout == src.stdout
    # A missing packaged fixture directory is a clean refusal, not a traceback or a fall-through to cwd.
    shutil.move(str(data / "pantheon-fixtures"), str(tmp_path / "parked"))
    p = run(cwd, "pantheon", "coverage", environ=installed_env)
    assert p.returncode == 2 and p.stdout == "" and "Traceback" not in p.stderr
    assert str(tmp_path) not in p.stderr
