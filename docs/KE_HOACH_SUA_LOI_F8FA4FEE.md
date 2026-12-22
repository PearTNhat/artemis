# KẾ HOẠCH SỬA LỖI TỪ SESSION f8fa4fee (21/12/2026)

Nguồn: trace `traces/f8fa4fee-4e31-43dd-8072-55593c1fe996` (Grab, đặt trà sữa, 30 lượt AI).
Phạm vi: Flash. Giải pháp phải tổng quát theo trạng thái UI, không theo app (AGENTS.md mục 1, 2.7).

**Cách đối chiếu turn 8 khi tạo fixture**

Đã mở từng JPG và kiểm SHA-256. Trong bản replay này, **JPG và SVG trong metadata cùng tên không mô tả cùng màn hình**. Chọn theo nội dung và đối chiếu với SVG trong `ai_io.log`. Không áp dụng quy tắc lùi một bước cho toàn bộ trace.

| Mốc | JPG trong `traces/replay/data/<sid>_chunked/` | SHA-256 JPG (8 ký tự đầu) | SVG khớp nội dung trong `ui_tree` |
|---|---|---|---|
| Trước vuốt, trang quán | `step_08/pre.jpg` (trùng `step_07/post.jpg`) | `2d4f58a2` | `step_07/pre_image_meta.json` |
| Sau vuốt, lưới món | `step_08/post.jpg` | `1c0b7366` | `step_07/post_image_meta.json` |

`e7a237d4` là ảnh kết quả tìm kiếm trước khi mở quán. Không dùng ảnh đó làm đầu vào đo cuộn. Tách việc điều tra sai lệch metadata khỏi bản sửa Flash.

## 0. Dữ kiện và giả thuyết cần kiểm chứng

| # | Triệu chứng | Nguyên nhân gốc | Bằng chứng |
|---|---|---|---|
| A | Turn 19–25: 7 lượt `input_text 'Giao đến sảnh tòa nhà'` bị chặn y hệt, turn 26 AI mới hỏi | `unsourced_text` chặn cứng, không đếm lặp, không đi qua `guard_policy`, không có đường tự hỏi người dùng | `runner.py:1486`, `turns.jsonl` 19–25 |
| B | Lời chặn nêu sai ô ("Thông tin khác" thay vì ô ghi chú) và bảo "Go on with the next step" khi app đang báo lỗi | `typed_source_guard.py:167` lấy cả `_fields_left_empty`, không so với ô đang gõ; `extras.note` bỏ trống không được tính | `choice_handler.py:742–758` |
| C | App đã báo lỗi ô ghi chú sau cú bấm turn 18 nhưng không ai hỏi người dùng | Chọn "Khác" làm ô ghi chú thành bắt buộc (phụ thuộc giữa trường). `tap_form_error_note` thấy lỗi nhưng chỉ trả chuỗi cho AI | ToolMessage turn 18: `Form error on screen: 'Vui lòng cho tài xế biết…' under [20] … (empty)` |
| D | Một neo chữ có thể ghép nhầm hai vai trò | Tiêu đề mục trước vuốt trùng chữ với chip ở thanh ghim sau vuốt. Không có hàng sản phẩm chung đủ rõ để xác nhận độ dịch | Dựng lại từ SVG trong `ai_io.log` cho khoảng 1.650 px với 1 neo. Tâm chữ và tâm hộp cho kết quả hơi khác, không dùng con số này làm chuẩn |
| E | Có nguy cơ trôi do quán tính, **chưa xác nhận** | Vuốt thường không giữ ở cuối. Form probe và form applier đã có đường kéo giữ 150 ms | `swipe_debug` turn 8 ghi 845→371 trong 400 ms, không hold. Chưa có bằng chứng bỏ sót món gây chọn sai |
| F | Guard turn 6 tính cả hàng điều hướng vào ứng viên | Bộ nhận danh sách so sánh chưa tách hàng điều hướng khỏi thẻ nội dung | Guard có 3 ứng viên. Thẻ thật ở turn 7 chỉ có 2 quán, không chứa hàng điều hướng |

