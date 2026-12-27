import json
import sys
from pathlib import Path

import httpx
import pytest

from robotops import artifacts, jobs, receipt_http, util, workspace
from robotops.lineage import bridge
from robotops.receipts import identifier


def test_receipt_rejects_changed_outputs_before_contact(tmp_path, monkeypatch):
    monkeypatch.setattr(
        receipt_http, "publish", lambda *args: pytest.fail("must reject locally")
    )
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    id = jobs.submit(
        dict(
            steps=[
                dict(
                    task="command",
                    argv=[sys.executable, "-c", "open('out','w').write('valid')"],
                )
            ]
        ),
        False,
    )
    jobs.worker()
    folder = jobs.job(id)
    url = "http://127.0.0.1:1"
    from concurrent.futures import ThreadPoolExecutor

    from robotops.util import read, write

    with ThreadPoolExecutor(4) as pool:
        records = list(pool.map(lambda _: bridge(folder, url), range(8)))
    assert all(item == records[0] for item in records)
    with pytest.raises(ValueError, match="Registry mismatch"):
        bridge(folder, url + "/other", True)
    for name in ("receipt", "refs"):
        f = folder / "lineage" / (name + ".json")
        original = read(f)
        write(f, dict(original, title="modified") if name == "receipt" else [])
        with pytest.raises(ValueError, match="differ"):
            bridge(folder, url, True)
        write(f, original)
    (folder / "step-00/out").write_text("stale")
    with pytest.raises(ValueError, match="step-00/out"):
        bridge(folder, url, True)


@pytest.fixture
def completed(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    monkeypatch.setattr(util, "STATE", tmp_path)
    monkeypatch.setenv("ROBOTOPS_ARTIFACTS", str(tmp_path / "artifacts"))
    key = jobs.submit(
        dict(
            steps=[
                dict(
                    task="command",
                    argv=[sys.executable, "-c", "open('out','w').write('valid')"],
                )
            ]
        ),
        launch=False,
    )
    assert jobs.run_one(key)["status"] == "completed"
    return jobs.job(key)


def test_native_lineage(completed):
    execute = workspace.execute
    q = dict(job=completed.name)
    summary = execute("job-lineage", q)
    assert summary["files"] and not (completed / "lineage").exists()
    first = bridge(completed)
    assert first == bridge(completed)
    assert (
        first["receipt_id"]
        == identifier(util.read(Path(first["receipt"])))
        == summary["receipt_id"]
    )
    assert not first["published"]
    project = dict(project="lab")
    execute("project", dict(**project, title="Review"))

    def create(**kwargs):
        stage = artifacts.execute("begin", dict(**project, name="sample", **kwargs))
        (Path(stage["path"]) / "info").write_text("metadata")
        artifacts.execute("commit", dict(artifact=stage["artifact"]))
        return stage["artifact"]

    source = create()
    execute(
        "run",
        dict(
            **project,
            run="test",
            experiment="probe",
            artifacts=[source],
            summary="",
            **q,
        ),
    )
    output = create(run="test")
    row = execute("job-lineage", q)["runs"][0]
    assert row["pinned"] and source in row["artifact_pins"] and output in row["outputs"]
    (completed / "lineage").rename(completed / "previous")
    path = completed / "state.json"
    util.write(path, dict(util.read(path), title="altered"))
    with pytest.raises(ValueError, match="registered run"):
        execute("job-lineage", q)


def test_v1_http_compatibility(completed, monkeypatch):
    import hashlib

    import rfc8785

    url = "https://example.invalid/prefix"
    monkeypatch.setenv("ROBOTOPS_REGISTRY_URL", url)
    monkeypatch.setenv("ROBOTOPS_REGISTRY_TOKEN", "temporary")
    calls = []

    def handle(request):
        assert request.headers["Authorization"] == "Bearer temporary"
        data = json.loads(request.content)
        assert (
            data["id"]
            == "sha256:"
            + hashlib.sha256(
                rfc8785.dumps(data.get("artifact", data.get("receipt")))
            ).hexdigest()
        )
        if request.url.path == "/prefix/v1/artifacts":
            return httpx.Response(200, json={"artifact_id": data["id"]})
        assert request.url.path == "/prefix/v1/jobs"
        job = data["receipt"]
        assert job["started_at"].endswith("Z") and job["outputs"]["results"][
            "uses"
        ] == ["settings"]
        response = dict(
            job_id=job["job_id"],
            run_id=job["run_id"],
            job_release_id=data["id"],
            replayed=bool(calls),
            outputs={
                "results": dict(
                    type="output", job_release_id=data["id"], output_key="results"
                )
            },
        )
        calls.append(data["id"])
        return httpx.Response(200, json=response)

    client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )
    local = bridge(completed)
    assert bridge(completed, url, True)["published"]
    assert bridge(completed, url, True)["response"]["replayed"]
    assert calls == [local["receipt_id"]] * 2


@pytest.mark.parametrize(
    "url",
    [
        "http://example.invalid",
        "https://example.invalid/?secret=x",
        "https://user@example.invalid",
        "file:///tmp/x",
        "https://example.invalid/#a",
    ],
)
def test_invalid_registry(url):
    with pytest.raises(ValueError):
        receipt_http.endpoint(url)


def test_publication_controls(completed, monkeypatch):
    target = "https://example.invalid"
    with pytest.raises(ValueError, match="explicit"):
        bridge(completed, None, True)
    monkeypatch.setenv("ROBOTOPS_REGISTRY_TOKEN", "temporary")
    monkeypatch.setenv("ROBOTOPS_REGISTRY_URL", "https://other.invalid")
    with pytest.raises(ValueError, match="matching"):
        bridge(completed, target, True)
    monkeypatch.setenv("ROBOTOPS_REGISTRY_URL", target)

    def handle(request):
        return httpx.Response(307, headers={"Location": "https://other.invalid"})

    client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: client(transport=httpx.MockTransport(handle), **kw),
    )
    with pytest.raises(ValueError, match="307"):
        bridge(completed, target, True)
    assert not (completed / "lineage/publication.json").exists()


def test_worker_env_omits_registry_credentials(monkeypatch):
    from robotops.jobs import _env

    monkeypatch.setenv("ROBOTOPS_REGISTRY_TOKEN", "private")
    assert "ROBOTOPS_REGISTRY_TOKEN" not in _env()
