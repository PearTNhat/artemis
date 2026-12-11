#!/usr/bin/env bash
# Kết nối ARTEMIS với Qwen-VL đang chạy trên Google Colab qua Cloudflare Tunnel
# Cách dùng: ./scripts/use-colab.sh https://xxxx.trycloudflare.com
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$ROOT_DIR/.env"
QWEN_CONFIG="$ROOT_DIR/config/artemis.qwen.jsonc"
ACTIVE_CONFIG="$ROOT_DIR/config/artemis.jsonc"

if [ -z "${1:-}" ]; then
  echo "❌ Lỗi: Thiếu URL Cloudflare Tunnel!"
  echo "Cách dùng: $0 https://xxxx.trycloudflare.com"
  exit 1
fi

TUNNEL_URL="${1%/}"
# Đảm bảo có giao thức https://
if [[ ! "$TUNNEL_URL" =~ ^https?:// ]]; then
  TUNNEL_URL="https://$TUNNEL_URL"
fi

API_BASE="${TUNNEL_URL}/v1"

echo "⏳ Đang kiểm tra kết nối tới Colab qua tunnel: $TUNNEL_URL ..."
RETRY=0
CONNECTED=false
MODELS_JSON=""
LAST_CODE="000"
while [ $RETRY -lt 6 ]; do
  HTTP_RES=$(curl -sS --max-time 6 -w "\n%{http_code}" "${TUNNEL_URL}/v1/models" 2>/dev/null || printf "\n000")
  LAST_CODE="${HTTP_RES##*$'\n'}"
  MODELS_JSON="${HTTP_RES%$'\n'*}"
  if [ "$LAST_CODE" = "200" ] && echo "$MODELS_JSON" | grep -q '"data"'; then
    echo "✅ Kết nối tới Colab thành công! (HTTP 200)"
    CONNECTED=true
    break
  fi
  RETRY=$((RETRY + 1))
  echo "   Đang chờ tunnel kích hoạt (lần $RETRY/6, HTTP $LAST_CODE)..."
  sleep 2
done

if [ "$CONNECTED" = false ]; then
  echo "❌ Không kết nối được tới Ollama qua tunnel (HTTP $LAST_CODE)."
  if [ "$LAST_CODE" = "403" ]; then
    echo "   💡 Gợi ý: Ollama từ chối Host header của Cloudflare. Trên Colab hãy chạy cloudflared với:"
    echo "      cloudflared tunnel --url http://127.0.0.1:11434 --http-host-header localhost:11434"
  fi
  exit 1
fi

# 1. Cập nhật OPENAI_BASE_URL trong .env
if [ -f "$ENV_FILE" ]; then
  if grep -q "^OPENAI_BASE_URL=" "$ENV_FILE"; then
    sed -i "s|^OPENAI_BASE_URL=.*|OPENAI_BASE_URL=${API_BASE}|" "$ENV_FILE"
  else
    echo "OPENAI_BASE_URL=${API_BASE}" >> "$ENV_FILE"
  fi
  echo "✓ Đã cập nhật OPENAI_BASE_URL=${API_BASE} trong artemis/.env"
fi

# 2. Nhận diện model ưu tiên từ /v1/models
MODEL_NAME=$(echo "$MODELS_JSON" | python3 -c '
import sys, json
PRIORITY = [
    "qwen3-vl:8b-32k",
    "qwen3-vl:8b-instruct",
    "qwen-32k",
    "qwen3-vl:4b-32k",
    "qwen3-vl:4b-16k",
    "qwen-16k",
    "qwen3-vl:8b",
    "qwen3-vl:4b",
    "qwen2.5vl:7b",
]
try:
    data = json.load(sys.stdin)
    ids = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
    for cand in PRIORITY:
        if cand in ids:
            print(cand)
            sys.exit(0)
    if ids:
        print(ids[0])
        sys.exit(0)
except Exception:
    pass
print("qwen3-vl:8b-32k")
' 2>/dev/null || echo "qwen3-vl:8b-32k")

if [ -f "$QWEN_CONFIG" ]; then
  sed -i "s|\"model\": \"qwen[^\"]*\"|\"model\": \"${MODEL_NAME}\"|g" "$QWEN_CONFIG"
  echo "✓ Đã gán model: ${MODEL_NAME} trong artemis.qwen.jsonc"
fi

# 3. Kích hoạt model Qwen
"$SCRIPT_DIR/use-model.sh" qwen

echo ""
echo "================================================================================"
echo "🎉 HOÀN TẤT! ARTEMIS đã được cấu hình trỏ thẳng vào Google Colab:"
echo "   • Endpoint: $API_BASE"
echo "   • Model:    $MODEL_NAME (chạy trên GPU Colab, lưu Google Drive)"
echo "   • Máy bạn:  Không tốn RAM/GPU, nhẹ tênh!"
echo "================================================================================"