Đã xác nhận **đúng, giữ nguyên**: chặn tap ở step 93 (nút dịch lên do bàn phím đổi chiều cao).

## 1. Thứ tự và phạm vi

| Ưu tiên | Mục | L-NNN | Commit |
|---|---|---|---|
| P0.1a ✅ | Hỏi và điền lại đúng ô ghi chú báo lỗi (xong 21/12, 20 test, chưa chạy lại máy thật) | L-235 (ghi chú) | `fix(flash): ask for a missing note after validation fails` |
| P0.1b ✅ | Mở rộng sang ô nhập thường sau khi kiểm tra đích và nguồn (xong 21/12, +6 test) | L-235 (ô thường) | `fix(flash): apply a verified answer to the rejected input` |
| P0.2 ✅ | (xong 21/12, 6 test) `unsourced_text` vào `guard_policy`, thêm kết quả `ask_user`, khoá theo ô | L-236 | `fix(flash): repeated unsourced typing into one field asks the user` |
| P0.3 ✅ | (xong 21/12, 5 test) Lời chặn nêu đúng ô; tính cả `extras.note` bỏ trống | L-237 | `fix(flash): left-empty note names only the field being typed into` |
| P1.1a ✅ | (xong 21/12, 4 test, 886 cặp probe không đổi) Lọc cặp neo sai vai trò dùng chung, giữ ngưỡng từng nơi gọi | L-238 | `fix(flash): assess list overlap using compatible anchors` |
| P1.1b | Thử `hold_ms` khi đọc danh sách và báo khi chưa xác minh được vùng chồng lấp | L-239 | `feat(flash): list swipes drag without fling and report uncertain overlap` |
| P1.2 ✅ | Loại hàng điều hướng khỏi ứng viên `pick_item` (xong 22/12; gốc là nhãn QC đọc thành icon, sửa `_beside`) | L-240 | `fix(flash): navigation rows are not comparable items` |
| P2 | List Memory / "Xem thêm", neo bằng ảnh, tự mở `pick_item`, tự định vị lại nút bị dịch | — | Kế hoạch riêng, sau khi P1 ổn định |

Mỗi mục: một commit riêng trên nhánh `flash/f8fa4fee-fixes`, chạy
`uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` sau từng commit.
Làm P0.1a trước, sau đó P0.1b rồi kiểm tra riêng P0.2 khi app không báo lỗi. R1 theo dõi độc lập ở mục 5.

## 2. Chi tiết từng mục

### P0.1a — Hỏi lại ghi chú báo lỗi (L-235)

Ưu tiên ca turn 18 có ô lỗi khớp duy nhất với `extras.note` của thẻ gốc. Các quy tắc nhận diện và chống lặp dưới đây dùng chung với P0.1b. Chưa khớp được ô ghi chú thì giữ thông báo cho AI.

**Ý tưởng:** không đoán trước quan hệ "chọn Khác ⇒ ô ghi chú bắt buộc". App tự đưa ra bằng chứng sau cú bấm; hệ thống dùng bằng chứng đó.

