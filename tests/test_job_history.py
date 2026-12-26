"""Read-only experiment history over paged local queue snapshots."""

import json

import pytest

from robotops import jobs, review
from robotops.util import sha, write


def key(i):
    return f"{i:016x}"


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setenv("ROBOTOPS_REPORTS", str(tmp_path / "reports"))
    for i in range(66):
        folder = jobs.job(key(i))
        write(
            folder / "state.json",
            dict(
                id=key(i),
                title=f"임시 Robot #{i}",
                created=f"{i:02}",
                status={0: "queued", 1: "running", 65: "unknown"}.get(i, "completed"),
                step=0 if i < 2 else 1,
                total=1,
                private="do-not-send",
            ),
        )
    return jobs.ROOT


def test_pages(history, monkeypatch):
    first = review.job_history()
    assert (first["total"], first["matched"], first["limit"]) == (66, 66, 30)
    assert first["states"] == dict(running=1, queued=1, completed=63, unreadable=1)
    assert [j["id"] for j in first["jobs"][:3]] == [key(1), key(0), key(64)]
    assert "do-not-send" not in json.dumps(first)
    cards = [j for i in (0, 30, 60) for j in review.job_history(offset=i)["jobs"]]
    assert len(cards) == len({j["id"] for j in cards}) == 66
    bad = review.job_history(state="unreadable")
    assert bad["jobs"] == [cards[-1]] and cards[-1]["id"] == key(65)
    assert all(
        j["status"] == "completed"
        for j in review.job_history(state="completed")["jobs"]
    )
    assert (
        review.job_history(state="completed", query="  임시 robot #1 ", offset=60)[
            "matched"
        ]
        == 10
    )
    found = review.job_history(query=key(11).upper(), offset=60)
    assert found["offset"] == 0 and found["jobs"][0]["title"] == "임시 Robot #11"
    assert not review.job_history(state="failed", offset=30)["jobs"]
    monkeypatch.setattr(
        jobs, "list_jobs", lambda: pytest.fail("report tab scanned queue")
    )
    assert not review.overview({}, include_jobs=False)["jobs"]


@pytest.mark.parametrize(
    "params", [dict(offset=-30), dict(offset=True), dict(offset=1), dict(state="bogus")]
)
def test_invalid_options(params, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    with pytest.raises(ValueError):
        review.job_history(**params)


def test_deferred_runtime(history, monkeypatch):
    folder = jobs.job(key(0))
    write(
        folder / "job.json",
        dict(steps=[dict(task="infer", id="a", models=["embedding"])]),
    )
    write(
        folder / "state.json",
        dict(jobs.status(key(0)), spec_sha256=sha(folder / "job.json")),
    )
    monkeypatch.setattr(jobs, "missing_model_packages", lambda: ["torch"])
    result = review.job_history()
    assert result["missing_model_packages"] == ["torch"]
    assert [j["id"] for j in result["jobs"] if j["waiting_for_models"]] == [key(0)]
    monkeypatch.setattr(jobs, "missing_model_packages", lambda: [])
    assert not any(j["waiting_for_models"] for j in review.job_history()["jobs"])


def test_bad_predictions_confined_to_affected_page(history):
    folder = jobs.job(key(2))
    good = dict(
        task="segment",
        episode="test",
        device="cpu",
        frames=[0, 2],
        foreground_pixels=[1, 0],
        file="do-not-send",
    )
    for i, data in enumerate(
        (
            [good, dict(good, foreground_pixels=[1])],
            [good],
            {},
            [dict(good, frames=[False])],
        )
    ):
        write(folder / f"step-{i:02}" / "predictions.json", data)
    path = folder / "step-04/predictions.json"
    path.parent.mkdir()
    path.symlink_to(folder / "step-01/predictions.json")
    assert not review.job_history()["errors"]
    page = review.job_history(query=key(2))
    assert len(page["errors"]) == 4
    outputs = page["jobs"][0]["outputs"]
    assert len(outputs) == 1 and outputs[0]["foreground_pixels"] == [1, 0]
    assert "do-not-send" not in json.dumps(page)


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    from pathlib import Path

    import numpy as np

    from robotops import evidence, inputs
    from robotops.data import Episode, Source
    from robotops.playback import Playback

    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    folder = jobs.job(key(13))
    row = dict(
        id=key(13), status="completed", created="now", step=1, total=1, step_sha256=[]
    )
    rgb = np.zeros((7, 5, 8, 3), dtype=np.uint8)
    ep = Episode(
        Source("one", "Local", "one", Path("x")),
        np.arange(7) * 0.2,
        "recorded",
        cameras=dict(rgb=rgb, right=rgb.copy()),
    )
    frames = [1, 4, 6]
    inputs0, _ = inputs.capture(ep, "right", frames)
    sample = dict(
        task="segment",
        device="cpu",
        episode="one",
        camera="right",
        frames=frames,
        foreground_pixels=[30, 0, 20],
        **inputs0,
    )
    write(folder / "step-00/predictions.json", [sample])
    evidence.record(folder, row, 0)
    write(folder / "state.json", row)
    item = review.job_history()["jobs"][0]["outputs"][0]
    assert item["sealed"] and item["foreground_pixels"] == [30, 0, 20]
    playback = Playback()

    def check(**kwargs):
        params = dict(
            job_id=key(13), step=0, prediction=0, frame=4, result=item["result"]
        )
        return review.check_job_frame(ep, playback, **(params | kwargs))

    yield ep, folder, check
    playback.close()


def test_jump_scopes_pixels_to_one_camera_and_times_to_selection(recorded):
    ep, folder, check = recorded
    ep.cameras["rgb"][4] += 100
    ep.cameras["right"][1] += 100
    ep.t[2] += 0.1
    assert check() is None
    with pytest.raises(ValueError, match="영상"):
        check(frame=1)
    ep.t[6] += 0.1
    with pytest.raises(ValueError, match="시간축"):
        check()


@pytest.mark.parametrize(
    "changes",
    [
        dict(job_id="../"),
        dict(result="wrong"),
        dict(step=-1),
        dict(prediction=-1),
        dict(frame=0),
    ],
)
def test_reject_other_job_selection(recorded, changes):
    _, _, check = recorded
    with pytest.raises(ValueError, match="기록"):
        check(**changes)


@pytest.mark.parametrize("file", ["step-00/predictions.json", "evidence/step-00.json"])
def test_metadata_modified_after_completion(recorded, file):
    _, folder, check = recorded
    target = folder / file
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(ValueError, match="기록"):
        check()
    result = review.job_history()
    assert result["errors"] and not result["jobs"][0]["outputs"]


def test_older_predictions_annotated(recorded):
    ep, folder, check = recorded
    state = jobs.status(folder.name)
    state.pop("step_sha256")
    write(folder / "state.json", state)
    assert "완료된 단계" in check()
    target = folder / "step-00/predictions.json"
    rows = json.loads(target.read_bytes())
    del rows[0]["images_sha256"]
    write(target, rows)
    assert "입력 해시" in check(result=sha(target))
