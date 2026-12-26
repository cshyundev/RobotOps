"""Read queue configuration before adding optional packages to a source checkout."""

import sys

import yaml

from . import jobs
from .planning import requires_models
from .util import read


def needs_models(command, arguments):
    """Only inspect built-in inference steps. The real CLI diagnoses invalid input."""

    if any(a in ("-h", "--help") for a in arguments):
        return False
    if command == "mcp":
        return not arguments
    try:
        if command == "submit":
            files = [arg for arg in arguments if arg not in ("--queue-only", "--")]
            return len(files) == 1 and requires_models(jobs.load_yaml(files[0]))
        if command in ("resume", "retry"):
            if len(arguments) != 1:
                return False
            key = arguments[0]
            start = jobs.status(key)["step"] if command == "resume" else 0
            return requires_models(read(jobs.job(key) / "job.json"), start)
        if command == "worker" and arguments:
            if len(arguments) == 2 and arguments[0] == "--id":
                key = arguments[1]
            elif len(arguments) == 1 and arguments[0].startswith("--id="):
                key = arguments[0].split("=", 1)[1]
            else:
                return False
            state = jobs.status(key)
            return state["status"] == "queued" and requires_models(
                read(jobs.job(key) / "job.json"), state["step"]
            )
        if command == "worker" and not arguments:
            for state in jobs.list_jobs():
                if state["status"] != "queued":
                    continue
                try:
                    if requires_models(
                        read(jobs.job(state["id"]) / "job.json"), state["step"]
                    ):
                        return True
                except (ValueError, OSError, TypeError, KeyError):
                    continue
    except (ValueError, OSError, TypeError, KeyError, yaml.YAMLError):
        pass
    return False


if __name__ == "__main__":
    print("models" if needs_models(sys.argv[1], sys.argv[2:]) else "base")
