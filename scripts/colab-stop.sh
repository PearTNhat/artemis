#!/usr/bin/env bash
# ==============================================================================
# 🛑 TẮT HẲN MÁY ẢO GOOGLE COLAB GPU (TIẾT KIỆM 100% QUOTA)
# ==============================================================================
set -euo pipefail

SESSION_NAME="artemis-qwen"

echo "================================================================================"
echo "🛑 ĐANG DỪNG MÁY ẢO COLAB ĐỂ TIẾT KIỆM QUOTA..."
echo "================================================================================"

# 1. Đóng kết nối SSH tunnel nếu đang chạy
echo "🔌 [1/2] Đang ngắt kết nối SSH Tunnel..."
pkill -f "colab ssh --proxy-mode -s $SESSION_NAME" 2>/dev/null || true
sleep 1

# 2. Tắt máy ảo Colab GPU
echo "🛑 [2/2] Đang gửi lệnh tắt phiên máy ảo '$SESSION_NAME'..."
if colab stop --session "$SESSION_NAME" 2>/dev/null; then
    echo "✓ Đã tắt máy ảo Colab thành công!"
else
    echo "ℹ️ Máy ảo '$SESSION_NAME' hiện không hoạt động hoặc đã được tắt trước đó."
fi

echo ""
echo "================================================================================"
echo "🎉 HOÀN TẤT: Colab GPU đã dừng hoàn toàn, không còn tốn quota/giờ dùng!"
echo "   (Model đã lưu vĩnh viễn trên Google Drive, lần sau bật lại sẽ có ngay)"
echo "================================================================================"

