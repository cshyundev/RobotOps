"""Direct checks for MCP queue selectors and per-camera inference requests."""

import pytest

from robotops import tools


@pytest.fixture
def queue(monkeypatch):
    data = [
        dict(id=f"{k:016x}", status="interrupted" if k == 12 else "queued")
        for k in range(24)
    ]
    monkeypatch.setattr(tools, "list_jobs", lambda: data)
    return data


def test_jobs_status_pages_and_state_preserve_default(queue):
    assert tools.jobs_status() == queue[:10]
    assert tools.jobs_status(offset=20) == queue[20:]
    assert tools.jobs_status(state="interrupted") == [queue[12]]
    assert tools.jobs_status(state="queued", offset=10) == queue[10:12] + queue[13:21]
    assert not tools.jobs_status(offset=80)


def test_exact_lookup_does_not_scan_queue(monkeypatch, queue):
    monkeypatch.setattr(
        tools, "list_jobs", lambda: pytest.fail("do not scan the whole queue")
    )
    monkeypatch.setattr(
        tools, "status", lambda job_id: next(q for q in queue if q["id"] == job_id)
    )
    assert tools.jobs_status(job_id=queue[16]["id"]) == [queue[16]]


@pytest.mark.parametrize(
    "bad",
    [
        dict(state="wrong"),
        dict(job_id="../not-an-id"),
        dict(offset=-1),
        dict(job_id="", offset=2),
        dict(job_id="0" * 16, state="running"),
        dict(job_id="0" * 16, offset=1),
    ],
)
def test_reject_inconsistent_filters(queue, bad):
    with pytest.raises(ValueError):
        tools.jobs_status(**bad)


@pytest.mark.parametrize("model", ["flow", "track", "embedding", "siglip", "depth"])
def test_request_keeps_explicit_camera(monkeypatch, model):
    monkeypatch.setattr(tools, "find_spec", lambda _: object())
    monkeypatch.setattr(tools, "submit", lambda s: s)
    frames = [0, 2, 5]
    spec = tools.enqueue_inference("Arm", model, frames, camera="cam-right")
    assert spec["steps"] == [
        dict(id="Arm", task="infer", frames=frames, camera="cam-right", models=[model])
    ]
    assert "camera" not in tools.enqueue_inference("Arm", model, frames)["steps"][0]


@pytest.mark.parametrize(
    "model,frames",
    [
        ("segment", [0, 1]),
        ("other", [0]),
        ("track", [1, False]),
        ("flow", [1.3, 2]),
        ("depth", list(range(33))),
        ("embedding", [-1]),
        ("embedding", []),
    ],
)
def test_invalid_selection_is_not_submitted(monkeypatch, model, frames):
    monkeypatch.setattr(tools, "find_spec", lambda _: object())
    monkeypatch.setattr(tools, "submit", lambda s: pytest.fail("invalid job accepted"))
    with pytest.raises(ValueError):
        tools.enqueue_inference("Arm", model, frames)


def test_missing_model_packages_never_start_a_worker(monkeypatch):
    monkeypatch.setattr(
        tools, "find_spec", lambda k: None if k == "torch" else object()
    )
    monkeypatch.setattr(
        tools, "submit", lambda _: pytest.fail("unexpected worker launch")
    )
    with pytest.raises(ValueError, match="models extra"):
        tools.enqueue_inference("Arm", "embedding", [0])


def test_catalog_paging_has_explicit_next_offset(monkeypatch):
    from types import SimpleNamespace

    records = {
        str(i): SimpleNamespace(id=str(i), title=f"example {i}", family="Synthetic")
        for i in range(42)
    }
    monkeypatch.setattr(tools, "catalog", lambda: records)
    page = tools.list_episodes("  SYNTHETIC ")
    assert (
        page["count"] == 42 and page["next_offset"] == 40 and len(page["items"]) == 40
    )
    last = tools.list_episodes(offset=page["next_offset"])
    assert [r["id"] for r in last["items"]] == ["40", "41"] and last[
        "next_offset"
    ] is None
    with pytest.raises(ValueError):
        tools.list_episodes(offset=-1)
