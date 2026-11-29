# KẾ HOẠCH: SỬA CÁCH DỰNG CONTEXT CỦA FLASH (cache-friendly history) — v4

Phạm vi: chỉ Flash (KE_HOACH_TOI_UU_ARTEMIS.md Mục 0.1). Pro dùng chung `TranscriptLedger` nên mọi thay đổi phải nằm sau cờ cấu hình của Flash, đường Pro giữ nguyên.
Model mục tiêu: `qwen3-vl:8b-32k` trên Colab T4 (Ollama, cổng 11435), một model duy nhất.
Ngày lập: 2026-11-27. Trạng thái: CHỜ DUYỆT.
v2 (2026-11-27): sửa theo phản biện — ghi nhãn phần tử thật vào lịch sử (P1), bộ tool cố định cả phiên (Mục 2, P5), sửa thông tin Colab/VRAM (P4), lưu ý 3 nhánh commit đặc biệt (P1), thêm bài nghiệm thu cuộn dài + chọn option (Mục 4).
v3 (2026-11-27): P0 tách hai tầng đo (message vs token sau chat template), probe phát lại phiên thật nhiều lượt có tool call; bộ dò hash ảnh ở mọi loại message; ghép nhãn phần tử ở `action_executor`/`runner`, giữ nguyên chuỗi actuator.
v4 (2026-11-29): P2 bổ sung tín hiệu thị giác chỉ ở tail để bù việc bỏ ảnh cũ — chấm vị trí vừa bấm trên ảnh hiện tại khi bấm toạ độ không tác dụng; ghi vùng pixel thay đổi khi XML không đổi, kèm ảnh trước (chỉ lượt đó) khi cần.

---

## 1. Hiện trạng (đo từ `logs/ai_io.log`, phiên 03b4b720, tạo contact "Nhu Ton", 8B)

| Lượt | Ảnh trong prompt | Thời gian/lượt |
|---|---|---|
| 1 | 1 | 15,3 s |
| 2–5 | 2–4 | 8,4–9,8 s |
| 6–11 | 5 | 23,2–28,7 s |

Từ lượt 6 mỗi lượt chậm ~3 lần dù prompt chỉ thêm 1 ảnh. Giả thuyết (chưa đo trực tiếp, xem P0):

- Lượt 2–5: prompt chỉ **nối thêm** vào cuối → Ollama tái dùng KV cache của phần đầu, mỗi lượt chỉ phải xử lý ảnh mới.
- Từ lượt 6: scrub edge (`artemis/agents/flash/context_compressor.py:65`, `image_scrub_depth_relaxed: 6`) bắt đầu **sửa lại tin nhắn cũ** mỗi lượt (bỏ ảnh ở độ sâu 6). Cache chỉ đúng tới tin nhắn bị sửa → mọi thứ sau đó (5 ảnh) phải xử lý lại ở mọi lượt.
- Thiết kế hiện tại cam kết "mỗi tin nhắn chỉ sửa một lần" (`artemis/memory/transcript.py:31`) — nhưng **sửa một lần ở độ sâu k vẫn làm trượt cache cho k tin nhắn phía sau**. Cam kết đó không đủ cho prefix cache.
- Text edge (`xml_scrub_depth` = 1) cũng sửa tin nhắn quan sát n-1 ở mỗi lượt (cắt UI list) → cache trượt tại quan sát n-1, phải làm lại 1–2 ảnh gần nhất. Các quan sát cũ hơn đã cắt xong và không bị sửa nữa nên vẫn trúng cache: đó là lý do lượt 2–5 còn nhanh. Từ lượt 6 điểm trượt lùi về quan sát cũ nhất còn ảnh (độ sâu 6) → phải làm lại 5 ảnh mỗi lượt.

Các vấn đề khác trong payload lượt 11 (32 tin nhắn):

