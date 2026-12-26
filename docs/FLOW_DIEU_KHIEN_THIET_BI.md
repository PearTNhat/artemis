# LUỒNG ĐIỀU KHIỂN THIẾT BỊ (FLASH): ĐIỆN THOẠI → AI → ĐIỆN THOẠI

> **Mục đích:** cho người và AI nắm nhanh cả vòng lặp và *lý do* thiết kế. Chi tiết từng ngưỡng, từng nhánh thì đọc code.
>
> **Khi nào sửa file này:** khi luồng đổi thật: thêm/bỏ một tầng, đổi nguồn dữ liệu, đổi thứ tự chốt, đổi đầu vào/đầu ra. Sửa thẳng phần mô tả, không ghi nhật ký.
>
> **Quy ước viết:** không ghi số dòng. Tên hàm phải nằm cùng dòng với file chứa nó. `tests/unit/agents/test_flow_doc_names.py` sẽ đỏ nếu file hoặc hàm nêu ở đây không còn tồn tại.
>
> Đường dẫn tính từ `artemis/`. Danh sách module Flash: `AGENTS.md` mục 5. Lỗi đã gặp: `docs/LOI_DA_GAP.md`.

## 1. Tổng quan

```
 ĐIỆN THOẠI ──ảnh chụp──▶ 1. CHỤP ──▶ 2. ĐỌC ẢNH THÀNH SVG + danh sách phần tử
      ▲                                              │
      │                                              ▼
      │                                  3. ĐÓNG GÓI LỜI NHẮC cho AI
      │                                              │
      │                                              ▼
      │                                  4. AI CHỌN HÀNH ĐỘNG
      │                                              │
      │                     bị chặn: trả lý do ◀── 5. CHỐT CHẶN ──▶ cần hỏi: thẻ cho người dùng
      │                                              │ cho qua
      └────────────lệnh ADB──────────── 6. THỰC THI ◀┘
                                                     │
                          chờ màn đứng yên ──▶ quay lại bước 1
```

Ba điều cần nhớ:
- **Chỉ đọc ảnh.** Không đọc cây XML/Accessibility lúc chạy. AI nhận bản vẽ SVG dạng chữ, không nhận ảnh.
- **Hệ thống giữ quyền chặn.** AI đề xuất, code quyết định có gửi lệnh hay không. Lời nhắc trong prompt không được coi là chốt an toàn.
- **Mỗi lệnh AI gọi có đúng một kết quả trả về**, kể cả khi bị chặn hoặc bị bỏ qua.

## 2. Trước lượt đầu

`FlashRunner()` trong `agents/flash/runner.py` là trung tâm điều phối.

1. `_prepare_user_rules()` trong `agents/flash/runner.py`: AI viết lại yêu cầu thành PHẢI LÀM / KHÔNG ĐƯỢC LÀM / DỪNG KHI, người dùng xác nhận hoặc sửa (có thể tắt thẻ xác nhận).
2. Cấu hình chốt cam kết theo các luật đó (`agents/flash/commitment_gate.py`).
3. `_prepare_conversation()` trong `agents/flash/runner.py`: chụp màn đầu tiên và dựng lịch sử hội thoại.

## 3. Các tầng của một lượt

### 3.1. Chụp màn hình
- **Vào:** điện thoại. **Ra:** ảnh JPEG và kích thước màn.
- `get_screen_data()` trong `drivers/android/adb_driver.py`: chụp nhanh trước, có hai đường dự phòng. Danh sách phần tử từ điện thoại luôn rỗng.
- Mất kết nối thì ném lỗi thiết bị offline và dừng phiên, không thử đường khác.

