import shutil
import subprocess
import sys

import pytest

from robotops.hub import Hub, hardware


@pytest.mark.parametrize("problem", ["timeout", "missing", "nonzero"])
def test_optional_gpu_telemetry(monkeypatch, problem):
    monkeypatch.setattr(shutil, "which", lambda name: "/fake/nvidia-smi")
    monkeypatch.setitem(sys.modules, "torch", None)

    def run(args, **kw):
        if problem == "timeout":
            raise subprocess.TimeoutExpired(args, kw["timeout"])
        if problem == "missing":
            raise FileNotFoundError("missing binary")
        return subprocess.CompletedProcess(args, 9, "", "no driver")

    monkeypatch.setattr(subprocess, "run", run)
    result = hardware()
    assert result["device"] == "cpu"
    assert result["nvidia_error"]
    assert "nvidia" not in result


def test_classical_only_does_not_require_torch(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)
    Hub("mps").unload()


def test_cpu_fallback_explains_missing_torch(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setitem(sys.modules, "torch", None)
    info = hardware()
    assert not info["torch_available"] and info["device"] == "cpu"
    assert "torch" in info["torch_error"].lower()


def test_accelerator_error_is_reported_without_breaking_doctor(monkeypatch):
    from types import SimpleNamespace

    def fail():
        raise RuntimeError("unavailable runtime")

    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(is_available=fail))
    )
    info = hardware()
    assert info["device"] == "cpu" and info["torch_available"]
    assert "unavailable runtime" in info["torch_error"]


def test_mps_available_without_optional_memory_stat(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: False),
            backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
        ),
    )
    info = hardware()
    assert info["device"] == "mps" and info["torch_available"]
    assert "mps_recommended_gib" not in info
