"""Local MCP endpoints. Intentionally limited to catalog IDs and model names."""

from mcp.server.fastmcp import FastMCP

from .checks import validate
from .data import catalog, load
from .hub import MODELS
from .jobs import list_jobs, submit
from .review import issues, neighbors

m = FastMCP("robotops")


@m.tool()
def list_episodes(query: str = "", offset: int = 0):
    """Search by ID, family or title. Page size 40."""
    rows = [
        dict(id=s.id, title=s.title, family=s.family)
        for s in catalog().values()
        if query.lower() in (s.id + " " + s.family + " " + s.title).lower()
    ]
    return dict(count=len(rows), items=rows[max(0, offset) : max(0, offset) + 40])


@m.tool()
def check_episode(episode_id: str):
    """Quick validation. Includes up to 20 example rows per check."""
    return [{**r, "frames": r["frames"][:20]} for r in validate(load(episode_id))]


@m.tool()
def find_similar(episode_id: str, frame: int, limit: int = 8):
    """Find distinct episodes near the closest indexed frame. No inference is run."""
    return neighbors(catalog(), episode_id, frame, limit)


@m.tool()
def list_issues(
    deep: bool = False,
    episode_id: str | None = None,
    offset: int = 0,
    key: str | None = None,
    frame_offset: int = 0,
    frame_limit: int = 12,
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
def jobs_status():
    """Return current queue and last 10 jobs."""
    return list_jobs()[:10]


@m.tool()
def enqueue_inference(episode_id: str, model: str, frames: list[int]):
    """Queue a local inference job on explicit user request. No model downloads."""
    if (
        model not in MODELS
        or episode_id not in catalog()
        or not 0 < len(frames) <= 32
        or min(frames) < 0
    ):
        raise ValueError("Invalid selection")
    return submit(
        {
            "title": model + " · " + episode_id,
            "steps": [dict(task="infer", id=episode_id, frames=frames, models=[model])],
        }
    )


def run():
    m.run(transport="stdio")
