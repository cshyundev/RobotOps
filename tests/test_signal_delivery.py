"""Transfer and check a two-file signals export without a source registry."""

import json
import sys

import numpy as np
import pytest

from robotops import cli, signals
from robotops.data import Episode, Source, load
from robotops.util import read, sha, write


@pytest.fixture
def original(tmp_path):
    path = tmp_path / "missing-data.npz"
    return Episode(
        Source("sample", "Local", "sample", path),
        np.arange(5, dtype=np.uint64) + 2**61,
        "recorded",
        {"arm/xyz": np.arange(15).reshape(5, 3), "t_s": np.arange(5)},
        {"wrist": tmp_path / "wrist.mp4"},
        labels=[dict(label="pick", start_ms=0, end_ms=300)],
        meta=dict(
            derived=str(path),
            sidecar=str(path),
            nested={"also": str(path)},
            K=np.eye(3).tolist(),
            duration_s=6,
        ),
    )


def call(monkeypatch, capsys, *args, code=0):
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["robotctl", *map(str, args)])
    if code:
        with pytest.raises(SystemExit) as ex:
            cli.main()
        assert ex.value.code == code
    else:
        cli.main()
    out = capsys.readouterr()
    assert "Traceback" not in out.err
    return json.loads(out.out) if out.out else None


@pytest.mark.parametrize("portable", [False, True])
@pytest.mark.parametrize("omit", [False, True])
def test_export_mode_and_camera_provenance(
    tmp_path, original, monkeypatch, capsys, portable, omit
):
    original.t = np.arange(5) * 0.1
    out = tmp_path / "copy"
    monkeypatch.setattr(cli, "load", lambda _: original)
    flags = (["--portable"] if portable else []) + (["--omit-labels"] if omit else [])
    call(monkeypatch, capsys, "export", "sample", out, *flags)
    m = read(out / "metadata.json")
    assert m["labels"] == ([] if omit else original.labels)
    assert ("source" not in m) == portable
    assert (str(tmp_path) not in json.dumps(m)) == portable
    if portable:
        assert set(m["meta"]) == {"K", "duration_s"}
    e = load(Source("reopened", "Local", "copy", out / "signals.npz"))
    assert not e.cameras
    assert e.meta["K"] == original.meta["K"]
    assert e.meta["duration_s"] == 6
    for k, x in e.arrays.items():
        np.testing.assert_array_equal(x, original.arrays[k], strict=True)
    second = tmp_path / "second"
    signals.export_signals(e, second, portable=True)
    assert read(second / "metadata.json")["cameras"] == ["wrist"]
    assert str(tmp_path) not in (second / "metadata.json").read_text()


@pytest.mark.parametrize("bad", [False, True])
def test_offline_verify_moved_pair(tmp_path, original, monkeypatch, capsys, bad):
    def deny(*args):
        pytest.fail("must not require original or catalog")

    monkeypatch.setattr(cli, "catalog", deny)
    monkeypatch.setattr(cli, "load", deny)
    original.labels = []
    if bad:
        original.t[1] = original.t[0]
    signals.export_signals(original, tmp_path / "initial")
    folder = (tmp_path / "initial").rename(tmp_path / "moved")
    for target in folder, folder / "signals.npz":
        r = call(
            monkeypatch, capsys, "verify", "--signals", target, code=2 if bad else 0
        )
        assert r["consistent"] and r["arrays_verified"]
        assert r["id"] == "sample" and r["rows"] == 5 and r["channels"] == 2
        assert r["original_cameras"] == ["wrist"]
        assert bool(r["checks"].get("FAIL")) == bad
        assert str(tmp_path) not in json.dumps(r)
        if bad:
            assert any(v["key"] == "clock" for v in r["issues"])


def update(folder, mutate):
    side = folder / "metadata.json"
    path = folder / "signals.npz"
    with np.load(path) as z:
        data = dict(z)
    m = read(side)
    mutate(m)
    write(side, m)
    data[signals.MARKER] = np.frombuffer(bytes.fromhex(sha(side)), dtype=np.uint8)
    np.savez(path, **data)


@pytest.mark.parametrize(
    "fault",
    ["meta", "signals", "truncated", "legacy", "ordinary", "camera", "duration"],
)
def test_integrity_coverage(tmp_path, original, monkeypatch, capsys, fault):
    original.labels = []
    folder = tmp_path / "data"
    signals.export_signals(original, folder)
    archive = folder / "signals.npz"
    if fault == "meta":
        (folder / "metadata.json").unlink()
    if fault == "ordinary":
        np.savez(archive, t=np.arange(3))
    if fault == "truncated":
        archive.write_bytes(archive.read_bytes()[:90])
    if fault == "legacy":
        update(folder, lambda m: m.pop("integrity"))
    if fault == "duration":
        update(folder, lambda m: m["meta"].update(duration_s=[]))
    if fault == "camera":
        update(folder, lambda m: m.update(cameras=[{}]))
    if fault == "signals":
        with np.load(archive) as z:
            data = dict(z)
        data["t_s"][0] += 1
        np.savez(archive, **data)
    result = call(
        monkeypatch,
        capsys,
        "verify",
        "--signals",
        folder,
        code=0 if fault == "legacy" else 2,
    )
    if fault == "legacy":
        assert result["consistent"] and result["arrays_verified"] is False
    else:
        assert result is None


@pytest.mark.parametrize("name", ["metadata.json", "signals.npz"])
def test_changed_pair_during_validation(tmp_path, original, monkeypatch, name):
    from robotops import checks

    folder = tmp_path / "copy"
    signals.export_signals(original, folder)
    validate = checks.validate

    def replace(e):
        p = folder / name
        update = folder / "changed"
        update.write_bytes(p.read_bytes() + b" ")
        update.replace(p)
        return validate(e)

    monkeypatch.setattr(checks, "validate", replace)
    with pytest.raises(ValueError, match="changed"):
        signals.verify_signals(folder)


@pytest.mark.parametrize(
    "flag", ["--inputs", "--sources", "--audit", "--folder", "--root"]
)
def test_verify_signals_flags_are_exclusive(
    tmp_path, original, monkeypatch, capsys, flag
):
    folder = tmp_path / "data"
    signals.export_signals(original, folder)
    args = [flag] if flag in ("--inputs", "--sources") else [flag, folder]
    assert (
        call(monkeypatch, capsys, "verify", "--signals", folder, *args, code=2) is None
    )


def test_issues_have_bounded_sample_and_full_count(tmp_path, original):
    original.t = np.arange(32, dtype=np.float64)
    original.labels = []
    original.arrays = {"hand_confidence": np.zeros(32)}
    signals.export_signals(original, tmp_path / "copy", portable=True)
    result = signals.verify_signals(tmp_path / "copy")
    issue = next(x for x in result["issues"] if x["key"] == "hand_confidence")
    assert (
        issue["status"] == "WARN"
        and issue["count"] == 32
        and issue["frames"] == list(range(12))
    )
