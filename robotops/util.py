import hashlib
import json
import os
import tempfile
from pathlib import Path

STATE = (
    Path(os.getenv("ROBOTOPS_HOME", Path.home() / ".local/share/robotops"))
    .expanduser()
    .resolve()
)


def file_stamp(path):
    """Local identity and change times, including replacement at a reused path."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return str(path), None
    return (
        str(path),
        stat.st_mtime_ns,
        stat.st_size,
        stat.st_ctime_ns,
        stat.st_dev,
        stat.st_ino,
    )


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    raw = json.dumps(
        value, ensure_ascii=False, allow_nan=False, indent=2, default=str
    ).encode()
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(raw)
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
