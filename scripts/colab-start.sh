#!/usr/bin/env bash
# ==============================================================================
# 🚀 ARTEMIS COLAB 1-CLICK (GPU T4 + QWEN3-VL:4B-32K + TỰ LƯU VÀO GOOGLE DRIVE)
# ==============================================================================
set -euo pipefail

SESSION_NAME="artemis-qwen"
LOCAL_PORT="11435"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$ROOT_DIR/.env"
QWEN_CONFIG="$ROOT_DIR/config/artemis.qwen.jsonc"

TOTAL_START_TIME=$(date +%s)

echo "================================================================================"
echo "🚀 ARTEMIS COLAB 1-CLICK (GPU T4 + QWEN3-VL:4B-32K + TỰ LƯU VÀO GOOGLE DRIVE)"
echo "================================================================================"

source "$SCRIPT_DIR/colab_ssh_common.sh"

# 1. Kiểm tra Colab CLI
if ! command -v colab &>/dev/null; then
  echo "❌ Lỗi: Không tìm thấy lệnh 'colab' trên máy bạn."
  echo "Hãy đảm bảo ~/.local/bin/colab có trong biến PATH."
  exit 1
fi

# 2. Dọn dẹp tunnel cũ nếu có
colab_cleanup_tunnels "$SESSION_NAME" "$LOCAL_PORT"

# 3. Kiểm tra hoặc tạo mới Colab session với GPU T4
echo ""
echo "🔍 [1/4] Kiểm tra phiên Colab GPU T4..."
colab_ensure_session "$SESSION_NAME" "$SCRIPT_DIR" "T4"

# 4. Mount Google Drive thông minh (Dọn thư mục rác tránh lỗi đè file)
STEP_START=$(date +%s)
echo ""
echo "📁 [2/4] Kiểm tra kết nối Google Drive (Lưu trữ model vĩnh viễn)..."

DRIVE_OK=false
if colab ls -s "$SESSION_NAME" /content/drive/MyDrive &>/dev/null; then
  DRIVE_OK=true
fi

if [ "$DRIVE_OK" = false ]; then
  # Dọn dẹp thư mục /content/drive nếu tồn tại thư mục rác
  CLEAN_SCRIPT=$(mktemp /tmp/colab_clean_XXXXXX.py)
  cat << 'CLEAN_EOF' > "$CLEAN_SCRIPT"
import os, shutil
if os.path.exists("/content/drive") and not os.path.exists("/content/drive/MyDrive"):
    shutil.rmtree("/content/drive", ignore_errors=True)
CLEAN_EOF

  echo "   ⏳ Đang kết nối Google Drive..."
  echo "   💡 LƯU Ý: Nếu trình duyệt mở bảng hỏi, hãy CHỌN TÀI KHOẢN antigravity.pv@gmail.com -> Bấm Allow -> Quay lại bấm Enter!"

  MAX_MOUNT_RETRIES=3
  for attempt in $(seq 1 "$MAX_MOUNT_RETRIES"); do
    colab exec -s "$SESSION_NAME" -f "$CLEAN_SCRIPT" >/dev/null 2>&1 || true
    colab drivemount /content/drive --session "$SESSION_NAME" || true

    if colab ls -s "$SESSION_NAME" /content/drive/MyDrive &>/dev/null; then
      DRIVE_OK=true
      break
    fi

    if [ "$attempt" -lt "$MAX_MOUNT_RETRIES" ]; then
      echo "   ⚠️ Kết nối Drive lần $attempt/$MAX_MOUNT_RETRIES chưa thành công (có thể do kernel Colab vừa khởi động bị timeout). Thử lại sau 3s..."
      sleep 3
    fi
  done

  rm -f "$CLEAN_SCRIPT"
fi

if [ "$DRIVE_OK" = true ]; then
  echo "   ✓ Google Drive đã sẵn sàng! ($(($(date +%s) - STEP_START))s)"
else
  echo "   ⚠️ Không mount được Drive. Script sẽ tạm dùng ổ đĩa nội bộ của Colab."
fi

