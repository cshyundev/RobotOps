"""Own local job lineage. Only the explicit CLI publication path uses HTTP."""

import fcntl
import os
import tempfile
from pathlib import Path

import rfc8785

from . import jobs, receipt_http, receipts
from .util import read, write


def _verified(folder):
    if folder.is_symlink():
        raise ValueError("Linked job directory")
    state = jobs._read_state(folder, folder.name)
    receipt = receipts.build(folder, state)
    dest = folder / "lineage"
    if dest.is_symlink():
        raise ValueError("Linked receipt directory")
    if dest.exists():
        for name in ("target.json", "receipt.json", "refs.json"):
            if (dest / name).is_symlink() or not (dest / name).is_file():
                raise ValueError("Incomplete or linked receipt")
        if rfc8785.dumps(read(dest / "receipt.json")) != rfc8785.dumps(
            receipt.job
        ) or rfc8785.dumps(read(dest / "refs.json")) != rfc8785.dumps(receipt.refs):
            raise ValueError("Stored receipt or references differ from this job")
    return receipt


def describe(job_id):
    """No writes, credential lookup, network calls or raw file paths."""
    return _verified(jobs.job(job_id)).summary()


def bridge(folder, registry=None, publish=False):
    if publish and not registry:
        raise ValueError("An explicit registry URL is required to publish")
    if registry is not None:
        receipt_http.endpoint(registry)
    if folder.is_symlink():
        raise ValueError("Linked job directory")
    dest = folder / "lineage"
    with os.fdopen(
        os.open(
            folder / ".lineage.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600
        ),
        "w",
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        receipt = _verified(folder)
        target = dict(registry=registry)
        if dest.exists():
            existing = read(dest / "target.json")
            if registry is not None and existing != target:
                if existing != dict(registry=None):
                    raise ValueError("Registry mismatch")
                write(dest / "target.json", target)
        else:
            with tempfile.TemporaryDirectory(dir=folder) as stage:
                tmp = Path(stage)
                write(tmp / "refs.json", receipt.refs)
                write(tmp / "target.json", target)
                (tmp / "receipt.json").write_bytes(rfc8785.dumps(receipt.job))
                tmp.rename(dest)
        out = dict(
            receipt=str(dest / "receipt.json"), published=False, **receipt.summary()
        )
        if publish:
            response = receipt_http.publish(registry, receipt)
            out.update(published=True, response=response)
            write(dest / "publication.json", out)
        return out
