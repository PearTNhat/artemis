# RUN UI
```
.venv/bin/artemis ui
```
# SWITCH ACCOUNT

### Stop coblab
```
colab stop --session artemis-qwen
```
Bước 1: Xóa phiên đăng nhập cũ

Chạy lệnh này để xóa token tài khoản cũ khỏi máy:
```
bash
/home/nhat/.local/share/uv/tools/google-colab-cli/bin/python3 -c "import keyring; keyring.delete_password('google-colab-cli', 'oauth_token')"
```
Bước 2: Kích hoạt đăng nhập tài khoản mới

Chạy lệnh kiểm tra để kích hoạt luồng đăng nhập (lưu ý: phải chạy lệnh này trước, không chạy thẳng colab-start.sh vì script ẩn mất link đăng nhập):
```
bash
colab usage
```
Lúc này, màn hình Terminal sẽ hiện ra một thông báo và đường dẫn xác thực:

# 🧠 ARTEMIS & COLAB BENCHMARK MEMORY

Tài liệu này lưu trữ các bài học kinh nghiệm, quy tắc kỹ thuật và cấu hình quan trọng đã được thực chứng để các AI / Agent / Developer kế thừa và tuân thủ tuyệt đối trong toàn bộ dự án.

---

## ⚠️ 1. QUY TẮC CỐT LÕI: KHÔNG ĐƯỢC BẬT CHẾ ĐỘ THINKING CHO QWEN (COLAB / OLLAMA)

### 📌 Hiện tượng & Nguyên nhân sự cố 0/52:
* **Sự cố:** Khi chạy model `qwen3-vl:4b` trên Colab để đo benchmark (payload grounding) hoặc điều khiển thiết bị nhanh, model bị chấm **0/52 (trượt 100% tất cả các bài)**.
* **Nguyên nhân cốt lõi:**
  1. Bản model `qwen3-vl:4b` trên Ollama có hỗ trợ cơ chế suy nghĩ ẩn (Reasoning / Thinking) sinh thẻ `<think> ... </think>`.
  2. Các kịch bản grounding và automation thời gian thực giới hạn token đầu ra rất ngắn (`max_out = 20` hoặc `num_predict = 20`) để đạt tốc độ sinh cực nhanh (`gen < 0.1s`).
  3. Khi chế độ thinking được kích hoạt, **toàn bộ 20 token bị model đốt sạch vào việc suy nghĩ ẩn** (`<think> I need to look at the UI...`). Model chạm giới hạn độ dài (`done_reason: length`) và bị cắt cụt trước khi kịp xuất ra chuỗi JSON quyết định `{"index": N}`.
  4. Bộ chấm điểm không tìm thấy chuỗi `index: N` hợp lệ nên toàn bộ 52 bài test đều bị tính là sai (`ok: false`).

### 🛠️ Quy tắc bắt buộc cho AI / Developer:
1. **Luôn tắt Thinking trong API Ollama:**
   * Khi gọi `/api/chat`, bắt buộc phải truyền `"think": false` trong payload:
     ```json
     {
       "model": "qwen3-vl:4b-16k",
       "messages": [...],
       "stream": false,
       "think": false,
       "options": {
         "temperature": 0,
         "num_predict": 20
       }
     }
     ```
   * Trong script `bench.py`: Luôn chạy kèm cờ `--no-think` khi kiểm thử với các biến thể có thinking (hoặc mặc định tắt thinking khi đo thời gian/độ chính xác).
2. **Luôn dùng `qwen3-vl:4b-instruct` thay vì `qwen3-vl:4b` khi build model:**
   * Bản gốc `qwen3-vl:4b` trên Ollama trỏ tới `dhiltgen/qwen3-vl:4b-thinking`.
   * Bản `qwen3-vl:4b-instruct` là bản Instruct thuần túy (capabilities: `completion, vision, tools`, KHÔNG có `thinking`).
   * Khi tạo model `qwen3-vl:4b-16k`, luôn dùng `FROM qwen3-vl:4b-instruct` với `PARAMETER temperature 0` và `PARAMETER num_ctx 16384`.
