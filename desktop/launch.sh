#!/bin/sh
# Source-only macOS entry point. Does not install OS dependencies or change security settings.
set -eu
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
if [ "$(uname -s)" != Darwin ]; then
  printf '%s\n' '此脚本用于 macOS。其他系统请从项目根目录使用 python -m xiaohe。' >&2
  exit 1
fi
command -v cargo >/dev/null 2>&1 || { printf '%s\n' '请先安装 Rust 工具链。' >&2; exit 1; }
if [ ! -x "$repo/.venv/bin/python" ]; then
  printf '%s\n' '请先在仓库根目录创建 .venv，并安装 requirements.txt；详见根目录 README。' >&2
  exit 1
fi
if ! "$repo/.venv/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
  printf '%s\n' '桌面源代码启动已按 Python 3.12 验证。请使用 Python 3.12 重新创建 .venv。' >&2
  exit 1
fi
cd "$repo"
export XIAOHE_APP_ROOT="$repo"
exec cargo run --release --locked --manifest-path "$repo/desktop/src-tauri/Cargo.toml"
