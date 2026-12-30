"""Loopback-only viewer. No arbitrary filesystem or shell endpoints."""

import hashlib
import io
import json
import mimetypes
import tempfile
import threading
import webbrowser
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

from . import wire, workspace_http
from .audit_inputs import dependencies, input_fingerprint
from .camera import calibration
from .checks import label_spans, validate, wide_integer
from .data import capture_difference, catalog, load
from .frame_cache import PreviewCache
from .geometry import robot, visuals
from .playback import Playback
from .review import check_job_frame, issues, job_history, neighbors, overview
from .util import file_stamp
from .viewer_http import SHARED_PAGES, ViewerHandler, ViewerServer

WEB = Path(__file__).with_name("web")


def clean(a, precision=6, *, packed=False):
    raw = np.asarray(a).astype(float, copy=False)
    with np.errstate(over="ignore", invalid="ignore"):
        x = raw.round(precision)
    # Keep at least three significant digits for small signals.
    x = np.where((np.abs(raw) < 10 ** (3 - precision)) | ~np.isfinite(x), raw, x)
    if packed and wire.numeric is not None and wire.supported(x):
        return x
    if np.isfinite(x).all():
        return x.tolist()
    return np.where(np.isfinite(x), x, None).tolist()


def hand_rigs(e):
    """Optional EgoDex finger joints, in the same world as the wrist paths."""
    if (
        "ego" not in e.cameras
        or "camera" not in e.arrays
        or e.src.path.suffix.lower() not in (".h5", ".hdf5")
    ):
        return []
    import h5py

    rigs = []
    with h5py.File(e.src.path) as f:
        for side in ("left", "right"):
            root = side + "Hand"
            if root not in e.paths:
                continue
            positions = {}
            edges = []
            for finger in (
                "Thumb",
                "IndexFinger",
                "MiddleFinger",
                "RingFinger",
                "LittleFinger",
            ):
                parent = root
                for joint in (
                    "Metacarpal",
                    "Knuckle",
                    "IntermediateBase",
                    "IntermediateTip",
                    "Tip",
                ):
                    key = side + finger + joint
                    ds = f.get("transforms/" + key)
                    if ds is None:
                        continue
                    if (
                        not isinstance(ds, h5py.Dataset)
                        or ds.shape != (len(e), 4, 4)
                        or ds.dtype.kind not in "fiu"
                    ):
                        break
                    positions[key] = clean(ds[:, :3, 3])
                    edges.append([parent, key])
                    parent = key
            if edges:
                rigs.append(dict(root=root, points=positions, edges=edges))
    return rigs


def robot_edges(e):
    """Joint origins follow the URDF tree, including connections via fixed links."""
    return [
        [j["parent"], j["child"]]
        for j in robot(e.robot["path"])[1]
        if j["parent"] in e.robot["links"] and j["child"] in e.robot["links"]
    ]


def _series(e, *, packed=False):
    origin = int(e.t[0]) if wide_integer(e.t) else 0
    data = {}
    exact = {}
    times = capture_difference(e.t, origin) if origin else e.t
    # The clock also drives playback and the lookup of label boundaries.
    axis = times.astype(float, copy=False)
    if packed and wire.numeric is not None and wire.supported(axis):
        timeline = axis
    elif np.isfinite(axis).all():
        timeline = axis.tolist()
    else:
        timeline = np.where(np.isfinite(axis), axis, None).tolist()
    for k, v in e.arrays.items():
        if (
            not v.ndim
            or not v.size
            or len(v) != len(e)
            or v.ndim > 3
            or v[0].size > 128
        ):
            continue
        x = v.reshape(len(v), -1)
        if k.startswith("capture_ts_ns."):
            x = capture_difference(x, x[0]) * 1e-9
            data[k + " Δs"] = clean(x, 9, packed=packed)
            continue
        if wide_integer(x):
            exact[k] = x.astype(str).tolist()
        data[k] = clean(x, packed=packed)
    return dict(
        t=timeline,
        exact_integers=exact,
        paths={k: clean(x, packed=packed) for k, x in e.paths.items()},
        signals=data,
        q=clean(e.robot.get("q", []), packed=packed),
    )