3. **Cấu hình ARTEMIS (`artemis.qwen.jsonc`):**
   * Đối với các model Qwen / Local Ollama, không bật thinking level cao (`"thinking_level": "off"` hoặc `null`, `"include_thoughts": false`) cho các node `planner`, `operator`, `checker`, `explorer`.
3. **Phân tách kết quả đo (Benchmark Evaluation):**
   * Model chạy ở chế độ thường (`think: false`) và model chạy có suy nghĩ (`think: true`) có phân phối token và thời gian phản hồi hoàn toàn khác nhau.
   * Khi đo lại (ví dụ: Wireframe v2 với `think: false`), **bắt buộc phải ghi kết quả ra file `.jsonl` riêng biệt** (ví dụ `results/qwen3-vl-4b-wireframe-v2.jsonl`), không ghi đè vào các file đo cũ để đảm bảo tính minh bạch và chuẩn xác của dữ liệu khoa học.

---

## ⚡ 2. CẤU HÌNH VÀ VẬN HÀNH COLAB GPU T4

### 1. Tunnel & Port:
* **Cổng chuẩn:** `127.0.0.1:11435` kết nối thông qua Google Native SSH Proxy Mode (`colab ssh --proxy-mode -s artemis-qwen`).
* **Context Window:** Qwen-VL được cấu hình context `16.384` tokens (16k) để đủ sức chứa cây UI XML lớn và ảnh độ phân giải 768px.

### 2. Lưu trữ Model trên Google Drive:
* Thư mục chuẩn: `/content/drive/MyDrive/ollama_models`.
* **Tránh lỗi `ValueError: Mountpoint must not already contain files`:**
  * Thư mục `/content/drive` phải hoàn toàn rỗng hoặc chưa tồn tại trước khi gọi `drive.mount()`. Nếu tồn tại thư mục rác do script tạo tạm, phải `shutil.rmtree('/content/drive')` trước khi mount.
* **Tài khoản Google sở hữu:**
  * Phiên Colab CLI chạy dưới tài khoản nào (`antigravity.pv@gmail.com`) thì khi cấp quyền Drive bắt buộc phải đăng nhập chính tài khoản đó. Nếu model nằm ở tài khoản khác (`letuannhat105@gmail.com`), phải dùng tính năng **"Thêm lối tắt vào Drive" (Add shortcut to Drive)** của tài khoản chính.

---

## 📊 3. BÀI HỌC TỐI ƯU GROUNDING PAYLOAD (ARTEMIS TESTING)

1. **Selective Set-of-Marks (`compact_somU`):**
   * Chỉ đánh số và vẽ viền đỏ lên các **phần tử không nhãn (unlabeled icons, toggle)**.
   * Giữ nguyên ảnh thật không che khuất chữ $\rightarrow$ Đạt điểm cao nhất toàn diện (**51/52 = 98.1%**).
2. **Loại bỏ Wireframe đen trắng thuần:**
   * Wireframe thuần làm mất chi tiết nhận diện của icon và tốn token tương đương ảnh thật mà độ chính xác kém hơn.
3. **Chuẩn hóa Tọa độ tâm (`@cx,cy`):**
   * Định dạng `[index] "label" @cx,cy` giúp tiết kiệm 25–35% token so với 4 tọa độ góc `x1,y1,x2,y2` và giúp VLM định vị điểm chạm tốt hơn.

---

## 🔑 4. CƠ CHẾ XOAY VÒNG NHIỀU GEMINI API KEYS & CHẠY ĐA LUỒNG (--workers)

* **Vấn đề:** Gemini Free tier bị giới hạn 15 RPM. Khi chạy tuần tự với 1 key sẽ tốn nhiều thời gian. Khi chạy song song nhiều worker dễ gặp xung đột ghi file hoặc bị rate limit (HTTP 429).
* **Cấu hình:** Khai báo danh sách key phân cách bằng dấu phẩy trong `artemis/.env`:
  `GEMINI_API_KEYS=key1,key2,key3,key4,key5`