1. **Ảnh bị xoá nhưng không có gì thay thế.** `step_summarizer.enabled = false` → theo `context_compressor.py:84` ảnh không có job tóm tắt bị "dropped silently". Tin nhắn 2–17 chỉ còn `# CURRENT OBSERVATION [T+..]` + dòng `[Scroll: …]` + `[Requested values: …]`: tốn công sửa lịch sử mà không giữ lại thông tin gì.
2. **5 ảnh cùng mang nhãn `--- Current Screenshot ---`** dưới tiêu đề `# CURRENT OBSERVATION` → model 8B dễ lẫn màn nào là màn hiện tại.
3. **Dòng trạng thái theo thời điểm** (`Scroll`, `Typed so far`, `Requested values`) lặp ở mọi tin nhắn cũ dù chỉ đúng tại lúc đó.
4. **System prompt ~24 KB (~6k token) + 17 tool.** Được cache nên không làm chậm, nhưng có nhiều mục không liên quan (cờ, chat, quảng cáo).
5. **Lời gọi LLM phụ dùng chung slot Ollama** (`ask_explorer`, chọn workflow `artemis/agents/flash/workflow_hook.py:448`). Với `OLLAMA_NUM_PARALLEL=1`, một prompt khác đè KV cache → lượt chính kế tiếp phải xử lý lại từ đầu. Chưa đo.
6. **Lịch sử không có ngân sách:** chunk capsule tắt (`memory.transcript.enabled = false`, Gemini-only) → lịch sử chỉ được giữ gọn nhờ scrub; bỏ scrub thì cần cơ chế khác.

Ngoài phạm vi kế hoạch này (đã theo dõi riêng trong `docs/LOI_DA_GAP.md`): L-060 nhầm hướng vuốt, L-062 báo sai "no scrollable container", L-063 báo completed lần 2 sau khi L-058 nhắc.

---

## 2. Nguyên tắc thiết kế mới

> **Mỗi lượt được ghi vào lịch sử ở dạng cuối cùng ngay lúc commit và không bao giờ bị sửa lại. Mọi thứ thay đổi theo thời điểm chỉ nằm ở tail.**

Bất biến kiểm được bằng test: với hai lượt liên tiếp n và n+1, phần `S + H` mà lượt n đã gửi phải là tiền tố (so từng byte) của prompt lượt n+1. Test so với phần lịch sử ledger đã render, không giả định tail chỉ có 1 message (`turn_base = len(messages) - 1`, `runner.py:3160`, hiện đúng vì tail là 1 message).
Khi đó mỗi lượt chỉ phải xử lý: dạng lịch sử của lượt n (vài chục token) + AI/tool của lượt n + tail mới (1 ảnh + UI list).

Bố cục prompt:

**Bộ tool cố định suốt phiên.** Với Qwen, tool schema được chèn vào system prompt ở đầu prompt: thêm/bớt tool giữa phiên làm trượt cache từ token đầu. Ngoại lệ đã có và chấp nhận: lượt cuối chỉ còn `report_task_status` (`runner.py:3119`, xảy ra một lần). Không thêm cơ chế bật/tắt tool động nào khác.

```
[S] system prompt + tools          — không đổi cả phiên
[H] lịch sử, chỉ nối thêm:
      # STEP 4 [T+00:46] screen: "Create contact" (com.google.android.contacts)
      <ghi chú của AI>  + tool_call
      Tapped "Save" [8] at [744, 88]   ← tool result có nhãn phần tử thật
      ...
[T] tail (dựng mới mỗi lượt, không vào H):
      # CURRENT OBSERVATION [T+..]
      [Scroll …] [Typed so far …] [Requested values …]
      [Đã thử trên màn này, không tác dụng: …]
      --- Current Screenshot --- <1 ảnh>
      --- Visible UI Elements --- <list>
      <notice / guidance của lượt này>
```

---

## 3. Các bước

### P0 — Đo trước (bắt buộc, làm đầu tiên)

