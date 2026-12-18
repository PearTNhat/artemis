# KẾ HOẠCH: LÀM SẠCH NGỮ CẢNH PROMPT & SỬA LỖI STATE CHO FLASH AGENT (v3)

Ngày: 2026-12-18 · Trạng thái: **Nhóm A đã hoàn thành ✅ (L-189..L-192 trên nhánh `gemini/prompt-harness`); Nhóm B chờ đo A/B** · Dựa trên trace `bb54c25d-7450-4ea2-9a30-a79cbeca8c57`

> [!NOTE]
> **Phạm vi, model mục tiêu & nguyên tắc triển khai:**
> - **Model mục tiêu:** `Qwen4-35B-A3B` (cùng fallback `gemini-3.1-flash-lite`). Mọi thay đổi động tới hành vi prompt/note/schema phải kiểm chứng trên Qwen, không suy luận một chiều từ trace Gemini.
> - **Không xử lý lại bug Turn 14–15 của `bb54c25d`:** Đã được vá ở **L-177, L-179, L-180** (`classify_user_note` + `irreversible`), giữ `TapSafetyJudge` stateless theo L-132; cần chạy lại trên máy thật để nghiệm thu.
> - **Không nhằm giảm bottleneck thời gian chạy:** Độ trễ chính trên `bb54c25d` nằm ở `observe_s` (chuyển SVG 2–6s + `settle_s` 3–3.7s/turn) và `TapSafetyJudge` (6–15.8s/lần) — cần tách sang bài toán tối ưu latency riêng.

---

## 1. Bốn vấn đề thực tế đã xác thực trong Codebase

1. **Lịch sử chat lẫn vào `goal` & lỗi xé số hàng nghìn dấu chấm:**
   - `apps/admin_console/services/conversation_context.py:16` nối khối `CONTEXT_MARKER = "[Chat context: earlier tasks in this conversation]"` thẳng vào `goal`. Hai guard (`artemis/agents/flash/typed_source_guard.py:102`, `artemis/agents/flash/stop_point_guard.py:100`) đang phải tự `.split("[Chat context", 1)` thủ công, còn `FlashRunner` thì không cắt trước khi trích literal.
   - **Lỗi cùng loại trong `extract_requested_literals` (`artemis/workflow/targets.py:100-148`):** `_NUMBER_LITERAL_RE` chỉ hỗ trợ dấu `,` (`\d[\d,]{1,}\d`), không hỗ trợ dấu `.` phân cách hàng nghìn. Thử nghiệm `extract_requested_literals("…giá dưới 120.000đ, giao tới 137 Lê Lợi")` trả về `['120', '137']` — nghĩa là dù đã tách lịch sử chat, đề bài có giá tiền kiểu Việt Nam (`120.000đ`) vẫn sinh ra `"120" ✗ not entered yet`. Ngoài `FlashRunner`, `artemis/workflow/recorder.py:801` cũng gọi hàm này nên sẽ cùng hưởng lợi.
2. **Bug `[Typed so far]` bị ghi đè bằng placeholder ngay từ lượt gõ đầu (`runner.py:2558`, lỗi ở `2627-2641` & `2812-2863`):**
   - Trong SVG-only mode (`artemis/vision/svg_observation.py:118-157`), `_element()` đặt placeholder vào `text` và để `hint == ""`.
   - Trong `_record_typed_field_entry` (`runner.py:2558`, đoạn `2627-2641`): `live_node = _locate_in_raw(post_raw) or _locate_in_raw(pre_raw)`. Khi màn sau không còn ô nhập, code fallback về `pre_raw` (ô trước khi gõ đang chứa placeholder `"Bạn đang thèm gì nào?"`), thấy `hint == ""` và ghi đè `stored_text = live_txt` — làm hỏng ngay từ Turn 7.
   - Trong `_typed_progress_line` (`runner.py:2812`, đoạn `2844-2863`): khi quay lại màn hình có ô reset về placeholder, `live_by_key[fk]` tiếp tục ghi đè `item["text"]` và không khử trùng các mục lặp `(label, text)`.
3. **Bảng chú giải `SVG_LEGEND` cố định lặp lại ở mọi lượt (`svg_observation.py:28-41`, `113-115`):**
   - `legend_for(svg)` (`svg_observation.py:113-115`) luôn ghép cả khối `SVG_LEGEND` (~1,277 chars) vào mọi `# CURRENT OBSERVATION`, dù nội dung trùng ~70% với `# 2. THE SCREEN (SVG)` trong `flash_runner.md`.