* **Cơ chế & Đa luồng (`--workers N`):**
  1. `bench.py` hỗ trợ đối số `--workers` (mặc định 1, chạy song song 2 luồng với Gemini giúp giảm một nửa thời gian benchmark).
  2. **Thread-Safe Key Rotation & File Lock:**
     - `_gemini_lock`: Đảm bảo các worker thread lấy key xoay vòng (Round-robin) an toàn tuyệt đối. Điểm bắt đầu được khởi tạo ngẫu nhiên (`random offset`) để không dồn tải cố định vào key đầu tiên.
     - `GEMINI_API_KEY` đơn lẻ trong `.env` luôn trỏ tới key mới nhất còn 100% quota để các tác vụ AI agent mặc định không bị dính limit của key cũ.
     - `_file_lock`: Đảm bảo việc ghi từng dòng kết quả JSONL vào file `--out` diễn ra tuần tự, không bị đan xen hay hỏng file.
  3. **Auto-Blacklist & Tự động khóa key:**
     - **Tạm khóa khi gặp HTTP 429 (Rate Limit):** Key bị limit sẽ lập tức bị tạm khóa và loại bỏ khỏi danh sách active. Nếu toàn bộ key đều bị limit, hệ thống tự động sleep 60s để Google reset hạn mức rồi mở khóa lại.
     - **Khóa vĩnh viễn khi gặp HTTP 403 / 400 (Chưa bật Free Tier / Key hỏng):** Những key chưa kích hoạt Free Tier hoặc sai project sẽ bị khóa vĩnh viễn trong suốt phiên chạy và không bao giờ gọi lại nữa.
     - Khi một key bị lỗi hoặc khóa, request được tự động chuyển ngay sang key hoạt động tiếp theo mà không làm crash hay dừng benchmark.
     * Nếu toàn bộ các key đều bị limit (hết sạch quota), script sẽ cảnh báo và tạm dừng 60s để chờ hạn mức RPM của Google hồi phục rồi mới reset lại.

  4. **Tự động đổi key khi điều khiển UI thật ở điện thoại (ARTEMIS Core Integration):**
     - Module `artemis.llm.google.key_pool` quản lý singleton `GeminiKeyPool` cho toàn bộ hệ thống agent (FlashRunner, Planner, Operator, Checker, v.v.).
     - Khi đang thao tác trên thiết bị thật, nếu Google API trả về `HTTP 429` (Rate limit) hoặc `HTTP 403` (Unbilled/Invalid), tầng phục hồi `_run_with_recovery` trong `artemis/services/llm.py` sẽ **ngay lập tức hot-swap key trên client LangChain sang key kế tiếp** và gửi lại request ngay mà không cần sleep hay pause task.
     - Key bị 429 được đưa vào hàng chờ hồi phục 60s; key bị 403 bị khóa vĩnh viễn trong phiên. Đảm bảo trải nghiệm điều khiển điện thoại trơn tru, không gián đoạn.


---

## 💡 5. QUY TẮC CHỌN MODEL GEMINI ÍT BỊ RATE LIMIT (`gemini-3.1-flash-lite`)

* **Quy tắc bắt buộc cho AI / Developer:**
  * Khi cấu hình hoặc chọn model Google Gemini cho các tác vụ mặc định / fallback (trong `artemis*.jsonc` hoặc script), **ưu tiên sử dụng `gemini-3.1-flash-lite`** để hạn chế tối đa tình trạng bị dính rate limit (`HTTP 429`) so với các bản `gemini-3.6-flash` / `gemini-3.5-flash`.
  * Ví dụ cấu hình ưu tiên ít bị limit:
    ```json
    "default": {
      "provider": "google",
      "model": "gemini-3.1-flash-lite",
      "fallback": {
        "provider": "google",
        "model": "gemini-3.5-flash-lite"
      }
    }
    ```
  * Nếu chạy kèm local Qwen (`qwen3-vl:8b-32k`) thì vẫn ưu tiên `gemini-3.1-flash-lite` cho phần Google/fallback để tránh nghẽn quota.
