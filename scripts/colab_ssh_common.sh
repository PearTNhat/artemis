#!/usr/bin/env bash
# Shared SSH tunnel & cleanup helpers for ARTEMIS Colab startup scripts.

colab_cleanup_tunnels() {
  local session_name="$1"
  local local_port="$2"
  pkill -f "colab ssh --proxy-mode -s $session_name" 2>/dev/null || true
  pkill -f "colab_term_ssh_proxy\\.py $session_name" 2>/dev/null || true
  pkill -f "$local_port:localhost:11434" 2>/dev/null || true
  sleep 1
}

# Creates a Colab session if missing, auto-unassigning orphaned [?] server
# assignments on allocation refusal (HTTP 412) and retrying once.
colab_ensure_session() {
  local session_name="$1"
  local script_dir="$2"
  local gpu="${3:-T4}"

  local step_start existing_session colab_py
  step_start=$(date +%s)
  existing_session="$(colab sessions 2>/dev/null | grep -i "$session_name" || true)"

  if [ -n "$existing_session" ]; then
    echo "   ✓ Đã tìm thấy phiên '$session_name' đang hoạt động ($(($(date +%s) - step_start))s)"
    return 0
  fi

  echo "   ⏳ Đang tạo mới máy ảo GPU $gpu ($session_name)..."
  if colab new --session "$session_name" --gpu "$gpu"; then
    echo "   ✓ Đã tạo thành công máy ảo GPU $gpu ($(($(date +%s) - step_start))s)"
    return 0
  fi

  echo "   ⚠️ Tạo máy ảo thất bại -> Đang kiểm tra & tự dọn VM mồ côi [?] trên server..."
  colab_py="$(head -n1 "$(command -v colab)" | sed 's/^#!//')"
  "$colab_py" "$script_dir/colab_term_ssh_proxy.py" --cleanup-orphans || true

  echo "   ⏳ Đang thử tạo lại máy ảo GPU $gpu ($session_name)..."
  colab new --session "$session_name" --gpu "$gpu"
  echo "   ✓ Đã tạo thành công máy ảo GPU $gpu ($(($(date +%s) - step_start))s)"
}

# Sets PROXY_CMD and TUNNEL_DESC, preferring native `colab ssh` and falling back
# to Jupyter Terminal WebSocket bridging when `/colab/ssh` returns HTTP 403.
colab_resolve_ssh_proxy() {
  local session_name="$1"
  local script_dir="$2"

  local probe_err=""
  if probe_err="$(colab ssh -s "$session_name" -- true 2>&1 >/dev/null)"; then
    PROXY_CMD="colab ssh --proxy-mode -s $session_name"
    TUNNEL_DESC="Google Direct SSH Tunnel (100% Native, Bảo mật)"
    return 0
  fi

  if echo "$probe_err" | grep -q "403"; then
    echo "   ℹ️  Google Colab từ chối /colab/ssh (HTTP 403) -> Tự động chuyển sang Native Jupyter Terminal SSH Tunnel..."
  else
    echo "   ℹ️  colab ssh chưa khả dụng (${probe_err%%$'\n'*}) -> Tự động chuyển sang Native Jupyter Terminal SSH Tunnel..."
  fi

  local colab_py
  colab_py="$(head -n1 "$(command -v colab)" | sed 's/^#!//')"
  "$colab_py" "$script_dir/colab_term_ssh_proxy.py" --setup-auth "$session_name"

  printf -v PROXY_CMD '%q %q %q' "$colab_py" "$script_dir/colab_term_ssh_proxy.py" "$session_name"
  TUNNEL_DESC="Google Native Jupyter Terminal SSH Tunnel (403 Fallback)"
}

