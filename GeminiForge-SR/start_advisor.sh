#!/bin/bash
# 顾问模式一键启动（M4）。参照「启动星铁助手.command」的既有约定：
#   · Gemini 侧 = Chrome for Testing（Playwright 缓存）+ GeminiForge 专用配置目录
#   · 游戏侧   = Edge/CDP，由「启动游戏门户.command」负责，本脚本不碰
#
#   ./start_advisor.sh            启动 Gemini 侧并准备遥测
#   ./start_advisor.sh --dry-run  只打印会做什么
#   ./start_advisor.sh --no-gemini 不启动浏览器，只准备环境变量
#
# 不启动游戏：账号/区服/云-本地由「启动游戏门户.command」决定，猜错比手点更糟。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
PY="${SR_PY:-/Volumes/MX5002T/data/venvs/sr-venv/bin/python}"
export PYTHONDONTWRITEBYTECODE=1
RUNTIME="$HOME/Library/Application Support/GeminiForge-SR"
EXT="$RUNTIME/runtime/adapter/extension"
STATS="$RUNTIME/logs/advisor_stats.json"
PROXY="${GF_PROXY:-http://192.168.86.3:10808}"

DRY=0
GEMINI=1
for arg in "$@"; do
  case "$arg" in
    --dry-run)   DRY=1 ;;
    --no-gemini) GEMINI=0 ;;
    -h|--help)   sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "未知参数：$arg（试试 --help）" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
run() { if [ "$DRY" = 1 ]; then say "  [dry-run] $*"; else "$@"; fi; }
die() {
  say ""
  say "无法启动：$*"
  say ""
  say "排查见 docs/TROUBLESHOOTING.md"
  exit 1
}

say "== 1. 定位 Chrome for Testing（Gemini 侧）=="
# 与「启动星铁助手.command」完全一致：Playwright 缓存里的 Apple 芯片版。
BROWSER=""
for app in "$HOME"/Library/Caches/ms-playwright/chromium-*/chrome-mac-arm64/"Google Chrome for Testing.app"; do
  if [ -x "$app/Contents/MacOS/Google Chrome for Testing" ]; then
    BROWSER="$app/Contents/MacOS/Google Chrome for Testing"
  fi
done
if [ -z "$BROWSER" ]; then
  die "缺少 Apple 芯片版 Chrome for Testing。
      可运行：$PY -m playwright install chromium
      或参考 README 的 Edge 手动加载方式。"
fi
say "  浏览器：${BROWSER}"

[ -x "$PY" ] || die "Python 不存在：${PY}（用 SR_PY=... 指定）"
say "  Python：${PY}"

say ""
say "== 2. 检查专用配置与扩展 =="
if pgrep -f "user-data-dir=$RUNTIME/profile" >/dev/null 2>&1; then
  die "专用 Gemini 浏览器已在运行。请先退出它再重新启动（配置目录被占用）。"
fi
if [ -e "$RUNTIME/profile/SingletonLock" ] || [ -L "$RUNTIME/profile/SingletonLock" ]; then
  say "  检测到残留的浏览器锁文件（进程已退出），自动清理..."
  run rm -f "$RUNTIME/profile/SingletonLock" "$RUNTIME/profile/SingletonCookie" "$RUNTIME/profile/SingletonSocket"
fi
say "  配置目录：${RUNTIME}/profile（空闲）"

if [ "$DRY" = 0 ]; then
  "$PY" install.py dedicated >/dev/null || die "install.py dedicated 失败"
fi
[ -f "$EXT/manifest.json" ] || die "扩展未部署到 ${EXT}"
VER="$(grep -o '"version": *"[^"]*"' "$EXT/manifest.json" | grep -o '[0-9][0-9.]*' || true)"
say "  扩展：${EXT}（v${VER}）"

say ""
say "== 3. 准备遥测 =="
say "  M7A V4 在另一个终端使用 M7A_ADVISOR_STATS=1，事件写入 M7A 日志。"
say "  以下文件报告仅适用于旧版 M4。"
run mkdir -p "${RUNTIME}/logs"
if [ "$DRY" = 1 ]; then
  say "  [dry-run] 报告将写入 $STATS"
elif [ -e "$STATS" ]; then
  mv "$STATS" "${STATS%.json}.$(date +%Y%m%d-%H%M%S).json"
  say "  旧报告已归档，本次报告：$STATS"
else
  say "  本次报告：$STATS"
fi

say ""
if [ "$GEMINI" = 1 ]; then
  say "== 4. 启动 Gemini 专用浏览器 =="
  say "  代理：${PROXY}（用 GF_PROXY=... 覆盖）"
  if [ "$DRY" = 1 ]; then
    say "  [dry-run] exec \"$BROWSER\" --user-data-dir=\"$RUNTIME/profile\" \\"
    say "            --disable-extensions-except=\"$EXT\" --load-extension=\"$EXT\" \\"
    say "            --proxy-server=\"$PROXY\""
  else
    say "  请手动打开已关联 Notebook 的原对话，点扩展图标 → 选「M7A 决策顾问」→ 连接。"
    say "  关闭该窗口即结束顾问会话。"
    exec "$BROWSER" --user-data-dir="$RUNTIME/profile" --no-first-run --no-default-browser-check \
      --disable-extensions-except="$EXT" --load-extension="$EXT" \
      --proxy-server="$PROXY"
  fi
else
  say "== 4. 跳过浏览器（--no-gemini）=="
fi

say ""
say "== 5. 旧版 M4 启动参数（V4 请参考 M7A 接入说明）=="
say ""
if [ "$GEMINI" = 1 ]; then
  say "  export M7A_GEMINI_ADVISOR=1"
  say "  export M7A_ADVISOR_STATS=\"$STATS\""
  say ""
fi
say "然后双击「启动游戏门户.command」进游戏，照常跑「货币战争」。"
say "跑完一局：$HERE/report_advisor.sh"
say ""
say "V4 提示：请核对原 Notebook 对话。若有未决交易，先在原局执行 recover 对账。"
say "      报告里的 declined 是模型主动说「不用改」，不算失败。"
