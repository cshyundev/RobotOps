"""Model terms are pinned independently of the runtime's default revisions."""

import re

from .util import read, write

# Exact upstream model cards checked for these repositories and revisions.
REVIEWED = {
    (
        "depth-anything/Depth-Anything-V2-Small-hf",
        "5426e4f0f36572d16453bbda7a8389317b1bef99",
    ): "Apache-2.0",
    ("facebook/dinov2-base", "f9e44c814b77203eaa57a6bdbbd535f21ede1415"): "Apache-2.0",
    (
        "google/siglip2-base-patch16-224",
        "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2",
    ): "Apache-2.0",
}


def _valid(value):
    return isinstance(value, str) and re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9.+-]{1,99}", value
    )


def terms(home, repo, revision, *, reviewed=None):
    if not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Expected a full pinned model revision")
    card = f"https://huggingface.co/{repo}/raw/{revision}/README.md"
    record = dict(repo=repo, revision=revision, card=card)
    if known := REVIEWED.get((repo, revision)):
        if reviewed is not None and reviewed != known:
            raise ValueError(f"Reviewed license differs from {known} at {card}")
        return dict(**record, license=known, review="bundled")
    path = home / "models" / "reviews" / repo / f"{revision}.json"
    if reviewed is not None:
        if not _valid(reviewed):
            raise ValueError("Use the reviewed license identifier, e.g. Apache-2.0")
        write(path, dict(**record, license=reviewed))
    if path.is_file():
        saved = read(path)
        if (
            isinstance(saved, dict)
            and _valid(saved.get("license"))
            and saved == dict(**record, license=saved["license"])
        ):
            return dict(**saved, review="local")
    raise ValueError(
        f"Review model terms at {card} before use. After approval run download with --reviewed-license ID."
    )
