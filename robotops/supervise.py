"""POSIX step guard. The worker owns the only write end of our stdin pipe.

Run as a standalone stdlib-only script. Keep the inherited queue lock until the
step's process group exits. A killed worker closes the pipe in the kernel.
"""

import os
import select
import signal
import subprocess
import sys
import time


def _probe_group(pid, deadline):
    # On macOS a just-terminated group can briefly report EPERM before ESRCH.
    # Retry only the existence probe. A lasting denial is still a step failure.
    while True:
        try:
            os.killpg(pid, 0)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.04)


def terminate_group(child):
    try:
        os.killpg(child.pid, signal.SIGTERM)
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            child.poll()
            _probe_group(child.pid, deadline)
            time.sleep(0.04)
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait()


def main():
    if select.select([0], [], [], 0)[0]:
        return 125
    proc = subprocess.Popen(
        sys.argv[1:],
        stdin=subprocess.DEVNULL,
        stdout=sys.stderr,
        stderr=sys.stderr,
        start_new_session=True,
    )
    try:
        print(proc.pid, flush=True)
        while proc.poll() is None:
            if select.select([0], [], [], 0.05)[0]:
                print("Worker stopped or requested cancellation", file=sys.stderr)
                return 125
        return proc.returncode if proc.returncode >= 0 else 128 - proc.returncode
    finally:
        # The leader can exit successfully while its descendants still write.
        # Close the entire process group before the worker snapshots results.
        terminate_group(proc)


if __name__ == "__main__":
    sys.exit(main())
