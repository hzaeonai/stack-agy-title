#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
PLUGIN_SRC="${REPO_DIR}/plugin"
TARGET_DIR="${HOME}/.gemini/config/plugins"
TARGET_LINK="${TARGET_DIR}/stack-agy-title"

mkdir -p "${TARGET_DIR}"

if [ -L "${TARGET_LINK}" ]; then
  rm "${TARGET_LINK}"
elif [ -e "${TARGET_LINK}" ]; then
  echo "目标已存在且非软链接，请先手动处理：${TARGET_LINK}" >&2
  exit 1
fi

chmod +x "${PLUGIN_SRC}/bin/run-python.sh"
ln -s "${PLUGIN_SRC}" "${TARGET_LINK}"
echo "已挂载插件软链接：${TARGET_LINK} -> ${PLUGIN_SRC}"
python3 "${TARGET_LINK}/skills/stack-agy-title/scripts/run.py" doctor
echo "提示：如为首次启用 MCP 设置面板，请重启 Antigravity（或在 Plugins 页面重载插件）以在侧边栏与辅助栏「+」菜单看到「标题设置」。"