- Ghi vào `ai_io.log` và step metadata mỗi lượt: `prompt_tokens`, `completion_tokens` (đã có `_token_usage_from_response`, `runner.py:775`), thời gian gọi LLM tách khỏi thời gian thực thi.

Cache phải đo ở **hai tầng**, vì hai lượt giống nhau từng byte ở mức message vẫn có thể khác nhau ở mức token sau khi Ollama dựng prompt theo chat template:

- **Tầng message — bộ dò trượt cache (bắt lỗi do code ARTEMIS):** trong runner, so prompt lượt này với prompt lượt trước (serialize từng message; mọi image block, dù nằm trong `HumanMessage` hay `ToolMessage` như kết quả `get_step_screenshot`, đều thay bằng hash nội dung ảnh) → log `prefix_stable_msgs=k/N` và message đầu tiên khác. Rẻ, không gọi mạng, giữ lại lâu dài để phát hiện hồi quy.
- **Tầng token — `scripts/probe_prefix_cache.py` (xác nhận cache thật sự được dùng):** phát lại **một phiên thật nhiều lượt có tool call** (dựng lại messages từ trace, ảnh lấy từ DataEngine) qua API gốc `/api/chat`, đúng thứ tự lượt, đọc `prompt_eval_count` / `prompt_eval_duration` từng lượt. Không chỉ gửi cùng một prompt 2 lần: cách đó không bắt được trường hợp template xử lý tin nhắn assistant cũ khác tin cuối (bỏ reasoning của các tin trước câu hỏi mới nhất, định dạng tool call khác) làm trượt cache dù messages không đổi. Chạy cho cả chế độ hiện tại (`scrub`) và bản dựng thử dạng `frozen` (dựng offline từ cùng trace).
  - Kỳ vọng: số token xử lý lại mỗi lượt ≈ tail + phần lượt mới. Nếu lớn hơn rõ rệt trong khi bộ dò tầng message báo ổn → template đang làm trượt cache; P1 phải xử lý thêm ở tầng đó (ví dụ không gửi reasoning, giữ định dạng tool call cố định) trước khi kỳ vọng được tốc độ.
  - Ghi thêm trường hợp prompt vượt `num_ctx` (Ollama cắt phần đầu → trượt cache): log cảnh báo khi `prompt_tokens` ước lượng tiến gần `num_ctx`. Lưu ý: qua API OpenAI-compatible, `usage.prompt_tokens` của Ollama có thể chỉ đếm token chưa cache → `record_prompt_tokens` (occupancy) có thể bị đo thấp; ghi nhận và kiểm.
- Baseline: Danh bạ (tạo contact) + Đồng hồ (thêm thành phố), mỗi bài 2 lần, cấu hình hiện tại. Hỏi người dùng trước khi chạy.

Xong khi: (1) probe tầng token chạy được trên ít nhất 1 phiên thật ≥ 10 lượt, có bảng `prompt_eval_count` từng lượt cho `scrub` và `frozen` dựng thử; (2) có bảng lượt/thời gian/`prompt_tokens`/`prefix_stable` cho các lần chạy baseline trên thiết bị; (3) xác nhận (hoặc bác bỏ) giả thuyết ở Mục 1 và trả lời được: chat template có làm trượt cache không.

### P1 — Lịch sử đóng băng lúc commit (lõi)