4. **Chuỗi OCR lặp từ vô nghĩa trong SVG:**
   - Một số dòng OCR lỗi sinh ra từ lặp liên tiếp (ví dụ `"thí thí thí thí thí..."` ở Turn 2 của `bb54c25d`). Cần lọc ngay trong bộ chuyển `benchmarks/img_to_svg/` để cả SVG gửi AI lẫn `indexed_elements` mà các guard so khớp dùng chung một chuỗi chữ nhất quán.

---

## 2. Kế hoạch triển khai (Chia 3 nhóm theo mức rủi ro)

> Tuân thủ `AGENTS.md §5`: các hàm thuần mới đặt ngoài `FlashRunner` để test trực tiếp không cần dựng runner; không phình thêm logic nghiệp vụ vào `runner.py`.

---

### Nhóm A — Làm ngay (Bug thật, lợi ích rõ, rủi ro cực thấp) — ✅ ĐÃ XONG

#### ✅ A.1. Tách `raw_goal` khỏi `[Chat context]` & sửa tách số hàng nghìn trong `extract_requested_literals` (`L-189`, commit `de0a4be0`)
- **Tách `raw_goal` dùng chung:**
  - Định nghĩa hàm thuần `split_goal_and_chat_context(text: str) -> tuple[str, str]` (khớp `CONTEXT_MARKER = "[Chat context: earlier tasks in this conversation]"` từ `apps/admin_console/services/conversation_context.py:16`), dùng thống nhất tại `FlashRunner`, `typed_source_guard.py:102`, `stop_point_guard.py:100`.
  - `extract_requested_literals` và bộ trích `user_rules` chỉ đọc `raw_goal`, không đọc khối lịch sử chat.
- **Sửa `extract_requested_literals` & `normalize_field_value` (`artemis/workflow/targets.py:91-148`):**
  - Cập nhật `_NUMBER_LITERAL_RE` để giữ nguyên một số phân cách hàng nghìn bằng `.` hoặc `,` (nhóm đúng 3 chữ số sau mỗi dấu ngăn: `\d{1,3}(?:[.,]\d{3})+`, ví dụ `120.000`, `1.250.000`, `1,250,000`) thành **một literal duy nhất**, không xé `120.000đ` thành `['120']` hay `137.000` thành `['137', '000']`.
  - Đảm bảo không tách nhầm đơn vị tiền tệ dính liền (như `120.000đ`, `120.000d`, `120.000₫`) thành nửa số đầu, và không ghép sai địa chỉ IP (`192.168.1.120`) hay số phiên bản (`1.2.3`).
  - Kiểm tra đồng bộ `_THOUSANDS_NUM_RE` trong `normalize_field_value` (`targets.py:92-94`) để so khớp nhất quán giữa `120.000` và `120000`.

#### ✅ A.2. Sửa triệt để bug `[Typed so far]` ở cả 2 vị trí (`runner.py`) (`L-190`, commit `c74b0fc2`)
1. **`_record_typed_field_entry` (`runner.py:2558`, sửa đoạn `2627-2641`):**
   - Tách rõ `post_node = _locate_in_raw(post_raw)` và `pre_node = _locate_in_raw(pre_raw)`.
   - Khi `post_node is None`, chỉ dùng `pre_node` để lấy metadata (`label`, `resource-id`, `hint`, `password`, `bounds`) — **tuyệt đối không dùng `live_txt` của `pre_node` để ghi đè `stored_text`**.
   - Khi đọc `live_txt` từ `post_node`: nếu `fold(live_txt) == fold(label)` (trùng placeholder) thì giữ nguyên `raw_val` đã gõ.
2. **`_typed_progress_line` (`runner.py:2812`, sửa đoạn `2844-2863`):**
   - Khi đồng bộ `live_by_key[fk]`: không ghi đè `item["text"]` nếu `fold(live_by_key[fk]) == fold(item.get("label") or "")`.
   - Khử trùng các mục lặp `(fold(label), fold(text))` khi format chuỗi hiển thị.

#### ✅ A.3. Đưa `SVG_LEGEND` cố định vào `flash_runner.md`, chỉ giữ `_EXTRA_LEGEND` có điều kiện (`L-191`, commit `1aaa6854`)
- **`artemis/agents/flash/flash_runner.md`:** Gộp các quy ước tĩnh trong `SVG_LEGEND` (`svg_observation.py:28-41`) vào mục `# 2. THE SCREEN (SVG)` (gộp các ý trùng lặp, giữ gọn).
- **`artemis/vision/svg_observation.py:113-115`:**
  - Giữ nguyên hằng `SVG_LEGEND` và hành vi mặc định của `legend_for(svg)` cho mọi caller khác đang dùng (như `explorer/svg_locate.py` hoặc script benchmark).
  - Thêm tuỳ chọn `include_base: bool = True` cho `legend_for(svg, include_base=...)` (hoặc hàm `extra_legend_for(svg)`); nhánh Flash truyền `include_base=False` để chỉ gắn `_EXTRA_LEGEND` khi tag tương ứng (`card`, `drag-handle`, `input`, `keyboard`, `cut-off`, `covered`, `nav-bar`…) thực sự có mặt trong SVG.

