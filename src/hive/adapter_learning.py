"""Qualified composition dataset export and explicit adapter prerequisites.

An inference GGUF and a trained routing table are not a PEFT adapter. This
boundary never calls a trainer until a compatible training/serving manifest
and qualified task groups exist. The existing resource owner remains in charge.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from . import compositions as C, disk_admission as DA, operator_runtime as O, resource_leases as RL, skill_specialist as SS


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


def _persist(s, dataset, unique, groups, excluded):
    from . import discovery as D
    dataset_ref = s.put_artifact(dataset)
    packages = {name: bool(importlib.util.find_spec(name)) for name in ("torch", "transformers", "peft", "safetensors")}
    provider = D.pol()["model"]
    blockers = []
    if len(groups) < 3 or not any(x == "held_out" for x in groups.values()):
        blockers.append("Collect at least three distinct qualified real input groups, including an untouched held-out group; currently " + str(len(groups)))
    missing = [k for k, available in packages.items() if not available]
    if missing:
        blockers.append("Provision or select an existing training environment with: " + ", ".join(missing))
    if Path(provider["file"]).suffix.lower() == ".gguf":
        blockers.append("Resolve a compatible owned trainable base/tokenizer/template; the serving GGUF is not a PEFT training base")
    blockers.append("Verify adapter export and selection through the actual serving API before enabling training")
    result = {"schema": 1, "status": "BLOCKED", "dataset_ref": dataset_ref,
              "qualified_examples": len(unique), "groups": len(groups), "excluded": len(excluded),
              "base": provider, "training_packages": packages,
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