### 3.2. Đọc ảnh thành SVG
- **Vào:** ảnh. **Ra:** SVG cho AI và danh sách phần tử (số thứ tự, chữ, khung, loại, trạng thái) cho các chốt.
- `observe()` trong `mcp/observation.py` điều phối: chờ, chụp, tìm mép bàn phím, so với màn trước để tìm phần nằm sau popup (`vision/popup_backdrop.py`), dựng SVG, chờ thông báo nổi tự tắt, đánh dấu biểu ngữ che app, đoán còn cuộn được không, lưu ảnh.
- `build_svg_observation()` trong `vision/svg_observation.py` chuyển ảnh thành SVG. Bộ chuyển đổi nằm ở `vision/svg_convert`; `benchmarks/img_to_svg` chỉ còn script đo và dữ liệu.
- Hai model đặt tên icon (Dekho, SigLIP 2) quá nặng để đóng gói, nằm ở thư mục dữ liệu của ứng dụng: `model_dir()` trong `vision/svg_convert/icon_models.py`. Thiếu thì vẫn đọc được màn nhưng icon không chữ mất tên, và `artemis doctor` báo.
- Số `data-i` trong SVG trùng với số thứ tự trong danh sách phần tử. Lệch số là bấm nhầm, nên mọi bước thêm/bớt phần tử phải đánh lại cả hai.
- "Còn cuộn được" chỉ là suy đoán từ nội dung bị cắt ở mép. Không thấy dấu hiệu không có nghĩa là đã hết trang.

### 3.3. Đóng gói lời nhắc
- **Vào:** SVG, luật, thông báo của hệ thống. **Ra:** tin nhắn cho AI.
- `_build_tail()` trong `agents/flash/runner.py` dựng phần của riêng lượt này, theo thứ tự: tình trạng cuộn và chữ đã gõ → SVG → thông báo, nhắc form, lời người dùng vừa nhắn → khối luật người dùng.
- Khối luật được gửi lại ở mọi lượt và không bao giờ bị nén, để AI không quên trong phiên dài.
- Các lượt cũ được đóng băng thành bản ngắn (`agents/flash/history_context.py`, `memory/transcript.py`): phần đầu prompt không đổi giữa các lượt nên tận dụng được bộ nhớ đệm của model.

### 3.4. AI chọn hành động
- **Vào:** lời nhắc và danh sách công cụ. **Ra:** một hoặc nhiều lệnh.
- `_run_reactive_loop()` trong `agents/flash/runner.py` là vòng lặp lượt. Mô tả công cụ chỉ lấy từ `mcp/action_specs.py`.
- Không gọi công cụ nhiều lượt liên tiếp, hoặc trả lời sai định dạng nhiều lần, thì dừng và báo thất bại thay vì lặp mãi.
- AI chỉ mục tiêu bằng số thứ tự (tốt nhất), bằng chữ trên màn (cho màn chưa thấy), hoặc bằng toạ độ 0–1000 (cuối cùng).

### 3.5. Chốt chặn trước khi gửi lệnh
`_process_tool_calls()` trong `agents/flash/runner.py` xử lý từng lệnh, `_execute_and_record_action()` trong `agents/flash/runner.py` chạy các chốt theo thứ tự dưới đây. **Chốt đầu tiên từ chối thì các chốt sau không chạy**, nên thứ tự là một phần của thiết kế:

Trước chuỗi chốt, `_system_ask_args()` trong `agents/flash/system_ask.py` có thể đổi cú bấm thành thẻ hỏi do hệ thống tự mở (hộp thoại quyền, form chưa hỏi). Ngay trước đó, `_look_under_keyboard()` đóng bàn phím khi nút chính của form đang bị bàn phím đẩy lên, để các chốt xét cả phần form bị che.

| Thứ tự | Nhóm chốt | Vì sao đứng ở đây |
|---|---|---|
| 1 | Lệnh có vi phạm điều người dùng cấm không | An toàn đi trước mọi thứ |
| 2 | Biểu ngữ đang che, chữ gõ không có nguồn từ người dùng, hộp thoại quyền | Màn hoặc dữ liệu chưa đáng tin thì chưa xét tiếp |
| 3 | Nhắm sai: mô tả một đằng bấm một nẻo, sai lựa chọn, hàng bị thanh đáy che | Phải đúng mục tiêu rồi mới xét ý nghĩa |
| 4 | Trái lựa chọn của người dùng, chưa hỏi mà tự chọn món | Quyền chọn thuộc người dùng |
| 5 | Form: lựa chọn chưa áp, ô bắt buộc trống, form chưa hỏi, giỏ có sẵn | Chỉ có nghĩa khi đã nhắm đúng nút |
| 6 | Đường đã biết là ngõ cụt | Chỉ là gợi ý, nên đứng cuối |