1. Tách hàm thuần `tap_form_errors` trong `form_errors.py`. Mỗi kết quả ghi câu lỗi, ô sở hữu nếu xác định được, trạng thái trống (có thể chưa rõ), bằng chứng và cờ `is_new`. So trước/sau theo **ô + nội dung lỗi** để hai ô có cùng câu lỗi không che nhau. Dùng `flatten_hierarchy` cho cả hai ảnh chụp trạng thái.
2. `tap_form_error_note` vẫn định dạng thông báo cho AI, kể cả lỗi cũ khi màn không đổi và câu mới dưới trường chưa chắc là lỗi. Hai trường hợp này **không tự mở thẻ**. Chỉ hỏi khi cú bấm thành công, có quan sát mới qua `session.observe()`, vẫn cùng form, lỗi xác thực mới gắn rõ với một ô nhập đang hiện, bật và trống, và `user_choice_enabled`. Thiếu dữ liệu trước cú bấm, màn đổi, ô mơ hồ hoặc burst chưa observe thì giữ thông báo và chờ quan sát hợp lệ.
3. Dùng `flash/form_error_ask.py` cho logic hỏi. Runner chỉ điều phối tại nơi đã có snapshot trước/sau và `fresh_after` (gần `enrich_tool_outcome`, `runner.py:1803–1825`). Chia sẻ kết quả nhận diện với formatter, giữ `history_context.py` thuần định dạng. Không đọc ngược ToolMessage hay mở thẻ khi dựng lại lịch sử. Mỗi tool call có đúng một ToolMessage, kể cả khi người dùng hủy, đổi lựa chọn hoặc tự thao tác. Sau khi bàn giao, dừng các thao tác còn lại dùng mục tiêu cũ và trả kết quả tương ứng cho từng call.
4. Phân biệt dữ liệu đã trả lời và dữ liệu đã điền. `_user_given_texts` là danh sách chữ chung, không cho biết ô nào. Gắn câu trả lời với ô từ thẻ gốc, gồm cả `extras.note`. Chỉ lưu liên kết tối thiểu trong phạm vi form, không dựng máy trạng thái mới.

| Tình huống | Xử lý |
|---|---|
| Chưa đưa giá trị, ô trống báo lỗi mới | Mở một thẻ cho đúng ô, hiện nguyên câu lỗi của app |
| Đã đưa giá trị, ô vẫn trống và chưa xác nhận điền | Định vị lại và áp dụng đúng giá trị nếu an toàn, kiểm tra sau nhập. Không ghi đè nội dung khác |
| Đã xác nhận điền, app từ chối giá trị | Hiện lỗi và cho sửa, kể cả khi ô còn chữ. Không tự gửi lại giá trị bị từ chối |
| Người dùng muốn đổi lựa chọn | Chỉ đề nghị đổi nhóm liên quan khi xác định được nhóm. Cho phép đổi mà không buộc nhập ô cũ, rồi quan sát lại trước khi tiếp tục |

**Hợp đồng thẻ sửa ghi chú không có lựa chọn**

1. Giữ liên kết tới ghi chú của thẻ gốc trong ngữ cảnh xử lý. Đưa lên thẻ sửa `kind="form_options"`, `options=[]`, `question` có nội dung, `reason` là câu lỗi và đúng một `text_fields` mang nhãn ô. `validate_ask_user_choice_args()` (`user_choice.py:338–361,406–407`) cho phép danh sách rỗng khi có trường hợp lệ và chuyển trường thành `extras.fields`. Chỉ gửi `extras.note` sẽ bị từ chối. Không thêm lại `extras.note` trên thẻ sửa vì `verify_text_fields()` sẽ loại trường trùng. Không chạy lại probe.
2. Giao diện Showcase (`user-choice-card.component.ts:724–743,942–960,1003–1024`) chọn nhánh `fields` khi không chọn mục nào. Ví dụ dữ liệu gửi về với ID do thẻ cấp:

   ```json
   {"choice_id":"c","type":"options","option_ids":[],"field_values":[{"id":"f1","text":"abc"}]}
   ```

