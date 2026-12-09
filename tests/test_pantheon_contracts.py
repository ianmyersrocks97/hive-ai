"""Offline contract regressions; authenticated authority is simulated explicitly."""
import copy
import hashlib

import pytest
import yaml

from hive.pantheon_contracts import (
    ACTIVITIES, MARKERS, MODES, READINESS, AuthorityContext, ContractError,
    gate_effect, load_capabilities, qualification_fingerprint, qualified_reference,
    risk_for_operation, run_fingerprint, validate_claim, validate_recipe,
    validate_task_contract,
)


def node(name="calculate", kind="calculator", **extra):
    result = {"id": name, "operator": f"operator:{name}@v1", "operator_kind": kind,
              "inputs": {"in": "schema:number@v1"}, "outputs": {"out": "schema:number@v1"}}
    if kind in ("generative_model", "classifier", "encoder", "ranker"):
        result["member_config"] = {"base": "artifact:base@v1", "adapter": None, "steering": None}
    result.update(extra)
    return result


def recipe():
    return {"template": "hive:rcp:RCP01", "nodes": [node()], "edges": [], "combine": "NONE",
            "verifier": "verifier:arithmetic@v1", "context_policy": {"max_tokens": 128}}


def edge(source, target, **extra):
    return {"source": source, "source_port": "out", "target": target, "target_port": "in", "kind": "data", **extra}


def scope():
    return {"family": "hive:family:numeric@v1", "fixture_version": "fixture:arithmetic@v1",
            "acceptance_version": "acceptance:arithmetic@v1", "regime": {"mode": "duty", "profile": "profile.cpu"}}


def task():
    return {"task_id": "task:sum", "task_rev": 1, "objective": "Compute the sum",
            "family": "hive:family:numeric@v1", "capability_ids": ["hive:cap:C02"],
            "mode": "duty", "activity": "PRACTICE", "constraints": {},
            "acceptance": {"checker": "verifier:arithmetic@v1"}, "risk": "R0", "budget": {"spend": 0}}


def claim(text="café", **extra):
    data = text.encode("utf-8")
    result = {"claim_id": "claim:one", "artifact_id": "artifact:text", "artifact_revision": 1,
              "artifact_digest": hashlib.sha256(data).hexdigest(),
              "span": {"unit": "utf8_byte", "start": 0, "end_exclusive": len(data)},
              "origin": {"kind": "generated"}, "derivation": {"kind": "hypothesis", "premise_claim_ids": []},
              "scope": {"field": "answer"}, "evidence_ids": []}
    result.update(extra)
    return result, data


def receipt(identifier="receipt:verdict", kind="verdict", subject="claim:one", issuer="slot:position:S05", **extra):
    return {"id": identifier, "kind": kind, "subject": subject, "issuer": issuer,
            "scope": {"field": "answer"}, "status": "active", "evidence_ids": ["evidence:check"], **extra}


def verified_claim(**receipt_changes):
    c, data = claim()
    c["evidence_ids"] = ["evidence:check"]
    c["verification"] = {"verdict_id": "receipt:verdict"}
    r = receipt(artifact_digest=c["artifact_digest"], producer_lineage="lineage:producer",
                evaluator_lineage="lineage:checker", method="exact_scoped", outcome="accepted")
    r.update(receipt_changes)
    return c, data, r


def context(*receipts):
    records = {r["id"]: r for r in receipts}
    return AuthorityContext(records.get)


@pytest.mark.parametrize("field,value", [("artifact_id", "artifact:other"), ("artifact_revision", 2)])
def test_verdict_pinned_artifact_identity_cannot_be_relabelled(field, value):
    c, data, r = verified_claim()
    r.update(artifact_id=c["artifact_id"], artifact_revision=c["artifact_revision"])
    assert "VER" in validate_claim(c, artifact_bytes=data, authority=context(r))["markers"]
    c[field] = value
    with pytest.raises(ContractError, match=f"verdict {field} mismatch"):
        validate_claim(c, artifact_bytes=data, authority=context(r))