- Chưa hỏi mà chọn mục trong danh sách: `_unasked_item_tap()` trong `agents/flash/list_choice.py` hỏi AI một câu riêng "danh sách này để làm gì", rồi tự mở thẻ. Gửi lại lệnh không qua được chốt này.
- Hai chốt suy đoán (sai nhóm, form chưa xong) dùng chung `GuardPolicy()` trong `agents/flash/guard_policy.py`: dừng một lần, gửi lại đúng lệnh đó thì cho qua kèm nhắc; riêng nút chính của form còn lựa chọn đã bấm mà chưa thấy tick thì `_settle_unconfirmed_picks()` trong `agents/flash/unconfirmed_picks.py` tự tìm lại hàng đó, vẫn không rõ mới hỏi người dùng. Chốt không tự giữ bộ nhớ chặn riêng.
- Trái lựa chọn rõ ràng của người dùng thì luôn chặn.
- **Chuỗi nhiều lệnh:** sau bước chờ hoặc bước làm đổi màn, lệnh dùng số thứ tự hay toạ độ cũ bị dừng để AI nhìn lại màn mới.

### 3.6. Thực thi
- **Vào:** lệnh đã qua chốt. **Ra:** thao tác trên máy và màn hình mới.
- `_execute_device_action()` trong `mcp/action_executor.py` đổi mục tiêu thành điểm bấm, chặn bấm lặp vô ích và mục đang khoá.
- `_guard_commitment_action()` trong `mcp/commitment_gate.py`: chốt cam kết (đặt hàng, thanh toán, xoá). Một lượt hỏi AI riêng, độc lập với AI đang lái, vì để AI lái tự khai thì nó thường tự cho qua.
- `ensure_target_in_place()` và `ensure_page_unmoved()` trong `mcp/stale_field_guard.py` so ảnh ngay trước khi gửi lệnh: trang có thể đổi trong lúc AI đang nghĩ. Đây là bước cuối cùng trước thiết bị, không chèn việc chậm vào sau nó.
- `tap_checked_sequence()` trong `mcp/checked_sequence.py`: khi có luật cấm, chuỗi bấm được gửi từng cú và so lại màn trước mỗi cú tiếp theo; màn đã khác thì dừng chuỗi.
- `ActionSession()` trong `mcp/action_session.py` xếp hàng để mỗi lúc chỉ có một lệnh tới máy, rồi `mcp/actuators/adb.py` gửi qua ADB.
- Vuốt dọc theo hướng giữ ngón ở cuối nét để trang dừng đúng chỗ và còn dòng của màn trước. Màn ít chữ, hoặc cú thử lại khi trang đứng yên, thì vuốt nhanh có quán tính.

### 3.7. Quan sát lại
- `_wait_screen_settled()` trong `mcp/action_executor.py` chờ màn đứng yên, `wait_out_loading()` trong `mcp/loading_wait.py` chờ thêm nếu trang còn khung tải, rồi quay lại tầng 3.1.
- Màn không đổi thì chỉ báo trung tính là "không thấy thay đổi", không đoán lý do.

## 4. Hỏi người dùng