3. Dùng `validate_choice_selection()` và `clean_extras_answer()`. Sau chuẩn hóa đọc `answer.fields`, đối chiếu đúng ID của ô đã hỏi và một giá trị có nội dung. Không lấy chữ từ `answer.note`, nhãn lựa chọn hoặc lời gợi ý. `required=True` chưa bảo đảm có chữ. Đã kiểm trực tiếp validator với `option_ids=[]`: thiếu giá trị bị từ chối, còn mảng chứa chuỗi toàn khoảng trắng có thể trả thành công nhưng thiếu `fields`. Khi đó không gõ và không ghi đè bộ nhớ. Xử lý `custom`, `manual`, `auto` và hủy riêng, không coi là dữ liệu nhập.
4. Tách đường **áp dụng** cho thẻ sửa do hệ thống tạo, dùng chung cơ chế chờ và xác thực câu trả lời. `choice_handler.py:610–635,742–752` giới hạn áp dụng và ghi ô trống ở `option` / `options`. Dù `type="options"` qua được cổng này, không có lựa chọn thì `tracked` rỗng. Nhánh thường còn gán lại `_pending_form_selections` trước khi xét `tracked`. Rẽ nhánh trước các phép gán đó, không gọi `_remember_form_answer` hay `_apply_form_selections` cho thẻ sửa. Giữ nguyên lựa chọn, nhóm và trạng thái chờ khác. Chỉ cập nhật nguồn chữ và lời nhắc bỏ trống của ô vừa xử lý.
5. Quan sát lại sau câu trả lời. `_type_note()` (`form_extras.py:524`) tự gọi `find_note_box()`. Ràng buộc chính lần tìm đích bên trong hàm với ô lỗi đã xác minh, tránh kiểm một ô rồi gõ vào ô khác. Chỉ nhập nếu vẫn cùng form, ô khớp duy nhất và còn trống. Nếu giá trị đã hiện thì kiểm chứng thay vì nhập lại. Khi cần thay giá trị đã bị từ chối, chỉ thay sau khi người dùng chủ động sửa và giá trị cũ vẫn khớp. Kiểm tra kết quả sau nhập, không tự bấm lại nút xác nhận.

**Chống hỏi lặp dùng chung P0.1 và P0.2.** Một thẻ đang mở cho mỗi lần xử lý. Khóa theo ngữ cảnh form ổn định, định danh ô, lỗi và phiên bản giá trị do người dùng cung cấp. Bàn phím, index mới hoặc AI đổi câu không tạo lượt hỏi mới. Không hỏi lại sau khi bỏ qua cùng vấn đề. Lỗi khác hoặc giá trị đã sửa bị từ chối cho phép hỏi lại. Không để P0.2 hỏi lại ngay sau P0.1.

**Hồi quy** trong `tests/unit/agents/test_flash_form_error_ask.py` bằng dữ liệu gọn từ turn 18.

- `test_new_error_under_an_empty_field_opens_a_card_for_that_field` kiểm cả ô [20], câu lỗi và thẻ duy nhất.
- `test_error_present_before_the_tap_opens_nothing` kể cả khi màn không đổi. Thêm ca hai ô cùng câu lỗi, lỗi suy đoán, thiếu snapshot và burst chưa observe.
- `test_note_repair_survives_validation_and_applies_once` đi qua chuẩn hóa, nhận câu trả lời, nhập và kiểm chứng. Kiểm tra `_type_note` chạy đúng một lần dù không có lựa chọn, không gọi áp dụng nhóm và không đổi `_pending_form_selections`.
- Thử thẻ chỉ có `extras.note`, thẻ một `text_fields`, sai ID, thiếu giá trị, toàn khoảng trắng, nhiều ô ghi chú, ô đã đổi và nhập thất bại. Kiểm tra nút gửi của giao diện khi chưa nhập và đường `custom` / `manual` không gõ chữ.
- `test_rejected_value_can_be_corrected_without_replaying_it` và ca đổi nhóm mà không cần nhập.
- `test_same_issue_does_not_reopen_across_guards` gồm hủy, bỏ qua, đổi lỗi và đổi giá trị.
- `test_card_answer_lands_in_the_same_tool_message` kiểm cả call còn lại bị chặn trong burst.

### P0.1b — Áp dụng câu trả lời cho ô nhập thường (L-235)

Dùng lại nhận diện lỗi, thẻ một trường và chống lặp của P0.1a. `fields_instruction()` chỉ tạo lời nhắc, còn `_apply_form_extras()` hỗ trợ ghi chú và số lượng. Triển khai đường nhập qua executor cho ô thường, xác minh lại nguồn, định danh ô và trạng thái sau khi người dùng trả lời. Không dùng index cũ hoặc gọi `_type_note()` cho ô thường. Nếu không xác định được đích duy nhất thì không gõ. Kiểm tra sau nhập và trả kết quả trong ToolMessage gốc.