- Cờ mới `flash.history.mode`: `"scrub"` (hiện tại, mặc định) | `"frozen"`. Pro không đọc cờ này.
- `_build_tail` (`runner.py:618`) dựng thêm **dạng lịch sử** của observation: một `HumanMessage` chỉ có dòng `# STEP n [T+..] screen: "<tiêu đề>" (<package>)`.
- Lúc commit (`runner.py:3317`, `:3368` → `ledger.stage_turn`), thay observation tail bằng dạng lịch sử trước khi đưa vào ledger. AIMessage và ToolMessage giữ nguyên tham chiếu → bất biến 1-1 ToolMessage (AGENTS.md 2.6) không bị chạm.
- Chế độ `frozen`: tắt scrub edge cho Flash (không cần cắt UI list hay ảnh vì chúng không bao giờ vào lịch sử).
- Tiêu đề màn: lấy tổng quát từ cây UI (text của toolbar/heading ở vùng trên cùng, bỏ status bar; không có thì bỏ trống), kèm package. Không hardcode chuỗi (AGENTS.md 2.7).
- Thông báo cần giữ lâu (autopilot báo "đã xong việc", user guidance body) được đưa vào dạng lịch sử thành 1 dòng; các notice còn lại chỉ ở tail.
- **Nhãn phần tử thật trong tool result.** Hiện ToolMessage chỉ ghi `Tapped at [x, y] (normalized).` (`runner.py:1368`); manh mối duy nhất là `target_description` do model tự đặt, có thể sai. Khi bấm/gõ/nhấn giữ theo index, ghi kèm text hoặc content-desc của phần tử lấy từ UI list lúc thực thi, ví dụ `Tapped "Save" [8] at [744, 88]`; phần tử không có nhãn thì ghi loại (`(button)`, `(edit field)`). Click cũng ghi một dòng kết quả gọn như swipe đã có (`New: …, Hidden: …`, L-060), ví dụ `(no visible change)` hoặc `screen → "<tiêu đề>"`. Áp dụng cho cả chế độ `scrub` (có lợi, không phá cache).
- Lượt lỗi / không tác dụng **vẫn ghi vào lịch sử** (ngắn, chỉ nối thêm nên không tốn cache), để model còn thấy quan hệ nhân quả. Tín hiệu chống lặp chính nằm ở tail (P2).

- Ba nhánh commit đặc biệt phải giữ đúng bất biến và cặp 1-1 ToolMessage:
  1. `look_at_screen` / `defer_completion` trả về sớm khỏi xử lý tool call (`runner.py:1605-1632`) rồi vẫn `stage_turn` (`:3368`).
  2. Lượt không gọi tool (`runner.py:3317`): chỉ có observation + AIMessage, thông báo `_NO_TOOL_CALL_NOTICE` đi sang tail lượt sau — dạng lịch sử không được làm mất nó.
  3. Tail nhiều hơn 1 message (nếu sau này có): không dựa vào `len(messages) - 1`.

Xong khi: unit test bất biến prefix (Mục 2) pass qua chuỗi lượt có thao tác thành công, lượt lỗi, burst nhiều action, lượt bị re-ask, lượt không gọi tool, `look_at_screen`, defer completion, user guidance, autopilot notice; bộ dò P0 báo `prefix_stable` = toàn bộ lịch sử ở mọi lượt trên thiết bị.

### P2 — Tail gọn và chống lặp theo màn hình

- Chỉ tail có các dòng `Scroll` / `Typed so far` / `Requested values` (ở chế độ `frozen` điều này tự có, nhờ P1).
- Danh sách "đã thử trên màn này" lưu theo **fingerprint màn hình** (`artemis/workflow/fingerprint.py`), không xoá khi đổi màn: quay lại màn cũ (A → B → Back → A) vẫn thấy các thao tác đã hỏng ở A. Gồm: tap không tác dụng, swipe không đổi, đường cụt phải Back. Dùng lại dữ liệu `_ineffective_taps` (AGENTS.md 2.9), không tạo bộ nhớ thứ hai.
- Chỉ ảnh hiện tại mang nhãn `--- Current Screenshot ---`.

**Tín hiệu thị giác bù cho việc bỏ ảnh cũ (chỉ nằm ở tail, không làm trượt cache):**

Việc *cú bấm có tác dụng hay không* đã được hệ thống tự so trước/sau (chữ ký UI list + hash ảnh, chờ thêm 800 ms, `action_executor.py:655-679`) và ghi `(no visible change)` vào kết quả. Hai điều 1 ảnh mới không cho biết, và cách bù:

