"""Exercise model file validation with local, tiny tensors and no model runtime."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest
from safetensors.numpy import save_file

from robotops import doctor, hub, weights
from robotops.util import sha, write


@pytest.fixture
def folder(tmp_path):
    p = tmp_path / "snapshot"
    p.mkdir()
    write(p / "config.json", dict(model_type="dinov2"))
    write(
        p / "preprocessor_config.json", dict(image_processor_type="BitImageProcessor")
    )
    save_file({"test": np.arange(4, dtype=np.float32)}, p / "model.safetensors")
    return p


def inspect(p, full=False):
    return weights.inspect_snapshot("embedding", p, hash_weights=full)


def test_basic_check_reads_only_structure_without_torch_or_checksum(
    folder, monkeypatch
):
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setattr(
        weights, "sha", lambda *_: pytest.fail("file contents accessed")
    )
    info = inspect(folder)
    assert info["valid"] and info["files_present"]
    assert info["weights"] == [
        dict(
            name="model.safetensors",
            tensors=1,
            bytes=(folder / "model.safetensors").stat().st_size,
        )
    ]


@pytest.mark.parametrize(
    "data", [b"", b"not safetensors", b"\xff" * 8, b"\x00" * 12, None]
)
def test_invalid_or_truncated_snapshot_is_rejected_before_inference(
    folder, monkeypatch, data
):
    p = folder / "model.safetensors"
    p.write_bytes(p.read_bytes()[:-1] if data is None else data)
    monkeypatch.setattr(hub, "resolve_snapshot", lambda *_: folder)
    with pytest.raises(ValueError, match="model.safetensors"):
        hub.snapshot("embedding")


@pytest.mark.parametrize(
    "name,data",
    [
        ("config.json", []),
        ("config.json", dict(model_type="siglip")),
        ("preprocessor_config.json", dict(image_processor_type=4)),
        ("preprocessor_config.json", None),
    ],
)
def test_missing_or_malformed_configs(folder, name, data):
    if data is None:
        (folder / name).unlink()
    else:
        write(folder / name, data)
    with pytest.raises(ValueError, match=name):
        inspect(folder)


def test_blob_name_is_checked_only_when_available(folder):
    p = folder / "model.safetensors"
    digest = sha(p)
    assert inspect(folder, True)["weights"][0]["cache_name_matched"] is None
    blob = folder.parent / "blobs" / digest
    blob.parent.mkdir()
    p.rename(blob)
    p.symlink_to(blob)
    record = inspect(folder, True)["weights"][0]
    assert record["sha256"] == digest and record["cache_name_matched"]
    data = bytearray(blob.read_bytes())
    data[-1] ^= 1
    blob.write_bytes(data)
    assert inspect(folder)["valid"]
    with pytest.raises(ValueError, match="SHA-256"):
        inspect(folder, True)


def test_snapshot_changed_while_hashing(folder, monkeypatch):
    def replace(p):
        digest = sha(p)
        p.write_bytes(p.read_bytes() + b"!")
        return digest

    monkeypatch.setattr(weights, "sha", replace)
    with pytest.raises(ValueError, match="changed"):
        inspect(folder, True)


def test_sharded_model_requires_each_declared_key_and_file(folder):
    (folder / "model.safetensors").rename(folder / "one.safetensors")
    write(
        folder / "model.safetensors.index.json",
        dict(weight_map={"test": "one.safetensors", "more": "two.safetensors"}),
    )
    with pytest.raises(ValueError, match="Missing model shard"):
        inspect(folder)
    extra = folder / "two.safetensors"
    save_file({"wrong": np.array([1])}, extra)
    with pytest.raises(ValueError, match="tensor keys"):
        inspect(folder)
    save_file({"more": np.array([2])}, extra)
    assert len(inspect(folder, True)["weights"]) == 2


@pytest.mark.parametrize(
    "name", ["../one.safetensors", "/outside.safetensors", "other.pt", [], 0]
)
def test_bad_shard_reference(folder, name):
    (folder / "model.safetensors").unlink()
    write(folder / "model.safetensors.index.json", dict(weight_map={"test": name}))
    with pytest.raises(ValueError, match="filename"):
        inspect(folder)


def test_missing_optional_models_only_block_explicit_diagnosis(folder, monkeypatch):
    monkeypatch.setattr(doctor, "STATE", folder.parent / "state")
    monkeypatch.setattr(
        doctor, "catalog", lambda **kwargs: {"x": SimpleNamespace(family="Local")}
    )

    def resolve(task):
        if task == "embedding":
            return folder
        raise OSError("not cached")

    monkeypatch.setattr(doctor, "resolve_snapshot", resolve)
    assert doctor.doctor()["ok"]
    assert doctor.doctor(weights=["embedding"])["ok"]
    all_weights = doctor.doctor(weights=[])
    assert not all_weights["ok"] and len(all_weights["issues"]) == 2
    assert not all_weights["models"]["depth"]["valid"]

    (folder / "model.safetensors").write_bytes(b"")
    info = doctor.doctor(weights=["embedding"])
    assert not info["ok"] and info["models"]["embedding"]["files_present"]
    assert not info["models"]["embedding"]["valid"]


@pytest.mark.parametrize(
    "asset", ["model.safetensors", "preprocessor_config.json", "config.json"]
)
def test_digest_tracks_same_revision_and_restoration(folder, asset, monkeypatch):
    import os

    calls = []

    def count(path):
        calls.append(path)
        return sha(path)

    monkeypatch.setattr(weights, "sha", count)
    original = weights.snapshot_digest(folder)
    assert weights.snapshot_digest(folder) == original and len(calls) == 3
    file = folder / asset
    stat = file.stat()
    raw = file.read_bytes()
    replacement = file.with_suffix(".new")
    replacement.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    replacement.replace(file)
    assert weights.snapshot_digest(folder) != original and len(calls) == 4
    file.write_bytes(raw)
    assert weights.snapshot_digest(folder) == original


def test_digest_rejects_change_during_read(folder, monkeypatch):
    def change(path):
        digest = sha(path)
        if path.name == "model.safetensors":
            (folder / "config.json").write_text("{}")
        return digest

    monkeypatch.setattr(weights, "sha", change)
    with pytest.raises(ValueError, match="changed"):
        weights.snapshot_digest(folder)


def test_digest_includes_all_shards_and_index(folder):
    single = folder / "model.safetensors"
    single.rename(folder / "one.safetensors")
    file = folder / "two.safetensors"
    save_file({"other": np.ones(2, np.float32)}, file)
    index = folder / "model.safetensors.index.json"
    mapping = dict(test="one.safetensors", other="two.safetensors")
    write(index, dict(weight_map=mapping))
    start = weights.snapshot_digest(folder)
    save_file({"other": np.zeros(2, np.float32)}, file)
    changed = weights.snapshot_digest(folder)
    assert start != changed
    write(index, dict(weight_map=mapping, metadata=dict(total_size=24)))
    assert weights.snapshot_digest(folder) != changed


@pytest.mark.parametrize("name", ["config.json", "preprocessor_config.json"])
def test_rejects_custom_loader_metadata_before_loading(folder, name):
    from robotops.util import read

    path = folder / name
    write(path, dict(read(path), auto_map={"AutoModel": "custom.Model"}))
    with pytest.raises(ValueError, match="Custom model"):
        inspect(folder)
