#!/usr/bin/env python3
"""ARTEMIS Qwen3-VL:8B Server on Google Colab (Headless CLI & Notebook compatible).

Features:
1. Auto-detects Google Drive (/content/drive/MyDrive/ollama_models_8b) to persist models.
2. Runs qwen3-vl:8b-instruct (NO thinking) -> qwen3-vl:8b-32k with 32k context on T4 GPU.
3. Uses FlashAttention + KV cache q8_0 for T4 16GB VRAM efficiency.
4. Provisions a Cloudflare Tunnel with `--http-host-header localhost:11434` so Ollama
   does not reject requests with HTTP 403.
"""

import json
import os
import re
import shutil
import subprocess
import time
import urllib.request


def log(msg: str) -> None:
    print(msg, flush=True)


def require_gpu() -> str:
    """Fail fast in <1s if Colab runtime is CPU-only instead of wasting minutes."""
    res = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        raise RuntimeError(
            "❌ Colab hiện KHÔNG có GPU (đang chạy CPU-only)!\n"
            "👉 Hãy vào: Thời gian chạy → Ngắt kết nối và xóa thời gian chạy → "
            "Thay đổi loại thời gian chạy → chọn T4 GPU → Lưu, rồi kiểm tra cột Tài nguyên có 'RAM GPU' trước khi chạy lại."
        )
    gpu_info = res.stdout.strip().splitlines()[0]
    log(f"🎮 [0/6] Phát hiện GPU: {gpu_info}")
    return gpu_info


def warmup_and_verify_vram(model: str) -> None:
    """Pre-load model and verify Ollama actually placed weights into GPU VRAM (size_vram > 0)."""
    step_t0 = time.time()
    prompt = "1 + 1 bằng mấy? Trả lời duy nhất 1 từ."
    log(f"🧪 [5/6] Đang nạp sẵn '{model}' lên VRAM GPU & test gọi AI (think=false)...")

    for _ in range(10):
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3):
                break
        except Exception:
            time.sleep(2)

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "keep_alive": -1,
            "options": {"temperature": 0, "num_predict": 20},
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    msg = data.get("message", {})
    thinking = msg.get("thinking", "")
    content = msg.get("content", "").strip()
    dt = time.time() - step_t0
    if thinking:
        raise RuntimeError(f"Model vẫn sinh thinking token ({dt:.1f}s): {thinking[:80]}")

    with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as resp:
        ps = json.load(resp)
    loaded = next((m for m in ps.get("models", []) if m.get("name") == model), None)
    size_vram = loaded.get("size_vram", 0) if loaded else 0
    size_tot = loaded.get("size", 0) if loaded else 0
    if size_vram <= 0:
        raise RuntimeError(
            f"❌ Ollama nạp model nhưng size_vram=0 (đang chạy trên CPU, mất {dt:.1f}s)!\n"
            "👉 Nếu đang dùng ollama_full.tar.gz cũ trên Drive, hãy xóa nó để cài lại Ollama CUDA mới nhất."
        )

    log(f"   • Câu hỏi test: '{prompt}' -> '{content}'")
    log(f"✅ [5/6] Đã nạp vào VRAM GPU ({size_vram / 1e9:.2f}/{size_tot / 1e9:.2f} GB) trong {dt:.1f}s!")