# 5. Khởi động Ollama daemon trên GPU Colab & Nạp/Tải Model
STEP_START=$(date +%s)
echo ""
echo "⚙️  [3/4] Khởi động dịch vụ Ollama & Chuẩn bị Model Qwen GPU..."
colab_resolve_ssh_proxy "$SESSION_NAME" "$SCRIPT_DIR"
ssh -o "ProxyCommand=$PROXY_CMD" \
    -o "StrictHostKeyChecking=no" \
    -o "UserKnownHostsFile=/dev/null" \
    -o "ServerAliveInterval=20" \
    -o "ServerAliveCountMax=6" \
    -o "LogLevel=ERROR" \
    root@colab '
    export PATH="/usr/local/bin:$PATH"
    
    # Cài đặt hoặc giải nén Ollama + GPU CUDA Runner
    if ! command -v ollama &>/dev/null || [ ! -d /usr/local/lib/ollama ] || [ ! -f /usr/local/lib/ollama/.artemis_ok ]; then
      EXTRACTED=false
      TAR_SRC="/content/drive/MyDrive/ollama_models/ollama_full.tar.gz"
      if [ -f "$TAR_SRC" ]; then
        echo "   • Nạp nhanh Ollama + CUDA drivers từ Drive..."
        if tar -xzf "$TAR_SRC" -C /usr/local; then
          EXTRACTED=true
        else
          echo "   ⚠️ Giải nén từ Drive thất bại (DriveFS FUSE gián đoạn). Đang chuyển sang cài trực tiếp qua mạng Google..."
          rm -rf /usr/local/bin/ollama /usr/local/lib/ollama
        fi
      fi

      if [ "$EXTRACTED" = false ]; then
        echo "   • Cài đặt Ollama GPU Drivers chính thức..."
        rm -rf /usr/local/bin/ollama /usr/local/lib/ollama
        apt-get update -qq && apt-get install -y -qq zstd curl
        curl -fsSL https://ollama.com/install.sh | sh
        if [ ! -f "$TAR_SRC" ] && [ -d /content/drive/MyDrive/ollama_models ]; then
          tar -czf "$TAR_SRC" -C /usr/local bin/ollama lib/ollama 2>/dev/null || true
        fi
      fi
      [ -d /usr/local/lib/ollama ] && touch /usr/local/lib/ollama/.artemis_ok
    fi

    # Đợi DriveFS ổn định trở lại nếu vừa tự khởi động lại sau lỗi FUSE
    if [ -d /content/drive ]; then
      for _ in $(seq 1 10); do
        [ -d /content/drive/MyDrive ] && break
        sleep 1
      done
    fi

    # Luôn dừng tiến trình Ollama cũ để đảm bảo nạp đúng biến OLLAMA_MODELS
    pkill -9 ollama 2>/dev/null || true
    sleep 1

    MODELS_DIR="/content/ollama_models"
    if [ -d /content/drive/MyDrive ]; then
      MODELS_DIR="/content/drive/MyDrive/ollama_models"
    fi
    mkdir -p "$MODELS_DIR"

    echo "   • Kích hoạt Ollama GPU Daemon (OLLAMA_MODELS=$MODELS_DIR)..."
    OLLAMA_MODELS="$MODELS_DIR" OLLAMA_NO_WARMUP=1 nohup ollama serve >/tmp/ollama.log 2>&1 &
    sleep 3

    # Kiểm tra xem model qwen3-vl:4b-32k đã có sẵn, là bản Instruct và đặt num_ctx 32768 chưa (tránh bản thinking bị 0/52)
    REBUILD_NEEDED=false
    if ! OLLAMA_MODELS="$MODELS_DIR" ollama list 2>/dev/null | grep -q "qwen3-vl:4b-32k"; then
      REBUILD_NEEDED=true
    elif ! OLLAMA_MODELS="$MODELS_DIR" ollama show qwen3-vl:4b-32k 2>/dev/null | grep -q "qwen3-vl-instruct"; then
      echo "   ⚠️ Phát hiện qwen3-vl:4b-32k cũ (bản thinking). Đang nâng cấp lên bản Instruct không thinking..."
      REBUILD_NEEDED=true
    elif ! OLLAMA_MODELS="$MODELS_DIR" ollama show --modelfile qwen3-vl:4b-32k 2>/dev/null | grep -q "num_ctx 32768"; then
      echo "   ⚠️ Phát hiện qwen3-vl:4b-32k chưa đặt num_ctx 32768. Đang cấu hình lại..."
      REBUILD_NEEDED=true
    fi

    if [ "$REBUILD_NEEDED" = true ]; then
      echo "   • Đang tải qwen3-vl:4b-instruct (bản Instruct, KHÔNG suy nghĩ) qua cáp quang Google (~30s)..."
      OLLAMA_MODELS="$MODELS_DIR" ollama pull qwen3-vl:4b-instruct
      cat << "EOF_MODEL" > /tmp/Modelfile