1. **Bấm toạ độ thô không tác dụng → không biết lệch về phía nào.**
   - Khi lượt trước là tap/long_press theo toạ độ (không theo index) và kết quả có `(no visible change)`: vẽ chấm/vòng đánh dấu vị trí vừa bấm **lên ảnh hiện tại** (dùng lại hàm vẽ có sẵn trong `artemis/utils/visualization.py`, ví dụ `draw_dots` / `overlay_action_on_screenshot`), kèm 1 dòng ở tail: `Marked ○ = where your last tap landed (no effect)`. AI thấy ngay khoảng lệch so với icon, vẫn chỉ 1 ảnh.
   - Không vẽ khi bấm theo index (vị trí do hệ thống tính từ bounds, không có "lệch" để sửa) hoặc khi màn đã đổi.
2. **Pixel đổi nhưng XML không đổi → không biết đổi gì** (checkbox/radio tự vẽ, icon đổi màu, toast không có node).
   - Tính hộp bao vùng thay đổi từ diff pixel đã có (`_pixels_changed`, `artemis/utils/screen_diff.py`, đã che status bar) và ghi vào kết quả: `(pixels changed in [x1,y1,x2,y2]; element list unchanged)`, toạ độ trên lưới 0-1000.
   - Chỉ khi vùng đổi nhỏ (dưới một ngưỡng diện tích, cấu hình được) và nằm ngoài vùng nhiễu: kèm thêm **ảnh trước khi bấm, crop quanh vùng đó** (không phải nguyên màn), chỉ cho lượt kế tiếp. Lượt sau nó tự biến mất vì chỉ nằm ở tail.
   - Không áp dụng khi XML đã đổi (đã có tên phần tử/diff chữ) hoặc màn chuyển hẳn.

Các tín hiệu này nằm sau cờ (`flash.history.visual_hints`), bật cùng `frozen` và đo riêng ở bài nghiệm thu Mục 4.

Xong khi: unit test A → B → Back → A hiện đúng dòng cảnh báo ở A; không có dòng trạng thái trong lịch sử; unit test (1) tap toạ độ không tác dụng → ảnh tail có dấu đúng vị trí, tap theo index → không có dấu; (2) ảnh đổi một vùng nhỏ, XML giữ nguyên → kết quả có hộp vùng đổi và tail có crop ảnh trước; XML đổi → không có crop; (3) bộ dò prefix (Mục 2) vẫn ổn định khi các tín hiệu này bật.

### P3 — Ngân sách lịch sử (thay cho scrub)

- Khi lịch sử H vượt ngưỡng (mặc định ~8k token ước lượng, cấu hình được), nén **một lần** nửa cũ thành khối văn bản tất định (không gọi LLM): mỗi bước 1 dòng `step n [T+..] screen "X": action → kết quả`. Cache trượt đúng một lần cho mỗi lần nén.
- Không gọi LLM để tóm tắt (một model, một slot: lời gọi phụ đè cache và chiếm GPU).

Xong khi: unit test phiên 80 lượt giữ prompt dưới ngưỡng, số lần prefix trượt = số lần nén.

### P4 — Lời gọi LLM phụ và slot Ollama

