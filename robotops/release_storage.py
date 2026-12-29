"""Single-owner release ZIPs. Never remove a tree or follow a caller-provided delete path."""

import hashlib
import os
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from . import progress, release_data, util
from .workspace_inputs import boundary, encode, recordings

PREFIX = ".robotops-releases-"


def identity(st):
    return [st.st_dev, st.st_ino]


def source_boundaries(spec, rows):
    return [str(p.resolve()) for p in boundary(spec, rows) if p.is_dir()]


def protected(store, path):
    path = path.resolve()
    for spec in store.all("source"):
        if spec.get("path") and path.is_relative_to(Path(spec["path"]).resolve()):
            return True
    for item in store.all("source_dirs"):
        if any(path.is_relative_to(Path(root)) for root in item["roots"]):
            return True
    for body in store.all("manifest"):
        if "spec" in body and any(
            Path(key).is_relative_to(path) or path.is_relative_to(Path(key))
            for key in body["files"]
        ):
            return True
    return False


def placement(store, parents):
    bases = []
    devices = set()
    for parent in parents:
        for _, body in store.roots(parent):
            spec = body["spec"]
            sources = [s.path.resolve(strict=True) for s in recordings(spec)]
            paths = [Path(spec["path"])] if spec.get("path") else sources
            bases.extend(p.parent for p in paths)
            devices.update(p.stat().st_dev for p in paths + sources)
            devices.update(
                Path(f).stat().st_dev
                for f in body["files"]
                if not Path(f).is_relative_to(util.STATE)
            )
    if len(devices) != 1:
        raise ValueError("Combine only sources on the same machine and filesystem")
    base = bases[0].resolve(strict=True)
    if base.stat().st_dev not in devices:
        raise ValueError(
            "Release storage must share the source filesystem. Select a subfolder of the mount."
        )
    owner = store.get("machine_identity", "owner", {})
    if not owner:
        owner = store.write("machine_identity", "owner", dict(id=uuid4().hex))
    folder = base / (PREFIX + str(os.getuid()))
    if protected(store, folder):
        raise ValueError("Storage would overlap a registered source")
    return dict(machine=owner["id"], root=str(folder), base=identity(base.stat()))


@contextmanager
def directory(store, loc, create=False):
    root = Path(loc["root"])
    if (
        root.name != PREFIX + str(os.getuid())
        or root.resolve() != root
        or store.get("machine_identity", "owner")["id"] != loc["machine"]
        or protected(store, root)
    ):
        raise ValueError("Invalid or shared release location")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(root.parent, flags)
    try:
        if identity(os.fstat(parent)) != loc["base"]:
            raise ValueError("Storage changed or disconnected")
        if create:
            try:
                os.mkdir(root.name, 0o700, dir_fd=parent)
            except FileExistsError:
                pass
        fd = os.open(root.name, flags, dir_fd=parent)
        try:
            st = os.fstat(fd)
            if (
                st.st_uid != os.getuid()
                or st.st_mode & 0o077
                or st.st_dev != loc["base"][0]
            ):
                raise ValueError("Expected a private, same-volume release directory")
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def owner_tag(store, ref, loc, key):
    return dict(
        id=key,
        machine=loc["machine"],
        release=ref,
        digest=store.get("release", ref)["digest"],
    )


def signature(st):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid():
        raise ValueError("Expected an unshared regular file owned by this user")
    return dict(file=identity(st), bytes=st.st_size, mtime=st.st_mtime_ns)


def checksum(f):
    f.seek(0)
    if progress.current.get() is None:
        return hashlib.file_digest(f, "sha256").hexdigest()
    total = os.fstat(f.fileno()).st_size
    h = hashlib.sha256()
    while chunk := f.read(2**20):
        h.update(chunk)
        progress.report("checksum", bytes=f.tell(), total_bytes=total)
    return h.hexdigest()


