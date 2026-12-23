#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
PY=/Volumes/MX5002T/data/venvs/sr-venv/bin/python
export PYTHONDONTWRITEBYTECODE=1
RUNTIME="$HOME/Library/Application Support/GeminiForge-SR"
df -h /Users/tycushu/ramdisk
browser=""
for app in "$HOME"/Library/Caches/ms-playwright/chromium-*/chrome-mac-arm64/"Google Chrome for Testing.app"; do
  if [[ -x "$app/Contents/MacOS/Google Chrome for Testing" ]]; then browser="$app/Contents/MacOS/Google Chrome for Testing"; fi
done
if [[ -z "$browser" ]]; then echo "缺少 Apple 芯片版 Chrome for Testing，请参考 README 的 Edge 手动加载方式。"; exit 1; fi
if pgrep -f "user-data-dir=$RUNTIME/profile" >/dev/null 2>&1; then
  echo "请先退出专用 Gemini 浏览器再刷新适配版。"; exit 1
fi
if [[ -e "$RUNTIME/profile/SingletonLock" || -L "$RUNTIME/profile/SingletonLock" ]]; then
  echo "检测到残留的浏览器锁文件（进程已退出），自动清理..."
  rm -f "$RUNTIME/profile/SingletonLock" "$RUNTIME/profile/SingletonCookie" "$RUNTIME/profile/SingletonSocket"
fi
"$PY" install.py dedicated
"$PY" ../cloud_drive.py status || echo "游戏未就绪。需要时双击「启动游戏门户.command」。"
echo "在 Gemini 新对话点扩展图标，连接后再输入任务。关闭专用浏览器可结束会话。"
exec "$browser" --user-data-dir="$RUNTIME/profile" --no-first-run --no-default-browser-check \
  --disable-extensions-except="$RUNTIME/runtime/adapter/extension" --load-extension="$RUNTIME/runtime/adapter/extension" \
 --proxy-server="http://192.168.86.3:10808" \
  https://gemini.google.com/app