def test_catalog_has_all_stable_seed_ids_and_no_measurements():
    catalog = load_capabilities()
    assert [len(catalog[g]) for g in ("capabilities", "system_areas", "templates", "families")] == [26, 11, 10, 10]
    assert all(row["readiness"] == "UNKNOWN" for g in ("capabilities", "system_areas", "templates", "families") for row in catalog[g])
    assert MARKERS == ("OBS", "VER", "MEM", "INF", "HYP", "SIM", "DRM", "DIS", "UNK", "REF")
    assert "UNKNOWN" in READINESS and "dream" in MODES and "EXPERIMENT" in ACTIVITIES


def test_catalog_rejects_duplicate_and_bare_ids(tmp_path):
    catalog = load_capabilities()
    catalog["capabilities"][0]["id"] = "C01"
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(catalog), encoding="utf-8")
    with pytest.raises(ContractError): load_capabilities(path)
    catalog["capabilities"][0]["id"] = "hive:cap:C02"
    path.write_text(yaml.safe_dump(catalog), encoding="utf-8")
    with pytest.raises(ContractError): load_capabilities(path)


@pytest.mark.parametrize("bare", ["S01", "D01", "P01", "X01", "C02", "RCP01"])
def test_namespace_collisions_cannot_join(bare):
    with pytest.raises(ContractError): qualified_reference(bare)


def test_task_validation_is_detached_and_preserves_zero_budget():
    original = task()
    validated = validate_task_contract(original)
    validated["constraints"]["x"] = 1
    assert original["constraints"] == {} and validated["budget"]["spend"] == 0
    with pytest.raises(ContractError): validate_task_contract({**original, "task_rev": True})
    with pytest.raises(ContractError): validate_task_contract({**original, "family": "numeric@v1"})
    with pytest.raises(ContractError): validate_task_contract({**original, "authorised": True})


def test_dream_requires_experiment_and_training_has_no_consumer_binding():
    with pytest.raises(ContractError): validate_task_contract({**task(), "mode": "dream"})
    assert validate_task_contract({**task(), "mode": "dream", "activity": "EXPERIMENT"})["mode"] == "dream"
    with pytest.raises(ContractError): validate_task_contract({**task(), "mode": "training", "slot": "slot:domain:D06"})


def test_zero_model_rules_recipe_and_content_address():
    r = recipe()
    r["nodes"][0]["member_config"] = {"base": None, "adapter": None, "steering": None}
    result = validate_recipe(r)
    assert result["topology_class"] == "RULES" and len(result["recipe_id"]) == 64
    assert validate_recipe(result) == result
    with pytest.raises(ContractError): validate_recipe({**result, "combine": "changed"})


def test_graph_canonical_order_and_display_labels_are_not_new_recipes():
    r = recipe()
    r["nodes"] = [node("z"), node("a")]
    r["edges"] = [edge("a", "z")]
    first = validate_recipe(r)
    r["nodes"].reverse()
    r["nodes"][0]["member_label"] = "Display only"
    assert validate_recipe(r)["recipe_id"] == first["recipe_id"]
    assert [n["id"] for n in first["nodes"]] == ["a", "z"]


@pytest.mark.parametrize("failure", ["cycle", "unknown_node", "unknown_port", "schema", "duplicate", "adapter", "nonfinite"])
def test_invalid_dags_and_member_compatibility_are_rejected(failure):
    r = recipe()
    r["nodes"] = [node("a"), node("b")]
    r["edges"] = [edge("a", "b")]
    if failure == "cycle": r["edges"].append(edge("b", "a"))
    if failure == "unknown_node": r["edges"][0]["target"] = "missing"
    if failure == "unknown_port": r["edges"][0]["target_port"] = "missing"
    if failure == "schema": r["nodes"][1]["inputs"]["in"] = "schema:text@v1"
    if failure == "duplicate": r["nodes"].append(node("a"))
    if failure == "adapter": r["nodes"][0] = node("a", "generative_model", member_config={"base": "artifact:base@v1", "adapter": "adapter:other@v1", "adapter_base": "artifact:wrong@v1"})
    if failure == "nonfinite": r["nodes"][0]["settings"] = {"temperature": float("nan")}
    with pytest.raises(ContractError): validate_recipe(r)


