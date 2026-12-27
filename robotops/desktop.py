"""Private backend for the macOS window. Only the parent selects a local path."""

import hashlib
import os
import signal
import sys
import threading
from pathlib import Path

from .data import catalog, discover
from .viewer import serve


def selection(mode, path=None):
    if mode == "open":
        folder = Path(path).resolve(strict=True)
        prefix = "opened-" + hashlib.sha256(os.fsencode(folder)).hexdigest()[:16]
        found = discover(folder, prefix)
        rows = {src.id: src for src in found}
        if not rows:
            raise ValueError("No supported recordings were found in this folder.")
        if len(rows) != len(found):
            raise ValueError("Duplicate episode identifiers in this dataset.")
        return rows, False
    if mode == "auto":
        diagnostics = []
        rows = catalog(diagnostics=diagnostics)
        # Keep diagnostics visible if a registered source has gone missing.
        return None, not rows and not diagnostics
    if mode in ("workspace", "library", "demo"):
        return None, mode == "demo"
    raise ValueError("Unknown desktop mode")


def _watch_parent():
    # The app holds the only writer. Closing the pipe also covers a crashed GUI.
    if not os.read(0, 1):
        os.kill(os.getpid(), signal.SIGTERM)


def main():
    # Let the viewer and SSH tunnel finalizers run on app shutdown.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    threading.Thread(target=_watch_parent, daemon=True).start()
    try:
        rows, demo = selection(*sys.argv[1:])
        serve(port=0, launch=False, rows=rows, demo=demo)
    except KeyboardInterrupt:
        return
    except Exception as exc:
        print("ERROR " + " ".join(str(exc).split())[:300], flush=True)
        raise


if __name__ == "__main__":
    main()
