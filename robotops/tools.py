"""Local MCP endpoints. Intentionally limited to catalog IDs and model names."""

from importlib.util import find_spec

from mcp.server.fastmcp import FastMCP
from pydantic import StrictInt

from .checks import validate
from .data import catalog, load
from .hub import MODELS
from .jobs import list_jobs, status, submit
from .review import issues, neighbors

m = FastMCP("robotops")


@m.tool()
def list_episodes(query: str = "", offset: StrictInt = 0):
    """Search by ID, family or title. Page size 40."""
    if type(offset) is not int or offset < 0:
        raise ValueError("Use a non-negative offset")
    query = query.strip().casefold()
    rows = [
        dict(id=s.id, title=s.title, family=s.family)
        for s in catalog().values()
        if query in (s.id + " " + s.family + " " + s.title).casefold()
    ]
    return dict(
        count=len(rows),
        items=rows[offset : offset + 40],
        next_offset=offset + 40 if offset + 40 < len(rows) else None,
    )


@m.tool()
def check_episode(episode_id: str):
    """Quick validation. Includes up to 20 example rows per check."""
    return [{**r, "frames": r["frames"][:20]} for r in validate(load(episode_id))]


@m.tool()
def find_similar(episode_id: str, frame: StrictInt, limit: StrictInt = 8):
    """Find distinct episodes near the closest indexed frame. No inference is run."""
    return neighbors(catalog(), episode_id, frame, limit)


@m.tool()
def list_issues(
    deep: bool = False,
    episode_id: str | None = None,
    offset: StrictInt = 0,
    key: str | None = None,
    frame_offset: StrictInt = 0,
    frame_limit: StrictInt = 12,
):
    """Read 40 saved findings per page. To continue within one finding, set
    episode_id, its exact key and frame_offset to next_frame_offset. The frame_limit
    is 1..100. Check revision before combining pages from a changing report."""
    return issues(
        catalog(),
        deep,
        episode_id,
        offset=offset,
        key=key,
        frame_offset=frame_offset,
        frame_limit=frame_limit,
    )


@m.tool()
def jobs_status(
    job_id: str | None = None, state: str | None = None, offset: StrictInt = 0
):
    """Look up one exact job_id or list 10 jobs, newest first. Filter by state
    (queued, running, completed, failed, cancelled, interrupted or unreadable)
    before paging via offset. Do not combine job_id with state or pagination."""
    if type(offset) is not int or offset < 0:
        raise ValueError("Use a non-negative offset")
    if job_id is not None:
        if state is not None or offset:
            raise ValueError("Use job_id by itself")
        return [status(job_id)]
    if state is not None and state not in {
        "queued",
        "running",
        "completed",
        "failed",
        "cancelled",
        "interrupted",
        "unreadable",
    }:
        raise ValueError("Unknown job state")
    rows = list_jobs()
    if state is not None:
        rows = [row for row in rows if row["status"] == state]
    return rows[offset : offset + 10]


@m.tool()
def enqueue_inference(
    episode_id: str, model: str, frames: list[StrictInt], camera: str | None = None
):
    """Only on explicit request, run local inference for 1..32 zero-based rows.
    Use depth, embedding or siglip with local weights. CPU flow and track require
    at least two increasing rows. Omitting camera selects the first camera.
    Returns the job ID for jobs_status. No downloads."""
    if model not in MODELS and model not in {"flow", "track"}:
        raise ValueError("Choose depth, embedding, siglip, flow or track")
    if not 0 < len(frames) <= 32 or any(type(i) is not int or i < 0 for i in frames):
        raise ValueError("Select 1..32 non-negative integer rows")
    if model in MODELS and any(
        find_spec(package) is None
        for package in ("torch", "torchvision", "transformers")
    ):
        raise ValueError("Neural inference requires RobotOps with the models extra")
    step = dict(task="infer", id=episode_id, frames=frames, models=[model])
    if camera is not None:
        step["camera"] = camera
    # Submission checks row bounds, ordering, camera and model availability
    # against the same catalog used to capture the input fingerprints.
    return submit({"title": model + " · " + episode_id, "steps": [step]})


def run():
    m.run(transport="stdio")
