import fcntl
from pathlib import Path

import numpy as np
import pytest

from robotops import hub, review, search
from robotops.data import Source
from robotops.util import read


@pytest.fixture
def scene(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    monkeypatch.setattr(search, "STATE", tmp_path / "state", raising=False)
    monkeypatch.setattr(search, "snapshot", lambda *a: Path("local"), raising=False)
    monkeypatch.setattr(search, "snapshot_digest", lambda path: "1" * 64)
    monkeypatch.setattr(hub, "hardware", lambda: dict(device="cpu"))
    monkeypatch.setattr(
        hub, "neural_runtime", lambda: dict(torch="1", transformers="2", Pillow="3")
    )
    rows = {}
    for i, k in enumerate(("a", "b", "c")):
        f = tmp_path / (k + ".npz")
        np.savez(f, t=np.arange(4), rgb=np.full((4, 8, 8, 3), i, np.uint8))
        rows[k] = Source(k, "Local", k, f)
    monkeypatch.setattr(search, "catalog", lambda: rows)
    calls = []

    class Mock:
        def __init__(self, device):
            self.device = device

        def run(self, task, ims, **kw):
            calls.append(len(ims))
            self.last = dict(
                device=self.device,
                revision="local",
                model_sha256=kw["expected_model"],
                runtime=hub.neural_runtime(),
            )
            return np.array([[1.0, im.getpixel((0, 0))[0]] for im in ims])

        def unload(self):
            pass

    monkeypatch.setattr(search, "Hub", Mock)
    return tmp_path / "Search", rows, calls


def test_incremental(scene):
    folder, rows, calls = scene
    info = search.search_index(folder, 2)
    assert info["frames"] == 6
    search.search_index(folder, 2)
    assert len(calls) == 3
    np.savez(rows["b"].path, t=np.arange(5), rgb=np.zeros((5, 8, 8, 3), np.uint8))
    assert search.search_index(folder, 2)["reused"] == 2
    assert len(calls) == 4
    assert search.search_index(folder, 1)["reused"] == 0
    assert search.search_index(folder, 1, force=True)["reused"] == 0
    assert len(calls) == 10


def test_keep_good_index_on_failure(scene):
    folder, rows, _ = scene
    search.search_index(folder)
    original = {
        k: (folder / k).read_bytes()
        for k in ("index.html", "frames.json", "embeddings.npy")
    }
    rows["b"].path.unlink()
    with pytest.raises(RuntimeError):
        search.search_index(folder)
    assert all((folder / k).read_bytes() == v for k, v in original.items())
    assert search.search_index(folder, allow_partial=True)["episodes"] == 2
    assert read(folder / "frames.json")["errors"][0]["id"] == "b"


def test_detect_matrix_swap(scene):
    folder, rows, _ = scene
    search.search_index(folder, 1)
    np.save(folder / "embeddings.npy", np.eye(3))
    with pytest.raises(ValueError):
        review.neighbors(rows, "a", 1)


def test_index_lock_and_explicit_subset(scene):
    folder, rows, _ = scene
    folder.mkdir()
    with (folder / ".index.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(RuntimeError):
            search.search_index(folder)
    with pytest.raises(ValueError):
        search.search_index(folder, ids=["nonexistent"])
    assert search.search_index(folder, ids=["b", "c"])["episodes"] == 2
    assert [x["id"] for x in review.neighbors(rows, "b", 1)["results"]] == ["c"]


def test_corrupted_checkpoint_recomputes_only_one(scene, tmp_path):
    folder, rows, calls = scene
    search.search_index(folder, 1)
    next((tmp_path / "state/search-cache").glob("*.json")).write_bytes(b"{")
    assert search.search_index(folder, 1)["reused"] == 2
    assert len(calls) == 4
    manifest = read(folder / "frames.json")
    from robotops.util import write

    manifest["rows"].reverse()
    write(folder / "frames.json", manifest)
    with pytest.raises(ValueError):
        review.neighbors(rows, "a", 0)


def test_rewritten_data_with_same_mtime_invalidates_only_its_cache(scene):
    import os

    folder, rows, _ = scene
    search.search_index(folder, 2)
    p = rows["b"].path
    st = p.stat()
    np.savez(p, t=np.arange(4), rgb=np.full((4, 8, 8, 3), 6, np.uint8))
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert p.stat().st_size == st.st_size
    with pytest.raises(ValueError, match="b"):
        review.neighbors(rows, "b", 0)
    with pytest.raises(ValueError, match="b"):
        review.neighbors(rows, "c", 0, limit=2)
    assert search.search_index(folder, 2)["reused"] == 2
    assert len(review.neighbors(rows, "b", 0)["results"]) == 2


@pytest.mark.parametrize("failure", ["index.html", "frames.json"])
@pytest.mark.parametrize("prior", [True, False])
def test_publish_rolls_back_on_rename_failure(scene, monkeypatch, failure, prior):
    folder, rows, _ = scene
    files = ["embeddings.npy", "index.html", "frames.json"]
    if prior:
        search.search_index(folder, 1)
    previous = {k: (folder / k).read_bytes() for k in files if (folder / k).is_file()}
    original = search.os.replace

    def replace(src, dest):
        if dest == folder / failure:
            raise OSError("rename failed")
        return original(src, dest)

    monkeypatch.setattr(search.os, "replace", replace)
    with pytest.raises(OSError, match="rename failed"):
        search.search_index(folder, 3)
    assert {
        k: (folder / k).read_bytes() for k in files if (folder / k).is_file()
    } == previous
    if prior:
        assert len(review.neighbors(rows, "a", 0)["results"]) == 2


def test_source_edited_while_a_later_item_is_processed(scene, monkeypatch):
    folder, rows, _ = scene
    search.search_index(folder, 1)
    previous = (folder / "frames.json").read_bytes()
    original = search._sample

    def sample(src, *args):
        if src.id == "c":
            rows["a"].path.unlink()
        return original(src, *args)

    monkeypatch.setattr(search, "_sample", sample)
    with pytest.raises(RuntimeError, match="changed"):
        search.search_index(folder, 2)
    assert (folder / "frames.json").read_bytes() == previous


def test_search_html_navigation_and_partial_results(scene):
    sync = pytest.importorskip("playwright.sync_api")
    folder, rows, _ = scene
    rows["a"].title = "a.npz </script><script>window.injected=true</script>"
    rows["c"].path.unlink()
    search.search_index(folder, 2, allow_partial=True)
    with sync.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 600}, offline=True)
        page.set_default_timeout(3000)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto((folder / "index.html").as_uri())
        assert "1 omitted" in page.inner_text("#partial")
        assert not page.evaluate("window.injected")
        page.click("#all")
        cards = page.locator("section button")
        assert cards.count() == 4
        page.fill("#query", "a.npz")
        assert cards.count() == 2
        cards.first.click()
        assert "#a?frame=0&cam=" in page.url
        assert page.is_disabled("#prevFrame")
        page.click("#nextFrame")
        assert "#a?frame=3&cam=" in page.url
        assert page.is_disabled("#nextFrame")
        assert page.evaluate("document.documentElement.scrollWidth") <= 320
        page.click("#back")
        assert cards.count() == 2
        page.fill("#query", "nothing")
        assert page.is_visible("#empty")
        page.click("#clearQuery")
        assert cards.count() == 4
        cards.first.click()
        page.reload()
        assert page.is_disabled("#prevFrame")
        assert page.inner_text("h3") == rows["a"].title
        page.evaluate("location.hash='absent'")
        page.wait_for_selector("#notice")
        assert cards.count() == 4
        assert not errors
        browser.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", "foreign"),
        ("cam", ""),
        ("frame", False),
        ("frame", 3),
        ("family", "Other"),
        ("title", "unrelated"),
        ("thumb", "broken!"),
        ("thumb", "bm90IGEgSlBFRw=="),
        ("revision", "previous"),
        ("device", None),
        ("device", []),
        ("device", "mps"),
        ("model_sha256", "9" * 64),
        ("runtime", {"Pillow": "9"}),
    ],
)
def test_recompute_incompatible_checkpoint(scene, tmp_path, field, value):
    from robotops.util import write

    folder, rows, calls = scene
    search.search_index(folder, 2)
    manifest = read(folder / "frames.json")
    file = next((tmp_path / "state/search-cache").glob("*.json"))
    checkpoint = read(file)
    checkpoint.pop("digest")
    part = (
        checkpoint["model"]
        if field in ("revision", "device", "runtime", "model_sha256")
        else checkpoint["rows"][0]
    )
    part[field] = value
    write(file, dict(**checkpoint, digest=search._hash(checkpoint)))
    assert search.search_index(folder, 2)["reused"] == 2
    assert len(calls) == 4
    assert read(folder / "frames.json") == manifest