def test_derived_solo_chorus_panel_and_nested_topologies():
    r = recipe()
    r["template"] = None
    r["nodes"] = [node("model", "generative_model")]
    assert validate_recipe(r)["topology_class"] == "SOLO"
    r["nodes"].append(node("other", "generative_model")); r["combine"] = "check_each"
    assert validate_recipe(r)["topology_class"] == "CHORUS"
    r["combine"] = "by_answer_type"
    r["nodes"].append(node("dispatch", member_role="dispatcher"))
    r["edges"] = [edge("dispatch", "model", condition="arithmetic"), edge("dispatch", "other", condition="algebra")]
    assert validate_recipe(r)["topology_class"] == "PANEL"
    r["nodes"][0]["child_recipe"] = recipe()
    assert validate_recipe(r)["topology_class"] == "NESTED"


def test_binding_calls_slot_authority_and_dream_never_binds():
    r = recipe()
    r["binding"] = {"slot": "slot:position:S02", "family": "hive:family:numeric@v1", "activity": "PRACTICE", "regime": {"mode": "duty"}}
    calls = []
    def admit(slot_id, validated, *, authority_part):
        calls.append((slot_id, validated["topology_class"], authority_part))
        if validated["topology_class"] != "RULES": raise ValueError("locked")
        return validated
    validate_recipe(r, slot_admitter=admit)
    assert calls == [("slot:position:S02", "RULES", True)]
    r["nodes"] = [node("model", "generative_model")]
    with pytest.raises(ContractError): validate_recipe(r, slot_admitter=admit)
    r["binding"]["regime"]["mode"] = "dream"
    with pytest.raises(ContractError): validate_recipe(r, slot_admitter=admit)


def test_real_registry_accepts_deterministic_locked_recipe_and_rejects_model():
    r = recipe()
    r["binding"] = {"slot": "slot:position:S02", "family": "hive:family:numeric@v1", "activity": "PRACTICE", "regime": {"mode": "duty"}}
    assert validate_recipe(r)["topology_class"] == "RULES"
    r["template"] = "hive:rcp:RCP05"
    r["nodes"] = [node("model", "generative_model")]
    with pytest.raises(ContractError): validate_recipe(r)
    r["binding"]["slot"] = "slot:position:S05"
    assert validate_recipe(r, authority_part=False)["topology_class"] == "SOLO"
    with pytest.raises(ContractError): validate_recipe(r, authority_part=True)


def test_material_configuration_changes_qualification_inputs_change_run_only():
    r, s = recipe(), scope()
    q = qualification_fingerprint(r, s)
    assert run_fingerprint(r, s, inputs={"n": 1}) != run_fingerprint(r, s, inputs={"n": 2})
    assert qualification_fingerprint(r, s) == q
    for key in ("runtime", "driver", "tool_schemas", "verifier", "fixture_version", "acceptance_version"):
        assert qualification_fingerprint(r, {**s, key: f"changed:{key}@v2"}) != q
    r["nodes"][0]["operator"] = "operator:calculate@v2"
    assert qualification_fingerprint(r, s) != q
    with pytest.raises(ContractError): qualification_fingerprint(r, {**s, "inputs": {}})


def test_utf8_span_and_invocation_specific_token_view():
    c, data = claim()
    assert validate_claim(c, artifact_bytes=data)["markers"] == ["HYP"]
    c["span"]["end_exclusive"] = 4
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data)
    c["span"]["end_exclusive"] = len(data)
    c["artifact_digest"] = "0" * 64
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data)


def test_observation_source_time_and_quality_bind_to_the_actual_receipt():
    origin = {"kind": "observed", "receipt_id": "receipt:observation", "source": "tool:sensor", "observed_at": "2026-12-08T00:00:00Z", "quality": "raw"}
    c, data = claim(origin=origin)
    r = receipt("receipt:observation", "observation", "artifact:text", "tool:sensor", artifact_digest=c["artifact_digest"],
                source=origin["source"], observed_at=origin["observed_at"], quality=origin["quality"])
    assert validate_claim(c, artifact_bytes=data, authority=context(r))["markers"] == ["OBS"]
    c["origin"]["source"] = "tool:other"
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data, authority=context(r))


def test_marker_string_and_boolean_verification_cannot_create_authority():
    c, data = claim(markers=["VER"])
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data)
    c.pop("markers"); c["verification"] = {"verified": True}
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data)
    c, data, r = verified_claim()
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data)
    assert validate_claim(c, artifact_bytes=data, authority=context(r))["markers"] == ["VER"]


