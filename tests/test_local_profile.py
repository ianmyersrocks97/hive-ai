import pytest
from hive import local_profile as P


def test_measured_resident_memory_is_not_counted_twice(tmp_path):
    sample = {"gpu_total_mib": 16000, "gpu_used_mib": 13440, "gpu_free_mib": 2560,
              "ram_available_mib": 3000, "disk_free_mib": 600, "obs_running": True}
    assert P.check(tmp_path, "local_inference", sample)["profile"] == "interactive_obs"
    with pytest.raises(ValueError, match="training"):
        P.check(tmp_path, "local_training", sample)
    with pytest.raises(ValueError, match="gpu_free"):
        P.check(tmp_path, "local_inference", {**sample, "gpu_free_mib": 2559})
    with pytest.raises(ValueError, match="disk_free"):
        P.check(tmp_path, "local_inference", {**sample, "disk_free_mib": 500})
