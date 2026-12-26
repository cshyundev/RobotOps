"""Search consumers must agree on the same trustworthy, finite cosine vectors."""

import numpy as np
import pytest

from robotops import review, search
from robotops.data import Source
from robotops.util import read, write


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path))
    folder = tmp_path / "Search"
    folder.mkdir()
    catalog = {}
    for k in "abc":
        source = tmp_path / f"{k}.npz"
        source.touch()
        catalog[k] = Source(k, "Local", k, source)
    rows = [
        dict(id=k, frame=i, title=k, cam="rgb", family="Local", thumb="")
        for i, k in enumerate("abc")
    ]
    write(folder / "frames.json", dict(rows=rows))
    np.save(folder / "embeddings.npy", np.eye(3))
    return folder, catalog, rows


@pytest.mark.parametrize(
    "matrix",
    [
        np.zeros((3, 2)),
        np.eye(3, dtype=bool),
        np.eye(3, dtype=complex),
        np.full((3, 2), "1"),
        np.full((3, 2), np.nan),
        np.ones((3, 0)),
        np.ones((3, 2, 1)),
        np.array([[1.0, 0.0], [0.0, 0.0], [1.0, 0.0]]),
    ],
)
def test_invalid_index_vectors(setup, matrix):
    folder, catalog, _ = setup
    np.save(folder / "embeddings.npy", matrix)
    with pytest.raises(ValueError):
        review.neighbors(catalog, "a", 0)


@pytest.mark.parametrize("case", ["npz", "empty", "missing", "header", "extra"])
def test_invalid_matrix_file(setup, case):
    folder, catalog, _ = setup
    dest = folder / "embeddings.npy"
    if case == "npz":
        with dest.open("wb") as f:
            np.savez(f, x=np.eye(3))
    elif case == "empty":
        dest.write_bytes(b"")
    elif case == "header":
        dest.write_bytes(b"\x93NUMPY\x01\x00")
    elif case == "extra":
        dest.write_bytes(dest.read_bytes() + b"garbage")
    else:
        dest.unlink()
    with pytest.raises(ValueError):
        review.neighbors(catalog, "a", 0)


@pytest.mark.parametrize("bad", [None, [], {"rows": None}, {"rows": [1, 2, 3]}])
def test_invalid_metadata(setup, bad):
    folder, catalog, _ = setup
    write(folder / "frames.json", bad)
    with pytest.raises(ValueError):
        review.neighbors(catalog, "a", 0)


@pytest.mark.parametrize(
    "override",
    [
        dict(id=[]),
        dict(frame=True),
        dict(frame=-1),
        dict(frame=0.5),
        dict(frame="9"),
        dict(cam=None),
        dict(frame=0, id="a"),
        dict(similarity=1),
    ],
)
def test_reject_malformed_or_duplicate_sample(setup, override):
    folder, catalog, rows = setup
    rows[1].update(override)
    write(folder / "frames.json", dict(rows=rows))
    with pytest.raises(ValueError):
        review.neighbors(catalog, "a", 0)


def test_legacy_cosine_stable_for_nonunit_and_extreme_vectors(setup):
    folder, catalog, rows = setup
    for scale in [2.0, 1e-300, 1e300]:
        np.save(
            folder / "embeddings.npy",
            np.array([[scale, 0.0], [scale, scale], [-scale, 0.0]]),
        )
        ans = review.neighbors(catalog, "a", 0)
        assert [r["similarity"] for r in ans["results"]] == [0.70711, -1.0]
        assert ans["warnings"]


def build(setup, partial=False):
    folder, catalog, rows = setup
    if partial:
        rows = rows[:2]
    errors = [dict(id="c", error="missing")] if partial else []
    search.save(
        folder,
        rows,
        list(np.eye(3)[: len(rows)]),
        dict(device="cpu", revision="local"),
        errors,
        3,
        stamps={r["id"]: search.source_stamp(catalog[r["id"]]) for r in rows},
    )
    return folder, catalog, read(folder / "frames.json")


@pytest.mark.parametrize(
    "bad",
    [
        "digest",
        "matrix_sha256",
        "bad_count",
        "missing_stamp",
        "duplicate",
        "inconsistent_skips",
    ],
)
def test_malformed_signed_metadata(setup, bad):
    folder, catalog, manifest = build(setup)
    if bad in ("digest", "matrix_sha256"):
        manifest.pop(bad)
    else:
        if bad == "bad_count":
            manifest["sampled_episodes"] = 2
        if bad == "missing_stamp":
            manifest["source_stamps"].pop("c")
        if bad == "duplicate":
            manifest["rows"][2] = manifest["rows"][1]
        if bad == "inconsistent_skips":
            manifest["errors"] = [dict(id="a", error="failed")]
        manifest.pop("digest")
        manifest["digest"] = search._hash(manifest)
    write(folder / "frames.json", manifest)
    with pytest.raises(ValueError):
        review.neighbors(catalog, "a", 0)


def test_verify_partial_and_current_sources(setup):
    from robotops.search_records import verify_search

    folder, catalog, _ = build(setup, partial=True)
    result = verify_search(folder, catalog)
    assert result["consistent"] and not result["complete"] and result["html_verified"]
    assert result["sources"] == dict(matched=2, differences=[])
    assert result["frames"] == result["episodes"] == 2 and result["source_count"] == 3
    assert review.neighbors(catalog, "a", 0)["warnings"]
    catalog["a"].path.write_bytes(b"changed")
    del catalog["b"]
    assert verify_search(folder, catalog)["sources"]["differences"] == [
        dict(id="a", reason="changed_source"),
        dict(id="b", reason="unavailable"),
    ]
    assert "sources" not in verify_search(folder)
    (folder / "index.html").write_text("updated")
    with pytest.raises(ValueError, match="HTML"):
        verify_search(folder)


def test_legacy_no_hash_is_not_verification_of_the_source(setup):
    from robotops.search_records import verify_search

    folder, catalog, _ = setup
    info = verify_search(folder, catalog)
    assert info["consistent"] and not info["checksums"] and not info["html_verified"]
    assert info["sources"]["matched"] == 0
    assert {row["reason"] for row in info["sources"]["differences"]} == {
        "no_fingerprint"
    }


def test_signed_invalid_norm(setup):
    folder, catalog, manifest = build(setup)
    np.save(folder / "embeddings.npy", np.eye(3) * 2.0)
    from robotops.util import sha

    manifest.pop("digest")
    manifest["matrix_sha256"] = sha(folder / "embeddings.npy")
    write(folder / "frames.json", dict(**manifest, digest=search._hash(manifest)))
    with pytest.raises(ValueError):
        review.neighbors(catalog, "a", 0)


def test_float32_normalization_preserves_existing_search_artifacts():
    from robotops.search_records import normalized

    values = np.random.default_rng(17).normal(size=(7, 768)).astype(np.float32)
    expected = values / np.linalg.norm(values, axis=1, keepdims=True)
    np.testing.assert_array_equal(normalized(values), expected)
    for scale in [1.0e-30, 1.0e30]:
        x = normalized(values * np.float32(scale))
        np.testing.assert_allclose(np.linalg.norm(x, axis=1), 1, rtol=1.0e-6)
