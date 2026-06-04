#!/usr/bin/env bash
set -euo pipefail

script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"

bin_dir="${CO_WORKBENCH_BIN:-$HOME/.local/bin}"
skills_dir="${CODEX_HOME:-$HOME/.codex}/skills"

mkdir -p "$bin_dir"
ln -sfn "$repo_root/bin/cobridge" "$bin_dir/cobridge"
ln -sfn "$repo_root/bin/coh200" "$bin_dir/coh200"

mkdir -p "$skills_dir"
ln -sfn "$repo_root/skills/cobridge" "$skills_dir/cobridge"

cat <<EOF
Installed:
  CLI:   $bin_dir/cobridge
  Alias: $bin_dir/coh200
  Skill: $skills_dir/cobridge

Add this to PATH if needed:
  export PATH="$bin_dir:\$PATH"
EOF