@pytest.mark.parametrize("change", [{"issuer": "slot:position:S01"}, {"scope": "wrong"}, {"subject": "claim:other"},
                                    {"status": "revoked"}, {"artifact_digest": "0" * 64},
                                    {"evaluator_lineage": "lineage:producer"}, {"method": "majority"}])
def test_verdict_requires_owner_scope_artifact_and_independence(change):
    c, data, r = verified_claim(**change)
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data, authority=context(r))


def test_calibration_is_not_an_invented_probability():
    c, data, r = verified_claim(method="calibrated_empirical", adjudicated_accepts=58, false_accepts=0)
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data, authority=context(r))
    r["adjudicated_accepts"] = 59
    assert validate_claim(c, artifact_bytes=data, authority=context(r))["markers"] == ["VER"]
    r["false_accepts"] = 1
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data, authority=context(r))


def test_refutation_dispute_and_staleness_remove_current_acceptance():
    c, data, r = verified_claim(outcome="refuted")
    c["conflict_state"] = "refuted"
    assert validate_claim(c, artifact_bytes=data, authority=context(r))["markers"] == ["REF"]
    r["outcome"] = "accepted"; c["conflict_state"] = "disputed"
    assert validate_claim(c, artifact_bytes=data, authority=context(r))["markers"] == ["DIS"]
    c["conflict_state"] = "none_known"; c["freshness"] = {"status": "stale"}
    assert validate_claim(c, artifact_bytes=data, authority=context(r))["markers"] == ["UNK"]


def test_dream_origin_survives_summary_and_retrieval_without_fact_upgrade():
    origin = {"kind": "dream", "episode_id": "episode:sandbox", "mode": "dream"}
    c, data = claim(origin=origin)
    source = validate_claim(c, artifact_bytes=data)
    assert source["markers"] == ["HYP", "DRM"]
    summary, summary_data = claim("summary", claim_id="claim:summary", origin=origin,
                                   derivation={"kind": "summary", "premise_claim_ids": ["claim:one"],
                                               "preserves": ["negation", "conditions", "source_ids", "scope"]})
    assert validate_claim(summary, artifact_bytes=summary_data, sources={"claim:one": source})["markers"] == ["HYP", "DRM"]
    summary["origin"] = {"kind": "generated"}
    with pytest.raises(ContractError): validate_claim(summary, artifact_bytes=summary_data, sources={"claim:one": source})
    c["verification"] = {"verdict_id": "receipt:verdict"}
    r = receipt(artifact_digest=c["artifact_digest"], method="exact_scoped", outcome="accepted", producer_lineage="lineage:a", evaluator_lineage="lineage:b")
    with pytest.raises(ContractError): validate_claim(c, artifact_bytes=data, authority=context(r))


def test_retrieval_requires_memory_owner_receipt():
    c, data = claim()
    source = validate_claim(c, artifact_bytes=data)
    retrieved = copy.deepcopy(c)
    retrieved["claim_id"] = "claim:retrieved"
    retrieved["derivation"] = {"kind": "retrieval", "premise_claim_ids": ["claim:one"], "receipt_id": "receipt:memory",
                               "preserves": ["negation", "conditions", "source_ids", "scope"]}
    memory = receipt("receipt:memory", "memory", "claim:retrieved", "slot:position:S04", source_claim_ids=["claim:one"])
    with pytest.raises(ContractError): validate_claim(retrieved, artifact_bytes=data, sources={"claim:one": source})
    result = validate_claim(retrieved, artifact_bytes=data, sources={"claim:one": source}, authority=context(memory))
    assert result["markers"] == ["MEM", "HYP"]


@pytest.mark.parametrize("op,risk", [("Look", "R0"), ("Make", "R1"), ("Change", "R2"), ("Erase", "R3"),
                                   ({"permission": "Run", "sandbox": True}, "R1"),
                                   ({"permission": "Run", "touches_user_files": True}, "R2"),
                                   ({"permission": "Run", "external": True}, "R3"),
                                   ({"permission": "Reach", "direction": "fetch"}, "R1"),
                                   ({"permission": "Control", "sensitive": True}, "R3")])
def test_per_operation_risk(op, risk):
    assert risk_for_operation(op) == risk
    assert risk_for_operation({"actions": [{"permission": "Make"}, {"permission": "Erase"}]}) == "R3"


