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


def test_measure_uses_reported_free_memory(tmp_path, monkeypatch):
    from types import SimpleNamespace
    def process(args, **kwargs):
        if args[0] == 'nvidia-smi':
            assert 'memory.total,memory.used,memory.free' in args[1]
            return SimpleNamespace(stdout='16000, 12000, 3500\n')
        return SimpleNamespace(stdout='')
    def memory(pointer):
        pointer._obj.available = 8 * 1024 * 1024 * 1024
        return 1
    monkeypatch.setattr(P.subprocess, 'run', process)
    monkeypatch.setattr(P.ctypes, 'windll', SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=memory)))
    sample = P.measure(tmp_path)
    assert sample['gpu_free_mib'] == 3500
    assert sample['gpu_free_mib'] != sample['gpu_total_mib'] - sample['gpu_used_mib']
