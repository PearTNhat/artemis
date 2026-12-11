#!/usr/bin/env bash
# Bật máy ảo Grab_API34 bằng GPU NVIDIA (PRIME offload trên laptop 2 GPU).
# Dùng: ./start-emulator.sh            (mặc định Grab_API34)
#       ./start-emulator.sh <tên_AVD>
set -euo pipefail

AVD="${1:-Grab_API34}"
AVD_DIR="$HOME/.android/avd/${AVD}.avd"

# Đóng sạch instance cũ của đúng AVD này (ưu tiên tắt êm qua ADB để tránh hỏng snapshot).
for serial in $(adb devices | awk 'NR>1 && $1 ~ /^emulator-/ && $2 != "offline" {print $1}'); do
  cur_avd="$(adb -s "$serial" emu avd name 2>/dev/null | head -n1 | tr -d '\r' || true)"
  if [ "$cur_avd" = "$AVD" ]; then
    echo "Đang tắt máy ảo cũ $AVD ($serial)..."
    adb -s "$serial" emu kill >/dev/null 2>&1 || true
  fi
done

find_avd_pids() {
  pgrep -f "(emulator|qemu-system).*(-avd[[:space:]]+|@)${AVD}([[:space:]]|\$)" || true
}

for _ in {1..10}; do
  [ -z "$(find_avd_pids)" ] && break
  sleep 0.5
done

if [ -n "$(find_avd_pids)" ]; then
  echo "Đang dừng tiến trình còn sót của $AVD..."
  pkill -TERM -f "(emulator|qemu-system).*(-avd[[:space:]]+|@)${AVD}([[:space:]]|\$)" || true
  for _ in {1..6}; do
    [ -z "$(find_avd_pids)" ] && break
    sleep 0.5
  done
  if [ -n "$(find_avd_pids)" ]; then
    pkill -KILL -f "(emulator|qemu-system).*(-avd[[:space:]]+|@)${AVD}([[:space:]]|\$)" || true
    sleep 0.5
  fi
fi

# Dọn lock cũ nếu tiến trình trước bị crash để lại (chỉ khi không còn process nào chạy).
if [ -d "$AVD_DIR" ] && [ -z "$(find_avd_pids)" ]; then
  rm -f "$AVD_DIR"/*.lock
fi

export __NV_PRIME_RENDER_OFFLOAD=1
export __GLX_VENDOR_LIBRARY_NAME=nvidia
export __VK_LAYER_NV_optimus=NVIDIA_only
setsid nohup "$HOME/Android/Sdk/emulator/emulator" -avd "$AVD" -gpu host -no-audio \
  > "/tmp/emulator-$AVD.log" 2>&1 < /dev/null &
echo "Đang khởi động $AVD (log: /tmp/emulator-$AVD.log)..."
timeout 240 bash -c 'until [ "$(adb -e shell getprop sys.boot_completed 2>/dev/null | tr -d "\r")" = "1" ]; do sleep 2; done' \
  && echo "Sẵn sàng:" && adb devices