#### ✅ A.4. Lọc chuỗi OCR lặp từ vô nghĩa ngay trong bộ chuyển `benchmarks/img_to_svg/` (`L-192`, commit `ba11f0ee`)
- Đặt bộ lọc trong pipeline tạo text của `benchmarks/img_to_svg/` (trước khi xuất `<text>` vào SVG) để **cả SVG gửi AI và `indexed_elements` cho các guard cùng nhận một chuỗi sạch nhất quán**.
- Quy tắc an toàn: chỉ rút gọn chuỗi có **cùng một từ chữ cái lặp liên tiếp ≥ 4 lần** (ví dụ `"thí thí thí thí thí"`), **loại trừ hoàn toàn chữ số và ký tự đơn** để không bao giờ cắt nhầm OTP, số điện thoại, giá tiền.

---

### Nhóm B — Làm có kiểm chứng A/B (Bắt buộc đo hành vi trên Qwen4-35B-A3B & `benchmarks/device_pages`)

#### B.1. Rút gọn `# 1. EACH TURN` & header `PLAN` (kiểm trước trên `Qwen4-35B-A3B`)
- **Kiểm tra điều kiện trên Qwen4-35B-A3B trước khi sửa:** xác minh xem phần thinking của Qwen có được lưu vào lịch sử các lượt sau hay không.
  - Nếu **có** (hoặc Qwen vẫn tự ghi text khi cần nhớ giá trị): rút `# 1. EACH TURN` còn 1 dòng (*"Only write text before a tool call when you need to record values needed later (codes, prices, names)"*) và rút gọn dòng header dài dòng của `PLAN` trong `user_rules.py:325-337` (vẫn **giữ nguyên các bước `PLAN` ở tail**).
  - Nếu Qwen không giữ thinking trong lịch sử: giữ hướng dẫn ghi note ngắn các giá trị cần nhớ.

#### B.2. Rút gọn mô tả schema (`swipe`, `ask_user_choice`, `rule_check`, recall tools) — CHỈ làm khi có A/B
- Các mô tả của `swipe`, `ask_user_choice` (3,524 chars) và `rule_check` chứa nhiều bài học từ các mục `L-xxx`, nên đây là **thay đổi có rủi ro hồi quy cao nhất**.
- **Yêu cầu bắt buộc:**
  - Giữ nguyên toàn bộ công cụ tra lịch sử (`search_history`, `replay_steps`, `get_step_screenshot`), chỉ xét rút gọn câu chữ mô tả (không tắt công cụ).
  - Rà từng câu trong mô tả với `LOI_DA_GAP.md` để không xoá mất ràng buộc từng sửa bug.
  - Chạy so sánh A/B trên bộ `benchmarks/device_pages` **trước và sau khi nén** (chia thành từng đợt nhỏ để tránh đầy RAM máy). Chỉ merge nếu tỷ lệ pass hành vi **không giảm**.

---

### Nhóm C — Hoãn / Bỏ khỏi kế hoạch này

| Hạng mục | Lý do hoãn / bỏ |
|---|---|
| Chuyển `# 8. OBJECTIVE` (`goal`) ra khỏi `SystemMessage` sang `Message 2` | `SystemMessage` vốn đã bất biến trong suốt 1 task; lợi ích cache chỉ xuất hiện cross-task, trong khi đổi vị trí mục tiêu sát observation có rủi ro với model nhỏ. Chỉ cân nhắc sau nếu có A/B. |
| Tắt sẵn công cụ tra lịch sử (`search_history`, `replay_steps`, `get_step_screenshot`) | Flash nén lịch sử chứ không cắt bỏ; task dài (> 40 bước) cần các tool này để đọc lại bước đã nén, và bật/tắt giữa chừng sẽ phá prefix cache. |
| Bỏ `HumanMessage(--- Action Execution Result ---)` | Thiết kế có chủ đích liên kết 3 chỗ (`runner.py:27`, `flash_runner.md:29`, `step_capsule.md:12`), chỉ xuất hiện ở turn lỗi nên tiết kiệm rất ít. Đẩy xuống cuối cùng (hoặc giữ nguyên). |
| `SteeringNote` auto-resolve, `plan_tracker.py`, gating `wait_for_delay`, cắt `<path>` dài | Đã vá hoặc rủi ro hồi quy / vi phạm `AGENTS.md §2.7`. |

