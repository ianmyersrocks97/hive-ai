"""Qualified composition dataset export and explicit adapter prerequisites.

An inference GGUF and a trained routing table are not a PEFT adapter. This
boundary never calls a trainer until a compatible training/serving manifest
and qualified task groups exist. The existing resource owner remains in charge.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import compositions as C, disk_admission as DA, model_registry as MR, operator_runtime as O, resource_leases as RL, skill_specialist as SS


def validate_manifest(manifest):
    required = {"base_revision", "base_sha256", "tokenizer_sha256", "template_sha256",
                "adapter_format", "trainer", "serving_provider", "dataset_ref", "target_modules"}
    if not isinstance(manifest, dict) or not required <= set(manifest):
        raise ValueError("adapter manifest lacks base, tokenizer/template, dataset, trainer or serving identities")
    if manifest["adapter_format"] not in {"peft-lora", "gguf-lora"}:
        raise ValueError("unsupported adapter artifact format")
    for key in ("base_sha256", "tokenizer_sha256", "template_sha256"):
        value = manifest[key]
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("adapter identity must be a SHA256: " + key)
    if not isinstance(manifest["target_modules"], list) or not manifest["target_modules"]:
        raise ValueError("adapter target modules must be declared")
    return manifest


def plan(root):
    from . import discovery as D, work_orders as W
    def go(s):
        examples, excluded, groups = [], [], {}
        for jid in s.get(W.INDEX, []):
            job = s.get(W.JOB + jid)
            comp = job.get("composition")
            if not comp or job["state"] != "VERIFIED":
                continue
            saved = s.read_artifact(job["definition_ref"])
            group = C.digest(saved["input_manifest"])
            for key, call in comp["calls"].items():
                if not key.startswith("choose:") or call["state"] != "complete":
                    continue
                operation_key = jid + ":composition:" + key + ":" + str(call.get("generation", 0))
                try:
                    lease = RL.operation(None, operation_key, fixture=False)
                except RL.Refused:
                    lease = None
                if not lease or lease["state"] != "SETTLED" or lease["rid"] != call.get("lease"):
                    excluded.append({"job_id": jid, "call": key, "reason": "no matching settled live inference receipt"})
                    continue
                reply = s.read_artifact(call["reply_ref"])["parsed"]
                if "action" not in reply:
                    continue
                index, attempt = map(int, key.split(":")[1:3])
                observed = job["steps"][index]["attempts"][attempt - 1]
                if observed["state"] != "ACCEPTED" or observed["action"] != reply["action"]:
                    excluded.append({"job_id": jid, "call": key, "reason": "action was not accepted by the fixed observer"})
                    continue
                # Exact task/artifact lineage determines the split before any
                # paraphrase or language augmentation can be introduced.
                groups.setdefault(group, "held_out" if int(group[:8], 16) % 5 == 0 else "train")
                examples.append({"job_id": jid, "source_group": group, "split": groups[group],
                                 "request_ref": call["request_ref"], "accepted_output": reply,
                                 "observer_ref": observed["observation_ref"], "episode_ref": comp["episode_ref"],
                                 "data_kind": "real", "lease": lease["rid"]})
        unique = {C.digest({"group": x["source_group"], "request": x["request_ref"], "output": x["accepted_output"]}): x for x in examples}
        dataset = {"schema": 1, "kind": "composition_tool_selection", "examples": list(unique.values()),
                   "excluded": excluded, "split_by": "input artifact lineage before augmentation", "groups": groups}
        # Disk admission before ANY persistence: the dataset artifact plus the adapter_task receipt row (estimate margin, see skill_specialist.CHECKPOINT_MARGIN).
        try:
            disk = SS.admit_store_disk(s, "adapter-plan-disk:" + C.digest(dataset), dataset=SS.estimate_bytes(dataset), export=SS.CHECKPOINT_MARGIN)
        except RL.Refused as e:  # DiskRefused or an accounting-store refusal: nothing is written, no state changes
            refusal = SS.disk_refusal(e)
            return {"schema": 1, "status": "BLOCKED", "failure_class": "LOCAL_RESOURCE_LIMIT", **refusal, "dataset_ref": None,
                    "qualified_examples": len(unique), "groups": len(groups), "excluded": len(excluded), "training_executed": False,
                    "blockers": [refusal["reason"]], "next_action": "wait until the disk wake condition holds (free space on the Store volume), then re-run adapter-plan"}
        outcome = "error"  # pure in-process writes (no subprocess): a failure or interrupt can safely release as error
        try:
            result = _persist(s, dataset, unique, groups, excluded)
            outcome = "ok"
            return result
        finally:
            DA.release(s, disk["rid"], outcome)
    return W._with(root, go)


def training_environment():
    """Packages of the PINNED training environment (adapter_runtime.SOUP_PYTHON), read by a short job-confined `-B -X utf8 -I ... identity` subprocess with
    CUDA_VISIBLE_DEVICES=-1: no torch import, no CUDA, no model. Never looks at the HIVE base interpreter. -> (runtime identity | {"error"}, {package: bool})."""
    from . import adapter_runtime as AR
    ident = AR.run_identity()
    pk = ident.get("packages") if "error" not in ident else None
    return ident, {name: bool(pk and pk.get(name)) for name in ("torch", "transformers", "peft", "safetensors")}


def bound_hf_base():
    """Identity record of the known local HF PEFT base (read-only hashing of the existing snapshot), or {"error"}."""
    from . import adapter_runtime as AR
    try:
        b = MR.base_identity(AR.SNAPSHOT, AR.MODEL_ID, AR.TEMPLATE_KWARGS)
        return {"id": b["id"], "model_id": b["model_id"], "base_sha256": b["base_sha256"], "snapshot": AR.SNAPSHOT}
    except (OSError, ValueError, KeyError) as e: return {"error": f"{type(e).__name__}: {e}"}


def _persist(s, dataset, unique, groups, excluded):
    from . import discovery as D
    dataset_ref = s.put_artifact(dataset)
    runtime, packages = training_environment()
    provider = D.pol()["model"]
    blockers = []
    if len(groups) < 3 or not any(x == "held_out" for x in groups.values()):
        blockers.append("Collect at least three distinct qualified real input groups, including an untouched held-out group; currently " + str(len(groups)))
    if "error" in runtime:
        blockers.append("Training environment identity unavailable (" + runtime["error"] + "): provision or repair the pinned training environment")
    else:
        missing = [k for k, available in packages.items() if not available]
        if missing: blockers.append("Provision or select an existing training environment with: " + ", ".join(missing))
    hf_base = None
    if Path(provider["file"]).suffix.lower() == ".gguf":
        hf_base = bound_hf_base()
        if "error" in hf_base:
            blockers.append("Resolve a compatible owned trainable base/tokenizer/template; the serving GGUF is not a PEFT training base")
        else:
            blockers.append("The serving GGUF is not a PEFT training base; train and serve through the bound HF PEFT base " + hf_base["model_id"] + " (base id " + hf_base["id"][:12] +
                            ") via adapter_runtime, which needs its own approved model_dispatch backend and an active selection binding before ordinary requests can use it")
    blockers.append("Selection through the gated normal HIVE request path (non-stub dispatch, approved backend, active checkpoint binding) is unverified: P09 plumbing "
                    "exercised only Model(stub=True) body/echo against the real PEFT HTTP boundary")
    result = {"schema": 1, "status": "BLOCKED", "dataset_ref": dataset_ref,
              "qualified_examples": len(unique), "groups": len(groups), "excluded": len(excluded),
              "base": provider, "training_packages": packages, "training_runtime": runtime, "hf_base": hf_base,
              "provider_capabilities": {"gguf_inference": True, "adapter_format": None,
                                        "preloaded_selection": None, "file_hotswap": None,
                                        "per_request_adapter": None, "cache_identity_verified": False},
              "blockers": blockers, "parameter_updates": 0, "training_executed": False,
              "downstream_improvement": "not evaluated", "resource_owner": "existing canonical resource_leases",
              "next_action": blockers[0], "at": O._now()}
    result["resolution_queue"] = [{"id": "adapter-prerequisite-" + str(i + 1), "state": "BLOCKED", "action": reason,
                                    "owner": "existing HIVE operator", "dispatch": "no training until prerequisites verified"}
                                   for i, reason in enumerate(blockers)]
    with O._txn(s):
        s.set(C.PREFIX + "adapter_task", result)
    return result


# ---------------------------------------------------------------------------------------------------------------------------
# P09 lanes A/C/E: train-export-serve PLUMBING qualification, kept explicitly separate from useful-specialist acceptance.
# A plumbing fixture proves interfaces (identity, update, artifact, serving binding, isolation, restore). It never supplies a specialist claim,
# natural-performance evidence or ranker data, and it never becomes an incumbent.
# ---------------------------------------------------------------------------------------------------------------------------
SPECIALIST_STAGES = ("eligible_target_and_data", "frozen_holdout_and_retention", "matched_incumbent_comparison", "served_acceptance_on_ordinary_tasks", "production_review")


def manifest_from_records(base, adapter):
    """The existing manifest contract, filled from immutable registry records (model_registry.base_identity / adapter_record)."""
    return validate_manifest({"base_revision": base["revision"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"],
                              "adapter_format": adapter["adapter_format"], "trainer": adapter["trainer"], "serving_provider": "adapter_runtime.PeftEngine (temporary PEFT process)",
                              "dataset_ref": adapter["dataset"], "target_modules": adapter["target_modules"]})


def _finite(x):
    import math
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _pid_gone(pid, token):
    """True when the recorded process (pid + creation token) is no longer alive. Read live, not trusted from the report."""
    from .storage import _start_token
    return _start_token(pid) != token


EXPECTED_REFUSALS = {"wrong_adapter_sha256": 409, "wrong_base": 409, "wrong_base_id": 409, "wrong_runtime": 409, "label_names_other_adapter": 409, "unpinned": 400,
                     "dispatch_label_wrong_adapter_sha256": 409, "dispatch_label_unpinned": 400}
SEQUENCE_TAGS = ("fixture-base-1", "fixture-adapter-1", "fixture-base-2", "fixture-adapter-2", "retention-base", "retention-adapter")


def qualify_plumbing(report, store_root=None, registry_root=None):
    """Stage verdicts DERIVED from a run_fixture report's primary fields and from independent re-reads: the content-addressed registry records, the adapter directory and base
    snapshot re-hashed from disk, the live process table, and the canonical lease/disk records read through a closed ReadOnlyStore. No caller-written boolean is trusted: a stage
    that cannot be derived is False, with its reason in `failures`. Specialist stages are returned OPEN; nothing here can close them."""
    from . import adapter_runtime as AR, disk_admission as DA, executable_skills as ES, resource_leases as RL
    r = report if isinstance(report, dict) else {}
    why, stages = {}, {}

    def stage(name, fn):
        try: ok = bool(fn())
        except Exception as e:  # missing field / unreadable record / mismatch: the stage is simply not derivable
            stages[name], why[name] = False, f"{type(e).__name__}: {e}"; return
        stages[name] = ok
        if not ok: why[name] = "derived check failed"

    st = lambda: r["stages"]
    tr = lambda: r["stages"]["train"]["result"]
    pr = lambda: r["stages"]["probes"]
    ident = lambda: r["stages"]["serve"]["identity_after"]["identity"]
    reg = lambda: MR.Registry(registry_root or r["registry_root"])
    base_rec = lambda: reg().get(st()["base_identity"]["id"], "base")
    ad_rec = lambda: reg().get(st()["adapter"]["id"], "adapter")
    seq = lambda: {x["tag"]: x for x in pr()["sequential"]}
    content = lambda tag: seq()[tag]["content"]

    def schema():
        return r["schema"] == "hive-p09-plumbing-report-v3" and r["scope"] == "plumbing_fixture" and r["useful_specialist_claim"] is False

    def engine_current():
        return MR.is_sha256(r["engine"]["sha256"]) and r["engine"]["sha256"] == tr()["runtime"]["engine_sha256"] == ident()["runtime"]["engine_sha256"] == MR.sha256_file(AR.__file__)

    def base_identity():
        b, i, rec = st()["base_identity"], ident(), base_rec()
        return (all(MR.is_sha256(b[k]) for k in ("id", "base_sha256", "tokenizer_sha256", "template_sha256", "config_sha256"))
                and rec["id"] == b["id"] == i["base_id"] and rec["base_sha256"] == b["base_sha256"] == i["base_sha256"] and rec["tokenizer_sha256"] == b["tokenizer_sha256"] == i["tokenizer_sha256"]
                and rec["template_sha256"] == b["template_sha256"] == i["template_sha256"] and rec["config_sha256"] == b["config_sha256"] == i["config_sha256"])

    def base_physical():
        MR.verify_base(base_rec(), r["paths"]["snapshot"])  # recomputed from the snapshot NOW: weights, full tokenizer files, template + kwargs, config
        return ident()["loaded_template_matches"] is True

    def optimizer():
        t = tr()
        return (t["status"] == "criterion_met"  # a lease_deadline / diverged / guard_reached / yielded adapter never qualifies, whatever its probes say
                and isinstance(t["steps"], list) and t["step_count"] == len(t["steps"]) > 0
                and all(_finite(s["loss_before_update"]) and _finite(s["loss_after_update"]) and _finite(s["grad_norm"]) and s["grad_norm"] > 0 and _finite(s["update_l2"]) and s["update_l2"] > 0 for s in t["steps"]))

    def artifact():
        t, a, rec = tr(), st()["adapter"], ad_rec()
        files = sorted(t["adapter_files"], key=lambda f: f["name"])
        digest = MR.digest(files)
        MR.verify_adapter_dir(rec, r["paths"]["adapter_dir"])
        return (all(MR.is_sha256(f["sha256"]) for f in files) and digest == t["adapter_sha256"] == a["adapter_sha256"] == rec["adapter_sha256"] == ident()["adapters"][a["id"]]
                and rec["files"] == files and rec["base_id"] == st()["base_identity"]["id"] and t["saved_tensors_equal_live"] is True)

    def parameters():
        t = tr()
        return t["lora_B_tensors_changed"] > 0 and t["lora_tensors_changed"] > 0 and _finite(t["total_param_delta_l2"]) and t["total_param_delta_l2"] > 0 and t["trainable_params"] > 0

    def base_untouched():
        t = tr()
        return MR.is_sha256(t["base_state_digest_before"]) and t["base_state_digest_before"] == t["base_state_digest_after"]

    def runtime():
        t = tr()["runtime"]
        return t["sha256"] == MR.digest({k: v for k, v in t.items() if k != "sha256"}) == ident()["runtime_sha256"] == ident()["runtime"]["sha256"] and tr()["cuda_available"] is False and t["device"] == "cpu"

    def expected_binding(which):
        i, a = ident(), st()["adapter"]
        return {"base_id": i["base_id"], "base_sha256": i["base_sha256"], "tokenizer_sha256": i["tokenizer_sha256"], "template_sha256": i["template_sha256"], "runtime_sha256": i["runtime_sha256"],
                "adapter_id": a["id"] if which == "adapter" else None, "adapter_sha256": i["adapters"][a["id"]] if which == "adapter" else None}

    def rows_ok(rows, tags=None):
        for x in rows:
            if x["status"] != "ok" or x["adapter_binding_verified"] is not True or not isinstance(x["content"], str) or not x["content"]: return False
            e = x["hive_engine"]
            if e["adapter_state_during"] != (st()["adapter"]["id"] if x["which"] == "adapter" else "base") or e["adapter_state_after"] != "base": return False
        return tags is None or sorted(x["tag"] for x in rows) == sorted(tags)

    def binding():
        b = pr()["bindings"]
        return b["base"] == expected_binding("base") and b["adapter"] == expected_binding("adapter") and rows_ok(pr()["sequential"], SEQUENCE_TAGS)

    def text_change(): return content("fixture-base-1") != content("fixture-adapter-1")
    def base_restored(): return content("fixture-base-1") == content("fixture-base-2")
    def adapter_repeatable(): return content("fixture-adapter-1") == content("fixture-adapter-2")

    def logit():
        lp = pr()["target_logprob"]
        return _finite(lp["adapter"]) and _finite(lp["base"]) and lp["adapter"] > lp["base"]

    def dispatch():
        d, label = pr()["dispatch"], ident()["dispatch_label"]
        by = {x["which"]: x for x in d}
        return (bool(label) and label in [m["id"] for m in pr()["models"]["data"]] and rows_ok(d, ["dispatch-adapter", "dispatch-base"])
                and by["adapter"]["content"] == content("fixture-adapter-1") and by["base"]["content"] == content("fixture-base-1"))

    def isolation():
        res = pr()["concurrent"]["results"]
        want = {"base": content("fixture-base-1"), "adapter": content("fixture-adapter-1")}
        return (len(res) >= 4 and {x["which"] for x in res} == {"base", "adapter"} and all(x["content"] == want[x["which"]] for x in res)
                and all(x["state_during"] == (st()["adapter"]["id"] if x["which"] == "adapter" else "base") and x["state_after"] == "base" for x in res))

    def refusals(): return pr()["refusals_http"] == EXPECTED_REFUSALS

    def fault():
        f, i = pr()["fault"], r["stages"]["serve"]["identity_after"]
        return (f["http"] == 500 and f["engine"]["reset_to_base"] is True and f["engine"]["adapter_state_after"] == "base" and f["after_fault_content"] == content("fixture-base-1")
                and f["after_fault_engine"]["adapter_state_during"] == "base" and i["poisoned"] is None)

    def lora_disabled():
        i = r["stages"]["serve"]["identity_after"]
        return i["state"] == "base" and i["layers"]["lora_layers"] > 0 and i["layers"]["enabled"] == 0  # read from the model's own LoRA layers at the end of the run

    def candidate():
        g, a = reg(), st()["adapter"]["id"]
        return ([c["status"] for c in g.candidates() if c["id"] == a] == ["candidate"] and {e["event"] for e in g.events()} <= {"register", "reject"}
                and not any(hasattr(g, n) for n in ("activate", "restore", "incumbent")))

    def children():
        ch = r["children"]
        roles = sorted(c["role"] for c in ch)
        evidence = [json.loads(line) for line in Path(r["paths"]["children_evidence"]).read_text(encoding="utf-8").splitlines() if line.strip()]
        logged = {(e["pid"], e["start_token"]) for e in evidence if e.get("event") == "assigned"}
        return (roles == ["serve", "train"] and all(c["job_assigned_before_resume"] is True and c["resumed"] is True and c["env_CUDA_VISIBLE_DEVICES"] == "-1" and isinstance(c["start_token"], str)
                                                    and c["exit_code"] is not None and (c["pid"], c["start_token"]) in logged and _pid_gone(c["pid"], c["start_token"]) for c in ch))

    def resources():
        adm, root = r["admission"], store_root if store_root is not None else RL.canonical_root()
        s = ES.ReadOnlyStore(root)
        try:
            k = RL.FX if adm["lease_rid"].startswith("rf-") else RL.LIVE
            lease, disk = s.get(k.LEASE + adm["lease_rid"]), s.get(DA.REC + adm["disk_rid"])
        finally: s.close()
        owner = (adm["owner_pid"], adm["owner_token"])
        return (lease["state"] == "SETTLED" and lease["outcome"] == "ok" and lease["rid"] == adm["lease_rid"] and lease.get("occupancy") == "until_completion"
                and lease.get("occupancy_model") == "peft:" + st()["base_identity"]["id"] == adm["hold_model"] and (lease["pid"], lease["token"]) == owner and lease["active_s"] > 0
                and lease["settled_usage"]["active_s"] == r["closing"]["active_s"]  # the canonical settled time is EXACTLY the one the report was finalized with
                and disk["state"] == "RELEASED" and disk["outcome"] == "ok" and disk["rid"] == adm["disk_rid"] and (disk["pid"], disk["token"]) == owner)

    def closed_before_release():
        c = r["closing"]  # written inside Operation.close while the disk was held; the final SETTLED/RELEASED states are read canonically above, never from the report
        return (r["finalized_before_release"] is True and c["exited"] is True and c["outcome"] == "ok" and c["joined_error"] is None and isinstance(c["joined_children"], list)
                and _finite(c["active_s"]) and c["active_s"] > 0 and r["children_exited"] is True and r["failure"] is None)

    def listener():
        s = [c for c in r["children"] if c["role"] == "serve"]
        checks, serve = r["stages"]["serve"]["listener_checks"], r["stages"]["serve"]
        return (len(s) == 1 and len(checks) >= 2 and "ready" in [c["label"] for c in checks]
                and all(c["ok"] is True and c["owner_pid"] == s[0]["pid"] and c["owner_token"] == s[0]["start_token"] and c["port"] == serve["port"] and c["listeners"]
                        and c["ready_pid"] in [x["pid"] for x in c["listeners"]] and all(x["owned"] is True for x in c["listeners"]) for c in checks))

    def yield_control():
        y = r["yield_control"]
        return y["monitor"] == "active" and y["samples"] >= 1 and y["failures"] == 0 and y["triggered"] is None and _finite(y["interval_s"]) and isinstance(y["ram_floor_mib"], int)

    def gpu():
        b, a = r["sample"]["gpu_observed"], r["sample_after"]["gpu_observed"]
        return isinstance(b.get("used_mib"), int) and isinstance(a.get("used_mib"), int) and r["sample_after"]["taken_after"] == "all children exited"

    for name, fn in (("report_schema_current", schema), ("engine_matches_current_source", engine_current), ("base_identity", base_identity), ("base_physical_recomputed", base_physical),
                     ("optimizer_update", optimizer), ("adapter_artifact", artifact), ("parameters_changed", parameters), ("base_weights_untouched", base_untouched),
                     ("served_runtime_matches_train", runtime), ("served_binding_verified", binding), ("served_logit_change", logit), ("served_text_change", text_change),
                     ("base_restored", base_restored), ("adapter_repeatable", adapter_repeatable), ("dispatch_label_serves_exact_pins", dispatch), ("request_isolation", isolation),
                     ("mismatch_refused", refusals), ("failure_resets_to_base", fault), ("lora_disabled_physically", lora_disabled), ("candidate_registered_unactivated", candidate),
                     ("children_job_confined_and_gone", children), ("resources_released_after_exit", resources), ("report_finalized_before_release", closed_before_release), ("server_listener_owned", listener),
                     ("yield_monitor_observed", yield_control), ("gpu_sample_before_and_after", gpu)):
        stage(name, fn)
    try: details = {"gpu_used_mib_before": r["sample"]["gpu_observed"].get("used_mib"), "gpu_used_mib_after": r["sample_after"]["gpu_observed"].get("used_mib"),
                    "gated_stage_recorded_not_judged_here": isinstance((r["stages"].get("gated") or {}).get("result"), (dict, list))}  # the caller's gated callback result is recorded evidence; this module does not grade it
    except (KeyError, TypeError, AttributeError): details = {}
    return {"schema": "hive-p09-plumbing-qualification-v3", "scope": "plumbing_fixture", "plumbing_stages": stages, "plumbing_complete": bool(stages) and all(stages.values()), "failures": why, "details": details,
            "useful_specialist_claim": False, "specialist_stages": {k: "OPEN" for k in SPECIALIST_STAGES},
            "boundary": "controlled fixture: interfaces only; Model(stub=True) body/echo against the real PEFT HTTP boundary, NOT the gated normal request path; no natural data, no learning claim, no incumbent change, ranker gates unchanged"}


def candidate_record(base, adapter, binding, qualification, *, base_path=None, adapter_path=None):
    """The shape the P08 selection pipeline ingests as a `model_adapter` candidate: the FULL immutable `base` and `adapter` records (adapter=None for a base-only candidate),
    the exact `binding` (incl. base_id), and PHYSICAL locators `base_path` / `adapter_path` (locators only; the records are the authority and `model_registry.verify_candidate`
    re-hashes the files against them). A plumbing adapter is registered but never promotable."""
    plumbing = adapter is not None and adapter["scope"] == "plumbing_fixture"
    rec = {"kind": "model_adapter", "id": adapter["id"] if adapter else base["id"], "base": base, "adapter": adapter, "base_id": base["id"], "adapter_sha256": adapter["adapter_sha256"] if adapter else None,
           "binding": binding, "base_path": str(base_path) if base_path is not None else None, "adapter_path": str(adapter_path) if adapter_path is not None else None,
           "scope": adapter["scope"] if adapter else "base_only", "incumbent": {"kind": "base", "base_id": base["id"], "adapter_id": None},
           "promotable": False if plumbing else None, "useful_specialist_claim": False, "qualification": qualification,
           "reason_not_promotable": "controlled plumbing fixture" if plumbing else "specialist stages not yet evaluated"}
    MR.verify_candidate(rec, physical=False)  # structure + content addresses + binding consistency (no file hashing here)
    return rec