def test_r2_requires_exact_pre_post_and_tested_restorable_backup():
    op = {"operation_id": "operation:change", "permission": "Change", "scope": {"field": "answer"}, "effect_class": "transactional"}
    assert gate_effect(op)["missing"] == ["policy", "precheck", "postcheck", "backup"]
    receipts = [receipt("receipt:policy", "policy", op["operation_id"], "slot:position:S08", permission="Change", decision="allow")]
    for kind in ("precheck", "postcheck", "restore_check"):
        receipts.append(receipt(f"receipt:{kind}", kind, op["operation_id"], method="exact_scoped", outcome="accepted"))
    receipts.append(receipt("receipt:backup", "backup", op["operation_id"], restore_receipt_id="receipt:restore_check"))
    op["receipts"] = {kind: f"receipt:{kind}" for kind in ("policy", "precheck", "postcheck", "backup")}
    assert gate_effect(op, authority=context(*receipts))["ready"]
    receipts[2]["method"] = "calibrated_empirical"
    with pytest.raises(ContractError): gate_effect(op, authority=context(*receipts))


def test_r3_needs_action_specific_grant_and_ambiguous_state_is_not_a_receipt():
    op = {"operation_id": "operation:send", "permission": "Reach", "direction": "send", "scope": {"field": "answer"},
          "effect_class": "ambiguous", "reconcile_state": "resolved"}
    assert gate_effect(op)["missing"] == ["policy", "grant", "reconciliation"]
    policy = receipt("receipt:policy", "policy", op["operation_id"], "slot:position:S08", permission="Reach", decision="allow")
    grant = receipt("receipt:grant", "grant", op["operation_id"], "slot:position:S08", permission="Reach", decision="allow", user_action_id="receipt:user_action")
    user_action = receipt("receipt:user_action", "user_action", op["operation_id"], "user:operator", permission="Reach", decision="allow")
    reconcile = receipt("receipt:reconcile", "reconciliation", op["operation_id"], outcome="resolved")
    op["receipts"] = {"policy": policy["id"], "grant": grant["id"], "reconciliation": reconcile["id"]}
    assert gate_effect(op, authority=context(policy, grant, reconcile, user_action))["ready"]
    grant["subject"] = "operation:other"
    with pytest.raises(ContractError): gate_effect(op, authority=context(policy, grant, reconcile, user_action))


def test_s08_cannot_create_user_consent_and_spend_limit_defaults_to_zero():
    op = {"operation_id": "operation:spend", "permission": "Spend", "scope": {"field": "answer"}, "effect_class": "transactional", "amount": 1}
    policy = receipt("receipt:policy", "policy", op["operation_id"], "slot:position:S08", permission="Spend", decision="allow")
    grant = receipt("receipt:grant", "grant", op["operation_id"], "slot:position:S08", permission="Spend", decision="allow", user_action_id="receipt:user_action")
    user_action = receipt("receipt:user_action", "user_action", op["operation_id"], "user:operator", permission="Spend", decision="allow")
    op["receipts"] = {"policy": policy["id"], "grant": grant["id"]}
    with pytest.raises(ContractError): gate_effect(op, authority=context(policy, grant))
    with pytest.raises(ContractError): gate_effect(op, authority=context(policy, grant, user_action))
    user_action["spend_limit"] = 2
    assert gate_effect(op, authority=context(policy, grant, user_action))["ready"]
    user_action["issuer"] = "slot:position:S08"
    with pytest.raises(ContractError): gate_effect(op, authority=context(policy, grant, user_action))


def test_default_deny_and_no_claim_based_effect_flags():
    with pytest.raises(ContractError): risk_for_operation({"permission": "Run"})
    with pytest.raises(ContractError): risk_for_operation({"permission": "Erase", "verified": True})
    op = {"operation_id": "operation:erase", "permission": "Erase", "scope": {"field": "answer"}, "effect_class": "idempotent"}
    denied = receipt("receipt:policy", "policy", op["operation_id"], "slot:position:S08", decision="deny", permission="Erase")
    op["receipts"] = {"policy": "receipt:policy"}
    with pytest.raises(ContractError): gate_effect(op, authority=context(denied))