**Hồi quy riêng** gồm ô thường có ghi chú bên cạnh, thay đổi index, nhãn trùng, người dùng đã tự điền, nhập thất bại và sửa giá trị bị từ chối.

### P0.2 — `unsourced_text` vào `guard_policy` với kết quả `ask_user` (L-236)

1. `guard_policy.py`: thêm kết quả `ask_user`. **Bất biến: `unsourced_text` không bao giờ trả `warn`** (không được để chữ tự bịa đi qua). Không thêm vào `_ADVICE`.
   - Lần đầu trên một ô → `protect` (giữ lời chặn hiện tại).
   - Cùng ô bị chặn lần 2 (dù chữ khác) → `ask_user`.
2. Khóa riêng cho lỗi nhập theo ngữ cảnh form và nhãn ô chuẩn hóa, thêm nhóm nếu nhãn trùng. Resolve từ đích hoặc focus hiện tại. Index và tâm chỉ hỗ trợ định vị trong cùng lần quan sát. Không thay đổi chữ ký tap chung. Không gộp mọi ô không nhãn thành một.
3. Kiểm tra nguồn trực tiếp từ người dùng trước mỗi lần. Nếu không có nguồn, hỏi policy về lần chặn trước **trước khi** gọi judge. Chỉ tính lần chặn thật sau khi kết luận thiếu nguồn. Tránh lưu thêm bộ đếm trong guard. Sau khi có câu trả lời hợp lệ, bỏ trạng thái chặn của ô đó và cho phép đúng giá trị mới.
4. `ask_user` dùng chung đường mở thẻ và chống lặp của P0.1. Nếu tắt hỏi, không xác định được ô, người dùng từ chối hoặc thẻ lỗi, vẫn chặn nội dung thiếu nguồn, trả lý do và tránh phát lại cùng yêu cầu nhập. Không hạ xuống `warn`.

**Test:** `test_unsourced_text_never_resolves_to_warn`, `test_second_unsourced_typing_into_the_same_field_asks_the_user_even_with_new_text`, `test_unsourced_typing_into_another_field_starts_fresh`; kiểm số lần gọi judge, đổi index khi bật bàn phím, hai ô cùng tên khác nhóm, giá trị hợp lệ sau chặn và khi tắt hỏi trong `test_flash_guard_policy.py`.

### P0.3 — Lời chặn nêu đúng ô (L-237)

1. `choice_handler.py:742–758` ghi nhận cả thẻ chỉ có `extras.note` khi người dùng thực sự gửi câu trả lời trống. Không suy ra ý định từ hủy, tự thao tác hay câu trả lời tùy chỉnh. Dùng `note.title` khi có, không giả định note luôn có index. Giữ tương thích với `left_empty_note()` và các nơi đang nhận danh sách nhãn.
2. Chỉ nhắc ô bỏ trống khi khớp định danh P0.2. Không khớp thì dùng lời chung. Không khẳng định người dùng cố ý bỏ trống hoặc công tắc đã áp dụng khi chưa có bằng chứng.
3. Khi ô báo lỗi, bỏ hướng dẫn đi tiếp. Khi người dùng bổ sung giá trị, gỡ lời nhắc bỏ trống cũ tương ứng, kể cả chỉ dẫn đã ghim trong lịch sử.

**Test:** `test_left_empty_reason_only_for_the_field_being_typed`, `test_note_left_empty_counts_as_left_empty`, `test_no_go_on_advice_while_the_field_shows_an_error`.

### P1.1a — Neo cuộn đáng tin (L-238)

