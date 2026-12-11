#!/usr/bin/env bash
# Chuyển model cho ARTEMIS: ./scripts/use-model.sh gemini | qwen
set -euo pipefail
CFG="$(cd "$(dirname "$0")/.." && pwd)/config"
case "${1:-}" in
  gemini|qwen) ;;
  *) echo "Dùng: $0 gemini|qwen"; exit 1 ;;
esac
# Lưu bản đang dùng lại trước khi đổi (giữ chỉnh sửa của bạn)
CUR="$(grep -m1 '"model"' "$CFG/artemis.jsonc" | grep -qi qwen && echo qwen || echo gemini)"
if [ "$CUR" != "$1" ]; then
  cp "$CFG/artemis.jsonc" "$CFG/artemis.$CUR.jsonc"
fi
cp "$CFG/artemis.$1.jsonc" "$CFG/artemis.jsonc"
# Daemon đọc config lúc khởi động -> tắt để lần chạy sau tự bật lại
for p in $(pgrep -f 'apps[.]admin_console[.]server' || true); do kill "$p" 2>/dev/null || true; done
echo "ARTEMIS đang dùng: $1"