def main() -> None:
    total_t0 = time.time()
    log("=" * 70)
    log("🚀 KHỞI ĐỘNG ARTEMIS QWEN3-VL:8B SERVER (GPU T4 + 32K + NO THINKING)")
    log("=" * 70)
    require_gpu()

    # 1. Mount Google Drive nếu có (dọn thư mục rác nếu mount cũ bị lỗi)
    has_drive = False
    try:
        if os.path.exists("/content/drive") and not os.path.exists("/content/drive/MyDrive"):
            shutil.rmtree("/content/drive", ignore_errors=True)
        if not os.path.exists("/content/drive/MyDrive"):
            from google.colab import drive

            drive.mount("/content/drive", force_remount=False)
        has_drive = os.path.exists("/content/drive/MyDrive")
    except Exception as e:
        log(f"ℹ Ghi chú Drive: {e}")

    if has_drive:
        models_dir = "/content/drive/MyDrive/ollama_models_8b"
        log(f"📁 [1/5] Sử dụng Google Drive (8B riêng): {models_dir}")
    else:
        models_dir = "/content/ollama_models_8b"
        log(f"📁 [1/5] Sử dụng ổ đĩa cục bộ Colab: {models_dir}")

    os.makedirs(models_dir, exist_ok=True)
    os.environ["OLLAMA_MODELS"] = models_dir

    # 2. Cài đặt Ollama (ưu tiên giải nén nhanh từ Drive nếu đã lưu)
    if subprocess.run(["which", "ollama"], capture_output=True).returncode != 0:
        extracted = False
        for tar_src in (
            f"{models_dir}/ollama_full.tar.gz",
            "/content/drive/MyDrive/ollama_models/ollama_full.tar.gz",
        ):
            if os.path.exists(tar_src):
                log(f"⏳ [2/5] Đang nạp nhanh Ollama + CUDA từ Drive ({tar_src})...")
                extracted = subprocess.run(["tar", "-xzf", tar_src, "-C", "/usr/local"]).returncode == 0
                if extracted:
                    break

        if not extracted:
            log("⏳ [2/5] Đang cài đặt Ollama & gói phụ thuộc zstd...")
            subprocess.run("apt-get update -qq && apt-get install -y -qq zstd curl || true", shell=True)
            res = subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True)
            if res.returncode != 0:
                log("⚠️ install.sh gặp sự cố, chuyển sang giải nén trực tiếp binary...")
                subprocess.run(
                    "curl -L https://ollama.com/download/ollama-linux-amd64.tar.zst -o /tmp/ollama.tar.zst && "
                    "tar --zstd -xf /tmp/ollama.tar.zst -C /usr/local && rm -f /tmp/ollama.tar.zst",
                    shell=True,
                    check=True,
                )
        log("✓ [2/5] Cài đặt Ollama thành công!")
    else:
        log("✓ [2/5] Ollama đã được cài đặt sẵn.")

    # 3. Khởi động Ollama daemon ngầm (tối ưu VRAM T4 + cho phép origin qua tunnel)
    log("⏳ [3/5] Khởi động Ollama daemon trên GPU (FlashAttention + KV q8_0)...")
    subprocess.run(["pkill", "-9", "ollama"], check=False)
    time.sleep(1)

    ollama_env = dict(
        os.environ,
        OLLAMA_MODELS=models_dir,
        OLLAMA_NO_WARMUP="1",
        OLLAMA_FLASH_ATTENTION="1",
        OLLAMA_KV_CACHE_TYPE="q8_0",
        OLLAMA_KEEP_ALIVE="-1",
        OLLAMA_ORIGINS="*",
    )
    ollama_proc = subprocess.Popen(["ollama", "serve"], env=ollama_env)
    time.sleep(4)

    # 4. Kiểm tra / tải model qwen3-vl:8b-instruct (NO thinking) -> qwen3-vl:8b-32k
    base_model = os.environ.get("QWEN_MODEL", "qwen3-vl:8b-instruct")
    target_model = "qwen3-vl:8b-32k"
    existing = subprocess.run(["ollama", "list"], env=ollama_env, capture_output=True, text=True).stdout
    if target_model not in existing:
        log(f"⏳ [4/6] Đang kiểm tra / tải model {base_model} (NO thinking)...")
        subprocess.run(["ollama", "pull", base_model], env=ollama_env, check=True)
        modelfile_path = "/tmp/Modelfile"
        with open(modelfile_path, "w", encoding="utf-8") as f:
            f.write(f"FROM {base_model}\nPARAMETER num_ctx 32768\nPARAMETER temperature 0\n")
        log(f"✓ Đang cấu hình model '{target_model}' với Context 32.768 tokens...")
        subprocess.run(["ollama", "create", target_model, "-f", modelfile_path], env=ollama_env, check=True)
    log(f"✅ [4/6] Model {target_model} đã sẵn sàng (32k Context, NO thinking)!")

    # 5. Nạp model lên VRAM & xác minh size_vram > 0
    warmup_and_verify_vram(target_model)

    # 6. Cài đặt cloudflared & Mở Tunnel (ép Host header về localhost:11434 để tránh HTTP 403)
    log("⏳ [6/6] Đang thiết lập đường hầm Cloudflare Tunnel...")
    subprocess.run(["pkill", "-9", "cloudflared"], check=False)
    if not os.path.exists("/usr/local/bin/cloudflared"):
        log("   • Đang tải binary cloudflared...")
        subprocess.run(
            "wget -nc -q https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared",
            shell=True,
            check=True,
        )

    tunnel_proc = subprocess.Popen(
        [
            "cloudflared",
            "tunnel",
            "--protocol",
            "http2",
            "--url",
            "http://127.0.0.1:11434",
            "--http-host-header",
            "localhost:11434",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    tunnel_url = None
    try:
        for line in tunnel_proc.stdout:
            clean_line = line.strip()
            if clean_line:
                log(f"   [cloudflared] {clean_line}")
            match = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", line)
            if match:
                tunnel_url = match.group(0)
                log("\n" + "=" * 75)
                log(f"🎉 TUNNEL ĐÃ SẴN SÀNG ({time.time() - total_t0:.1f}s): {tunnel_url}")
                log(f"ARTEMIS_TUNNEL_URL={tunnel_url}")
                log("=" * 75)
                log("\n👉 Chạy lệnh sau trên terminal máy bạn để kết nối ngay:")
                log(f"   ./scripts/use-colab.sh {tunnel_url}\n")
                log("=" * 75)
                try:
                    with open("/content/tunnel_url.txt", "w", encoding="utf-8") as f:
                        f.write(tunnel_url + "\n")
                except Exception:
                    pass
                break

        if not tunnel_url:
            raise RuntimeError("cloudflared đã thoát mà không lấy được URL trycloudflare.com (xem log phía trên).")

        while True:
            time.sleep(30)
    except KeyboardInterrupt:
        log("\nĐã dừng server.")
    finally:
        tunnel_proc.terminate()
        ollama_proc.terminate()


if __name__ == "__main__":
    main()