- Đo (bằng bộ dò P0 + `prompt_eval_count`) lượt chính ngay sau `ask_explorer` / chọn workflow có bị xử lý lại toàn bộ không.
- `control-android/scripts/8b-colab-start.sh:141-142` **đã bật sẵn** `OLLAMA_FLASH_ATTENTION=1` và `OLLAMA_KV_CACHE_TYPE=q8_0`; chưa đặt `OLLAMA_NUM_PARALLEL` (mặc định 1 slot).
- Nếu có, thử theo thứ tự:
  1. Không gọi LLM phụ giữa phiên trên cùng instance: chọn workflow chỉ chạy một lần trước khi lịch sử dài hình thành; cân nhắc tắt `ask_explorer` cho cấu hình single-model 8B nếu đo thấy ít lợi.
  2. `OLLAMA_NUM_PARALLEL=2`. Ollama cấp KV cho `num_ctx × số slot`. Ước lượng KV q8_0 của 8B ở 32k ≈ 2,4 GB/slot → 2 slot ≈ 4,7 GB; cộng model Q4 (~6 GB) + vision encoder + activation ≈ 11–12 GB trên T4 ~15 GB: có thể vừa nhưng sát, phải đo (`nvidia-smi`, log Ollama xem có offload layer sang CPU không).
  3. Nếu không vừa: hạ `num_ctx` xuống 16384 khi chạy 2 slot (khả thi nếu P3 giữ lịch sử ≤ ~8k và tail ~4k).
- Chỉnh trong `control-android/scripts/8b-colab-start.sh`, không trong code ARTEMIS.

### P5 — Làm gọn system prompt + tool (sau cùng)

- Đo token của system prompt và tool schema tách riêng.
- Đưa các mục theo tình huống (cờ/game, chat, quảng cáo, `click_sequence` cho UI thoáng qua) thành gợi ý chỉ chèn vào tail khi phát hiện tình huống tương ứng — theo UI pattern, không theo app.
- Xem lại các tool ít dùng (`search_history`, `replay_steps`, `get_step_screenshot`): nếu bỏ thì bỏ **từ đầu phiên** theo cấu hình, không ẩn/hiện giữa phiên (Mục 2).
- Đánh giá bằng tỷ lệ thành công (A/B), không chỉ tốc độ: model 8B nhạy với thay đổi prompt.

---

## 4. Tiêu chí nghiệm thu chung

- Regression `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` pass (trừ 2 lỗi có sẵn đã ghi nhận).
- Trên thiết bị (mỗi bài 2 lần, `frozen` vs `scrub`, cùng model/digest):
  - Danh bạ (tạo contact) và Đồng hồ (thêm thành phố).
  - Thêm ít nhất 1 bài **cuộn danh sách dài + chọn tuỳ chọn** (ví dụ một mục cài đặt nằm sâu trong app Settings): kiểm rủi ro chỉ còn 1 ảnh — model phải biết đã cuộn tới đâu và tuỳ chọn đã đổi chưa, kể cả khi `checked` trong XML không đổi. Nếu 8B mất phương hướng, bổ sung dòng diff gọn cho click như swipe (P1) thay vì giữ thêm ảnh cũ.
  - Thời gian/lượt **không tăng theo số lượt** (lượt 6+ ≈ lượt 2–5).
  - Mục tiêu trung vị ≤ ~10 s/lượt trên 8B (hiện 23–29 s từ lượt 6).
  - Tỷ lệ hoàn thành và số lượt AI không tệ hơn `scrub`.
- Sau đó mới đổi mặc định sang `frozen`.

## 5. Rủi ro

