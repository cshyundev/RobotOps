"""Check bootstrap selection without resolving packages or touching user's state."""

import os
import shutil
import subprocess
from pathlib import Path


def copy_launcher(root, script):
    (root / "video").mkdir()
    for name in ("backend.py", "pyproject.toml"):
        (root / "video" / name).write_text("fixture")
    shutil.copy2(Path(__file__).resolve().parents[1] / "robotctl", script)


def test_portable_launcher(tmp_path):
    root = tmp_path / "project with spaces"
    root.mkdir()
    script = root / "robotctl"
    copy_launcher(root, script)
    (root / "uv.lock").write_text("lock one")
    (root / "pyproject.toml").write_text("metadata")
    link = tmp_path / "run"
    link.symlink_to("project with spaces/robotctl")
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
printf '%s\\n' "$*" >> "$LOG"
mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"
printf '#!/bin/sh\\nprintf "%%s\\\\n" "$PWD" "$@"\\n' > "$UV_PROJECT_ENVIRONMENT/bin/python"
chmod +x "$UV_PROJECT_ENVIRONMENT/bin/python"
ln -sf python "$UV_PROJECT_ENVIRONMENT/bin/robotctl"
""")
    uv.chmod(0o755)
    log = tmp_path / "calls"
    env = dict(
        os.environ,
        HOME=str(tmp_path),
        PATH=str(tmp_path) + ":" + os.environ["PATH"],
        LOG=str(log),
        ROBOTOPS_MODELS="auto",
    )

    def run(cmd, *args):
        r = subprocess.run(
            [str(link), cmd, *args, "arg with spaces"],
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )
        assert r.stdout.splitlines() == [
            str(tmp_path.resolve()),
            "-m",
            "robotops.cli",
            cmd,
            *args,
            "arg with spaces",
        ]
        return log.read_text().splitlines()

    assert "--extra" not in run("selftest")[0]
    assert len(run("view")) == 1
    assert len(run("plan")) == 1
    assert len(run("submit")) == 1
    assert len(run("doctor")) == 1
    assert len(run("doctor", "--gpu", "--help")) == 1
    assert "--extra models" in run("doctor", "--gpu")[-1]
    assert "--extra models" in run("gpu")[-1]
    assert len(run("catalog")) == 2
    (root / "uv.lock").write_text("lock two")
    assert len(run("catalog")) == 3
    env["ROBOTOPS_MODELS"] = "0"
    assert len(run("plan")) == 3


def test_bootstrap_reads_neural_steps(tmp_path, monkeypatch):
    from robotops import jobs
    from robotops.bootstrap import needs_models
    from robotops.util import write

    monkeypatch.setattr(jobs, "ROOT", tmp_path / "jobs")
    file = tmp_path / "spec with spaces.yaml"
    step = dict(task="infer", id="sample", frames=[0, 1], models=["flow"])
    spec = {"steps": [step]}
    write(file, spec)
    assert not needs_models("submit", [str(file)])
    step["models"] = ["flow", "embedding"]
    write(file, spec)
    assert needs_models("submit", ["--queue-only", str(file)])
    assert not needs_models("submit", ["--help"])
    assert not needs_models("worker", [])
    for i in range(2):
        folder = jobs.job(str(i) * 16)
        write(
            folder / "state.json",
            dict(status="queued", step=0, total=1, created="today", id=folder.name),
        )
        write(folder / "job.json", spec if i else {})
    assert needs_models("worker", [])
    assert not needs_models("worker", ["--unexpected"])
    assert needs_models("resume", ["1" * 16])
    assert needs_models("retry", ["1" * 16])
    file.write_text("{")
    assert not needs_models("submit", [str(file)])


def test_optional_upgrade_is_retryable_and_cannot_hide_required_failures(tmp_path):
    root = tmp_path / "offline install"
    root.mkdir()
    ctl = root / "robotctl"
    copy_launcher(root, ctl)
    (root / "uv.lock").write_text("lock")
    (root / "pyproject.toml").write_text("project")
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
case "$*" in
  *"extra models"*) if [ "$MODEL_RC" != 0 ]; then exit "$MODEL_RC"; fi ;;
  *) if [ "$BASE_RC" != 0 ]; then exit "$BASE_RC"; fi ;;
esac
bin="$UV_PROJECT_ENVIRONMENT/bin"
mkdir -p "$bin"
cat > "$bin/python" <<'SH'
#!/bin/sh
case "$2" in
 robotops.bootstrap) echo models ;;
 robotops.cli) echo "started $3" ;;
 *) exit 11 ;;
esac
SH
chmod +x "$bin/python"
ln -sf python "$bin/robotctl"
""")
    uv.chmod(0o755)
    stamp = root / ".venv/.robotops-install"

    def run(action, *, mode="auto", base_rc=0, model_rc=17):
        env = dict(
            os.environ,
            HOME=str(tmp_path),
            PATH=str(tmp_path) + os.pathsep + os.environ["PATH"],
            MODEL_RC=str(model_rc),
            BASE_RC=str(base_rc),
            ROBOTOPS_MODELS=mode,
        )
        return subprocess.run(
            [ctl, action], cwd=tmp_path, env=env, capture_output=True, text=True
        )

    for action in ("worker", "mcp"):
        required = run(action, base_rc=32)
        assert required.returncode == 32 and not required.stdout and not stamp.exists()
    for action in ("worker", "mcp"):
        automatic = run(action)
        assert (
            automatic.returncode == 0
            and automatic.stdout.strip() == "started " + action
        )
        assert "base environment" in automatic.stderr and stamp.read_text().startswith(
            "base "
        )
        interrupted = run(action, model_rc=130)
        assert interrupted.returncode == 130 and not interrupted.stdout
        explicit = run(action, mode="1")
        assert explicit.returncode == 17 and not explicit.stdout
        assert stamp.read_text().startswith("base ")
    for action in ("submit", "resume", "retry", "index", "gpu"):
        rejected = run(action)
        assert rejected.returncode == 17 and not rejected.stdout
    assert stamp.read_text().startswith("base ")
    assert run("worker", model_rc=0).returncode == 0
    assert stamp.read_text().startswith("models ")
    assert run("mcp").returncode == 0


def test_mcp_optional_bootstrap():
    from robotops.bootstrap import needs_models

    assert needs_models("mcp", [])
    for args in [["--help"], ["-h"], ["unexpected"]]:
        assert not needs_models("mcp", args)


def test_source_launcher_is_independent_of_neighboring_interpreters(tmp_path):
    root = tmp_path / "outputs/project"
    root.mkdir(parents=True)
    script = root / "robotctl"
    copy_launcher(root, script)
    for name in ("uv.lock", "pyproject.toml"):
        (root / name).touch()
    neighbor = tmp_path / "work/env"
    (neighbor / "bin").mkdir(parents=True)
    (neighbor / ".robotops-local").touch()
    python = neighbor / "bin/python"
    python.write_text("#!/bin/sh\nexit 99\n")
    python.chmod(0o755)
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
cd "${UV_PROJECT_ENVIRONMENT%/.venv}"
test "$PYTHONPATH" = "$PWD"
test "$PYTHONSAFEPATH" = 1
test "$PYTHONNOUSERSITE" = 1
exit 42
""")
    uv.chmod(0o755)
    env = dict(
        os.environ, HOME=str(tmp_path), PATH=f"{tmp_path}:/usr/bin:/bin", PYTHONPATH="."
    )
    result = subprocess.run([str(script), "--version"], cwd=tmp_path, env=env)
    assert result.returncode == 42
