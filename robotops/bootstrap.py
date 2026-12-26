"""Read queue configuration before adding optional packages to a source checkout."""

import sys

import yaml

from . import jobs
from .hub import MODELS
from .planning import config
from .util import read


def needs_models(command, arguments):
    """Only inspect built-in inference steps. The real CLI diagnoses invalid input."""

    def neural(spec):
        return any(
            step["task"] == "infer" and any(name in MODELS for name in step["models"])
            for step in config(spec)["steps"]
        )

    if any(a in ("-h", "--help") for a in arguments):
        return False
    try:
        if command == "submit":
            files = [arg for arg in arguments if arg not in ("--queue-only", "--")]
            return len(files) == 1 and neural(jobs.load_yaml(files[0]))
        if command in ("resume", "retry"):
            return len(arguments) == 1 and neural(
                read(jobs.job(arguments[0]) / "job.json")
            )
        if command == "worker":
            for state in jobs.list_jobs():
                if state["status"] != "queued":
                    continue
                try:
                    if neural(read(jobs.job(state["id"]) / "job.json")):
                        return True
                except (ValueError, OSError, TypeError, KeyError):
                    continue
    except (ValueError, OSError, TypeError, KeyError, yaml.YAMLError):
        pass
    return False


if __name__ == "__main__":
    print("models" if needs_models(sys.argv[1], sys.argv[2:]) else "base")
