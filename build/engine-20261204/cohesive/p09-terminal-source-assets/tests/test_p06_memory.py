"""P06 versioned claims: exact-extract support, mirror dedup, supersession, CAS and caller-verified refusal."""
from contextlib import closing

import pytest

from hive import memory_store as MS
from hive.memory_store import MemoryStore
from hive.research_tools import read_source
from hive.storage import Store


def _evidence(s, root, name, text, question="Which font file does the stylesheet use?"):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")
    record = read_source(name, root, question)
    return s.put_artifact(record), record


def test_extract_supported_mirror_counted_once_and_interpretation_stays_working(tmp_path):
    css = "@font-face{font-family:V;src:url(vt323.ttf)}"
    with closing(Store(tmp_path / "s")) as s:
        a, ra = _evidence(s, tmp_path / "in", "gala.css", css)
        b, rb = _evidence(s, tmp_path / "in", ".research/mirror.css", css)
        ev = {a: ra, b: rb}
        sup = [{"evidence_ref": a, "passage_id": ra["supporting_passages"][0]["passage_id"]},
               {"evidence_ref": b, "passage_id": rb["supporting_passages"][0]["passage_id"]}]
        head = MS.claim_version(s, assertion="src:url(vt323.ttf)", basis="extract", supports=sup, evidence_by_ref=ev)
        v = s.read_artifact(head["current_ref"])
        assert head["status"] == "source_supported" and v["confidence"]["support_groups"] == 1
        assert v["confidence"]["independence"] == "not_established" and len(v["supports"]) == 2
        # identical content is an idempotent no-op
        assert MS.claim_version(s, assertion="src:url(vt323.ttf)", basis="extract", supports=sup, evidence_by_ref=ev)["version"] == 1
        # a valid citation does not certify arbitrary text
        loose = MS.claim_version(s, assertion="The site ships every font it needs", basis="extract", supports=sup[:1], evidence_by_ref=ev)
        assert loose["status"] == "working"
        interp = MS.claim_version(s, assertion="The page depends on vt323.ttf", basis="interpretation", supports=sup[:1], evidence_by_ref=ev)
        assert interp["status"] == "working"
        assert s.read_artifact(interp["current_ref"])["confidence"]["level"] == "interpretation_unreviewed"
        with pytest.raises(ValueError):   # forged passage id
            MS.claim_version(s, assertion="x", basis="extract", supports=[{"evidence_ref": a, "passage_id": "ps-0000"}], evidence_by_ref=ev)
        with pytest.raises(ValueError):   # evidence not in the fetched set
            MS.claim_version(s, assertion="x", basis="extract", supports=[{"evidence_ref": "artifacts/" + "0" * 64 + ".json", "passage_id": "p"}], evidence_by_ref=ev)
        mem = MemoryStore(s)
        with pytest.raises(ValueError):   # caller verified flag alone
            mem.store_verified(key="c1", value=1, source="t", provenance={"kind": "claim", "origin_id": "x"})
        with pytest.raises(ValueError):
            mem.store_verified(key="c2", value=1, source="t", provenance={"kind": "claim", "origin_id": "x", "version_ref": interp["current_ref"]})
        proof = {"kind": "claim", "origin_id": head["claim_id"], "version_ref": head["current_ref"]}
        with pytest.raises(ValueError, match="value and provenance"):
            mem.store_verified(key="forged", value="All dependencies are installed", source="t", provenance=proof)
        with pytest.raises(ValueError):
            mem.store_verified(key="wrong-kind", value=v, source="t", provenance={**proof, "kind": "skill"})
        assert mem.store_verified(key="c3", value=v["assertion"], source="t", provenance=proof)
        mem.store_verified(key="c4", value=1, source="t", verified=False, provenance={"kind": "claim", "origin_id": "x"})   # unverified stays allowed


def test_correction_supersedes_keeps_history_and_cas(tmp_path):
    with closing(Store(tmp_path / "s")) as s:
        a, ra = _evidence(s, tmp_path / "v1", "gala.css", "@font-face{src:url(vt323.ttf)}")
        head = MS.claim_version(s, assertion="src:url(vt323.ttf)", basis="extract", evidence_by_ref={a: ra},
                                supports=[{"evidence_ref": a, "passage_id": ra["supporting_passages"][0]["passage_id"]}])
        cid = head["claim_id"]
        b, rb = _evidence(s, tmp_path / "v2", "gala.css", "@font-face{src:url(vt323-2026.ttf)}")
        stale = MS.refresh_claim(s, cid, {b: rb})
        assert stale["version"] == 2 and stale["status"] == "unsupported_at_revision"
        assert s.read_artifact(stale["current_ref"])["contrary_or_refreshed_evidence"] == [b]
        assert MS.refresh_claim(s, cid, {b: rb})["version"] == 2   # idempotent refresh
        with pytest.raises(MS.StaleVersion):
            MS.claim_version(s, claim_id=cid, expected_version=1, assertion="src:url(vt323-2026.ttf)", basis="extract",
                             evidence_by_ref={b: rb}, supports=[{"evidence_ref": b, "passage_id": rb["supporting_passages"][0]["passage_id"]}])
        fixed = MS.claim_version(s, claim_id=cid, expected_version=2, assertion="src:url(vt323-2026.ttf)", basis="extract",
                                 evidence_by_ref={b: rb}, supports=[{"evidence_ref": b, "passage_id": rb["supporting_passages"][0]["passage_id"]}])
        assert fixed["version"] == 3 and fixed["status"] == "source_supported" and len(fixed["versions"]) == 3
        v3 = s.read_artifact(fixed["current_ref"])
        assert v3["supersedes"] == stale["current_ref"] and s.read_artifact(head["current_ref"])["assertion"] == "src:url(vt323.ttf)"
    with closing(Store(tmp_path / "s")) as s:   # restart: compact retrieval with expandable history
        got = MS.retrieve(s, source="gala.css")
        assert [c["version"] for c in got["claims"]] == [3] and len(got["claims"][0]["history"]) == 2
        assert got["claims"][0]["assertion"] == "src:url(vt323-2026.ttf)"