FROM qwen3-vl:4b-instruct
PARAMETER num_ctx 32768
PARAMETER temperature 0
EOF_MODEL
      echo "   • Tạo model qwen3-vl:4b-32k (Instruct, 32K context) và lưu vào: $MODELS_DIR..."
      OLLAMA_MODELS="$MODELS_DIR" ollama create qwen3-vl:4b-32k -f /tmp/Modelfile
      rm -f /tmp/Modelfile
      OLLAMA_MODELS="$MODELS_DIR" ollama rm qwen3-vl:4b-16k 2>/dev/null || true
      echo "   ✓ Đã cấu hình và lưu qwen3-vl:4b-32k (Instruct 32K)!"
    else
      echo "   ✓ Đã tìm thấy model qwen3-vl:4b-32k (Instruct 32K) có sẵn! Nạp tức thì trong 2s."
    fi
'
echo "   ✓ Dịch vụ Ollama GPU & Model đã sẵn sàng ($(($(date +%s) - STEP_START))s)"

# 6. Khởi động SSH Tunnel nối cổng 11435 sang Colab
STEP_START=$(date +%s)
echo ""
echo "⚡ [4/4] Mở đường truyền trực tiếp tới GPU Colab (Cổng 127.0.0.1:$LOCAL_PORT)..."
ssh -N -L "$LOCAL_PORT:localhost:11434" \
    -o "ProxyCommand=$PROXY_CMD" \
    -o "StrictHostKeyChecking=no" \
    -o "UserKnownHostsFile=/dev/null" \
    -o "ServerAliveInterval=30" \
    -o "ExitOnForwardFailure=yes" \
    root@colab > /tmp/colab_ssh_tunnel.log 2>&1 &

TUNNEL_PID=$!

# Bắt tín hiệu Ctrl+C
cleanup() {
  echo ""
  echo "🔌 Đang đóng kết nối SSH Tunnel..."
  kill "$TUNNEL_PID" 2>/dev/null || true

  echo ""
  echo "❓ Bạn có muốn tắt hẳn máy ảo Colab GPU luôn không để tiết kiệm quota?"
  echo "   [Enter] = Chỉ ngắt kết nối (Giữ máy ảo để lần sau vào lại ngay trong 2s)"
  echo "   [s]     = Tắt hẳn máy ảo Colab ngay bây giờ"
  read -r -t 8 -p "Lựa chọn của bạn (tự động giữ máy ảo sau 8s): " choice || choice=""
  if [[ "$choice" =~ ^[sS]$ ]]; then
    echo "🛑 Đang tắt máy ảo Colab..."
    colab stop --session "$SESSION_NAME" 2>/dev/null || true
    echo "✓ Đã tắt máy ảo Colab thành công!"
  else
    echo "✓ Đã ngắt kết nối. Máy ảo Colab vẫn được giữ để lần sau bạn bật lại siêu nhanh trong 2s!"
  fi
  exit 0
}
trap cleanup SIGINT SIGTERM

# 7. Đợi Ollama phản hồi qua cổng 11435
echo "⏳ Đang kiểm tra cổng kết nối..."
RETRY=0
READY=false
while [ $RETRY -lt 15 ]; do
  if curl -s --max-time 3 "http://127.0.0.1:$LOCAL_PORT/api/tags" >/dev/null 2>&1; then
    READY=true
    break
  fi
  RETRY=$((RETRY + 1))
  sleep 2
done

if [ "$READY" = false ]; then
  echo "❌ Không kết nối được tới Ollama. Kiểm tra log tại /tmp/colab_ssh_tunnel.log"
  kill "$TUNNEL_PID" 2>/dev/null || true
  exit 1
fi
echo "   ✓ Đường truyền trực tiếp đã thông suốt ($(($(date +%s) - STEP_START))s)"

# 8. Nhận diện model
MODELS_JSON="$(curl -s --max-time 5 "http://127.0.0.1:$LOCAL_PORT/api/tags" 2>/dev/null || echo "")"
SELECTED_MODEL="qwen3-vl:4b-32k"
if echo "$MODELS_JSON" | grep -q "qwen3-vl:4b-32k"; then
  SELECTED_MODEL="qwen3-vl:4b-32k"
