# Việc sửa lỗi từ phiên Grab `06fb4b07` (18/12)

Phiên: `traces/06fb4b07-89a8-4a54-a878-cfcc55a57a8e` (Grab thật, combo MayCha "MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER", Gemini 3.1 flash-lite).
Danh sách bước: `curl http://127.0.0.1:8000/api/sessions/06fb4b07-89a8-4a54-a878-cfcc55a57a8e/steps`.

Quy tắc chung (AGENTS.md): không hardcode chữ hay tên app; mỗi tính năng một module; hàm thuần ngoài class; sau khi sửa chạy
`uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` (phải pass 100%) và thêm mục `[L-NNN]` vào `docs/LOI_DA_GAP.md`.
Đọc `docs/LOI_DA_GAP.md` mục L-172, L-183, L-184, L-186 trước khi sửa form.

Cột "Ai làm": **Gemini** = độc lập, có test rõ; **Claude** = đụng code form chưa commit hoặc cần chạy máy.

| # | Lỗi | Mức | Ai làm |
|---|---|---|---|
| 1 | Tự tick chỉ tick 1/10 món rồi bỏ | Nặng | Claude — ✅ L-188 |
| 2 | Còn món chưa tick thì AI hỏi lại thẻ / báo xong 4 lần, không cuộn | Nặng | Claude — ✅ L-188 |
| 3 | Thẻ "Đi tiếp / Dừng" hỏi 3 lần | Vừa | Claude — ✅ L-188 |
| 4 | Thăm dò form cuộn hộp thoại quyền hệ thống | Vừa | Gemini — ✅ L-193 |
| 5 | Chặn nhầm `input_text` khi mô tả ô bằng tiếng Anh | Vừa | Gemini — ✅ L-194 |
| 6 | Nút tròn tô đặc "+" đọc thành "E", số "1" thành "(one icon)" | Nhẹ | Gemini — ✅ L-195 |

---

## 1. Tự tick dừng sau cú tick đầu tiên
- **Bước 39** (`form_apply/call_9840885453839002506.json`): tick "Viên Matcha Tươi" (Topping ly 2), màn dịch 40 px → `stop_reason: dynamic_layout`, 9 món còn lại `not_found`.
- **Gốc:** `artemis/agents/flash/form_applier.py` (đoạn `if shift_dy != 0.0: stop_reason = "dynamic_layout"`): mọi độ dịch khác 0 đều dừng hẳn. Trên Grab, tick topping làm hàng giá / thanh tiết kiệm đổi cỡ → dịch nhẹ là bình thường.
- **Hướng sửa:** dịch dọc thì đọc lại màn hiện tại, định vị lại các món còn lại theo nhãn + nhóm (dùng lại `extract_probe_screen_rows` và neo nhóm của L-183/L-184), rồi đi tiếp. Chỉ dừng khi định vị lại thất bại 2 lần liên tiếp.
- **Test:** applier giả lập, mỗi cú tick dịch toàn bộ hàng bên dưới 40 px → đủ 10/10 món, đúng nhóm.

## 2. Bàn giao cho AI không có tác dụng
- **Lượt 21–22:** AI gọi lại `ask_user_choice` cùng nhóm (bị lọc). **Lượt 23–27:** `report_task_status` 4 lần, đều bị `pending_form_selections` chặn với "not on screen yet (scroll to them)"; AI không cuộn lần nào.
- **Hướng sửa:** khi còn món chưa tick mà AI hỏi lại thẻ hoặc báo xong, hệ thống tự chạy lại phần tick từ màn hiện tại (thăm dò ngắn lên/xuống) tối đa 2 lần trước khi trả lời AI. Lời nhắn cho AI ghi rõ hướng cuộn cho từng món (lên/xuống, theo vị trí trong bản đồ form).

## 3. Thẻ "Đi tiếp / Dừng ở đây" hỏi 3 lần
- `user_choices.jsonl`: 3 thẻ `confirm_tap` "Màn này chưa có nút của bước cuối…"; người dùng chọn "Đi tiếp" 2 lần rồi dừng.
- **Gốc:** kiểm "báo xong sớm" (`stop_point_guard.py`) chạy cả khi chính các món form còn chưa tick là lý do chưa xong; sau "Đi tiếp" lại hỏi tiếp.
- **Hướng sửa:** khi còn `pending_form_selections` thì không hỏi thẻ này (để chốt form xử lý trước); đã trả lời "Đi tiếp" thì không hỏi lại cho tới khi màn đổi sang màn khác.

## 4. Thăm dò form cuộn hộp thoại quyền
- **Bước 3–6:** hộp thoại "Độ chính xác của vị trí" (gói `com.google.android.gms`). Thẻ `form_options` của hộp thoại kích hoạt thăm dò form: cuộn xuống 2 lần, rồi phần tick cuộn lên và bấm "Bật". Đây là cảnh "kéo lên xuống" người dùng thấy.
- **Gốc:** `form_probe.py` không phân biệt thẻ hỏi về hộp thoại hệ thống (L-176, `permission_guard.py`).
- **Hướng sửa:** thẻ mở từ chốt hộp thoại quyền (`PermissionGuardMixin`) hoặc khi mọi lựa chọn đều đang hiện và màn không cuộn được → bỏ thăm dò, tick trên màn hiện tại.
- **Test:** thẻ quyền với cửa sổ focus của gói hệ thống → `swipe` không được gọi.

## 5. Chặn nhầm khi AI mô tả ô nhập bằng tiếng Anh
- **Bước 11:** `input_text` vào [7] mô tả "search box for food", ô có chữ gợi ý "Bạn có muốn ăn gì không?" → guard `unseen_target_tap` (`words_not_on_screen`) chặn, mất 2 lượt (bước 12 vuốt, bước 13 gõ lại).
- **Hướng sửa:** với `input_text` vào phần tử là ô nhập (`is_text_box` trong `form_extras.py`: `editable` / kind `input`), mô tả là vai trò của ô, không phải chữ trên màn → bỏ kiểm "chữ mô tả phải có trên màn". Giữ nguyên kiểm cho `click`.
- **Test:** `input_text` vào khối `editable` với mô tả tiếng Anh → không chặn; `click` cùng mô tả vào nút thường → vẫn chặn.

## 6. Nút tròn tô đặc của bộ đếm
- Màn cuối thăm dò (`traces/images/92e9ed10…jpg`, 1280×2772): "−" (vòng xanh nhạt) → `(remove icon)`, "1" → `(one icon)`, "+" (tròn xanh đậm, dấu trắng) → `badge 'E'`.
- **Gốc:** `artemis/vision/stepper.glyph_sign` chỉ đọc nét tối trên nền sáng; nút tô đặc có dấu sáng trên nền đậm.
- **Hướng sửa:** trong khung nút, nếu phần lớn điểm ảnh là màu nền đậm → đảo ảnh trước khi đếm nét. Số giữa hai nút là chữ số, không gắn icon.
- **Test:** ảnh tổng hợp nút tròn tô đặc dấu trắng → "−" / "+"; cắt từ ảnh thật trên (lưu fixture nhỏ) → SVG có `data-label="+"`.

---

## Ghi chú khác (không phải lỗi)
- Bước 2 và 9: chặn bấm "Bật" trên hộp thoại quyền là **đúng** (L-176): quyền là quyết định của người dùng, nên hệ thống hỏi bằng thẻ.
- Bước 17–18: vuốt xuống trang menu không nhúc nhích (có thể do lớp phủ). Cần xem thêm, chưa xếp vào danh sách.
