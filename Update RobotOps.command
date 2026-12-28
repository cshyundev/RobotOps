#!/bin/zsh
# Install the current trusted checkout, keeping the existing application path.
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
args=(--install)
if command -v cargo >/dev/null; then
  args+=(--rust)
fi
exec uv run --no-project --python 3.12 python macos/build.py "${args[@]}"