def _create(fd, name, write, publish=None):
    flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "w+b") as f:
        original = identity(os.fstat(f.fileno()))
        try:
            write(f)
            f.flush()
            os.fsync(f.fileno())
            meta = dict(**signature(os.fstat(f.fileno())), sha256=checksum(f))
            if signature(os.stat(name, dir_fd=fd, follow_symlinks=False)) != signature(
                os.fstat(f.fileno())
            ):
                raise ValueError("Destination changed")
            if publish is not None:
                # Publish while exclusive-create cleanup still owns this exact inode.
                publish(meta)
            else:
                progress.seal()
            return meta
        except BaseException:
            if identity(os.stat(name, dir_fd=fd, follow_symlinks=False)) == original:
                os.unlink(name, dir_fd=fd)
            raise


class BudgetWriter:
    """Enforce the approved maximum before each ZIP write, including directory entries."""

    def __init__(self, file, limit):
        self.file = file
        self.limit = limit
        self.check_at = 0

    def write(self, data):
        end = self.file.tell() + len(data)
        if end > self.limit:
            raise progress.OutputBudgetExceeded(
                "ZIP output budget exceeded. Choose a shorter window or raise the budget."
            )
        if end >= self.check_at:
            stats = os.fstatvfs(self.file.fileno())
            if stats.f_bavail * stats.f_frsize < 64 * 1024**2 + len(data):
                raise progress.OutputBudgetExceeded(
                    "Insufficient space to continue the ZIP"
                )
            self.check_at = end + 8 * 1024**2
        return self.file.write(data)

    def __getattr__(self, key):
        return getattr(self.file, key)


def pack(store, ref, loc, publish=None):
    key = uuid4().hex
    tag = owner_tag(store, ref, loc, key)
    with directory(store, loc, True) as fd:
        if shutil.disk_usage(loc["root"]).free < 16 * 1024**2:
            raise ValueError("Insufficient space. Review cleanup candidates.")

        def write(file):
            task = progress.current.get()
            if task and task.max_output_bytes:
                file = BudgetWriter(file, task.max_output_bytes)
            release_data.archive(store, ref, file, tag)

        extra = dict(id=key, directory=identity(os.fstat(fd)))
        meta = _create(
            fd,
            key + ".zip",
            write,
            (lambda receipt: publish(receipt | extra)) if publish else None,
        )
        return meta | extra


def validate(store, ref, life, *, remove=False, pending=False):
    loc, meta = life["location"], life["managed"]
    key = meta["id"]
    if len(key) != 32 or not all(c in "0123456789abcdef" for c in key):
        raise ValueError("Invalid storage key")
    name = key + ".zip"
    if any(
        other.get("managed", {}).get("file") == meta["file"]
        and other["release"] != ref
        and not store.get("deleted", other["release"], {})
        for other in store.all("life")
    ):
        raise ValueError("Shared release object")
    with directory(store, loc) as fd:
        if identity(os.fstat(fd)) != meta["directory"]:
            raise ValueError("Release directory changed")

        def check(st):
            if not signature(st).items() <= meta.items():
                raise ValueError("Managed file was replaced or changed")

        try:
            check(os.stat(name, dir_fd=fd, follow_symlinks=False))
        except FileNotFoundError:
            if pending:
                return False
            raise
        with os.fdopen(
            os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb"
        ) as f:
            check(os.fstat(f.fileno()))
            if checksum(f) != meta["sha256"]:
                raise ValueError("Managed checksum changed")
            with ZipFile(f) as archive:
                if (
                    archive.read("owner.json")
                    != encode(owner_tag(store, ref, loc, key)).encode()
                ):
                    raise ValueError("Release ownership mismatch")
            check(os.fstat(f.fileno()))
            check(os.stat(name, dir_fd=fd, follow_symlinks=False))
            if remove:
                os.unlink(name, dir_fd=fd)
            return True


def export(store, q):
    out = Path(q.out).expanduser()
    parent = out.parent.resolve(strict=True)
    if (
        not out.name
        or protected(store, parent / out.name)
        or any(p.startswith(PREFIX) for p in parent.parts)
        or parent.is_relative_to(util.STATE.resolve())
    ):
        raise ValueError("Choose a new file outside sources, state and release storage")

    def write(f):
        if q.format == "recipe":
            f.write(encode(release_data.recipe(store, q.release)).encode())
        else:
            release_data.archive(store, q.release, f, None)

    fd = os.open(parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        return dict(out=str(parent / out.name), **_create(fd, out.name, write))
    finally:
        os.close(fd)