elif echo "$MODELS_JSON" | grep -q "qwen3-vl:4b-16k"; then
  SELECTED_MODEL="qwen3-vl:4b-16k"
elif echo "$MODELS_JSON" | grep -q "qwen3-vl:4b"; then
  SELECTED_MODEL="qwen3-vl:4b"
else
  FIRST_MODEL=$(echo "$MODELS_JSON" | python3 -c 'import sys, json; data=json.load(sys.stdin); print(data["models"][0]["name"] if data.get("models") else "")' 2>/dev/null || echo "")
  if [ -n "$FIRST_MODEL" ]; then
    SELECTED_MODEL="$FIRST_MODEL"
  fi
fi

# 9. Test gọi model và bấm giờ
STEP_START=$(date +%s)
echo ""
echo "🧪 Test gọi AI qua GPU ('$SELECTED_MODEL')..."
TEST_PROMPT="1 + 1 bằng mấy? Trả lời duy nhất 1 từ."
TEST_SUCCESS=false

TEST_RESULT=$(curl -s -X POST "http://127.0.0.1:$LOCAL_PORT/api/chat" \
  -H "Content-Type: application/json" \
  -d "{\"model\": \"$SELECTED_MODEL\", \"messages\": [{\"role\": \"user\", \"content\": \"$TEST_PROMPT\"}], \"stream\": false, \"think\": false, \"options\": {\"temperature\": 0.1, \"num_predict\": 20}}" \
  | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
    if "message" in data and "content" in data["message"]:
        print("OK:" + data["message"]["content"].strip())
    elif "choices" in data and len(data["choices"]) > 0:
        print("OK:" + data["choices"][0]["message"]["content"].strip())
    elif "error" in data:
        err = data["error"]
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        print("ERR:" + msg)
    else:
        print("ERR:Phản hồi không hợp lệ")
except Exception as e:
    print("ERR:Lỗi parse: " + str(e))
' 2>/dev/null || echo "ERR:Không kết nối được")

TEST_TIME=$(($(date +%s) - STEP_START))
if [[ "$TEST_RESULT" == OK:* ]]; then
  AI_ANS="${TEST_RESULT#OK:}"
  echo "   • Câu hỏi test: '$TEST_PROMPT'"
  echo "   • AI trả lời:   '$AI_ANS'"
  echo "   ✓ Test thành công trên GPU trong: ${TEST_TIME}s!"
  TEST_SUCCESS=true
else
  ERR_MSG="${TEST_RESULT#ERR:}"
  echo "   ❌ Test AI thất bại (${TEST_TIME}s): $ERR_MSG"
fi

# 10. Tự động cấu hình ARTEMIS
API_BASE="http://127.0.0.1:$LOCAL_PORT/v1"
if [ -f "$ENV_FILE" ]; then
  if grep -q "^OPENAI_BASE_URL=" "$ENV_FILE"; then
    sed -i "s|^OPENAI_BASE_URL=.*|OPENAI_BASE_URL=${API_BASE}|" "$ENV_FILE"
  else
    echo "OPENAI_BASE_URL=${API_BASE}" >> "$ENV_FILE"
  fi
fi

if [ -f "$QWEN_CONFIG" ]; then
  sed -i 's|"model": "qwen3-vl:[^"]*"|"model": "'"${SELECTED_MODEL}"'"|g' "$QWEN_CONFIG"
fi

"$SCRIPT_DIR/use-model.sh" qwen >/dev/null 2>&1 || true

TOTAL_TIME=$(($(date +%s) - TOTAL_START_TIME))
echo ""
echo "================================================================================"
if [ "$TEST_SUCCESS" = true ]; then
  echo "🎉 HOÀN TẤT 100%! ARTEMIS ĐÃ SẴN SÀNG ĐIỀU KHIỂN ĐIỆN THOẠI"
else
  echo "⚠️ ĐÃ MỞ KẾT NỐI COLAB"
fi
echo "   • Endpoint:       $API_BASE"
echo "   • Model:          $SELECTED_MODEL"
echo "   • Kết nối:        $TUNNEL_DESC"
echo "   ⏱️  Tổng thời gian: ${TOTAL_TIME} giây"
echo "--------------------------------------------------------------------------------"
echo "👉 Giữ cửa sổ terminal này để duy trì kết nối."
echo "   (Nhấn Ctrl+C bất cứ lúc nào để ngắt kết nối an toàn)"
echo "================================================================================"

wait "$TUNNEL_PID"