1. Lọc **cặp** neo sai vai trò ở bước so hai màn trong `scroll_shift()`, dùng chung cho form và danh sách. Giữ giao diện `_anchor_texts(els) -> dict[str, float]` cho nơi chỉ cần vị trí trên một màn. Dùng hàm thuần so vai trò và hình học hai phần tử duy nhất có cùng nhãn. Loại tiêu đề chuyển thành chip ghim khi có đủ bằng chứng. Chỉ đổi loại OCR, thiếu thuộc tính hoặc đi vào dải trên chưa đủ để loại.
2. Giữ nguyên điều kiện phục hồi `n_anchor == 0 and gaps < 3` (`form_probe.py:696`). Một neo giả có thể làm bỏ qua phục hồi. Một neo thật vẫn được giữ. Giữ điều kiện riêng của `pinned_keys`, `pair_scroll_shift` và executor. Riêng cảnh báo danh sách ưu tiên hai neo nội dung độc lập dịch cùng hướng và gần cùng khoảng.
3. Rà cả hai nơi gọi trực tiếp `_anchor_texts` trong `artemis/mcp/action_executor.py`:

   | Hàm | Cách dùng và điều kiện cần giữ |
   |---|---|
   | `still_zones_after_scroll` (dòng 129–134) | Cần ít nhất 3 neo chuyển động đồng thuận từ `scroll_shift`. Sau đó `_anchor_texts(post)` chỉ kiểm tra chữ duy nhất ở màn sau để tìm vùng đứng yên. Không áp bộ lọc chuyển động lên chữ đứng yên |
   | `_content_held_still` (dòng 163–166) | Gọi riêng cho pre và post, cần ít nhất 5 nhãn chung và tất cả đứng yên trong sai số. Không tự hưởng bộ lọc trong `scroll_shift`. Kiểm tra ca nhãn đổi vai trò tránh kết luận nhầm màn đứng yên khi bỏ neo |

4. Rà thêm `same_scroll_position()`, `form_applier.py:255` và `form_stitcher.pair_scroll_shift()` (tự dựng bản đồ nhãn). Không thay ngưỡng hay thay thế thuật toán ghép form nếu chưa có ca hồi quy. So sánh chuỗi `probe.json` trước/sau về số lần đủ điều kiện phục hồi, nhóm và lựa chọn thu được. Đo số lần vuốt phục hồi và observe thực tế trên thiết bị vì replay tĩnh không có màn hình của nhánh chưa chạy.

**Hồi quy.** Dùng hai JPG ở bảng đầu tài liệu sau khi rà soát riêng tư, đặt tại `tests/fixtures/svg_regression/list_scroll_pinned_tab_f8fa4fee_{pre,post}.jpg`. Chạy xuyên bộ đọc ảnh đến đánh giá neo. Có thể thêm JSON gọn ở `tests/fixtures/svg_choice/`. Không dùng metadata lệch màn.

- `test_heading_matched_to_a_newly_pinned_tab_chip_is_not_a_scroll_shift` kiểm kết luận thiếu bằng chứng, không ép giá trị px.
- Thêm ca hàng thật đi vào dải trên, hai neo độc lập, một neo trên form thưa không kích hoạt thêm vuốt phục hồi.
- Kiểm thử riêng hai hàm executor với 2/3 neo chuyển động và 4/5 nhãn chung, có cả ca nhãn đổi vai trò và nội dung thực sự đứng yên.

### P1.1b — Vuốt đọc danh sách có giữ cuối và báo độ tin cậy (L-239)

