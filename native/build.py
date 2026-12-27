"""Build the opt-in native component for the current Python source checkout."""

import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent
env = dict(
    os.environ, PYO3_PYTHON=sys.executable, CARGO_TARGET_DIR=str(root / "target")
)
args = ["cargo", "rustc", "--release", "--locked"]
mac = sys.platform == "darwin"
if mac:
    args += ["--", "-C", "link-arg=-Wl,-undefined,dynamic_lookup"]
subprocess.run(args, cwd=root, env=env, check=True)
name = "_robotops_native"
output = root / "target/release" / ("lib" + name + (".dylib" if mac else ".so"))
dest = root.parent / "robotops" / (name + sysconfig.get_config_var("EXT_SUFFIX"))
with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
    os.replace(shutil.copy(output, tmp), dest)
print(dest)