def _metadata(e):
    if not len(e):
        raise ValueError("빈 에피소드입니다.")
    if e.t.ndim != 1:
        raise ValueError("시각은 1차원 숫자 배열이어야 합니다")
    origin = int(e.t[0]) if wide_integer(e.t) else 0
    spans, invalid = label_spans(e.labels, origin * 1000)
    invalid = set(invalid)
    return dict(
        id=e.src.id,
        family=e.src.family,
        title=e.src.title,
        time_origin=str(origin) if origin else None,
        clock=e.clock,
        cameras=list(e.cameras),
        streams=[v.preview() for v in getattr(e, "streams", {}).values()],
        cloud=e.meta.get("cloud"),
        cloud_parts=e.meta.get("cloud_parts", []),
        point_count=e.meta.get("point_count"),
        calibration=calibration(e),
        hands=hand_rigs(e),
        labels=[
            dict(
                start_ms=float(spans[i, 0]),
                end_ms=float(spans[i, 1]),
                label=str(row.get("label", "")),
            )
            for i, row in enumerate(e.labels)
            if i not in invalid
        ],
        checks=validate(e)
        + [
            dict(
                key="stream." + item.spec.name,
                status="WARN" if gaps else "PASS",
                note=item.spec.type + " · " + item.describe()["sync"],
                count=len(gaps),
                frames=gaps,
            )
            for item in getattr(e, "streams", {}).values()
            for gaps in [np.flatnonzero(item.lookup < 0).tolist()]
        ],
        robot=bool(e.robot.get("links")),
        names=e.robot.get("names", []),
    )


def payload(e):
    return {**_metadata(e), **_series(e)}


def _mesh(e, shapes):
    return dict(
        **shapes,
        edges=robot_edges(e),
        matrix={
            k: clean(m[:, :3, :].reshape(len(e), 12), packed=True)
            for k, m in e.robot["links"].items()
        },
    )


class StaleResult(ValueError):
    """A client tried to combine media from two different versions of a log."""


def _revision(src):
    return hashlib.sha256(
        repr((src.title, input_fingerprint(src))).encode()
    ).hexdigest()


def _snapshot(src, revision):
    """Pin eager arrays and record the identities of lazily opened directory frames."""
    ep = load(src)
    frames = {
        name: {p.name: file_stamp(p) for p in folder.glob("*.jpg")}
        for name, folder in ep.cameras.items()
        if isinstance(folder, Path) and folder.is_dir()
    }
    if revision != _revision(src):
        raise StaleResult("원본이 변경됐습니다. 새로고침 후 다시 확인하세요.")
    return ep, frames


