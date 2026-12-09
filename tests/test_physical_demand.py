import pytest

from hive import local_profile as LP
from hive import resource_leases as RL
from hive.storage import Store

CPU = {"device": "cpu", "ram_mib": 4300, "cpu_threads": 4}
JOIN = {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}


def test_cpu_admission_measures_its_own_resources(tmp_path):
    sample = {"gpu_free_mib": 1, "ram_available_mib": 6348, "disk_free_mib": 1024,
              "cpu_idle_cores": 4.5, "obs_running": False}
    assert LP.check(tmp_path, "local_training", sample, CPU)["physical_demand"] == CPU
    with pytest.raises(ValueError, match="ram_available"):
        LP.check(tmp_path, "local_training", {**sample, "ram_available_mib": 6347}, CPU)
    with pytest.raises(ValueError, match="idle CPU"):
        LP.check(tmp_path, "local_training", {**sample, "cpu_idle_cores": 3.9}, CPU)
    with pytest.raises(ValueError, match="OBS"):
        LP.check(tmp_path, "local_inference", {**sample, "obs_running": True}, CPU)
    with pytest.raises(ValueError, match="gpu_free"):
        LP.check(tmp_path, "local_inference", sample)


@pytest.mark.parametrize("demand", [dict(CPU, cpu_threads=True), dict(CPU, ram_mib=-1), dict(CPU, gpu_mib=2), dict(CPU, device="guess")])
def test_invalid_physical_demands_refused(demand):
    with pytest.raises(ValueError):
        LP.physical_demand(demand)


def test_cpu_and_gpu_use_same_existing_limit_per_device(tmp_path):
    cpu = RL.reserve(tmp_path, "cpu", 0, 0, 120, category="local_training", fixture=True,
                     hold_model="peft:base", physical_demand=CPU)
    gpu = RL.reserve(tmp_path, "gpu", 10, 10, 30, fixture=True)
    assert RL.status(tmp_path, fixture=True)["live_by_device"] == {"cpu": [cpu["rid"]], "gpu": [gpu["rid"]]}
    with pytest.raises(RL.Refused, match="another lease"):
        RL.reserve(tmp_path, "another-cpu", 0, 0, 30, category="local_training", fixture=True, hold_model="peft:base", physical_demand=CPU)
    RL.settle(tmp_path, gpu["rid"], 1, 1, 1, "ok")
    assert RL.eligible(tmp_path, 1, 1, 1, fixture=True)[0]
    assert not RL.eligible(tmp_path, 1, 1, 1, fixture=True, physical_demand=CPU)[0]
    RL.settle(tmp_path, cpu["rid"], 0, 0, 1, "unknown")
    assert cpu["rid"] in RL.status(tmp_path, fixture=True)["physical_holds"]
    with pytest.raises(RL.Refused, match="another lease"):
        RL.reserve(tmp_path, "cpu-after-unknown", 0, 0, 30, category="local_training", fixture=True, hold_model="peft:base", physical_demand=CPU)


@pytest.mark.parametrize("hold", [None, "gpu:model", "peft:"])
def test_cpu_claim_requires_peft_completion_ownership(tmp_path, hold):
    with pytest.raises(RL.Refused, match="pinned peft"):
        RL.reserve(tmp_path, "cpu-claim", 0, 0, 30, category="local_training", fixture=True,
                   hold_model=hold, physical_demand=CPU)


def ticket(root, lease):
    return {"store": root, **{k: lease[k] for k in ("rid", "in", "out", "timeout_s", *RL.TICKET_BINDING) if k in lease}}


def test_owned_service_join_retains_individual_accounting_and_unknown_hold(tmp_path):
    parent = RL.reserve(tmp_path, "server", 0, 0, 120, category="local_training", fixture=True,
                        hold_model="peft:base", physical_demand=CPU)
    def request(name="request", **kw):
        return RL.reserve(tmp_path, name, 100, 20, 30, fixture=True, hold_model="peft:base",
                          physical_demand=JOIN, occupancy_parent=parent["rid"], **kw)
    child = request()
    assert RL.validate_ticket(ticket(tmp_path, child))[0]
    with pytest.raises(RL.Refused, match="another lease"):
        request("concurrent-request")
    with pytest.raises(RL.Refused, match="unfinished joined"):
        RL.settle(tmp_path, parent["rid"], 0, 0, 5, "ok")
    RL.settle(tmp_path, child["rid"], 5, 2, 1, "ok")
    second = request("next-request")
    RL.settle(tmp_path, second["rid"], 0, 0, 1, "unknown")
    with pytest.raises(RL.Refused, match="another lease"):
        request("after-unknown")
    RL.settle(tmp_path, second["rid"], 4, 3, 1, "ok")
    RL.settle(tmp_path, parent["rid"], 0, 0, 5, "ok")
    totals = RL.status(tmp_path, fixture=True)["settled"]
    assert (totals["in"], totals["out"], totals["calls"]) == (9, 5, 3)


def test_join_refuses_changed_parent_identity_and_forged_ticket(tmp_path):
    parent = RL.reserve(tmp_path, "server", 0, 0, 120, category="local_training", fixture=True,
                        hold_model="peft:base", physical_demand=CPU)
    with pytest.raises(RL.Refused, match="pinned CPU service"):
        RL.reserve(tmp_path, "wrong-base", 1, 1, 30, fixture=True, hold_model="peft:other",
                   physical_demand=JOIN, occupancy_parent=parent["rid"])
    child = RL.reserve(tmp_path, "valid", 1, 1, 30, fixture=True, hold_model="peft:base",
                       physical_demand=JOIN, occupancy_parent=parent["rid"])
    t = ticket(tmp_path, child)
    assert not RL.validate_ticket({**t, "occupancy_parent": "rf-forged"})[0]
    s = Store(tmp_path)
    p = s.get(RL.LEASE + parent["rid"])
    p["token"] = "different-process"
    s.set(RL.LEASE + parent["rid"], p)
    s.close()
    assert not RL.validate_ticket(t)[0]