1. Thử `hold_ms=150` cho vuốt dọc theo hướng để đọc/chọn khi có bằng chứng danh sách hoặc lưới lặp. `svg_scrollable()` chỉ phát hiện nội dung bị cắt và trả `True` hoặc `None`. Không dùng riêng tín hiệu này để phân loại danh sách. Kiểm tra cả màn trước turn 8 có header lớn và các card mới lộ một phần. Không suy mục đích từ chuỗi mô tả của AI. Giữ nguyên thao tác theo tọa độ, vuốt ngang, slider, canvas, lệnh cuộn nhanh rõ ràng và override riêng của form.
2. Dùng đường truyền `hold_ms` hiện có đến `adb_driver._drag_without_fling`. Phân biệt yêu cầu giữ với thực thi thành công. Khi driver quay về `input swipe`, ghi nhận fallback nếu có tín hiệu, nếu không thì ghi chưa xác minh. Không gửi thêm lần vuốt để đo.
3. Tận dụng hai quan sát sẵn có. Chỉ báo khi màn đã di chuyển, vẫn cùng danh sách và không xác nhận được vùng chồng lấp. Ví dụ “Could not verify overlap with the previous screen. Some items may have been skipped.” Không khẳng định mất món, không yêu cầu vuốt ngược mặc định. Tránh báo trùng với `_form_swipe_overshoot_note()`. Không thêm observe, neo ảnh hay tự phục hồi.
4. **A/B trước khi bật mặc định.** Cùng thiết bị, cùng trạng thái ban đầu, hướng, quãng kéo và thời lượng. Đổi riêng hold 0/150 ms. So hàng cuối trước vuốt với hàng đầu sau vuốt bằng ảnh xem thủ công, độ dịch khi neo đáng tin, số lượt AI, số lần observe, thời gian thao tác và tổng thời gian đọc cùng lượng nội dung. Kiểm tra cả header thu gọn, danh sách thưa và trang dài. Không coi sai lệch 25% là lỗi mặc định. Chỉ mở rộng khi giảm bỏ đoạn mà không làm chậm hoặc gây hồi quy trên ca đối chứng.

**Test:** `test_list_swipe_uses_hold`, `test_canvas_swipe_keeps_fling`, `test_swipe_result_reports_uncertain_overlap`. Thêm ca fallback, màn đứng yên, thiếu quan sát và không ghi đè override của form.

### P1.2 — Hàng điều hướng không phải ứng viên (L-240)

1. Lọc ở nơi tạo danh sách ứng viên trước khi ghép mục tiêu và tính khóa danh sách. Dựa vào cấu trúc thẻ lặp, vị trí giữa nhóm, hình học và vai trò điều hướng. Thiếu giá, ảnh hoặc chiếm toàn chiều rộng riêng lẻ chưa đủ để loại. Giữ danh sách chỉ có chữ và hàng hợp lệ khác kích thước khi chưa chắc.
2. Nếu còn dưới hai ứng viên, chỉ bỏ chốt so sánh này. Không bỏ qua các guard khác. Không tự mở thẻ khi gửi lại tap.

**Test:** `test_full_width_row_between_store_groups_is_not_a_candidate` giữ hai ứng viên thật của turn 6. Thêm ca danh sách toàn chữ, giá bị thiếu, hàng điều hướng được bấm trực tiếp và còn một ứng viên. Với thay đổi nhận diện bố cục, lưu ảnh thật đã rà soát riêng tư và chạy xuyên bộ nhận diện theo AGENTS.md, dùng JSON bổ sung cho logic lọc.

## 3. Kiểm chứng sau khi làm xong

1. Trước khi sửa luồng thiết bị, đọc `docs/LOI_DA_GAP.md`. Trước khi viết test tương tác, kiểm tra `adb devices -l` và khám phá bằng ARTEMIS theo AGENTS.md. Xác nhận thiết bị với người dùng nếu có nhiều máy. Các mã L-235…L-240 là dự kiến, kiểm tra lại trước khi ghi.
2. Sau mỗi mục chạy đủ bộ unit ở mục 1. Replay offline chỉ xác nhận dữ liệu lỗi turn 18 và mức tin cậy của neo turn 8. Dùng test tích hợp với thẻ giả lập để xác nhận mở thẻ, trả lời và ToolMessage. Mô phỏng riêng P0.2 khi app không báo lỗi. Không coi trace cũ là bằng chứng cho hành vi mới của thiết bị.
3. Chạy lại trên thiết bị, dừng trước thao tác đặt đơn. Tiêu chí chính là hỏi đúng ô một lần ngay sau lỗi mới, không có chuỗi nhập thiếu nguồn, không gõ sai ô và không tự xác nhận. Ghi riêng số lượt AI, judge, thời gian chờ người dùng và số lần quan sát. Bảy lượt bị chặn trong 30 lượt là mốc so sánh, mức tiết kiệm thực tế phải đo lại. Kiểm tra P1 bằng A/B riêng.
4. Cập nhật:
   - `docs/LOI_DA_GAP.md`: L-235 … L-240;
   - `KE_HOACH_TOI_UU_ARTEMIS.md`: mục 2 trạng thái, mục 1 số liệu chạy lại;
   - `docs/FLOW_DIEU_KHIEN_THIET_BI.md`: mục 9 (module mới `form_error_ask.py`), mục 10 nhật ký;
   - `AGENTS.md`: bảng module Flash.