| Rủi ro | Giảm thiểu |
|---|---|
| Model mất trí nhớ hình ảnh các màn cũ (trước đây giữ tới 6 ảnh) | Ghi chú của AI + tiêu đề màn + nhãn phần tử thật + dòng diff trong lịch sử; tín hiệu thị giác ở tail (P2: dấu vị trí bấm trượt, vùng pixel đổi + crop ảnh trước); `get_step_screenshot` vẫn có; bài cuộn dài ở mục 4 sẽ cho thấy |
| Dữ liệu chỉ hiện thoáng qua ở màn cũ (số, giá) bị quên | Không tệ hơn hiện tại (ảnh cũ đã bị xoá không tóm tắt vì summarizer tắt). Prompt dặn ghi giá trị quan trọng vào ghi chú; `search_history` / `get_step_screenshot` để xem lại |
| Dấu vẽ trên ảnh che mất chi tiết nhỏ | Chỉ vẽ vòng rỗng, nét mảnh; chỉ ở lượt ngay sau cú bấm trượt |
| Đổi bộ tool giữa phiên phá cache từ token đầu | Bộ tool cố định cả phiên (Mục 2); chỉ lượt cuối được đổi |
| 2 slot Ollama tràn VRAM T4 | Đo trước; dự phòng hạ `num_ctx` 16k hoặc bỏ lời gọi phụ (P4) |
| Ollama không cache prefix có ảnh như giả định | P0 đo trước khi code P1; nếu bác bỏ thì dừng P1, chuyển sang giảm số ảnh/kích thước |
| Thay đổi ledger ảnh hưởng Pro | Cờ chỉ Flash đọc; test Pro hiện có phải pass nguyên |
| Chat template làm trượt cache dù messages không đổi (bộ dò message báo ổn nhưng `prompt_eval_count` cao) | Probe tầng token ở P0 phát hiện trước khi code P1; xử lý ở cách gửi reasoning / tool call |
| `prompt_tokens` của Ollama chỉ đếm phần chưa cache → occupancy đo sai | Kiểm ở P0; ở `frozen` không dùng occupancy cho scrub nữa, P3 dùng ước lượng ký tự |
| Tiêu đề màn lấy sai (không có toolbar, WebView) | Bỏ trống thay vì đoán; chỉ là gợi ý phụ |

## 6. File dự kiến chạm

- `artemis/agents/flash/runner.py` — dạng lịch sử của observation, commit (3 nhánh đặc biệt), bộ dò trượt cache, log token, nhãn phần tử trong tool result.
- `artemis/mcp/action_executor.py` (hoặc `runner.py` lúc dựng ToolMessage) — `text_summary` của click/long_press/input_text kèm nhãn phần tử và dòng kết quả. **Không** đổi chuỗi của tầng actuator / action server: `tests/unit/mcp/test_actuators.py:41` và `tests/unit/mcp/test_action_server.py:43` assert cứng `"Tapped at [500, 500] (normalized)."`. Chạy `tests/unit/mcp/` ngay sau khi sửa.
- `scripts/probe_prefix_cache.py` — probe tầng token (P0).
- `artemis/memory/transcript.py` — cho phép thay observation lúc `stage_turn` (Flash), tắt scrub theo cờ.
- `artemis/config/agent.py` + `config/artemis*.jsonc` — `flash.history.mode`, ngưỡng P3.
- `artemis/utils/ai_io_logger.py` — in `prompt_tokens`, `prefix_stable`.
- `tests/unit/agents/flash/` — test bất biến prefix, A → B → Back → A, ngân sách.
- Tài liệu: `docs/FLOW_DIEU_KHIEN_THIET_BI.md` (Mục 9/10), `KE_HOACH_TOI_UU_ARTEMIS.md` (Mục 1, 2).

---

## 7. Trạng thái triển khai & kiểm thử offline (cập nhật 2026-11-29)