@pytest.mark.parametrize("name", ["index.html", "embeddings.npy", "frames.json"])
def test_detect_bad_staged_files_before_publishing(scene, monkeypatch, name):
    folder, _, _ = scene
    search.search_index(folder, 1)
    files = ("index.html", "embeddings.npy", "frames.json")
    previous = {k: (folder / k).read_bytes() for k in files}
    original = search.save

    def corrupt(stage, *args, **kwargs):
        original(stage, *args, **kwargs)
        (stage / name).write_bytes(b"{}")

    monkeypatch.setattr(search, "save", corrupt)
    with pytest.raises(ValueError):
        search.search_index(folder, 2)
    assert previous == {k: (folder / k).read_bytes() for k in files}


def test_index_binds_to_local_model_files(scene, monkeypatch):
    from robotops.search_records import verify_search

    folder, _, calls = scene
    search.search_index(folder, 1)
    assert verify_search(folder)["model_sha256"] == "1" * 64
    monkeypatch.setattr(search, "snapshot_digest", lambda path: "3" * 64)
    assert search.search_index(folder, 1)["reused"] == 0
    assert verify_search(folder)["model_sha256"] == "3" * 64
    assert len(calls) == 6
    before = (folder / "frames.json").read_bytes()
    identities = iter(["3" * 64, "4" * 64])
    monkeypatch.setattr(search, "snapshot_digest", lambda path: next(identities))
    with pytest.raises(RuntimeError, match="Model files changed"):
        search.search_index(folder, 1)
    assert (folder / "frames.json").read_bytes() == before


