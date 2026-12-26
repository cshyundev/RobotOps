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


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(
            json.dumps(
                value, ensure_ascii=False, allow_nan=False, indent=2, default=str
            ).encode()
        )
    os.replace(f.name, path)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