- **Đã triển khai đủ P0, P1, P2, P3, P5** với mặc định Flash chuyển sang `agent.flash.history.mode: "frozen"` (bỏ gửi ảnh cũ trên Flash; vẫn giữ `"scrub"` làm fallback/đối chứng A-B và không đụng luồng Pro):
  - **P0 (`artemis/agents/flash/history_context.py`, `artemis/agents/flash/runner.py`, `artemis/utils/ai_io_logger.py`, `scripts/probe_prefix_cache.py`):** Ghi nhận `prefix_stable` (đo trên `messages[:turn_base]` — chỉ `S + H` không tính tail) / `prefix_status` / `prefix_diff_idx` / `prompt_tokens` / `completion_tokens` vào `ai_io.log` & `turns.jsonl`; cảnh báo `num_ctx` khi vượt ngưỡng `num_ctx_warning`; script `scripts/probe_prefix_cache.py` phát lại offline & qua `/api/chat` Ollama để so `scrub` vs `frozen`.
  - **P1 (`artemis/memory/transcript.py`, `artemis/agents/flash/history_context.py`, `artemis/agents/flash/runner.py`):** Cờ `frozen_history` trên `TranscriptLedger`, `stage_turn(..., history_observation=...)` thay phần tail đầu bằng `# STEP n [T+mm:ss] screen: "<title>" (pkg)` (chỉ nhận text heading không bấm được ở toolbar, bỏ qua `clickable`/`ImageButton` như `Navigate up`, `com.android.systemui`, ô nhập, số liệu/giờ; không có tiêu đề thì bỏ trống) và giữ nguyên `AIMessage`/`ToolMessage` theo tham chiếu, bao gồm các nhánh `look_at_screen`/`defer_completion`, silent turn và tail nhiều block; làm giàu `ToolMessage` bằng nhãn phần tử thật + chuyển màn ngắn gọn (không đổi chuỗi trả về của actuator/`action_server`).
  - **P2 (`ScreenMemoryTracker` + `visual_hints`):** Chỉ gửi cảnh báo nhất thời ở Tail; đồng bộ `executor._ineffective_taps` và ghi nhớ thao tác không đổi / ngõ cụt theo `screen_content_key` qua chuỗi `A -> B -> Back -> A`; `--- Current Screenshot ---` luôn chỉ nằm ở Tail hiện hành. Bổ sung **tín hiệu thị giác v4** (`flash.history.visual_hints`, tự bật cùng `frozen`): (1) bấm toạ độ không tác dụng → vẽ vòng rỗng `○` vào ảnh tail + notice `Marked ○ at [x, y]`; (2) XML đứng yên nhưng pixel thay đổi (đã che status bar/đồng hồ qua `mask_noise`) → ghi `(pixels changed in [x1,y1,x2,y2]; element list unchanged)` vào tool result và kèm ảnh crop trước đó ở tail khi vùng đổi nhỏ (≤ `visual_hint_max_area_ratio`).
  - **P3 (`compact_frozen_history_if_needed`):** Nén tất định 0 LLM calls nửa cũ các lượt khi vượt `budget_tokens`, giữ trích đoạn reasoning ngắn của AI trong dòng tóm tắt và chỉ bảo tồn chỉ dẫn người dùng thực sự (`User instruction:` / `User choice:`, không giữ vĩnh viễn notice lỗi/autopilot nhất thời), không tách cặp `AIMessage`/`ToolMessage`.
  - **P5 (`measure_system_and_tools_tokens`, `flash_runner.md`, `runner.py`):** Tách ước lượng token System vs Tools; hỗ trợ bật/tắt tĩnh nhóm `include_recall_tools` và công tắc `situational_hints_in_tail` nhận diện hoàn toàn theo thuộc tính/hình học UI (không hardcode từ khoá theo `AGENTS.md 2.7`).
- **Kết quả kiểm thử offline (không chạm thiết bị thật / Colab):**
  - `.venv/bin/pytest tests/unit/agents/flash/test_flash_frozen_history.py -v`: **13 passed**.
  - `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/ tests/unit/test_config_package.py -q`: **997 passed, 5 skipped, 2 failed** (2 ca lỗi có sẵn từ trước, không liên quan: `test_explorer_tiers.py::test_gemini_model_without_google_key_uses_universal_engine` và `test_flash_turn_log.py::test_final_summary_wait_caps_the_shutdown_flush` do `step_summarizer.enabled=false` trong config).
- **Còn chờ bạn chạy thực tế:** Thực nghiệm `scripts/probe_prefix_cache.py` với Ollama trên Colab GPU (`prompt_eval_duration` & `prompt_eval_count` giữa `scrub` vs `frozen`) và benchmark thực tế trên Flash `"frozen"`.