def test_checkpoint_resolves_actual_device_and_records_versions(scene, monkeypatch):
    from robotops.search_records import verify_search

    folder, _, calls = scene
    assert search.search_index(folder, 1, ids=["a"])["reused"] == 0
    assert search.search_index(folder, 1, ids=["a"], device="cpu")["reused"] == 1
    monkeypatch.setattr(hub, "hardware", lambda: dict(device="mps"))
    assert search.search_index(folder, 1)["reused"] == 0
    assert verify_search(folder)["device"] == "mps"
    assert search.search_index(folder, 1, device="mps")["reused"] == 3
    assert len(calls) == 4
    monkeypatch.setattr(
        hub, "neural_runtime", lambda: dict(torch="1", transformers="2", Pillow="4")
    )
    assert search.search_index(folder, 1)["reused"] == 0
    assert verify_search(folder)["runtime"]["Pillow"] == "4"


def test_index_cli_selects_backend(scene, monkeypatch, capsys):
    import sys

    from robotops import cli

    folder, _, calls = scene

    def run(device):
        monkeypatch.setattr(
            sys,
            "argv",
            ["robotctl", "index", str(folder), "--device", device, "--ids", "b"],
        )
        cli.main()
        capsys.readouterr()
        return read(folder / "frames.json")["device"]

    assert run("mps") == "mps"
    assert run("cpu") == "cpu"
    assert run("auto") == "cpu"
    assert len(calls) == 2
    with pytest.raises(SystemExit) as ex:
        run("invalid")
    assert ex.value.code == 2 and len(calls) == 2