def serve(
    port=8764,
    launch=True,
    rows=None,
    *,
    workspace=False,
    loop=False,
    machine=None,
    peer=None,
    view=None,
):
    dynamic = rows is None
    if dynamic:
        try:
            rows = catalog(diagnostics=[])
        except (OSError, ValueError):
            # The catalog route retries this read and shows a recoverable error.
            rows = {}
    playback = Playback(rewind_bytes=16 * 2**20)
    lock = threading.Lock()

    @lru_cache(2)
    def get(id, revision):
        return _snapshot(rows[id], revision)

    pinned = workspace_http.Pinned()
    versions = {}
    series_cache = wire.LastEncoding()
    mesh_cache = wire.LastEncoding()

    def episode(id, expected=None, *, refresh=False, image=None):
        with lock:
            if dynamic and id.startswith(("ws:", "vs:")):
                return pinned.episode(id, expected, refresh)
            src = rows[id]
            quick = (repr(src), tuple(file_stamp(p) for p in dependencies(src)))
            previous, revision = versions.get(id, (None, None))
            if refresh or quick != previous:
                revision = _revision(src)
                versions[id] = (quick, revision)
            if expected is not None and expected != revision:
                raise StaleResult("원본이 변경됐습니다. 새로고침 후 다시 확인하세요.")
            # A cache miss always rechecks nested files before accepting new arrays.
            ep, frames = get(id, revision)
            if image is not None:
                index, cam = image
                if cam in frames:
                    name = f"{index}.jpg"
                    path = ep.cameras[cam] / name
                    if frames[cam].get(name, (str(path), None)) != file_stamp(path):
                        raise StaleResult(
                            "원본 영상이 변경됐습니다. 새로고침 후 다시 확인하세요."
                        )
            return ep, revision

    def finding(params):
        report = params["report"][0]
        if report not in ("Validation", "Deep"):
            raise ValueError("Choose a saved report")
        result = issues(
            rows,
            report == "Deep",
            params["id"][0],
            key=params["key"][0],
            frame_offset=int(params.get("offset", ["0"])[0]),
        )
        if (
            result["report"]["state"] in ("running", "changed")
            or result["count"] != 1
            or result["items"][0]["revision"] != params["result"][0]
        ):
            raise StaleResult("검사 기록이 변경됐습니다. 검토 목록을 새로고침하세요.")
        return result["items"][0]

    previews = PreviewCache(playback)

    segment_lock = threading.Lock()

    def region(ep, params):
        from PIL import Image

        from .hub import Hub

        cam = params["cam"][0]
        frame = ep.frame(int(params["i"][0]), cam)
        if frame.width * frame.height > 4096 * 2160:
            raise ValueError("분할 미리보기는 4K 이하만 지원합니다.")
        buf = io.BytesIO()
        if "box" not in params:
            frame.save(buf, "PNG")
            return buf.getvalue(), None
        box = list(map(int, params["box"][0].split(",")))
        seed = (
            [list(map(int, params["disk"][0].split(",")))] if "disk" in params else None
        )
        with tempfile.TemporaryDirectory() as scratch:
            mask = Hub("cpu", Path(scratch)).run(
                "segment", [frame], box=box, foreground_disks=seed
            )[0]
        Image.fromarray(mask).save(buf, "PNG")
        return buf.getvalue(), int(mask.sum())

    class HTTP(ViewerHandler):
        def do_POST(self):
            if peer:
                return peer.post(self)
            return workspace_http.handle_post(self, dynamic)

        def do_GET(self):
            nonlocal rows
            try:
                url = urlparse(self.path)
                page = url.path[1:] or "index.html"
                params = parse_qs(url.query)
                expected = params.get("rev", [None])[0]
                if peer:
                    if page not in SHARED_PAGES:
                        return self.send({}, code=403)
                elif dynamic and page != "workspace" and "machine" in params:
                    return workspace_http.forward(self, page, params)
                if dynamic and page == "workspace-report":
                    return workspace_http.report(self, params)
                if page == "index.html" or (dynamic and page == "workspace"):
                    import html as markup

                    from .preferences import Preferences
                    from .preferences import load as preferences

                    data = dict(
                        current=preferences(), defaults=Preferences().model_dump()
                    )
                    encoded = markup.escape(json.dumps(data))
                    html = (
                        (WEB / "index.html")
                        .read_text()
                        .replace("<body>", f'<body data-preferences="{encoded}">')
                    )
                    if page == "workspace":
                        html = html.replace(
                            "</head>",
                            '<link rel="stylesheet" href="workspace.css"></head>',
                        ).replace(
                            "</body>",
                            '<script src="settings.js"></script><script src="usage.js"></script><script src="tasks.js"></script><script src="lineage.js"></script><script src="directory.js"></script><script src="views.js"></script><script src="workspace.js"></script></body>',
                        )
                    elif dynamic:
                        html = html.replace(
                            "<nav>",
                            '<nav><a href="workspace#datasets" style="color:var(--mint);align-self:center">← Datasets</a>',
                        )
                    return self.send(html.encode(), "text/html; charset=utf-8")
                if page in (
                    "workspace.js",
                    "tasks.js",
                    "lineage.js",
                    "directory.js",
                    "views.js",
                    "usage.js",
                    "settings.js",
                    "workspace.css",
                    "preferences.css",
                    "preferences.js",
                    "assistant.js",
                    "proposal.js",
                    "agent_review.js",
                    "derived.js",
                    "live.js",
                    "capture.js",
                    "locale.js",
                    "style.css",
                    "app.js",
                    "gaussian.js",
                    "streams.js",
                    "dock.js",
                    "signals.js",
                    "dock.css",
                    "frustum.js",
                    "projection.js",
                    "review.js",
                    "region.js",
                    "three.min.js",
                ):
                    return self.send(
                        (WEB / page).read_bytes(), mimetypes.guess_type(page)[0]
                    )
                if page == "overview":
                    return self.send(
                        overview(rows, include_jobs=params.get("reports_only") != ["1"])
                    )
                if page == "audit-sources":
                    name = params["report"][0]
                    if name not in ("Validation", "Deep") or not expected:
                        raise ValueError("Choose a saved report and revision")
                    current = catalog(diagnostics=[]) if dynamic else rows
                    try:
                        info = issues(
                            current, deep=name == "Deep", sources=True, limit=1
                        )["report"]
                    except (ValueError, OSError, KeyError, TypeError) as ex:
                        raise StaleResult(
                            "원본을 대조할 수 없습니다. 검사 상태와 결과 파일을 확인한 뒤 새로고침하세요."
                        ) from ex
                    if info["revision"] != expected:
                        raise StaleResult(
                            "검사 결과가 바뀌었습니다. 검토 목록을 새로고침하세요."
                        )
                    return self.send(dict(revision=expected, sources=info["sources"]))
                if page == "job-history":
                    return self.send(
                        job_history(
                            state=params.get("state", [None])[0],
                            query=params.get("q", [""])[0],
                            offset=int(params.get("offset", ["0"])[0]),
                        )
                    )
                if page == "issue-frames":
                    return self.send(finding(params))
                if page == "neighbors":
                    result = neighbors(
                        rows,
                        params["id"][0],
                        int(params["i"][0]),
                        revision_for=_revision,
                    )
                    if (
                        expected is not None
                        and expected != result["reference"]["revision"]
                    ):
                        raise StaleResult(
                            "기준 시연이 변경됐습니다. 새로고침 후 다시 선택하세요."
                        )
                    return self.send(result)
                if page == "catalog":
                    details = []
                    selected = rows
                    if dynamic:
                        selected = catalog(diagnostics=details)
                        with lock:
                            rows = selected
                            for key in versions.keys() - rows.keys():
                                del versions[key]
                    episodes = [
                        dict(id=s.id, family=s.family, title=s.title)
                        for s in selected.values()
                    ]
                    if params.get("details") == ["1"]:
                        # Paths and exception details stay in the local CLI.
                        notes = []
                        for d in details:
                            if d["status"] == "ok":
                                continue
                            note = {
                                k: d[k]
                                for k in (
                                    "name",
                                    "status",
                                    "episodes",
                                    "declared",
                                    "not_local",
                                    "expected_kind",
                                    "kind",
                                )
                                if k in d
                            }
                            for category in ("missing", "conflicts"):
                                if d.get(category):
                                    note[category] = len(d[category])
                            notes.append(note)
                        return self.send(dict(episodes=episodes, sources=notes))
                    return self.send(episodes)
                if page == "region":
                    if self.headers.get("X-RobotOps-Preview") != "1":
                        return self.send({}, code=403)
                    if not segment_lock.acquire(blocking=False):
                        return self.send(
                            {
                                "error": "다른 분할이 진행 중입니다. 잠시 뒤 다시 시도하세요."
                            },
                            code=409,
                        )
                    try:
                        id = params["id"][0]
                        image = (int(params["i"][0]), params["cam"][0])
                        ep, revision = episode(id, expected, image=image)
                        png, count = region(ep, params)
                        episode(id, revision, image=image)
                    finally:
                        segment_lock.release()
                    return self.send(png, "image/png", pixels=count)
                if page not in ("episode", "mesh", "frame", "frames"):
                    return self.send({}, code=404)
                id = params["id"][0]
                batch = page == "frames"
                if batch and not (
                    dynamic
                    and id.startswith(("ws:", "vs:"))
                    and expected
                    and len(params.get("cam", [])) >= 2
                ):
                    raise ValueError(
                        "Expected multiple cameras and a pinned workspace revision"
                    )
                image = (
                    (int(params["i"][0]), params["cam"][0])
                    if page in ("frame", "frames")
                    else None
                )
                e, revision = episode(
                    id, expected, refresh=page == "episode", image=image
                )
                if page == "episode":
                    obj = dict(**_metadata(e), revision=revision)
                    if dynamic and id.startswith("vs:"):
                        obj.update(id=id, frame_batch=True, view_info=e.view_info)
                        obj["cameras"].extend(e.view_cameras)
                    if dynamic and id.startswith("ws:"):
                        obj["id"] = id
                        obj["frame_batch"] = True
                        _, ref, eid = id.split(":", 2)
                        from .workspace import execute as query_workspace
                        from .workspace import transact

                        obj["workspace"] = transact(lambda s: s.saved(ref, eid))
                        saved = query_workspace(
                            "viewer-state", dict(release=ref, episode=eid)
                        )["viewer"]
                        if saved and saved["digest"] == revision:
                            obj["workspace"]["viewport"] = saved
                    if "job" in params:
                        try:
                            warning = check_job_frame(
                                e,
                                playback,
                                job_id=params["job"][0],
                                step=int(params["step"][0]),
                                prediction=int(params["prediction"][0]),
                                result=params["result"][0],
                                frame=int(params["frame"][0]),
                            )
                        except ValueError as ex:
                            raise StaleResult(str(ex)) from ex
                        episode(id, revision, refresh=True)
                        if warning:
                            obj["audit_warning"] = warning
                    if "report" in params:
                        from .report import fingerprint

                        saved = finding(params)["source"]
                        stamp = saved.get("fingerprint")
                        if (
                            saved.get("n", len(e)) != len(e)
                            or saved.get("family", e.src.family) != e.src.family
                            or saved.get("clock", e.clock) != e.clock
                            or (
                                stamp
                                and stamp
                                != fingerprint(e, params["report"][0] == "Deep")
                            )
                        ):
                            obj["audit_warning"] = (
                                "검사 당시와 원본 정보 또는 검사 코드가 다릅니다. 현재 시연을 다시 검사하세요."
                            )
                    # Recheck calibration, hands, validation and job status on
                    # every request. Only immutable in-memory arrays are shared.
                    series = series_cache.get(
                        e, lambda: wire.arrays(_series(e, packed=True))
                    )
                    return self.send(wire.combine(wire.encode(obj), series))
                if page == "mesh":
                    # visuals checks the XML and file identities on every call.
                    shapes = visuals(e.robot["path"])
                    return self.send(
                        mesh_cache.get(
                            e, lambda: wire.arrays(_mesh(e, shapes)), visuals=shapes
                        )
                    )
                return self.send(
                    *previews.read(
                        e,
                        id,
                        revision,
                        image[0],
                        params["cam"] if batch else [image[1]],
                        params.get("preview") == ["1"],
                        lambda: episode(id, revision, image=image),
                    )
                )
            except (BrokenPipeError, ConnectionResetError):
                pass
            except StaleResult as ex:
                self.send(dict(error=str(ex), stale=True), code=409)
            except Exception as ex:
                self.send(dict(error=str(ex)), code=422)

    from .live_viewer import Broker

    server = ViewerServer(port, HTTP, peer)
    server.live = None if peer else Broker()
    url = f"http://127.0.0.1:{server.server_port}{server.prefix}"
    if workspace or machine or view:
        url += "workspace"
    if machine:
        url += "?machine=" + machine
    if loop:
        url += ("&" if machine else "?") + "loop=1"
    if view:
        url += f"#viewer/{view.view}/{view.revision}"
    if peer:
        print(json.dumps(peer.handshake()), flush=True)
    else:
        print(url, flush=True)
    if launch:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        if server.live:
            server.live.close()
        server.server_close()
        playback.close()
