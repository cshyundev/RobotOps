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