- Trong lúc thẻ mở, người dùng có thể chạm vào máy. Có câu trả lời thì `_read_after_wait()` trong `agents/flash/after_wait.py` xem lại màn trước khi hệ thống tự thao tác tiếp; trang đã khác thì không bấm gì, để AI nhìn lại.
- `_handle_ask_user_choice()` trong `agents/flash/choice_handler.py` xử lý mọi thẻ hỏi do AI gọi. Các loại chính: chọn món, chọn trong form, bị kẹt. Chốt chặn cũng có thể tự mở thẻ.
- Chờ không giới hạn thời gian và không tính vào số lượt.
- **Quyền hệ thống:** cũng giữa hai lượt AI, `_settle_permission_dialogs()` trong `agents/flash/permission_guard.py` hiện thẻ ngay khi thấy hộp thoại quyền và tự bấm nút người dùng chọn. Câu trả lời chỉ dùng cho đúng hộp thoại đó, nhận ra bằng cách so ảnh phần câu hỏi (`agents/flash/dialog_consent.py`).
- **Quảng cáo:** ngay sau bước quyền, `_settle_panel_on_sight()` trong `agents/flash/offer_panel.py` xét bảng nằm trên trang (thanh kéo, hoặc trang phía sau bị làm tối: `panel_box()` trong `vision/popup_panel.py`), hỏi AI một câu cho mỗi bảng: quảng cáo thì tự đóng, xin người dùng đồng ý thì hiện thẻ như hộp thoại quyền (`agents/flash/app_consent.py`), còn lại để AI làm.
- **Chọn món:** giữa hai lượt AI, `_look_between_turns()` trong `agents/flash/list_choice.py` hiện thẻ ngay khi màn có danh sách món (mỗi món có nút "+") mà người dùng chưa chọn. Tên món là nhóm chữ cùng màu, cùng cỡ, lặp lại và có giá hoặc điểm đi kèm (`text_cards()` trong `agents/flash/list_cards.py`). Hệ thống nhớ các món đã thấy qua các lần cuộn, ghép theo vị trí trên trang đo bằng ảnh rồi mới theo tên (`agents/flash/list_memory.py`), tự cuộn về và mở món người dùng chọn.
- **Form:** hệ thống tự cuộn, `page_move()` trong `agents/flash/scroll_picture.py` đo quãng cuộn trên ảnh (tên hàng chỉ kiểm chéo). `stitch_and_group()` trong `agents/flash/form_stitcher.py` lưu vị trí theo từng đoạn có neo. Không rõ vị trí thì bắt đầu đoạn mới và báo thẻ có thể thiếu lựa chọn. `probe_screen_segments()` trong `agents/flash/form_applier.py` dùng lại độ dịch khi lập quãng cuộn để tick và điền ô, chỉ dùng khoảng cách có ít nhất hai neo.
- Câu trả lời mới nhất thắng câu cũ. Câu trả lời của form chỉ dùng cho đúng form đó.

## 5. Khi nào kết thúc

AI báo xong chưa có nghĩa là xong. `_process_tool_calls()` trong `agents/flash/runner.py` kiểm lần lượt:
1. Người dùng còn lựa chọn đang bỏ ngỏ không.
2. Yêu cầu có đủ bằng chứng không: chữ trên màn hoặc việc hệ thống đã ghi nhận (`agents/flash/user_rules.py`, `agents/flash/completion_evidence.py`).
3. Phía dưới trang còn nội dung chưa xem không.
4. Form còn lựa chọn chưa áp không.
5. Có dừng sớm hơn điểm người dùng muốn không. Nếu có thì hỏi "Đi tiếp / Dừng ở đây".

Báo cáo cuối nằm trong thư mục trace của phiên (`_finalize_task_report()` trong `agents/flash/runner.py`). Bấm quanh quẩn không tiến triển thì `agents/flash/loop_guard.py` dừng phiên.

## 6. Thời gian một lượt đi đâu

Đo ở phiên `a082a63b` (máy thật, Gemini 3.1 flash-lite, 2026-12-22): lượt có bấm hoặc vuốt mất khoảng 12–24 giây.

| Việc | Thời gian |
|---|---|
| Đọc ảnh thành SVG | 3,4–5,1 giây |
| Chờ màn đứng yên | 2,3–4,4 giây |
| AI trả lời | 1–3,6 giây |
| Gửi lệnh bấm/vuốt | dưới 1 giây (gõ chữ khoảng 4 giây) |

Muốn nhanh hơn thì nhìn vào hai dòng đầu trước, không phải tốc độ của AI. Số đo từng lượt nằm ở `turns.jsonl` trong thư mục trace.

## 7. Pro: đã đóng băng

Pro (`graph/graph.py`, `agents/operator/operator.py`, thư mục `agents/validator`) **không phát triển tiếp**. Mọi tính năng và tối ưu mới chỉ làm cho Flash.

- Pro dùng chung tầng chụp và thực thi với Flash, nên sửa các tầng đó phải giữ cho Pro không vỡ test.
- Tầng quan sát của Pro (`graph/perception.py`) vẫn viết theo kiểu ghép cây XML, trong khi driver không còn trả cây XML. Không lấy Pro làm mẫu cho code mới.