## 4. Không làm trong đợt này (P2)

- List Memory đầy đủ + "Xem thêm": cần neo cuộn ổn định (P1.1) trước.
- Neo bằng hình ảnh (thumbnail, biên thẻ): dễ ghép nhầm hai thẻ cùng bố cục.
- Tự mở `pick_item` khi phát hiện danh sách: L-227 đã bỏ việc này vì hỏi thừa; chỉ cân nhắc sau khi P1.2 có số liệu về hỏi thừa.
- Tự định vị lại nút bị dịch (step 93): lợi ích nhỏ; nút cam kết vẫn phải qua đủ chốt an toàn.

## 5. R1 — Theo dõi riêng sai lệch metadata replay (✅ xong 22/12, L-241)

Nguyên nhân: `record_step` gắn cây sau thao tác cho ảnh trước, ảnh sau không có cây. Sửa bằng `post_ui_tree`. Trace cũ không sửa lại được: khi lấy fixture từ trace cũ, đọc lại ảnh bằng bộ đọc SVG thay vì dùng metadata.

Đã xác nhận ở cặp ảnh turn 8 của session này theo bảng đầu tài liệu. Chưa xác định nguyên nhân hoặc phạm vi trên các session khác. R1 không chặn P0.1a.

- So sánh nhiều session, gồm bước do AI và bước nội bộ. Lần theo lúc lưu observation, gắn ảnh với UI tree và xuất replay. Kiểm tra ID observation nếu có, thời điểm, tên ảnh, SHA-256 và nội dung màn hình. Không dịch chỉ số cố định.
- Thêm ca hồi quy với các màn liên tiếp phân biệt rõ, xác nhận mỗi JPG và SVG trước/sau cùng xuất phát từ một observation. Kiểm tra cả trường hợp thiếu quan sát mới.
- Khi đã xác nhận nguyên nhân và sửa, ghi mục riêng trong `docs/LOI_DA_GAP.md` và cập nhật tài liệu liên quan.

## 6. Sửa sau review (✅ 22/12, L-242)

Chữ đã cho chỉ dùng trên đúng form; chữ bị app từ chối hỏi lại; không gõ khi quan sát lại thất bại; ô để trống bị gõ lặp thì hỏi 1 lần; lời chặn không nêu ô khác. Còn lại: P1.1b (cần máy) và chạy lại task trên máy thật.

## 7. Sửa sau review lần 2 (✅ 22/12, L-243)

Câu trả lời của thẻ hết hiệu lực khi rời form; `same_form` cần tiêu đề hoặc hai tên; không gõ đè chữ người dùng vừa sửa; thẻ có "Giữ nguyên, không điền"; lần nhập sai thứ hai được hỏi lại; ghi chú nhiều dòng so được. Còn lại: P1.1b (cần máy) và chạy lại task trên máy thật.

## 8. Sửa sau review lần 3 (✅ 22/12, L-244)

| Mục | Việc |
|---|---|
| a | So lần đọc ô trước và sau khi hỏi, so chặt, trước khi ghi đè |
| b | Kiểm vẫn đúng trang trước khi gõ câu trả lời |
| c | Chữ đã thấy trong ô mà ô trống lại và bị báo lỗi thì hỏi, không tự điền |
| d | Chữ đã dùng hết hiệu lực khi rời form, chữ chưa dùng chỉ cho ô cùng tên; dọn ô để trống và dòng ghim |

Còn lại: P1.1b (cần máy) và chạy lại task trên máy thật.