---

## 3. Bản đồ file dự kiến (Nhóm A — làm trước)

| File | Vị trí xác thực | Thay đổi |
|---|---|---|
| `artemis/workflow/targets.py` | `L91-148` (`normalize_field_value`, `extract_requested_literals`) | Hỗ trợ số phân cách hàng nghìn bằng `.` và `,` (giữ nguyên 1 số, không xé `120.000đ`, không gãy IP) |
| `artemis/agents/flash/runner.py` | `L2558` (`_record_typed_field_entry`, lỗi ở `2627-2641`), `L2812` (`_typed_progress_line`, đoạn `2844-2863`) | Tách `raw_goal` trước khi trích literal/rules; tách `post_node`/`pre_node` không ghi đè `stored_text` từ `pre_raw` hay placeholder; khử trùng `[Typed so far]`; truyền `include_base=False` cho SVG legend |
| `artemis/agents/flash/typed_source_guard.py`, `stop_point_guard.py` | `L102`, `L100` | Dùng chung hàm tách `raw_goal` / `chat_context` |
| `artemis/agents/flash/flash_runner.md` | `# 2. THE SCREEN (SVG)` | Gộp các quy ước tĩnh của `SVG_LEGEND` vào `# 2` |
| `artemis/vision/svg_observation.py` | `L28-41`, `L113-115` (`legend_for`) | Thêm tham số `include_base: bool = True` (giữ tương thích mọi caller cũ) |
| `benchmarks/img_to_svg/` | Bước sinh chuỗi text OCR | Thêm bộ lọc rút gọn từ chữ cái lặp liên tiếp ≥ 4 lần (trừ chữ số / ký tự đơn) |

---

## 4. Tiêu chí nghiệm thu & Kiểm thử

### 4.1. Unit Tests bắt buộc cho Nhóm A
1. [x] `test_extract_requested_literals_thousands_dot_and_currency`:
   - `"giá dưới 120.000đ, giao tới 137 Lê Lợi"` → không sinh `"120"` bị cắt cụt; giữ đúng `"120.000"` và `"137"`.
   - `"137.000"` → `["137.000"]` (không tách thành `["137", "000"]`), `"1.250.000"` → `["1.250.000"]`.
   - `"192.168.1.120"` không bị gộp sai thành số hàng nghìn; `normalize_field_value("120.000") == normalize_field_value("120000")`.
2. [x] `test_split_goal_and_chat_context_no_literal_leak`:
   - `goal` kèm `[Chat context: earlier tasks in this conversation]` có `"137.000"` / `"120.000"` → `[Requested values]` không chứa các số của task cũ.
3. [x] `test_typed_so_far_no_pre_raw_or_placeholder_overwrite`:
   - Sau `input_text("trà sữa maycha")`, khi `post_raw` không còn ô nhập (fallback `pre_raw`) → `stored_text` giữ `"trà sữa maycha"`, không bị ghi đè thành `"Bạn đang thèm gì nào?"`.
   - Khi quay lại màn hình thấy ô reset về placeholder → `[Typed so far]` giữ `"trà sữa maycha"` và không in lặp 2 lần.
4. [x] `test_svg_legend_not_repeated_on_flash_but_preserved_for_other_callers`:
   - `legend_for(svg)` mặc định vẫn có `SVG_LEGEND`; `legend_for(svg, include_base=False)` chỉ trả `_EXTRA_LEGEND` tương ứng các tag có mặt trong `svg`.
5. [x] `test_img_to_svg_ocr_repeated_word_filter_in_detect_text` & `test_clean_repeated_ocr_words_preserves_numbers_and_single_chars`:
   - Rút gọn `"thí thí thí thí thí"` nhưng giữ nguyên `"0000"`, `"1111 1111"`, `"120.000"`, và SVG + `indexed_elements` nhận cùng một text.

### 4.2. Kiểm thử hồi quy & Đánh giá hành vi
- **Unit regression toàn bộ:**
  ```bash
  uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/
  ```
  và bộ test SVG trong `benchmarks/img_to_svg/`.
- **Kiểm chứng hành vi (bắt buộc cho Nhóm B, khuyến nghị cho Nhóm A):**
  - Chạy bộ `benchmarks/device_pages` **theo đợt nhỏ** (tránh tràn RAM) trước và sau khi sửa trên `Qwen4-35B-A3B` để xác nhận không giảm tỷ lệ pass.
  - Chạy lại kịch bản thực tế `bb54c25d` để nghiệm thu đồng thời Nhóm A và các bản vá L-177..L-181.
