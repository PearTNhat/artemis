#!/usr/bin/env bash
# Chạy Mobile-Agent-v3.5 trên thiết bị đang kết nối ADB.
# Dùng: ./scripts/run-mobileagent.sh "Open Clock and set an alarm for 6:30 AM"
# Đọc API key/base URL từ artemis/.env (OPENAI_API_KEY, OPENAI_BASE_URL).
# Đổi model: MODEL=<tên model> ./scripts/run-mobileagent.sh "..."
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"
[ $# -ge 1 ] || { echo "Cần truyền câu lệnh (instruction)"; exit 1; }
KEY="$(grep '^OPENAI_API_KEY=' "$ENV_FILE" | cut -d= -f2-)"
URL="$(grep '^OPENAI_BASE_URL=' "$ENV_FILE" | cut -d= -f2-)"
MODEL="${MODEL:-Qwen3.8-27B-UD-Q4_K_M.gguf:no_think}"
adb shell ime enable com.android.adbkeyboard/.AdbIME >/dev/null 2>&1 || true
cd "$ROOT/MobileAgent/Mobile-Agent-v3.5/mobile_use"
exec ../.venv/bin/python run_gui_owl_1_5_for_mobile.py \
  --adb_path "$(command -v adb)" \
  --api_key "$KEY" --base_url "$URL" \
  --model "$MODEL" --app_resolver_model "$MODEL" \
  --max_steps "${MAX_STEPS:-20}" \
  --instruction "$1"
