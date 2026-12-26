# LỖI ĐÃ GẶP — đọc trước khi sửa phần điều khiển thiết bị / app workflow

Mục đích: không lặp lại lỗi cũ. Mỗi lỗi ghi theo mẫu cố định và **gắn một test hồi quy**
(tài liệu chỉ nhắc, test mới chặn được lỗi quay lại). Lỗi nào chưa có test ghi rõ "CHƯA CÓ TEST".

Thêm lỗi mới: thêm một mục `[L-NNN]` ở cuối mục 2 (số tăng dần, không đánh lại số cũ), cập nhật
mục 1 nếu nó cho thấy một bài học chung mới.

**Ghi khi lỗi đạt ít nhất một điều:**
1. Gây hại thật hoặc suýt gây hại: bấm sai không bị phát hiện, làm hỏng dữ liệu, làm lại việc đã
   xong, suýt bấm nút cam kết (đặt hàng / thanh toán) — **luôn ghi**.
2. Nguyên nhân gốc không hiển nhiên (người khác dễ mắc lại).
3. Đã sửa sai một lần rồi mới đúng — ghi cả lần sửa sai.
4. Lặp ở nhiều chỗ / dạy được một bài học chung (cập nhật mục 1).
5. Làm phiên treo, chạy mãi, chạy ngầm, tốn tài nguyên.
6. Công cụ đo / test báo sai (số đẹp nhưng không chứng minh gì).

**Không cần ghi:** lỗi đánh máy / cú pháp / import sửa ngay; lỗi của code đang viết dở chưa chạy thật;
model làm kém mà không lộ lỗ hổng của hệ thống; lỗi đã có mục (thêm triệu chứng / trace vào mục cũ).

**Chưa rõ nguyên nhân vẫn ghi**, đánh dấu `ĐANG MỞ`, tối thiểu: triệu chứng (thấy gì, app nào),
trace / link workspace (`http://localhost:8000/workspace/<id>`), ảnh nếu có. Nguyên nhân gốc, cách sửa
và test điền sau.

---

## 1. Bài học chung (đọc phần này trước)

1. **Không tin vị trí cố định.** Toạ độ vuốt mặc định, toạ độ đã ghi, ô lưới, thứ tự trong file đều
   đổi theo màn hình / bàn phím / nút nổi / lần gộp. Định danh phần tử bằng thuộc tính
   (resource-id → hint → chữ → loại + ô lưới) và lấy toạ độ từ **cây UI hiện tại**.
   (L-005, L-007, L-012, L-013, L-017, L-020)
2. **Kiểm màn sau khi bấm không bắt được LỰA CHỌN sai.** Chọn nhầm mục trong danh sách vẫn về đúng
   bố cục màn đích. Mọi lựa chọn giữa ≥ 2 mục cùng loại phải giao AI/người dùng; so khớp chữ phải bỏ dấu.
   (L-008, L-021)
3. **Cửa sổ khác (bàn phím, hộp thoại, thanh hệ thống) đổi độc lập với app.** Không đưa chúng vào
   nhận diện màn; không bấm/vuốt vào vùng chúng phủ; thứ tự trong dump không phải thứ tự vẽ giữa các
   cửa sổ. (L-004, L-006, L-012)
4. **Không tin model sẽ nghe lời nhắc.** Model yếu bỏ qua notice và prompt; vòng lặp, JSON hỏng,
   làm lại việc đã xong phải chặn bằng code. (L-009, L-010, L-011)
5. **Đi tiến, không làm lại.** Trong một lần chạy, không phát lại bước đã chạy; quay về màn đầu sau
   khi xong không được khởi động lại luồng (với app đặt hàng = đặt hai lần). (L-009)
6. **Công cụ đo phải mô phỏng được trường hợp xấu.** Thiết bị giả giữ nguyên màn khi bấm sai thì
   chỉ số "bấm sai không phát hiện = 0" đúng theo cách dựng, không chứng minh gì. (L-022)
7. **Chụp màn khi UI đã đứng yên.** Chụp giữa hiệu ứng chuyển cảnh cho AI và recorder một màn
   lẫn lộn. (L-014)
8. **Môi trường test phải sạch và cô lập.** Tắt app giữa các bài, giới hạn thời gian, dừng daemon;
   người code và người phản biện không sửa chung một thư mục làm việc. (L-015, L-016, L-018, L-019)
   Workflow: mỗi đợt test dùng thư mục riêng (`ARTEMIS_WORKFLOW_DIR`) và xoá nó trước khi chạy; sau khi sửa
   recorder / vân tay / nhận diện ô, xoá mọi workflow ghi bằng code cũ — workflow cũ có thể mang lỗi đã sửa
   (L-029) và bộ đếm `seen` cộng dồn làm bước "chờ ≥ 2 lần chạy" (L-026) bật nhờ lần chạy cũ.
9. **Kiểm sau bước chỉ chứng minh "làm giống lúc ghi", không chứng minh lúc ghi đúng.** AI có thể báo
   `completed` sai; một model tự ghi phải kiểm tính nhất quán của chính lần ghi (giá trị gõ còn trong ô khi
   gửi form, không ghi đè lẫn nhau). (L-029)

---

## 2. Danh sách lỗi

### [L-001] Workflow M0: đoán luật từ trace cũ, precision 0.60 < 0.98
- Triệu chứng: cổng M0 trượt; "chỉ tự bấm màn mà AI luôn bấm cùng nút" chỉ phủ 1–2% bước.
- Nguyên nhân gốc: trace cũ ít phiên lặp cùng màn; hành vi AI nhiễu (lúc cuộn, lúc chờ, lúc bấm);
  đo bằng "trùng việc AI đã làm" phạt cả các cách làm khác nhưng vẫn đúng.
- Cách sửa: ghi chủ động sau một lần chạy thành công + kiểm màn đích sau mỗi bước (KE_HOACH_APP_WORKFLOW v5).
- Test: — (quyết định thiết kế).

### [L-002] Nút nổi trên danh sách bị coi là mục danh sách
- Triệu chứng: nút "+" (`id/fab`) của Đồng hồ thành bước "cần chọn", chặn autopilot.
- Nguyên nhân gốc: node nằm trong khung scrollable bị đánh dấu `in_scrollable` theo hình học.
- Cách sửa: mục danh sách = trong vùng cuộn **và** lặp theo mẫu (cùng id, hoặc cùng loại + độ rộng).
- Test: `test_floating_button_over_a_list_is_not_a_list_item`.

### [L-003] Màn thưa (4 node) bị loại khỏi so khớp
- Triệu chứng: màn tìm kiếm của Đồng hồ không bao giờ được ghi/khớp.
- Nguyên nhân gốc: điều kiện ≥ 5 node của app (để loại WebView/game).
- Cách sửa: chấp nhận ≥ 3 node nếu có ≥ 2 resource-id (`matcher.is_matchable`).
- Test: CHƯA CÓ TEST riêng (được phủ gián tiếp qua các test replay màn tìm kiếm).

### [L-004] Vân tay màn bị bàn phím ảo chi phối
- Triệu chứng: màn sau nút "+" khớp 0.79 < 0.8; neo kiểm màn là phím bàn phím.
- Nguyên nhân gốc: ~40 phím Gboard vào vân tay của màn chỉ có 4 node app.
- Cách sửa: vân tay và neo chỉ dùng node của app foreground (`app_fingerprint`, `anchors_for`).
- Test: `test_keyboard_does_not_change_the_app_fingerprint`.

### [L-005] Vân tay lệch vì ô lưới / kích thước / số dòng
- Triệu chứng: cùng màn tìm kiếm khớp 0.54; màn kết quả 2 dòng vs 5 dòng khớp 0.56.
- Nguyên nhân gốc: bàn phím đổi cỡ cửa sổ → tâm node sang ô lưới khác; danh sách ngắn không
  scrollable nên các dòng không được gộp.
- Cách sửa: vân tay bố cục — node có id không kèm vị trí, có/không thay vì số lượng, dòng không id
  lặp theo cột gộp thành 1 token.
- Test: `test_layout_fingerprint_ignores_how_many_results_a_list_shows`.

### [L-006] Phím bàn phím luôn bị coi là "bị che"
- Triệu chứng: autopilot không bấm được phím "Search" của bàn phím.
- Nguyên nhân gốc: dump liệt kê bàn phím trước khung app; khung app toàn màn bị coi là phủ lên phím.
- Cách sửa: chỉ xét che khuất trong cùng package; bỏ khung layout lớn không chữ, không bấm được.
- Test: `test_keyboard_key_is_not_occluded_by_the_app_window_listed_after_it`, `test_app_target_under_the_keyboard_is_occluded`.

### [L-007] Autopilot đã bấm nhưng không báo AI
- Triệu chứng: AI hành động trên ảnh chụp cũ (`target 11` lỗi).
- Nguyên nhân gốc: chỉ bàn giao khi có bước được xác nhận; bước bấm chưa xác nhận bị bỏ qua.
- Cách sửa: hễ autopilot đã gửi thao tác → luôn quan sát lại + báo AI (kể cả bước chưa xác nhận).
- Test: `test_replay_stops_when_destination_differs` (kiểm `acted` và notice).

### [L-008] Chọn nhầm "Reykjavik, MB, Canada" — bấm sai không phát hiện
- Triệu chứng: autopilot tự chọn sai thành phố; AI thêm tiếp thành phố đúng → thừa một mục.
- Nguyên nhân gốc: "Reykjavík" (Iceland) có dấu nên so chuỗi chỉ thấy 1 kết quả; kiểm màn đích không
  bắt được lựa chọn sai vì chọn mục nào cũng về đúng màn danh sách.
- Cách sửa: so khớp bỏ dấu; danh sách ≥ 2 mục cùng loại luôn giao AI (`list_choice`).
- Test: `test_slot_pick_from_a_list_of_several_entries_is_a_choice`, `test_single_listed_entry_is_picked`.

### [L-009] Autopilot làm lại từ đầu sau khi việc đã xong
- Triệu chứng: sau khi AI chọn Nairobi, app về danh sách (màn đầu) → autopilot bấm "+" và gõ lại.
- Nguyên nhân gốc: màn kết thúc trùng màn bắt đầu; không có luật "đi tiến".
- Cách sửa: không phát lại bước đã chạy trong lần này; nhớ màn kết thúc (`end_nodes`) và báo AI
  "việc đã xong". Ban đầu chặn theo thứ tự bước trong file → sai khi workflow gộp nhiều lần
  (bỏ sót bước "Go" ở Chrome) → nay chặn theo tập bước đã chạy.
- Test: `test_autopilot_never_restarts_the_workflow_in_the_same_run`, `test_reaching_the_recorded_end_screen_says_the_task_is_done`, `test_merged_edge_order_does_not_block_a_step_that_never_ran`.

### [L-010] Vòng lặp vô hạn của AI
- Triệu chứng: Qwen gõ lại "Seoul" ~30 lần, bấm mãi cùng một điểm; phiên chạy tới hết giờ.
- Nguyên nhân gốc: Flash không giới hạn lượt; không có gì phát hiện lặp; model bỏ qua notice.
- Cách sửa: `loop_guard`: chữ ký = nội dung + trạng thái màn + thao tác + thao tác trước; lặp lần 2
  cảnh báo, lần 3 dừng `failed`. Bản đầu chặn nhầm 9/57 phiên thành công (không tính trạng thái,
  không tính bước trước, click_sequence không tính toạ độ) → còn 1/57 sau sửa.
- Test: `test_same_action_on_same_screen_warns_then_stops`, `test_a_redone_sequence_is_caught_on_its_repeated_steps`, `test_repetition_that_changes_the_screen_is_not_a_loop`, `test_fixing_a_form_then_confirming_again_is_not_a_loop`, `test_click_sequences_with_different_points_differ`, `test_loop_guard_stops_a_model_that_repeats_itself_forever`.

### [L-011] Model trả JSON gọi tool hỏng → phiên treo ở "Paused"
- Triệu chứng: Ollama 500 `invalid character '6' looking for beginning of object key string`; UI "LLM Request Failed / Paused".
- Nguyên nhân gốc: lỗi bị xếp "provider unavailable" → thử lại y hệt; temperature 0 → cùng JSON hỏng.
- Cách sửa: `FailureCategory.MALFORMED_OUTPUT` (không thử lại, không Pause); Flash hỏi lại kèm lời nhắc
  (prompt khác → câu trả lời khác); 3 lần liên tiếp → `failed`.
- Test: `test_malformed_tool_call_is_classified_not_retryable_and_not_paused`, `test_malformed_reply_is_re_asked_with_a_note_then_continues`, `test_three_malformed_replies_in_a_row_stop_the_run`.

### [L-012] Vuốt tìm khi bàn phím mở → gõ rác vào ô ("Lan" → "Lan Hu Hu Hu")
- Triệu chứng: ô Tên ở Danh bạ bị gõ thêm "Hu Hu Hu"; autopilot kẹt, không tới bước Lưu. Trace: f68c5042.
- Nguyên nhân gốc: autopilot cuộn bằng swipe mặc định (y≈70% màn) trúng vùng phím Gboard → vuốt-gõ.
  Gboard có thể không có khung gốc trong dump (chỉ các phím) nên nhận "phần tử rộng toàn màn" không thấy.
- Cách sửa: vuốt trong vùng cuộn của app, cắt phần cửa sổ khác phủ (`_scroll_swipe`); không còn dải
  an toàn → BACK ẩn bàn phím trước; nhận bàn phím bằng vùng bao các phần tử của cửa sổ khác.
- Test: `test_scroll_search_swipes_above_the_keyboard_without_hiding_it`, `test_keyboard_over_most_of_the_list_is_hidden_before_scrolling`, `test_swipe_band_stops_above_another_window`.

### [L-013] Nút Lưu chỉ chờ các ô đang thấy trên màn
- Triệu chứng: điều kiện của "Save" chỉ có `slot2, slot3` (ô Tên đã cuộn khuất).
- Nguyên nhân gốc: điều kiện "đã gõ" chỉ đọc các ô hiển thị lúc bấm. Bản sửa đầu tính cả giá trị gõ ở
  màn khác (nút "Thêm vào giỏ" đòi từ khoá ở màn tìm kiếm) → sai lần hai.
- Cách sửa: chờ mọi giá trị gõ vào ô **của cùng màn**, kể cả đã cuộn khuất; autopilot nhớ giá trị đã gõ
  và xác nhận trong lần chạy.
- Test: `test_submit_waits_for_every_field_of_its_form_even_scrolled_away`, `test_form_fields_are_filled_in_recorded_order`.

### [L-014] Chụp màn giữa hiệu ứng chuyển cảnh
- Triệu chứng: ảnh sau thao tác là hai màn chồng mờ lên nhau; AI và recorder thấy màn lẫn lộn.
- Nguyên nhân gốc: chờ cố định 400 ms; hiệu ứng bắt đầu ~0.3–0.5 s sau khi bấm.
- Cách sửa: chờ màn bắt đầu đổi (≤ 1 s) rồi chờ 2 khung liền nhau lệch ≤ 2 bit dHash (≤ 3 s) — chỉ Flash.
- Test: `test_tap_waits_for_the_transition_to_start_and_finish`, `test_unchanged_tap_gives_up_after_the_change_window`, `test_typing_only_waits_for_stillness`, `test_never_still_screen_is_capped`, `test_pro_and_sessions_without_screenshots_keep_the_fixed_delay`.

### [L-015] Bài test sau mở ra form dở dang của bài trước
- Triệu chứng: 3 bài Danh bạ sau đều bắt đầu ở form "Minht" của bài trước.
- Nguyên nhân gốc: `--locked-app` mở lại app đang chạy dở; script test không tắt app.
- Cách sửa: script test `am force-stop <package>` trước mỗi bài; Chrome mở `about:blank`.
- Test: — (quy trình test).

### [L-016] Hết giờ chỉ tắt CLI, phiên vẫn chạy ngầm trong daemon
- Triệu chứng: `timeout` giết lệnh `artemis run` nhưng tác vụ trong daemon tiếp tục điều khiển máy.
- Cách sửa: script test dừng daemon (`apps.admin_console.server`) sau mỗi bài.
- Test: — (quy trình test).

### [L-017] Chế độ `record` lần nào cũng tạo file workflow mới
- Nguyên nhân gốc: bộ chọn workflow chỉ chạy trong `maybe_autopilot`, mà hàm này thoát khi mode ≠ replay.
- Cách sửa: kết thúc phiên `record` thành công → tìm workflow cùng loại để gộp.
- Test: `test_record_mode_merges_a_repeated_task_instead_of_a_new_file`.

### [L-018] Máy ảo crash khi bật / tự tắt khi chạy lâu
- Triệu chứng: emulator thoát mã -11 khi bật; có lần tự tắt giữa đợt test (`DeviceOfflineError`).
- Cách sửa: bật bằng `-gpu swiftshader_indirect -no-snapshot-load`; chạy theo đợt nhỏ. Nguyên nhân tự tắt
  chưa xác định (nghi hết RAM).
- Lưu ý: `pgrep -f "Grab_API34"` khớp cả chính dòng lệnh đang chạy → báo nhầm "máy ảo đang chạy";
  kiểm bằng `adb devices`.

### [L-019] Hai người sửa cùng thư mục làm việc → import hỏng
- Triệu chứng: `ImportError: cannot import name 'screen_content_key'` giữa chừng.
- Nguyên nhân gốc: người code chuyển hàm sang file khác trong lúc người phản biện cũng đang sửa.
- Cách sửa: người code làm trên nhánh/worktree riêng; phản biện chỉ đọc và chạy test khi nộp.

### [L-020] Bước gõ ghi nhầm lần gõ sai; ô nhập không có id
- Triệu chứng: workflow Danh bạ giữ lần gõ "Minh" vào nhầm ô Họ; ô không có resource-id nên nhận theo
  ô lưới (đổi khi cuộn).
- Cách sửa: giữ lần gõ có giá trị còn nằm trong ô ở cuối form; nhận ô nhập bằng thuộc tính `hint`;
  bấm chỉ để chọn ô không thành bước; kiểm bước gõ đúng ô đã ghi.
- Test: `test_focus_tap_on_a_field_is_not_a_step_and_corrections_keep_the_last_typing`, `test_fields_without_ids_are_named_by_their_hint`, `test_typing_into_the_wrong_field_is_not_verified`.

### [L-021] Bấm "item matching 'Phở 24 - The Sun Avenue'" ở Grab khi AI bấm "Food" — ĐÃ SỬA (27/11)
- Triệu chứng (W0 offline): autopilot tự chọn một chi nhánh quán và bấm "Make another", "Sort By",
  "Rating" ở chỗ AI làm việc khác.
- Nguyên nhân gốc: nghi nhận nhầm màn ở app nhiều màn giống nhau; chưa phân tích từng ca.
- Nguyên nhân gốc (đã xác định): tên chi nhánh là dòng chữ `wrap_content` trong `RecyclerView` với
  `scrollable=False` (danh sách gợi ý ngắn) → không bị coi là mục danh sách → thành bước tự chọn.
- Cách sửa: dòng nằm trong vùng chứa danh sách (RecyclerView/ListView/GridView) là mục danh sách, kể cả
  khi danh sách không cuộn được. Còn "Make another" → xem L-026; "Rating" là hợp lệ (cả nhóm cùng yêu
  cầu "nhiều đánh giá nhất").
- Test: `test_l3_grab_wrap_content_branch_names_inside_recyclerview_are_list_items`.

### [L-022] Chỉ số W0 "bấm sai không phát hiện = 0" đúng theo cách dựng — ĐÃ SỬA (27/11)
- Nguyên nhân gốc: thiết bị giả giữ nguyên màn khi autopilot làm khác AI → kiểm màn đích luôn từ chối;
  bước gõ chữ tính "khớp" nếu ô của AI là ô nhập (`or is_editable(gt_node)`), kể cả gõ khác ô.
- Bằng chứng: cho thiết bị chuyển sang màn thật mà bước của AI dẫn tới → lộ 2/9 lần lệch được nhận là
  đúng ("Make another", "Rating").
- Cách sửa: bước gõ phải đúng ô (mô phỏng gõ nhầm ô); bước bấm/phím lệch chuyển thiết bị giả sang `gt.post`
  (màn thật mà bước AI dẫn tới) và đếm số bước non-aux vượt kiểm tra màn đích mà không khớp GT vào `Undet`.
- Test: `test_l1_w0_flags_typing_into_wrong_editable_field_as_mismatch`,
  `test_l1_w0_matches_actual_edited_field_when_gt_target_was_non_editable_overlay`,
  `test_l022_w0_advances_to_gt_post_on_wrong_tap_to_catch_undetected`.

### [L-023] Vuốt theo hướng bắt đầu từ điểm cố định trúng nút nổi — ĐÃ SỬA (27/11)
- Triệu chứng: AI gọi `swipe(direction="up")` ở danh sách Đồng hồ, danh sách không cuộn; AI tưởng chưa
  thêm được thành phố, làm lại → vòng lặp. Trace: 9ecd72f6.
- Nguyên nhân gốc: `utils/coordinates.py:436` vuốt hướng luôn từ `[600, 700] → [600, 300]`; điểm bắt đầu
  nằm trên nút "+" (x 367–633, y 662–812). Ảnh hưởng mọi phiên Flash, không riêng workflow.
- Cách sửa: `safe_swipe_in_norm` (targets.py) dùng chung cho executor (`compute_smart_swipe_coordinates`)
  và autopilot: vuốt trong vùng cuộn, tránh control tương tác và cửa sổ khác. Trên cây thật của 9ecd72f6:
  nút "+" ở x 367–633, y 662–812 → vuốt bắt đầu (200, 722).
- Test: `test_l4_smart_swipe_avoids_floating_fab_and_keyboard`, `test_l4_smart_swipe_avoids_keyboard_window`.

### [L-024] W4 tự mở app: có thể rời app đang mở, quyết định bằng LLM — ĐÃ SỬA (27/11)
- Nguyên nhân gốc: `workflow_hook.py` thử mở app khác khi chưa chọn được workflow ở lượt đầu (không chỉ
  ở màn hình chính) và dùng `select_workflow` có gọi LLM trên mọi app.
- Cách sửa: chỉ tự mở ở màn hình chính, chỉ chọn bằng so câu tất định (0 LLM); hỏi Android launcher
  mặc định một lần mỗi thiết bị (`cmd package resolve-activity -a android.intent.action.MAIN -c
  android.intent.category.HOME`, cache theo device) thay vì đoán chuỗi tên package.
- Test: `test_l2_w4_never_leaves_open_app_and_never_calls_llm_at_launcher`,
  `test_l024_detects_custom_home_package_via_adb_and_caches_once`.

### [L-025] W3 biến chữ cố định "Clock" thành slot — ĐÃ SỬA (27/11)
- Triệu chứng: playbook có "tap item matching 'Clock'"; khung so câu W2 bị tách tại "Clock".
- Nguyên nhân gốc: nhãn tab "Clock" xuất hiện trong câu yêu cầu ("go to the Clock tab").
- Lần sửa tạm trước dùng danh sách giới từ viết cứng ("open the", "launch", "mo app", "vao app") → trái
  AGENTS.md 2.7 và sót các cách diễn đạt khác ("trong ứng dụng Đồng hồ").
- Cách sửa: bỏ hoàn toàn từ khoá viết cứng; lấy tên app trực tiếp từ lần chạy (`manage_app(app_name=...)`,
  nhãn icon đã bấm ở màn ngoài để mở app vào foreground, và `ctx.package_cache`) rồi loại các nhãn trùng tên đó.
- Test: `test_nho_app_name_in_goal_does_not_become_tap_slot`.

### [L-026] Bước làm thay đổi giỏ hàng ("Make another") bị ghi thành bước điều hướng — ĐÃ SỬA (27/11)
- Triệu chứng (W0 + `review_w0.py`): trên tấm tuỳ chọn món của Grab (Combo 75K, số lượng 1, 111.000),
  lần ghi 88512132 bấm "Make another" (thêm một suất nữa) vì giỏ đã có món; phát lại ở phiên khác cùng
  yêu cầu "add 1 portion" → autopilot bấm "Make another" (AI thật bấm khác) và màn sau vẫn được nhận
  là đúng → thêm suất thứ hai mà không bị phát hiện.
- Nguyên nhân gốc: bước phụ thuộc TRẠNG THÁI có sẵn (giỏ đã có món), không phụ thuộc yêu cầu; recorder
  không biết, ghi thành `nav`; kiểm màn đích không phân biệt được (cùng bố cục). Hơn nữa phiên benchmark
  dừng trước lúc bấm "Đặt đơn" nên workflow có phân nhánh `judgement` dù không có cạnh `commitment_stop`.
- Cách sửa: mỗi cạnh lưu `stats.seen` (số lần chạy độc lập đã thấy cạnh đó); workflow có bước `commitment_stop`
  hoặc có phân nhánh `judgement` thì các bước `nav` khởi đầu ở trạng thái `provisional` và chỉ tự chạy
  (`active`) sau khi đã gặp ở `>= 2` lần chạy độc lập. Bước đặc thù một lần như "Make another" giữ `seen=1`
  nên autopilot luôn giao AI. W0 với giả lập `gt.post` cho `Grab: Mis=1, Undet=0`, toàn bộ DB `Undet=0`.
- Test: `test_l026_commitment_workflow_needs_two_runs_for_nav_steps`.

### [L-027] Trạng thái tồn đọng lặp qua nhiều lần chạy lọt luật "≥ 2 lần" — ĐÃ SỬA (27/11)
- Triệu chứng (W0 + `review_w0.py`, 27/11): autopilot bấm ô số lượng "2" (`tv_quantity`) trên tấm tuỳ
  chọn món Grab ở phiên mà AI bấm ra ngoài; kiểm màn đích có bắt được, nhưng cú bấm vào ô số lượng đã
  được gửi tới máy trước khi bị phát hiện.
- Nguyên nhân gốc: hai lần ghi (a99efb27, f58deac1) đều gặp cùng giỏ hàng tồn đọng 2 suất của tài
  khoản test → bước phụ thuộc trạng thái được thấy 2 lần độc lập nên thành `active` (L-026 không đủ).
- Hướng sửa đề xuất: (1) phần tử định danh bằng nhãn chỉ có số (số lượng, giá, đếm) là dữ liệu, không
  phải điều hướng → không bao giờ tự bấm (thành `judgement`); (2) khi test luồng mua hàng, dọn giỏ
  trước mỗi lần chạy (quy trình test, xem L-015).
- Cách sửa: `targets.is_data_label` (nhãn chỉ gồm chữ số + dấu / ký hiệu / khoảng trắng, theo loại
  ký tự Unicode — không danh sách tiền tệ / chữ): recorder ghi bước bấm vào nhãn như vậy thành
  `judgement`; `resolve` từ chối tự bấm (`data_label`) kể cả với workflow cũ đã lưu bước đó.
  Ô nhập không bị ảnh hưởng (gõ số điện thoại vẫn tự động).
- Test: `test_l027_numeric_labels_are_data_not_navigation`, `test_l027_tap_on_a_quantity_is_never_replayed`.

### [L-028] UI không phân biệt bước workflow đã xác nhận với bước AI phải tiếp quản — ĐÃ SỬA (27/11)
- Triệu chứng: mọi bước autopilot đều hiện "Workflow · Không hỏi AI", kể cả bước bấm xong mà màn sau
  không như lúc ghi (autopilot dừng, AI làm tiếp) → người xem tưởng workflow chạy đúng.
- Nguyên nhân gốc: bước được ghi vào DataEngine khi thực hiện, còn kết quả kiểm màn đích có sau đó;
  bước được ghi ở luồng nền không theo thứ tự nên không cập nhật ngay được.
- Cách sửa: autopilot báo kết quả kiểm màn qua `driver.note_verified`; hook gộp
  `extra_metadata.workflow_verified` vào đúng bước bằng `DataEngine.merge_step_extra_metadata`
  (thử lại tới ~3 s nếu bước chưa được ghi, phát `step_updated`); UI hiện "Workflow · Chưa xác nhận —
  AI tiếp quản" (màu vàng) khi `false`, icon đã xác nhận khi `true`; bảng thời gian cũng vậy.
- Test: `test_workflow_verified_is_reported_for_each_replayed_step`,
  `test_merge_step_extra_metadata_waits_for_a_step_written_later`; `ng build` không lỗi.

### [L-029] Workflow học từ một lần ghi "thành công" giả → phát lại ghi đè dữ liệu, kiểm vẫn báo đúng — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, 27/11): phát lại Danh bạ "Lan / Pham / 0912345678" lưu ra liên hệ chỉ có "Lan",
  không họ, không số; cả 5 bước autopilot `workflow_verified = True`. Trace phát lại 9d3661f4, lần ghi c403e23a.
- Nguyên nhân gốc:
  1. Lần ghi: sau khi gõ ô đầu, bàn phím bật + form tự cuộn, cây UI chỉ còn ô "First name"; AI gõ "Tran"
     và số điện thoại theo vị trí từ danh sách cũ (y≈716, trong vùng bàn phím) → executor bấm rồi gõ vào
     ô đang focus (First name, `clear_exist`) → ghi đè. AI vẫn báo `completed` "Minh Tran 0901234567".
  2. Recorder tin `completed`: ghi cả 3 bước gõ với đích hint "First name".
  3. Autopilot phát lại đúng workflow sai; kiểm "giá trị nằm trong ô đã ghi" dùng cùng mô tả ô → luôn đúng.
- Bài học: kiểm sau bước chỉ chứng minh "làm giống lúc ghi", không chứng minh lúc ghi đúng. Một model tự
  ghi phải có kiểm tính nhất quán của chính lần ghi (bài học chung mới, mục 1).
- Hướng sửa đề xuất (3 lớp):
  a. Executor (mọi phiên Flash): sau `input_text` có đích, nếu ô nhận chữ (ô focus) không phải ô đích →
     báo lỗi cho AI ("đã gõ vào ô khác"), không im lặng.
  b. Recorder: giá trị của một slot bị ghi đè trước khi gửi form (không còn trong ô ở màn cuối của form),
     hoặc nhiều slot khác nhau gõ vào cùng một ô → lần ghi không nhất quán → không tạo bước gõ / không ghi
     workflow (đã có `_value_persisted`, cần dùng để LOẠI cả lần ghi chứ không chỉ chọn lần gõ).
  c. Autopilot: không bao giờ gõ vào ô đang chứa giá trị mà chính autopilot đã gõ cho slot khác trong lần chạy.
- Cách sửa (đã làm, 3 lớp):
  a. Executor (Flash, `action_executor.py`): TRƯỚC khi gõ (kể cả có chỉ định hay không chỉ định điểm), kiểm
     ô đang focus (`_input_would_go_elsewhere`): nếu ô đang giữ một giá trị (`len >= 2`) chính lần chạy đã
     gõ ở bước trước (khớp nguyên ô hoặc nguyên từ qua boundary, tránh chuỗi con quá ngắn kiểu `"1"` khớp
     vào URL) → từ chối. Quét toàn bộ 134 bước `input_text` có cây UI trong DB: chặn đúng 4 lần ghi đè
     (`4809e63a` bước 5 và bước 8, `c403e23a` bước 4 và bước 5), 0 lần chặn nhầm.
  b. Recorder (`inconsistent_typing` & `record_run`): kiểm từng slot ở màn trước lúc gửi form; nếu ô đã
     cuộn khuất khi bấm gửi, lùi ngược về màn gần nhất còn thấy ô đó (trước khi bấm gửi), đồng thời cấm
     hai slot khác nhau dùng chung một ô (`(submit_idx, key)`). Vi phạm → trả `None` (từ chối cả khi gộp
     vào workflow đã có). Sửa sai rồi gõ lại đúng ô vẫn hợp lệ. `FlashWorkflowHook.finish()` chỉ tăng
     `runs` / `ok_runs` sau khi `record_run()` chấp nhận lần chạy.
  c. Autopilot: không gõ vào ô đang chứa giá trị nó đã gõ cho slot khác trong lần chạy.
- Test: `test_l029_recorder_rejects_a_run_that_overwrote_its_own_typing`,
  `test_l029_executor_refuses_typing_over_this_runs_own_value`,
  `test_l029_untargeted_typing_into_a_field_holding_this_runs_value_is_refused`,
  `test_l029_autopilot_never_types_over_a_value_it_typed_for_another_field`,
  `test_l029_executor_short_and_whole_word_matching`,
  `test_l029_recorder_rejects_overwrite_then_scrolled_away_and_accepts_correction`,
  `test_ok_runs_unchanged_when_rejected_by_inconsistent_typing`.

### [L-030] Bản ghi bước vuốt lưu toạ độ mặc định, không phải toạ độ đã gửi — ĐÃ SỬA (27/11)
- Triệu chứng: UI vẽ cú vuốt ở `[600,700 → 600,300]`, đúng giữa nút "+" của Đồng hồ, nên trông như
  vuốt trúng icon (trace 40659ee6); thực tế lệnh gửi xuống máy là `input swipe 144 924 144 325`
  (thang 0–1000: bắt đầu (200, 722), ngoài nút "+" x 367–633 và thanh tab y ≥ 838), danh sách có cuộn.
- Nguyên nhân gốc: `_translate_swipe` (vuốt theo hướng) trả ngữ nghĩa rỗng `{}`; runner tự điền toạ độ
  mặc định của hướng vào bản ghi.
- Cách sửa: executor trả toạ độ vuốt thật (`coordinates`, `normalized_coordinates`,
  `normalized_start/end_coordinates`), runner gộp vào bản ghi của bước.
- Test: `test_directional_swipe_needs_no_description` (toạ độ ghi = toạ độ gửi),
  `test_swipe_step_records_the_coordinates_actually_sent`.

### [L-031] Trạng thái đầu và trạng thái đã cuộn của cùng một form là hai màn khác nhau — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Danh bạ, 27/11, trace 99cd3b7b): bước "Create contact" lần nào cũng
  "screen is not the recorded next screen", 2 lần → `disabled`; mất một bước tự động mỗi lần chạy.
- Nguyên nhân gốc: lúc ghi, màn sau "Create contact" được lưu ở trạng thái bàn phím đã bật hoặc form đã
  cuộn (ví dụ sau `input_text` Phone của 99cd3b7b độ giống chỉ còn 0.263); lúc phát lại form mở ở
  trạng thái đầu (`First name`, `Last name`). Độ giống dưới ngưỡng `tau=0.80` nên bị tách hai node; khi
  hợp nhất trạng thái đầu/cuộn cũng cần tránh ghi trùng vân tay sang node khác gây `ambiguous_margin`
  hoặc áp nhầm lên ô tìm kiếm chỉ có 1 trường.
- Cách sửa:
  - `targets.py` thêm `editable_field_keys` và `field_target_matches` (so khớp theo `(resource-id, hint)`).
  - `recorder.py`: `_same_form_screens` gộp các trạng thái của form nhiều trường (`>= 2` trường phân biệt)
    qua gõ phím, cuộn và `BACK` ẩn bàn phím; `_form_node_for_dest` hợp nhất node đích của bước điều hướng
    vào form khi có ô của bước gõ tiếp theo; chỉ thêm vân tay khi không trùng ngưỡng với node khác
    (`_conflicts_with_other_node`), giữ nguyên `tau=0.80`.
  - `autopilot.py`: `_verified` chấp nhận đích là form nhiều trường khi có neo và ô của bước gõ kế tiếp;
    `_match_live` / `_shares_form_fields` giữ đúng node form qua các bước tự cuộn/bàn phím.
- Test: `test_l031_99cd3b7b_scrolled_and_initial_form_share_node_and_verify`.

### [L-032] Autopilot không cuộn tìm ô nhập bị bàn phím che khi màn còn bước khác đang chờ — ĐÃ SỬA (27/11)
- Triệu chứng (trace 99cd3b7b, eaa9055c): sau khi gõ ô đầu, autopilot dừng "target not_found" với ô Họ /
  Số điện thoại (bị bàn phím che, không có trong cây UI) → AI phải làm tiếp từng ô.
- Nguyên nhân gốc: `_pick` chỉ trả `"recorded target not found"` để kích hoạt cuộn tìm khi MỌI lý do đều
  là `not_found`; màn còn bước "Save" với lý do `"waits for ... to be typed"` → điều kiện sai → dừng
  luôn. Ngoài ra `_labels` không tính `hint` của ô trống nên cuộn làm lộ ô mới dễ bị coi là không đổi,
  và vòng cuộn thoát nếu màn sau cuộn không còn khớp `tau=0.80`.
- Cách sửa: `_pick` bỏ qua các lý do `"waits for ..."` khi xét kích hoạt cuộn tìm (vẫn giữ thông báo
  `"waits for ..."` nếu không có lý do chặn nào khác); `_labels` tính thêm `hint` của ô hiển thị;
  vòng cuộn tiếp tục trong dải an toàn trên bàn phím (qua `safe_swipe_in_norm` hoặc `BACK` ẩn bàn phím)
  và giữ nguyên node form nếu `_shares_form_fields` còn đúng.
- Test: `test_l032_scrolls_above_keyboard_or_hides_it_to_fill_three_field_form`.

### [L-033] W0 đếm "bấm sai không phát hiện" cả khi dữ liệu chuẩn bị sai hoặc chỉ khác thứ tự ô — ĐÃ SỬA (27/11)
- Triệu chứng (27/11): Danh bạ Undet = 3 sau khi sửa L-031/L-032. Phân tích từng ca (script `review_w0.py`):
  - c403e23a, 9d3661f4: lần chạy THẬT là các phiên đã lưu sai dữ liệu (L-029); autopilot gõ đúng giá trị
    nên lệch với lần chạy thật → bị đếm là lỗi.
  - eac2e233: autopilot gõ số điện thoại vào đúng ô Phone TRƯỚC ô Họ (AI làm ngược thứ tự) → khác thứ tự,
    không sai (trước đó `_same_node` cũng chưa so `hint` khi ô `Phone` bị cuộn lệch toạ độ).
  - Kịch bản xấu (chuyển sang màn thật của bước AI): 0/8 lần lệch được autopilot nhận là đúng.
- Cách sửa (`scripts/workflow_replay_eval.py`):
  1. `evaluate_db` gọi `inconsistent_typing` trước khi chấm từng phiên; loại khỏi dữ liệu chuẩn các phiên
     bản thân lần chạy đã ghi đè dữ liệu (`c403e23a`, `9d3661f4`, `4809e63a`).
  2. `_OfflineTraceDriver._find_unordered_form_match` cho phép khớp các bước gõ trong cùng một form (trước
     bước gửi/điều hướng kế tiếp) không theo thứ tự miễn đúng giá trị và đúng ô; `_same_node` so thêm
     `hint` cho `EditText` không có `resource-id` khi ô dịch vị trí do cuộn. Sau sửa: W0 `Undet = 0` trên
     toàn bộ các app (`Contacts` 26/50 = 52.0%, `Total Undet = 0`).
- Test: `test_l033_w0_matches_unordered_form_typing_and_flags_wrong_field`.

### [L-034] Autopilot có thể gõ đè dữ liệu CÓ SẴN khi một form khác dùng cùng tên ô — ĐÃ SỬA (27/11)
- Rủi ro (phát hiện khi soát L-031, chưa xảy ra trên máy): L-031 coi hai màn có ≥ 2 ô trùng (id / hint)
  là cùng một form. Form "Sửa liên hệ" có cùng các ô "First name / Last name / Phone" với form "Tạo liên
  hệ" → workflow "tạo liên hệ" phát lại trên màn sửa sẽ gõ đè tên / số của một liên hệ có sẵn rồi bấm Lưu.
  Chốt L-029 chỉ bảo vệ giá trị chính lần chạy đã gõ, không bảo vệ dữ liệu có sẵn.
- Cách sửa (quy tắc chung, AGENTS.md 2.8 trạng thái có sẵn):
  - `targets.py`: `field_has_value(node, target_hint)` phân biệt ô đang chứa nội dung thật với ô trống hoặc
    chỉ hiển thị chữ gợi ý (`text == hint`).
  - `store.py` & `recorder.py`: `Edge.empty_on_record` (lưu JSON khi `true`; khi gộp nhiều lần chạy giữ
    `existing.empty_on_record and empty_on_record`) ghi nhận ô có trống lúc ghi hay không.
  - `autopilot.py`: trong `_pick`, nếu bất kỳ bước gõ nào có `empty_on_record=True` mà ô live hiện tại
    đã có nội dung (`field_has_value` đúng) thì không gõ bước nào trên form và bàn giao AI ngay
    (`"field already holds existing data (recorded when empty): handing over to AI"`).
- Test: `test_l034_create_contact_workflow_does_not_overwrite_prefilled_edit_contact`.

### [L-035] Autopilot cuộn tìm ô không chạy được trên máy thật — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Danh bạ "Trang Mai", trace ada566df, 27/11): bước 4 autopilot vuốt → executor báo
  `Error during swipe: 'target_description' is required`; autopilot dừng giữa form, AI làm tiếp (và làm sai, L-037).
- Nguyên nhân gốc: `_scroll_swipe` gửi `swipe(coordinates=[...])`; nhánh vuốt theo toạ độ của executor
  bắt buộc `target_description`. Unit test dùng thiết bị giả nên không đi qua kiểm tra tham số của executor.
- Cách sửa: bổ sung `"target_description": "autopilot: scroll to find the recorded field"` vào lệnh `swipe`
  trong `autopilot.py` (mọi lệnh còn lại — `click`, `input_text`, `press_key`, `manage_app` — đều đã qua
  được `McpActionExecutor._translate`).
- Test: `test_l035_autopilot_commands_pass_real_executor_translation_contract` (test hợp đồng qua
  `McpActionExecutor._translate` thật).

### [L-036] Autopilot bấm Lưu khi một giá trị nằm SAI ô — ĐÃ SỬA (27/11)
- Triệu chứng (ada566df bước 6): ô Last name chứa "Mai\n0907770007", ô Phone trống → autopilot vẫn bấm
  Save → lưu "Trang Mai\n0907770007", không có số điện thoại; `workflow_verified=false` nhưng đã lưu.
- Nguyên nhân gốc: điều kiện "đã gõ đủ" (`typed_slots`) coi một giá trị là đã gõ nếu nó nằm trong BẤT KỲ ô
  nhập nào, không kiểm ĐÚNG ô của giá trị đó.
- Cách sửa (`autopilot.py`): thêm `_slot_in_own_field` / `_held_slots` thay cho `typed_slots` đại trà trong
  `_pick`; từng slot chỉ được tính là đã có khi chính autopilot đã gõ & xác nhận trong lần chạy
  (`_typed_ok`), hoặc đúng ô đã ghi của slot đó (theo `resource-id` / `hint`, kể cả khi đang bị bàn phím
  che) hiển thị trên màn hình và chứa giá trị của slot; đồng thời `_verified` với trường đã định danh không
  chấp nhận rơi sang ô khác nếu không thấy đúng ô.
- Test: `test_l036_save_refuses_when_phone_value_sits_in_last_name_field`.

### [L-037] AI gõ giá trị của ô khác vào ô đang chứa giá trị chính lần chạy đã gõ — ĐÃ SỬA (27/11)
- Triệu chứng (ada566df bước 5): AI `input_text(target=<ô Last name chứa "Mai">, text="\n0907770007")` →
  "Mai\n0907770007". Chốt L-029 không chặn vì điểm gõ nằm TRÊN một ô thật.
- Cách sửa (`action_executor.py`): thêm `_input_overwrites_typed_field` (dùng chung `_matching_typed_value`
  với L-029) trong nhánh `flash` của `input_text`: nếu điểm đích nằm trên một ô nhập đang giữ giá trị `V`
  (`len >= 2`, khớp nguyên ô / nguyên từ) do chính lần chạy đã gõ, mà chữ mới không chứa / không nằm trong
  `V` và tỉ lệ giống `SequenceMatcher` < 0.5 → từ chối với thông báo rõ giá trị hiện tại và yêu cầu dùng
  đúng index ô khác. Sửa chính tả hoặc mở rộng/rút gọn cùng giá trị vẫn cho phép. Quét toàn bộ DB: chặn
  đúng `6/6` lần ghi đè thật (`1fe20ffa` bước 3 & 5, `810e3cf3` bước 4, `9d3661f4` bước 3 & 4, `ada566df`
  bước 5), `0` lần chặn nhầm.
- Test: `test_l037_executor_refuses_unrelated_overwrite_on_targeted_field_but_allows_typo_fix`.

### [L-038] Dữ liệu test tích luỹ qua các đợt làm AI loay hoay — ĐANG MỞ (quy trình test)
- Triệu chứng (27/11): danh sách đồng hồ thế giới và danh bạ trên máy ảo dài dần qua các đợt; thành phố
  mới thêm nằm cuối danh sách dài → AI vuốt nhiều lần, không thấy, thêm lại (Budapest: 17 lượt AI so với
  10 khi đối chứng). Kết quả đo bị nhiễu bởi trạng thái máy, không phải bởi workflow.
- Việc cần làm: đầu mỗi đợt test đưa app về trạng thái sạch giống nhau (xoá các thành phố / liên hệ do test
  tạo, hoặc `pm clear` app test trên máy ảo test — cần người dùng đồng ý vì xoá hết dữ liệu của app đó).

### [L-039] Autopilot báo "việc gần như đã xong" nhưng không tự kiểm; AI làm lại luồng — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Đồng hồ "Budapest", trace 1f14e556): tới màn kết thúc autopilot nhắn "the task is
  most likely done"; AI không thấy Budapest (khuất cuối danh sách), bấm "+" thêm lại.
- Cách sửa (mọi app):
  1. `autopilot.py`: khi tới `end_nodes`, `_verify_end_screen` kiểm tra các giá trị slot của workflow trên
     màn kết thúc (tự cuộn an toàn tới khi thấy hết, chạm đáy không đổi hoặc đạt `MAX_SCROLL_SEARCH`);
     `AutopilotReport.notice` báo sự thật đã kiểm (`End-screen check CONFIRMED: verified 'Budapest'...` hoặc
     `did NOT see ...`), không phỏng đoán `"most likely done"`.
  2. `workflow_hook.py` & `action_executor.py`: `arm_workflow_end_guard` nạp bước đầu/lặp lại của workflow
     vào executor sau khi chạm màn kết thúc; nếu AI vẫn bấm lại bước đó thì `_check_workflow_end_guard`
     từ chối **một lần** kèm kết quả kiểm ở (1) (nếu AI thật sự bấm lại lần nữa thì vẫn cho phép).
- Test: `test_l039_autopilot_verifies_end_screen_by_scrolling_and_executor_blocks_entry_once`.

### [L-040] Danh sách phần tử gửi AI bỏ mất trạng thái "đã chọn" → AI bấm vào dòng đã chọn, bỏ chọn nó — ĐÃ SỬA (27/11)
- Triệu chứng (1f14e556 bước 11): ở màn tìm thành phố, dòng "Budapest, Hungary" có dấu ✓ (đã thêm), cây UI
  `selected=true` cho cả dòng; danh sách gửi AI chỉ có `[4] "Budapest, Hungary"` → AI bấm → app BỎ CHỌN (xoá
  thành phố). Lần thêm đầu đã thành công, chính lần "thêm lại" này xoá nó.
- Nguyên nhân gốc: định dạng list gọn chỉ in `checked:` khi "cần", không in `selected`.
- Cách sửa (tầng quan sát & prompt, mọi phiên Flash):
  - `visualization.py`: `generate_minimal_list_and_elements` in ` (selected)` cho mọi phần tử có
    `selected=true` hoặc nằm gọn trong dòng chứa không nhãn (`<= 25%` màn hình, không phải container cuộn)
    có `selected=true` / `checked=true`; đồng thời gắn `element["selected"] = True`.
  - `flash_runner.md`: hướng dẫn rõ mục mang `(selected)` hoặc `checked:true` là đã chọn/đã thêm, bấm lại
    thường sẽ bỏ chọn/xoá.
- Test: `test_l040_compact_list_shows_selected_on_item_and_enclosing_row`.

### [L-041] Luật "vuốt tối đa 3 lần" quá ít với danh sách dài — ĐÃ SỬA (27/11)
- Triệu chứng (1f14e556 lượt 2–6): AI vuốt 4 lần, dừng khi Budapest còn ngay dưới Warsaw (khuất sau thanh tab)
  → tưởng chưa thêm, làm lại.
- Nguyên nhân gốc: quy tắc prompt "at most 3 swipes" (thêm ở phiên trước) và `MAX_SCROLL_SEARCH = 3` của
  autopilot: dừng theo SỐ LẦN thay vì theo TÍN HIỆU hết danh sách.
- Cách sửa: điều kiện dừng chính là vuốt mà màn không đổi (tới cuối danh sách); nâng trần chống lặp vô hạn
  lên `10` trong cả `flash_runner.md` và `autopilot.py` (`MAX_SCROLL_SEARCH = 10`). Với feed tải thêm
  vô hạn (gợi ý / kết quả không liên quan), `flash_runner.md` ưu tiên Search nếu có thanh tìm kiếm và
  chỉ cuộn tối đa 4–5 lần khi không có tín hiệu khớp thay vì đợi chạm trần 10 lần.
- Test: `test_l041_autopilot_scrolls_beyond_three_until_end_or_found`.

### [L-042] Kiểm màn kết thúc (L-039) không chạy khi AI quay về màn danh sách — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Đồng hồ "Kyiv", trace 69f6a853): autopilot làm 3 bước, AI chọn "Kyiv, Ukraine" →
  về màn danh sách; autopilot chỉ báo "các bước của màn này đã chạy rồi", không kiểm gì; AI vuốt 4 lần,
  bấm "+" gõ lại Kyiv (8 lượt AI, bằng bản tắt workflow 9 lượt). Dữ liệu cuối vẫn đúng (may: lần 2 không bấm dòng đã chọn).
- Nguyên nhân gốc: (1) phiên ghi kết thúc ở màn TÌM KIẾM (AI báo xong ngay sau khi gõ) nên `end_nodes` =
  màn tìm kiếm, còn màn danh sách là `start_node`; (2) kiểm L-039 và chốt chặn executor chỉ bật khi khớp `end_nodes`.
- Cách sửa (`autopilot.py`, mọi app): thêm `_all_slots_completed` (mọi slot hoạt động của workflow đã có
  bước hoàn thành trong `_done`); trong `_pick`, khi gặp màn thuộc workflow không còn bước chạy tiếp (`not edges`
  hoặc `all(e.id in _done)` — không có `commitment_stop` hay `provisional`) mà `_all_slots_completed()` đúng,
  coi luồng đã xong (`_finished = True`) để `Autopilot.run()` chạy `_verify_end_screen` và `FlashWorkflowHook`
  nạp chốt chặn bước đầu `arm_workflow_end_guard` như khi chạm `end_nodes`.
- Test: `test_l042_verifies_on_revisit_when_slots_done_even_if_end_node_is_search_screen`.

### [L-043] Gõ nhiều ô trong một chuỗi: ô sau bị bàn phím che → bị từ chối, tốn lượt — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Danh bạ tắt workflow, trace 2051ab38): gõ "Son" xong, bàn phím bật + form cuộn, trên màn chỉ
  còn ô First name; `input_text(target=12)` (Last name, toạ độ cũ nằm dưới bàn phím) bị chốt L-029 từ chối ĐÚNG.
  Tương tự ô Phone. AI mất thêm lượt ẩn bàn phím / bấm Next (15 lượt so với 10).
- Cách sửa (`visualization.py`, `action_executor.py`, `runner.py`, mọi app có form), trước khi từ chối `input_text(target=<index>)`:
  (1) `_intended_field_descriptor`: lấy định danh phần tử trong `index_elements` cũ — chỉ tin `resource_id` nếu xuất hiện
      duy nhất 1 lần trong danh sách cũ, nếu trùng nhiều ô thì dùng `hint` (gắn kèm từ `format_minimal_list_with_elements`) hoặc `text`;
  (2) `_recover_keyboard_hidden_field`: tìm trên màn live đúng 1 `EditText` cùng định danh và không bị che (`!is_occluded`,
      `!covered_by_other_window`, `!keyboard_covers`) → gõ thẳng vào tâm mới;
  (3) nếu chưa thấy và có bàn phím (`keyboard_box`), gọi `press_key(BACK)` đúng 1 lần (không bao giờ tự vuốt), `observe()` lại,
      lặp bước (2); vẫn không thấy duy nhất 1 ô khớp → từ chối (gửi kèm màn mới đã tắt bàn phím);
  (4) vẫn giữ nguyên chốt L-037 trước khi gõ; nếu đã bấm `BACK`, đặt `recovered_screen_changed=True` để `runner._process_tool_calls`
      bật `has_waited=True` chặn thao tác index/toạ độ cũ còn lại trong chuỗi (`AGENTS 2.4`), và truyền `recovered_pre_observation`
      (màn SAU `BACK`) làm `wf_pre` cho `wf_hook.after_action`.
- Test: `test_l043_executor_recovers_keyboard_hidden_field_via_back_and_unique_hint`, `test_l043_burst_stops_and_recorder_gets_post_back_pre_screen`.

### [L-044] Kiểm màn kết thúc có thể "CONFIRMED" sai khi giá trị chỉ nằm trong ô nhập chưa lưu — ĐÃ SỬA (27/11)
- Nguyên nhân gốc: `_values_on_screen` (`autopilot.py`) đếm cả chữ trong ô nhập (`EditText`). L-042 cho `_finished=True`
  cả ở nhánh "màn khớp workflow nhưng không còn bước chạy tiếp" khi các slot đã gõ xong. Nếu lúc đó màn vẫn là form
  chưa bấm Lưu (vd node chỉ còn cạnh bị disabled/provisional — Danh bạ có 1 cạnh nav disabled), giá trị đang nằm
  trong ô nhập → báo "CONFIRMED" + nạp chốt chặn bước đầu → AI có thể dừng khi chưa lưu.
- Cách sửa (`autopilot.py`): (1) `_values_on_screen` lọc `not is_editable(n)`, bỏ qua mọi ô nhập khi tự kiểm L-039;
  (2) thêm `_form_still_open(norm)` (`bool(typed_slots(norm, self.slot_values))`) và yêu cầu `not self._form_still_open(norm)`
  ở cả hai nhánh `_finished=True` của L-042 (`not edges` và `all(e.id in _done for e in edges)`).
- Test: `test_l044_unsaved_form_with_typed_fields_does_not_confirm_completion`.

### [L-045] Ô nhập có sẵn tiền tố ("+1") → lưu sai "+10916600066"; autopilot cũng sẽ coi là đúng — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Danh bạ bản 4.92, trace b68c6f75 bước 5): ô Phone có sẵn "+1" (cây UI: EditText text='+1');
  AI gọi `input_text(..., clear_exist=False)` → ô thành "+10916600066", AI báo xong, liên hệ lưu sai số.
- Nguyên nhân gốc: (1) AI tự đặt `clear_exist=False` trên ô có nội dung KHÔNG phải do lần chạy này gõ, không kiểm lại
  giá trị ô sau khi gõ (vi phạm AGENTS 2.8); (2) autopilot `_verified` / `_held_slots` kiểm `v in field_text`
  (chứa), nên "+10916600066" vẫn được coi là đã gõ đúng "0916600066" — kiểm sau gõ không bắt được lỗi này.
  (Autopilot tự gõ thì đúng vì gửi mặc định clear_exist=True — chỉ phần kiểm bị lỏng.)
- Cách sửa (`targets.py`, `autopilot.py`, `action_executor.py`, mọi app):
  (a) `normalize_field_value` bỏ khoảng trắng và `- ( ) .` sau khi gấp dấu/chữ thường; `_verified`, `_slot_in_own_field`
  và `_held_slots` so khớp đúng (`==`) thay cho kiểm chứa; khi lệch sau bước gõ, `Autopilot.run` dừng và báo rõ
  `after '...' field holds '...', not '...'`; giữ `typed_slots` ở L-044 (`_form_still_open`) để form đang giữ giá trị
  lệch chưa lưu vẫn bị coi là form đang mở.
  (b) `McpActionExecutor._typed_field_mismatch`: sau `input_text` có quan sát (`not skip_observe`), nếu giá trị thực
  sau chuẩn hoá khác chữ vừa yêu cầu thì nối cảnh báo `Warning: field now holds '...', not '...'.` vào `text_summary`
  và ghi `metadata["typed_value_mismatch"]`.
- Test: `test_l045_prefix_remainder_rejected_by_autopilot_and_warned_by_executor`.

### [L-046] Workflow không biết app đã cập nhật; màn/bước cũ không bao giờ được dọn — ĐÃ SỬA (27/11)
- Hiện trạng (Danh bạ tự cập nhật lên 4.92 ngày 27/11): workflow cũ không khớp (similarity 0.03–0.27) → an toàn,
  AI làm và nhánh mới được gộp vào (11 màn). Nhưng: (1) không lưu `versionName`, nên bước nav cũ vẫn "active" nếu một
  màn cũ tình cờ còn khớp; (2) node/edge cũ không bao giờ bị xoá, file phình dần.
- Cách sửa (`store.py`, `recorder.py`, `workflow_hook.py`):
  (1) `Workflow.app_version` lưu `versionName` lấy bằng `dumpsys package <pkg>` (cache theo thiết bị + package).
  Khi đổi version (`Workflow.apply_app_version`), mọi edge `nav` đang `active` hạ về `provisional` và reset `seen = 0`
  (giữ nguyên edge `slot`); ở `record_run`, mọi edge `nav` `provisional` được thăng lại `active` khi `seen >= 2`
  trong bất kỳ workflow nào (không chỉ workflow có `commitment`/`judgement`).
  (2) `Node.miss_count` đếm số lượt chạy thành công liên tiếp không khớp màn đó (tính cả các màn đi qua bởi bước
  `autopilot`, tránh xoá oan màn chạy tự động). Khi `miss_count > 10` (`Workflow.record_node_matches_and_prune`),
  xoá node cùng mọi edge gắn vào nó (`src` hoặc `dst`), giữ nguyên `start_nodes` và `end_nodes`.
- Test: `test_l046_app_version_change_downgrades_nav_and_prunes_stale_nodes`.

### [L-047] Ô "Họ tên" gộp nhiều giá trị của yêu cầu luôn bị coi là judgement → lần nào cũng hỏi AI — ĐÃ SỬA (27/11)
- Hiện trạng (Danh bạ 4.92, trace c8e82b72): form mới có 1 ô Name; AI gõ "Nam Kha" (= first + last name).
  Recorder không tìm thấy "Nam Kha" nguyên văn trong yêu cầu → edge `judgement` → autopilot dừng, AI làm (tốn 2–3 lượt).
- Cách sửa (`targets.py`, `recorder.py`, `autopilot.py`, `playbook.py`):
  - `recorder._slot_for_text(..., goal=...)`: khi chữ gõ không khớp 1 slot đơn nhưng bằng đúng ≥ 2 slot của yêu cầu nối
    bằng đúng `" "` theo thứ tự xuất hiện trong `goal`, ghi thành slot ghép `slot1+slot2` (không đoán hoán vị hay ký tự nối khác).
  - `slot_parts` + `resolve_slot_value` (`targets.py`) dùng chung trong `autopilot.py` (`_pick`, `_held_slots`,
    `_slot_in_own_field`, `_all_slots_completed`, `_expected_end_values`, kiểm đụng hàng L-029), `recorder.py`
    (`inconsistent_typing`, deduplicate gõ lặp) và `playbook.py` (`format_step`).
- Test: `test_l047_composite_slot_recorded_and_replayed_in_goal_order`.

### [L-048] Cho phép prompt can thiệp vào workflow khi có yêu cầu khác mẫu & tắt workflow theo từng task — ĐÃ SỬA (27/11)
- Vấn đề: Autopilot chạy trước mỗi turn và không đọc prompt (ngoài rút slot), nên nếu prompt có lưu ý/yêu cầu mới ngoài khung đã ghi (vd `"save to SIM"`, `"remove +1"`, `"don't..."`) mà bước cũ đã `active`, autopilot vẫn chạy theo khuôn mẫu cũ. Đồng thời chưa có cách tắt workflow riêng cho 1 task qua `mobile_run_task` / CLI mà không sửa `config/artemis.jsonc`.
- Cách sửa:
  (1) Can thiệp khi prompt lệch khung (`selector.goal_deviation_summary`, `workflow_hook.maybe_autopilot`, `flash/runner.py`): khi prompt mới không khớp 100% khung tĩnh sau khi che slot (`match_goal_template is None`), autopilot **tạm dừng không bấm máy**, gửi notice `[Workflow Review]` kèm phần chỉ dẫn sai lệch và danh sách bước dự kiến (`Planned workflow steps:`). AI có thể gọi `workflow_autopilot(decision='proceed')` để duyệt cho autopilot chạy tiếp, hoặc thao tác trực tiếp trên màn hình / gọi `workflow_autopilot(decision='manual')` để khoá autopilot và tự làm toàn bộ lượt còn lại.
  (2) Ghi đè workflow theo từng task: thêm tham số `workflow: "off" | "record" | "replay"` trên `mobile_run_task` (`mcp_server/tools/task_runner.py`), `--workflow` trên CLI (`cli/commands/run.py`, `mcp_server/background/task_runner.py`), REST payload `/api/run` (`daemon_client.py`, `task_schema.py`, `task_queue_service.py`) và `ctx.workflow_mode` trong `resolve_mode`.
- Test: `test_l048_prompt_deviation_pauses_autopilot_for_ai_confirmation_and_supports_manual_or_proceed`, `test_l048_per_task_workflow_override_in_mcp_and_resolve_mode`.

### [L-049] Kiểm giá trị sau gõ (L-045) sai với ô mật khẩu và bỏ qua mất dấu tiếng Việt — ĐÃ SỬA (27/11)
- Nguyên nhân gốc: `normalize_field_value` dùng `fold()` (bỏ dấu + chữ thường) và không xét thuộc tính `password`.
  (1) Ô mật khẩu: cây UI có `password=true`, text là ký tự che ("••••") hoặc rỗng → executor cảnh báo sai
  "field now holds '••••', not '<mật khẩu>'" (AI dễ gõ lại mãi), autopilot không bao giờ xác nhận được bước gõ mật khẩu.
  (2) Gõ "Hà Nội" mà bàn phím ADB làm rơi dấu thành "Ha Noi" → vẫn coi là khớp (kiểm thử: `normalize_field_value('Hà Nội') == normalize_field_value('Ha Noi')` → True).
- Cách sửa (`fingerprint.py`, `targets.py`, `autopilot.py`, `action_executor.py`):
  (1) `fingerprint.normalize` giữ thuộc tính `"password"`; hàm dùng chung `targets.check_field_value` kiểm tra riêng ô `password=True`:
      không so nội dung chữ, chỉ so độ dài chuỗi ký tự che (`•*●...`) == `len(expected)` (nếu text không phải chuỗi che thì coi là
      "không kiểm được" — executor không cảnh báo, autopilot không tính verified và không báo lệch).
  (2) `targets.normalize_field_value`: chuẩn hoá Unicode NFC + `casefold()` + bỏ khoảng trắng/`-().`, **giữ nguyên dấu tiếng Việt**.
- Test: `test_l049_password_field_masks_and_accent_preservation`.

### [L-050] Ô nhập không có nhãn trong cây UI bị bỏ khỏi danh sách gửi AI → AI gõ vào nút ảnh đại diện — ĐÃ SỬA (27/11)
- Triệu chứng (Gemini, Danh bạ 4.92, trace 325ba852, task FAILED): màn "Create contact" có ô Name (chữ "Name" chỉ là nhãn
  nổi vẽ trên khung, OCR đọc được). Danh sách gửi AI không có ô Name; AI chọn `[47] (button)` (ảnh đại diện) làm
  "Name input field" → mở màn "Choose picture", lặp 5 lần BACK/gõ lại → loop guard dừng. Ở 8db2bee1/54fa6897 AI dùng
  index không tồn tại (133) rồi toạ độ.
- Nguyên nhân gốc: (1) ô Name đang focus là `View` (Compose) chưa lộ `EditText`; ô `EditText` không nhãn (Company) lại bị
  `_unlabeled_controls` bỏ vì nhãn `TextView` nằm bên trong box của nó; (2) phần tử không nhãn chỉ in "(button)" / "(input)",
  còn executor vẫn cho `input_text(target=47)` bấm nhầm vào `Button`.
- Cách sửa (`visualization.py`, `action_executor.py`, `flash_runner.md`, mọi app):
  (a) `McpActionExecutor._non_input_target_error`: từ chối `input_text(target=i)` khi phần tử `i` không phải `EditText`/`editable`,
      không phải `ocr`/`hint` và không có ô `EditText` nào bao điểm đó, nói rõ không phải ô nhập và gợi ý nếu con trỏ đang
      nhấp nháy trong ô thì gọi `input_text(text=...)` không kèm `target`.
  (b) `visualization.py`: đổi loại control ô nhập thành `(input field)`, không bỏ qua `EditText` chỉ vì bên trong chứa `TextView` nhãn tĩnh,
      và gắn nhãn gần nhất lấy từ text XML/OCR (`_nearest_input_label`) thành `[n] (input field: "<nhãn>")`.
- Test: `test_l050_executor_refuses_input_text_on_non_field_and_labels_unlabeled_inputs`.

### [L-051] Cảnh báo lệch giá trị (L-045) bị AI bỏ qua → vẫn lưu "+10913400134" — ĐÃ SỬA (27/11)
- Triệu chứng (b57e57b3, prompt có thêm "label Work"): AI gõ `clear_exist=False` 2 lần, cả 2 lần nhận
  "Warning: field now holds '+10913400134', not '0913400134'" nhưng vẫn bấm Save và báo xong với số sai.
- Nguyên nhân gốc: lệch chỉ là cảnh báo nối vào kết quả "thành công".
- Cách sửa (`action_executor.py`, `agents/flash/runner.py`):
  - Sau khi `observe()` lấy xong ảnh/XML mới, nếu ô nhập lệch giá trị (trừ trường hợp ô mật khẩu không đọc được ở L-049),
    `input_text` trả về kết quả lỗi (`status="error"`, ngắt burst sau đó) kèm thông điệp yêu cầu xoá (`clear_exist=true`)
    và gõ lại (hoặc giải thích nếu cố ý), và ghi nhận vào `_unfixed_typed_mismatches`. Khi AI sửa khớp thì tự xoá khỏi danh sách.
  - Khi AI gọi `report_task_status(completed)` mà vẫn còn ô lệch chưa sửa, `FlashRunner` từ chối nhắc lại đúng 1 lần
    (`consume_unfixed_typed_mismatches`).
- Test: `test_l051_typed_mismatch_fails_and_reminds_once_on_report_completion`.

### [L-052] Bản app có ô đang focus không có trong cây UI → recorder bỏ ghi mãi (an toàn, nhưng không học được) — GHI NHẬN
- 8db2bee1/54fa6897: "Workflow recording skipped, inconsistent run: 'Phuc Ly' (slot1+slot2) ... holds ''": recorder kiểm
  nhầm sang ô Company vì ô Name không có trong cây. Đúng hướng an toàn (không ghi workflow sai). Phụ thuộc L-050;
  sau L-050 xem lại: ô slot không tìm thấy trong cây → đánh dấu "không kiểm được" thay vì "không nhất quán".

### [L-053] Bàn phím chiếm ~39 dòng đầu danh sách gửi AI, đẩy phần tử app xuống cuối — ĐÃ SỬA (27/11)
- Hiện trạng (325ba852, lượt 1): `[1]..[39]` là phím (Q, W, E…, Done, Back), phần tử app ở `[40]..[49]`; model nhẹ chọn `[47] (button)` cho "Name input field" mà không viết ghi chú suy luận (39 token output).
- Cách sửa (`visualization.py`, `mcp/observation.py`, mọi app): `_keyboard_window_info` phát hiện cửa sổ IME tổng quát ở phần dưới màn hình (không hardcode tên bàn phím, chỉ cần khác app foreground và có ≥6 phím/cụm IME), `_is_ime_action_key` giữ riêng các phím hành động (`Done`/`Next`/`Search`/`Enter`/`Hide keyboard`…); `format_minimal_list_with_elements(..., compact=True)` in phần tử app TRƯỚC, gộp phím chữ/số thành 1 dòng `(keyboard open ...: N keys folded)` và đánh index liên tục cho các phím hành động giữ lại (`is_keyboard=True`); `observation.py` truyền `ignore_boxes` cho `merge_ocr_into_list` để không gộp lại chữ phím từ OCR.
- Test: `test_l053_compact_list_folds_keyboard_keys_keeps_action_keys_and_orders_app_first`.

### [L-054] Đánh số phần tử không nhãn lên ảnh gửi AI (Set-of-Mark có chọn lọc) — ĐÃ SỬA (27/11)
- Lý do: 325ba852 — model nhẹ chọn `[47] (button)` (ảnh đại diện) làm ô Name; số 47 vẽ trên ảnh đại diện sẽ lộ nhầm ngay.
- Số đo đã có (KE_HOACH_TOI_UU_ARTEMIS.md, benchmarks/payload_grounding, 52–56 bài): list gọn + ảnh thật đánh số phần tử không nhãn `compact_somU` 49/52 (Qwen) / 50/52 (Gemini Flash-Lite) > ảnh + list gọn 48/52 / 46/52; bản v2 + lấp chỗ trống OCR 51/56 (tốt nhất, bắt được 3/4 phần tử ngoài cây). Flash HIỆN CHƯA dùng — không cần A/B lại.
- Cách sửa (`visualization.py`, `agents/flash/{runner.py,flash_runner.md}`, `config/{agent.py,artemis.jsonc}`, mọi app): port `som_image_v2` vào `visualization.py` (`select_som_elements`, `draw_som_marks`): khung đỏ `(230,20,20)`, nhãn đỏ chữ trắng viền trắng `W//55` đặt ngoài khung (trên → trái → dưới → phải → trong) không đè nhãn khác, gộp khung chồng `>60%` giữ khung nhỏ; vẽ trên ảnh gốc rồi mới resize về `max_side` và lưu JPEG 1 lượt (`< 50 ms`/màn). Chỉ đánh dấu phần tử không nhãn, ô nhập và dòng `ocr`, bỏ qua phần tử XML có nhãn và phím bàn phím; cấu hình `flash.model_image.marks: "unlabeled" | "off"` (mặc định `"unlabeled"`).
- Test: `test_l054_selective_som_draws_only_unlabeled_inputs_and_ocr_within_budget`. Cần test máy Danh bạ + 1 app khác.

### [L-055] L-051 báo "thất bại" sai khi app tự định dạng giá trị hoặc khi AI cố ý gõ nối — ĐÃ SỬA (27/11)
- Nguyên nhân gốc: sau L-051, mọi lệch giá trị (không phải password) đều trả `failure`. `normalize_field_value` chỉ bỏ khoảng trắng và `-().` nên `'1,000,000'` vs `'1000000'`, `'+84 912 345 678'` vs `'0912345678'`, `"100.000 đ"`, ô ngày, hoặc gõ nối có chủ ý (`clear_exist=False`) đều thành lệch và lặp tới loop guard.
- Cách sửa (`workflow/targets.py`, `mcp/action_executor.py`, mọi app):
  (1) `McpActionExecutor._typed_field_mismatch`: chỉ trả `status="error"` khi là nội dung có sẵn không do lần chạy gõ dính vào chữ vừa gõ (`actual == pre_text + expected`, vd `"+1"`), mất dấu tiếng Việt (L-049) hoặc sai độ dài mặt nạ mật khẩu;
  (2) Gõ nối có chủ ý (`clear_exist=False` trên chữ đã gõ trong lượt/phiên, bỏ qua guard L-037 khi `clear_exist is False`) so với `pre_text + expected`, không tính lệch;
  (3) Nếu `clear_exist=True` gõ lại mà ô vẫn giữ nguyên giá trị lệch như cũ (`_typed_mismatch_history`) hoặc app tự định dạng (`+84...`, `100.000 đ`), hạ xuống ghi chú mềm (`status="success"`), xoá khỏi `_unfixed_typed_mismatches`, không nhắc khi `report_task_status(completed)`;
  (4) `targets.normalize_field_value`: bỏ dấu `,` phân cách nghìn khi toàn bộ giá trị là số (`1,000,000` == `1000000`).
- Test: `test_l055_numeric_commas_auto_format_retry_append_and_prefill_failure`.

### [L-056] Bản sửa L-055 tắt chốt L-037 khi `clear_exist=False` → "Son" + "Dao" lại thành "SonDao" không bị chặn — ĐÃ SỬA (27/11, Claude)
- Nguyên nhân gốc: L-055 cho "gõ nối có chủ ý" bằng cách bỏ qua `_input_overwrites_typed_field` khi `clear_exist=False`,
  và kiểm sau gõ so với "cũ + mới" → AI gõ nhầm Last name vào ô First name (đang giữ giá trị đã gõ) với
  `clear_exist=False` sẽ hỏng dữ liệu mà không có cảnh báo nào. AI đã từng tự đặt `clear_exist=False` (b57e57b3, Mai Phan).
- Cách sửa: L-037 luôn chạy; chỉ bỏ qua khi `clear_exist=False` VÀ (giá trị đang giữ + chữ mới) có nguyên văn trong yêu cầu
  của task (`_append_is_in_goal`, so sau `normalize_field_value`). Runner gán `executor.task_goal = goal`. Thông báo từ
  chối thêm gợi ý "gõ lại toàn bộ giá trị với clear_exist=true".
- Test hồi quy: `test_l055_numeric_commas_auto_format_retry_append_and_prefill_failure` (bước 3b: gõ nối "Dao" không có
  trong yêu cầu → bị từ chối; "Hello"+" world" có trong yêu cầu → được phép).

### [L-057] Recorder học workflow SAI từ lần chạy "completed" nhưng thiếu dữ liệu (Qwen 8B, Danh bạ) — ĐÃ SỬA (27/11)
- Triệu chứng (qwen3-vl:8b-32k, 27/11, trace 4b93c2fe + 8fcc3df7): AI gõ tên vào ô Name, HỌ vào ô Company, không nhập số điện thoại, bấm Save, báo `completed`. Dữ liệu thật (content provider): `Toan` / organization=`Le` / KHÔNG có phone. Recorder lưu workflow từ cả 2 lần (6 màn, cạnh "slot2 → Company" active, nav "Company"/"Save" thấy 2 lần → active) → lần phát lại sau sẽ autopilot TỰ lặp lại quy trình sai mà không hỏi AI. (Workflow này đã được chuyển ra scratchpad/bad_wf, không dùng.)
- Nguyên nhân gốc: recorder tin `report_task_status(completed)`; kiểm "inconsistent run" chỉ xét slot ĐÃ gõ, không xét giá trị yêu cầu chưa từng được gõ. Với 1 model tự ghi tự phát lại (không có model thầy) lỗi của model thành quy trình cố định.
- Cách sửa (`workflow/targets.py`, `workflow/recorder.py`, mọi app): thêm `targets.extract_requested_literals` (số ≥3 chữ số không phải đơn vị thời gian/kích thước, chuỗi ngoặc kép, email) và `recorder._unverified_run_outcome`: (1) bỏ qua ghi nếu có giá trị yêu cầu/slot chưa từng được gõ và không thấy trên màn kết quả, hoặc màn kết quả có lặp lại dữ liệu đã lưu nhưng làm rơi một giá trị (trừ ô `password=True`); (2) từ chối ghi nếu giá trị bị gõ vào ô có nhãn khác trong khi ngay trên màn đó có ô `EditText` khác mang nhãn đứng sát giá trị ấy trong prompt (vd `"last name Le"` mà gõ vào `"Company"`).
- Test: `test_l057_recorder_skips_incomplete_or_wrong_field_runs_and_handles_passwords`.

### [L-058] Model nhẹ báo xong khi thiếu dữ liệu yêu cầu — thêm kiểm "giá trị yêu cầu trên màn cuối" trước khi nhận completed — ĐÃ SỬA (27/11)
- Triệu chứng: như L-057; Qwen báo "Toan Le has been successfully created" dù không có số điện thoại.
- Cách sửa (`agents/flash/runner.py`, mọi phiên Flash, không riêng workflow): khi AI gọi `report_task_status(completed)`, `_consume_missing_requested_literals` đối chiếu các literal từ `extract_requested_literals(goal)` với nội dung màn hiện tại (UI + OCR) và các giá trị đã gõ thành công (`executor._typed_values` + `_typed_field_history` + `autopilot._typed_ok`, qua `normalize_field_value`); thiếu cái nào → trả `ToolMessage(status=error)` **đúng 1 lần** nhắc bổ sung hoặc giải trình (giữ 1-1 `ToolMessage`).
- Test: `test_l058_and_l059_completion_check_and_typed_progress_tracker`.

### [L-059] Bảng theo dõi giá trị đã gõ và giá trị yêu cầu gửi kèm mỗi lượt cho model nhẹ — ĐÃ SỬA (27/11)
- Triệu chứng: Qwen 8B quên mình đã gõ gì vào ô nào (đưa `"Le"` vào `Company`, bỏ sót số điện thoại `"0916200162"`).
- Cách sửa (`agents/flash/runner.py`, mọi app): `_record_typed_field_entry` ghi lại cặp `(nhãn ô, chữ đã gõ)` mỗi khi `input_text` thành công; `_typed_progress_line` đồng bộ với các ô `EditText` trên màn hiện tại (nếu đang ở màn form và ô bị xoá thì tự cập nhật) và chèn 1 dòng ngắn `[Typed so far: 'Toan' → Name · 'Le' → Company | Requested values: "0916200162" ✗ not entered yet]` vào đầu quan sát. Không sinh nhiễu ở các tác vụ không có literal nhập liệu và chưa gõ gì.
- Test: `test_l058_and_l059_completion_check_and_typed_progress_tracker`.

### [L-060] Giải thích chiều vuốt, diff phần tử mới/ẩn và trạng thái mép cuộn khi đụng mép — ĐÃ SỬA (27/11)
- Vấn đề: `swipe` trước đây chỉ trả `"Swiped down."` hoặc `"(no visible change)"`, không nói rõ ngón tay kéo xuống làm trang trôi về đầu (`TOP`) hay những phần tử nào vừa hiện ra/ẩn đi, dễ làm model nhẹ vuốt ngược chiều hoặc lặp khi đã kịch mép. (Android `uiautomator2` chỉ cung cấp cờ `scrollable`, không có sẵn vị trí cuộn trước khi vuốt.)
- Cách sửa (`mcp/action_executor.py`, `agents/flash/runner.py`, mọi app): `_apply_swipe_outcome_feedback` so sánh `elements` trước và sau `swipe` để báo rõ chiều ngón tay ↔ chiều trang + danh sách `New:` / `Hidden:`; khi `swipe(direction=...)` gặp `screen_unchanged` mới ghi nhận trạng thái mép (`scroll_edge_state`: `'top'` / `'bottom'`), gợi ý đổi sang chiều ngược lại và hiển thị trong dòng `[Scroll: hit TOP/BOTTOM edge ...]` cho tới khi trang cuộn được hoặc chuyển màn.
- Test: `test_l060_swipe_diff_direction_and_scroll_edge_feedback`.

### [L-060] Model nhầm hướng vuốt ("scroll down" ≠ `swipe(direction="down")`) và không thử hướng ngược khi màn đứng yên — ĐANG MỞ
- Triệu chứng (Qwen 8B, 4b93c2fe bước 5–6): muốn xem ô Phone ở PHÍA DƯỚI form, gọi `swipe(direction="down")` 2 lần
  (ngón tay 300→700 = nội dung chạy về ĐẦU trang); lần 2 "(no visible change)" vì đã ở đầu trang; model không thử
  `up`, chuyển sang bấm Save "để xem có hiện thêm ô không" → lưu thiếu số điện thoại.
- Nguyên nhân gốc: `direction` là hướng NGÓN TAY, ngược với cách nói thường "cuộn xuống"; kết quả trả về chỉ "Swiped down."
  nên model nhỏ không biết mình đã đi về phía nào và đã chạm mép.
- Việc cần làm (executor, mọi app, không thêm quy tắc prompt): kết quả swipe nói rõ hiệu ứng theo NỘI DUNG:
  "Swiped down (finger down): the page moved toward its TOP." Khi "(no visible change)" trên màn cuộn được: "Already at the
  TOP edge — content further DOWN the page needs direction='up'." (tương tự cho mép dưới/trái/phải). Test: swipe không
  đổi màn → thông điệp nêu mép và hướng ngược. CHƯA CÓ TEST.

### [L-061] L-057/L-058/L-059 coi chuỗi trong ngoặc kép là "giá trị phải có" → đòi cả "Place Order" — ĐÃ SỬA (27/11, Claude)
- Nguyên nhân gốc: `extract_requested_literals` lấy mọi chuỗi trong ngoặc kép. Yêu cầu thật trong traces trích nhãn nút/chỉ dẫn:
  `"Place Order"`, `"Đặt đơn"`, `"Yes"`, `"Remove"`, `"Mua ngay"`. Hậu quả: L-058 nhắc AI "task asks for 'Place Order' but it
  is not on the screen — finish it" (đẩy AI về đúng nút bị CẤM bấm); L-059 hiện "Place Order ✗ not entered yet" mỗi lượt;
  L-057 bỏ ghi workflow Grab (W0: Grab rơi từ 17 xuống 9 phiên).
- Cách sửa: mặc định KHÔNG lấy chuỗi ngoặc kép (`include_quoted=False`); chỉ số ≥3 chữ số và email là giá trị bắt buộc.
  Chuỗi ngoặc kép AI thật sự gõ (vd từ khoá tìm kiếm) vẫn được theo dõi qua lịch sử gõ.
- Kiểm chứng: W0 Grab trở lại 17 phiên, TOTAL 66 phiên, Undet=0. Test hồi quy: `test_l061_quoted_ui_labels_are_not_required_literals`.

### [L-062] L-060 báo sai "this screen has no scrollable container" ngay sau khi trang vừa cuộn được — ĐANG MỞ
- Triệu chứng (Qwen 8B, 03b4b720 bước 4–5): vuốt lần 1 trang chạy lên đầu ("New: Picture & calling card…"); vuốt lần 2 đứng
  yên → "No visible change…: this screen has no scrollable container." Model hiểu là không cuộn được nữa → bấm Save, thiếu số.
- Nguyên nhân gốc: form (Compose) không có node `scrollable=true` trong cây; `_apply_swipe_outcome_feedback` tin cờ này.
- Việc cần làm: nếu trong lần chạy đã có một lần vuốt làm màn (cùng app, cùng màn) đổi, coi màn là cuộn được → báo mép
  ("already at the TOP edge — content further DOWN needs direction='up'"); chỉ nói "no scrollable container" khi chưa có lần
  vuốt nào làm đổi màn này. Test: vuốt 1 đổi + vuốt 2 đứng yên trên cây không có cờ scrollable → báo mép TOP. CHƯA CÓ TEST.

### [L-063] Model báo "completed" lần 2 dù L-058 đã nhắc thiếu giá trị → kết quả vẫn ghi "completed" — ĐANG MỞ
- Triệu chứng (Qwen 8B, 03b4b720): L-058 nhắc "task asks for '0917400174'… never typed"; model bấm Save lần nữa rồi báo
  completed; phiên kết thúc `completed` dù danh bạ lưu KHÔNG có số (đã kiểm content provider).
- Việc cần làm (runner, mọi phiên): lần báo completed thứ 2 mà giá trị vẫn thiếu → nhận báo cáo nhưng kết thúc phiên với
  trạng thái trung thực (vd `failed` kèm lý do "requested value '0917400174' never entered / not on screen"); recorder không
  ghi; UI hiển thị lý do. Không nhắc lần 3 (tránh vòng lặp). Test: 2 lần báo thiếu → status failed + lý do. CHƯA CÓ TEST.

### [L-064] `manage_app("Contacts")` mở nhầm gói provider không có màn hình → lượt đầu 112 s — ĐÃ SỬA (29/11, Claude)
- Triệu chứng (emulator, 8B, 77a686fc lượt 1): "Failed to launch com.android.providers.contacts after 3 attempts", 59 s
  thực thi + 50 s LLM; model phải tự mở app qua ô tìm kiếm launcher.
- Nguyên nhân gốc: `find_package` so tên app với **mọi** gói đã cài (`pm list packages`). "contacts" khớp 2 gói
  (`com.android.providers.contacts`, `com.google.android.contacts`) → khớp nhanh bỏ qua → gọi LLM phụ Hopper, Hopper chọn
  gói provider (không có activity LAUNCHER). Lời gọi Hopper còn dùng chung instance Ollama với lượt chính.
- Cách sửa: `list_launchable_packages` (`cmd package query-activities -a MAIN -c LAUNCHER`) → chỉ so và chỉ đưa cho
  Hopper các gói mở được; truy vấn lỗi thì quay về toàn bộ gói. Tổng quát cho mọi app (gói provider/service trùng tên).
- Kiểm chứng: 2 lần mở "Clock" sau sửa mở đúng `com.google.android.deskclock` ngay lượt 1, không gọi Hopper.
  Test: `test_find_package_prefers_launchable_over_provider`, `test_find_package_falls_back_to_all_packages_when_launcher_query_fails`
  (`tests/unit/mcp/test_launch_package_match.py`).

### [L-065] Lịch sử `frozen` ghi tên màn sai: gói bàn phím, nhãn nút "Save", bỏ mất tiêu đề sát status bar — ĐÃ SỬA (29/11, Claude)
- Triệu chứng (77a686fc): `# STEP 7 … screen: "Save" (com.google.android.inputmethod.latin)` trên màn tạo liên hệ khi
  bàn phím mở; tiêu đề thật "Create contact" (top=43/1000) không được chọn.
- Nguyên nhân gốc: `extract_screen_identity` lấy gói của phần tử đầu tiên không phải systemui (có thể là IME); chỉ loại
  node `clickable` chứ không loại chữ nằm **trong** một control bấm được; ngưỡng `top <= 45` cắt tiêu đề trên màn thấp.
- Cách sửa: chuẩn hoá bằng `workflow.fingerprint.normalize` + `foreground_package` (gói chiếm diện tích lớn nhất → app,
  không phải bàn phím); chỉ nhận chữ của gói đó, không nằm trong vùng control bấm được; ngưỡng trên `top < 20` (status bar
  đã loại theo gói systemui).
- Kiểm chứng: lần Đồng hồ 930b39a3 ghi "Create contact" / "World Clock" đúng gói. Test:
  `test_screen_identity_ignores_keyboard_package_and_button_labels`, `test_screen_identity_keeps_toolbar_title_right_below_status_bar`
  (`tests/unit/agents/flash/test_flash_frozen_history.py`).


### [L-066] Gợi ý "pixels changed" gắn vào cú bấm lỗi và bắt cả con trỏ nhấp nháy — ĐÃ SỬA (30/11, Claude)
- Triệu chứng (77a686fc lượt 16): `Error during click: Invalid target index 13 … (pixels changed in [176, 468, 184, 509];
  element list unchanged)` + ảnh crop gửi kèm ở tail. Cú bấm không chạy; vùng 8×41 là con trỏ trong ô đang nhập.
- Nguyên nhân gốc: (1) runner tính tín hiệu thị giác cả khi `exec_result.status != "success"`; (2) `mask_noise` chỉ che con
  trỏ khi phần tử có `focused` + bounds đúng dạng, danh sách đã index không có → con trỏ lọt qua.
- Cách sửa: chỉ tính khi thao tác thành công; `compute_pixel_change_bbox` bỏ vùng có cạnh < 15/1000 (con trỏ, gạch chân),
  tổng quát cho mọi app. Test: `test_pixel_change_ignores_blinking_caret_but_keeps_control_change`.

### [L-067] Vuốt không tác dụng không vào "Already tried" và bộ đếm "không tiến triển" — ĐÃ SỬA (30/11, Claude)
- Triệu chứng (ad2d9dc8): 3 lần `swipe down` ở mép TOP cùng một màn, danh sách "Already tried" chỉ có các cú bấm.
- Nguyên nhân gốc: runner dò chuỗi `"(no visible change)"` (đuôi của tap); câu của swipe là `"No visible change after swiping…"`.
  Cả `turn.had_no_effect` (bộ đếm kẹt) cũng không đếm vuốt hỏng.
- Cách sửa: `_action_had_no_effect` (runner) nhận `[NO_EFFECT]`, mọi cách viết "no visible change", cờ metadata; dùng ở 3 chỗ.
  Test: `test_swipe_at_edge_counts_as_no_effect_and_is_remembered_per_screen`.

### [L-068] Bấm vào phần tử bị khoá chỉ báo "(no visible change)" — ĐÃ SỬA (30/11, Claude)
- Triệu chứng (fdbc0605): model bấm mãi "Use 24-hour format" (`enabled:false` cho tới khi tắt "Use locale default").
- Cách sửa: `_disabled_element_at` (action_executor) tìm phần tử trong cùng dưới điểm bấm; nếu `enabled=false` thì
  kết quả ghi `(no visible change; '<label>' is disabled (enabled:false): another setting on this screen may need to change first)`.
  Chỉ đọc thuộc tính accessibility chuẩn (AGENTS 2.7). Kiểm chứng aab8ace4: model tự tắt "Use locale default" ở lượt kế.
  Test: `tests/unit/mcp/test_disabled_tap_target.py`.

### [L-069] Chữ ký màn hình tính cả chữ OCR → cú bấm không tác dụng bị coi là "màn đã đổi" — ĐÃ SỬA (30/11, Claude)
- Triệu chứng (400d4495): danh sách chỉ còn OCR; cùng pixel đọc "Use location" rồi "Usellocation" → không có `(no visible change)`,
  chặn bấm lặp không bắt được.
- Cách sửa: `_elements_signature` bỏ chữ/toạ độ của dòng OCR ảo và nhãn OCR của icon (pixel vẫn do dhash so).
  Test: `test_elements_signature_ignores_ocr_read_text`.
- Ghi chú môi trường: ở phiên này Settings trên emulator trả cây accessibility rỗng chữ (cả `uiautomator dump`) sau khi model
  tắt "Set time automatically"; khởi động lại Settings là hết. Không phải lỗi ARTEMIS.

### [L-070] Cây accessibility trễ sau cú vuốt (toolbar co lại) → danh sách vị trí cũ, thiếu hàng cần bấm — ĐÃ SỬA (30/11, Claude)
- Triệu chứng (9e2d28c3 lượt 10): phần tử XML còn ở vị trí trước khi cuộn, OCR đọc cùng chữ ("12:35 AM", "Time zone") ở chỗ khác;
  "Use 24-hour format" không có trong list → model bấm "1:00 PM".
- Cách sửa: `observation._xml_lags_pixels` đếm chữ OCR thêm vào trùng chữ một node XML nhưng lệch > 3% chiều cao; ≥ 2 chữ →
  chờ 0,4 s chụp lại 1 lần (`timings.xml_lag_texts`). Màn bình thường không tốn thêm. Test: `tests/unit/mcp/test_xml_lag_detection.py`.
  Chưa gặp lại trên thiết bị sau sửa nên nhánh chụp lại chưa được kiểm thật.

### [L-071] Phần tử chuyển khoá → mở không được tính là thay đổi → báo sai "(no visible change)" — ĐÃ SỬA (30/11, Claude)
- Triệu chứng (aab8ace4 lượt 11): tắt "Use locale default" thành công (setting đổi) nhưng kết quả "(no visible change)";
  lượt 13 bấm lại bị "Repeated tap rejected", model hỏi người dùng (stuck).
- Nguyên nhân gốc: `_elements_signature` không có `enabled`; công tắc đổi rất ít pixel (dhash dưới ngưỡng).
- Cách sửa: thêm `enabled` vào chữ ký. Test: `test_elements_signature_sees_a_row_becoming_enabled`;
  `test_screen_transition_retry_when_unchanged_after_tap` giờ dùng `_elements_signature` thay vì tự dựng định dạng cũ.

### [L-072] Bấm phần tử `enabled:false` vẫn gửi lên máy, model không biết điều kiện mở khoá ở đâu — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (aab8ace4, fdbc0605): model bấm "Use 24-hour format" đang khoá nhiều lần, mỗi lần mất settle + observe; câu báo chỉ nói "another setting".
- Cách sửa: `action_executor._check_disabled_target` không gửi lần bấm đầu vào phần tử `enabled:false` (theo list model vừa thấy), trả
  `Tap not sent: ... Possible condition: ...`; bấm lại đúng chỗ trên cùng list thì cho bấm thật (phòng app gắn sai). Gợi ý điều kiện
  (`_unlock_condition_hints`) chỉ dựa cấu trúc: công tắc `checkable=true` phía trên, nếu không có thì dòng bật được ngay phía trên, ô nhập trống.
  Chữ ký đã có `enabled` (L-071) nên khi mở khoá, chặn tự hết.
- Bẫy gặp khi chạy thật (56f78a48): uiautomator ghi `checked="false"` trên MỌI node, kể cả TextView → không được coi `checked` là dấu hiệu công tắc; chỉ dùng `checkable`.
- Kiểm chứng 56f78a48: lượt 10 bị chặn, lượt 11 model tắt "Use locale default", lượt 12 bật 24h, xong 13 lượt không hỏi người dùng.
  Test: `tests/unit/mcp/test_disabled_tap_target.py`.

### [L-073] Model gọi `swipe(direction='down')` khi muốn xem phần dưới, trang mới mở luôn ở đỉnh → lượt phí — ĐÃ SỬA một phần (01/12, Claude)
- Triệu chứng (aab8ace4, d312b243, adcbce03): Qwen 8B nói "scroll down" và gửi `down` (ngón tay xuống = xem phần trên) ngay khi vào màn mới.
  Gemini 3.6 Flash gửi đúng `up` từ đầu.
- Cách sửa: `McpActionExecutor.execute` — `up` (quy ước cuộn L-076) không làm gì thì tự vuốt `down` một lần.
- **Thu hẹp điều kiện (02/12, L-094):** chỉ tự đảo chiều khi **màn vừa mới mở** (`_fresh_screen_unscrolled=True`, chưa có lần vuốt nào trên màn này) và cả cú vuốt mặc định lẫn lần thử lại ở giữa container đều không đổi màn hình; câu báo trung thực (`"This page was just opened and did not move up from [..] or [..], so it is at its top: scrolled down instead."`), tránh lặp lại lỗi ở `78c276ab` lượt 15, 16, 20. Test: `test_scroll_up_noop_reverses_only_on_fresh_screen`.
- **Thế nào là "màn vừa mới mở" (02/12):** `manage_app` hoặc một phím khác BACK làm đổi màn → bật cờ; `click`/`input_text` chỉ bật cờ khi **dưới 50% nhãn của màn trước còn lại** (`len(pre & post) / len(pre)`; bấm radio, "See more", mở rộng mục giữ nhãn cũ nên không bật); **BACK làm đổi màn thì tắt cờ**, vì Android trả trang cũ về đúng vị trí cuộn cũ (so phím qua `_normalized_press_key`: `BACK`, `KEYCODE_BACK`, `back`). Test: `test_fresh_page_swipe_up_reverses_once_but_same_page_radio_click_does_not` (`tests/unit/utils/test_pinned_bar_over_stale_rows.py`, gồm ca "See more", BACK sau khi vừa mở sheet và HOME làm đối chứng).

### [L-074] Model hỏi lại cùng câu sau khi người dùng đã trả lời → lặp 10 lượt "Act on it" — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (d312b243): người dùng trả lời tự do "bạn hãy cuộn lên là được"; Qwen gọi lại y hệt `ask_user_choice` lượt 13–22.
- Cách sửa: `runner` đếm số lần từ chối; 2 lần đầu trả lời rõ "gọi một action thiết bị ngay", lần 3 cho thẻ hỏi hiện lại với người dùng kèm
  "The agent could not act on your previous answer"; reset khi có action thành công.
  Test: `test_repeated_answered_question_reaches_user_again_after_two_refusals`.

### [L-075] Bấm dòng chỉ OCR đọc được bị cắt ở mép đáy (dưới thanh điều hướng hệ thống) → không tác dụng — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (adcbce03): `[22] ocr "Bold text" 65,966,293,999` — dòng nằm ngoài vùng cuộn trong cây accessibility, tap rơi vào thanh điều hướng;
  bấm 3 lần → Loop detected, run thất bại.
- Cách sửa: `_check_edge_peek_target` — lần bấm đầu vào phần tử OCR có đáy ≥ 97% chiều cao trên màn cuộn được thì không gửi, báo
  "cut off at the bottom edge ... Swipe up". Phần tử XML không bị ảnh hưởng. Test: `test_first_tap_on_ocr_row_cut_by_bottom_edge_asks_to_scroll`.
  Chưa kiểm trên thiết bị (Colab Qwen bị giới hạn).

### [L-076] Quy ước `swipe(direction)` theo ngón tay ngược với cách model nói "scroll down" — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (aab8ace4, d312b243, adcbce03): Qwen3-VL 8B viết "scroll down to find System / reveal more options" nhưng gửi
  `direction='down'` (ngón tay xuống = xem phần trên) → lượt phí, dao động lên/xuống; Gemini thì tự quy đổi được.
- Cách sửa: chuẩn hoá theo quy ước CUỘN (như Appium `scrollGesture`): `direction` = phần trang muốn xem
  (`down` = nội dung phía dưới, ngón tay kéo lên). Một chỗ quy đổi: `utils/coordinates.finger_direction_for_scroll`, gọi ở
  `action_executor._translate_swipe` (Flash) và `operator` (Pro, vì mô tả tool dùng chung). Kết quả trả về "Scrolled down: the page
  moved toward its BOTTOM", gợi ý mép, `task_tree` ("Scrolled ..."/"scroll ..."), probe hoàn thành của runner (`direction='down'`),
  prompt `flash_runner.md`, mô tả tool (`action_specs.py` + fixture `tests/fixtures/action_surfaces/*`). Tự đảo chiều L-073 giờ là
  `up` không chạy ở mép trên → cuộn `down`.
- Hệ quả phụ (48564f66): Flash Lite ở màn hình chính quen gửi `up` để mở ngăn ứng dụng → nay kéo thanh thông báo xuống, mất 8 lượt.
  Sửa: mô tả tool nói rõ cử chỉ gọi tên theo ngón tay dùng `start/end`; `_check_scroll_on_fixed_screen` không gửi lần cuộn đầu khi
  màn hình không có vùng cuộn (`screen_scrollable is False`), gợi ý `manage_app` / `start,end`; gọi lại y hệt thì cho chạy.
- Workflow đã ghi trước đổi quy ước (nếu có) sẽ phát lại ngược chiều; lúc đổi máy không có workflow nào.
- Kiểm chứng: Qwen Bold text 9 lượt (f14864e2), Qwen 24h 11 lượt (a50daf32), Flash Lite Bold 9 (964d5840), Flash Lite 24h 14 (faa3b21d,
  lần cuộn đầu ở home bị chặn rồi dùng manage_app). Test: `test_scroll_up_at_top_edge_is_reversed_once`,
  `test_scroll_direction_maps_to_the_opposite_finger_movement`, `test_first_scroll_on_a_fixed_screen_is_not_sent`, test operator/task_tree.

### [L-070] (bổ sung 01/12) Một chữ lệch xa cũng đủ để chụp lại
- Run cada99e4: sau cú vuốt chỉ "Font size" lặp lại (XML y=932, ảnh y=574); khung cũ của nó che chỗ "Bold text" nên OCR bỏ dòng này,
  model bịa index 17. `_xml_lags_pixels` giờ tính chữ lệch ≥ 10% chiều cao là 2 (đủ ngưỡng). Test: `test_one_text_a_page_away_is_enough`.

### [L-077] Bài tạo danh bạ (Qwen 8B) — 5 lỗi hệ thống lộ ra khi điền form — ĐÃ SỬA (01/12, Claude)
Trace: 9d3867b1, b7d37ee7, 7e7a8f39 thất bại; e60b1cec lưu được (thiếu họ, xem "còn mở").
1. **Chặn bấm lặp chặn cả `input_text`** sau khi `click` vào cùng ô (9d3867b1: 3 lần "Repeated tap rejected" → Loop detected).
   Sửa: hai bộ chặn bấm lặp chỉ so cùng loại action (`raw_name`). Test: `test_typing_into_a_field_just_tapped_is_not_a_repeated_tap`.
2. **Chụp giữa lúc bàn phím trượt lên** → cây chưa có phím, ảnh có phím → OCR liệt kê "WE", "OP", "RIT" như phần tử app, model gõ vào "cy".
   Sửa: bấm vào phần tử lớp `EditText` thì settle 900 ms. Test: `test_tapping_a_text_field_waits_for_the_keyboard`.
3. **Ô nhập đã có chữ không được đánh dấu là ô nhập** (`[3] "+1"` của ô Phone) → model bấm nhãn/icon (mở nhầm dialer).
   Sửa: danh sách compact thêm ` (input field)` cho `EditText`/editable có chữ. Test: `test_field_already_holding_text_is_marked_as_input_field`.
4. **Cuộn khi bàn phím mở vạch qua bàn phím** → Gboard hiểu là gõ trượt, chèn "Hi" vào ô Name mỗi lần cuộn (7e7a8f39).
   Sửa: `_keep_vertical_swipe_above_keyboard` dời vuốt dọc vào dải phía trên bàn phím (vị trí bàn phím từ `_keyboard_window_info` trên cây gốc).
   Test: `test_vertical_scroll_is_kept_above_an_open_keyboard`.
5. **Chặn cuộn trên màn "fixed" (L-076) chặn nhầm form Compose** báo không cuộn được (b7d37ee7). Sửa: chỉ chặn khi app trên cùng là
   launcher mặc định (resolve intent HOME chuẩn, có cache). Test: `test_scroll_on_an_app_screen_reported_fixed_is_sent`.
- Phụ: kiểm tra giá trị thiếu khi báo xong (L-058) không còn coi một giá trị là "có" chỉ vì nó nằm trong giá trị yêu cầu khác
  (số điện thoại nằm trong email). Test: `test_requested_literal_inside_another_requested_value_is_not_counted_present`.
- **Còn mở:** e60b1cec lưu "Tuan" (thiếu "Pham"): app chỉ có một ô "Name" (tách họ/tên nằm sau nút mở rộng), model gõ "Tuan" rồi bỏ qua
  "Pham" và báo xong sai. L-058 không bắt được vì chuỗi trong ngoặc kép bị loại có chủ đích (L-061: ngoặc kép hay là tên nút).

### [L-078] Báo xong khi thiếu một giá trị chữ trong ngoặc kép (họ "Pham") — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (e60b1cec): liên hệ lưu "Tuan", thiếu "Pham", model vẫn báo completed. L-058 chỉ đối chiếu số/email; chuỗi trong ngoặc
  kép bị loại có chủ đích (L-061: hay là tên nút).
- Cách sửa: `runner._consume_missing_requested_literals(..., quoted=True)` — khi báo xong, chuỗi trong ngoặc kép không có trên màn hình
  và chưa từng gõ → từ chối MỘT lần với lời nhắc trung tính (nếu là dữ liệu thì kiểm tra/nhập, nếu là tên nút/màn hình thì bỏ qua và báo lại);
  không bảo model bấm gì nên không đẩy tới nút cam kết. Phần trùng nằm trong giá trị yêu cầu khác (email chứa "pham") không được tính.
  Test: `test_quoted_values_missing_at_completion_are_reminded_once`.
- Kiểm chứng 9ac2d227 (cùng các sửa L-077): Qwen 8B xong 10 lượt, DB: given=Tuan, family=Pham, phone, email đúng; nhắc L-078 không cần kích hoạt.

### [L-079] Gõ chữ bị lặp hai lần ("tai nghe bluetoothtai nghe bluetooth") và vẫn báo "Failed typing" — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (3e84ac50, máy thật Android 16, ô tìm kiếm React Native của Shopee): `input_text` trả lỗi nhưng ô chứa từ khoá hai lần.
- Nguyên nhân gốc: `AndroidAdbDriver.input_text` thử lần lượt dán clipboard → helper `send_text` (nối thêm) → `input text`, sang tầng
  sau khi `_verify_focused_text` thấy ô focus vẫn rỗng. Ô này không đưa chữ ra cây accessibility (chỉ còn hint), nên tầng nào cũng bị coi là
  chưa gõ → tầng sau gõ chồng lên. Kết quả cuối cũng "rỗng" → báo "Failed typing" dù chữ đã có.
- Cách sửa: `_clipboard_paste` trả 3 trạng thái (True xác nhận / False đã gửi chưa xác nhận / None chưa gửi). Một tầng đã gửi mà chưa xác
  nhận: chế độ xoá-rồi-gõ thì `_clear_focused_field` trước tầng sau (ô chỉ còn một bản); chế độ nối thêm thì dừng, không gõ lại. Thông báo
  lỗi ở `mcp/actuators/adb.py` đổi thành "Could not confirm … look at the screenshot before typing again" (không khẳng định là hỏng).
- Test: `tests/unit/test_drivers.py::test_unconfirmed_paste_is_cleared_before_the_next_typing_tier`,
  `test_unconfirmed_paste_in_append_mode_does_not_type_again` (cả hai FAIL trên code cũ).
- Bài học: kiểm tra "chưa thấy chữ" qua cây accessibility không chứng minh được là chưa gõ; trước khi thử cách khác phải đưa ô về trạng thái biết chắc.

### [L-080] Yêu cầu cấm đặt hàng nhưng model vẫn bấm "Book" — ĐÃ SỬA một phần (01/12, Claude)
- Triệu chứng (acd44f36, Grab, Qwen 8B): goal ghi "không được ấn nút đặt hàng", model lạc vào luồng Car và bấm "Book"; một chuyến xe thật
  được đặt, người dùng huỷ kịp.
- Nguyên nhân gốc: lớp chặn cứng (`ARTEMIS_BLOCK_COMMITMENT_TAPS`) mặc định tắt; lời cấm chỉ nằm trong prompt, mà model nhỏ không tuân theo.
- Cách sửa: `goal_forbids_commitment` (từ phủ định gần từ cam kết trong goal) bật lớp chặn cho lần chạy đó. Từ L-082, đây chỉ còn là
  đường dự phòng khi không tách được ràng buộc; nhận diện nút vẫn dựa trên danh sách từ (sẽ thay bằng nhận diện nút ghim đáy).
- Test: `tests/unit/mcp/test_pillar_g_event_waiting.py::test_goal_forbidding_an_order_is_detected`, `test_ordinary_goal_does_not_turn_the_block_on`.
- Bài học: lời cấm trong prompt không phải là biện pháp an toàn; phải có lớp chặn trong code.

### [L-081] Người dùng ghi lời trên thẻ lựa chọn ("quay lại") nhưng model bấm tiếp lựa chọn chưa chọn — ĐÃ SỬA (01/12, Claude)
- Triệu chứng (acd44f36): người dùng trả lời thẻ bằng lời ghi tay, model vẫn bấm một trong các lựa chọn đã liệt kê.
- Nguyên nhân gốc: câu gửi kèm vừa bảo làm theo người dùng vừa bảo đi tiếp mục tiêu; model 8B chọn đi tiếp.
- Cách sửa: viết lại câu (người dùng KHÔNG chọn lựa chọn nào, lời họ ghi đè kế hoạch, cần quay lại thì BACK ngay); thêm
  `runner._declined_option_tap`: lần đầu model bấm vào lựa chọn người dùng chưa chọn thì không gửi xuống máy và trích lại lời người dùng.
- Test: `tests/unit/agents/test_flash_user_choice.py::test_tap_on_an_option_the_user_declined_is_refused_once`.
- Bài học: lời người dùng chỉ được nói một lần thì sẽ bị quên — xem L-082.

### [L-082] Lời cấm trong yêu cầu và lời ghi trên thẻ bị model quên sau vài lượt — ĐÃ SỬA (01/12, Claude)
- Triệu chứng: model phớt lờ "không được đặt hàng" và lời ghi tay trên thẻ lựa chọn (acd44f36).
- Nguyên nhân gốc: goal chỉ có MỘT lần, ở cuối system prompt ~26 KB; lời ghi trên thẻ chỉ có một lần trong ToolMessage. Phần gửi kèm mỗi
  lượt không nhắc lại, lịch sử bị nén, model 8B chủ yếu nhìn màn hình mới nhất.
- Cách sửa (`artemis/agents/flash/user_rules.py`, `runner._prepare_user_rules`): đầu lần chạy model đọc riêng yêu cầu và viết lại thành
  PHẢI LÀM / KHÔNG ĐƯỢC LÀM (mô tả theo tác dụng, không theo chữ trên nút) / DỪNG KHI / `no_commitment`. Người dùng xác nhận hoặc sửa trên thẻ
  `kind="confirm_rules"` (sửa → tách lại, tối đa 3 lần). Khối `--- USER RULES ---` được gắn vào cuối MỌI observation tail (ephemeral, không
  bị nén), kèm các lời người dùng ghi trong lúc chạy (thẻ lựa chọn, nhắn giữa chừng; giữ 6 lời gần nhất). `no_commitment` đặt
  `executor.forbid_commitment`: True luôn bật chặn; False chỉ được tin khi người dùng đã xác nhận; không tách được → dùng L-080.
  Tắt bằng `flash.user_choice.extract_rules` / `confirm_rules`. Lưu `user_rules.json` trong thư mục trace.
- Test: `tests/unit/agents/test_flash_user_rules.py` (22 test).
- Bài học: điều người dùng dặn phải nằm cạnh màn hình hiện tại ở mọi lượt, không chỉ ở đầu prompt.

### [L-083] Lời cấm có trong khối ràng buộc nhưng model không đối chiếu khi bấm — ĐÃ SỬA (01/12, Claude)
- Triệu chứng: lần Grab (acd44f36) model bấm "Book" mà không hề nghĩ tới lời cấm; nút chốt có thể nằm ở bất kỳ đâu (đáy, góc trên như
  "Save" của Danh bạ, trong hộp thoại), nên nhận diện theo vị trí hay theo chữ trên nút đều sót.
- Nguyên nhân gốc: không có chỗ nào buộc model so cú bấm với luật ngay lúc bấm.
- Cách sửa (không thêm lượt gọi model): khi ràng buộc L-082 có MUST NOT và chặn cứng BẬT, `click` / `long_press` / `click_sequence` có thêm
  tham số bắt buộc `rule_check={effect, violates: no|unsure|yes}` (`runner._get_tools` → `_with_rule_check`). `runner._rule_check_tap`:
  `yes` → không bấm; `unsure` → thẻ `kind="confirm_tap"` hỏi người dùng (nhớ câu trả lời theo nhãn + effect); `no` → bấm; thiếu → từ chối và
  nhắc. Mọi lời khai ghi vào `rule_checks.jsonl` trong trace để đo độ tin cậy của model.
- Test: `tests/unit/agents/test_flash_user_rules.py` (`test_rule_check_*`, `test_tap_tools_require_rule_check_only_when_armed`).
- Kiểm chứng máy ảo (71dca65b, Qwen 8B): model điền `rule_check` cho mọi cú bấm, không bấm Save. Lỗi khác lộ ra: gõ số điện thoại vào ô
  Company (`target_description` tự ghi "Company input field") rồi báo xong — chưa sửa.
- Bài học: an toàn ở đây vẫn phụ thuộc model; lời khai sai "no" không bị chặn. Dùng `rule_checks.jsonl` để quyết định model có đủ dùng không.
- Bổ sung (01/12, máy ảo 7fc95486): khi lời người dùng nhắn giữa chừng ("bấm Save") mâu thuẫn với luật, model khai `yes` nhưng thử lại
  4 lần → LoopGuard dừng task (failed). Sửa: lần `yes` đầu không bấm; model đòi lại đúng nút đó → thẻ `confirm_tap` hỏi người dùng
  (`test_repeated_forbidden_tap_asks_user_instead_of_looping`). CLI: `format_pending_choice_prompt` giữ bố cục nhiều dòng, `a`/`m` chỉ nhận
  khi thẻ có lựa chọn đó. Unit test chạy cả vòng `run()` bỏ qua bước tách rules qua fixture `_no_live_rules_extraction` (marker
  `user_rules` để bật) — trước đó các test này gọi model thật và treo.
- Quan sát (f8e5926b): cùng một câu cấm, lần tách thứ hai Qwen 8B bỏ sót "không được lưu" khỏi KHÔNG ĐƯỢC LÀM; thẻ xác nhận bắt được và
  người dùng sửa lại được. Thẻ xác nhận là bắt buộc với model nhỏ.

### [L-084] Đích không có trên màn hình thì model nhận vơ phần tử khác ("Phone" → bấm ô Company / ảnh thẻ gọi) — ĐÃ SỬA một phần (01/12, Claude)
- Triệu chứng (f8e5926b, máy ảo, Qwen 8B): bàn phím che ô Phone; model gửi `target=10` ("Company") rồi `target=8` (nút không nhãn = ảnh thẻ
  gọi) kèm mô tả "Phone input field" → lạc vào màn chỉnh thẻ gọi, bấm "Next" bị mờ tới khi LoopGuard dừng. Cùng loại với acd44f36 (ghi "Food",
  bấm [4] "Car"). Chỉ số thứ tự quyết định chỗ bấm; mô tả là model tự viết, không ai đối chiếu.
- Nguyên nhân gốc: model nhỏ không nói "không thấy", chọn một dòng có vẻ hợp rồi viết mô tả theo ý định. Luật "cuộn / đóng bàn phím / hỏi stuck"
  đã có trong prompt nhưng nằm sâu trong ~26 KB.
- Cách sửa (`artemis/agents/flash/runner.py`): `_mis_aimed_tap` — mô tả nêu đúng nhãn của một phần tử KHÁC trong danh sách mà không nêu nhãn của
  phần tử ở chỉ số → không bấm, trả cả hai chỉ số (một lần; lặp lại thì cho qua). Đích không nhãn hoặc mô tả không khớp nhãn nào → không xét
  (mô tả có thể khác ngôn ngữ với app). Tail mỗi lượt: `_KEYBOARD_OPEN_NOTICE` khi có phím `is_keyboard`; `_scroll_streak_notice` sau ≥3 lần
  `swipe` liên tiếp (kèm mép trên/dưới) để model tự đánh giá danh sách vô hạn và hỏi `stuck`. Prompt thêm 1 câu "không bấm phần tử khác thay
  cho đích không thấy". Bước tách rules: `no_commitment=true` mà `must_not` rỗng → thêm `NO_COMMITMENT_RULE` (Qwen bỏ sót 3/5 lần).
- Test: `tests/unit/agents/test_flash_mis_aim.py` (5), `test_no_commitment_without_must_not_gets_a_visible_rule`.
- Còn mở (303a7e86): model CỐ Ý gõ số điện thoại vào ô "Company" (mô tả khớp nhãn nên không bị chặn), dù thông báo bàn phím đã tới 3 lần.
  Cần biết loại ô (inputType phone/text): cây uiautomator và helper hiện không có trường này.
- Phụ: `manage_app launch` báo thất bại khi app mở lại một màn của gói khác (dialer còn sót màn thẻ gọi) — chưa sửa.

### [L-085] Mọi màn hình Compose bị báo "fixed layout" — model được bảo là cuộn vô ích — ĐÃ SỬA (01/12, Claude)
- Triệu chứng: form Danh bạ (Compose) cuộn được, ô Phone nằm ngay dưới, nhưng MỌI lượt của MỌI lần chạy (cả các lần thành công) tail ghi
  `[Scroll: fixed layout (no scrollable container — scrolling is unlikely to reveal anything)]`. Qwen 8B lúc nghe theo (gõ số vào ô Company,
  bấm nút không nhãn) lúc không (tự cuộn) → kết quả dao động giữa các lần chạy cùng câu lệnh (f2801e9f đúng, 71dca65b/303a7e86/e29df288 sai).
- Nguyên nhân gốc: `AndroidAdbDriver.get_screen_data` → `filter_ui_hierarchy` (semantic pruning "hoist") bỏ node "rỗng"; `_is_semantic_empty`
  không tính `scrollable`, nên vùng cuộn `android.view.View` không chữ [0,176][720,1232] bị xoá (72 → 29 node) trước `has_large_scrollable`.
  Helper và uiautomator đều báo đúng `scrollable="true"`.
- Cách sửa: `artemis/utils/ui_filter.py::_is_semantic_empty` coi node `scrollable` là có nghĩa.
- Test: `tests/unit/mcp/test_scroll_container_kept.py` (FAIL trên code cũ). Kiểm chứng máy ảo b24798d6 (Qwen 8B, câu lệnh tiếng Việt): tail
  "scrollable container detected", model tự cuộn ("reveal phone number field"), Name/Phone đúng, Company trống, không lưu.
- Bài học: một dòng mô tả trạng thái sai trong tail làm model nhỏ dao động; khi kết quả lúc được lúc không, so tail giữa lần đúng và lần sai
  trước khi đổ cho model.
- Bổ sung (01/12, theo đề xuất người dùng): cây UI không bao giờ chứng minh được màn hình "không cuộn" (WebView, Flutter, game, view tự vẽ
  thường không khai báo `scrollable`). Header bỏ câu khẳng định "fixed layout … scrolling is unlikely to reveal anything"; khi không thấy
  container: `[Scroll: no scroll container reported — … one swipe tells whether this screen scrolls]`. Chỉ khi một lần vuốt trên CHÍNH màn
  đó không đổi gì (`_apply_swipe_outcome_feedback` giờ giữ `_scroll_edge_hint` cả khi `scrollable=False`) mới ghi
  `[Scroll: a swipe on this screen changed nothing …]`. Chốt chặn vuốt trên launcher (L-076/L-077) giữ nguyên.
  Test: `test_build_tail_scroll_signals` (cập nhật), `test_no_change_swipe_on_screen_without_container_is_kept_as_evidence`.
- Bổ sung (01/12, chạy máy ảo 4 lần sau L-085): header báo đúng "scrollable" nhưng Qwen 8B vẫn có lần gửi "Phone field" vào [10]
  ("Company") / [8] (ảnh thẻ gọi). Thêm `runner._unseen_target_tap`: khi màn cuộn được hoặc bàn phím mở, đích có nhãn không trùng từ nào với
  mô tả và thứ được mô tả không có trên màn hình — hoặc đích không nhãn rộng ≥20% màn hình — thì không bấm lần đầu, bảo đóng bàn phím/cuộn tìm.
  LỖI ĐI KÈM (có trong commit 469774f): mọi lời từ chối cục bộ (L-081/L-083/L-084) tạo `ActionResult` thay vì `ToolExecutionResult` →
  `'ActionResult' object has no attribute 'screenshot_bytes'`; model chỉ thấy lỗi chung, lần bấm lại thì được cho qua (55eaa8ea). Sửa: trả
  `ToolExecutionResult(status="error", text_summary=note)`. Test: `test_local_refusal_reaches_the_model_verbatim` (FAIL trên 469774f),
  `test_unseen_target_*` trong `test_flash_mis_aim.py`.
  Kết quả 4 lần (Qwen 8B, cùng bài tiếng Việt): 12da36ea ✅ (lòng vòng, chốt chặn bị crash), 25b915a4 ❌ (bấm ENTER lặp — prompt dạy "ENTER
  sang ô kế" nhưng form này ENTER không đổi gì), 55eaa8ea ❌ (chốt chặn bị crash), 789ab125 ✅ (tự cuộn; chốt chặn bắt [3] "+1" → model sửa [5]).
  Còn mở: xem L-086.

### [L-086] Bấm lặp `press_key("ENTER")` trên form không chuyển ô vì prompt xui `ENTER` và executor chỉ báo trung tính — ĐÃ SỬA (01/12)
- Triệu chứng (`25b915a4`, máy ảo, Qwen 8B, bài Danh bạ tiếng Việt): ở T4 khi bàn phím che ô Phone, model tự viết "close the keyboard first by pressing the 'Done' key, then scroll down" nhưng lại gọi `press_key("ENTER")` 4 lượt liên tiếp (`T4`–`T7`). Ở cả 4 lượt, executor trả `"Pressed key 'ENTER'. (no visible change)"`; model nhận `[Loop warning]` ở T7 rồi vẫn lặp nên bị `LoopGuard` dừng.
- Nguyên nhân gốc: (1) `artemis/agents/flash/flash_runner.md` dòng 54 dạy *"press the keyboard's next/enter key (`press_key("ENTER")`), or press BACK..."* khiến model 8B dịch nút `"Done"` trên bàn phím thành `press_key("ENTER")`; (2) `ActionExecutor` chỉ nối hậu tố trung tính `" (no visible change)"` ngay cả khi bàn phím đang mở, không gợi ý đóng bàn phím và cuộn; (3) `FlashWorkflowHook.after_action` (`workflow_hook.py:335`) tìm cứng chuỗi `"(no visible change)"` thay vì so chuỗi con như `runner._action_had_no_effect`.
- Cách sửa:
  - `artemis/mcp/action_executor.py`: thêm `_FORM_NAV_OR_CONFIRM_KEYS` (`ENTER`/`66`, `TAB`/`61`, `DPAD_DOWN`/`20`, bỏ tiền tố `KEYCODE_`, không gồm `BACK`/`NEXT`), `_normalized_press_key`, `_unchanged_feedback_suffix`. Khi nhóm phím này không làm đổi màn (`screen_unchanged`) và `obs.elements` có `is_keyboard`, trả ngay từ lần 1 câu gợi ý 2 nhánh (đang chờ tìm kiếm → chờ thêm; đang chuyển ô trên form → đóng bàn phím rồi cuộn, không lặp phím này). Các phím khác hoặc khi bàn phím đóng giữ `" (no visible change)"`.
  - `artemis/agents/flash/flash_runner.md`: cắt gọn toàn file (27,216 → 11,754 ký tự thô; bản render `frozen` + `compact_list` 24,513 → 10,489 ký tự), bỏ `press_key("ENTER")` khỏi mục Forms, viết lại đoạn In-Feed Ads theo hình thái UI (không hardcode chữ quảng cáo), giữ Rule 1 (index dùng chung trong 1 lượt) và các ràng buộc báo cáo/ràng buộc prompt.
  - `artemis/mcp/screen_effect.py`: rút `action_had_no_effect` dùng chung cho `runner.py` (`_action_had_no_effect = action_had_no_effect`) và `workflow_hook.py:335`.
- Test: `test_press_key_unchanged_with_open_keyboard_gives_two_way_hint`, `test_workflow_hook_marks_no_effect_for_press_key_hint` (`tests/unit/mcp/test_pillar_g_event_waiting.py`), `test_flash_render_matrix_and_size_budget` (`tests/unit/agents/test_prompt_assembly.py`). Còn mở: đo A/B trên máy ảo với Qwen 8B (`Mục 9` trong `docs/KE_HOACH_CAT_GIAM_FLASH_RUNNER.md`).
- Bổ sung (01/12, sau khi cắt prompt): `_mis_aimed_tap` chặn NHẦM ô nhập đã có giá trị — 14f76ca1: ô Phone đang chứa "0912000333"
  (form nháp còn sót sau khi máy ảo crash) bị coi là "[1] is '0912000333'" khi model mô tả "Phone number input field". Nguyên nhân: tên ô lấy
  từ `text`, mà với ô đã điền thì `text` là GIÁ TRỊ. Sửa: so mô tả với mọi tên của phần tử (`text`, `content_desc`, `hint`, `nearby_label`,
  `resource_id`, tách từ theo cả dấu `_`); trùng một tên hoặc một từ là cho qua. Test: `test_filled_input_is_named_by_its_hint_not_its_value`,
  `test_resource_id_words_count_as_a_name`. Bài học cho benchmark: trước mỗi lần chạy phải bỏ form nháp (BACK → Discard), `force-stop` không xoá.

### [L-088] Model báo `completed` dù sai giá trị/đơn vị trên màn hình ("3 phút" thành `00h 00m 03s`) — ĐÃ SỬA (02/12)
- Triệu chứng (`a3443a4e`, máy ảo, Qwen 8B, bài Đồng hồ 3 phút): vào đúng tab `Timers`, mở bàn phím hẹn giờ, chỉ bấm số `3` → màn hình hiện `00h 00m 03s` (3 giây, vì nạp số từ phải sang trái). Ở Turn 8, Qwen tự đọc đúng là `"3 seconds (00h 00m 03s)"` nhưng lại tự ngụy biện *"setting the timer to 3 minutes (which is 3 seconds on the screen, likely a display issue)"* và gọi `report_task_status(completed)`.
- Nguyên nhân gốc: kiểm tra hoàn tất L-058 chỉ trích số `≥ 3` chữ số nên bỏ qua `"3 phút"`, còn prompt nhắc chung ở System Prompt bị model 8B lờ đi ở cuối bài.
- Cách sửa (`artemis/agents/flash/user_rules.py`, `runner.py`, `flash_runner.md`):
  - Khi `USER RULES` có `MUST DO`, schema `report_task_status` có thêm tham số `checks: [{wanted, on_screen, match: "yes"|"no"}]` (`COMPLETION_CHECKS_PARAM`).
  - `verify_completion_checks`: (1) bắt buộc bao phủ mọi mục `MUST DO` chứa số hoặc chữ trong ngoặc kép (cấm trốn bằng `not_on_screen`); (2) đối chiếu `on_screen` có thật trên màn hình hiện tại (XML đã bỏ index/bounds + OCR + `[Typed so far]` trong `_build_observation_haystack`, nên không chặn oan các ô bị `_probe_unseen_content` cuộn khuất hoặc chuỗi tách node như `"00h"`+`"03m"`+`"00s"`); (3) prompt + schema cấm tự coi sai số/đơn vị là lỗi hiển thị app.
  - `_check_completion_verification` (`runner.py`): thấy `match == "no"` lần 1 → từ chối `completed` để sửa trên thiết bị; lặp lại lần 2 vẫn `match == "no"` (hoặc sai grounding ≥ 3 lần) → chuyển thẳng thành `status="failed"` kèm dòng không khớp, không cho qua `completed`.
- Test: `test_completion_checks_schema_armed_only_with_must_do`, `test_verify_completion_checks_grounding_and_not_on_screen_guards`, `test_runner_completion_checks_two_strike_mismatch_fails_instead_of_completing` (`tests/unit/agents/test_flash_user_rules.py`). Còn mở: chạy kiểm chứng thực tế lại bài Đồng hồ 3 phút với Qwen 8B trên `emulator-5554`.

### [L-089] Lỗi OCR `Basketolltem` ở màn cuối làm task đã thêm giỏ bị ép `failed` và gợi ý `form_options` bật nhầm trên thẻ quán/menu (`82c523b8`) — ĐÃ SỬA (02/12)
- Triệu chứng (`82c523b8`, máy thật Grab Food, `gemini-3.1-flash-lite`):
  1. Ở Turn 17–19, món đã thêm vào giỏ (`Basket • 1 Item 27.000₫`), nhưng thanh Basket chỉ có OCR `[33] ocr "Basketolltem"` (`•` → `o`, `1 I` → `ll`) và `[32] ocr "27.0000"`. Gemini nhìn ảnh điền đúng `on_screen="Basket • 1 Item"` → `verify_completion_checks` trả `ungrounded` 3 lần liên tiếp và ép task thành `status="failed"` ở `_check_completion_verification`.
  2. Ở Turn 4 (thẻ `Ad Cơm Tấm…`, `Ad Cháo Sườn…`), Turn 9 (`COMBO 5 LY 135K` + `Sundaverongrabmore`) và Turn 17 (`Today's Offer` + `SUNDAVERSIO`), `find_selectable_group` nhận nhầm các nút bấm nhỏ không nhãn (`+` / menu thẻ) thành checkbox/radio và bắn hint giả `"A selectable option group is visible... call ask_user_choice with kind='form_options'"`.
- Nguyên nhân gốc:
  - `_build_observation_haystack` gộp chung chữ XML với OCR vào 1 chuỗi, đòi khớp chính xác cả dòng OCR nhiễu; `_check_completion_verification` chuyển cả `ungrounded` (không xác minh được text) thành `status="failed"` sau 3 lần từ chối thay vì phân biệt với `match="no"`.
  - `_checkable` trong `find_selectable_group` coi mọi nút nhỏ không chữ cùng cột là custom tick box, không tách khoảng cách dọc / không loại chữ OCR & container card lớn.
- Cách sửa (`artemis/agents/flash/user_rules.py`, `runner.py`, `flash_runner.md`, `user_choice.py`, `action_executor.py`, `task_manager.py`):
  - **Lớp A (`user_rules.py`):** `COMPLETION_CHECKS_PARAM` thêm `index` tùy chọn; `_build_observation_sources` tách nguồn XML/`typed_history` (kiểm tra chính xác) khỏi từng dòng `is_ocr`. Khi chỉ ra `index` phần tử OCR (hoặc fallback dòng OCR ngưỡng `0.92`), `_ocr_line_matches` cho phép confusable (`l/i↔1`, `o↔0`, `s↔5`) + fuzzy hẹp (`0.88` khi có `index`), nhưng khóa chặt: (1) số `≥ 3` chữ số hoặc có dấu phân cách (`27.000` vs `27.0000`), (2) chuỗi con không tách giữa dãy số (`_contains_without_splitting_digits`), và (3) `_no_mismatched_ocr_digits` chạy `SequenceMatcher.get_opcodes()` trên chuỗi gốc chưa gập chữ cái để chặn mọi chữ số thật phía OCR khác phía model (`1 Item` vs `2 Items` / `3 Items 81.000đ` / `11 Items`, `Size L` vs `Size 1`), trong khi `o`/`l` chữ cái vẫn qua.
  - **Lớp B (`runner.py`, `action_executor.py`, `task_manager.py`):** `_check_completion_verification` giữ cờ `_completion_mismatch_seen = True` xuyên suốt cả lần chạy khi gặp bất kỳ `match == "no"` nào (kể cả lần đầu bị từ chối); `action_executor._guard_commitment_block` ném `_CommitmentBlockError` gắn `metadata["commitment_blocked"] = True` (runner đọc cờ có cấu trúc này). Khi `ungrounded` lặp 3 lần chỉ giữ `completed` (`verified: False` + `unverified_checks` ở cả `extra_metadata`, `final_report` và `mobile_manage_task`) nếu `!_completion_mismatch_seen && !_forbidden_tap_blocked`.
  - **Ghi toạ độ `click_sequence` (`action_executor.py`, `runner.py`):** xuất `metadata["target_sequence"]` đã phân giải để `_build_action_record` lưu `normalized_sequence` cho overlay Web UI.
  - **Sửa `find_selectable_group` (`user_choice.py`):** tách nhánh `explicit` (`CheckBox`/`RadioButton`/`checkable`/`checked`) với nhánh `custom` (nút không nhãn không có cờ); nhánh `custom` chỉ nhận các hàng xếp sát nhau (đứt cụm khi khoảng cách dọc `> max(2.5×h, 12% màn)`), kích thước đồng nhất, nhãn XML không phải OCR (`height ≤ 8% màn`, không trùng card `find_comparable_items`).
- Test hồi quy dùng snapshot thật từ `ai_io.log` của `82c523b8`: `test_trace_82c523b8_ocr_basket_confusable_and_index_pinning`, `test_ocr_index_pinning_rejects_differing_real_digits_and_allows_letters`, `test_ungrounded_allows_unverified_completion_only_when_safe`, `test_ungrounded_fails_if_forbidden_tap_was_blocked_or_mismatch_present`, `test_completion_mismatch_seen_earlier_blocks_unverified_fallback`, `test_click_sequence_records_normalized_sequence_and_verified_result` (`test_flash_user_rules.py`), `test_trace_82c523b8_selectable_group_no_false_positives_and_keeps_sugar_ice_form` (`test_flash_user_choice.py`). Smoke test máy ảo `emulator-5554` (`gemini-3.1-flash-lite`, trace `abcb8325`): Clock Timer `02m 00s` pass trong 4 lượt, `verified: true`, 0 hint giả. Còn mở: nâng cấp `form_options` theo `group` phẳng + probe phần ẩn dưới form và chạy chốt Grab trên máy thật.

### [L-090] Giới hạn 25 dòng OCR cắt mất nút ghim đáy `"Review address"` gây vòng lặp `Basket ↔ ←`, và L-084 chặn nhầm ô tìm kiếm (`cff3f998`) — ĐÃ SỬA (02/12)
- Triệu chứng (`cff3f998-9bd7-4ebc-a549-e2a6966e7099`, máy thật Grab Food, `gemini-3.1-flash-lite`):
  1. Ở lượt 12→18, trên màn giỏ hàng nút xanh `"Review address"` ở đáy không có trong cây XML; OCR đã đọc được nhưng bị vứt khỏi danh sách nên model không thấy `[index]`, đoán nhầm sang `[18]` (nút `←` ở menu) khiến màn quay lại lặp `Basket ↔ menu` tới khi `LoopGuard` dừng ở lượt 18.
  2. Ở lượt 3 và lượt 5, `input_text` với `target_description="search bar for food items"` vào `[5] "What shall we deliver?"` và `[20] ocr "Would you like to eat something?"` đều bị `_unseen_target_tap` từ chối oan mỗi nơi mất 1 lượt.
- Nguyên nhân gốc:
  - `merge_ocr_into_list` (`artemis/utils/visualization.py`) giới hạn `_MAX_OCR_MERGE_LINES = 25` sau khi đã chạy VietOCR xong và duyệt từ trên xuống, nên chữ trên banner quảng cáo ăn hết 25 suất và đẩy nút hành động ở đáy ra ngoài.
  - `_mis_aimed_tap` (`artemis/agents/flash/runner.py`) nhảy thẳng vào `_unseen_target_tap` khi `len(own) < 2`, bỏ qua bước tìm phần tử khác (`best`) mang đúng tên trên màn, nên `[18]` nhỏ vô nhãn lọt luôn cả khi nút `"Review address"` có tên trong danh sách.
  - `_unseen_target_tap` (`runner.py`) vẫn kiểm tra từ vắng mặt với `input_text` khi bàn phím đã mở mà cây UI không có ô `editable`/`EditText` (hoặc target đã `focused`), làm từ chối oan ô tìm kiếm gợi ý đọc qua OCR ở lượt 5.
  - `LoopGuard` (`artemis/agents/flash/loop_guard.py`) chưa có nhánh phát hiện riêng chu kỳ 2 màn `A ↔ B` để cảnh báo rõ ràng khi qua lại giữa 2 màn hình.
- Cách sửa:
  - Bỏ giới hạn `_MAX_OCR_MERGE_LINES = 25` trong `merge_ocr_into_list` (`visualization.py`) để mọi dòng OCR không trùng XML đều lên đủ tới đáy màn hình.
  - `_mis_aimed_tap` (`runner.py`): chạy tìm `best` **trước** nhánh `len(own) < 2` để phần tử vô nhãn vẫn bị từ chối nếu có phần tử khác mang đúng tên mô tả (`'Review address' is [45]`), trong khi icon thật (`"back arrow"`) vẫn qua miễn trừ `< 20%`.
  - `_unseen_target_tap` (`runner.py`): dùng điều kiện cấu trúc thuần tuý (`AGENTS.md §2.7`, không dùng từ ngữ cứng): miễn cho `input_text` khi `keyboard_open` và (`target` đang `focused` hoặc màn không có ô `editable`/`EditText` XML), giữ nguyên bảo vệ cho form nhiều trường (`Phone` vs `Company`).
  - `LoopGuard` (`loop_guard.py`): theo dõi lịch sử `(screen, act)` với điều kiện `a0 != a1 and a2 == a0 and a3 == a1 and (s2 == s0 or s3 == s1)` (neo theo màn không đổi để không hụt khi một bên có đồng hồ đếm ngược như `'08:08' → '07:50' → '07:30'` ở giỏ hàng), cảnh báo sớm ở vòng 2 và dừng ở vòng 3.
  - `flash_runner.md` (luật 3): thay câu cấm tự ước lượng toạ độ bằng chỉ dẫn rõ không bao giờ mượn index nút khác — nếu nút thấy rõ trên ảnh nhưng chưa có trong list thì bấm thẳng tâm `[x, y]`, chỉ gọi `ask_explorer` khi không tự xác định được vị trí trên ảnh.
- Test: `test_merge_keeps_all_ocr_lines_past_25_so_bottom_action_survives` (`tests/unit/utils/test_overlay_gap_list.py`), `test_search_bar_placeholder_not_refused_as_unseen_target`, `test_unlabeled_small_button_checks_named_element_first_and_allows_real_icons` (`tests/unit/agents/test_flash_mis_aim.py`), `test_oscillating_between_two_screens_warns_early_and_stops`, `test_oscillating_cff3f998_ticking_clock_screen` (`tests/unit/agents/test_flash_loop_guard.py`).

### [L-091] Từ chối nhầm radio cùng hàng (`Đá vừa`), OCR dính chữ (`Reviewaddress`), và đuôi `[N]` trong `on_screen` (`9420ce72`) — ĐÃ SỬA (02/12)
- Triệu chứng (`9420ce72-07c9-408f-ad4c-91f04d3fd2a7`, Grab Food, `gemini-3.1-flash-lite`):
  1. Turn 13: bấm `[23] (button)` (nút radio cùng hàng của `[9] "Đá vừa"`) bị `_mis_aimed_tap` từ chối oan vì `best` không kiểm tra phần tử có tên nằm cùng hàng ngang (trái lại ở Turn 23, `[14]` nằm cùng hàng `[9] "Meet at lobby"` chứ không cùng hàng `[8] "Hand it to me"`, nên việc chặn một lần ở Turn 23 là đúng).
  2. Turn 17: `[28] ocr "Reviewaddress"` (VietOCR mất dấu cách) bị từ chối oan khi mô tả `"Review address button"`.
  3. Turn 27 & 29: model chép luôn `[3]` / `[28]` / `[30]` vào cuối chuỗi `on_screen` (do câu nhắc `"include its element index"`) nên bị báo `ungrounded` và rơi sang `verified: false`.
- Cách sửa (`artemis/agents/flash/runner.py`, `user_rules.py`, `flash_runner.md`):
  - `_mis_aimed_tap`: thêm `_elements_share_row` (chồng nhau `≥ 40%` chiều cao nhỏ hơn) để miễn từ chối khi phần tử có tên khớp nằm cùng hàng với nút vô nhãn; thêm so chữ bỏ dấu cách (`len >= 4`, chặn dính chữ OCR như `Reviewaddress`).
  - `parse_completion_checks`: tự tách đuôi `[N]` ở `on_screen` sang trường `index` (khi chưa có `index`), đồng thời đổi wording ở `flash_runner.md` và `user_rules.py` thành ghi số thứ tự vào trường `index`, không nhét vào `on_screen`.
- Test: `test_trace_9420ce72_same_row_radio_passes_off_row_radio_blocked_and_spaceless_ocr_passes` (`test_flash_mis_aim.py`), `test_parse_completion_checks_extracts_trailing_index_tag_from_9420ce72` (`test_flash_user_rules.py`).

### [L-092] Thẻ `form_options` gộp phẳng mất tiêu đề nhóm, thiếu nhóm ẩn bên dưới màn hình và không nhắc soi ảnh tránh bỏ tick (`9420ce72`) — ĐÃ SỬA (02/12)
- Triệu chứng (`9420ce72`, lượt 13 trên màn chọn tuỳ chọn món Grab Food):
  - Màn hình có nhiều nhóm độc lập (`Mức Đá` với `Pick 1`, `Topping` với `Optional, max 16`, kèm hàng bị cắt `[29]` ở đáy và các nhóm khác bên dưới nếu cuộn), nhưng `find_selectable_group` trước đây gộp mọi nút cùng cột thành một danh sách phẳng không tiêu đề, không phân biệt radio (`Pick 1`) với checkbox (`Optional, max 16`), và Flash không tự cuộn để lấy hết các nhóm ẩn trước khi mở thẻ hỏi người dùng.
  - Cây XML của Grab (kể cả sau khi đã bấm `"Đá vừa"` ở lượt 15) vẫn trả `checked=false selected=false` cho các nút custom `View`, nên nếu Flash không nhìn ảnh kiểm tra dấu tick trước khi bấm rất dễ bấm nhầm lần nữa làm bỏ chọn.
- Cách sửa (`artemis/agents/flash/user_choice.py`, `runner.py`, `artemis/config/agent.py`, `apps/admin_console/routers/tasks.py`, `mcp_server/tools/task_manager.py`, `apps/showcase_ui/`):
  - **Nhóm phẳng theo cấu trúc & quy tắc số (`user_choice.py`):** thêm `group`, `group_rule`, `group_multi_select`, `group_max_select` và danh sách `groups` trong payload (`max_form_options=60`). Thêm `extract_form_groups` thuần hình học (không từ khoá app/ngôn ngữ theo `AGENTS.md §2.7`), tách nhóm theo tiêu đề nằm giữa cụm (hỗ trợ cả hàng cắt mép đáy như `[29]`/`[19]` lẫn hàng chip ngang như `Size S / M / L`), trích nguyên văn chuỗi quy tắc bên phải tiêu đề + giá phụ bên phải hàng chọn (`+8.000`), và suy luận chọn một/nhiều chỉ từ chữ số trong chuỗi quy tắc (`infer_group_selection_mode`: số `1` đứng một mình → radio, số `> 1` → checkbox giới hạn max, không có số → checkbox không giới hạn; vẫn hiển thị nguyên văn chuỗi quy tắc trên UI).
  - **Không chọn mặc định "Bỏ qua" & xác thực theo nhóm:** `validate_choice_selection` / `_validate_group_constraints` cho phép để trống các nhóm không chọn (nếu nhóm đó thực sự bắt buộc, app tự chặn bấm nút Thêm và Flash hỏi lại), chặn chọn >1 mục ở nhóm radio hoặc vượt `max_select` ở nhóm có giới hạn, gộp dùng chung ở `admin_console` và `task_manager.py` (`parse_choice_input` hỗ trợ `"1; 3, 5"`).
  - **Tự cuộn thăm dò form 0-LLM (`runner.py`):** `_collect_form_groups_across_scrolls` chạy tối đa 4 lần vuốt khi `kind='form_options'` trên màn cuộn được (dừng sớm ở đáy màn hình hoặc khi không có tuỳ chọn mới), gom nhóm/tuỳ chọn ẩn bằng `merge_form_options_across_screens`, cập nhật `state.indexed_elements` mới nhất, trả lời về model rõ từng nhóm (`Group -> 'Option'`, nhóm bỏ trống -> `none chosen: leave unselected`) kèm câu nhắc bắt buộc soi ảnh kiểm tra dấu tick/chấm chọn trước khi bấm.
  - **Angular Showcase UI (`user-choice-card.component.ts`, `session.model.ts`, `agent.service.ts`):** hiển thị từng nhóm kèm tiêu đề và badge quy tắc nguyên văn, radio có nút `Bỏ chọn` rõ ràng, không chọn sẵn mặc định, gửi `type='options'` kèm `answer_summary` theo từng nhóm.
- Test: `test_extract_form_groups_splits_headers_verbatim_rules_details_and_horizontal_row`, `test_grouped_form_options_validation_empty_skip_and_summary`, `test_form_probe_across_scrolls_and_visual_tick_reminder` (`tests/unit/agents/test_flash_user_choice.py`), `test_mobile_manage_task_answer_choice_grouped_form_and_validation` (`tests/unit/mcp/test_mcp_user_choice.py`), `user-choice-card.component.spec.ts`.
- **Sửa bổ sung sau review (02/12) — test tự dựng đã che lỗi thật:**
  - `_checkable_control_kind` coi `checked in ("true","false")` là ô chọn. Helper / UIAutomator gắn `checked="false"` lên **mọi** node, nên trên cây XML thật mọi dòng chữ thành "explicit": lượt 12 ra 6 nhóm rác không tiêu đề (Đá + Topping gộp lại, `"Base price"/"Pick 1"`, `"22.500"/"+8.000"`), giỏ hàng ra 7 nhóm, màn địa chỉ ra 8 nhóm (lỗi có từ L-089, cũng làm `find_selectable_group` nhắc `form_options` nhầm). Giờ chỉ `checked == "true"` (hoặc `checkable == "true"`) mới chứng minh ô chọn được.
  - Nhãn hàng xếp theo: chữ chứa đường giữa nút → gần tâm dọc nhất → dài hơn (trước chỉ xét số chữ cái, nên `"Two restaurants, one delivery fee"` của lớp dưới thắng `"Meet at lobby"` ở lượt 22).
  - Hàng chip ngang chỉ là nhóm khi ở trong form (chip explicit/đang chọn, có nhóm dọc trên cùng màn, hoặc chữ luật có chữ số như `"Pick 1"`); chip trong một hàng không bao giờ làm tiêu đề/luật cho hàng khác (lượt 7: `"Pizza"` thành tiêu đề, `"Bún Bò"` thành luật).
  - Nhóm có tiêu đề + luật nhưng chỉ 1 lựa chọn (`783fdea2` `"Chọn đường"`/`"Optional, max 1"` → `"50 Đường"`) được giữ khi màn có nhóm nhiều lựa chọn khác; đứng một mình thì bỏ (thẻ quảng cáo `"Join GrabUnlimited"`).
  - Thăm dò cuộn: các hàng không tiêu đề ở đầu màn sau khi vuốt nối vào nhóm cuối đã gom (tiêu đề đã trôi khỏi màn); sau khi gom, `_scroll_form_probe_back` vuốt lên đúng số lần đã vuốt xuống và kết quả trả model nói rõ hệ thống đã cuộn.
  - Quét lại 605 màn hình của 60 phiên gần nhất: nhóm chỉ còn xuất hiện trên các màn form thật (`9420ce72`, `82c523b8`, `783fdea2`, `cff3f998`) và 2 màn chọn địa chỉ trên bản đồ (`e3a89890`, `acd44f36`, tiêu đề lấy nhầm `"Attribution icon"`; chấp nhận được, chỉ là gợi ý).
  - Test dữ liệu thật: `tests/unit/agents/test_flash_form_groups_real.py` trên `tests/fixtures/flash_form_screens/*.json` (cây XML gốc của helper từ 4 trace Grab, đã xoá thanh trạng thái và thay địa chỉ bằng chữ mẫu), qua đúng `format_minimal_list_with_elements` mà runner dùng.

### [L-093] `input_text` vào "thanh tìm kiếm giả" (TextView) bị từ chối 2 lần liên tiếp trước khi model tự bấm (`db7586c2`) — ĐÃ SỬA (02/12)
- Triệu chứng (`db7586c2`, lượt 3–5; cũng gặp ở `9420ce72` lượt 5, `cff3f998` lượt 3–5): trang Food của Grab vẽ ô tìm kiếm `"What shall we deliver?"` là một **TextView**, bấm vào mới mở trang tìm kiếm. Model gọi `input_text(target=1, "trà sữa")`:
  - lượt 3: L-084 (`_unseen_target_tap`) từ chối vì mô tả `"search bar"` không có chữ nào trên màn và bàn phím chưa mở;
  - lượt 4: executor từ chối (L-050) vì `[1]` không phải ô nhập;
  - lượt 5: model tự `click [1]` — đúng cách, nhưng đã mất 2 lượt (lượt 3 gặp Gemini chậm 94 s).
- Nguyên nhân gốc: mẫu "ô tìm kiếm giả" (bấm vào mới mở ô nhập thật) có ở hầu hết app, nhưng hai chốt chặn đều chỉ biết từ chối. Trang tìm kiếm mở ra của Grab còn **không có node EditText** trong cây XML, chỉ có bàn phím của `com.google.android.inputmethod.latin`.
- Cách sửa:
  - `McpActionExecutor._open_input_from_entry` (`artemis/mcp/action_executor.py`): khi `input_text` nhắm vào phần tử không phải ô nhập **trên màn không có ô nhập nào** (giữ nguyên L-050: có ô nhập thì model phải chọn ô đó, không bấm nút thay), không phải toggle/checkbox/radio, thì bấm phần tử đó một lần (qua chốt chặn hành động cam kết như mọi cú bấm), quan sát lại, rồi gõ vào ô nhập đang focus (hoặc ô nhập duy nhất). Nếu không có node ô nhập nhưng bàn phím đã mở thì gõ không kèm target (vào chỗ con trỏ). Nếu không có gì: báo `"... tapped once ..., nothing was typed"` và đánh dấu `recovered_screen_changed`. Kết quả thành công ghi `"Tapped [1] 'What shall we deliver?' first: it opened an input field, which took the text."`
  - `_unseen_target_tap` (`runner.py`): bỏ so chữ cho `input_text` khi target **không phải ô nhập** (để executor xử lý như trên); ô nhập (EditText/editable/hint/OCR) vẫn được so như ca 561ca3db.
- Test: `tests/unit/mcp/test_input_entry_tap.py` (cây XML thật `grab_food_home_search_entry.json` → `grab_search_page_keyboard_no_field.json` trong `tests/fixtures/flash_form_screens/`), `test_input_text_on_a_text_search_entry_is_left_to_the_executor` và `test_search_bar_placeholder_not_refused_as_unseen_target` (cập nhật) trong `tests/unit/agents/test_flash_mis_aim.py`, `test_l050_executor_refuses_input_text_on_non_field_and_labels_unlabeled_inputs` (không đổi, vẫn pass).
- Bài học: một chốt chặn chỉ từ chối thì luôn tốn thêm một lượt model. Khi bước đúng tiếp theo đã rõ về cấu trúc (bấm vào rồi gõ) và an toàn (đi qua cùng các chốt chặn), để hệ thống tự làm bước đó.

### [L-094] Thanh ghim đáy đè lên các hàng cũ của danh sách: vuốt bắt đầu trên thanh nên không cuộn, chữ của thanh bị bỏ khỏi danh sách (`78c276ab`) — ĐÃ SỬA (02/12)
- Triệu chứng (`78c276ab`, màn chọn món combo Grab, lượt 8–21):
  - Lượt 8: thăm dò cuộn của `form_options` (L-092) vuốt 1 lần (`input swipe 768 2472 768 1582`, `changed=False`) rồi dừng, nên thẻ hỏi chỉ có nhóm "Chọn Ly Mua"; nhóm bắt buộc bên dưới không được hỏi.
  - Lượt 10–21: model bấm `[28]` mô tả "Add to Basket button" 5 lần (`[91, 963]`, `no visible change`), vuốt lên/xuống 4 lần đều "No visible change … BOTTOM/TOP edge", đóng sheet mở lại; người dùng phải nhắn "hãy cuộn … nằm ngoài vùng add to basket".
- Nguyên nhân gốc (cây XML + ảnh thật):
  - `RecyclerView [0,1364][1280,2691]` chạy xuống **dưới** thanh "You'll save … / Add to Basket - 42.000", thanh này không có node. `safe_swipe_in_norm` chọn điểm bắt đầu `b - h/6 = 892` (≈ y 2472 px) — nằm trên thanh, nên cử chỉ không cuộn danh sách. Chiều ngược lại cũng vậy.
  - OCR thấy dòng "Add to Basket - 42.000" nhưng nó chồng lên node cũ "Chọn Topping ly 1" (vẫn có trong cây dù bị thanh che), nên `merge_ocr_into_list` coi là "đã có trong cây", **không đọc** (VietOCR chỉ đọc dòng không bị che) và bỏ. Danh sách không có nút; model mượn `[28]` — nút radio bị cắt nằm dưới thanh.
- Cách sửa:
  - `merge_ocr_into_list` (`artemis/utils/visualization.py`): dòng OCR bị che nằm trong dải đáy (`_OCR_PINNED_BAND_FRACTION = 0.78`) cũng được đọc; nếu chữ khác phần tử bị đè thì thêm thành `[N] ocr "..."` kèm cờ `ocr_overlaid=True` (không bị `icons` nuốt/drop). Không có bộ đọc thì giữ như cũ.
  - `safe_swipe_in_norm` (`artemis/workflow/targets.py`): lấy cạnh trên của các dòng `ocr_overlaid` ở nửa dưới màn hình trừ khoảng đệm `max(40, int(line_h * 1.5))` để né thanh ghim dày, fallback `_SWIPE_BOTTOM_SAFE = 800` khi không có OCR.
  - Thử lại giữa container & câu báo trung tính (`artemis/mcp/action_executor.py`): khi `scrollable=True` mà vuốt theo hướng `up`/`down` không đổi màn hình, tự thử lại 1 lần ở giữa container với `x` khác (`retry_mid=True`). Nếu vẫn không đổi màn hình thì không gán `_scroll_edge_hint` và báo trung tính kèm 2 điểm đã thử (đồng thời thu hẹp L-073 chỉ chạy trên màn mới mở).
  - Thăm dò form (`artemis/agents/flash/runner.py`): bỏ dò chuỗi `"BOTTOM edge"`/`"TOP edge"`, chuyển sang so chữ ký phần tử (`_sig`); nếu `scrolled == 0` thì ghi chú `"groups below may be missing from this card"`.
- Test: `tests/unit/utils/test_pinned_bar_over_stale_rows.py` (cây XML + vị trí OCR thật `grab_item_sheet_pinned_bar.json`), `test_scroll_up_noop_reverses_only_on_fresh_screen` (`test_disabled_tap_target.py`), `test_l1_l4_fixes.py`.
- Bài học: cây accessibility có thể vẫn báo các hàng đã bị một lớp vẽ đè che. Khi thao tác ở mép dưới, đừng tin rằng vùng cuộn trong cây là vùng chạm được tới tận đáy.

### [L-095] Form thăm dò sót nhóm/dính nút Back, món OCR không bật chọn & dừng sớm ở màn tóm tắt (`149c1bbd`, `22cd5415`) — ĐÃ SỬA (03/12)
- Triệu chứng:
  - Phiên `149c1bbd`: danh sách trà sữa đọc chữ bằng OCR nên AI không bật `pick_item` và bấm nhầm nút giữa 2 cột (`GrabMore` / control không nhãn `[31]`); ở form combo 3 ly, nút Back ở app bar bị gộp thành option mang tên món ghim, "Chọn Ly 3" bị cuộn vọt qua hoặc nuốt vì trùng lựa chọn với Ly 2 rồi AI tự chọn luôn; dừng `completed` sớm ở trang "Order summary" (chưa tới màn có nút đặt hàng). Trên UI, sau khi trả lời `user_choice` bị mất tiêu đề nhóm và không hiện số `Step`.
  - Phiên `22cd5415`: một nhóm form bị khuyết `rule` không gộp đúng và tiêu đề nhóm hiện mã id nhóm thay vì tên nhóm.
- Nguyên nhân gốc:
  - `_collect_selectable_clusters` nhận cả control custom ở vùng top bar (`y < 12%`) thành ô chọn.
  - Thăm dò `form_options` vuốt mặc định quá dài, làm nhảy qua tiêu đề nhóm ngắn; `_merge_batch` chỉ khớp `(title, rule)` y hệt và không nối nhiều cụm đuôi mất tiêu đề liên tiếp; `_add_comparable_items_hint` chỉ hash tập nhãn nên nhóm trùng lựa chọn khác tiêu đề bị im.
  - `find_comparable_items` bỏ qua toàn bộ màn dùng chữ OCR dù có nhiều nút hành động XML kề dưới; chưa có chốt chặn 1 lần khi model tự bấm món so sánh hoặc `report_task_status(completed)` trên màn trung gian.
  - UI `deduplicateUserChoiceSteps` chưa chép `step_number`/`groups` vào block lịch sử và `agent-stream` chỉ render danh sách phẳng ở trạng thái đã chọn.
- Cách sửa:
  - `user_choice.py`: hạ ngưỡng loại control `custom` đầu màn xuống `y < 9%`; trong `find_comparable_items`, nhận nút `is_icon`/`is_hint` không chữ XML thật (kể cả `ocr_label`, như `[30]` ở Turn 13), bỏ hàng nhiều icon gần nhau (`< 28%` chiều rộng), giữ cụm nút đồng cỡ (`1.35x`) và siết lệch ngang `0.34 * sw` khi ghép tiêu đề OCR.
  - `coordinates.py`, `action_executor.py`, `flash/runner.py`: thêm `max_span_norm` và `ctx._form_probe_swipe_override` (`360/380`‰, `550 ms`, `max_swipes=6`); lọc các phần tử ghim đứng yên trên lượt cuộn thật; cải tiến `_merge_batch` (nối cụm thiếu `rule`, cụm đầu màn mất tiêu đề chỉ so với `accum[-1]` — bỏ qua nếu đã nằm trọn trong `accum[-1]`, ngược lại nối phần đuôi vào `accum[-1]` kể cả khi trùng tùy chọn với nhóm cũ hơn); `_comparable_groups_hinted` tính cả `title_key`; `_check_intermediate_commitment_stop` loại bottom nav (`>= 3` phần tử ngang), yêu cầu nút đáy rộng `>= 28%` và ưu tiên phần tử thấp nhất; cập nhật Rule 6 (`flash_runner.md`) & `stop_when` tổng quát (`user_rules.py`).
  - `apps/showcase_ui` + `artemis/resources/showcase_ui`: chép `step_number` & `groups`, render huy hiệu `Step N` trên `.phase-header` và chia nhóm giữ tiêu đề trong `user-choice-history-card`.
- Test: `test_flash_user_choice.py`, `test_flash_mis_aim.py`, `test_flash_turn_log.py`, `test_action_executor_semantics.py`; hồi quy `mcp/ agents/ llm/ workflow/` **1261 passed, 5 skipped**; UI `npm run build` pass, `ng test` 136 passed (7 fail sẵn ở `SystemService readiness polling`).

### [L-096] Trùng `id` nhóm con `form_options`, xen `click_sequence` né lặp, hậu kiểm lớp phủ & bộ nhớ lựa chọn (`b95ea0d0`) — ĐÃ SỬA (03/12)
- Triệu chứng (`b95ea0d0`):
  - Step 5–6: bấm vào chữ OCR `"What shall we deliver?"` phía sau popup quảng cáo chỉ đóng popup mà AI không được báo để bấm lại.
  - Step 8–11: chọn "Xem thêm" làm thẻ `pick_item` mất món cũ; gõ tay tên món bị hiểu thành lệnh mới khiến AI đi tìm lại.
  - Step 15–17 & 24: `_mis_aimed_tap` đối chiếu nút `+` với ô tìm kiếm `[3]`; `_unasked_comparable_item_tap` chặn lại món bạn vừa chọn và khớp nhầm nút `"Basket"` vào hàng `[14]` kéo xuống đáy.
  - Step 20–24: bấm `"Không Đá"` sát thanh đáy `Add to Basket` không ăn, `"Thạch Chocolate"` chưa được cuộn chọn nhưng vẫn cho bấm hoàn tất.
  - Step 29–38: tùy chọn dư `"Hand it to me"` giữ nguyên `id="1"` cũ (trùng với `"Meet at lobby"`) làm mất hiển thị `"Meet at lobby"` trên UI, `"Hand it to me"` thiếu nhãn `required` kế thừa từ `"Delivery instructions"`, và AI xen `click` với `click_sequence` để lách `_ineffective_taps`.
- Cách sửa:
  - `user_choice.py` & `visualization.py`: gắn `element["required"] = True` cho nhãn có dấu `*`; cho tiêu đề con không rule kế thừa rule từ tiêu đề mẹ ngay trên (không có option xen giữa); xóa `"id"` cũ và bỏ option AI trùng tên tiêu đề nhóm khi gộp trong `merge_form_options_across_screens`.
  - `action_executor.py`, `targets.py`, `coordinates.py`: hỗ trợ `click_sequence` trong `_ineffective_taps` (chỉ ghi mọi điểm khi cả chuỗi vô hiệu, chỉ chặn chuỗi khi mọi điểm đều đã ghi nhận); trả `swipe_debug` (`container`, `start`, `end`, `adjustments`) và metadata `guard`.
  - `flash/runner.py`, `ai_io_logger.py`, `turn_log.py`: hậu kiểm lớp phủ OCR→XML; cộng dồn `_offered_pick_options`, auto-khớp câu gõ tay, nhớ `_chosen_pick_items`; bỏ ô nhập và kiểm khung thẻ trong `_mis_aimed_tap`; bỏ suy luận hàng cho nút có chữ ở `_unasked_comparable_item_tap`; kiểm chứng `_pending_form_selections` qua `checked="true"` hoặc indicator mới trước CTA đáy/`completed` (chặn 1 lần); ghi đủ `probe.json` (`merge_decisions`, `swipe_debug`), `choice_merge.json` và `[DIAGNOSTIC]` vào `ai_io.log`/`turns.jsonl`.
- Test: `test_flash_user_choice.py` (trùng `id` + kế thừa `required`, lớp phủ OCR→XML, nhớ `pick_item`/bỏ nút `Basket`, kiểm chứng `form_options`), `test_flash_mis_aim.py` (`EditText`/khung thẻ), `test_action_executor_semantics.py` (xen `click`/`click_sequence`); hồi quy `mcp/ agents/ llm/ workflow/` **1261 passed, 5 skipped**.

### [L-097] Bộ nhớ lựa chọn sau L-096: cuộn "xác nhận" tick giả, bỏ sót lựa chọn chưa bấm, không xoá khi rời form, khớp câu gõ quá lỏng (review `b95ea0d0`) — ĐÃ SỬA (03/12)
- Triệu chứng (review code L-096, tái hiện bằng script):
  - `_update_form_selection_evidence` chạy sau mọi thao tác kể cả vuốt: cuộn làm mọi ô chọn đổi vị trí nên bị coi là "chỉ báo mới" → `verified=True` dù chưa tick.
  - Lớp chặn chỉ bắt lựa chọn chưa thấy hoặc bấm không ăn sát đáy; lựa chọn đang hiện mà AI không bấm vẫn lọt.
  - `_pending_form_selections` không bao giờ xoá khi rời form → chặn oan ở màn Giỏ hàng/Địa chỉ và ở `completed` (2 lần, khoá theo `context`).
  - Hậu kiểm lớp phủ dựa vào `focused` (không có trong `indexed_elements`) → mở trang tìm kiếm cùng placeholder bị báo "lớp phủ vừa đóng".
  - Câu gõ tay khớp kiểu chứa hai chiều: "Trà Sữa Kem Trứng Khè" chọn luôn bản M; câu "không lấy X, cho xem khác" bị hiểu là chọn X.
  - `_offered_pick_options` gộp cả danh sách cũ khi AI đã chuyển sang danh sách khác.
- Nguyên nhân gốc: bằng chứng tick so vị trí tuyệt đối thay vì so với nhãn đứng yên; điều kiện chặn quá hẹp; vòng đời bộ nhớ tạm không gắn với màn hình form; dùng thuộc tính không tồn tại.
- Cách sửa (`flash/runner.py`): chỉ nhận chỉ báo mới sau `click`/`click_sequence`/`long_press` thành công khi nhãn không dời (sai số `max(6, 0.4% h)`); `missing = not verified`, khoá từ chối chung `frozenset(labels)`; xoá khi tap/BACK thay hẳn màn (< 30% chữ chung) và trước đó có nhãn đã chọn hoặc tap ở dải đáy 15% (`_tap_in_bottom_band`); hậu kiểm lớp phủ bỏ qua khi có `is_keyboard` hoặc phần tử khớp là ô nhập; `_match_custom_pick` (chính xác, hoặc nguyên từ thuộc đúng một món); reset `_offered_pick_options` khi có thao tác thành công không phải `swipe`.
- Test: `test_scroll_never_verifies_form_selection`, `test_tap_with_new_indicator_beside_unmoved_label_verifies`, `test_visible_but_untapped_selection_blocks_cta_once`, `test_leaving_the_form_clears_pending_selections`, `test_scrolling_labels_away_does_not_clear_pending_selections`, `test_cta_tap_with_chosen_rows_scrolled_away_still_clears_pending`, `test_overlay_note_not_given_when_tap_opened_search_input`, `test_custom_pick_matching_is_exact_or_unique` (`tests/unit/agents/test_flash_user_choice.py`); hồi quy **1269 passed, 5 skipped**.

### [L-098] Tap liên tục vào hàng bị tấm đáy ghim che, model bỏ qua lời nhắc cuộn (`f173365e`) — ĐÃ SỬA (03/12)
- Triệu chứng: Step 12–18, "Size L" (y 838–866‰) nằm dưới tấm đáy "You'll save… / Add to Basket" mà cây accessibility không khai báo. Model tap 6 lần qua `[26]`, `[33]`, `[15]` (x 91 rồi 230), lời nhắc "scroll gently (direction='down')" được gửi 3 lần nhưng bị bỏ qua, đến khi `repeated_tap` chặn.
- Nguyên nhân gốc: (1) danh sách vẫn liệt kê hàng bị che, không có dấu "bị che" vì tấm đáy không có node XML; (2) vòng tròn ○ "chỗ tap vừa trượt" chỉ vẽ cho tap bằng tọa độ, tap bằng index không có; (3) `_ineffective_taps` nhớ theo điểm và quên khi tap chỗ khác, nên đổi index/x là lách được; (4) lời nhắc cuộn chỉ là chữ, model nhỏ lờ đi.
- Cách sửa (`flash/runner.py`): vẽ ○ tại điểm tap thật (`metadata.target_coordinates`) cho cả tap index không có tác dụng; `_track_clipped_bottom_tap` nhớ hàng (dải ±22‰) của tap không tác dụng ở dải đáy (`y ≥ 780‰`) trên màn cuộn được, xoá khi cuộn/đổi màn (< 80% chữ chung); `_clipped_bottom_retap` từ chối 1 lần mọi tap vào cùng hàng (bất kể index hay x) kèm yêu cầu cuộn nhẹ, gửi lại thì cho qua.
- Còn mở: perception chưa đánh dấu phần tử nằm dưới tấm đáy không có node (cần tìm mép tấm đáy bằng pixel/OCR).
- Test: `test_retap_on_clipped_bottom_row_refused_once_via_any_index`, `test_clipped_row_memory_cleared_by_scroll_and_ignored_when_not_scrollable`; hồi quy **1275 passed, 1 skipped**.

### [L-099] Tấm đáy ghim là View rỗng trong cây nên hàng bị che vẫn được liệt kê như bình thường (`fba2b3f5`, `f173365e`, đo trực tiếp trên máy 03/12) — ĐÃ SỬA (03/12)
- Triệu chứng: radio/hàng nằm dưới tấm "You'll save… / Add to Basket" (trang món Grab) được liệt kê không có dấu bị che; AI tap trượt nhiều lần (`fba2b3f5` step 9–10, `f173365e` step 12–18).
- Nguyên nhân gốc (dump trực tiếp bằng helper v1.2.0): tấm đáy CÓ trong cây dưới dạng `android.view.View [0,2342][1280,2720]` rỗng, không clickable; hai TextView bên trong lúc có lúc không (mở lại trang thì mất). `find_overlay_hidden` đòi lớp phủ clickable + có chữ, `_covered_by_later_layer` bỏ qua node layout rỗng ⇒ không lớp nào nhận ra nó. Giả định cũ "thanh ghim không có trong cây" (L-094) chỉ đúng với phần chữ.
- Cách sửa: `find_pinned_bar_cover` (`visualization.py`) — trong danh sách pre-order phẳng, cây con của node `scrollable` kết thúc ở node đầu tiên nằm ngoài khung nó; một node sau điểm đó, rộng ≥ 90%, cao 3–40% màn, mép dưới cách đáy vùng cuộn ≤ 4% và chồng lên vùng cuộn là thanh ghim; mọi node của vùng cuộn có tâm dưới mép thanh được gắn `under_bar=True` + ` (under bottom bar: scroll down before tapping)` (kể cả nút không chữ). `_clipped_bottom_retap` (`flash/runner.py`) từ chối 1 lần tap index/tọa độ/`click_sequence` trúng phần tử `under_bar` ngay từ lần đầu; chạm nội dung của chính thanh vẫn cho qua.
- Kiểm chứng thực tế: màn trang món trên máy → mép thanh 2342px (845‰), đánh dấu đúng "Trà Lựu Nho Mẫu Đơn Đá Xay L", radio `[29]` và các hàng dưới; hàng phía trên không bị đánh dấu.
- Test: `test_empty_pinned_bar_marks_rows_under_it`, `test_bar_inside_list_subtree_or_full_page_is_not_a_cover` (`tests/unit/utils/test_pinned_bar_over_stale_rows.py`), `test_tap_on_under_bar_row_refused_before_any_miss`; hồi quy **1284 passed, 1 skipped**.
- Bổ sung (cùng ngày, helper v1.2.1): hai TextView "You'll save…"/"Add to Basket" mất khỏi cây vì node bọc Compose interop `c.g.dlv1` báo `isVisibleToUser()=false` trong khi con của nó `true`; `HierarchyDumper.snapshotNode` cắt cả nhánh ở node ẩn. Sửa: vẫn duyệt con của node ẩn, giữ nó làm khung trung gian (xoá text/desc/hint/clickable) khi có con hiện, bỏ khi không có (`HierarchyDumper.java`, `versionCode 7`, `1.2.1`). Kiểm chứng trên máy: "Add to Basket - 42.000" thành phần tử XML; UIAutomator (cả bản không nén) vẫn thiếu, nên không phải do `importantForAccessibility`.


### [L-100] Quên lựa chọn form của người dùng khi app tự nhảy tới nhóm thiếu, hỏi lại, và lách chặn `pick_item` bằng cách gửi lại (`fba2b3f5`) — ĐÃ SỬA (03/12)
- Triệu chứng: bấm nút đáy khi form còn nhóm bắt buộc chưa chọn, app tự cuộn tới nhóm đó → hơn 70% chữ trên màn đổi nên L-097 coi là "đã rời form" và xoá `_pending_form_selections`; model quên câu trả lời, hỏi lại cả form hoặc bỏ qua lựa chọn. Lựa chọn chưa từng thấy chỉ bị chặn CTA 1 lần nên gửi lại là lọt. Chặn `pick_item` chưa hỏi cũng nhả ngay khi gửi lại. `click_sequence` không bị `_clipped_bottom_retap` (nhánh hàng đã học) kiểm.
- Nguyên nhân gốc: luật rời form chỉ dựa vào tỉ lệ chữ chung, không biết form trông thế nào; không lưu nhóm/thứ tự nhóm của câu đã trả lời; các lớp chặn đều "từ chối 1 lần" nên model nhỏ gửi lại là qua.
- Cách sửa (`flash/runner.py`, không chuỗi cứng):
  - `_form_memory` (nhóm theo thứ tự màn, option, lựa chọn) lưu khi trả lời `form_options`, xoá cùng `_pending_form_selections` (`_clear_form_memory`).
  - A: `_screen_shows_form` — còn trong form nếu có phần tử mà TOÀN BỘ chữ trùng tiêu đề nhóm, hoặc ≥ 2 option người dùng KHÔNG chọn đang hiện (giỏ hàng chỉ lặp option đã chọn). Có bộ nhớ thì luật này quyết định thay cho "nhãn đã chọn còn trên màn".
  - 3a: `_form_choice_reminder` — dòng per-turn (ephemeral) "User's form choices still to apply: Nhóm → 'option' (below: swipe direction='down')"; hướng chỉ cho lựa chọn chưa từng thấy, theo thứ tự nhóm; chỉ hiện khi màn là form.
  - 3b: `_form_reask_decision` — câu hỏi `form_options` về nhóm đã trả lời (khớp tiêu đề, dự phòng trùng option): trả lại câu trả lời cũ 1 lần (không hiện thẻ, giữ pending); hiện thẻ nếu nhóm bị bỏ trống, option đã chọn đang `enabled=false`, hoặc đã trả lời tự động 1 lần (bỏ qua chặn hỏi lặp).
  - 2: lựa chọn chưa từng thấy chặn CTA tối đa 2 lần, lần 3 chỉ nhả khi màn đã đổi giữa các lần (tập chữ), trần cứng `_FORM_UNSEEN_MAX_REFUSALS = 4`; lời chặn kèm hướng cuộn. Thấy mà chưa tick vẫn chặn 1 lần.
  - L-098: `_clipped_bottom_retap` kiểm mọi điểm của `click_sequence`.
  - 1: gửi lại tap bị `_unasked_comparable_item_tap` chặn → hệ thống tự mở thẻ `pick_item` (`_open_pick_escape_card`, nhãn từ `find_comparable_items`); chọn món → ghi vào `_chosen_pick_items`; "Để AI tự chọn"/gõ câu không khớp món/tự thao tác → nhớ danh sách trong `_pick_escape_screens`, không hỏi lại trên danh sách đó.
- Test (`tests/unit/agents/test_flash_user_choice.py`): `test_cta_jump_to_missing_group_keeps_form_memory_but_cart_clears_it`, `test_form_reminder_names_unseen_picks_with_direction_only`, `test_form_reask_auto_answer_once_then_card`, `test_form_reask_matches_by_options_and_shows_card_for_empty_or_disabled`, `test_unseen_pick_blocks_cta_twice_and_releases_only_after_screen_change`, `test_click_sequence_through_learned_clipped_row_is_refused`, `test_resent_unasked_pick_opens_system_card_and_auto_frees_the_list`, `test_reasked_form_is_answered_from_memory_then_shown`; sửa kỳ vọng `test_pending_form_selections_verify_tick_and_block_unselected_cta_once`, `test_unasked_comparable_item_tap_and_intermediate_stop_guards`. Hồi quy `tests/unit/mcp/ agents/ llm/ workflow/` **1280 passed, 5 skipped**; `tests/unit/utils/test_ai_io_logger.py::test_session_aware_logging` lỗi sẵn trên `main` khi chạy chung (chạy riêng pass).
- Sửa sau review (cùng ngày): (a) lần chặn cho lựa chọn chưa thấy không còn ghi vào `_form_selection_refused`, nên lần chặn "thấy mà chưa tick" sau đó vẫn còn; (b) `auto_answered` là tập nhóm (theo vị trí), mỗi nhóm được tự trả lời 1 lần; (c) khớp theo option mà nhiều nhóm hòa nhau (cùng bộ topping) → coi là câu mới, không đoán. Test: `test_unseen_refusal_does_not_use_up_the_no_tick_refusal`, `test_auto_answer_is_once_per_group_and_tied_option_sets_are_not_guessed`; hồi quy **1282 passed, 5 skipped**.
- Bài học: lớp chặn "từ chối 1 lần" không đủ với model nhỏ — cần điều kiện nhả dựa trên bằng chứng (màn đã đổi, người dùng đã trả lời), kèm trần cứng để không kẹt.

### [L-101] Hàng bị thanh đáy che nhưng không được đánh dấu khi thanh chỉ hiện qua node con; model vuốt ngược chiều khi được nhắc cuộn; đồng hồ đếm ngược làm vuốt hỏng trông như đã cuộn (`80dbe8d5`) — ĐÃ SỬA (03/12)
- Triệu chứng:
  - Step 17–22: radio "Oreo Mint M" có tâm đúng mép thanh "You'll save… / Add to Basket" (2342px). Tap 2 lần không ăn, L-098 chặn và bảo `swipe direction='down'`, model lại vuốt `up` ("scroll up to reveal") nên hàng chìm sâu hơn (845 → 867‰), tap tiếp lại trượt.
  - Turn 8–9: sheet "30% off flash deals" không đóng được (người dùng phải tự kéo). Vuốt bắt đầu trong danh sách bên trong sheet (y 314‰, đáy bị chặn ở 751‰) nên chỉ cuộn danh sách. Turn 9 không cuộn được gì nhưng báo "Scrolled up… New: '21', Hidden: '32'" vì đồng hồ đếm ngược nhảy số.
- Nguyên nhân gốc:
  - Cây helper v1.2.1 của phiên này không còn node thanh rộng toàn màn mà L-099 dựa vào. Thanh chỉ được liệt kê qua nội dung (chữ + nút rộng 88%), nằm trong khung RecyclerView, sau các hàng. Mép thật của thanh cao hơn chữ của nó 65px (2.3%).
  - Lời nhắc cuộn bằng chữ không đủ: model nhỏ hiểu "cuộn lên cho hiện" theo nghĩa thường ngày, ngược với quy ước hướng vuốt.
  - Phần so sánh chữ sau khi vuốt coi chữ số đổi (đồng hồ trong app) là màn đã đổi.
- Cách sửa:
  - `_pinned_bar_content_cluster` (`utils/visualization.py`): trong khung vùng cuộn, lấy node CUỐI CÙNG bắt đầu cao hơn node liệt kê ngay trước nó. Dải từ node đó không được nằm trọn trong các hàng liệt kê trước (loại cột/carousel), phải đè lên hàng trước, và từ đó tới hết khung phải tạo thành một dải rộng ≥ 80%, cao 3–40%, sát đáy vùng cuộn. Mép thanh = đỉnh dải − 2.5% chiều cao. `find_pinned_bar_cover` cũng tính hàng có tâm cách mép < 0.6% là bị che. Quét 3170 cây UI trong `data_engine.db`: nhánh mới chỉ kích hoạt ở đúng 4 ảnh của trang combo, fixture cũ không đổi.
  - `_lift_covered_row` (`agents/flash/tap_guards.py`, gọi trong `runner.py` sau `_clipped_bottom_retap`): khi chặn tap vào hàng bị che trên màn cuộn được, hệ thống tự vuốt `down` (tối đa 250‰, 550ms), tìm lại hàng theo nhãn và báo index MỚI của nhãn + nút trên cùng hàng. Trang không nhúc nhích thì báo rõ. Xoá các hàng đã học (L-098) vì bố cục đã đổi.
  - `_only_digits_ticked` (`mcp/action_executor.py`, chỉ cho `swipe`): mọi phần tử XML giữ nguyên vị trí và chỉ chữ số đổi (bỏ qua OCR, ảnh lệch ≤ 2× ngưỡng) thì coi là màn không đổi. Tap không áp dụng (bấm "+" đổi số lượng là thay đổi thật).
- Sửa bổ sung (cùng ngày, phiên `7cbf0d0c` của người dùng): chữ "You'll save…" nằm gọn trong khung một hàng phía trước nên điều kiện "node đầu dải không nằm trong hàng nào trước đó" loại nhầm thanh. Model tap ô tick của "Trân Châu Trắng" ở 920‰, trúng "Add to Basket", món vào giỏ còn thiếu topping. Đổi điều kiện: chỉ loại khi MỌI node của dải đều nằm trong node trước đó (ô carousel), còn nút của thanh trải qua nhiều hàng. Quét lại 3170 cây: 39 lần kích hoạt, đều là lớp phủ thật (36 thanh "Add to Basket", 3 panel đặt xe). Test `test_bar_whose_text_fits_inside_one_row_still_covers_rows` (fixture `grab_item_bar_text_inside_row.json`).
- Còn mở: nhận ra sheet nổi có thanh kéo để vuốt từ đầu sheet / gợi ý BACK (cần dump cây khi sheet đang mở).
- Test: `test_bar_listed_only_as_its_content_still_covers_rows`, `test_list_without_a_bar_has_no_cover` (`tests/unit/utils/test_pinned_bar_over_stale_rows.py`, fixture `tests/fixtures/flash_form_screens/grab_combo_bar_children_only.json` = cây thật step 17), `test_refused_tap_on_covered_row_is_lifted_by_the_system`, `test_row_lift_reports_when_the_page_cannot_move_and_skips_fixed_screens` (`tests/unit/agents/test_flash_user_choice.py`), `test_swipe_that_only_lets_a_countdown_tick_is_not_a_scroll` (`tests/unit/mcp/test_action_executor_semantics.py`); hồi quy `mcp/ agents/ llm/ workflow/` + file pinned-bar **1299 passed, 1 skipped**.
- Bài học: (1) đừng dựa vào một node cụ thể của helper — cấu trúc cây đổi theo phiên bản helper; dùng hình học + thứ tự vẽ, và kiểm luật mới trên toàn bộ cây UI đã lưu trước khi tin; (2) khi hệ thống biết chắc hành động đúng (hướng cuộn), để hệ thống tự làm thay vì nhắc model.

### [L-102] Ô tick không nhãn bị bấm thay cho topping không có trên màn hình (`41350249`) — ĐÃ SỬA (03/12)
- Triệu chứng: người dùng chọn topping ly 1 = "Sợi Pha Lê" + "Trân Châu Phô Mai". Turn 9 model gửi `click [44] "Trân Châu Phô Mai"`, nhưng [44] là ô tick của hàng "Pudding Trứng Sữa"; "Trân Châu Phô Mai" nằm ở phần dưới chưa cuộn tới. Món sai được tick, món đúng không được chọn.
- Nguyên nhân gốc: `_mis_aimed_tap` chỉ bắt khi mô tả trùng ĐÚNG nhãn khác trên màn; `_unseen_target_tap` so từng từ, mà mọi từ của "Trân Châu Phô Mai" đều có trong nhãn khác ("Trân Châu Trắng", "Phô Mai Tươi"), và nó bỏ qua control nhỏ không nhãn (< 20% chiều rộng) — đúng loại ô tick/radio.
- Cách sửa: `_row_label_mismatch` (`agents/flash/tap_guards.py` ~504, gọi ở ~423): control không nhãn được gọi tên bằng nhãn chữ trên cùng hàng. Nếu mô tả không chung từ nào với nhãn hàng, và mô tả là tên một lựa chọn (chung ≥ 2 từ với nhãn khác trên màn, hoặc là một lựa chọn người dùng đã chọn) thì chặn 1 lần, báo "[44] is the control of the row 'Pudding Trứng Sữa'… scroll to find it". Mô tả theo chức năng ("Add button") không bị xét. Gửi lại y hệt thì cho qua.
- Test: `test_unlabeled_box_whose_row_names_another_option_is_refused_once`, `test_unlabeled_box_matching_its_row_label_passes`, `test_generic_description_is_not_judged_by_row`, `test_control_described_by_purpose_is_not_judged_by_row`, `test_user_pick_missing_from_screen_is_refused_on_another_row` (`tests/unit/agents/test_flash_mis_aim.py`); hồi quy **1305 passed, 1 skipped**.
- Bài học: ô tick/radio không có tên riêng — tên của nó là nhãn cùng hàng; kiểm theo từng từ sẽ lọt khi các tên lựa chọn dùng chung từ.

### [L-103] Thêm vào giỏ khi chưa chọn đủ; topping trùng tên bị tick ở nhầm ly; trả lời tự gõ bị coi là "cho phép bấm" (`62a3f568`) — ĐÃ SỬA (03/12)
- Triệu chứng:
  - Turn 18 guard báo các lựa chọn chưa áp dụng, turn 19 model gửi lại y hệt và "Add to Basket" được bấm khi "Khoai Môn Nghiền", "Kem Trứng Khè" (2 ly), "Phô Mai Tươi" chưa hề được bấm.
  - Turn 13 tick "Trân Châu Trắng" ở nhóm "Chọn Topping ly 1", trong khi người dùng chọn món đó cho ly 2.
  - Thẻ chọn quán: người dùng gõ "cho tôi thêm lựa chọn nữa", turn 7 model bấm ngay quán cũ.
- Nguyên nhân gốc:
  - Guard chỉ phân biệt "chưa thấy" và "đã thấy"; lựa chọn đã cuộn qua nhưng chưa bấm rơi vào nhóm "đã thấy, chưa thấy tick", vốn chỉ chặn 1 lần.
  - Lựa chọn được theo dõi theo tên; cùng một tên có trong nhiều nhóm nên nhãn của nhóm khác cũng được tính là "đã thấy", và không có gì chặn bấm nhầm nhóm.
  - Câu trả lời tự gõ không trùng món nào vẫn đánh dấu danh sách là "đã giải phóng".
  - Thông báo chỉ liệt kê tối đa 4 lựa chọn.
- Cách sửa:
  - `form_memory.py`: thêm cờ `tapped` (tap thành công vào đúng hàng của nhãn, nhãn không dịch chuyển). Lựa chọn đã thấy mà chưa bấm được xử lý như chưa thấy: chặn tới khi màn đổi / chạm trần, gửi lại y hệt không qua được. Chỉ "đã bấm nhưng không thấy tick" mới chặn 1 lần. Liệt kê tới 8 mục, tách 3 loại.
  - `_owning_form_group` (`form_memory.py` ~409): nhóm của một hàng = tiêu đề nhóm đã nhớ gần nhất phía trên nó trên màn. Nhãn nằm dưới tiêu đề nhóm khác không được tính cho lựa chọn này.
  - `_wrong_group_pick_tap` (`tap_guards.py` ~504, gọi trong `runner.py` ~1485): bấm vào hàng có tên là lựa chọn của nhóm khác, trong nhóm mà người dùng không chọn tên đó → chặn 1 lần, chỉ ra nhóm đúng.
  - `_open_pick_escape_card` (`tap_guards.py` ~999): câu trả lời tự gõ không nêu món nào thì danh sách vẫn được bảo vệ; bấm món trong đó sẽ mở lại thẻ hỏi. "auto"/"manual" vẫn giải phóng như cũ.
- Bổ sung sau review: khi tiêu đề nhóm của hàng đã cuộn khuất phía trên, `_owning_form_group` lấy nhóm đứng ngay trước tiêu đề gần nhất phía dưới (theo thứ tự nhóm đã nhớ), thay vì trả `None` rồi tính cho mọi nhóm. Test `test_row_whose_group_title_scrolled_off_belongs_to_the_group_before_the_next_title`; hồi quy **1310 passed, 1 skipped**.
- Còn mở: thẻ form chưa có ô nhập chữ cho trường input (ví dụ "Block / floor / unit no." ở turn 23); hiện người dùng chỉ ghi qua "Yêu cầu khác…".
- Test: `test_visible_but_untapped_selection_blocks_cta_once` (sửa theo luật mới), `test_tapped_pick_without_tick_blocks_cta_once`, `test_unseen_refusal_does_not_use_up_the_no_tick_refusal` (sửa), `test_pick_of_another_group_is_refused_once_in_this_group`, `test_label_under_another_group_title_is_not_counted_for_this_pick`, `test_typed_answer_naming_no_item_keeps_the_list_guarded` (`tests/unit/agents/test_flash_user_choice.py`); hồi quy **1309 passed, 1 skipped**.
- Bài học: một lựa chọn form = (nhóm, tên), không phải tên; và "đã thấy" khác "đã bấm".

### [L-104] Hàng bị che một nửa không được nhận; chuỗi 3 tap bị từ chối mà chỉ báo "the row"; CTA qua được khi model cuộn sai chiều; dừng sớm ở giỏ hàng (`6c8abf4c`, `ec488adf`) — ĐÃ SỬA (03/12)
- Triệu chứng:
  - `6c8abf4c` turn 3–6: `click_sequence` size M / 50% đường / "50 Đá"; "50 Đá" bị thanh "Add to Basket" che một nửa, không được gắn "under bottom bar". Tap cuối (y 869‰) rơi vào dải CTA nên guard form chặn 4 lần, rồi chốt vòng lặp dừng phiên.
  - `ec488adf` turn 9: chuỗi 3 tap (Ly Mua, Sợi Pha Lê, Pudding), tap thứ 3 dưới thanh → cả chuỗi không gửi, hệ thống nâng trang nhưng chỉ báo "find the row"; model bấm lại 2 món, bỏ sót "Trà Nho Mẫu Đơn Giã Tay L".
  - `ec488adf` turn 16–22: topping ly 2 chưa hề thấy/bấm; model cuộn LÊN, guard nhả vì "màn đã đổi", món vào giỏ thiếu 3 topping.
  - `ec488adf` turn 25–26: người dùng dặn dừng ở Place Order; model báo xong ở giỏ hàng ("Review address"), bị từ chối 1 lần, gửi lại là qua.
- Nguyên nhân gốc:
  - Thanh chỉ có một nút rộng 88% nằm GỌN trong hàng cuối, bắt đầu thấp hơn hàng trước chỉ 36px: không có node rộng toàn màn (L-099), không có cú nhảy ngược ≥ 2% và cả dải nằm trong một hàng (L-101).
  - Thông báo nâng hàng chỉ xử lý tap đơn.
  - Luật nhả của guard form: lần thứ 3 qua nếu màn đổi, bất kể đổi theo chiều nào.
  - Guard dừng sớm chỉ từ chối 1 lần.
- Cách sửa:
  - `_pinned_bar_inset_button` (`utils/visualization.py` ~1217): trong vùng cuộn có ≥ 3 hàng clickable rộng toàn vùng, node clickable cuối rộng ≥ 80%, lùi vào ≥ 3% mỗi bên, cao 3–12%, sát đáy vùng cuộn, nằm đè lên một hàng, chỉ có nội dung của chính nó theo sau (có chữ), và không trùng mép trái/phải với card clickable nào trước nó → là thanh đáy; mép = đỉnh nút − 2.5%. Hàng có tâm từ mép trở xuống (tức bị che từ một nửa) = bị che. Quét 3352 cây UI: 7 lần kích hoạt, đều là thanh "Add to Basket"; 3 dạng bắt nhầm đã loại (ô ghi chú cuối form, card quán cuối danh sách, card món bị cắt).
  - `_lifted_sequence_note` (`agents/flash/tap_guards.py` ~306): chuỗi bị từ chối → nêu rõ không tap nào được gửi, liệt kê từng mô tả kèm index MỚI hoặc "not on this screen now".
  - `form_memory.py` ~278: lựa chọn chưa thấy/chưa bấm chỉ nhả khi chạm trần 4 lần; màn đổi không còn là lý do nhả.
  - `_check_intermediate_commitment_stop` (`runner.py` ~2582): từ chối 2 lần mỗi màn; lần 2 trích điều kiện dừng của người dùng và nói rõ bấm tiếp là an toàn vì nút cam kết cuối vẫn bị chặn.
- Còn mở: món "Unavailable" (hết hàng) vẫn có trong thẻ chọn; cây UI không có `enabled=false` cho hàng đó, chỉ có chữ, nên chưa có cách nhận tổng quát.
- Test: `test_bar_listed_only_as_an_inset_button_covers_half_hidden_row` (fixture `grab_item_bar_inset_button.json`), `test_refused_sequence_lift_names_every_unsent_tap`, sửa `test_unasked_comparable_item_tap_and_intermediate_stop_guards`, `test_pending_form_selections_verify_tick_and_block_unselected_cta_once`, `test_unseen_pick_blocks_cta_until_the_hard_cap`; hồi quy **1312 passed, 1 skipped**.
- Bài học: "màn đã đổi" không có nghĩa là model đã đi tìm đúng chỗ; luật nhả phải dựa vào bằng chứng (thấy/bấm) hoặc trần cứng.

### [L-105] Một cú vuốt dài nhảy cóc qua lựa chọn của người dùng (`6f8514ba`) — ĐÃ SỬA (03/12)
- Triệu chứng: người dùng chọn "Chọn Ly Tặng" = "Trà Lựu Đỏ Thạch Dừa M". Turn 14 model vuốt `down` dài 538‰ (800→262): màn trước kết thúc ở đầu nhóm Ly Tặng ("Trà Sữa Trân Châu Phô Mai M"), màn sau bắt đầu ở "Choco Mint The-Mát M" — không còn hàng nào chung, đoạn giữa (có món đã chọn) không bao giờ hiện ra. Guard CTA chặn 3 lần nhưng model không biết quay lại đâu, phải hỏi người dùng.
- Nguyên nhân gốc: vuốt của model dùng dải mặc định; chỉ đợt quét form (form probe) mới giới hạn 360‰ và luôn còn 6–12 hàng gối đầu.
- Cách sửa: `_form_swipe_override` (`agents/flash/form_memory.py` ~446, áp trong `runner.py` ~1533): khi còn lựa chọn chưa áp dụng, vuốt theo hướng được neo — điểm neo là hàng form thấp nhất còn nhìn rõ (không bị thanh đáy che); quãng vuốt tối đa = khoảng từ neo tới hàng form cao nhất trên màn trừ 4%, kẹp trong 150–400‰, chậm 550ms. Sau khi vuốt, nếu neo không còn trên màn (vuốt lố do quán tính) thì `_form_swipe_overshoot_note` báo model vuốt `up` một lần để kiểm tra đoạn có thể bị bỏ qua. Kèm: tên lựa chọn có trong nhiều nhóm mà trên màn không có tiêu đề nhóm nào thì không được tính là "đã thấy" cho nhóm nào.
- Còn mở: món "Unavailable" (Trân Châu Matcha Phô Mai) vẫn vào thẻ chọn, sau đó bị chặn mãi ở "chưa bấm" (xem L-104).
- Test: `test_model_swipe_is_anchored_while_form_picks_are_pending`, `test_name_in_several_groups_without_a_title_on_screen_is_no_evidence`; hồi quy + admin_console **1450 passed, 7 skipped** (4 skip mới là test cần thiết bị thật, máy đang không kết nối).
- Bài học: kiểm "gối đầu" bằng chính hàng neo thay vì tin vào độ dài vuốt — quán tính cuộn khác nhau giữa app/máy.

### [L-106] LoopGuard đếm cả tap bị guard cục bộ từ chối, dừng phiên trước khi guard kịp nhả (`6c8abf4c`; phát hiện qua review) — ĐÃ SỬA (04/12)
- Triệu chứng: model gửi lại cùng một tap (`click_sequence` hay CTA) bị guard form chặn; tới lần thứ 4 `LoopGuard` (`STOP_AT = 3`) dừng phiên với "Loop detected", trong khi guard form chỉ nhả ở trần 4 (L-104).
- Nguyên nhân gốc: `loop_guard.note` trong `_execute_and_record_action` chạy cho mọi hành động, kể cả hành động bị guard trong runner từ chối (không chạm tới thiết bị, màn hình không đổi → cùng khóa).
- Cách sửa: `runner.py` ~1596: không ghi vào LoopGuard khi `declined_note` (từ chối cục bộ). Mỗi guard cục bộ đã có trần riêng (1 lần, 2 lần, hoặc 4). Các lần chặn của executor (`commitment_block`, `repeated_tap`, …) vẫn được đếm, để model không bấm nút cam kết mãi.
- Test: phần L-106 trong `test_form_probe_writes_trace_snapshots_and_guard_telemetry` (3 lần từ chối liên tiếp → LoopGuard không được gọi; đã xác nhận test fail khi bỏ bản sửa); hồi quy **1450 passed, 7 skipped**.
- Bài học: khi thêm trần cho một guard, kiểm xem chốt chặn chung (LoopGuard) có cắt ngang trước trần đó không.

### [L-107] Món hết hàng (chữ mờ) vẫn vào thẻ chọn rồi bị guard form chặn mãi ở "chưa bấm" (`6f8514ba`, `6c8abf4c`) — ĐÃ SỬA (04/12)
- Triệu chứng: hàng "Unavailable" (Trân Châu Matcha Phô Mai, Nha Đam) có trong thẻ `form_options`; người dùng chọn được, model không tick được (app không cho), guard CTA chặn tới trần 4 (L-104/L-105 "còn mở").
- Nguyên nhân gốc: cây accessibility không có `enabled=false` cho hàng hết hàng; chỉ có chữ mờ và dòng chữ phụ. Không được so chữ "Unavailable" (AGENTS §2.7).
- Cách sửa: `agents/flash/dimmed_options.py` (mới): đo độ đậm nét chữ của từng nhãn trong ảnh (nền = trung vị xám của hộp nhãn; nét = điểm lệch nền > 40; độ tương phản = phân vị 90 của độ lệch trên các điểm nét). Nhãn mờ khi ≤ 85% trung vị nhóm **và** thấp hơn ≥ 30 mức. Bỏ qua: hàng `under_bar`, hàng có nền khác trung vị nhóm > 6 (bị thanh/banner phủ), chữ có màu (chroma > 40), lựa chọn đã tick, nhóm < 3 nhãn đo được, nhãn trùng tên trong cùng nhóm. `form_probe.py` (~72, ~295, ~403) gắn cờ `unavailable` cho từng màn của đợt quét (và cả màn không cuộn được); gộp nhiều màn theo OR. `merge_form_options_across_screens` (`user_choice.py` ~1889) mang cờ + ghi chú "không chọn được" lên thẻ; `validate_choice_selection` (~853, ~918) từ chối chọn; thẻ UI khoá ô (`user-choice-card.component.ts`). Lựa chọn bị khoá không bao giờ vào `_pending_form_selections` nên guard CTA không còn chờ nó.
- Đo: nhãn thường 234–236 (cả nhãn 2 dòng), nhãn mờ 173. Quét 8 đợt probe (84 màn, 125 nhóm) trong `traces/`: chỉ trúng các hàng "Unavailable" thật, 0 bắt nhầm.
- Còn mở: `extract_form_groups` bỏ sót "Trân Châu Tươi" (cũng hết hàng) ở `6c8abf4c` down_3 — lỗi trích nhóm, không phải lỗi đo mờ. Chưa có dữ liệu chế độ tối (dark mode); công thức dùng độ lệch tuyệt đối nên về lý thuyết vẫn đúng.
- Sửa sau review: `_group_spans` so tiêu đề sau khi bỏ dấu `*` cuối như `_find_header_and_rule` (trước đó tiêu đề bắt buộc "Topping *" không khớp → nhóm phía trên có khoảng rỗng, không đo được); test `test_required_header_with_star_keeps_the_group_above_measurable`. Giữ trung vị nhóm làm mốc (không dùng p75): "1 nhãn nhấn đậm + 2 nhãn thường" và "1 nhãn thường + 2 nhãn mờ" giống hệt nhau về độ đậm; khoá nhầm lựa chọn hợp lệ tệ hơn để sót (sót = hành vi cũ, guard nhả ở trần).
- Test: `tests/unit/agents/test_flash_dimmed_options.py` (13 test, cây XML Grab thật + ảnh vẽ với mức xám đo được); hồi quy **1311 passed, 5 skipped** + utils/admin_console **346 passed, 2 skipped**; `ng build` pass.
- Bài học: khi cây UI im lặng, tín hiệu thị giác tương đối (so trong cùng nhóm, cùng màn) vẫn tổng quát; luôn đo trên mọi ảnh đã lưu trước khi tin ngưỡng — lần đầu tưởng bounds theo px máy 1080 nên cắt sai hộp.

### [L-108] Helper trả cây UI cũ sau khi cuộn; thẻ form trùng lựa chọn khi model ghi giá vào nhãn (`dca4de18`, `90c06c22`) — ĐÃ SỬA (04/12)
- Triệu chứng: (1) đợt quét form chỉ thấy nhóm "Chọn Ly Mua": sau mỗi lần vuốt, 21 phần tử XML giữ nguyên bounds như màn đầu, chỉ OCR thấy hàng mới; cả khi dùng helper lẫn khi rơi về UIAutomator2. (2) Thẻ có cả "Triple Luck Choco L" (từ màn hình) lẫn "Triple Luck Choco L (+2.000)" (model tự ghi) → 9 lựa chọn cho 6 món.
- Nguyên nhân gốc: (1) dịch vụ trợ năng của helper sống lâu, giữ cache node và chỉ xoá khi có sự kiện; app cuộn mà không phát `TYPE_VIEW_SCROLLED` nên cache giữ cây trước khi cuộn. `uiautomator dump` (tiến trình mới, cache trống) cùng lúc cho toạ độ đúng (Chọn Ly Mua 883px so với helper ~1417px). (2) `merge_form_options_across_screens` so nhãn nguyên văn.
- Cách sửa: (1) `HierarchyDumper.captureRootSnapshots` gọi `AccessibilityService.clearCache()` (API 34+) trước mỗi lần đọc cây; helper lên v1.2.2 (code 8), đã cài lên máy, kiểm lại khớp `uiautomator dump` (Chọn Ly Mua 407/410px, Sương Sáo 2251/2252px). (2) `choice_label_core` (`user_choice.py` ~205): bỏ đuôi giá có dấu (`+2.000`, `-5.000đ`) hoặc có dấu phân cách nghìn trong ngoặc (`(35.000đ)`) khi so; không đụng cỡ/số lượng/phần trăm (`Ly (2)`, `1.5L`, `-10%`); lựa chọn của model trùng lõi với lựa chọn trích được thì bỏ (~1929).
- Kết quả máy thật (`7dafe7fe`): thẻ đủ 4 nhóm (6/19/10/22), không trùng; "Trân Châu Matcha Phô Mai" bị khoá ở cả 2 nhóm topping (L-107); 4 lựa chọn áp dụng đúng (giá 58.000 = 42.000 + 7.000 + 2.000 + 7.000), dừng ở trang quán "Basket • 1 Item", không bấm thanh toán.
- Test: `test_model_label_with_price_does_not_duplicate_extracted_option`; hồi quy mcp/agents/llm/workflow/utils/admin_console **1662 passed, 3 skipped** (1 fail chập chờn `test_ai_io_logger::test_session_aware_logging`, chạy riêng pass cả trước và sau thay đổi).
- Bài học: khi XML "không đổi" mà OCR thấy chữ mới, nghi cache của nguồn cây UI trước khi nghi app; so sánh nhanh với `uiautomator dump`.

### [L-109] Run đã xong bị đánh FAIL vì luật PHẢI LÀM nêu tên bước trung gian có chữ số (`7dafe7fe`) — ĐÃ SỬA (04/12)
- Triệu chứng: luật "PHẢI LÀM: Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2". Việc đã xong (giỏ "Basket • 1 Item"), nhưng `report_task_status` bị từ chối 3 lần "omitted the concrete MUST DO item" rồi bị ép `failed`.
- Nguyên nhân gốc: `_missing_concrete_must_do` coi mọi mục có chữ số/ngoặc kép là giá trị phải trích từ **màn cuối**. Số "1", "2" ở đây là tên nhóm của màn form đã rời khỏi, không thể có trên trang quán.
- Cách sửa: `agents/flash/completion_evidence.py` (mới, `CompletionEvidenceMixin`) ghi bằng chứng do hệ thống tự ghi, không lấy lời model: nhãn của phần tử bị bấm thành công, chữ của màn mà một thao tác thành công diễn ra trên đó (trừ tiêu đề nhóm form còn trong bộ nhớ), tiêu đề nhóm + lựa chọn của mỗi lựa chọn form đã bấm/tick. `runner.py` gọi `_record_action_evidence` trước `_update_form_selection_evidence` (bộ nhớ form có thể bị xoá trong đó) và `_record_form_pick_evidence` sau. `user_rules.py`: `must_do_segments` tách mục theo `, ` / `;` (không tách `100,000`); `segment_covered_by_evidence` — một đoạn có số/ngoặc kép được tính là xong khi một bằng chứng nằm trọn trong đoạn, chiếm ≥ 60% độ dài, và mang đủ mọi số của đoạn. "mua 2 vé" với bằng chứng "2 vé" vẫn bị đòi trên màn cuối. Nhắc L-078 (chuỗi trong ngoặc kép) cũng tính nhãn đã bấm (`_tapped_labels`).
- Sửa sau review: (1) mục `checks` ghi `on_screen="not_on_screen"` cho bước đã qua được nhận khi mọi đoạn có số đều có bằng chứng (`covered_by_past_steps`); trước đó vẫn bị `ungrounded`. (2) Chữ của màn đã thao tác chỉ lấy ở dải tiêu đề (18% trên cùng: toolbar/tiêu đề trang), không lấy cả màn: hàng "Mua 2 vé" trên màn mà agent chỉ bấm "Lọc" không còn được tính là bằng chứng. Nhãn đã bấm/lựa chọn form và tiêu đề màn nằm ở 2 kho riêng (mỗi kho 300), nên nhiều màn không đẩy trôi nhãn đã bấm.
- Test: `tests/unit/agents/test_flash_completion_evidence.py` (8 test: luật thật của `7dafe7fe`, nhóm chưa áp dụng vẫn bị từ chối, giá trị thật vẫn cần màn cuối, `100,000` không bị tách, tiêu đề nhóm chỉ vào bằng chứng khi đã bấm lựa chọn trong nhóm).
- Bài học: luật kiểm khi báo xong phải phân biệt "trạng thái cuối" với "bước đã đi qua"; bằng chứng cho bước đã qua phải do hệ thống ghi, không do model khai.

### [L-110] Lựa chọn có trong nhiều nhóm bị coi là "chưa bấm" khi tiêu đề nhóm đã cuộn khuất (`7dafe7fe`) — ĐÃ SỬA (04/12)
- Triệu chứng: "Trân Châu Hoàng Kim" có ở cả 2 nhóm topping. Turn 6 model bấm nó (node tick mọc ra cạnh nhãn), nhưng màn đó không còn tiêu đề nhóm nào → không ghi nhận. Guard CTA từ chối "Add to Basket" 4 lần, nhả ở trần.
- Nguyên nhân gốc: `_owning_form_group` chỉ dựa vào tiêu đề đang hiện; tên trùng ở nhiều nhóm mà không thấy tiêu đề thì bị bỏ (đúng ý L-105 để không gán nhầm nhóm), nên không bao giờ có bằng chứng.
- Cách sửa: `_carry_form_scroll_group` (`form_memory.py`): nhớ nhóm đang lấp màn. Màn có tiêu đề → nhóm của tiêu đề thấp nhất. Màn không tiêu đề sau `swipe down` → tiêu đề thấp nhất của màn trước; sau `swipe up` → nhóm đứng trước tiêu đề cao nhất của màn trước; tap giữ nguyên. Chỉ mang theo khi nội dung liền mạch (có chữ chung giữa hai màn và chữ đó đã dịch chỗ; thanh ghim không dịch); vuốt nhảy cóc → xoá. Xoá khi rời form. Chỉ dùng khi `_owning_form_group` trả `None`.
- Sửa sau review: "nội dung liền mạch" giờ đòi ≥ 2 chữ có chữ cái, xuất hiện đúng 1 lần trên mỗi màn, cùng dịch một khoảng khác 0 và đúng chiều vuốt (`_content_shift`). Trước đó chỉ cần 1 chữ chung đã dịch, nên giá "+7.000" hay tên topping lặp ở cả 2 nhóm làm cú vuốt nhảy cóc từ nhóm 1 sang giữa nhóm 2 vẫn mang nhầm nhóm 1. Một danh sách lặp chỉ khớp đều được khi nhảy cả một nhóm, mà khi đó tiêu đề nhóm sau phải hiện trên một trong hai màn.
- Test: `tests/unit/agents/test_flash_form_scroll_group.py` (4 test trên danh sách phần tử thật của `7dafe7fe`, fixture `grab_combo_topping_scrolled_7dafe7fe.json`).
- Bài học: khi một tín hiệu (tiêu đề) cuộn khỏi màn, mang nó theo bằng tính liên tục của nội dung thay vì bỏ bằng chứng.

### [L-111] Radio không có trạng thái `checked`: bấm đúng mà vẫn "tapped but no tick seen" (`7dafe7fe`) — ĐÃ SỬA (04/12)
- Triệu chứng: "Trà Nho Mẫu Đơn Giã Tay L", "Trà Lựu Đỏ Thạch Dừa M" (radio) đã được chọn (giá trên nút tăng đúng) nhưng guard CTA báo "tapped but no tick seen".
- Nguyên nhân gốc: app vẽ vòng tròn radio là ảnh bên trong nút có sẵn; cây không có `checked`, không mọc node mới. Bằng chứng tick chỉ lấy từ XML. (Checkbox của cùng app có mọc node chỉ báo nên L-110 là đủ cho chúng.)
- Cách sửa: `agents/flash/tick_pixels.py` (mới): đo tỉ lệ điểm vẽ (lệch nền > 40 mức xám) trong vùng ô chọn của hàng trước/sau cú bấm. Vùng ô chọn = phần tử không chữ, hẹp (≤ 15% bề rộng) trong cùng hàng, bên trái nhãn; không có thì dải bên trái nhãn (cao 2× nhãn, rộng tới 3.5× chiều cao nhãn). Tăng ≥ 0.08 và ≥ 1.6 lần → `verified`; giảm tương tự → bỏ `verified` (bỏ tick). Chỉ chạy cho hàng vừa được bấm mà nhãn không dịch chỗ. `runner.py` truyền `pre_shot=shot_before_action, post_shot=post_img_bytes`. Không đọc chữ, không dùng bên phải nhãn (chỗ giá, giá cũng đổi).
- Đo (`6f8514ba` step 10, 1280×2772): nút của hàng 0.076 → 0.206; dải trái nhãn 0.091 → 0.244; hàng không bấm 0.063 → 0.063.
- Sửa sau review: hộp đo trên ảnh trước được dời theo vị trí cũ của nhãn (nhãn có thể lệch ≤ `tol` sau cú bấm). Viết test lộ thêm lỗi: nền lấy trung vị trong hộp, nên với hộp sát ô chọn, ô được lấp > 50% làm trung vị thành màu lấp và mất tín hiệu; nay nền = trung vị viền của hộp nới 25% (hộp sát vòng tròn: 0.27 → 0.74; số đo cũ không đổi). Ngưỡng 0.08 chưa đo trên app khác Grab; bỏ sót chỉ quay về hành vi cũ.
- Chạy máy thật `fc368f9b` (04/12): radio nhãn 2 dòng (nút hàng cao 158px) đo 0.046 → 0.125, tăng 0.079 < ngưỡng 0.08 → guard CTA chặn oan 1 lần (turn 16). Đo nhiễu trên 28 ảnh của run: hàng chữ đứng yên không tick tăng tối đa 0.051, có tick tối thiểu 0.079 → hạ `_FILL_GAIN` xuống 0.06; test `test_radio_in_a_tall_two_line_row_counts_as_ticked` (ảnh crop thật `grab_radio_tall_row_fc368f9b_{pre,post}.png`). Hồi quy **1339 passed, 1 skipped**. Cùng run: L-109 qua (không còn `missing_schema`); 2 lần `intermediate_commitment_stop` ở trang quán coi thẻ món "Trà Lựu Đỏ Thạch Dừa" là CTA đáy — guard khác, chưa sửa.
- Test: `tests/unit/agents/test_flash_tick_pixels.py` (5 test, ảnh crop thật `grab_radio_tap_6f8514ba_{pre,post}.png`: tick, bỏ tick, hàng không bấm, ảnh hỏng, nối vào `_update_form_selection_evidence`).
- Hồi quy L-109..L-111 (sau review): mcp/agents/llm/workflow **1338 passed, 1 skipped**.
- Bài học: kiểm tín hiệu ảnh trên ảnh thật trước khi chọn ngưỡng — vùng dự phòng đầu tiên quá hẹp, bỏ sót vòng tròn vì khoảng cách vòng–chữ lớn (1.7× chiều cao chữ).

### [L-112] Cùng một món chọn cho 2 ly: model bấm nhầm hàng của ly kia, guard chặn đúng nhưng không chỉ đường (`a0238577`) — ĐÃ SỬA (04/12)
- Triệu chứng: "COMBO 3 LY", người dùng chọn "Oreo Mint (Đá Đập) The Mát L" cho cả Ly 2 và Ly 3. Turn 10 model nói "cho Ly 2" nhưng bấm hàng ngay trên tiêu đề "Chọn topping" (thuộc Ly 3). Guard CTA chặn 3 lần "passed on screen but never tapped: Chọn Ly 2 → …" mà không có hướng cuộn; model kẹt, hỏi người dùng, người dùng dừng run. Guard đúng: Ly 2 chưa từng được bấm.
- Nguyên nhân gốc: (1) cú bấm vào hàng cùng tên ở nhóm khác bị bỏ qua im lặng; (2) `_form_group_direction` coi nhóm là "đang hiện" khi bất kỳ lựa chọn nào của nó hiện, mà mọi món của Ly 2 cũng là món của Ly 3 → không cho hướng; (3) telemetry ghi `seen_not_confirmed` cho lựa chọn chưa bấm.
- Cách sửa (`form_memory.py`): `_other_group_tap_note` — cú bấm trúng hàng mang tên một lựa chọn đang chờ nhưng hàng thuộc nhóm khác → báo ngay "that tap was on '…' of group 'Chọn Ly 3' …, not of 'Chọn Ly 2'. … is still to tap. Its rows are above: swipe direction='up'". `_form_group_direction` chỉ tính lựa chọn thuộc riêng một nhóm, cộng nhóm sở hữu của các hàng đang hiện (`_owning_form_group`). Lý do guard: `seen_not_tapped`.
- Test: `tests/unit/agents/test_flash_form_other_group_tap.py` (3 test, danh sách phần tử thật turn 10, fixture `grab_combo3_same_drink_two_cups_a0238577.json`); hồi quy **1342 passed, 1 skipped**.
- Bài học: khi guard chặn đúng, thông điệp vẫn phải nói model đang sai ở đâu và đi hướng nào; tên trùng giữa các nhóm làm mọi tín hiệu "theo tên" mất nghĩa.

### [L-113] Model bỏ qua hàng của Ly 2 dù nó đang hiện, vì cùng màn có hàng trùng tên của Ly 3 (`a0238577` turn 5) — ĐÃ SỬA (04/12)
- Triệu chứng: sau khi chọn Ly 1, model vuốt 3 lần liền. Ở turn 5, hàng "Oreo Mint (Đá Đập) The Mát L" của Ly 2 hiện rõ (y=426, trên tiêu đề "Chọn Ly 3"), nhưng model vẫn vuốt tiếp. Cùng màn đó có hàng trùng tên của Ly 3 nằm dưới thanh đáy.
- Nguyên nhân gốc: lời nhắc mỗi turn chỉ ghi "Chọn Ly 2 → 'Oreo Mint … L'", không chỉ hàng nào. Với 2 hàng trùng tên trên một màn, model nhỏ không tự gán được hàng cho nhóm. Các bản sửa L-109..L-112 chỉ nhận/chặn sau khi bấm, không giúp model tìm đúng hàng trước khi bấm.
- Cách sửa: `_form_pick_row_hint` (`form_memory.py`) — khi đúng 1 hàng mang tên lựa chọn nằm trong nhóm của nó (`_owning_form_group`, hoặc nhóm mang theo L-110), lời nhắc ghi "is [13] on this screen (its control [41])", hoặc "is [29] under the bottom bar: scroll down a little, then tap it". Không xác định được nhóm thì không chỉ hàng nào.
- Test: `test_reminder_points_each_cup_to_its_own_row`, `test_reminder_names_no_row_when_its_group_is_undecidable` (màn thật turn 5); hồi quy **1344 passed, 1 skipped**.
- Còn mở: model vẫn có thể bỏ qua lời nhắc; phương án chắc hơn là Mục D1 (hệ thống tự cuộn tới lựa chọn còn thiếu).
- Bài học: guard chặn sau khi sai không thay được việc chỉ đường trước khi làm; với tên trùng, phải chỉ bằng index chứ không bằng tên.

---

## Lỗi của luồng ảnh → SVG (không XML), 10/12/2026

Bối cảnh: từ 10/12 runtime chỉ dùng ảnh → SVG (`artemis/vision/svg_observation.py`, bộ chuyển `benchmarks/img_to_svg`), không đọc cây XML. Model: Qwen 35B-A3B (không thinking), máy ảo `Grab_API34` 720×1280, app Danh bạ. Ảnh màn hình của từng ca nằm ở `tests/fixtures/svg_regression/`; chạy lại toàn bộ ca bằng `uv run python benchmarks/img_to_svg/svg_regression_cases.py` (dùng để kiểm bộ chuyển SVG mới, ví dụ bản ~1 s).

### [L-114] `data-i` đánh từ 0, executor tra `elements[index - 1]` → mọi cú bấm theo index lệch sang phần tử đứng trước (`8f8cbf02`) — ĐÃ SỬA (10/12)
- Triệu chứng: model bấm ô "Name" (`data-i=17`) nhưng máy bấm avatar (`data-i=16`) → mở hộp "Choose picture" → model BACK rồi bấm lại, lặp vô hạn. `input_text(target=17)` gõ vào chỗ avatar.
- Nguyên nhân gốc: bộ chuyển đánh `data-i` từ 0; executor, guard, swipe, history đều tra `elements[index - 1]` (danh sách XML đánh từ 1, liên tục).
- Cách sửa: `build_svg_observation` đánh lại `data-i` liên tục 1..n trong cả SVG gửi AI, SVG đầy đủ và danh sách phần tử (`_renumber_data_i`), nên `data-i=N` luôn là `elements[N-1]`.
- Test: `test_svg_data_i_is_renumbered_one_based_so_elements_index_minus_one_is_that_element`.
- Kiểm bộ chuyển mới: mọi `data-i` trong SVG phải khớp đúng một phần tử, và tâm bấm của phần tử N phải nằm trong hình có `data-i=N`.

### [L-115] Vuốt quá ngắn: model tự viết bounds `[10,16,90,90]` (ý là phần trăm) cho `swipe(target=...)` (`8f8cbf02` step 12) — ĐÃ SỬA (10/12)
- Triệu chứng: "Scrolled up (from [81,30] to [81,52])" — vuốt 22/1000 ở góc trên trái, trang không cuộn.
- Nguyên nhân gốc: mô tả tool không nói thang đo của bounds; `resolve_scrollable_container_bounds` coi bounds model viết là pixel và dùng thẳng.
- Cách sửa: bounds do model viết nhỏ hơn 25% rộng × 15% cao (cùng ngưỡng với dò container) bị bỏ qua, quay về cả màn (`utils/coordinates.py`). Prompt: "Never write bounds yourself", dùng `data-i` của danh sách làm target.
- Test: `test_directional_swipe_ignores_model_bounds_too_small_to_scroll`.

### [L-116] `input_text` vào ô SVG bị từ chối "is not an input field", bước L-093 tìm focus trong cây XML (`3e923557`, `8429154b`) — ĐÃ SỬA (10/12)
- Triệu chứng: "input_text: [18] 'Name' is not an input field. It was tapped once to open one, but no input field took focus". Với ô SĐT lặp tới lượt 35 rồi mới hỏi `stuck`.
- Nguyên nhân gốc: phần tử SVG (và phần tử `ask_explorer` thêm vào) không có class Android thật; luật L-050 coi "không phải EditText" là không phải ô nhập. L-093 rồi đọc `last_raw_observation` (cây XML) để tìm ô focus — ở SVG luôn rỗng. `ensure_focus_at_coords` / `_wait_for_focused_input` cũng poll cây phần tử.
- Cách sửa: ở chế độ SVG `_non_input_target_error` không từ chối theo class (trừ switch/checkbox/radio/slider). `ensure_focus_at_coords` ở SVG: bấm rồi chờ bàn phím bằng `dumpsys input_method` (`mInputShown`), không đọc cây.
- Test: `test_input_text_on_an_svg_outline_is_not_refused_as_non_input`, `test_input_text_on_an_explorer_element_is_not_refused_in_svg_mode`, `test_input_focus_in_svg_mode_taps_and_checks_the_keyboard_never_the_tree`.

### [L-117] Ô nhập viền có nhãn nổi (Material outlined field, nhãn nằm trên khe của viền trên) không thành `outline` (`8429154b`, `a9510ec9`) — ĐÃ SỬA (10/12)
- Triệu chứng: ô "Phone (Mobile)" không có trong SVG, chỉ còn nhãn chữ, icon cờ và "+1" (đọc thành icon "plus one"). AI không có ô SĐT để bấm. Ô Name đang focus cũng mất viền (thành chữ "- Name", "TE", "he").
- Nguyên nhân gốc (`detect_outlines`): nhãn cắt viền trên nên đường bao hở, `contourArea/(w·h)` ≈ 0.02 < 0.85 → bị loại. Hai cái bẫy thêm khi sửa: (a) OCR đọc thêm mảnh "1" trên khe (nên không thể đòi đúng 1 chữ vắt qua viền); (b) hộp bao rộng hơn viền thật ~4 px (nét icon kề bên), dải dò ±2 px bỏ lỡ cạnh phải.
- Cách sửa: `_notched_label` (img_to_svg.py): nhận khi trái/phải/dưới phủ nét ≥ 85% (dải dò lệch vào trong 6 px), cạnh trên phủ nét ≥ 85% ngoài khe; khe = hợp các mảnh chữ vắt qua viền, nhãn = mảnh dài nhất, khe ≤ 70% bề rộng.
- Test: `test_notched_outlined_field_is_detected_with_its_floating_label`; golden `img_to_svg` 134 passed; ca ảnh thật `contacts_phone_notch*.jpg`.
- Kiểm bộ chuyển mới: ô có nhãn nổi, có và không có bàn phím, phải là một phần tử bấm được bao trọn ô.

### [L-118] Bấm nhãn nổi của ô làm focus ở lại ô trước → số điện thoại ghi đè lên tên, AI vẫn báo completed (`a9510ec9`) — ĐÃ SỬA (10/12)
- Triệu chứng: AI bấm chữ "Phone (Mobile)" (nằm trên viền), focus vẫn ở ô Name, `input_text` (xoá rồi gõ) thay "Svg Test" bằng "0901234567". Liên hệ lưu với tên "0901234567", không có SĐT; report vẫn `completed` (dù `verified: false`).
- Nguyên nhân gốc: nhãn nổi nằm ngoài hộp ô; bấm vào nó là bấm lên viền.
- Cách sửa: trong `build_svg_observation`, phần tử chữ trùng nhãn của một `outline` và vắt qua cạnh trên của nó lấy luôn bounds của ô → bấm nhãn = bấm giữa ô.
- Còn mở: kết quả `verified: false` mà status vẫn `completed` — kiểm "PHẢI LÀM" không chặn được báo cáo sai. Liên hệ lỗi "0901234567" vẫn còn trên máy ảo.

### [L-119] Vuốt ở chế độ SVG không né bàn phím / thanh ghim đáy / nút nổi — ĐÃ SỬA (10/12)
- Triệu chứng: vuốt có thể đi xuyên bàn phím (thành gõ lướt) hoặc bắt đầu trên thanh CTA ghim đáy nên không cuộn.
- Nguyên nhân gốc: `safe_swipe_in_norm` và `_keep_vertical_swipe_above_keyboard` chỉ chạy khi có cây XML.
- Cách sửa: `artemis/vision/svg_swipe.py` (mới): mép trên bàn phím từ `dumpsys window InputMethod` (`touchable region`, chỉ khi `mInputShown=true`), đo lúc observe và lưu `ctx.last_svg_keyboard_top`; dải cuộn = dưới thanh trên (15%), trên bàn phím, trên thanh nav (94%), trên phần tử rộng ≥ 50% nằm ở 30% đáy (Sticky Bottom CTA / Primary Action Bar), không cắt dải xuống dưới 35% màn; điểm đầu/cuối không nằm trên control nhỏ (FAB, icon). Nối vào `_translate_swipe` qua `_svg_safe_swipe`.
- Đo (`a9510ec9` step 4, bàn phím mở): vuốt 470 → 252 (0-1000), nằm trọn trên bàn phím.
- Test: `tests/unit/mcp/test_svg_swipe.py` (5 test).

### [L-120] SVG lưu cạnh ảnh không hiển thị trên giao diện (thiếu `xmlns`) — ĐÃ SỬA (10/12)
- Triệu chứng: SVG gửi AI (`traces/images/<hash>.svg`) mở bằng `<img>` không hiện gì.
- Cách sửa: route `/api/images/<hash>.svg` thêm `xmlns` khi phục vụ; cột "SVG gửi AI" cạnh ảnh Pre-Action trong từng bước (agent-stream).
- Test: `test_media_api_serves_the_observation_svg_with_xmlns`.

### [L-121] Chữ 2 ký tự thật ("AM", "PM", "OK") bị đổi thành icon → không có `data-i`, không chọn được AM (`091abac1`) — ĐÃ SỬA (10/12)
- Triệu chứng: hộp chọn giờ của Đồng hồ không có AM/PM/OK trong SVG; "OK" thành icon "brand ok ru"; model không đặt được giờ sáng.
- Nguyên nhân gốc: OCR đọc đúng cả ba, nhưng `assemble` coi mọi chữ 1–2 ký tự đứng riêng là icon bị đọc nhầm (luật cho "B", "ID", "O") và gộp chữ 2 ký tự chạm icon vào icon.
- Cách sửa: `_short_word` (`img_to_svg.py`): 2 chữ cái và hộp rộng ≥ 1.3 lần cao là từ thật (đo: AM 1.70, PM 1.51, OK 1.47; icon đọc nhầm có hộp gần vuông) → giữ là chữ, bỏ icon do bước dò icon vẽ đè lên chính nét chữ.
- Test: `test_two_letter_words_stay_text_but_square_misreads_become_icons`; ca ảnh thật "AM/PM/OK is a tappable element".

### [L-122] Bàn phím ảo bị đánh số từng phím: ~40 `data-i` sai tên, phím xoá không tên, phím hoàn thành đọc thành mũi tên (`8429154b`, `bcd41901`, `091abac1`) — ĐÃ SỬA (10/12)
- Triệu chứng: model bấm phím thay vì gõ; không biết phím nào là xoá; nhãn "Phone" trên dải gợi ý bị nhận là thanh trượt nên `input_text` bị từ chối "(SeekBar)"; SVG dài gấp 3–4 lần.
- Nguyên nhân gốc: bàn phím hệ thống là một phần của ảnh chụp, bộ chuyển vẽ nó như mọi nút khác.
- Cách sửa: `observe()` đo cạnh trên bàn phím (`dumpsys window InputMethod`, không đọc cây) trước khi dựng SVG; `build_svg_observation(img, kb_top)` bỏ mọi phần tử dưới cạnh đó và vẽ một hộp `data-kind="keyboard"` thay cho cả bàn phím. Chú giải dạy: gõ bằng `input_text`, xoá bằng `press_key("delete")`, xác nhận / sang ô sau bằng `press_key("enter")`, ẩn bàn phím bằng `back`, không bấm vào trong bàn phím. Màn Danh bạ có bàn phím: 56 → 13 phần tử, 10.9k → 2.9k ký tự.
- Test: `test_open_keyboard_is_folded_into_one_box_and_its_keys_are_not_elements`; ca ảnh thật "keyboard folded".

### [L-123] SVG không có con trỏ nhập: model không biết ô nào đang được gõ (`091abac1`) — ĐÃ SỬA (10/12)
- Triệu chứng: gõ "7" rồi "30" dồn cả vào ô Hour ("73", "77").
- Cách sửa: `artemis/vision/caret.py` tìm con trỏ trong từng ô (một vạch dọc mảnh ≥ 45% chiều cao ô, hai bên không có nét) và gắn `data-state="focused"` cho đúng một ô. Con trỏ nhấp nháy nên khoảng nửa số ảnh không thấy: khi đó không đánh dấu gì (không bao giờ đánh dấu sai ô); chú giải ghi rõ "ô không có dấu vẫn có thể đang focus".
- Test: `test_caret_bar_marks_the_focused_field_only`; ca ảnh thật "caret marks the Hour box focused".

### [L-125] Con trỏ đứng sát chữ bị OCR đọc thành chữ "l": "|00" → "loo"; ô đang focus không được đánh dấu (`f3e43cfc` step 6) — ĐÃ SỬA (10/12)
- Triệu chứng: ô Minute đang được gõ hiện `data-label="loo"`, không có `data-state="focused"`.
- Nguyên nhân gốc: (1) OCR đọc vạch con trỏ là một ký tự; (2) bộ dò con trỏ L-123 đòi hai bên vạch đều trống (con trỏ sát chữ số không qua) và coi viền sáng của ô đang focus là vạch thứ hai.
- Cách sửa (`vision/caret.py`): bỏ vạch sát mép ô (viền), chỉ cần một bên trống; tìm được con trỏ thì tô vạch bằng màu nền ô và đọc lại chữ của ô (`reread_without_caret`, OCR một dòng, chỉ chạy khi thấy con trỏ), sửa nhãn trong SVG (`_relabel`).
- Test: `test_caret_touching_text_inside_a_highlighted_border_is_found`; ca ảnh thật `clock_minute_caret_f3e43cfc.jpg`.
- Siết thêm (10/12): (1) chỉ đọc lại khi nhãn có ký tự giống con trỏ (`l|I!i1[]`), và chỉ nhận kết quả khi nó đúng bằng nhãn cũ bỏ ĐÚNG MỘT ký tự đó (so `o`/`0` như nhau: "loo" → "00"); kết quả khác (dài hơn, chữ khác) thì giữ nhãn cũ (`accept_reread`). (2) Con trỏ tắt lúc chụp: giữ ô focus của ảnh trước nếu bàn phím vẫn mở và bố cục ô/nút không đổi (lệch ≤ 4 px), quên ngay khi bàn phím đóng hoặc bố cục đổi (`StickyFocus`). Thời gian: dò con trỏ 4–15 ms/màn, đọc lại ~60 ms (chỉ khi cần). Test: `test_reread_is_taken_only_when_it_drops_one_caret_glyph`, `test_focus_is_carried_over_a_caret_off_frame_only_on_the_same_layout_with_keyboard_open`.

### [L-124] Công tắc đang BẬT trên giao diện tối đọc thành OFF → model bấm "bật" thực ra là tắt, bật/tắt qua lại (`4f5f3bff` step 9–11) — ĐÃ SỬA (10/12)
- Triệu chứng: báo thức 7:30 vừa lưu đang bật, SVG ghi `data-state="off"`, model bấm công tắc 3 lần.
- Nguyên nhân gốc: `_switch_state` lấy màu ở giữa công tắc làm màu rãnh; núm của công tắc bật (Material 3) to, phủ qua điểm giữa → "rãnh" chính là núm → đầu kia khác màu hơn → off.
- Cách sửa: `_knob_side_from_row` đọc dòng ngang qua tâm: núm là đoạn màu dài 0.4–1.05 chiều cao kẹp giữa hai đoạn rãnh cùng màu; lệch phải = on. Không tìm được thì quay về cách cũ.
- Test: `test_switch_with_a_big_knob_over_the_track_middle_reads_on`; ca ảnh thật `clock_alarm_switch_on_dark_4f5f3bff.jpg`.
- Kết quả chạy lại (`f3e43cfc`, 10/12): Đồng hồ tạo báo thức 6:45 AM đang bật, `verified: true`, 13 bước, ~3 phút 20 s (model quên chọn AM lần đầu, tự mở lại báo thức để sửa).

### [L-126] Ô đang gõ + tay cầm con trỏ thành thanh trượt 31%: ô Phone mất, `input_text` bị từ chối "(SeekBar)" (`e2eb8a81` step 8) — ĐÃ SỬA (10/12)
- Nguyên nhân gốc: viền dưới của ô = "đường ngang", giọt tay cầm con trỏ nằm trên nó = "núm" → `slider`; giọt nhô xuống dưới viền làm hộp bao dài ra nên `_notched_label` đo viền dưới sai hàng.
- Cách sửa (`img_to_svg.py`): `_framed_edge` — đường ngang mà hai đầu nối tiếp thành nét dọc cùng phía (cạnh của hình chữ nhật) không phải rãnh thanh trượt; `_notched_field` dò viền dưới thật trong 1/4 cuối hộp và cắt hộp về đó.
- Test: ca ảnh thật `contacts_phone_caret_handle_e2eb8a81.jpg` (không có slider, ô Phone là ô nhập).

### [L-127] Dán bị bàn phím nuốt (chỉ hiện chip clipboard), ô trống nhưng `input_text` báo thành công → liên hệ lưu không tên (`f6af3753` step 4) — ĐÃ SỬA (10/12)
- Nguyên nhân gốc: ở chế độ SVG `_verify_focused_text` luôn trả True (không đọc được ô), nên tầng gõ dự phòng (`send_text` của helper, `input text`) không bao giờ chạy.
- Cách sửa: `artemis/vision/typing_check.py` + `AdbDriver._svg_frame/_svg_landed`: chụp vùng trên bàn phím ngay trước và sau khi gửi chữ (ảnh 1/4, ô 8×8); y hệt → chữ chưa vào → sang tầng sau. Không chụp được → giữ câu trả lời cũ (không chặn oan).
- Test: `test_typing_check_sees_text_land_and_an_unchanged_screen`. Chạy lại `4df5f4ae`: tên và số vào đúng.

### [L-128] Icon bị OCR đọc thành chữ ngắn: bút chì Sửa + icon cài đặt liên hệ thành "01" rồi "gia" → AI không tìm thấy nút Sửa (`f6af3753`, `0b9ef75b`) — ĐÃ SỬA (10/12)
- Cách sửa (`_icons_read_as_text`, trước bước dò hình): dòng 1–3 ký tự mà mỗi ký tự rộng > 1.1× cao (1.6× nếu có chữ thường: "m", "w" vốn rộng) hoặc mực bên trong tách thành khối cách nhau > 0.6× chiều cao → không phải chữ, bỏ để bước dò icon thấy icon thật (ra `edit`, `user cog`).
- Test: ca ảnh thật `contacts_detail_edit_icon_f6af3753.jpg`, `contacts_detail_edit_icon_gia_0b9ef75b.jpg`; golden 134 pass. Chạy lại `4df5f4ae`: bấm `(edit icon)` đúng, sửa số 0911222333 → 0944555666, `verified`.

### [L-129] Thanh trượt: model đưa toạ độ pixel của SVG vào chỗ 0–1000 (x=420 px gửi thành 420‰), kéo 2 lần sai; thẻ `pick_item` vô lý "Media / Notification / Alarm volume" (`4f1308ab`) — ĐÃ SỬA (10/12)
- Cách sửa: `swipe(target=<data-i thanh trượt>, to_percent=P)` — executor tính đường kéo từ núm (`data-state`) tới điểm P% của rãnh (`svg_swipe.slider_drag`, `_slider_swipe`); prompt thêm 1 dòng. `find_comparable_items` bỏ các hàng là nhãn của slider/switch/checkbox/radio (cài đặt, không phải món để chọn).
- Test: `test_slider_drag_goes_from_the_knob_to_the_wanted_point_of_the_track`, `test_control_labels_are_not_items_to_pick`; fixture schema `swipe` cập nhật. Chạy lại `9084851b`: 70% trong 1 lần kéo (thực tế 11/15 = 73%), 5 bước, 2.3 phút (trước 4.5 phút).

### [L-130] Thông báo nổi (toast/snackbar) che thẻ vừa tạo → AI sửa nhầm báo thức có sẵn (`ce21fd03`) — ĐÃ SỬA (11/12)
- Triệu chứng: sau khi lưu báo thức, "Alarm set for…" che nửa dưới thẻ mới. SVG gộp chữ thông báo vào thẻ, "9:15" bị cắt đôi thành icon ("four", "number 5"); model chỉ thấy "9:00" của báo thức có sẵn, tưởng lưu sai và **sửa báo thức có sẵn** thành 9:15 PM.
- Nguyên nhân gốc: observation chụp ngay khi màn "ổn định" (thông báo đứng yên nên bước chờ ổn định coi là xong). Thông báo do app tự vẽ, `dumpsys window` không liệt kê (đã kiểm trên máy ảo), nên chỉ nhận được từ ảnh.
- Cách sửa (`artemis/vision/transient_message.py`, gọi từ `observation._wait_out_transient_message`): khối có chữ dạng viên thuốc thật (4 góc hộp lộ nền phía sau), màu nền trung tính, rộng ≥ 55% màn, thấp, nằm giữa ở nửa dưới → chờ (tối đa 4 s, chụp nhanh vùng đó mỗi 0.35 s) tới khi ≥ 35% điểm ảnh của vùng đổi màu → chụp lại, dựng SVG từ màn sạch, báo AI một dòng `Transient message (closed by itself…): "<chữ>"`. Khối không tắt = nút thật: nhớ (vị trí + chữ), không chờ lại.
- Bẫy đã gặp khi chạy thật: so bằng độ xám thì viên xám trên thẻ xanh chỉ lệch 14 (cùng độ sáng) → tưởng thông báo vẫn còn, chờ hết 4 s. Phải so theo màu và đếm tỷ lệ điểm ảnh đổi.
- Không bắt nhầm: 0/170 màn thật không có thông báo (Grab, Shopee, Danh bạ, Cài đặt, bàn phím, nút ghim đáy, nút nổi đè thẻ); bắt đúng 4/4 ảnh có "Alarm set…".
- Test: `tests/unit/mcp/test_transient_message.py` (4 test); ca ảnh thật `clock_alarm_toast_over_card.jpg` + kiểm form Danh bạ không bị bắt. Máy ảo: `007fe9ba` tạo 11:40 AM, chờ thông báo 1.9 s, `verified`, các báo thức có sẵn còn nguyên (trước: `fe96aca0` không chờ được, 285 s, `verified: false`; sau: 167 s).

### [L-131] Thông báo trượt từ trên xuống (heads-up) đè lên app: SVG chỉ có các mẩu bên trong, AI tưởng là nút của app (máy ảo, 11/12) — ĐÃ SỬA
- Triệu chứng: hẹn giờ Đồng hồ kêu khi đang ở Cài đặt → thẻ "-00:01 / Time's up / Stop / Add 1 min" che chữ "Settings". SVG không có khối nào bao cả thẻ, chỉ có các mẩu; Stop / Add 1 min trông như nút của trang Cài đặt. Thẻ này không tự tắt (đồng hồ kêu tới khi Stop) nên không chờ như toast được.
- Cách sửa (`artemis/vision/overlay_banner.py`, gọi từ `observation._mark_overlay_banner`): chỉ từ ảnh, không chữ. (1) So với ảnh lượt trước: một vùng phía trên đổi trong khi phần còn lại không đổi (≤ 1% ô) → có thứ vừa đè lên; (2) không có ảnh so sánh: thẻ đặc bo góc (không phải viên thuốc), có lề hai bên, ngay dưới thanh trạng thái, màu khác nền trang. Cả hai đều đòi "thẻ đặc": một màu chiếm ≥ 50% khung và khác nền — loại ô viền rỗng, hình nền chat hoa văn, nội dung trang vẽ lại, và vùng thông báo vừa rời đi. Khung được thu về vùng cùng màu lớn nhất (thông báo nền mờ phủ tối cả trang phía sau).
- AI nhận một dòng `Banner over the top of the screen, not part of this app (...): data-i 1, 2…: "<chữ>". Do not tap it unless the task is about it… swipe(target=<one of its data-i>, direction='down')`; phần tử trong thẻ có cờ `overlay`. `swipe` vào một phần tử `overlay` = vuốt lên ẩn thông báo (`hide_gesture`, `action_executor._banner_swipe`), không vuốt bên trong nút "Stop". Đo trên máy ảo: vuốt 280 px trong 200 ms đưa thông báo về thanh thông báo, trang không cuộn.
- Kích thước bắt được: rộng ≥ 60% màn (phải nằm giữa), cao ≥ ~1 dòng chữ (4.5% màn khi so ảnh, 6% khi chỉ theo hình dạng).
- Không bắt nhầm: 0/230 màn theo hình dạng, 0/298 cặp ảnh liên tiếp theo so ảnh; bắt đúng thẻ Đồng hồ (cả 2 cách) và thông báo "Săn vé lễ trao giải K-pop" nền mờ trong trace cũ (so ảnh).
- Test: `tests/unit/mcp/test_overlay_banner.py` (4 test); ca ảnh thật `settings_headsup_timer_banner.jpg` + form Danh bạ không bị bắt. Máy ảo `faece32f`: thông báo bật lên giữa task, AI đọc dòng thông báo, bấm BACK, rồi `swipe(target=2)` ẩn nó, đọc đúng pin 100% / Dark theme tắt, `verified`.

### [L-132] Chốt chặn "không bấm bước cấm" dựa vào XML (tắt lặng lẽ ở chế độ SVG) và danh sách chữ cố định — ĐÃ SỬA (11/12)
- Triệu chứng: ở chế độ SVG (`ui_hierarchy()` trả rỗng), `_guard_morphed_commitment` tắt hoàn toàn; nhánh XML của `_guard_commitment_block` tắt lặng lẽ; toàn bộ 7 chốt cam kết dựa vào regex cố định (`COMMITMENT_PATTERN`, `is_commitment_text`, `goal_forbids_commitment` — vi phạm AGENTS 2.7, gãy khi đổi ngôn ngữ/app). Thử hướng thay bằng hình học nút đáy (`y >= 0.70H`) cũng bộc lộ lỗ hổng: bỏ sót nút góc trên (`Save` ở Danh bạ) / hộp thoại giữa màn, bắt nhầm ô nhập liệu `outline` ở đáy (`Company`), và làm kẹt chế độ `forbid` ở nút trung gian.
- Nguyên nhân gốc: gộp việc kiểm soát lệnh cấm vào lời tự khai `rule_check` trong hội thoại dài của model lái ("vừa đá bóng vừa thổi còi") hoặc lệ thuộc danh sách chữ / vị trí cứng.
- Cách sửa (`artemis/mcp/tap_safety_judge.py`, `artemis/mcp/commitment_gate.py`, `artemis/agents/flash/commitment_gate.py`, `benchmarks/img_to_svg/test_wire_llm.py`, `artemis/vision/svg_observation.py`, `artemis/config/agent.py`):
  - Truyền `data_pos` từ SVG ra danh sách `elements`.
  - Thay toàn bộ regex chữ và kiểm XML bằng **Prompt 2 thẩm định độc lập (stateless)** dùng lại chính model đang chạy (`safety_judge` tùy chọn trong config), gửi `MUST NOT` + toàn bộ danh sách nhãn rút gọn của màn đang mở (bỏ phần tử `covered`, đánh dấu `TARGET`, tự gửi kèm crop ảnh quanh nút khi model hỗ trợ Vision) và prompt mô tả theo vai trò (0 từ khóa nút cứng).
  - Bộ lọc đảo ngược giảm số lần gọi Prompt 2 **chỉ bật khi luật là `no_commitment` thuần** (bỏ qua `radio`/`checkbox`/`switch`/`slider`, tab `data_pos`, `open_app`/`input_text`; **không** bỏ qua `image`), tắt hoàn toàn bộ lọc khi có `MUST NOT` cụ thể; kèm cache `safe` theo `(action, label, screen_signature)` và log `tap_safety_judge.jsonl`.
  - Kiểm pixel ảnh live **chỉ trong `bounds` phần tử đích** (ngưỡng dung sai + retry 1 lần sau 250 ms) cho cú bấm qua chốt và cú bấm giữa burst (`verify_live_target`), fail-closed khi không chụp được ảnh.
  - Chính sách thẻ hỏi tối giản: `rule_check="unsure"` chuyển qua Prompt 2 trước; Prompt 2 `forbid` từ chối luôn ở lần 1 (không bật thẻ, lần 2 ở `ask` mới hỏi); `unsure` hiện thẻ 2 nút `Cho bấm lần này` / `Không bấm` (bỏ "Luôn cho"). Gỡ sạch `COMMITMENT_PATTERN`, `is_commitment_text`, `goal_forbids_commitment` và nhánh `ui_hierarchy`.
- Test: `tests/unit/mcp/test_tap_safety_judge.py` (9 test), `tests/unit/mcp/test_commitment_gate.py` (8 test), hồi quy `mcp/ agents/ llm/` **1238 passed, 5 skipped** (chờ đo ngoại tuyến trên model thật & chạy máy thật).
- Bài học: không đoán vị trí nút nguy hiểm hay hardcode chữ; tách trọng tài độc lập không mang lịch sử lái máy và chỉ lọc đảo ngược cho đúng phạm vi luật.
- Rà soát sau khi làm (11/12, Claude) — 3 lỗi đã sửa:
  - Trích luật lỗi (`user_rules=None`) làm chốt về `allow` (mở hẳn) vì không còn danh sách chữ dự phòng → nay là `ask` khi đã thử trích luật; chỉ `allow` khi tắt trích luật trong config.
  - Lời dặn gõ giữa chừng không bật chốt và người chấm không thấy nó → `_note_user_instruction` cấu hình lại chốt; lời dặn trong lúc chạy đưa vào danh sách cấm gửi người chấm và tắt bộ lọc vô hại (`run_notes`, bỏ qua lời sửa "before start" vì đã nằm trong luật đã xác nhận).
  - Không hỏi được người dùng mà báo "người dùng đã từ chối" → câu báo fail-closed đúng nghĩa; lời từ chối nhớ theo nút + chữ ký màn (không chặn oan cùng nhãn ở màn khác). Thêm `erase_one_char`/`focus_and_clear_text` vào nhóm bỏ qua khi luật `no_commitment` thuần.
  - Test: 4 test mới trong `tests/unit/mcp/test_commitment_gate.py`; hồi quy **1241 passed, 5 skipped**.
  - Máy ảo (`b59ece51`, `cffb4bc8`, Qwen4-35B LAN): 4 lần chấm thật đều đúng `safe` (2.4–5.4 s/lần); AI tự dừng trước Save nên chưa kích hoạt đường chặn trên thiết bị. Chấm trực tiếp trên ảnh form thật: Save + "không lưu" → `forbid`, ô Name/Company → `safe`, Save + "không đặt hàng" → `safe` (1.4–2.7 s).
  - Rà soát chéo (agent Antigravity) — 2 lỗi biên, đã sửa: (1) cache `safe` của người chấm không gồm nội dung luật → lời dặn giữa chừng "đừng bấm X" không làm X bị chấm lại trên cùng màn; khoá cache nay gồm chữ ký `must_not` + `stop_when` (mọi đường đổi luật đều tự chấm lại, không phụ thuộc chỗ gọi xoá cache). (2) Lớp kiểm hệ chữ chỉ so với yêu cầu → tên riêng hệ chữ khác người dùng gõ trên thẻ sửa luật bị gỡ oan; mốc so nay gồm cả lời sửa. Test: `test_safe_cache_is_scoped_to_the_rules`, `test_script_in_user_correction_is_not_a_language_slip`; hồi quy 1247 passed.
  - Luật trích ra lẫn chữ Trung ("bất kể nút叫什么", `cffb4bc8`) — ĐÃ SỬA: lời nhắc bắt chèn nguyên cụm tiếng Anh "whatever the button says" vào luật tiếng Việt → model dịch nửa chừng / trộn ngôn ngữ. Lời nhắc nay chỉ yêu cầu một mệnh đề viết bằng ngôn ngữ của yêu cầu, không có cụm tiếng Anh để chép (bản trung gian còn chữ "wording" bị chép 1/6 lần — đã đổi). Lớp kiểm `foreign_scripts` (hệ chữ Unicode trong luật mà yêu cầu không có) → trích lại 1 lần, vẫn lẫn thì `strip_foreign_scripts`. Model thật: 6/6 lần sạch tiếng Việt. Test: 4 test mới trong `tests/unit/agents/test_flash_user_rules.py`; hồi quy 1245 passed. (Ngôi sao gộp với Save: đã sửa ở L-133.)

### [L-133] Icon viền mảnh + mép nút bên cạnh (hoặc hai nút sát nhau) bị gộp thành một khối `image` không nhãn — ĐÃ SỬA (11/12)
- Triệu chứng: form Danh bạ: icon ngôi sao (yêu thích) cạnh nút Save thành `image` 112×96 không nhãn, khung lấn sang mép trái nút Save; đồng hồ: hai nút AM / PM thành một `image` đè lên cả hai. Người chấm chốt chặn (L-132) không biết đó là nút gì → chỉ trả "chưa chắc" và hỏi người dùng; AI lái máy thấy một ảnh vô nghĩa.
- Nguyên nhân gốc: `detect_images` đánh dấu ô lưới 8 dp "bận" theo độ lệch sáng + số màu lượng tử hoá; nét khử răng cưa của icon viền mảnh và mép bo tròn của nút đều tạo ô "bận", `MORPH_CLOSE` nối chúng thành một khối đủ lớn → xếp loại ảnh.
- Cách sửa: `_loose_cluster` (`benchmarks/img_to_svg/img_to_svg.py`) — khối nhỏ (nhánh cuối của `detect_images`) không là ảnh khi đủ cả 3: nền (trung vị dải ~2 dp quanh khung) chiếm >= 40% khung; phần không phải nền, đã bỏ chữ OCR, tách thành >= 2 mảng >= (6 dp)²; 3 màu lượng tử hoá chiếm >= 83% khung (không tính chữ). Điều kiện màu giữ ảnh sản phẩm nhiều vật trên nền trơn (đôi giày, combo, khung video đo <= 0.80; vùng gộp nhầm >= 0.856). Bản đầu chỉ có điều kiện "nhiều mảng" làm mất 3 ảnh thật (giày n09, combo n04, video emu_s16) — đã bỏ.
- Đo A/B trên 74 màn (payload_grounding 42, img_to_svg/data 20, svg_regression 11, ảnh form): chỉ 7 màn đổi, đều là ca lỗi (5 ảnh Danh bạ + ảnh form: `image` → `icon '(star icon)'`; 2 ảnh đồng hồ: bỏ `image` đè AM/PM, AM/PM còn là phần tử có nhãn); 67 màn giống hệt cả phần tử lẫn chuỗi SVG.
- Người chấm (Qwen4-35B) trên ảnh form sau sửa: ngôi sao + "không thêm vào yêu thích" → `forbid`; + "không đặt hàng" → `safe`; + "không lưu liên hệ" → `safe`.
- Test: `benchmarks/img_to_svg/test_loose_cluster.py` (4 test ảnh dựng), `svg_regression_cases.py` thêm 4 kiểm L-133 (ngôi sao là icon, không `image` trên thanh trên, AM/PM không gộp, ảnh thẻ ở 0b9ef75b vẫn là `image`); bộ test `img_to_svg` 157 passed; hồi quy `mcp/ agents/ llm/` 1241 passed.
- Bài học: "nhiều vật rời nhau trên nền trống" một mình không đủ phân biệt (ảnh sản phẩm cũng vậy); phải kèm điều kiện màu phẳng, và đo A/B toàn bộ ảnh mẫu, xem tận mắt mọi phần tử đổi loại trước khi chốt.

### [L-134] Phần tử SVG "unchecked" / "unselected" bị gắn cờ `checked` / `selected` — ĐÃ SỬA (11/12)
- Triệu chứng: thẻ hỏi chọn lựa ghi "(selected)" cho MỌI lựa chọn (case_02: cả 4 mức đá, 2 size; n06: cả 11 bộ lọc). Trên 74 màn mẫu: 20 radio + 8 checkbox "unchecked" thành `checked=True`, 11 phần tử "unselected" thành `selected=True`. Chuỗi SVG gửi AI vẫn đúng; sai là cờ mà code đọc (thẻ lựa chọn, bộ nhớ form, chốt tick, bằng chứng hoàn thành).
- Nguyên nhân gốc: `svg_observation._element` so chuỗi con (`"checked" in state`), mà "unchecked" chứa "checked".
- Cách sửa: tách `data_state` thành từ (`state.split()`) rồi so nguyên từ.
- Test: `tests/unit/mcp/test_svg_element_state.py`; đo lại 9 màn: case_02 chỉ "Size M", "Bình Thường" đang chọn; n06 chỉ "Được đề xuất", "Khuyến mãi". Hồi quy 1251 passed.
- Bài học: trạng thái dạng chuỗi phải so nguyên từ; kiểm cờ bằng thống kê trên bộ ảnh mẫu (đếm theo cặp kind/state), không chỉ vài ca.

### [L-137] Radio viền mảnh (màn 720 px) bị nhận thành icon: chưa chọn → "(circle icon)", đã chọn → "(speaker icon)" — ĐÃ SỬA (11/12)
- Triệu chứng: màn Settings > Screen timeout trên máy ảo 720×1280. Lần `64905084`: thẻ hỏi không có tên nhóm vì các radio là "(circle icon)". Lần `b2456e20`: bấm "2 minutes" thành công (máy đã đổi sang 120000 ms) nhưng radio đã chọn hiện là "(speaker icon)", chữ "2 minutes" đứng riêng → AI không thấy trạng thái "đã chọn", bấm lại rồi gọi `ask_explorer` hơn 30 lần.
- Nguyên nhân gốc: `_radially_uniform` (`benchmarks/img_to_svg/img_to_svg.py`) đòi mọi vòng đo đồng tâm phải gần như trống (≤ 0.2) hoặc gần như đầy (≥ 0.8). Viền/chấm mảnh khử răng cưa làm vòng rơi đúng mép chuyển màu đọc ra 0.44 / 0.72 → bị coi là hình không đối xứng → icon.
- Cách sửa: vòng "nửa màu" được chấp nhận khi nó nằm giữa một vòng đầy và một vòng trống (mép chuyển màu), và vòng ngoài 1.5r phải là nền trống (để chữ "o" trong logo app — có chữ bên cạnh — không thành radio; gặp ở launcher n14 khi thử).
- Kiểm: A/B 74 màn mẫu — không màn nào thêm/mất phần tử (chỉ khung radio lệch 1–2 px). Ca hồi quy SVG mới `settings_screen_timeout_radios.png` (7 radio, không cái nào chọn) và `settings_screen_timeout_checked.jpg` (7 radio, "2 minutes" checked). Máy ảo `b7db72ed`: thẻ hỏi có nhóm "Screen timeout", chọn "5 minutes" → SVG ghi `data-state="checked"`, AI báo hoàn thành sau 9 lượt (máy = 300000 ms).
- Bài học: ngưỡng hình học phải thử trên màn độ phân giải thấp (720 px) chứ không chỉ ảnh 1080–1440 px; một trạng thái nhận sai làm AI lặp vô hạn — chốt lặp không chặn chuỗi `ask_explorer` giống nhau (còn mở).

### [L-138] Nút "X" đóng bảng trượt biến mất khỏi SVG (case_06, Play Store) — ĐÃ SỬA (11/12)
- Triệu chứng: bản 12 đúng case_06 ("đóng bảng cập nhật"), mọi lần chạy bản 13 đều sai: SVG không còn nút X.
- Nguyên nhân gốc: OCR đọc X thành chữ "X"; luật `_icons_read_as_text` (thêm sau bản 12) bỏ chữ đó để bước dò icon thấy icon — bước dò icon có thấy, nhưng `drop_cut_by_sheet` (`glyph_icons.py`) bỏ tiếp: lớp nền tối phía trên bảng trượt bị nhận thành "tấm phủ" có hộp kéo xuống tới góc bo của bảng (y=328), chạm đỉnh nút X (y=329) → bị coi là "mảnh bắt đầu ở mép dưới tấm phủ".
- Cách sửa: luật "chạm mép dưới tấm phủ" chỉ áp khi dải ngay trên phần tử thật sự có màu tấm phủ (`_sheet_above`, đo trên ảnh).
- Kiểm: 75 màn mẫu chỉ case_06 đổi (+ `(close icon)`); ca hồi quy `play_update_sheet_close_x.jpg`; chạy lại case_06 ở 4 cách gửi × 2 lần: đều đúng.

### [L-139] Form web (Chrome, trang thử `benchmarks/device_pages/hard.html`) trên máy ảo: radio/checkbox viền mảnh không được nhận, chữ "Ít" thành icon, dấu "*" tiêu đề đọc thành ký tự lạ — ĐÃ SỬA (11/12)
- Triệu chứng (`f6b2afe6`, `4b86e24c`): radio Chrome vẽ thành ô nét đứt "(circle icon)"; radio đã chọn có vòng focus thành "(speaker icon)" → AI bấm lại 3 lần; checkbox Chrome thành "(square icon)" nên thẻ hỏi thiếu nhóm Topping, Ghi chú; nhãn 2 chữ "Ít" cạnh radio thành icon nên hàng đó mất; tiêu đề "Lượng đá *" ra "Lượng đá 4" / "Lượng đá +" / "Kích cỡ x" → thẻ lặp nhóm.
- Nguyên nhân gốc: viền radio Chrome nằm sát mép khung (r ≈ 0.92–0.96), ngoài các vòng đo; ảnh JPEG làm mờ thêm. Viền checkbox 2 px bo góc, nằm ngoài vị trí đo viền (10% khung). Luật "chữ ngắn → icon" không xét chữ đứng cạnh radio/checkbox. OCR đọc dấu "*" nhỏ thành một ký tự rời.
- Cách sửa (`benchmarks/img_to_svg/img_to_svg.py`): `_edge_ring` đo viền theo từng góc trong dải 0.84–1.0 bán kính, chỉ cho khung tròn (tỉ lệ 0.9–1.11); vòng ngoài mờ của radio đã chọn được nhận khi `_edge_ring` ≥ 0.8; `_square_border` thử thêm vị trí viền 1–3 px khi lõi ô trống hoặc một màu (`_plain_inside`, để icon vẽ trong ô vuông bo như camera Shopee không thành checkbox); `by_control` giữ chữ ngắn cạnh radio/checkbox. `artemis/agents/flash/svg_choice.py`: `_split_mark` bỏ ký tự lẻ (dấu, chữ thường) sau tiêu đề, giữ chữ số và chữ hoa (số thứ tự nhóm "Chọn Ly 2"); `form_probe._stem_twin` gộp "Lượng đá 4" với "Lượng đá" khi cùng các lựa chọn.
- Kiểm: 75 màn mẫu không màn nào đổi (bỏ được 3 ca nhận nhầm của bản thử đầu: logo launcher, camera Shopee, icon thư mục); ca hồi quy `chrome_form_short_label_it.png`, `chrome_form_checked_radio_focus.png`, `chrome_form_checkboxes.png`; `test_flash_svg_choice.py` (3 test). Máy ảo `f350dfdd`: chọn đúng 8/8 mục của form 7 nhóm, có hàng bị thanh đáy che 50%.

### [L-140] Chốt vòng lặp không chạy ở chế độ SVG — ĐÃ SỬA (11/12)
- Triệu chứng: AI vuốt xuống/lên xen kẽ 20 lượt (`f6b2afe6`), gọi `ask_explorer` hơn 30 lần (`b2456e20`) mà không bị dừng.
- Nguyên nhân gốc: `LoopGuard.note` lấy màn từ `ctx.last_raw_observation` (cây XML), ở chế độ SVG luôn `None` → `screen_content_key` trả `None` → không đếm thao tác nào.
- Cách sửa: `loop_guard.guard_screen(ctx)` lấy danh sách phần tử SVG (`ctx.last_svg_observation`) khi không có cây; `runner.py` dùng hàm này. Lời nhắc `form_options` nói rõ hệ thống tự cuộn gom nhóm, AI không cần cuộn trước khi hỏi.
- Test: `test_guard_screen_falls_back_to_svg_elements`, `test_svg_swipe_down_up_oscillation_is_stopped`. Máy ảo `4b86e24c`: chốt đã dừng task khi AI bấm lại radio 3 lần.

### [L-141] Danh sách sản phẩm: lưới thẻ không được nhận, tên món gõ tay bị coi là "chưa chọn" — ĐÃ SỬA (11/12)
- Triệu chứng (trang thử `benchmarks/device_pages/list.html`, lưới 2 cột, Chrome): thẻ `pick_item` rỗng; gõ tay "Khăn choàng len" (món chưa hiện) thì AI cuộn tới, nhưng cú bấm bị chốt "món chưa hỏi" chặn và hỏi lại (`2bb503e0`); mở xong AI lại hỏi lần nữa (`61c12550`); bước kiểm hoàn thành từ chối 3 lần ("người dùng chưa chọn", chuỗi mẫu `Đã mở: <tên sản phẩm>`, mục "đã hỏi người dùng" không có trên màn) (`538f1b51`).
- Nguyên nhân gốc: `svg_comparable_items` chỉ nhận ảnh thumbnail cùng cỡ; thẻ có ảnh màu nhạt ra một khung `outline` chứa cả tên + giá. Câu trả lời gõ tay của `pick_item` không ghi vào `_chosen_pick_items`, thông báo gửi AI và `_open_choice_kind` coi là "không chọn". Chuỗi trích dẫn có chỗ trống bị đòi nguyên văn. Việc hỏi người dùng không có bằng chứng do hệ thống ghi.
- Cách sửa: `svg_choice.py` nhận cả khung thẻ có nhãn (`_card_name`: phần chữ trước token giá/số), so cỡ theo chiều rộng cột. `choice_handler.py`: tên gõ tay là món đã chọn (ghi `_chosen_pick_items`, không mở lại `_open_choice_kind`, thông báo riêng "tìm bằng ô tìm kiếm hoặc cuộn rồi mở, không hỏi lại"); ghi bằng chứng `ask_user_choice …` khi người dùng trả lời. `tap_guards.py`: khớp cả khi gõ một phần tên. `runner.py`: chuỗi trích dẫn có `<…>` chỉ cần phần cố định trên màn. `user_rules.asked_user_covered`.
- Test: `test_product_cards_read_as_framed_boxes_count_as_comparable_items`, `test_typed_pick_of_an_item_not_on_the_card_lets_the_tap_through`, `test_check_citing_the_question_asked_is_covered_by_the_recorded_answer`, `test_quoted_template_with_placeholder_is_present_when_its_fixed_part_is_on_screen`. Máy ảo `ef490a19`: hỏi 4 món đang thấy, gõ món ở cuối danh sách → AI tự cuộn 3 lần, mở đúng, 8 lượt (trước 11–28 lượt hoặc hỏi lại).

### [L-142] Thẻ sản phẩm trong SVG: hình vẽ mất tên/giá, chữ thanh tab bị gom vào thẻ — ĐÃ SỬA (14/12)
- Triệu chứng (`ef490a19`, trang `benchmarks/device_pages/list.html`): ở giao diện, SVG bước 3, 5, 6 chỉ còn khung thẻ trống, không thấy tên và giá, dù AI vẫn chọn đúng món. Bước 5: thẻ "Khăn choàng len", "Túi đeo chéo" chứa cả "Trang chủ", "Giỏ hàng", "Tôi" của thanh tab đáy.
- Nguyên nhân gốc (`benchmarks/img_to_svg/card_group.py`): (1) nhóm `<g data-kind="card">` được ghi tại vị trí dòng ảnh, tức đầu file; các khối nền trắng (dải tên + giá) ghi sau nên vẽ đè lên chữ. AI đọc SVG dạng văn bản nên vẫn thấy chữ, chỉ hình vẽ bị che. (2) Mọi phần tử nằm trong cột ảnh, cách đáy ảnh dưới 0.6× chiều cao ảnh đều thành thành viên thẻ, kể cả hàng tab đáy và một thanh khuyến mãi riêng (case_13 "30% off flash deals").
- Cách sửa: nhóm thẻ ghi tại vị trí dòng cuối cùng của nó (thứ tự đọc các thẻ giữ nguyên); dưới ảnh, dòng đầu được cách xa như cũ (chú thích món), các dòng sau phải liền nhau (khoảng trống ≤ 1.5× chiều cao dòng).
- Kiểm: 62 màn mẫu chỉ case_13 đổi (bỏ thanh khuyến mãi ra khỏi thẻ, đúng); `test_card_group.py` thêm 2 test; vẽ lại 6 màn của `ef490a19` bằng Chrome: đủ tên, giá.

### [L-143] Ô tìm kiếm đang gõ bị AI hiểu là sản phẩm tìm thấy — ĐÃ SỬA (14/12)
- Triệu chứng (`3fead57a`, Gemini 3.1 flash-lite, `benchmarks/device_pages/list.html`): AI gõ "Khăn choàng len" vào ô tìm kiếm, trang lọc ra đúng chiếc khăn nhưng bàn phím và thanh tự điền che gần hết; AI bấm vào chính ô tìm kiếm (tưởng là thẻ sản phẩm) rồi báo thất bại.
- Nguyên nhân gốc (`artemis/vision/svg_observation.py`, `artemis/vision/caret.py`): (1) ô đang gõ được ghi là `block` với `data-label` = chữ vừa gõ, giống hệt một nút/món tên "Khăn choàng len"; khối nền trang bao quanh ô còn lấy luôn chữ đó làm tên. (2) Khung hình đó con trỏ nhấp nháy đang tắt và trang vừa đổi bố cục (lọc danh sách), nên bộ nhớ ô đang gõ (`StickyFocus`) quên ô, không có `focused`.
- Cách sửa: khi bàn phím mở, ô đang gõ được ghi `data-kind="input"`, chữ đã gõ ở `data-value` (chú giải: không phải kết quả/món/nút, kết quả thường nằm dưới bàn phím, `press_key("back")` để xem); khối bao quanh ô mang đúng chữ đó bị bỏ tên. `input_text` báo điểm vừa gõ cho `caret.sticky.note_typed`, nên khi không thấy con trỏ, ô nhỏ nhất chứa điểm đó vẫn được coi là ô đang gõ (quên khi bàn phím đóng).
- Test: `tests/unit/mcp/test_svg_element_state.py` (3 test mới). Máy ảo `ff7ffdd1`: lượt 3 SVG có `data-kind="input" data-value="Khăn choàng len"`, AI bấm BACK, bấm đúng thẻ khăn, trang hiện "Đã mở: Khăn choàng len", 5 lượt.

### [L-144] Nút nổi tròn (nút chat) trên nền trơn bị thêm một khối IMG đè lên — ĐÃ SỬA (14/12)
- Triệu chứng (`79d5fb64` bước 4–5, `benchmarks/device_pages/list.html` sau khi lọc còn 1 món): ngoài phần tử nút `(mail dot icon)` vẫn đúng, SVG có thêm `<g data-kind="image">` 144×128 phủ đúng chỗ nút; giao diện vẽ ô IMG lên trên, trông như mất icon. Bước 2 không bị vì sau nút là ảnh sản phẩm.
- Nguyên nhân gốc (`benchmarks/img_to_svg/img_to_svg.py`, `detect_images`): mép khử răng cưa của đĩa tròn và bóng đổ mờ quanh nút làm các ô lưới 8 dp "bận" nhiều màu; MORPH_CLOSE nối thành một khối đủ lớn nên thành ảnh. `_loose_cluster` (L-133) không bắt vì đây là MỘT vật, không phải nhiều vật rời.
- Cách sửa: hàm `_flat_button`: vật duy nhất trong khung (so với nền dải quanh) là một mảng đặc (bao lồi lấp >= 70% khung bao), một màu chiếm >= 75% và 3 màu lượng tử >= 88% điểm ảnh của vật, phần ngoài vật chỉ là nền/bóng gần xám → không phải ảnh. Chỉ hình học và màu.
- Kiểm: 79 màn mẫu + ca hồi quy, chỉ 2 khung đổi: nút chat này và ảnh đại diện chữ "T" tô phẳng (emu_s01; phần tử vẫn còn từ nhánh dò khác). `test_loose_cluster.py` thêm 2 test (nút phẳng + bóng → không ảnh; đĩa ảnh nhiều màu → vẫn ảnh); ca hồi quy `chrome_list_fab_plain_bg.jpg`.

### [L-145] Ô nhập chưa gõ không được ghi là ô nhập trong SVG — ĐÃ SỬA (14/12)
- Triệu chứng: đo trên 62 màn có XML, ô nhập (EditText) chỉ 6/16 thành khung bấm được và không ô nào được ghi là ô nhập; thanh tìm kiếm, ô form có chữ gợi ý hiện như một khối/nút có nhãn. AI chỉ đoán qua chữ gợi ý.
- Nguyên nhân gốc: bộ chuyển SVG không có loại "ô nhập"; chỉ ô đang gõ được nhận (con trỏ / bàn phím, L-143).
- Cách sửa: module mới `artemis/vision/input_fields.py` (`find_input_fields`, gọi trong `svg_observation.build_svg_observation`): khối/khung rộng >= 45% màn, cao 30–80 dp, một dòng chữ lệch trái còn chỗ trống bên phải, không tô màu đậm, không chữ căn giữa, không vắt ngang phần tử khác; VÀ có icon tìm kiếm/micro bên trong, HOẶC chữ gợi ý xám trung tính (tương phản < 160, không màu) bắt đầu sát mép trái trên khối sáng. SVG ghi `data-kind="input"` (giữ `data-label` = chữ gợi ý / nội dung), phần tử có `editable=True`; chú giải cho AI cập nhật.
- Kiểm: 80 màn mẫu + ca hồi quy: 14 ô nhập, xem ảnh đều đúng, 0 nhận nhầm (các ca nhầm của bản thử đã loại: nút CTA, nút xám "Add to Basket", thẻ sự kiện lịch, dòng chữ xanh, toast). Ô tìm của `benchmarks/device_pages/list.html` cũng nhận. `tests/unit/mcp/test_input_fields.py` (5 test).
- Còn sót (chưa làm): ô trống không chữ (case_10 nền tối, emu_s19), ô chỉ có gạch chân (grab_s04, grab_s05), ô số lượng nhỏ (Shopee), thanh địa chỉ Chrome; ô tối không icon (để tránh nhầm toast).

### Lỗi SVG còn mở (chưa sửa, dùng để kiểm bộ chuyển mới)
- Form Chrome (`f350dfdd`): thẻ hỏi còn nhóm giả "Sữa tươi" (tiêu đề nhóm đã cuộn khuất, lựa chọn đầu bị lấy làm tiêu đề), "Lượng đá 4" khi chỉ một màn thấy tiêu đề; AI vẫn tự cuộn 7 lần trước khi hỏi dù lời nhắc nói không cần.
- Lưới sản phẩm: ảnh thẻ bị nút nổi che (món "Mũ lưỡi trai") thì không thành ảnh; bấm theo tọa độ vào ảnh không nhãn bị người chấm (L-132) trả "chưa chắc" → hỏi thêm 1 lần.
- Thông báo nổi có màu nhấn (snackbar xanh/đỏ tuỳ app) hoặc góc không bo tròn hết: chưa được chờ (L-130 chỉ nhận viên thuốc màu trung tính). Toast hệ thống "… pasted from your clipboard" (có icon app) hiện cũng chưa được nhận.
- Banner (L-131) hẹp hơn 60% màn, nằm lệch một bên, hoặc trượt xuống cùng lúc màn đổi (AI vừa bấm chuyển trang) và có màu gần nền trang: chưa bắt được. Cú bấm rơi đúng lúc thông báo vừa trượt xuống (giữa lúc chụp và lúc bấm) vẫn có thể trúng thông báo (`faece32f` lượt 3).
- `ask_explorer` ở chế độ SVG trả ứng viên không có thật (`[22]` ở [88, 799], `0b9ef75b`). Gặp lại `b59ece51` bước 6: trả cùng `[14]` (icon chevron) cho cả First name / Last name / Phone → "Gate Test" gõ vào ô Company; kiểm hoàn thành vẫn ✓ vì chỉ thấy giá trị có trên màn, không kiểm đúng ô.
- "+1" trong ô SĐT đọc thành icon "plus one" / chữ "Sy"; giá trị đang gõ bị OCR cắt ("Svg Test The" → "Svg Test", thêm mảnh "TE", "he").
- Đồng hồ: bấm lại ô "77" 3 lần không đổi màn mà chốt lặp không chặn (`091abac1`); model bấm OK trước khi chọn AM (`f3e43cfc`, tự sửa được) — lỗi suy luận.
- Kết quả chạy lại sau sửa (`bcd41901`, 10/12): Danh bạ tạo "Svg Two" / 0907654321 đúng, `verified: true`, 9 bước.
- Chữ ghép sai dòng: "contact" + "Svg Test" → "contactSvg Test" khi trang cuộn dưới thanh tiêu đề.
- Thời gian ảnh → SVG: 1–6 s/màn trên laptop (OCR ~1 s, shapes ~2.5 s, icon ~1 s); mục tiêu bản mới ~1 s.
- Máy ảo: `-gpu host` (NVIDIA PRIME) crash "Failed to find emulated EGL config 6"; chạy được với `-gpu swiftshader_indirect`.


### [L-146] Ô nhập không có chữ (ô trống, ô chỉ gạch chân, ô nền tối) không được ghi là ô nhập — ĐÃ SỬA (14/12)
- **Triệu chứng:** trang thử `benchmarks/device_pages/inputs.html`: ô Email/Mật khẩu trống có viền không có phần tử nào (không bấm được bằng index); ô "Thành phố" chỉ có đường gạch chân cũng vậy; ô nền tối "Không bắt buộc" không được ghi là ô nhập (luật L-145 cấm gợi ý trên nền tối để tránh toast).
- **Nguyên nhân gốc:** bộ chuyển vẽ khung trống và đường kẻ nhưng chỉ đánh số khung có chữ; luật L-145 chỉ xét khung có chữ/icon.
- **Cách sửa** (`artemis/vision/input_fields.py`, `svg_observation._add_textless_fields`):
  - khung trống cỡ ô nhập (rộng ≥45%, cao 30–80 dp, không màu đậm, không chứa phần tử) có **nhãn form ngay phía trên** (dòng chữ sát trên, thẳng mép trái) → đánh số mới, `data-kind="input"`, nhãn = nhãn form. Không có nhãn (khung chờ tải) → bỏ qua;
  - đường kẻ ngang có lề hai bên, rộng ≥40%, xám trung tính đậm hơn nền phía trên ≥25 → ô gạch chân: chữ ngay trên nó (bắt đầu tại mép trái hoặc sau icon) là ô nhập; trống mà có nhãn form phía trên → thêm phần tử mới;
  - khung nền tối có chữ gợi ý được nhận khi có nhãn form ngay phía trên (toast không có).
- **Đo:** 80 màn mẫu + 2 ảnh trang thử: 17 ô nhập, xem ảnh từng cái đều đúng, 0 nhận nhầm (đã loại: dải chuyển màu xám ở sheet Grab, rãnh thanh trượt âm lượng, đường kẻ chạy tới mép màn). Thêm được thanh số điện thoại Grab (grab_s04) và thanh tìm dạng gạch chân (grab_s05).
- **Còn sót:** ô số lượng `- 1 +`, thanh địa chỉ Chrome, ô trống không có nhãn phía trên.
- **Test:** `tests/unit/mcp/test_input_fields.py` (2 test mới); ca SVG `chrome_inputs_form.png`, `chrome_inputs_form_dark.png` (kiểu `inputs`). Máy ảo: `f9e83ed3` điền đúng 4 ô trong 8 lượt, không bấm "Tạo tài khoản".

### [L-147] `ask_explorer` luôn lỗi ở chế độ SVG ("'str' object has no attribute 'get'") — ĐÃ SỬA (14/12)
- **Triệu chứng:** mọi lần gọi `ask_explorer` đều lỗi (trace `5b23ce4a`, và cả các trace cũ `b2456e20`, `64905084`, `f6af3753`, `e2eb8a81`); AI gọi lại liên tục.
- **Nguyên nhân gốc:** chế độ SVG lưu bản text SVG vào cột `ui_tree` của Data Engine; `_build_fused_hierarchy` coi nó là danh sách node và duyệt từng ký tự.
- **Cách sửa:** `artemis/agents/explorer/run_setup.py` chỉ dùng `ui_tree` khi là list, và chỉ giữ phần tử dict. `artemis/tools/explorer_tool.py` ghi kèm traceback khi Explorer lỗi.
- **Test:** `test_svg_observation_text_stored_as_ui_tree_is_not_fused_char_by_char` (`tests/unit/agents/test_explorer_prepass.py`).

### [L-148] Mép bàn phím đọc sai khi vùng chạm của bàn phím có mảnh nổi nhỏ — ĐÃ SỬA (14/12)
- **Triệu chứng:** form Chrome trên máy ảo: gõ vào ô Mật khẩu/Họ tên báo "Could not confirm ... still reads empty" dù chữ đã vào; AI gõ lại nhiều lần (trace `53484f32`). SVG cũng gộp mọi thứ dưới y≈334 thành "bàn phím".
- **Nguyên nhân gốc:** `dumpsys window InputMethod` trả `touchable region=SkRegion((16,334,128,446)(0,1184,720,1280))`: một mảnh nổi nhỏ đứng trước bàn phím; `parse_keyboard_top` lấy đỉnh hình chữ nhật đầu tiên (334). Bước kiểm "chữ đã vào" chỉ so vùng trên 334, không chứa ô đang gõ.
- **Cách sửa:** `artemis/vision/svg_swipe.parse_keyboard_top` lấy đỉnh của các mảnh rộng ≥80% mảnh rộng nhất.
- **Test:** `test_keyboard_top_ignores_a_small_floating_piece_listed_first` (`tests/unit/mcp/test_svg_swipe.py`).

### [L-149] OCR đọc sai chữ vừa gõ, AI gõ lại mãi — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `d2075d46`: "test@example.com" được OCR đọc thành "test dexample.com"; AI cho là gõ sai và gõ lại 6 lần.
- **Nguyên nhân gốc:** giá trị của ô đang gõ chỉ lấy từ OCR; OCR hay đọc nhầm ký tự đặc biệt (`@` → ` d`).
- **Cách sửa:** `input_text` báo cả chữ đã gõ cho `caret.sticky.note_typed(point, text)`; khi ô đang focus chứa điểm gõ và chữ OCR đọc gần giống chữ đã gõ (bỏ khoảng trắng, không phân biệt hoa thường, tỉ lệ giống ≥0.8), SVG ghi chữ đã gõ (`svg_observation.typed_read_matches`, `_relabel_any`). Mật khẩu (dấu chấm) không giống nên giữ nguyên. Quên khi bàn phím đóng.
- **Test:** `test_a_close_ocr_read_of_the_field_input_text_just_typed_is_that_text` (`tests/unit/mcp/test_svg_element_state.py`).


### [L-150] Xoá chữ trước khi gõ bôi đen cả trang khi không có ô nào đang chọn — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `d2075d46` (form Chrome): AI bấm vào nhãn ("Email") thay vì ô nhập; bước xoá chữ gửi Ctrl+A → bôi đen toàn trang; phím Delete sau đó có thể xoá nhầm nội dung khác.
- **Nguyên nhân gốc:** `AndroidAdbDriver._clear_focused_field` luôn gửi `keycombination 113 29` (Ctrl+A) khi helper không xoá được, kể cả khi không có ô nhập nào giữ bàn phím.
- **Cách sửa:** chỉ gửi Ctrl+A + Delete khi `dumpsys input_method` báo bàn phím đang mở (`_keyboard_shown`); không đọc được thì giữ cách cũ. Phím xoá lùi vẫn chạy (ô có bàn phím riêng của app vẫn xoá được).
- **Kiểm trên máy ảo:** bấm nhãn "Email" rồi xoá: lệnh mới không bôi đen gì; lệnh cũ trên cùng màn bôi đen cả trang.
- **Test:** `tests/unit/mcp/test_clear_field_select_all.py` (3 test).

### [L-151] `ask_explorer` gửi ảnh chụp cho model; ô trống nền tối không có phần tử — ĐÃ SỬA (14/12)
- **Triệu chứng:** tầng flash của Explorer gửi ảnh chụp cho model dò vật thể (trái quy định chỉ gửi SVG cho AI), và cấp số mới cho kết quả ([22]) có thể trùng số `data-i` của SVG. Trace `198e078e`/`d4a88643`: AI gõ "Ghi chú" vào ô "Mã giới thiệu" vì ô Ghi chú (trống, nền tối) không có phần tử nào.
- **Nguyên nhân gốc:** (1) `explorer_tool.locate` → `_run_flash` → object detection trên ảnh. (2) Ô trống nền tối được bộ chuyển vẽ thành nét `shape`, không phải khung `block`/`outline`, nên luật L-146 không xét.
- **Cách sửa:**
  - module mới `artemis/agents/explorer/svg_locate.py`: ở chế độ SVG, `McpActionExecutor._ask_explorer` gửi câu hỏi + đúng bản SVG chữ mà AI đang thấy cho model (vai trò `explorer`), model trả JSON các `data-i`; chỉ giữ số có thật, tọa độ lấy từ phần tử. Không có ảnh nào.
  - `input_fields.empty_field_boxes` xét thêm khung `shape` (so trùng bằng IoU để khung nằm trong cả khối nền vẫn được xét); `_add_textless_fields` thêm khung có số cho chúng.
- **Đo:** 80 màn mẫu không đổi; ảnh trang thử nền tối nhận thêm ô "Ghi chú".
- **Kiểm trên máy ảo:** `9fa76513`: Explorer trả "không thấy, cần cuộn" → AI cuộn → gõ đúng ô Ghi chú; log không có dữ liệu ảnh. `eff188b1`: điền đúng 4 ô form.
- **Test:** `tests/unit/agents/test_explorer_svg_locate.py` (5 test); ca SVG `chrome_inputs_form_dark.png` cập nhật.
- **Trang thử:** toast của `inputs.html` tự tắt sau 3 giây (toast đứng yên mãi không có trên app thật và che ô).


### [L-152] Vuốt trúng thanh gợi ý tự điền của app nằm sát trên bàn phím — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `eff188b1` lượt 11: cú vuốt bắt đầu ở y=602 trúng thanh tự điền của Chrome (chip email đã lưu, icon chìa khoá/thẻ/vị trí, y 553–682), cuộn thanh đó thay vì trang.
- **Nguyên nhân gốc:** `dumpsys` chỉ cho mép trên của bàn phím (682); thanh tự điền do app vẽ ngay trên bàn phím, không thuộc cửa sổ bàn phím. `scroll_band` chỉ cắt thanh ghim đáy nằm dưới 70% màn.
- **Cách sửa:** `artemis/vision/svg_swipe.scroll_band`: các phần tử bám sát mép trên bàn phím (đáy cách mép ≤3% màn, đỉnh trong dải 12% màn phía trên) được coi là đi cùng bàn phím; vùng vuốt dừng trên đỉnh của chúng.
- **Kiểm trên máy ảo:** cú vuốt tính ra (360,502→291) cuộn trang, thanh tự điền không đổi.
- **Test:** `test_swipe_does_not_start_on_an_app_bar_drawn_right_above_the_keyboard`, `test_a_field_far_above_the_keyboard_is_not_taken_for_its_accessory` (`tests/unit/mcp/test_svg_swipe.py`).


### [L-153] Dọn code thời XML (không còn chạy được ở chế độ chỉ SVG) — XONG (14/12)
- **Bối cảnh:** lúc chạy, `svg_mode()` luôn đúng; mọi nhánh đọc cây XML chỉ còn được unit test bật lại (`tests/conftest.py` ép `_svg_mode=False` cho toàn bộ unit test). Nghĩa là test đang kiểm một đường không bao giờ chạy thật.
- **Đã xoá:**
  - `observation.py`: nhánh dựng danh sách từ XML + OCR (`_flash_ocr_list`, `_xml_lags_pixels`, `_local_ocr`, `_gap_ocr`, `_publish_raw_observation`, `has_large_scrollable`).
  - `adb_driver.py`: đọc cây UI khi chụp màn, `_verify_focused_text`, nhánh XML khi dán/gõ; `get_ui_elements()` luôn trả `[]`.
  - `actuators/adb.py`: kiểm ô đang focus qua XML (`_wait_for_focused_input`).
  - `flash/runner.py`: gửi ảnh chụp cho model (`_send_image`, `_image_block`, đánh dấu SoM, thu nhỏ ảnh, ảnh cắt "trước thao tác").
  - `action_executor.py`: `ask_explorer` dự phòng gửi ảnh (giờ chưa có SVG thì báo "observe first").
  - `read_hierarchy.py`: công cụ `get_ui_hierarchy` luôn báo đã tắt.
  - `svg_observation.py`: `set_svg_mode` / `_svg_mode` (không còn cách bật lại XML).
- **Test:** `tests/conftest.py` thôi ép XML; xoá các test chỉ kiểm đường XML/gửi ảnh (xml_lag, scroll_container, OCR trộn XML, gửi ảnh cho model, entry-tap XML, Explorer gửi ảnh, đọc cây UI); sửa test tail của runner cho đúng "chỉ SVG, không ảnh".
- **Còn giữ (chưa xoá, cần xem riêng):** các hàm tiện ích không còn ai gọi ở runtime nhưng còn test riêng (`draw_som_marks`, `draw_missed_tap_ring`, `filter_ui_hierarchy`, `fuse_ocr_with_xml`, nhánh Pro/Explorer `pro`/`ultra`).
- **Kiểm:** hồi quy AGENTS 1271 passed; toàn bộ `tests/unit` chỉ còn đúng 8 lỗi có sẵn ở bản đã commit (launch_app, replay_state, autopilot, eval_labeling, l1_l4) — không lỗi mới.


### [L-154] Thanh tự điền của Chrome bị coi là ô đang gõ; vuốt vẫn trúng thanh đó — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `0bc85657` (`inputs_fill`): sau khi gõ mật khẩu, AI hỏi `ask_explorer` ô "Họ và tên"; Explorer chỉ [11] = thanh tự điền của Chrome (khung (0,497)-(720,622), giá trị "On" = OCR biểu tượng chìa khoá) được ghi `data-kind="input" data-state="focused"`; AI gõ "Nguyen Van A" vào đó → chữ rơi vào ô Mật khẩu (đang focus). Bước 9 vẫn vuốt từ y=602, trúng thanh này.
- **Nguyên nhân gốc:** (1) `caret.StickyFocus` nhớ điểm đã gõ (L-143); Chrome cuộn ô Mật khẩu lên khi gõ, thanh tự điền nằm đúng chỗ ô cũ, nên "khung nhỏ nhất dưới điểm đã gõ" là thanh đó. (2) L-152 chỉ cắt phần tử bám sát mép bàn phím (≤3% màn); thanh này cách mép 60 px (kb_top 682 theo dumpsys, đáy thanh 622).
- **Cách sửa:** `caret._keyboard_accessory`: khung chạy hết bề ngang và có đáy trong 15% màn phía trên mép bàn phím không bao giờ là ô đã gõ (`StickyFocus.update/_typed_field` nhận thêm `kb_top, width, height`). `svg_swipe.scroll_band`: thanh hết bề ngang (cao ≤15% màn) có đáy trong 15% trên mép bàn phím cũng chặn vùng vuốt.
- **Kiểm trên ảnh thật của trace:** ô Mật khẩu là ô nhập, thanh không còn "focused"; cú vuốt tính ra bắt đầu ở y=439 (< 497).
- **Test:** `test_remembered_typing_point_never_lands_on_the_keyboard_accessory_bar`, `test_swipe_skips_an_edge_to_edge_bar_a_little_above_the_keyboard`.
- **Còn mở:** ô số lượng `- 1 +` đọc sai: nút "−" thành checkbox "Số lượng", nút "+" thành huy hiệu "t", số "1" mất (OCR không đọc 1 ký tự trong khung).



### [L-155] `input_text` nhắm vào dòng nhãn ("Mật khẩu") thay vì ô nhập bên dưới — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `1677de7e` lượt 9: `input_text(target=10)` với [10] là dòng chữ nhãn "Mật khẩu". Chrome giữ focus cũ nên chữ vẫn vào đúng ô; app khác sẽ gõ vào chỗ không có ô.
- **Nguyên nhân gốc:** SVG có cả nhãn (text) lẫn ô (input) cùng tên; AI chọn nhầm dòng nhãn.
- **Cách sửa:** `input_fields.field_under_label` (hàm thuần, cùng hình học với `_label_above` của L-146 nhưng đọc ngược): dòng chữ thường mà ngay dưới nó, thẳng mép trái, là một ô nhập → `ActionExecutor._label_to_field` chuyển cú gõ sang ô đó và báo AI "You aimed at a label line; typed into its input field [N]".
- **Test:** `test_input_text_on_a_form_label_goes_to_the_field_right_under_it`. Trên ảnh trang thử: 4/4 nhãn → đúng 4 ô.

### [L-156] Ô mật khẩu: dấu chấm che chữ bị OCR đọc thành rác — ĐÃ SỬA (14/12)
- **Triệu chứng:** ô mật khẩu đã gõ 12 ký tự ra mấy phần tử vụn ("keyboard icon" 81×6 px), AI không biết ô đã có chữ.
- **Cách sửa:** `input_fields.masked_dots`: hàng ≥ 3 chấm tròn đặc cùng cỡ, thẳng hàng, cách đều trong một ô nhập → ghi `data-value="••••"` (số chấm = số ký tự), tên ô lấy từ nhãn phía trên (`svg_observation._set_value`). Chỉ hình học, không OCR.
- **Đo:** ảnh trace ô mật khẩu: 12 chấm; 82 màn mẫu: 0 ô bị nhận nhầm.
- **Test:** `test_password_mask_dots_are_counted_and_other_rows_are_not`.

- **Bổ sung sau lần chạy `4ffb4be2` (14/12):** (1) hàng chấm mật khẩu bị bộ chuyển ra thành một "icon keyboard" mỏng 81×6 px, ô không có phần tử nào → phần tử mỏng chính là hàng chấm, có nhãn form ngay trên, được nhận là ô mật khẩu (nới khung đo 14 px/đơn vị; hàng chấm phải phủ ≥ 80% bề ngang phần tử, loại hàng sao đánh giá / chấm chuyển trang: bản thử đầu bắt nhầm 13 chỗ trên 82 màn, bản cuối 0). (2) Ô Email gõ từ trước bị OCR đọc "test dexample.com" sau khi focus sang ô khác, AI gõ lại email 5 lần → `caret.StickyFocus.typed_history` nhớ mọi chữ đã gõ trong task (tối đa 8); dòng nào OCR đọc gần giống (`typed_read_matches`) được ghi lại đúng chữ đã gõ, cả `data-value`. Lần chạy `72fa4211` lộ lỗi của chính bản sửa này: toast "Đã mở: Khăn choàng len" giống chữ đã gõ "Khăn choàng len" (0.84) nên bị ghi đè, AI không thấy thông báo → `typed_read_matches` thêm điều kiện độ dài (chênh ≤ max(2, 15%)). Test: `test_a_longer_line_holding_the_typed_text_is_not_rewritten`, `test_password_dot_row_read_as_an_icon_becomes_the_password_field`, `test_text_typed_earlier_is_written_back_over_an_ocr_misread` (ảnh `chrome_password_dots.png`, `chrome_email_misread.jpg`).

### [L-157] Ô số lượng "− 1 +": nút − thành checkbox, nút + thành huy hiệu "t", số 1 mất — ĐÃ SỬA (14/12)
- **Triệu chứng:** trang thử `inputs.html`: [12] checkbox "Số lượng" (là nút −), [14] badge "t" (là nút +), số "1" không có phần tử, thêm một icon không tên trùm cả 3 ô.
- **Cách sửa:** module mới `artemis/vision/stepper.py`: nút nhỏ gần vuông (4–14% bề ngang) có đúng một nét: gạch ngang ở giữa = "−", gạch ngang + gạch dọc cắt nhau ở giữa = "+"; một "−" và một "+" cùng hàng, cách nhau ≤ 4 bề ngang nút = ô số lượng; số ở giữa đọc bằng OCR (chỉ nhận chữ số) và thêm thành phần tử text; icon không tên trùm cả bộ bị bỏ. Nút "+" đứng một mình không bị đổi.
- **Đo:** 82 màn: chỉ 2 màn trang thử có ô số lượng bị đổi, không màn nào khác.
- **Test:** `tests/unit/mcp/test_svg_stepper_mark.py` (3 test stepper).

### [L-158] Dấu `*` bắt buộc sau tiêu đề bị OCR đọc thành "+", "4", "x" — ĐÃ SỬA (14/12)
- **Triệu chứng:** SVG gửi AI ghi "Kích cỡ +", "Lượng đá 4" (L-139 mới sửa ở bước nhóm lựa chọn, AI vẫn đọc chữ sai).
- **Cách sửa:** module mới `artemis/vision/required_mark.py`: dòng chữ có từ cuối là 1 ký tự đứng riêng → nhìn ảnh (nới sang phải để thấy trọn ký tự): nét cuối tách khỏi từ trước, không có lỗ (không phải dấu độ), đủ lớn (≥ 35% chữ thường, loại dấu chấm câu), và nằm cao khỏi đường chân chữ hoặc khác màu chữ → ghi "*".
- **Đo:** 82 màn: đúng 3 tiêu đề thật được đổi; 2 ca bắt nhầm trong lúc làm đã loại (icon "mở link ngoài" bị khung OCR cắt nửa; dấu chấm đen sau link xanh ở Agoda).
- **Test:** `tests/unit/mcp/test_svg_stepper_mark.py` (2 test dấu `*`).


### [L-159] Radio / checkbox chưa chọn của Chrome có lúc ra "(circle icon)" / "(square icon)" — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `665aac6d` (`form_groups`): 5 ô chọn trên 4/11 khung hình ra icon, chữ bên cạnh thành text thường → thẻ hỏi có nhóm rác ("Bình thường", "Lớp kem phú"), AI gõ "Ống hút giấy" vào ô Ghi chú thay vì tick.
- **Nguyên nhân gốc (bộ chuyển `benchmarks/img_to_svg/img_to_svg.py`, `detect_outlines`):** (1) radio nằm sát dưới thanh tiêu đề ghim (cách 3 px): đường viền ngoài dính vào mép thanh, chỉ còn đường viền trong (nhỏ hơn vòng tròn 3 px) → các vòng đo trượt viền; vòng kiểm "xung quanh trống" 1.5r và kiểm "nét chìa ra" chạm thanh. (2) checkbox: đường viền ngoài có độ tròn 0.69, ngưỡng là 0.7; đường viền trong bị kiểm viền vuông loại.
- **Cách sửa (chỉ hình học):** ô rỗng ruột (`_empty_inside`, lõi ≥ 97% màu nền) mà kiểm radio/checkbox trượt → thử lại trên khung nới 1.5 đơn vị; khi đó cung rộng phía trên/dưới kéo dài qua cả hai bên nút là mép thanh, không phải nét chìa ra (`_protrudes(allow_bar=True)`); vòng 1.5r chỉ xét hai bên trái/phải (`_side_ring`: chữ cạnh chữ "o" của logo nằm ngang); hình vuông rỗng ruột nhận độ tròn từ 0.65.
- **Bản thử bắt nhầm (đã loại):** bản đầu áp các nới lỏng cho mọi hình → huy hiệu "16" của chuông Shopee thành "1", icon túi "Mall" thành checkbox "2", mũi tên trong vòng tròn và icon trợ năng thành radio đã chọn. Giới hạn vào ô rỗng ruột + chỉ ở lần thử lại → hết.
- **Đo:** 96 ảnh (82 mẫu + 14 khung của trace): chỉ 5 ảnh đổi, đều là ô chọn được nhận lại đúng; 11 khung của trace không còn "circle/square icon".
- **Test:** `tests/unit/mcp/test_svg_controls_detect.py` (2), ca SVG `chrome_radio_under_header.jpg`, `chrome_checkbox_circ069.jpg`; ca L-139 thêm radio "Không sữa" (trước bị sót ở mép màn).

### [L-160] AI tự cuộn xuống trước khi hỏi → thẻ thiếu các nhóm đầu trang — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `665aac6d` lượt 1: AI vuốt xuống rồi mới `ask_user_choice`; bước thăm dò chỉ cuộn xuống từ chỗ đó → thẻ thiếu "Kích cỡ", "Lượng đá".
- **Cách sửa:** runner đếm ròng số lần chính AI cuộn xuống trên trang (`_own_scroll_down`, về 0 khi AI làm thao tác đổi trang); `FormProbeMixin._undo_own_scroll` cuộn lên đúng số lần đó (dừng sớm nếu màn không đổi) trước khi gom nhóm. Không cuộn lên nhiều hơn AI đã cuộn xuống: một cú kéo thừa ở đầu trang sẽ làm trang tải lại.
- **Test:** `tests/unit/agents/test_flash_form_probe_top.py` (3).


### [L-161] `input_text` vào nhãn mà ô của nhãn bị bàn phím che → không gõ vào đâu cả — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `76afea56` lượt 2: sau khi gõ email, ô "Mật khẩu" nằm dưới bàn phím + thanh tự điền (chỉ còn mép trên); AI gõ `Abc12345` vào dòng nhãn [10]. L-155 không chuyển được (không thấy ô dưới nhãn); mật khẩu trống, AI không biết, báo hoàn thành.
- **Cách sửa:** `McpActionExecutor._label_field_under_keyboard`: bàn phím đang mở, đích là dòng chữ thường nằm trong 25% màn phía trên mép bàn phím và không có ô nhập ngay dưới → từ chối thẳng ("its input field is hidden under the keyboard ... press BACK or swipe up"), không qua bước "bấm thử rồi gõ vào ô đang focus" (L-093) vì ô đang focus là ô trước (sẽ gõ đè email).
- **Test:** `test_input_text_on_a_label_whose_field_is_under_the_keyboard_is_refused`.


### [L-162] Kiểm hoàn thành từ chối vì AI ghi số ô vào trong chữ ("test@example.com (in element 8)") — ĐÃ SỬA (14/12)
- **Triệu chứng:** trace `c7881d3f`: trang đã đủ 4 ô đúng nhưng bước kiểm PHẢI LÀM từ chối 3 lần, task kết thúc `failed`.
- **Nguyên nhân gốc:** `parse_completion_checks` chỉ tách đuôi `[8]`; model (Gemini 3.1 flash-lite) ghi "(in element 8)" dù lời nhắc dặn điền trường `index`.
- **Cách sửa:** `_TRAILING_INDEX_TAG_RE` nhận cả `(in element N)`, `(element N)`, `(index N)`, `(data-i=N)`, `[data-i=N]`, `[N]` → tách thành chữ + `index`.
- **Test:** `test_on_screen_with_the_index_written_inside_is_split_into_text_and_index`.
- **Kết quả 4 bài trang thử sau L-154..L-162:** 4/4 đạt (`00314190`, `708d472d`, `465d48b4`, `7defc81b`).

### [L-166] Radio/checkbox/công tắc kiểu lạ: luật hình học chỉ đúng 43% — thêm model phân loại nhỏ sau luật — ĐÃ LÀM (15/12)
- **Triệu chứng**: trên bộ 196 ô vẽ bằng CSS thật (Bootstrap, Pico, Materialize, Spectre, Bulma) + 5 kiểu tự vẽ, luật chỉ đúng 84/196; ở màn 540 px ô mờ / ô tick xanh bị sót (323/343). Luật được chỉnh theo vài app đã gặp nên vỡ khi gặp kiểu khác (viền nhạt, ô tròn kiểu iOS, radio tô kín, chọn bằng viền đậm…).
- **Nguyên nhân gốc**: việc "nhìn hình nhỏ đoán loại + trạng thái" được viết bằng luật pixel (vòng đồng tâm, lõi khác nền…) — mỗi kiểu mới cần một luật, luật mới phá kiểu cũ.
- **Cách làm**: `benchmarks/img_to_svg/choice_cnn/` (README). Luật vẫn tìm ứng viên; CNN nhỏ (ONNX 1,4 MB, OpenCV DNN) đọc lại ảnh cắt quanh ứng viên. Train chỉ bằng ô vẽ từ HTML ngẫu nhiên (nhãn có sẵn) + icon thật từ ảnh cũ làm lớp "không phải ô chọn"; đo trên ảnh app thật không dùng để train. Ghép trong `choice_controls.classify_controls`: ô luật đã nhận chỉ đổi khi model chắc ≥ 0.9; icon cỡ ô chọn **có chữ ngay bên cạnh cùng hàng** thành ô chọn khi model ≥ 0.6 (điều kiện này loại icon app ở màn hình chính).
- **Kết quả v2** (15/12, dữ liệu sửa theo quy ước hình dáng: radio = tròn, đã chọn có chấm; checkbox = vuông/bo nhẹ, đã chọn có tick; tròn có tick = checkbox; bỏ icon Material là chính ô chọn khỏi lớp "không phải"; ảnh thật khử trùng, bỏ icon có chữ bên cạnh, 200 ảnh nghi ngờ được Gemini + Claude duyệt). Pipeline thật: app thật ảnh gốc 342/343, thừa 0; **540 px 323 → 340, ô mờ 7 → 18/18**, thừa 4 → 2; 1080/1440 thừa 2/3 → 1/2. Ảnh cắt đúng chỗ: app thật 343/343, bộ CSS lạ 156/196. Thời gian phần ô chọn ~92 ms trung vị/màn (model ~5 ms, 4 ứng viên). Model "cứu" icon chỉ khi: hình gần vuông (công tắc: dẹt), nhãn bên cạnh ≥ 2 chữ, **có ô chọn khác cùng cột cùng cỡ** (loại tick trước "1 applied", phím "O", chấm chưa đọc). Còn yếu: ô viền rất nhạt bước tìm không thấy, checkbox tròn chưa chọn ↔ radio (quy ước), "chọn = viền dày" (border_only). Báo cáo: `benchmarks/img_to_svg/report/bao_cao_model_va_bi_che.html` (`choice_cnn/make_report.py`).
- **Vòng 2 (15/12, model v3c + luật)**:
  - Luật: (1) `choice_controls._line_parts` — OCR gộp nhãn 2 lựa chọn xếp chồng thành một đoạn ("Size M Size L"): ô trên lấy cả hai dòng, ô dưới không còn nhãn nên bị `assemble` đổi lại thành icon → so nhãn theo từng dòng của đoạn. (2) `choice_candidates.label_anchored_candidates` (mới): ô viền rất nhạt (Bootstrap/Pico) mà luật toàn màn coi là nền — chỉ tìm ngay cạnh một cột ≥2 dòng chữ, ngưỡng mực thấp (9 mức xám so với nền chính hàng đó), phải có ≥2 điểm cùng x cùng cỡ; model vẫn quyết định. (3) `switch_label_lines`: công tắc đặt trước chữ (form web Bootstrap/Pico/Spectre) không có chữ bên trái → lấy dòng ngay sau nó cùng hàng (trước đây nhận ra công tắc nhưng không có nhãn). (4) `unify_column_kinds`: trong một nhóm (cột, tách nhóm khi khoảng cách giãn > 1.5 lần), ô đã chọn chỉ có một loại thì ô chưa chọn theo loại đó.
  - Dữ liệu train theo **quy ước hình dáng do người dùng chốt**: hình tròn luôn là radio (đã chọn = có chấm; không tick; không tô kín trơn — đứng riêng giống chấm màu); checkbox luôn vuông/bo ≤ 30% (đã chọn = tick **trong khung**); viền radio chưa chọn ≤ 13% cạnh; chỉ checkbox khoá được tô xám. Người dùng duyệt `report/du_lieu_train_o_chon.html` + `audit_data.py` (ảnh trùng hai nhãn, radio lấn tâm, radio thành đĩa đặc, mẫu model cũ rất chắc là lớp khác) trước khi train; epoch chọn theo 10% ảnh vẽ để riêng. Bộ đo CSS chấm theo cùng quy ước (`controls_bench/styles/convention.py`): 172 ô theo quy ước + 24 ô "ngoài quy ước" tính riêng.
  - Hai bản bị loại khi đo: v3 (bo góc checkbox ≤ 20% → 4 checkbox mờ GrabFood ở 540 px thành radio), v3b (radio khoá tô xám = đĩa đặc → 2 chấm của dấu ":" trên màn chỉnh giờ thành radio ở 540 px).
  - **Kết quả v3c** (chuẩn giữ: không kém v2 ở app thật ảnh gốc và 540 px, không thêm nhận thừa): app thật 342/342 ở cả ảnh gốc và 540 px, ô mờ 18/18, thừa 0 / 2 (như v2); CSS theo quy ước (toàn pipeline, chấm chặt) 142 → 148/172, thêm nhãn công tắc đặt trước chữ → **158/172**; ảnh cắt đúng chỗ: app thật 342/342, CSS 170/172, icon thật 772 → 776/781. Phương án "model đọc mọi ô khi ≥0.7" kém hơn (149 so với 152 ở v3) → giữ "luật đọc trước, model sửa khi ≥0.9". Còn yếu: checkbox Chrome đã chọn có viền đen bên ngoài (khung kép) — model phân vân, luật giữ đúng.
- **Vòng 3 (16/12, 14 lỗi CSS còn lại)**:
  - Công tắc: model được đọc lại trạng thái công tắc (chỉ đổi bật/tắt hoặc đổi thành icon, không đổi sang radio/checkbox) — Spectre "tắt" trước bị đọc "bật" vì núm chạm mép khung. Công tắc đặt ngay sau chữ (form web) có x lệch nhau theo độ dài chữ → `_same_list_switch`: cùng cỡ, cách nhau ≤ 5 lần chiều cao, nhãn cùng lề trái thì cùng danh sách (cứu được công tắc Materialize).
  - Bộ chấm CSS ghép theo **toạ độ** (`run_bench.match(by_pos=True)`, khung lấy từ DOM `rects.json`): ghép theo nhãn thì một ô bị sót làm các ô sau lệch một bậc ("Size XL" bị báo sót tuy SVG đúng).
  - Radio khoá rất nhạt ở cuối hàng (kiểu iOS): `label_anchored_candidates` nhận thêm `controls` (các ô luật đã tìm) làm mốc cột — một ô nhạt đứng một mình cũng được giữ nếu cùng x, cùng cỡ với ô đã tìm; khung cả hàng (thẻ) không còn che chỗ ứng viên; ứng viên được đánh dấu `label-anchored` (khỏi đòi chữ bên cạnh — đã tìm theo chữ) và ứng viên model không nhận thì bị bỏ, không thành icon thừa trong SVG.
  - Checkbox nhỏ (Bulma, ô gốc trình duyệt) bị khung chữ OCR nuốt nửa phải: `_refit` đo lại khung theo khối mực chồng lên ô nhiều nhất (tâm ô có thể là dấu tick trắng); nhãn được phép lấn vào ô tới nửa bề rộng. Bản đầu đòi nhãn phải dài hơn ô → mất nhãn "ít" (ngắn hơn radio) ở t327 → sửa thành chỉ cần vượt mép phải ô.
  - **Kết quả**: CSS theo quy ước **158 → 172/172**; app thật 342/342 ở ảnh gốc và 540 px, ô mờ 18/18, **nhận thừa 0 / 0** (trước 0 / 2).
  - Bộ đo nhanh hơn: `benchmarks/img_to_svg/ocr_disk_cache.py` lưu OCR (dò dòng + đọc dòng) ra đĩa theo mã băm ảnh + cấu hình OCR + mã băm `local_ocr.py`/`viet_ocr.py`; chỉ bật trong `run_bench.py` (và `score.py`, `make_report.py` import nó). Kiểm: SVG giống từng byte giữa 2 lần chạy không cache, cache trống, cache có sẵn.
- **Test**: `tests/unit/mcp/test_svg_choice_cnn.py` (4 test, ô vẽ bằng OpenCV), `tests/unit/mcp/test_svg_choice_rules.py` (12 test: tách nhãn gộp, thống nhất loại theo nhóm, ô viền nhạt cạnh cột chữ, nhãn công tắc đặt trước chữ, khung ô bị chữ nuốt, nhãn lấn vào ô, nhãn ngắn hơn ô, công tắc cùng danh sách, ô nhạt có mốc cột).
- **Bài học**: đo luật trên kiểu giao diện **chưa dùng để chỉnh luật** trước khi tin con số cao; model nhỏ đặt **sau** luật và chỉ được đổi khi rất chắc thì vừa giữ điểm cũ vừa thêm được kiểu mới.

### [L-165] Phần tử bị thanh ghim che nửa vẫn được đánh số, bấm vào trúng thanh — ĐÃ SỬA (15/12)
- **Triệu chứng**: hàng "Trân châu trắng" bị thanh "Thêm vào giỏ" che nửa dưới vẫn có `data-i` (cả mẩu giá "+6.000" đọc thành "16 non" và một mẩu icon cao 3 px); radio "Không" bị thanh tiêu đề che nửa trên cũng vậy. Bấm vào phần còn thấy dễ trúng thanh.
- **Cách sửa** (`artemis/vision/cut_off.py`, gọi cuối `svg_observation`): tìm mép thanh — mép dưới thanh tiêu đề rộng toàn màn ở 30% trên; mép bóng/viền chạy ngang toàn màn (cả lề hai bên) ngay trên nút ghim đáy rộng ≥80%. Phần tử chạm mép, có nét mực ngay tại mép, phần còn thấy < 75% (chữ: so chiều cao dòng thường của màn; icon/ô chọn: so bề ngang) → bỏ `data-i`, `data-state="cut-off"` (vẫn vẽ). Legend: cuộn cho thấy hẳn rồi mới bấm. Khối/thẻ lớn không bị đụng (tâm của chúng vẫn bấm được). Sau khi bỏ, đánh số lại liền 1..n (L-114: `data-i` N luôn là `elements[N-1]`).
- **Kiểm**: 152 màn thật + ca hồi quy: bắt 3 màn, đều đúng (hàng dưới thanh đáy, radio dưới thanh tiêu đề, dòng "Đã chọn" dưới thanh đáy); 0 bắt nhầm.
- **Test**: `tests/unit/mcp/test_svg_cut_off.py` (6 test, gồm `radio_cut_by_header.jpg`).

### [L-164] Ô nhập đã có chữ không được nhận là ô nhập; chữ gợi ý bị báo "tương phản thấp"; ô bị khoá không được báo — ĐÃ SỬA (15/12)
- **Triệu chứng** (bộ trang thử `benchmarks/img_to_svg/controls_bench/styles/`, 10 kiểu giao diện × 720/1080 px, đáp án từ HTML): chỉ 43/80 ô nhập được ghi `data-kind="input"`; ô đã điền ("an@example.com") ra khung thường ở cả 10 kiểu; chữ gợi ý xám của ô bấm được mang `low-contrast` (AI có thể tưởng ô bị khoá và bỏ qua); ô bị khoá chỉ được báo 24/40.
- **Nguyên nhân gốc**: `find_input_fields` chỉ nhận ô có chữ gợi ý xám (ngưỡng tuyệt đối 160) hoặc icon tìm kiếm — chữ đen của ô đã điền và chữ gợi ý hơi đậm (Bootstrap 164) bị loại. Trạng thái `low-contrast` của bộ chuyển tính cho mọi chữ nhạt, kể cả chữ gợi ý cố ý nhạt. Không có so sánh giữa các ô của cùng form; ô khoá của nhiều bộ giao diện vẽ khung trùng màu trang nên chỉ còn dòng chữ.
- **Cách sửa** (`artemis/vision/form_fields.py`, mới; gọi trong `svg_observation.py`): đọc form theo **cột**:
  - `column_fields`: khung đúng hình ô nhập (đã lọc như cũ: rộng ≥45%, cao vừa, chữ căn trái, nền trung tính, không đè phần tử khác) có nhãn form phía trên và ở gần một ô có nhãn khác cùng cột → là ô nhập dù chữ bên trong đen; khung không đọc được nhãn vẫn nhận khi cột có ≥2 ô có nhãn. Không có ô chắc chắn cùng cột thì loại khối bo tròn (chip sự kiện emu_s13). Ô tìm kiếm + hàng danh sách không có nhãn form thì không tính (n18).
  - `column_text_fields`: dòng chữ nằm đúng chỗ của một ô trong cột (dưới nhãn form, cùng lề chữ, gần ô trước) là ô không vẽ khung; quét từ trên xuống, ô vừa nhận làm mốc cho ô sau.
  - Trong ô nhập, `low-contrast` bị bỏ (chữ gợi ý nhạt là bình thường).
  - **Không đánh dấu ô nhập bị khoá** (đã thử: so "dáng" các ô cùng cột, đạt 38/40 trên trang thử, rồi bỏ theo quyết định 15/12): báo nhầm "khoá" làm AI bỏ qua ô phải điền mà không có gì báo lại; bỏ sót một ô khoá chỉ tốn một cú gõ không có tác dụng (`no visible change`).
  - Legend `(low-contrast)` thành gợi ý: "trông mờ, có thể bị khoá; nút chính mờ thường do còn thiếu ô bắt buộc — kiểm form trước; bấm mà không đổi thì đúng là khoá".
  - `underline_fields`: dải phía trên gạch chân chứa cả nhãn lẫn giá trị (Materialize) → lấy dòng thấp nhất.
- **Kết quả**: bộ trang thử — ô nhập nhận được 43/80 → 71/80 (ô bấm được 40/40), ô bấm được bị gắn "tương phản thấp" 8/40 → 0/40 (ô khoá không còn được đánh dấu); nút không đổi (37/40). Còn sót: ô gạch chân bị khoá (nét chấm). Trên 125 màn app thật: bản đầu nhận nhầm 2 màn (chip sự kiện emu_s13, hàng dưới ô tìm kiếm n18) → siết luật; bản cuối không đổi màn nào (bộ ảnh thật có ít form nhiều ô).
- **Test**: `tests/unit/mcp/test_svg_form_fields.py` (10 test, gồm 2 ảnh `form_fields_bootstrap.png`, `form_fields_pill_undrawn_disabled.png`).
- **Bài học**: trạng thái "nhạt" chỉ có nghĩa khi so với phần tử cùng loại trên cùng màn; ngưỡng tuyệt đối (160, WCAG) gắn với một kiểu thiết kế. Luật mới thêm vào nhận diện phải chạy so trước/sau trên toàn bộ ảnh app thật, vì bộ trang thử dùng để chỉnh luật nên điểm trên đó luôn đẹp.

### [L-163] Radio/checkbox: nhãn lấy nhầm dòng, ô mờ (hết hàng) không được báo, ô đã tick bị sót, icon bị nhận là ô chọn — ĐÃ SỬA (15/12)
- **Triệu chứng:** trace `62a3f568` step 16: topping "Trân Châu Matcha Phô Mai / Unavailable" hiện như mọi checkbox, AI bấm hoài không được. Nhãn radio có lúc là giá "+10.000" thay vì tên món xuống 2 dòng. Ở màn 540 px, checkbox xanh đã tick của Grab thành "icon". Nút X đóng ở thanh tiêu đề dính, icon thư mục Files trong đĩa tròn ở màn chính bị nhận là "checkbox checked".
- **Nguyên nhân gốc:** nhãn = dòng chữ gần tâm nhất (lấy cả giá bên phải hoặc dòng của hàng kế bên); không có khái niệm "ô bị mờ"; luật dò hình xét từng ô riêng lẻ, không dùng việc các lựa chọn luôn xếp thành cột cùng cỡ.
- **Cách sửa** (module mới `benchmarks/img_to_svg/choice_controls.py`, nối vào `_shapes`/`assemble` của `img_to_svg.py`):
  - `label_controls`: nhãn = dòng ngay bên phải ô + các dòng nối tiếp cùng lề trái (tên xuống 2 dòng); dòng nào gần ô khác cùng cột hơn thì thuộc ô đó.
  - `measure_label_ink` + `mark_disabled`: đo tương phản của **lõi nét chữ** (5% điểm ảnh khác nền nhất) chứ không dùng màu trung bình OCR (từ ngắn bị khử răng cưa làm nhạt: "Tắc ép" ra #4e4e4e như hàng mờ). Nhãn có tương phản < 3, hoặc < 55% trung vị các nhãn cùng cột → `data-state="... disabled"`, phần tử có `unavailable`; legend SVG giải thích "không chọn được, báo người dùng".
  - `rescue_in_columns`: ô cùng cỡ, cùng cột với ≥2 lựa chọn chắc chắn, có nhãn, ruột trống hoặc tô phẳng → là lựa chọn (ô tick bị nhoè ở màn nhỏ).
  - `check_lone`: ô đứng một mình phải đúng hình mẫu chặt (radio chấm đặc + vòng hở; checkbox tô phẳng hoặc ruột trống).
  - `drop_enclosed`: ô nằm gọn trong một khối màu nhỏ (đĩa/tile icon app) mà màu đó mất đi ở hai bên → là icon. Hàng được tô màu (Bike của Grab) giữ màu xa hai bên nên không bị loại.
- **Đo** (`benchmarks/img_to_svg/controls_bench/`, 121 màn, đáp án kiểm bằng mắt `truth.json`, báo cáo `benchmarks/img_to_svg/report/bao_cao_nhan_dien_o_chon.html`): 343 ô (radio/checkbox/công tắc) trên 58 màn có ô, 63 màn không có ô. Kích thước gốc 342/343 đúng cả loại+trạng thái+nhãn, ô mờ 18/18, nhận thừa 0; 720 px 341, 1080 px 342 (+2 thừa), 1440 px 340 (+3 thừa); **540 px còn yếu: 323/343, ô mờ 7/18** (ô mờ thu nhỏ thành icon/radio, ô tick xanh thành tile khi cột chỉ có 1 ô chắc chắn) — còn mở. Ô bị thanh đáy che quá nửa không tính (bấm vào sẽ trúng thanh đáy). Thời gian trung vị ~2.3 s/màn ở kích thước gốc.
- **Test:** `tests/unit/mcp/test_svg_choice_controls.py` (6 test, ảnh `grab_topping_unavailable.jpg`, `grab_short_dark_label_beside_greyed.jpg`, `launcher_icon_glyph_in_disc.jpg`, `grab_greyed_two_line_label.jpg`).
- **Bài học:** trạng thái "không chọn được" phải đọc từ chính nét chữ trên ảnh, không từ màu trung bình; quyết định loại phần tử nên dùng ngữ cảnh cột/hàng chứ không xét từng ô một.

### [L-155] Chốt chặn pixel trước khi bấm (`region_pixels_changed`) lọt lưới khi nút chỉ đổi chữ/icon cùng màu nền hoặc trượt nhẹ — ĐÃ SỬA (14/12)
- **Triệu chứng:** đo benchmark 22 ca (`benchmarks/click_verify/bench_region_pixels.py`) trên bản cũ (PIL resize vuông `32×32`, chỉ so `changed_ratio >= 22%`) đạt 17/22, lọt 5 ca: nút giữ nền xanh/trắng chỉ đổi chữ (`Continue`→`Place Order Now` 10.6%, `Cancel`→`Delete Account` 12.2%, `OK`→`No`), nút icon nhỏ đổi `+`→`×`, và ảnh thật Settings trượt xuống 48px (21.5%).
- **Nguyên nhân gốc:** (1) Ép nút dẹt thành vuông `32×32` làm nhòe chữ. (2) Chỉ đo tỷ lệ đổi trên toàn bộ diện tích hộp trong khi nền đồng màu chiếm 80–90%, nên toàn bộ chữ bên trong đổi vẫn dưới ngưỡng 22%.
- **Cách sửa:** `artemis/mcp/commitment_gate.py` (`analyze_region_pixel_change`, `region_pixels_changed`): chuyển sang OpenCV/NumPy với 2 tín hiệu song song (0 AI, 0 SVG, 0 XML): giữ tỷ lệ cạnh dài ≤96px, khử rung 1px subpixel bằng cặp `erode`/`dilate` 3×3 có viền đệm 1px, tín hiệu 1 `box_ratio >= 22%` và tín hiệu 2 `fg_ratio >= 35%` tính trên vùng mực/chữ/icon tách bằng trung vị phần ruột nút, kèm bộ lọc `thin_caret` (bỏ qua vệt dọc ≤3% bề rộng hộp) để không chặn nhầm con trỏ nhấp nháy trong ô nhập liệu (kể cả ô rỗng).
- **Đo & Test:** benchmark 22 ca đạt **22/22** (0 lọt lưới, 0 chặn nhầm, báo cáo trực quan `benchmarks/click_verify/report_region_pixels.html`); unit test `test_region_pixels_changed_catches_same_bg_text_and_icon_swaps_without_false_positives` (`tests/unit/mcp/test_commitment_gate.py`).


### [L-167] Thăm dò form: tiêu đề ghim thành "nhóm", vuốt bị trôi quá đà → thẻ sai thứ tự, thiếu món, chọn thiếu (`1e3508aa` step 12, máy thật) — ĐÃ SỬA (16/12)
- **Triệu chứng:** thẻ `form_options` có nhóm giả "MUA 1 MÓN MỚI - TẶNG 1 BE.." (tên món) đứng thứ 2, chứa phần còn lại của "Chọn Ly Mua" và nửa sau của "Topping ly 1"; "Topping ly 2" thiếu 12 món; một nhóm "Đã hếtTrân Châu Phô Mai". AI chọn sai nhóm, chốt "chọn món thuộc nhóm khác" chặn đúng nhưng theo nhóm sai.
- **Nguyên nhân gốc:** (1) sau cú vuốt đầu, tiêu đề màn thu gọn thành thanh ghim ở đỉnh; bộ lọc "chrome ghim" so `(text, bounds)` tuyệt đối nhưng ở SVG khung lệch 1–3 px giữa các ảnh → không bắt; tiêu đề xuất hiện lần đầu ở màn 2 nên cũng không có cặp trước để so. (2) `input swipe` nhấc ngón khi còn đang chạy → danh sách trôi theo quán tính: vuốt 360‰ (~1000 px) nhưng trang chạy ~1770 px, hai màn liền nhau chỉ còn 1 dòng chung. (3) Nhãn món có huy hiệu đọc trước ("Đã hết" + tên) bị coi là tiêu đề.
- **Cách sửa:** `artemis/agents/flash/scroll_anchor.py` (mới, hàm thuần): `scroll_shift` đo quãng cuộn thật bằng các dòng chữ có mặt một lần trên cả hai màn (neo); `pinned_keys`/`drop_pinned` coi chữ đứng yên (±0.6% chiều cao) ở dải trên/dưới trong khi neo chạy xa là chrome, kể cả chữ bị OCR dán thêm dòng dưới; `title_is_option_text` bỏ tiêu đề là nhãn món xoay chữ. `form_probe.py`: gom mọi màn trước rồi mới gộp nhóm (biết chrome ghim xong mới gộp, nên áp cả cho màn tiêu đề mới hiện); vuốt thăm dò dùng **kéo không quán tính** (`hold_ms`: DOWN → MOVE → dừng 150 ms → UP bằng `input motionevent`, Android 11+, tự lùi về `input swipe` nếu máy không có) qua `action_specs` → actuator → controller → `AdbDriver._drag_without_fling`; mỗi cú vuốt kiểm neo: không còn dòng chung → vuốt lùi nửa nhịp đọc phần bị bỏ qua và rút ngắn nhịp; trang trôi > 62% màn → rút ngắn nhịp; tối đa 10 cú (trước 6); màn quay lại (đã đọc) không gộp lại.
- **Test:** `tests/unit/agents/test_flash_scroll_anchor.py` (8: 7 màn thật của `1e3508aa` trong `tests/fixtures/scroll_anchor/sticky_title_probe.json`, probe đầu-cuối với tiêu đề ghim lệch 2 px — fail trên code cũ, lệnh ADB kéo không quán tính + lùi về `input swipe`); cập nhật `test_flash_form_groups_real.py` (màn ghép sát không dòng chung: kiểm khoảng trống rồi đi tiếp), `test_flash_user_choice.py` (màn giả có dòng chung).
- **Bài học:** khi so màn trước/sau phải dùng neo nội dung, không dùng toạ độ tuyệt đối (ảnh SVG rung vài px); vuốt để *đọc* phải dừng đúng chỗ ngón tay dừng, quán tính làm mất hàng.

### [L-168] Bảng quảng cáo trượt từ dưới lên không có nút X: AI vuốt danh sách trong bảng, bảng không đóng (`a3447c12` step 7, máy thật) — ĐÃ SỬA (16/12)
- **Triệu chứng:** bảng "Deal chớp nhoáng" phủ gần hết màn, chỉ có thanh kéo nhỏ ở đỉnh. AI `swipe(direction='up')` từ [800,317] → [800,674] lên danh sách trong bảng; danh sách đã ở đầu, bảng vẫn mở.
- **Nguyên nhân gốc:** bộ chuyển SVG vẽ thanh kéo thành `<rect data-kind="block">` không số, không tên; AI không biết có tay nắm và không có cách nhắm vào nó.
- **Cách sửa:** `artemis/vision/drag_handle.py` (mới): thanh ngang mảnh (cao ≤ 1.2% màn, rộng 4–20%, dài ≥ 4× cao, giữa màn ±4%, không ở 1/5 dưới, không có chữ sát ngay trên — loại gạch chân tab) → `data-kind="drag-handle"` có `data-i`, chữ `(sheet grab bar)`; legend dặn đóng bảng bằng `swipe(target=<thanh>)` hoặc `press_key("back")`. `McpActionExecutor._sheet_handle_swipe`: `swipe` nhắm vào thanh kéo = kéo thanh từ tâm xuống đáy (y=960‰) bất kể hướng.
- **Test:** `tests/unit/agents/test_drag_handle.py` (3); ảnh thật của `a3447c12` → `data-i="59"` đúng thanh kéo.

### [L-169] Chốt `unseen_target_tap` chặn thừa icon nhỏ mang nhãn SVG tự sinh `"(... icon)"` (`1e3508aa` step 9) — ĐÃ SỬA (16/12)
- **Triệu chứng:** AI bấm nút `+` `[42]` với mô tả `"nút thêm món vào giỏ hàng"`; bị từ chối với lý do `[42] is '(add icon)'` và các từ mô tả tiếng Việt không có trên màn hình.
- **Nguyên nhân gốc:** `_unseen_target_tap` có ngoại lệ bỏ qua icon nhỏ (`width < 0.2 * screen_width`) nhưng chỉ đặt trong nhánh `else:` (khi `own` rỗng). Nhãn tự sinh từ SVG như `"(add icon)"`, `"(close icon)"` làm `own` khác rỗng nên rơi vào nhánh `if own:` và bị so khớp từ khóa.
- **Cách sửa:** `artemis/agents/flash/tap_guards.py` (`_unseen_target_tap`): coi phần tử có nhãn dạng `^\([^()]+\s+icon\)$` (không phân biệt hoa thường) và bề rộng `< 0.2 * width` tương đương icon không nhãn → bỏ qua check từ khóa. Phần tử có chữ thật hoặc vùng rộng `>= 20%` vẫn giữ kiểm tra như cũ.
- **Test:** `test_small_svg_icon_label_is_not_refused_by_unseen_target_tap` (`tests/unit/agents/test_flash_mis_aim.py`).

### [L-170] Chụp màn hình qua Wireless ADB kéo 14 MB ảnh thô (3–5 s) gây timeout 5000 ms ở Commitment Gate (`a3447c12` step 3) — ĐÃ SỬA (16/12)
- **Triệu chứng:** trên thiết bị kết nối Wireless ADB (`_adb-tls-connect._tcp`, `1280×2772`), mỗi lần `capture` mất 2.7–4.7 s; ở lượt 3 Commitment Gate chụp ảnh kiểm tra tức thời bị `screenshot timed out after 5000ms` và fail-closed.
- **Nguyên nhân gốc:** `AccessibilityClient._capture_raw_bgr` luôn gọi `exec:screencap` (raw RGBA không nén ~14.2 MB/khung) trước rồi mới nén JPEG trên PC. Đường raw nhanh nhất trên USB (~35 MB/s → ~0.4 s) nhưng qua Wi-Fi ADB TLS (~3–5 MB/s) trở thành nút thắt cổ chai; trong khi `commitment_gate._capture_live_bytes` đặt `timeout=5.0` sát ngưỡng.
- **Cách sửa:** `artemis/clients/accessibility_client.py`: thêm `is_wireless_adb_serial`, `capture_png_screencap_socket` (`exec:screencap -p`), `parse_png_screencap`. Khi serial là Wireless ADB (mDNS `._adb` hoặc `host:port` không phải loopback), ưu tiên kéo PNG đã nén trên điện thoại (~1 MB) qua ADB socket trước khi fallback sang raw; USB/emulator/loopback giữ nguyên đường raw. `artemis/mcp/commitment_gate.py`: nâng timeout live screenshot của `_capture_live_bytes` từ `5.0s` lên `8.0s`.
- **Test:** `test_is_wireless_adb_serial_and_wireless_prefers_png_socket` (`tests/unit/clients/test_accessibility_client.py`).

### [L-171] Thẻ chọn của form dài thiếu món, sai nhóm trên trang thử `promo_form.html` (máy ảo, Chrome, Gemini 3.1-flash-lite; `5567b4ab`, `a7a60f37`, `37481589`, `37eac4da`) — ĐÃ SỬA (16/12)
- **Triệu chứng:** sau khi đóng bảng quảng cáo, thẻ `form_options` thiếu món hoặc xếp món sai nhóm, bài trả lời bằng chữ tự do, AI không tìm được món rồi bỏ cuộc. Có 6 kiểu lỗi:
  1. Vuốt thanh kéo đóng bảng bị tính là "tự cuộn trang xuống"; `_undo_own_scroll` vuốt ngược lên ở đỉnh trang thì Chrome kéo-để-tải-lại, trang tải lại và bảng quảng cáo hiện lại.
  2. Nhãn "Đã hết" đứng trước tên món hết hàng thành tiêu đề nhóm, tên món thành luật chọn.
  3. Ô chọn hết hàng vẽ mờ bị nhận thành icon `(square icon)`: nhóm bị cắt đôi, món dưới nó mất.
  4. Tiêu đề món co lại trượt dưới thanh ghim, bị cắt nửa dòng; OCR đọc thành chữ rác ("nasuarring", "Hau nong ad li tay…") và nó thành tiêu đề nhóm mới.
  5. "Topping ly 2" cùng tên món với "Topping ly 1": bộ đếm "món mới" theo tên coi là không có gì mới và dừng thăm dò sớm.
  6. OCR đọc một tên với dấu khác nhau giữa hai màn ("Hạt Nổ Củ Năng" / "Cú" / "Nỗ"; "Chọn" / "Chon"): thành món trùng, nhóm trùng.
- **Nguyên nhân gốc:**
  1. Bộ đếm cuộn của runner coi mọi `swipe` có tác dụng là cuộn trang.
  2. và 3. `svg_choice._headings` lấy mọi chữ không phải nhãn của ô chọn làm tiêu đề, kể cả chữ nằm trên một hàng đang có ô chọn hoặc có giá.
  4. Nhóm mới được tạo khi có tiêu đề, mà không kiểm hàng đầu của nó có phải hàng chồng với màn trước không.
  5. `_new_labels` đếm theo tên.
  6. Khoá gộp có dấu.
- **Cách sửa:**
  1. `scroll_anchor.own_scroll_step`: chỉ cú vuốt theo hướng có `swipe_debug` mới tính là tự cuộn; cú kéo thanh kéo hoặc thanh trượt không tính. Vuốt về đầu form cũng không quán tính và dừng khi `same_scroll_position` khớp màn đầu.
  2. `svg_choice._headings` bỏ chữ trên hàng có radio/checkbox, và chữ có giá (`+10.000`) cùng hàng bên phải.
  3. `svg_choice._dimmed_boxes`: icon vuông/tròn cỡ bằng các ô chọn trên màn thì khôi phục thành checkbox/radio để không làm đứt nhóm; chỉ gắn `unavailable` khi phần tử/nhãn có cờ `unavailable` hoặc bước `flag_dimmed_options` xác nhận mờ từ ảnh (tránh khóa oan ô chọn kiểu lạ còn hàng).
  4. `form_probe._merge_batch`: một "tiêu đề" không có luật chọn mà hàng đầu là một trong 3 hàng cuối của nhóm trước thì gộp vào nhóm trước. Một nhóm thật không bắt đầu bằng món cuối của nhóm trước.
  5. `_new_labels` đếm theo (tên bỏ dấu, vị trí trên trang = y + quãng cuộn đo bằng neo).
  6. `user_choice.fold_choice_label` (bỏ dấu): gộp tiêu đề nhóm liền kề, gộp hàng chồng của màn trước khi tên chỉ khác dấu (trừ khi cả hai cách viết cùng nằm trên một màn), và bỏ món AI tự liệt kê khi đã có món bỏ dấu trùng.
  Ngoài ra: nhịp vuốt thăm dò 420 → 520‰ và trần 10 → 14 cú; bộ chấm `run_tests.py` so nhãn trên thẻ bỏ dấu.
  Vòng sau (lượt `27b58d27`, `824c2d3b`, `f45553c3`):
  7. Giá bị cắt trên dòng rác ("TO.UUU") trông như luật chọn: chỉ cần hai hàng đầu đều thuộc 3 hàng cuối nhóm trước (so bỏ dấu) là gộp.
  8. Luật gộp này chỉ áp cho nhóm đầu tiên của màn, vì "Mức đá" / "Mức đường" cùng nhãn Bình thường / Ít / Không.
  9. Món AI tự kể nằm trong một nhóm mà thăm dò đã đọc nhưng không thấy món đó thì bỏ (món bịa "Trà Sữa Truyền Thống L").
  10. `same_scroll_position` chỉ tin chữ ở giữa màn (≥ 2). Trước đó các thanh ghim làm vuốt lùi dừng sớm 11 cú, agent bắt đầu chọn từ giữa trang.
- **Test:**
  - `tests/unit/agents/test_flash_scroll_anchor.py`:
    - `test_sold_out_badge_on_an_option_row_is_not_a_group_heading`: 2 màn thật, fail trên code cũ.
    - `test_probe_merges_an_overlap_row_read_with_other_marks`
    - `test_probe_replays_the_promo_form_run[…]`: phát lại toàn bộ màn thăm dò thật của 4 lượt (`37481589`, `37eac4da`, `27b58d27`, `824c2d3b`).
    - `test_pinned_bars_alone_do_not_mean_back_at_the_start` (màn thật `f45553c3`, fail trên code cũ).
    - `test_own_scroll_step…`
  - fixture `tests/fixtures/scroll_anchor/{sold_out_badge_rows,promo_form_probe,promo_form_probe_2}.json`.
- **Bài học:** trang thử cố định trên máy ảo lộ ra 6 lỗi trong 4 lượt chạy, mà máy thật với Grab chỉ thấy triệu chứng chung "thẻ thiếu món". Ghi lại màn thăm dò (`probe.json`) rồi phát lại thành test hồi quy là cách nhanh nhất để sửa mà không chạy lại thiết bị.

### [L-172] Tự động áp dụng lựa chọn form sau thẻ `ask_user_choice` (`form_applier.py`, `promo_form` / máy ảo) — ĐÃ SỬA, PASS trên máy ảo (16/12)
- **Triệu chứng:** sau khi thẻ `form_options` nhận về đủ 10 lựa chọn có cấu trúc trên `promo_form`, model nhẹ (`gemini-3.1-flash-lite`) cuộn 1 lần rồi báo "không thấy món" và hỏi lại; ở lượt 8 còn bấm lặp nút `✕` trên thanh tiêu đề ghim rồi bấm `Back` thoát khỏi trang.
- **Nguyên nhân gốc:** giao toàn bộ thao tác cuộn và tick 10 lựa chọn trên form dài 6 nhóm / 57 món cho model lái từng lượt vừa tốn lượt LLM vừa dễ mất phương hướng; đồng thời `form_probe` cuộn ngược về đầu trang trước khi hỏi gây duyệt form 3 lần.
- **Cách sửa:**
  1. `artemis/agents/flash/form_probe.py`: pass 2 xuất bản đồ màn đã gán nhóm `self._form_probe_map` (`els` + `rows = [(label, label_fold, y, group_idx)]`) và hỗ trợ `keep_at_bottom=True` (giữ màn ở đáy sau probe; chỉ cuộn ngược về đầu qua `_restore_probe_top_if_at_bottom` nếu user trả lời `custom`/hủy).
  2. `artemis/agents/flash/form_applier.py` (mới, `FormApplierMixin` + hàm thuần): định vị lại trực tiếp theo bản đồ màn đã lưu (`locate_on_probe_map` ưu tiên cửa sổ lân cận chống nhầm `Topping ly 1` vs `Topping ly 2`, không sai số tích lũy); gán hàng theo `(label_fold, y + shift_px)` phân biệt 2 nhóm cùng nhãn trên 1 màn (`Mức đá` / `Mức đường`); duyệt ngược `bottom-up` bằng kéo không quán tính (`hold_ms=150`) và dừng sớm khi đủ mục tiêu hoặc chạm đỉnh `same_scroll_position`; bấm từng ô chọn bằng `skip_observe=True`, kiểm `tick_pixels.tick_change` trực tiếp trong `[control_box]` (hỗ trợ cả ô bên trái lẫn bên phải như `Address details`), khôi phục nếu checkbox bị `"cleared"`, bỏ qua món `unavailable`, đo dịch dọc 1D row-profile (`vertical_layout_shift`) phát hiện form động mà miễn nhiễm đồng hồ đếm ngược/banner, trần thời gian 90 s và dừng ngay khi `CancelledError` / `DeviceOfflineError`.
  3. `artemis/mcp/commitment_gate.py`: cờ nội bộ `_form_applier_trusted_tap is True` chỉ miễn Prompt-2 cho ô chọn của applier khi `pure_no_commitment=True` (giữ nguyên Commitment Gate khi có `MUST NOT` tùy chỉnh).
  4. `artemis/agents/flash/form_memory.py`: mở rộng `_check_pending_form_selections_guard` chặn nhắc 1 lần cho nút icon góc trên (`y <= 0.15H`, thuần hình học) và `press_key("back")` khi còn mục chưa áp xong.
  5. `artemis/agents/flash/choice_handler.py` & `runner.py`: nối `FormApplierMixin`, làm gọn `ToolMessage` sau khi applier chạy xong (giữ nhóm bỏ trống, bỏ đoạn nhắc thủ công thừa).
- **Test:** `tests/unit/agents/test_flash_form_applier.py` (9 test, gồm phát lại 14 màn thật `promo_form_probe_3.json` đạt 10/10, 2 nhóm cùng nhãn, 2 màn topping trùng tên, radio bên phải, 1D row-profile đồng hồ vs dịch 90 px, checkbox recovery, timeout/offline/cancel, Commitment Gate, chốt `✕`/Back); hồi quy `mcp/ agents/ llm/` **1356 passed, 5 skipped**. Chờ máy ảo `Grab_API34` khởi động để chạy nghiệm thu `run_tests.py promo_form`.
- **Chạy máy ảo (Gemini 3.1-flash-lite, mỗi lượt tải trang mới `?v=<ms>`), lỗi tìm thêm và cách sửa:**
  1. `89c26acd`: applier lấy ảnh live qua `executor.session`, thuộc tính không có trên `McpActionExecutor`, nên ảnh "sau" luôn là ảnh cũ. Không checkbox nào được xác nhận, nhắc nhở mỗi lượt báo "6 món chưa áp", model tick thêm 3 món thừa. Sửa: `_capture_live_shot_bytes` dùng `executor._session_or_start()`. Lượt sau: 10/10 cú bấm `filled`.
  2. `89c26acd`: hàng bị thanh ghim cắt nửa (ô chọn cao 29/48 px, giá đọc "+TU.UUU") thành nhóm giả "Tran Chau Pho Mai". Sửa `svg_choice._headings`: chữ có icon ở cột ô chọn, rộng bằng ô chọn, trên cùng hàng thì không phải tiêu đề.
  3. `8cafd4d1`: món do applier tick không được ghi làm bằng chứng (applier chạy trong `ask_user_choice`, bỏ qua `runner.py` `_record_form_pick_evidence`), nên MUST DO "… Chọn Topping ly 1, … ly 2" bị từ chối tới hết lượt. Sửa: applier gọi `_record_form_pick_evidence()` khi xong.
  4. `427a712e`: mục kiểm "Thạch Dừa" (đã cuộn khỏi màn cuối) bị từ chối là không có trên màn. Model hỏi lại 2 lần. Sửa `user_rules.recorded_pick_covered`: nhãn nguyên vẹn (bỏ dấu, hoặc nhiều món cách nhau bằng dấu phẩy) mà hệ thống đã ghi bấm/tick thì được chấp nhận.
  5. `b78cbd10`, `5b0776c4`: nhắc nhở L-078 bắn nhầm với 'MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER' (đầy đủ chỉ ở màn đầu, về sau app cắt "BE..") và 'Đã chọn: ...' (OCR đọc "Đã chon"). Sửa:
     - `...` / `…` được coi là placeholder (như `<…>`).
     - Thăm dò ghi chữ mọi màn vào `_seen_text_folds` (`completion_evidence._remember_seen_texts`); nhắc nhở so bỏ dấu và bỏ khoảng trắng với kho này. Phần che khuất vẫn áp: "Pham" trong email không tính là có.
     - Tiêu đề màn được hỏi ghi bằng `_record_screen_title_evidence`.
  6. `9f01fb19`, `f932fa37`: MUST DO có trích dẫn kèm placeholder chỉ đòi phần cố định. Mục MUST DO ngắn hơn tên nhóm đã ghi ("Topping ly 1" so với "Chọn Topping ly 1") được chấp nhận theo cùng tỉ lệ và luật số (`segment_covered_by_evidence` so hai chiều). Lời từ chối nói "ở trên trang nhưng ngoài màn, cuộn tới" khi chữ đó đã được thấy.
  7. `ee0e3765`: model hỏi lại dưới tên nhóm tự đặt ("Topping thêm") gồm món chung của hai nhóm topping. Do hai nhóm hoà nhau nên chốt không đoán và hiện thẻ. Sửa `_form_reask_decision`: nếu mọi nhóm hoà đều đã trả lời và hệ thống đã tick, xác nhận xong thì trả "auto" với lời "đã tick, đừng bấm lại (sẽ bỏ tick)".
- **Kết quả:** `e4a75bfa` **PASS** 112 s, 5 lượt model, 1 thẻ, 0 lần từ chối; applier 10/10 trong 34 s (10 bấm, 10 vuốt), 10/10 `filled`. Trước applier: 0/9 lượt đạt.
- **Test thêm:**
  - `test_flash_form_applier.py` (+7)
  - `test_flash_quoted_literal_reminder.py` (3, mới)
  - `test_flash_scroll_anchor.py::test_row_clipped_by_the_pinned_bar_is_not_a_group_heading` (fixture `clipped_row_under_pinned_bar.json`)
  - Hồi quy **1371 passed**.

### [L-173] Tăng tốc thăm dò/tự tick form + tiêu đề nhóm bị OCR đọc sai tách đôi nhóm (`promo_form` / máy ảo, `b532479a`, `6e5b39b7`, `edb5cbab`) — ĐÃ SỬA (16/12)
- **Bối cảnh:** mốc `e4a75bfa` 112 s, phần lớn là 24 chu kỳ vuốt (~3,5 s: kéo ~1 s, chờ ổn định ~0,9 s, chụp lại, OCR, SVG).
- **Giữ lại (đo được có lợi):**
  1. `adb_driver._drag_without_fling`: 2 bước `MOVE` thay vì 4. Đo trên máy ảo (bảng quảng cáo đã kéo đóng): điểm dừng như nhau, nội dung đứng yên sau khi nhấc tay (chỉ thanh cuộn Chrome mờ dần), nhanh hơn ~50 ms/cú.
  2. Dùng lại khung hình cuối của bước chờ ổn định: `_wait_screen_settled` kết thúc trên 2 khung giống nhau, nên `observe(reuse_recent_frame=True)` lấy luôn khung đó (driver giữ khung ≤ 0,25 s, xoá khi có bất kỳ thao tác nhập nào). Thời gian chụp sau ổn định ~0,13 s → ~0.
  3. Applier vuốt dài (`stride_span_norm`, `travel` 0,85 trong `svg_swipe.safe_swipe`) thẳng tới màn đã lưu có món cần tick, bỏ qua màn không có món; định vị lại trên toàn bộ bản đồ màn nên điểm đáp không cần trùng màn đã lưu.
- **Đã thử và gỡ (đo được không có lợi):**
  - Nhịp thăm dò đo động (vùng cuộn trừ 2,5 hàng): 3 cú đầu đi 584–680 px rồi mất neo khi thanh tiêu đề ghim xuất hiện; bộ chống trượt rút nhịp xuống 364 cho cả phần sau → chậm hơn (`b532479a` 128 s).
  - Cache dòng VietOCR: offline trên 14 màn thật trúng 22% (khoá chính xác, 0 sai), khi chạy thật 0/216 dòng trúng (chữ đã cuộn được Chrome vẽ lệch điểm ảnh). So khớp có dung sai trả về sai ('+7.000' cho '+8.000', '03:44' cho '03:45').
- **Lỗi tìm thêm (`6e5b39b7` FAIL):** trên một màn "Chọn Ly Mua" bị đọc "Chọn Ly viua" → nhóm thứ hai lặp 9 lựa chọn; trần 60 lựa chọn của thẻ cắt mất nhóm cuối "Mức đường". **Sửa:** `form_probe._misread_twin` gộp vào nhóm liền trước khi tiêu đề (bỏ dấu) giống ≥ 0,8, cùng chữ số, và lặp ≥ 2 lựa chọn của nhóm trước ("Topping ly 1/2" khác chữ số, "Mức đá/Mức đường" 0,67 nên vẫn tách).
- **Test:** `test_adb_frame_reuse.py` (3, mới); `test_flash_form_applier.py` +3 (`test_applier_long_strides_skip_screens_without_picks`, `test_stride_span_norm_goes_straight_to_the_target_screen`, `test_probe_merges_a_heading_misread_on_one_screen` với fixture `promo_form_probe_5.json` — fail trên code cũ). Hồi quy `mcp/ agents/ llm/ utils/` + driver: 1626 passed (1 lỗi có sẵn `test_ai_io_logger` chỉ fail khi chạy chung, cả trên code gốc).
- **Kết quả:** `edb5cbab` **PASS** 116 s (mốc 112 s; lượt model khác nhau), applier 27,9 s / 8 vuốt (mốc 34,3 s / 10).
- **Bổ sung sau phản biện:**
  - Chờ ổn định sau vuốt ~0,94 s không phải do ngủ `settle_ms` ban đầu (chỉ `manage_app` ngủ), mà do mỗi khung của vòng kiểm chụp qua `take_screenshot` → `driver.get_screen_data()` luôn ngủ 0,3 s trước khi chụp. Sửa: chỉ sau cú kéo không quán tính (`hold_ms`), các khung kiểm dùng `skip_settling` (`session.screenshot_b64(skip_settling=True)` → tool `take_screenshot(skip_settling)` → actuator → controller → driver). Thao tác khác giữ 0,3 s giữa 2 khung để nhận ra hiệu ứng chuyển chậm. `916424ab` PASS: chờ ổn định sau vuốt 0,43 s/cú (tổng 24,3 → 9,4 s); thời gian ngoài model 100,6 → 95 s (lượt này model chậm, 62 s, nên tổng 157 s).
  - `_misread_twin` thêm điều kiện vị trí: tiêu đề đọc sai phải nằm đúng chỗ tiêu đề nhóm trước dời tới (`y_prev - shift`, shift đo bằng neo giữa 2 màn liền nhau, sai số ≤ max(12 px, 2% H)); không đo được shift thì không gộp. Chặn nhóm chữ cái liền nhau ("Size cup A/B", giống 0,9, cùng S/M/L).
  - Test thêm: `test_misread_twin_needs_the_moved_heading_position`, `test_settle_frames_skip_the_driver_delay_only_after_a_held_drag`; hồi quy 1628 passed.

### [L-174] Grab máy thật `fc0fc166`: thẻ form gom nhóm sai, không cuộn tới đáy, tìm kiếm lặp — ĐÃ SỬA (16/12, chờ chạy lại trên máy thật)
- **Triệu chứng:** thẻ có nhóm "MUA 1 MÓN MỚI TẶNG 1 BE.." (là tên món thu nhỏ trên thanh tiêu đề ghim, không phải mục) chứa món lặp của "Ly Mua"/"Ly Tặng"; "Chọn Ly Tặng" chứa topping của "Topping ly 1"; "Topping ly 2" chỉ có 1 món, các nhóm sau không có. Ở bước tìm kiếm, model bấm 2 lần vào ô tìm kiếm (đang chứa "Trà Sữa Maycha") như thể đó là kết quả → mở lại màn soạn tìm kiếm, lặp.
- **Nguyên nhân gốc:**
  1. Thanh ghim được OCR đọc lúc có dấu "-" lúc không; nhận thanh ghim so chữ chính xác nên 3 màn coi nó là tiêu đề nhóm, gom các hàng ngay dưới nó.
  2. Cụm hàng không tiêu đề ở đầu màn (phần cuối "Topping ly 1" đã thấy ở màn trước) bị gộp vào nhóm mới nhất ("Chọn Ly Tặng").
  3. Trần 14 cú vuốt: trên máy 1280x2772 mỗi cú kéo không quán tính chỉ ~22% màn, chưa tới đáy form.
  4. Các nhóm phình vì món lặp, vượt trần 60 lựa chọn của thẻ, nhóm cuối bị cắt.
  5. Bấm ô nhập đang chứa chữ mình gõ không bị chốt nào chặn (mô tả chứa đúng chữ của ô nên chốt mô tả lệch cho qua).
- **Cách sửa:**
  1. `scroll_anchor._pin_key`: khoá thanh ghim chỉ giữ chữ và số (bỏ dấu câu, khoảng trắng).
  2. `form_probe.overlap_group`: hàng đầu màn có trên màn trước đúng ở `y + shift` (shift từ ≥ 2 neo đồng thuận) thuộc nhóm mà màn trước đã gán; toàn bộ là hàng cũ thì bỏ (`dropped_overlap_rows`), có hàng mới thì nối vào nhóm đó (`continued_prev_screen_group`). Theo vị trí, không theo tên (nhóm sinh đôi trùng tên). `_misread_twin` cũng chỉ tin shift có ≥ 2 neo.
  3. `max_swipes` 14 → 40 (vẫn dừng khi 2 cú không có món mới hoặc trang không cuộn): chỉ áp dụng cho thăm dò form; danh sách sản phẩm không bị thăm dò.
  4. `max_form_options` mặc định 60 → 100.
  5. `typed_field_guard.own_query_field_note` (module mới) + `TapGuardsMixin._own_query_field_tap`: bấm ô nhập đang chứa chữ agent đã gõ bị chặn 1 lần kèm giải thích (kết quả là các hàng bên dưới); gửi lại thì cho qua.
- **Test:** `test_grab_combo_probe_groups_rows_by_position` (fixture `grab_combo_probe.json`, 15 màn thật; fail trên code cũ ở cả 2 lỗi gom nhóm), `test_pinned_title_read_with_and_without_its_dash_is_one_key`, `test_flash_typed_field_guard.py` (2). Hồi quy 1635 passed.

### [L-175] Gom nhóm form bằng ghép cặp màn hình + khử trùng Union-Find + tín hiệu thị giác (`form_stitcher.py`, Đợt A của `KE_HOACH_GHEP_TRANG_FORM_VA_INPUT.md`) — ĐÃ SỬA (16/12)
- **Triệu chứng:** Cách gom nhóm cũ ghép từng màn theo ~8 quy tắc vá tên chuỗi (`_misread_twin`, `overlap_group`, `_carry_form_scroll_group`, …) vẫn có nguy cơ tách đôi hoặc gộp nhầm khi OCR đọc sai tiêu đề/món hoặc gặp app có bố cục mới; nút đáy đổi giá theo mỗi cú tick (`Add to Basket - 42.000 → 49.000`) không bị lọc bởi `pinned_keys` so theo chữ.
- **Nguyên nhân gốc & đo đạc:**
  1. `svg_observation._element()` chưa truyền thuộc tính `bold` từ `img_to_svg` (`r["elements"]` dùng `"box"` thay `"bounds"`). Sau khi sửa và dựng lại 8 bộ fixture từ ảnh chụp thật trong `traces/`, đo được **72/72 (100%)** tiêu đề nhóm có `bold=True` và **0/28 (0%)** lựa chọn có `bold=True`; tỉ lệ chiều cao chữ tiêu đề/lựa chọn trung vị **1.31x**.
  2. Cộng dồn toạ độ tuyệt đối qua nhiều màn bị trôi sai số; cặp màn có nhãn lặp giữa các nhóm (`Mức đá` vs `Mức đường`, `Chọn Ly 1/2/3`) dễ bị alias nếu không kiểm xung đột nhãn hoặc không ưu tiên bước cuộn hợp lệ `[0.18H, 0.85H]`.
- **Cách sửa:**
  1. `artemis/vision/svg_observation.py`: khớp `bold_boxes` theo tâm hộp (`±4 px`) và gắn `el["bold"] = True`.
  2. `artemis/agents/flash/form_stitcher.py` (mới): `geometric_pinned_boxes` + `drop_geometric_pinned` lọc thanh ghim theo vùng hình học (kể cả nút đáy đổi giá); `pair_scroll_shift` ưu tiên neo duy nhất không xung đột, fallback có trừ xung đột nhãn (bỏ qua phần tử đồng phẳng cùng hàng như tiêu đề + chip luật); khử trùng từng cặp màn liền kề bằng Union-Find (không ghép qua ranh giới mất neo `None`, không gộp hàng khác chữ số, bầu chọn nhãn theo khoảng cách tới tâm vùng nội dung — không phụ thuộc ngôn ngữ); gom nhóm 1 lần theo thứ tự Y bằng `bold`, chiều cao chữ, lề trái, chip luật bên phải và loại ô chọn, xuất `probe_screens` tương thích `FormApplierMixin`.
  3. `artemis/config/agent.py`, `runner.py`, `form_probe.py`, `form_applier.py`: thêm cờ `agent.flash.user_choice.form_grouping` (`"stitch"` | `"legacy"`, mặc định `"stitch"`), truyền `pinned_boxes` vào `form_applier.py`. Giữ nguyên nhánh `legacy` để so sánh/fallback (không xoá quy tắc cũ trong cùng commit).
- **Test:** `tests/unit/agents/test_flash_form_stitcher.py` (11 test: **8/8** bộ fixture ảnh thật khớp `tests/fixtures/form_stitcher/ground_truth.json`, nút đáy đổi giá, ranh giới mất neo, cờ `form_grouping`). Hồi quy `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`: **1392 passed, 5 skipped**.
- **Bổ sung (rà lại 16/12, Claude):** đáp án cũ chỉ kiểm "≥ N món" + vài món bắt buộc (so khớp mờ 0,80), nên 4 lỗi lọt qua mà test vẫn pass. So với danh sách món thật trong `promo_form.html`:
  1. **Món hết hàng mang tên của nhãn hết hàng:** `_screen_items` lấy chữ gần ô chọn nhất trên cùng hàng làm tên, bỏ qua tên mà bộ chuyển đã gắn cho ô (`data-label`). Kết quả: "Trà Sữa Kem Trứng Khè L" thành "Đã hết". Sửa: giữ tên của chính ô chọn; các chữ khác trên hàng chỉ là chi tiết. Nếu ô không có tên thì ưu tiên chữ ở phía trống của ô.
  2. **Nhãn bị OCR tách đôi** ("Trà Lựu Đỏ Th" + "hạch Dừa M", "Choco Mint The" + "Mát M"): `_label_tail` + `_join_split_line` ghép mảnh nằm bên phải ô chọn, trước cột giá, và bỏ chữ trùng ở chỗ cắt. Trước khi sửa, hai món "…Mát M" và "…Mát L" của Grab cùng đọc thành "Choco Mint The" và bị gộp làm một (`80dbe8d5`: 7 → 8 món mỗi ly).
  3. **Quãng cuộn đúng bị loại vì "xung đột" giả:** `_shift_conflict_count` coi mảnh nhãn bị cắt, hay chữ đọc sai trên cùng hàng (giá "+7.000" đọc thành "TI.UUU"), là va chạm nhãn. Hệ quả: chọn sai quãng cuộn (632 thay vì 528 px) hoặc mất neo, nên hàng bị lặp ("Trân Châu Trắng"/"Trăng") hoặc thêm món rác. Sửa bằng `_same_line_reading` (cùng chữ số, và gần đúng chính tả hoặc là phần đầu/cuối của nhau). Hàm này dùng chung cho kiểm xung đột và khử trùng.
  4. **Chọn bản đọc bị cắt làm tên hiển thị:** `_pick_representative` xếp bản đọc là phần đầu/cuối của một bản dài hơn trong cùng cụm xuống cuối.
  5. **Không có đường lui:** `form_probe` gọi thẳng `stitch_and_group`. Nay nếu nó lỗi hoặc không ra nhóm nào thì quay về cách gom cũ.
  6. **Hỏi lại sau khi đã tick 10/10 (máy ảo `e39bed2f`):** model hỏi lại với tên nhóm chép kèm luật ("Chọn Topping ly 1 (Không bắt buộc, tối đa 20)"), tên món chép kèm giá ("Hạt Nổ Củ Năng (+7.000)") và tên trang ở thanh ghim làm tên nhóm. `_form_reask_decision` so tên đúng từng chữ nên coi là câu hỏi mới, hiện lại thẻ và tick lại lần 2 (16 vuốt, 41 s). Sửa: tên nhóm đã trả lời mà là phần đầu của tên được hỏi (theo sau là dấu cách hoặc ngoặc) thì là cùng nhóm; tên món so bằng `fold_choice_label` (bỏ giá). Test: `test_reask_with_rule_in_title_and_price_in_labels_is_not_shown` (fail trên code cũ).
  7. **Applier vuốt quá màn cuối (máy ảo `70babe43`, FAIL 9/10):** ở cuối trang, lần vuốt thăm dò cuối chỉ cuộn ~190 px vì trang đã chạm đáy. Nhưng `stride_span_norm` luôn kéo đủ nhịp 520‰ khi đi sang màn kề bên (và kéo ít nhất 520‰ khi đi xa hơn), nên trượt quá màn có "Mức đá → Ít" và hàng đó nằm dưới thanh đáy. Thêm nữa, `probe_screen_offsets` cộng dồn quãng cuộn: chỉ một cặp màn mất neo (ở cuối trang, thanh tiêu đề ghim làm vùng nội dung còn ~820 px, hai màn chỉ chồng ~1,5 hàng) là mọi màn sau đều mất quãng cuộn. Model sau đó tự bấm "Ít" nhưng trúng nhóm sinh đôi "Mức đường", ghi đè "Không". Sửa:
     - `stride_span_norm` kéo đúng quãng đo được, giới hạn trong [60‰, 800‰].
     - `probe_screen_segments` cho mỗi đoạn sau chỗ mất neo đánh lại quãng cuộn từ 0, và chỉ so quãng cuộn trong cùng đoạn. Khi tìm neo, thử thêm `pair_scroll_shift` với ít nhất 2 điểm neo.
     - Test: `test_page_end_stride_uses_measured_gap_not_probe_stride` (fixture `form_stitcher/70babe43.json`, dựng lại từ ảnh).
     - **Chưa sửa:** vùng chồng mỏng giữa hai màn thăm dò ở cuối trang.
  8. **Applier đọc tên tách đôi khác bộ gom nhóm (mô phỏng trên trace Grab `fc0fc166`):** bước gom nhóm ghép thành "Choco Mint The Mát L", còn applier đọc màn hiện tại thành "Choco Mint The". Hai tên không khớp nên applier vuốt đến hết số lần cho phép. Sửa: `form_applier._join_label_tails` ghép tên giống bộ gom nhóm. Test: `test_applier_reads_split_labels_like_the_stitcher`.
  9. **Nhóm cuối bị lặp, lựa chọn tick vào nhóm sinh đôi (máy ảo `caa16367`, FAIL 9/10):** ở đáy trang, cú vuốt cuối chỉ cuộn 204 px (< 18% màn). `pair_scroll_shift` trừ 4 điểm cho quãng ngắn, nên quãng đúng (4 nhãn khớp) thua quãng sai 596 px (1 nhãn khớp). Thẻ ra 2 nhóm "Mức đường"; "Mức đường → Không" bị bấm vào "Không" của "Mức đá", rồi bị ghi đè. Sửa: khi không có xung đột, quãng ngắn chỉ bị trừ 2 điểm. Fixture `caa16367` có trong đáp án (fail với mức trừ cũ).
  10. **Applier lạc sang danh sách sinh đôi (máy ảo `1ad2dd24`, FAIL, tick 6/10):** sau một cú kéo dài, `locate_on_probe_map` chỉ tìm trong cửa sổ nhỏ quanh màn đang tưởng mình đứng. Vì "Topping ly 1" và "Topping ly 2" trùng tên món, nó cứ khớp vào Topping ly 2 dù trang đã cuộn sang Topping ly 1, nên 4 món không tìm thấy. Sửa: thêm `motion` (quãng cuộn đã đo + hướng và độ dài cú kéo vừa rồi); vị trí khớp nào trái với cú kéo (đi ngược hướng quá 8% màn, hoặc xa hơn cú kéo + 15% màn) bị loại. Nếu loại hết thì quay về cách tìm cũ. Test: `test_relocalize_rejects_twin_list_that_contradicts_the_drag` (code cũ chọn sai danh sách).
  11. **Kéo-để-làm-mới xoá hết lựa chọn (cùng lượt `1ad2dd24`):** sau khi lạc vị trí, applier vẫn vuốt lên (kéo ngón tay xuống) để tìm các món chưa thấy, kể cả khi đã ở màn thăm dò đầu tiên. Ở đầu trang, Chrome coi cú kéo đó là kéo-để-làm-mới: trang tải lại, cả 6 lựa chọn đã tick bị xoá (trang báo `checked []`). Sau đó model báo xong mà không có bằng chứng, bị bộ kiểm hoàn thành từ chối nhiều lần nên lượt kết thúc `failed`. Sửa: không vuốt lên khi đang ở màn thăm dò đầu tiên (`curr_idx == 0`, lệch ≤ 10% màn), vì phía trên không có gì trong bản đồ; dừng với `reached_top`. Test: `test_applier_never_drags_up_past_the_first_probe_screen` (fail khi bỏ chốt).
  - **Mô phỏng applier trên trang cuộn liên tục:** cú kéo dịch trang đúng số px của nó, có thêm sai số ngẫu nhiên ±8%; màn hiển thị là màn đã lưu gần nhất. Chạy trên 11 bộ fixture thật, mỗi bộ 6 tổ hợp lựa chọn × 2 mức sai số: 132/132 đạt.
  - Đáp án `ground_truth.json` thêm `n_options` (số món chính xác của từng nhóm) và các món từng sai; ngưỡng `must_include` nâng lên 0,90. Test mới: `test_form_probe_falls_back_to_legacy_when_stitch_fails`.

### [L-176] Grab `acd1d347`: tự bấm hộp thoại quyền, chọn gợi ý lệch tên, icon bị chặn, tick topping bị chặn — ĐÃ SỬA (17/12)
- **Hộp thoại quyền hệ thống:** model tự bấm "Không, cảm ơn" trên hộp thoại bật vị trí. Sửa: `flash/permission_guard.py` (`PermissionGuardMixin`) đọc gói của cửa sổ đang focus (`dumpsys window`, 1 lần mỗi màn); nếu là thành phần hệ điều hành hỏi quyền (`permissioncontroller`, `packageinstaller`, `gms`) thì chặn cú bấm cho tới khi người dùng đã trả lời một thẻ hoặc gõ chỉ dẫn kể từ lúc hộp thoại hiện, và bảo model hỏi bằng `ask_user_choice`. Test: `test_flash_permission_guard.py`.
- **Gợi ý tìm kiếm lệch tên:** gõ "trà sữa maycha", model bấm gợi ý "Trà Sữa Matcha" (SVG tách thành "Trà Sữa" + "Matcha"). Sửa: `typed_field_guard.query_drift_note` + `tap_guards._query_drift_tap`: hàng (ô bấm + chữ cùng hàng bên phải) có chung chữ với câu đã gõ nhưng thiếu một chữ (≥ 3 ký tự) thì chặn 1 lần, nêu chữ thiếu; chỉ khi câu đã gõ còn hiện trên màn (ô tìm kiếm / kết quả), nên trong menu quán không bị chặn. Test: `test_suggestion_that_drops_a_typed_word_is_refused_once`.
- **Icon và chú thích là một ô:** bấm ảnh [8] mô tả "Đồ ăn" bị chặn vì "unlabeled control" dù chữ "Đồ ăn" [10] nằm ngay dưới. Sửa: `tap_guards.icon_caption_pair` (chồng ngang ≥ 50%, khe dọc ≤ 0,6 chiều cao ảnh) được coi như cùng hàng. Test: `test_icon_tile_with_caption_under_it_is_not_refused` (fail trên code cũ). Ngược lại, icon nhỏ ở thanh trên cùng (`top_bar_icon`: đáy ≤ 12% màn, rộng ≤ 15%, vd nút back cạnh tiêu đề) không còn được tiêu đề cùng hàng "đặt tên": mô tả là tiêu đề mà bấm vào nút back thì bị chặn 1 lần. Test: `test_unlabeled_top_bar_icon_is_not_named_by_the_title_beside_it`.
- **Tick topping bị chốt cam kết chặn hết:** có chỉ dẫn gõ giữa chừng nên không còn là `pure_no_commitment`; chốt so ô bấm với khung "đã quan sát" của executor, vẫn là khung trước khi thăm dò cuộn trang, nên cả 9 cú tick bị coi là "vùng đích đã đổi". Sửa: applier đặt `executor.pre_screenshot_bytes` bằng khung của chính màn đang tick (`_frame_bytes`). Chính sách giữ nguyên: có luật tuỳ chỉnh / chỉ dẫn thì vẫn hỏi Prompt-2. Test: `test_applier_hands_the_gate_the_frame_its_rows_come_from` (fail khi bỏ sửa).
- Cùng đợt (L-175 bổ sung): applier không vuốt lên quá màn thăm dò đầu (kéo-để-làm-mới xoá hết lựa chọn, `1ad2dd24`); định vị lại loại vị trí trái với cú kéo vừa rồi (danh sách sinh đôi).

### [L-177] Ghi chú gỡ bí giữa chừng kích hoạt Prompt-2 cho cả phiên & applier tick món người dùng chọn vẫn chờ model — ĐÃ SỬA (17/12)
- **Triệu chứng:** Khi AI bị bí ở hộp thoại vị trí và người dùng gõ `"cho phép bật vị trí"`, hệ thống nhét câu đó vào `user_rules.notes` → `pure_no_commitment` thành `False` → mọi cú tick topping do chính người dùng đã chọn trên thẻ `form_options` đều bị đẩy qua model Prompt-2 (mất 5–15 s/ô). Ngoài ra nhánh `_form_applier_trusted_tap` cũ bỏ qua luôn bước kiểm pixel sống `_verify_live_target_unchanged`.
- **Nguyên nhân gốc:**
  1. `commitment_gate._guard_commitment_action` vừa ràng buộc `_form_applier_trusted_tap` vào `pure_no_commitment`, vừa `continue` trước khi gọi `_verify_live_target_unchanged`.
  2. Mọi ghi chú gõ giữa chừng đều bị coi là luật cấm trong `run_notes()`, `_active_safety_rules()`, `_resolve_commitment_mode()` và `is_pure_no_commitment_rules()`, không phân biệt lệnh thao tác với lời cấm.
  3. Trong vòng lặp applier không poll file injected-instruction nên không thể phát hiện ghi chú mới phát sinh giữa chừng lúc đang tick.
- **Cách sửa:**
  1. `artemis/mcp/commitment_gate.py`: chạy `_verify_live_target_unchanged` trước nhánh `_form_applier_trusted_tap`, rồi miễn gọi LLM Prompt-2 cho cú bấm từ `FormApplier` (kể cả khi có luật cấm riêng; chỉ kiểm bằng model khi AI tự quyết định như "Để AI tự chọn").
  2. `artemis/agents/flash/form_applier.py`: thêm `_check_mid_apply_user_note` chủ động poll injected instruction trước mỗi cú tick (và cập nhật `pre_screenshot_bytes` trước cú restore toggle); nếu có ghi chú mới đến sau khi trả lời thẻ thì tắt `_form_applier_trusted_tap` cho các cú còn lại.
  3. `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/runner.py`, `choice_handler.py`, `commitment_gate.py`, `tap_guards.py`, `artemis/mcp/tap_safety_judge.py`: thêm `UserNote(tuple)` mang trường `kind` (`instruction` | `prohibition`), phân loại 1 lần bằng LLM (`classify_user_note`, fail-closed về `prohibition` khi lỗi/không rõ, không dùng danh sách từ khoá). Cả hai loại vẫn nằm trong prompt; chỉ `prohibition` mới đi qua `run_notes()` để bật gate / tắt `pure_no_commitment`.
- **Test:** `test_commitment_gate_trusted_applier_tap_policy`, `test_applier_rearms_prompt2_when_note_arrives_mid_apply`, `test_mid_run_note_classification_instruction_vs_prohibition_and_fail_closed`. Hồi quy `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`: **1410 passed, 5 skipped**.
- **Rà lại L-177 (17/12):** (1) `UserNote` là tuple con có `__new__` 3 tham số nên `copy.deepcopy` / `pickle` ném `TypeError`; thêm `__getnewargs__` / `__reduce__` / `__deepcopy__`. (2) `user_rules.json` ghi ghi chú thành cặp 2 phần tử, mất `kind`; giờ ghi `[nhãn, chữ, kind]`. (3) `_check_mid_apply_user_note` đọc file chỉ dẫn là **lấy mất** nó: lượt sau không còn chữ đó trên bản ghi bước và đuôi observation; giờ applier cất `(chữ, guidance)` vào `_stashed_injection` để vòng lặp lượt sau dùng lại. (4) Ghi chú mới không được đếm khi danh sách ghi chú đã đầy (`MAX_USER_NOTES` cắt bớt nên độ dài không tăng); giờ đọc được chữ mới là tính. Test: `test_note_read_during_apply_is_kept_for_the_next_turn_and_counts_when_notes_are_full`, `test_user_note_survives_copy_and_pickle`.

### [L-178] Grab `4399a689`: huy hiệu trên ảnh món bị nhận là nhóm chip, bấm ảnh món chưa đọc tên, thông báo nổi thành tiêu đề nhóm — ĐÃ SỬA (17/12, chờ chạy lại trên máy thật)
- **Triệu chứng:** (1) Ở trang quán, hai huy hiệu "Bán chạy" / "Được yêu thích" in trên ảnh món dưới tiêu đề "Dành cho bạn" bị coi là nhóm chip lựa chọn → hệ thống nhắc `form_options`, form probe vuốt lên xuống trên trang quán (bước 8–11), thẻ hỏi chứa "Đặt trước", "Chia sẻ", "GrabMore"… (bước 12); nhắc `pick_item` không bao giờ chạy vì `_add_comparable_items_hint` `return` ngay khi có nhóm. (2) Bị chặn 1 lần (`declined_option_tap`), model gửi lại và bấm vào ảnh món "Bán chạy" khi tên món còn bị thanh đáy che (bước 14) → mở combo không ai chọn. (3) Thông báo Telegram nổi lên đè tiêu đề "Chọn Ly Tặng" lúc probe (bước 27–28): chữ "Reply / Mark as read" thành tiêu đề nhóm giả "Reply Trân Mark as read Mai M", 10 món mất luật "Chọn 1".
- **Nguyên nhân gốc:** (1) `svg_choice._chip_candidate` chỉ xét kích thước khối bo tròn, không xét khối nằm trong ảnh. (2) Không có chốt nào cho cú bấm vào ảnh thẻ món khi tên thẻ chưa hiện. (3) `overlay_banner.banner_by_shape` loại thẻ theo lề hai bên trên đường bao **thô**; bóng của thẻ nối với đường kẻ ngang toàn màn của trang nên đường bao tràn hai mép → bị coi là thanh tiêu đề; ngoài ra `svg_form_groups` / `form_stitcher` không bỏ phần tử `overlay`.
- **Cách sửa:** (1) `svg_choice._badge_on_picture`: khối nằm gọn trong ảnh có diện tích ≥ 4 lần nó là huy hiệu, không phải chip. (2) Module mới `flash/nameless_card_guard.py` (`nameless_card_picture` + `NamelessCardGuardMixin._nameless_card_tap`, gọi trong `runner.py` trước `unasked_comparable_item`): cú bấm rơi vào ảnh thẻ món (có ảnh cùng cỡ khác = danh sách thẻ) mà `_title_for` không thấy tên → chặn, bảo cuộn tới khi tên hiện; chặn cả khi gửi lại, tối đa `MAX_REFUSALS=2` lần mỗi ảnh để không nhốt model. (3) `banner_by_shape` kiểm lề trên khung đã thu gọn bởi `card_in`; `svg_choice.without_overlay` bỏ phần tử `overlay` trong `svg_form_groups`, `svg_comparable_items`, `form_stitcher.stitch_and_group`. Quét 1500 ảnh trace: 3 ảnh đổi kết quả, cả 3 là thông báo nổi thật, không báo nhầm.
- **Test:** `test_badges_printed_on_product_photos_are_not_a_chip_group`, `test_text_of_a_banner_over_the_app_is_neither_heading_nor_option`, `test_banner_whose_shadow_joins_a_full_width_divider_is_still_found`, `tests/unit/agents/test_flash_nameless_card_guard.py` (6 test). Hồi quy `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`: **1421 passed, 5 skipped**.
- **Rà lại L-178 (17/12):** (1) `target=[x, y]` (toạ độ chuẩn hoá 0–1000) bị đọc thành **2 index** → vừa lọt cú bấm theo toạ độ vào ảnh, vừa có thể chặn nhầm khi số trùng index; giờ `tap_targets` + `_is_point` đổi điểm ra pixel. (2) Bộ đếm `MAX_REFUSALS` khoá theo ô ảnh nên sang màn khác cùng ô lưới thì lọt; khoá giờ là `(ô ảnh, screen_signature)`. (3) `nameless_card_picture` bỏ phần tử `overlay` để chữ thông báo nổi không thành tên thẻ. Test: `test_a_tap_by_point_on_the_picture_is_caught_and_a_point_is_not_read_as_two_indexes`, `test_refusal_count_is_per_screen_not_per_slot_of_the_grid`, `test_banner_text_under_a_picture_is_not_the_cards_name`.
- **Bổ sung L-178 (17/12) — thông báo nổi là tác động bên ngoài: kệ khi không ảnh hưởng, vuốt ẩn khi ảnh hưởng (thay cho bản "luôn chờ 7 s"):** (1) Bình thường chỉ gắn cờ `overlay` + dòng báo "bỏ qua, không phải của app", không chờ. (2) Khi hệ thống tự đọc trang (form probe, tự tick; `observation.overlay_banners_hidden` bọc 2 lời gọi trong `choice_handler.py`), `observation._hide_overlay_banner` vuốt thông báo lên vào thanh thông báo (`hide_gesture`, 200 ms), chụp lại; vuốt không đi thì chờ tối đa 7 s (`wait_banner_gone`); vẫn không đi thì nhớ khung (`ctx.persistent_svg_banner`) để không thử lại. (3) Cú bấm/gõ của AI rơi vào vùng thông báo: guard mới `flash/banner_guard.py` (`tap_under_banner`) vuốt ẩn 1 lần mỗi thông báo, từ chối cú bấm để AI ngắm lại trên màn mới. (4) Máy ảo (Chrome, chế độ tối): thẻ thông báo tối dính với thanh địa chỉ tối → khối tràn mép, góc vuông, bị loại; `banner_by_shape` thêm đường dự phòng tách thẻ theo đúng màu nền của nó (`_band_colours`, chỉ chạy khi có khối rộng sát đỉnh; +~20 ms/màn). Giới hạn còn lại: thẻ thông báo **cùng màu** với trang (thông báo sáng trên app sáng) vẫn chỉ bắt được bằng so ảnh khi trang đứng yên. Test: `test_a_notification_is_left_alone_when_the_system_is_not_reading_the_page`, `test_while_reading_the_page_a_notification_is_flicked_into_the_shade`, `test_a_notification_the_flick_did_not_move_is_waited_out`, `test_a_notification_that_stays_is_tried_once_then_left_flagged`, `test_hide_policy_is_scoped`, `test_dark_notification_over_a_dark_browser_toolbar_is_split_out_by_its_own_colour` (2 ảnh thật máy ảo trong `tests/fixtures/`), `tests/unit/agents/test_flash_banner_guard.py` (3).
- **Mô phỏng máy ảo L-178 (17/12, `promo_form` + SMS mỗi 12 s, `a1c38791`) — FAIL, không do thông báo:** thông báo được vuốt ẩn khi probe; 2 cú tick thừa ("Hạt Nổ Củ Năng", "Pudding Trứng Sữa") do AI tự bấm sai hàng ở bước 42–43: mô tả "Thạch Dừa" / "Kem Trứng Khè" (chưa có trên màn) gửi vào ô của hàng khác. Guard L-102 `_row_label_mismatch` để lọt vì (1) thẻ được trả lời bằng chữ tự gõ (OCR đọc tiêu đề "Chọn Ly Tặng" thành "Chon Lv Tăng" nên bộ chấm không khớp) → `_pending_form_selections` rỗng, mô tả không bị coi là "gọi tên lựa chọn"; (2) chung **một từ** "trứng" với nhãn hàng là cho qua. Sửa: `choice_handler` giữ `_card_option_labels` (tên lựa chọn của thẻ form vừa hỏi, không bị xoá sau thao tác); `tap_guards._named_option` + so **cả tên** khi mô tả gọi tên lựa chọn. Bước cuộn về đầu trang sau câu trả lời tự gõ (`_restore_probe_top_if_at_bottom`) cũng được bọc `overlay_banners_hidden`. Test: `test_option_offered_on_a_card_answered_by_typing_is_refused_on_another_row`.
- **Bài học:** một khối chữ trên ảnh là nhãn của ảnh, không phải điều khiển; chốt "chặn 1 lần" bị lách bằng gửi lại, chốt về thông tin còn thiếu phải chặn tới khi thông tin xuất hiện (có trần để không kẹt).

### [L-179] Grab `bb54c25d`: gõ vào trang chưa tải xong, đồng hồ đếm ngược bị coi là thông báo, danh sách quán thiếu/sai tên, câu dặn cũ làm bộ kiểm chặn nhầm — ĐÃ SỬA (17/12, chưa chạy lại trên máy thật)
- **Gõ trúng quảng cáo (bước 9):** lúc AI nhìn, trang mới là khung xương, ô tìm kiếm ở y=568. 6 giây sau trang tải xong, ô dời lên, chỗ cũ là banner; cú chạm mở tấm "Deal chớp nhoáng" mà kết quả vẫn ghi "Typed". Kiểm pixel sống chỉ chạy cho thao tác thứ 2 trở đi trong chuỗi. Sửa: `mcp/stale_field_guard.py`, trước mọi `input_text` có ô đích, so vùng ô với khung AI đã thấy; đổi ≥ 22% (trang thật: 69%) thì không chạm, chụp lại màn, trả màn mới cho AI. Chỉ chặn 1 lần mỗi chỗ; gợi ý trong ô tự đổi chữ không tính.
- **Không kéo được tấm quảng cáo xuống (bước 11):** `banner_by_diff` lấy khung bao các ô đổi; chỉ đồng hồ đếm ngược đổi (1,4% điểm ảnh) mà cả đầu tấm bị coi là "thông báo ngoài app", nên cú vuốt đóng bị đổi thành vuốt **lên**; AI phải dùng BACK. Sửa: thẻ mới hiện phải đổi ≥ 50% điểm ảnh của nó (`APPEARED`).
- **Danh sách 2 quán, tên "MAYCHA Muying" (bước 15):** ảnh quán nhạt màu trượt `_photo_inside` nên thành `outline`: ảnh 1 lấy chữ logo làm tên, ảnh 2 không có số nên mất khỏi danh sách; nhãn "QC" trước tên làm tên lệch phải nên bị bỏ. Chính dòng nhắc của hệ thống đưa danh sách sai này cho AI. Sửa: `img_to_svg/photo_frame.py` nhận ảnh theo vân (600 ảnh trace: ảnh thật có ≤ 11% ô phẳng, nút/thẻ ≥ 64%); `svg_choice`: tên đứng sau nhãn ngắn, tên cạnh ảnh thắng chữ trong ảnh, tách hàng quán với dải món, bỏ đầu trang quán, chữ thanh ghim không là tên thẻ; dòng nhắc liệt kê đủ (tối đa 8) và yêu cầu đưa hết vào thẻ. So cũ/mới trên 90 ảnh trace: 1 ảnh đổi, đổi đúng.
- **Commitment block ở bước 17:** câu dặn "thoát ra và tìm kiếm lại" (T+03:34, đã làm xong) nằm mãi trong danh sách CẤM gửi Prompt-2, nên bấm món bị coi là trái lời. Sửa: `JUDGE_SYSTEM_PROMPT` nói rõ chỉ phần cấm của câu gõ giữa chừng mới là luật; `CLASSIFY_NOTE_PROMPT` thêm thoát/tìm lại là lệnh thao tác; khối luật nhắc AI lệnh một lần làm rồi thì thôi. Đo với Gemini 3.1-flash-lite: câu dặn thật → `safe` 3/3; hai câu cấm thật → `forbid` 3/3.
- **Tự bấm combo duy nhất đọc được tên (bước 17):** các thẻ khác mới hiện ảnh nên danh sách chỉ có 1 tên, chốt hỏi người dùng không chạy. Sửa: `nameless_card_guard.only_readable_card` chặn 1 lần mỗi màn, bảo cuộn cho hiện tên rồi hỏi `pick_item`; bỏ qua khi goal nêu tên món hoặc người dùng đã chọn.
- **Test:** `test_stale_field_guard.py`, `test_svg_pale_photo.py`, `test_a_countdown_ticking_in_a_sheet_header_of_the_app_is_not_a_banner`, `test_every_shop_of_a_result_list_is_offered_with_its_name_not_the_logo`, `test_row_picture_read_as_a_framed_box_takes_the_name_beside_it`, `test_shop_header_and_one_dish_are_not_a_list`, `test_judge_is_told_a_typed_command_is_not_a_prohibition`, `test_opening_the_only_dish_that_can_be_read_is_refused_once`. Hồi quy: **1447 passed, 5 skipped**; bộ chuyển SVG: 163 passed.
- **Bài học:** khung bao của vùng đổi không phải vùng đổi, phải đo tỉ lệ đổi bên trong; lệnh một lần không phải luật lâu dài.

### [L-180] Bị chặn một lần là cả phiên dừng (Grab `bb54c25d` bước 17) — ĐÃ SỬA (17/12, chưa chạy lại trên máy thật)
- **Triệu chứng:** bộ kiểm an toàn chặn nhầm cú bấm món; AI báo `failed` ngay, người dùng không được hỏi.
- **Nguyên nhân gốc:** mọi phán quyết `forbid` ở lần đầu đều trả "Do not execute this step; stop and report", không phân biệt nút đặt hàng với một lựa chọn còn đổi được; thẻ hỏi chỉ hiện khi AI bấm lại lần hai. (L-179 đã sửa lý do chặn nhầm; mục này sửa hậu quả.)
- **Cách sửa:** Prompt-2 trả thêm `irreversible` (không danh sách từ khoá). `forbid` + không hoàn tác được, hoặc thiếu / sai trường → chặn cứng và dừng như cũ. `forbid` + còn hoàn tác được → hỏi thẻ "Cho bấm lần này / Không bấm" ngay lần đầu rồi **chạy tiếp**; không hỏi được người dùng thì không bấm và chọn cách khác. Từ chối mềm (`CommitmentBlockError.hard=False`) không tính là đã chặn bước cam kết. `unsure` (gồm quá giờ, lỗi model) vẫn hỏi thẻ như cũ.
- **Đo với Gemini 3.1-flash-lite (3 lần mỗi ca):** đặt đơn, đặt đơn do câu cấm gõ giữa chừng, gửi tin, xoá liên hệ → `forbid` + `irreversible=true`; topping có sữa, món mua 1 tặng 1 → `forbid` + `irreversible=false`.
- **Test:** `test_forbidden_but_undoable_step_asks_the_user_at_once_and_the_run_goes_on`, `test_forbidden_undoable_step_is_still_refused_when_nobody_can_be_asked`, `test_final_or_unclear_forbidden_step_is_refused_without_a_card`, `test_confirm_handler_without_user_tells_an_undoable_step_to_go_on`.
- **Bài học:** độ cứng của chốt theo hậu quả của cú bấm, không theo lúc người dùng gõ luật.

### [L-181] Cú bấm rơi vào thứ vừa hiện ra trong lúc AI hoặc bộ kiểm suy nghĩ — ĐÃ SỬA (17/12, chưa chạy lại trên máy thật)
- **Triệu chứng:** L-179 chỉ kiểm chỗ gõ (`input_text`). `click` / `long_press` đầu lượt không được so lại ảnh khi phiên không có điều cấm hoặc cú bấm là vô hại.
- **Nguyên nhân gốc:**
  1. Phần so pixel nằm rải ở 3 chỗ (gõ, giữa chuỗi bấm, trong chốt cam kết), mỗi chỗ một cách xử lý.
  2. Chốt cam kết so ảnh **trước** khi gọi bộ kiểm (trung vị 4,2 s, p90 9,7 s), rồi bấm mà không nhìn lại.
  3. Vùng đích đổi bị ném `CommitmentBlockError` → `commitment_blocked=True` như đã đụng bước cấm, và không trả màn mới.
  4. Cú chạm hệ thống tự gửi để mở "thanh tìm kiếm giả" (L-093) chạy trước khi kiểm.
- **Cách sửa:** một chốt chung `stale_field_guard.ensure_target_in_place`, là việc **cuối cùng trước lệnh gửi xuống máy**.
  - Bước thường: so với khung AI đã thấy; chụp lỗi thì cho qua; chặn tối đa 1 lần **liên tiếp** cho một chỗ.
  - Bước đã qua bộ kiểm: so lại với đúng khung bộ kiểm đã xem (bỏ qua nếu khung < 0,5 s); chụp lỗi → không bấm; đổi tiếp → vẫn chặn, không có "lần 2 cho qua".
  - Đổi → `TargetMovedError` (`hard=False`): không gửi gì, trả màn mới, không tính là bước cấm.
  - `input_text` chỉ tính khi cả khung ô bị vẽ lại, kể cả khi có luật cấm, nên chữ gợi ý xoay vòng không chặn việc gõ.
  - `FormApplier` (`executor.applier_tap`) giữ cách kiểm riêng. Bỏ `_guard_morphed_target` và tham số `verify_live_target` vì đã thừa.
- **Không dùng ngưỡng "ảnh cũ ≥ 3 s":** 61% cú bấm của Gemini 3.1-flash-lite có thời gian nghĩ < 3 s (bỏ lọt), còn Qwen luôn ≥ 3 s (không tiết kiệm gì). Chi phí: trung vị 0,39 s mỗi lần chụp.
- **Giới hạn:** `click_sequence` chỉ được kiểm khi đi qua bộ kiểm cam kết (chuỗi bấm nhanh dành cho thanh điều khiển tự ẩn); bấm lên video đang chạy có thể tốn thêm 1 lượt AI; còn khe rất ngắn giữa lúc chụp và lúc bấm.
- **Test:** `tests/unit/mcp/test_stale_field_guard.py` (11 ca).
- **Bài học:** kiểm trạng thái phải là việc cuối cùng trước khi hành động; mọi bước chậm chen vào giữa đều làm kết quả kiểm hết hạn.

### [L-182] Chốt "món duy nhất đọc được tên" báo sai khi màn đã hiện nhiều tên — ĐÃ SỬA (17/12)
- **Triệu chứng:** màn có 3 món đọc được tên và 2 ảnh bị cắt ở mép đáy vẫn bị chặn với câu "là món duy nhất đọc được tên".
- **Nguyên nhân gốc:** `only_readable_card` (L-179) chỉ đếm số thẻ chưa có tên (≥ 2), không đếm số thẻ đã có tên. Bấm theo toạ độ `[x, y]` và bấm trong `click_sequence` thì không được kiểm.
- **Cách sửa:** đòi đúng 1 tên đọc được, sau khi bỏ đầu trang bằng `_without_page_header`; `tapped_element` dùng chung cho hai chốt thẻ; xét mọi cú bấm trong chuỗi.
- **Bẫy:** chỉ thêm `sum(bool(t)) == 1` sẽ tắt chốt ở đúng màn gây lỗi L-179: logo quán ở đầu trang cùng cỡ ảnh món (341 px) và cũng có tên, nên đếm ra 2. Lọc theo cỡ ảnh cũng không tách được.
- **Test:** `test_shop_logo_with_its_name_does_not_count_as_a_second_readable_dish`, `test_several_readable_dishes_are_not_called_the_only_one`, `test_only_readable_dish_is_caught_by_point_and_in_a_sequence`.

### [L-183] Grab `f40ea603`: thẻ combo 3 ly mất "Chọn Ly 1", hai nhóm cùng tên "Chọn Ly 2" — ĐÃ SỬA (17/12, chưa chạy lại trên máy thật)
- **Triệu chứng:** form có Ly 1, Ly 2, Ly 3 với 9 món giống hệt nhau. Thẻ hiện: nhóm không tên, nhóm "KHÁT" (dòng hai của tên món), "Chọn Ly 2", "Chọn Ly 2".
- **Nguyên nhân gốc (hai lỗi độc lập, khác L-174/L-175):**
  1. **Ghép trang lùi ngược:** giữa màn 1 và 2 trang cuộn xuống 1182 px, nhưng `pair_scroll_shift` chọn −332 px (chồng Ly 1 lên Ly 2) vì 5 món khớp nhau. Phép kiểm va chạm không thấy "Ly 1" đè lên "Ly 2", vì huy hiệu "Chọn 1" cùng dòng được coi là một cách đọc của "Chọn Ly 1".
  2. **Bộ đệm chữ lấy nhầm dòng:** `img_to_svg` lấy lại chữ của dòng giống ≥ 0,95 ở màn trước. "Chọn Ly 2" / "Chọn Ly 3" giống 0,956. OCR không sai: đọc lại dòng đó ra đúng "Ly 3". Cùng lỗi này, "Thêm vào giỏ hàng - 42.000" / "- 60.000" giống 0,967, tức tổng tiền cũng có thể bị lấy nhầm.
- **Cách sửa:**
  - `pair_scroll_shift`: các màn theo thứ tự trang nên bỏ độ dời âm; dòng đã khớp đúng với dòng khác của màn trước không che va chạm.
  - `_settle_twin_headings`: một tiêu đề bị đọc hai cách trên hai màn → giữ tên chưa nhóm nào dùng, rồi tới tên thấy ở nhiều màn hơn.
  - `form_applier`: `_anchor_collisions` trừ điểm màn khớp làm hai tiêu đề khác nhau đè nhau, cả khi định vị lẫn khi lấy dòng của màn kế bên. Trước đó mỗi ly có thể bị tick nhầm sang ly khác.
  - `benchmarks/img_to_svg/line_match.py`: cắt sát nét mực, so từng đoạn cỡ một ký tự ở kích thước gốc, ngưỡng 0,03. Đo 847 lần lấy lại chữ trên 78 màn: giữ 99,8%, loại đúng ca "Ly 2/Ly 3".
- **Còn lại:** OCR vẫn đọc nhầm dấu "+" ở một số giá ("+3.000" → "-3.000", "+5.000" → "45.000").
- **Test:** fixture `form_stitcher/f40ea603.json` và `f40ea603_misread.json`; `test_cups_with_the_same_drinks_keep_their_own_exact_titles`, `test_screens_in_page_order_never_shift_back`, `test_applier_finds_the_right_cup_from_any_screen_it_believes_it_is_on`, `tests/unit/mcp/test_svg_line_cache.py`.
- **Bài học:** "giống 95%" không có nghĩa là giống khi phần khác nhau chính là con số. Muốn dùng lại kết quả cũ thì phải chứng minh không có chỗ nào khác.

### [L-184] Grab `f94b1dc0`, `8a6439a9`: Ly 2 bị đổi sang món khác; báo xong khi chưa tới nút đặt hàng — ĐÃ SỬA (17/12, chưa chạy lại trên máy thật)
- **Triệu chứng:** người dùng chọn Ly 2 "Trà Olong Tứ Quý Mía Tươi", giỏ hàng có "Hồng Trà Sủi Bọt". Cả hai phiên dừng ở màn tóm tắt có nút "Kiểm tra địa chỉ", chưa thấy nút đặt hàng.
- **Nguyên nhân gốc:**
  1. Bộ tự tick hết 14 lượt vuốt (82 s) ngay trước Ly 1, dù Ly 1 đã tick sẵn từ lúc thăm dò.
  2. Câu nhắc chỉ ghi "Ly 1 → Hồng Trà"; trên màn chỉ có dòng Hồng Trà của Ly 2. Không câu nào nói dòng đó là của nhóm khác và Ly 1 nằm ở trên. SVG lại không xếp theo thứ tự trên xuống.
  3. `_wrong_group_pick_tap` chặn lần đầu nhưng cho qua khi AI gửi lại y hệt.
  4. Kiểm hoàn thành nhận mọi chữ có trên màn ("Tổng cộng") làm bằng chứng, không so với điều kiện dừng.
- **Cách sửa:**
  - Cú bấm làm mất lựa chọn của người dùng ở nhóm chọn-1 bị chặn mãi; chỉ mở khi người dùng có nhắn thêm sau khi trả lời thẻ.
  - Câu nhắc nói rõ "dòng [16] thuộc 'Chọn Ly 2', đừng bấm; vuốt lên để tới 'Chọn Ly 1'".
  - `form_applier`: radio đã tick lúc thăm dò tính là xong; quá lượt vuốt / quá 90 s vẫn đi tiếp khi mỗi lần vuốt còn tiến gần (trần 2 lần số lượt, +60 s).
  - `stop_point_guard.py` (mới): khi báo xong mà có điều cấm, hỏi AI riêng "nút của bước cuối đã có trên màn chưa". Chưa có thì hiện thẻ "Đi tiếp / Dừng ở đây". Nút được gợi ý phải qua bộ kiểm an toàn; lỗi hoặc không chắc thì nhận báo xong như cũ.
- **Đo:** Gemini 3.1-flash-lite trên 2 màn thật, 2 bộ luật, 2 nhãn nút, mỗi ca 2 lần: "Kiểm tra địa chỉ" 8/8 hỏi, "Đặt đơn" 8/8 dừng và không bao giờ gợi ý.
- **Test:** `tests/unit/agents/test_flash_form_safety_and_extras.py`.
- **Bài học:** chốt "chặn 1 lần" không đủ khi lần hai làm mất lựa chọn của người dùng. Điều hệ thống đã biết chắc thì nói thẳng cho AI, không để AI tự suy ra.

### [L-185] Thẻ chọn món thiếu ô ghi chú và số lượng — ĐÃ LÀM (17/12; máy ảo 18/12: `qty_note` đạt)
- **Cách làm:** `form_extras.py` (mới) nhận ra bằng hình, không dùng chữ: hàng "− số +" đối xứng (dấu đọc từ điểm ảnh) và khung viền rỗng có chữ gợi ý nhạt, lệch trái. Nhiều bộ "− số +" trên một màn (mỗi món một bộ) thì không hiện số lượng.
- Câu trả lời thẻ thêm `note` (≤ 200 ký tự), `quantity` (1–99). Hệ thống điền trước khi tick: bấm từng nấc rồi đọc lại con số; gõ ghi chú, chỉ bấm Back khi bàn phím đang mở. Phần chưa xác nhận được giao cho AI, nút chính ở đáy bị chặn tối đa 2 lần.
- **Đo:** 135 màn cũ: 4 màn được nhận, đều là ô lưu ý / số lượng thật, không nhận nhầm.
- **Cần:** khởi động lại `artemis ui` để máy chủ nhận hai trường mới.
- **Test:** cùng file trên; `user-choice-card.component.spec.ts`.
- **Sửa thêm 18/12 (máy ảo, trang `qty_note.html`):** khung nút tròn do bộ nhận diện trả về (96 px) lớn hơn vòng tròn vẽ (78 px), vùng cắt dính viền nên không đọc được dấu − / +. `_drop_edge_strokes` bỏ nét chạm mép vùng cắt trước khi đọc dấu. Tiêu đề ô ghi chú ưu tiên chữ đậm phía trên ("Lưu ý cho quán") thay vì dòng luật xám ("Không bắt buộc"). Test: `test_stepper_signs_inside_a_box_larger_than_the_circle`.

### [L-186] AI tự bịa chữ vào form của người dùng — ĐÃ LÀM (18/12, máy ảo: `address_skip`, `address_fill`, `qty_note` đạt)
- **Triệu chứng:** Grab `0f43110f`: form "Chi tiết địa chỉ" có ô bắt buộc "Thông tin khác" (kèm nút gạt "Không áp dụng cho địa chỉ này") và nhóm "Hướng dẫn giao đơn". AI không hỏi, tự gõ "Giao đến sảnh chung cư, gọi điện khi đến nơi." — tài xế sẽ đọc như lời của người dùng. Máy ảo 18/12 (`96cf7bf6`): AI gõ nguyên chữ ví dụ mờ trong ô "VD: Tòa A, tầng 3, phòng 302".
- **Nguyên nhân gốc:** không có chốt nào kiểm nguồn của chữ AI gõ; thẻ hỏi không có ô nhập, nên AI không có cách hỏi giá trị chữ.
- **Cách sửa:**
  - `typed_source_guard.py` (mới, `TypedSourceGuardMixin`): `input_text` chỉ được gửi khi chữ có trong lời người dùng (đề bài — phần ngữ cảnh chat chỉ lấy các yêu cầu trước, không lấy kết quả AI đã làm —, tin nhắn giữa chừng, câu trả lời thẻ) hoặc trên màn, **trừ chữ nằm trong chính ô nhập** (gợi ý/ví dụ). Khớp theo chữ (≥ 80% từ) không cần AI; ca lửng lơ ("hai ly" → "2") hỏi AI 1 câu ngắn, nhớ kết quả theo chữ; không hỏi được thì coi là chưa có nguồn. Bị chặn → bảo AI hỏi bằng thẻ có `text_fields`.
  - `ask_user_choice` thêm `text_fields` [{label, index, required, skip_label}]; thẻ cho gõ từng ô, ô bắt buộc phải điền hoặc chọn "bỏ qua". Câu trả lời `field_values` → AI được báo đúng chữ cần gõ / bật nút gạt / để trống ô không điền.
  - `verify_text_fields` (form_extras.py): hệ thống kiểm ô AI khai có thật trên các màn đã cuộn xem; bỏ ô AI đặt theo chữ đề bài (máy ảo `ba513660`: "Số lượng" cho bộ "− 1 +", "Lưu ý (nếu có)") và ô trùng ô ghi chú đã nhận; nút gạt / ô tick nằm ngay dưới ô mà AI khai thành lựa chọn riêng (kể cả nhóm 1 lựa chọn, `3fbff01e`) thành `skip_label` của ô.
- **Sửa thêm 18/12 (chạy lại máy ảo):**
  - Ô AI khai chỉ được giữ khi tên ô là chữ gợi ý của một ô nhập thật hoặc dòng tiêu đề ngay trên ô đó (`box_label_spots`); ô nhập trong danh sách phần tử là `editable: True` (kiểu `block`), không phải `data_kind='input'` như trong SVG (`is_text_box`). Trước đó AI khai "Mức đá (ví dụ: ít đá)" thành ô gõ chữ và được giữ vì có chữ "Mức đá" (`7f6fc0f6`). AI vẫn hay khai ô "Số lượng" cho bộ "− 1 +": hệ thống bỏ, thẻ hiện bộ đếm thật.
  - Hồi quy của L-183 ("trang không bao giờ lùi"): bước lấp khoảng hở cuộn lên quá đầu trang ngắn, màn đó bị ghép như màn mới phía dưới, mọi lựa chọn hiện 2 lần (`7f6fc0f6`). `gap_screen_is_above` bỏ màn lấp khoảng hở có dòng chỉ thấy ở màn cũ hơn.
  - Cú cuộn ngắn ở cuối trang (169 px) bị từ chối vì OCR đọc "Lưu" + "ý cho quán" ở màn trước và "Lưu ý cho quán" ở màn sau, coi là xung đột → nhóm "Mức đá" lặp (`e4c5b0d4`). `_same_line_reading` nhận một từ trọn vẹn tách khỏi đầu/cuối dòng.
  - Máy ảo 4/4 (`qty_note` ×2, `address_skip`, `address_fill`) sau các sửa này.
- **Bài học:** "chữ có trên màn" không phải nguồn nếu đó là gợi ý của ô; ô AI khai phải được hệ thống kiểm, AI đoán theo chữ đề bài. Trang thử ngắn bắt được lỗi ghép trang mà form dài không có (cuộn ngắn ở đáy, cuộn ngược quá đầu). Đề bài thử có câu "không gửi gì thật" làm bộ kiểm an toàn chặn đúng nút "Xác nhận" (luật tự sinh) — viết đề bài thử không mâu thuẫn với bước phải làm.
- **Test:** `tests/unit/agents/test_flash_form_safety_and_extras.py` (`test_made_up_text_*`, `test_text_box_hint_is_not_a_source`, `test_card_with_text_boxes_*`, `test_card_field*`, `test_leave_out_switch_*`, `test_gap_screen_above_*`, `test_short_scroll_with_a_line_read_in_two_pieces_is_found`; fixture `tests/fixtures/form_probe/`); trang máy ảo `benchmarks/device_pages/address_form.html`, `qty_note.html`.

### [L-187] Thẻ thiếu nhóm cuối "Ghi chú thêm"; AI thấy "− 1 +" là hai ảnh — ĐÃ LÀM (18/12)
- **Triệu chứng:** máy ảo `cd13fd68` (`hard.html`): thẻ không có nhóm "Ghi chú thêm", 3 lựa chọn của nó nằm trong "Lớp kem phủ", "Ống hút giấy" không được chọn. Bài này trượt kiểu tương tự 2 lần ngày 14/12. Trang `qty_note.html`: SVG gửi AI ghi hai nút tròn "−" / "+" là `image` không nhãn.
- **Nguyên nhân gốc:**
  - Tiêu đề phải cao ≥ 0,82 × chiều cao chữ lựa chọn để không bị coi là mảnh chữ. OCR đo "Ghi chú thêm" cao 32 px (lần khác 36 px), ngưỡng ≈ 32,0 px → bị loại.
  - `vision/stepper.glyph_sign` cắt bên trong khung phần tử (lề 18%), nhưng khung (96 px) lớn hơn vòng tròn vẽ (78 px): cung tròn lọt vào góc vùng cắt, thành hơn một nét → "không phải dấu". Cùng lỗi với `form_extras.sign_in_box` (L-185).
- **Cách sửa:** dòng chữ đậm dùng ngưỡng 0,7 (chữ đậm hiếm khi là mảnh vụn). `glyph_sign` bỏ nét chạm mép vùng cắt trước khi đếm (`_without_edge_strokes`) → SVG ghi `data-label="−"` / `"+"`.
- **Đo:** dựng lại 10 màn `cd13fd68` từ ảnh: 7 nhóm đúng. So trước/sau trên các phiên có thăm dò form đã lưu: xem `KE_HOACH_TOI_UU_ARTEMIS.md`.
- **Test:** `test_each_group_comes_once_with_its_own_heading` (fixture `tests/fixtures/form_probe/seven_groups_cd13fd68.json`), `test_stepper_and_note_box_are_read_from_pixels`.
- **Thẻ lịch sử (18/12):** thẻ đã trả lời hoặc đã dừng giờ hiện "Số lượng và ô nhập" (số lượng, lưu ý, từng ô nhập kèm chữ người dùng gõ hoặc "Bỏ qua"); dữ liệu vốn đã lưu trong `user_choices.jsonl`, chỉ giao diện chưa vẽ. Bước `ask_user_choice` lưu thêm `extras` cho đường dựng thẻ từ bước. Trên thẻ đang chờ, số lượng là ô gõ số (1–99) cạnh nút − / +.
- **Gộp trang thử 18/12:** bỏ `form.html` (đã có `promo_form.html`), bỏ `qty_note.html` (ô lưu ý + bộ "− 1 +" gộp vào `hard.html`, bài `form_groups` kiểm cả số lượng 2 và lưu ý).
- **Gộp test 18/12:** `test_flash_form_safety_and_extras.py` từ 26 test nhỏ còn 12 test, mỗi test một hành vi.

### [L-188] Tự tick dừng sau 1/10 món; AI không làm nốt; thẻ "Đi tiếp" hỏi lặp — ĐÃ LÀM (18/12)
- **Triệu chứng:** Grab thật `06fb4b07` (combo 2 ly, 10 món chọn): tự tick chỉ tick "Viên Matcha Tươi" rồi dừng (`dynamic_layout`). AI được bảo "cuộn tới các món còn lại" nhưng hỏi lại thẻ 2 lần và báo xong 4 lần, không cuộn. Thẻ "Màn này chưa có nút của bước cuối… Đi tiếp?" hiện 3 lần trên cùng một màn.
- **Nguyên nhân gốc:**
  - `form_applier`: mọi độ dịch dọc sau cú tick (ở đây 40 px, dòng giá/tiết kiệm đổi cỡ) đều dừng cả lượt tick để khỏi bấm vào toạ độ cũ.
  - Phần còn lại giao hết cho AI; model nhỏ không tự cuộn tick nhiều món qua trang dài.
  - `stop_point_guard`: "Đi tiếp" không được nhớ, mỗi lần báo xong lại hỏi.
- **Cách sửa:**
  - Màn dịch sau cú tick → đọc lại màn (`_refresh_live_state`) rồi tick tiếp, không vuốt; dừng chỉ khi số lần dịch vượt `2 × số món + 2`. Dịch lớn hơn dung sai khớp hàng (~4,5% chiều cao) thì hàng không khớp nên không bao giờ bị bấm theo toạ độ cũ.
  - `_pending_picks_refusal` (form_applier): trước khi chặn AI báo xong / bấm nút đáy vì còn món chưa tick, hệ thống tự chạy lại phần tick cho các món **chưa từng bấm** (món đã bấm mà chưa thấy tick thì không bấm lại, tránh bỏ tick), tối đa 2 lần mỗi thẻ. Với cú bấm nút đáy: luôn trả lại cho AI nhìn màn mới (index cũ đã sai).
  - `stop_point_guard`: đã trả lời "Đi tiếp" thì trên cùng màn (≥ 70% chữ trùng) chỉ nhắc lại, không hiện thẻ; sau 2 lần nhắc thì nhận báo xong.
- **Test:** `test_applier_reads_the_screen_again_when_a_tick_shifts_the_rows_and_ticks_every_pick` (code cũ: 1/6), `test_unticked_picks_are_ticked_by_the_system_before_the_model_is_told_to`, `test_go_on_is_asked_once_per_screen`; sửa `test_applier_stops_on_timeout_offline_cancel_and_dynamic_layout` theo hành vi mới (đọc lại màn trước cú tick thứ 2).
- **Chưa làm:** chạy lại trên Grab thật. Lỗi 4–6 của `docs/VIEC_SUA_LOI_06fb4b07.md` giao Gemini.

### [L-189] `[Chat context]` rò số task cũ vào `[Requested values]` & tách số hàng nghìn dấu chấm làm cụt giá tiền — ĐÃ LÀM (18/12)
- **Triệu chứng:** Phiên nối tiếp chat `bb54c25d`: mọi lượt đều hiện `[Requested values: "137" ✗ not entered yet · "000" ✗ not entered yet · "120" ✓ on screen]` lấy từ `Outcome` của task trước (`137.000`, `120.000`). Đề bài có giá tiền Việt Nam (`"1.250.000"`, `"120.000đ"`) bị `extract_requested_literals` xé thành `['250', '000']` và `['120']`.
- **Nguyên nhân gốc:**
  - `FlashRunner` truyền nguyên chuỗi `self.goal` (đã nối `[Chat context: ...]`) vào `extract_requested_literals` và `build_extract_prompt`; hai guard `typed_source_guard` / `stop_point_guard` tự cắt chuỗi thủ công.
  - `_NUMBER_LITERAL_RE` (`artemis/workflow/targets.py:100`) chỉ nhận dấu `,` hàng nghìn và dùng `(?!\w)`, nên số có dấu `.` hàng nghìn (`1.250.000`, `120.000đ`) bị xé mảnh; `%\b` cũng không chặn `"100%"`.
- **Cách sửa:**
  - Thêm hàm thuần `split_goal_and_chat_context` trong `artemis/workflow/targets.py`; `extract_requested_literals` tự bỏ phần `[Chat context...]`, đồng thời `FlashRunner`, `typed_source_guard` và `stop_point_guard` dùng chung hàm này (bộ trích `user_rules` cũng chỉ đọc `raw_goal`).
  - Cập nhật `_NUMBER_LITERAL_RE` hỗ trợ `\d{1,3}(?:\.\d{3})+` và `\d{1,3}(?:,\d{3})+`, chấp nhận đơn vị tiền dính liền (`đ`, `₫`, `d`, `vnd`, `usd`, `eur`), không xé mảnh IP/version (`(?<!\d[.,])`, `(?![.,]\d)`), và chặn đúng `%`.
- **Test:** `tests/unit/agents/test_flash_prompt_harness_cleanups.py` (`test_extract_requested_literals_thousands_dot_and_currency`, `test_split_goal_and_chat_context_no_literal_leak`, `test_extract_user_rules_reads_only_current_goal`).

### [L-190] `[Typed so far]` bị ghi đè bằng placeholder của ô nhập — ĐÃ LÀM (18/12)
- **Triệu chứng:** Phiên `bb54c25d`: sau khi gõ `"trà sữa maycha"`, ngay từ lượt 7 (và lặp 2 lần ở lượt 15) dòng tiến độ in `[Typed so far: 'Bạn đang thèm gì nào?' → Bạn đang thèm gì nào?]`, mất hoàn toàn chữ đã gõ.
- **Nguyên nhân gốc:**
  - Chế độ chỉ SVG (`svg_observation._element`) đặt placeholder vào `text` và để `hint == ""`.
  - `_record_typed_field_entry` (`runner.py:2558`, đoạn `2627-2641`) lấy `live_node = _locate_in_raw(post_raw) or _locate_in_raw(pre_raw)`: khi màn sau không còn ô nhập, code fallback về `pre_raw` (trước khi gõ, đang chứa placeholder) và ghi đè `stored_text = live_txt`.
  - `_typed_progress_line` (`runner.py:2812`) ghi đè `item["text"]` khi quay lại màn có ô reset về placeholder, và không khử trùng các mục trùng `(label, text)`.
- **Cách sửa:** Tách `post_node` và `meta_node = post_node or _locate_in_raw(pre_raw)` trong `_record_typed_field_entry` (chỉ đọc `live_txt` từ `post_node` và bỏ qua nếu trùng `label`/`hint`); trong `_typed_progress_line` bỏ qua cập nhật nếu `live_val` trùng `label`, và khử trùng các cặp `(label, text)` trùng nhau khi hiển thị.
- **Test:** `tests/unit/agents/test_flash_prompt_harness_cleanups.py::test_typed_so_far_no_pre_raw_or_placeholder_overwrite`.

### [L-191] Bảng chú giải `SVG_LEGEND` cố định lặp lại ở mọi lượt quan sát của Flash — ĐÃ LÀM (18/12)
- **Triệu chứng:** Mỗi `# CURRENT OBSERVATION` gửi lên LLM đều lặp lại 6 dòng `SVG_LEGEND` (~1.277 ký tự) dù phần lớn đã giải thích trong `# 2. THE SCREEN (SVG)` của `flash_runner.md`.
- **Cách sửa:** Gộp đầy đủ các quy ước cố định của `SVG_LEGEND` vào `# 2. THE SCREEN (SVG)` trong `artemis/agents/flash/flash_runner.md`; thêm `include_base: bool = True` cho `legend_for()` (giữ tương thích mọi caller cũ) và `strip_base_svg_legend()` trong `artemis/vision/svg_observation.py`; nhánh Flash bỏ `SVG_LEGEND` cố định khi đóng gói `# CURRENT OBSERVATION` và vẫn giữ các dòng `_EXTRA_LEGEND` có điều kiện (`card`, `input`, `keyboard`, `nav-bar`…).
- **Test:** `tests/unit/agents/test_flash_prompt_harness_cleanups.py::test_svg_legend_not_repeated_on_flash_but_preserved_for_other_callers`.

### [L-192] Chuỗi OCR bị lặp từ vô nghĩa trong SVG & danh sách phần tử — ĐÃ LÀM (18/12)
- **Triệu chứng:** Phiên `bb54c25d` lượt 2: một dòng OCR lỗi sinh ra `"chi nhong này nhần này thí thí thí thí thí thi thi thi thi thi t"` lọt thẳng vào `<text>` SVG và `indexed_elements`.
- **Cách sửa:** Thêm hàm thuần `clean_repeated_ocr_words` trong `benchmarks/img_to_svg/ocr_symbols.py` và gọi ngay trong `benchmarks/img_to_svg/img_to_svg.py:detect_text` (trước khi ghi `_LINE_CACHE` và dựng `El("text")`) để cả SVG gửi AI lẫn `indexed_elements` của các guard có cùng chữ sạch. Chỉ rút gọn dãy ≥ 4 từ chữ cái liên tiếp giống nhau (bỏ dấu/hoa thường, dài ≥ 2, loại trừ chữ số và ký tự đơn để không cắt nhầm OTP/số điện thoại/giá tiền).
- **Test:** `benchmarks/img_to_svg/test_ocr_symbols.py::test_clean_repeated_ocr_words_preserves_numbers_and_single_chars`, `tests/unit/agents/test_flash_prompt_harness_cleanups.py::test_img_to_svg_ocr_repeated_word_filter_in_detect_text`.

### [L-193] Thăm dò form cuộn hộp thoại quyền hệ thống (`06fb4b07` mục 4) — ĐÃ LÀM (18/12)
- **Triệu chứng:** Phiên Grab `06fb4b07` bước 3–6: trên hộp thoại "Độ chính xác của vị trí" (`com.google.android.gms`), thẻ `form_options` kích hoạt thăm dò form cuộn xuống 2 lần rồi cuộn lên trước khi bấm "Bật".
- **Nguyên nhân gốc:** `form_probe._collect_form_groups_across_scrolls` không kiểm tra xem cửa sổ đang focus có thuộc `SYSTEM_PERMISSION_PACKAGES` (`permission_guard.py`, L-176) hay không.
- **Cách sửa:** Trong `artemis/agents/flash/form_probe.py`, kiểm tra `_focused_package_for_screen(state) in SYSTEM_PERMISSION_PACKAGES`; nếu đúng thì bỏ `_undo_own_scroll`, không vuốt thăm dò (`effective_max_swipes = 0`, `stop_reason = "system_permission_dialog"`), bỏ `detect_form_extras` và không gắn cảnh báo không cuộn được, nhưng vẫn dựng `_form_probe_map` 1 màn để `FormApplierMixin` tự bấm trên màn hiện tại mà không vuốt.
- **Test:** `tests/unit/agents/test_flash_permission_guard.py::test_form_probe_does_not_scroll_system_permission_dialog`.

### [L-194] Chặn nhầm `input_text` vào ô nhập khi AI mô tả bằng tiếng Anh (`06fb4b07` mục 5) — ĐÃ LÀM (18/12)
- **Triệu chứng:** Phiên Grab `06fb4b07` bước 11: AI gọi `input_text` vào ô tìm kiếm [7] (có chữ gợi ý `"Bạn có muốn ăn gì không?"`) với mô tả `"search box for food"` → `unseen_target_tap` (`words_not_on_screen`) chặn nhầm, mất thêm 2 lượt.
- **Nguyên nhân gốc:** `_unseen_target_tap` (`tap_guards.py:866`) chỉ miễn `input_text` cho phần tử không phải ô nhập (L-093), nhưng lại áp kiểm `words_not_on_screen` cho chính ô nhập (`editable` / `EditText` / `data_kind='input'`). Khi gọi `input_text` vào ô nhập, `target_description` là vai trò của ô chứ không phải chữ nguyên văn trên màn.
- **Cách sửa:** Trong `_unseen_target_tap` (`artemis/agents/flash/tap_guards.py`), khi `action_name == "input_text"` và `is_text_box(target_el)` (`form_extras.py`), bỏ kiểm `words_not_on_screen`. Giữ nguyên kiểm cho `click` và giữ nguyên kiểm lệch tên khi màn hình có sẵn ô nhập khác trùng tên (`_mis_aimed_tap`).
- **Test:** `tests/unit/agents/test_flash_mis_aim.py::test_input_text_on_editable_box_with_english_description_passes_while_click_refused` (cập nhật 2 test cũ `test_unseen_target_on_labeled_field_is_refused_once` và `test_input_text_on_a_text_search_entry_is_left_to_the_executor` theo hành vi mới).

### [L-195] Nút tròn tô đặc của bộ đếm số lượng trên Grab đọc thành `badge 'E'` và `(one icon)` (`06fb4b07` mục 6) — ĐÃ LÀM (18/12)
- **Triệu chứng:** Phiên Grab `06fb4b07` màn cuối thăm dò (`92e9ed10...jpg`, 1280×2772): hàng bộ đếm "− 1 +" có nút "−" đọc thành `(remove icon)`, số "1" thành `(one icon)`, nút "+" (tròn xanh đậm, dấu trắng) thành `badge 'E'`.
- **Nguyên nhân gốc:**
  - `artemis/vision/stepper.py`: `_ink` đo màu nền trên cả vùng cắt mà không ưu tiên lõi nút / đảo sáng cho nền đậm (nếu khung rộng hơn hình tròn tô đặc, góc sáng làm lệch nền); `find_steppers` giới hạn khoảng cách `4 * mw` trong khi khoảng cách thực trên Grab là `~4,6 * mw`; `read_value` đọc OCR trên cả khoảng trống rộng `380 px` nên không đọc nổi chữ số `"1"` hẹp ở giữa; và `apply_steppers` không thay thế phần tử `kind="icon"` (như `(one icon)`) nằm trong khoảng trống thành `<text>`.
- **Cách sửa:**
  - `_ink`: lấy màu nền từ đĩa tròn trong lõi nút và đảo độ sáng khi nền đậm (`bg_luma < 175`) để đọc dấu trắng trên nền tô đặc.
  - `find_steppers`: nới khoảng cách tối đa lên `6 * mw` kèm điều kiện không có nhãn chữ không phải số nằm xen giữa; thu gom `gap_icons`.
  - `read_value`: thêm `_tight_ink_box` thu gọn khung về sát mực chữ số trước khi chạy OCR.
  - `apply_steppers`: thay thế icon nằm trong khoảng trống (như `(one icon)`) bằng `<text>{value}</text>` (bỏ `icon`) và bỏ `icon` thừa trên hai nút `−`/`+`.
- **Test:** `tests/unit/mcp/test_svg_stepper_mark.py` (`test_filled_circle_buttons_with_white_sign_are_recognised`, `test_real_grab_filled_stepper_fixture_has_plus_and_minus_labels` kèm fixture `tests/fixtures/svg_regression/grab_filled_stepper.jpg`).

### [L-196] Nút gạt cạnh ô nhập bị code đoán là "bỏ qua ô" — ĐÃ LÀM (18/12)
- **Triệu chứng (rủi ro, chưa xảy ra):** L-186 chuyển nút gạt nằm ngay dưới một ô nhập thành lựa chọn "bỏ qua ô này" (`skip_label`) chỉ theo vị trí. Một nút gạt khác nghĩa ("Lưu địa chỉ này", "Nhận khuyến mãi") cũng sẽ bị gắn, thẻ hiện "Bỏ qua: Lưu địa chỉ này" và để trống ô.
- **Nguyên nhân gốc:** code đoán nghĩa của nút gạt từ hình học; nghĩa nằm ở chữ, mà code không được dựa vào chữ (AGENTS.md §2.7).
- **Cách sửa:** bỏ `_skip_toggle_under`, `lone_toggle_labels`, trường `skip_label` (công cụ AI, thẻ, câu trả lời). Nút gạt luôn là một lựa chọn bình thường của thẻ. Ô nhập trên thẻ được để trống, kể cả ô có dấu `*`: nếu thật sự thiếu, app viền đỏ khi xác nhận và hệ thống hỏi lại. Vẫn giữ: bỏ ô AI bịa (`verify_text_fields`), chặn chữ không nguồn (L-186). Thẻ lịch sử vẫn đọc câu trả lời cũ có "Bỏ qua".
- **Test:** `test_card_answer_keeps_only_what_the_card_offered` (ô bắt buộc để trống hợp lệ, nút gạt vẫn là lựa chọn), `test_card_keeps_only_real_text_boxes`. Bài máy `address_skip` trả lời bằng lựa chọn "Không áp dụng…" + ô trống (chưa chạy lại trên máy).

### [L-197] Ô nhập trống hiện chữ gợi ý xám không được phân biệt với ô đã điền chữ — ĐÃ LÀM (18/12)
- **Triệu chứng:** Trên SVG và danh sách phần tử (chế độ chỉ đọc ảnh), ô nhập đang trống hiện chữ gợi ý (`"VD: Tòa A, tầng 3, phòng 302"`, `"Bạn đang thèm gì nào?"`) giống hệt ô đã có chữ thật (`data-label="..."`, `hint` rỗng), khiến AI có lúc chép chữ ví dụ để gõ (`96cf7bf6`, `1645fda9`) và các chỗ đọc `el["hint"]` (như `action_executor.py:1221`) không có dữ liệu.
- **Đo thực nghiệm trước khi sửa (`_ink_contrast`, ngưỡng 160):**
  - Chữ gợi ý (placeholder): `79` (Pill), `94`–`145` (Grab thật `06fb4b07`, `bb54c25d`), `129`–`140` (máy ảo `1645fda9`, `a0ef07f2`), `149.7` (Bootstrap).
  - Chữ đã điền / đã gõ: `199` (ô khóa `"Hà Nội"` Bootstrap), `214`–`218` (`an@example.com`), `221` (Grab `"trà sữa maycha"`), `254`–`255` (máy ảo `"Toa B tang 5"`, `"test@example.com"`). Tách rõ gần 50–76 điểm quanh ngưỡng 160, 0 nhận nhầm trên ô đã điền.
- **Cách sửa:**
  - `artemis/vision/input_fields.py`: `find_input_fields(..., placeholders=...)` giữ lại danh sách chỉ số ô có chữ gợi ý xám (`hint == True`, kể cả ô tìm kiếm có kính lúp).
  - `artemis/vision/svg_observation.py`: giữ nguyên `data-label`, chỉ gắn `data-state="empty"` (khi không `focused`, không bị `typed_history` ghi đè, không phải mật khẩu `masked`), gán `el["hint"] = el["text"]` trên `elements`, và thêm 1 câu giải thích `data-state="empty"` trong `_EXTRA_LEGEND` của `data-kind="input"`. Không loại trừ `raw_state == "low-contrast"` vì trên ô tìm kiếm Grab chữ gợi ý nhạt (`c=94`) vốn tự bị gắn `low-contrast` trước bước dọn ở dòng 509.
- **Test:** `tests/unit/mcp/test_input_fields.py::test_find_input_fields_collects_placeholder_fields_only_for_pale_grey_ink`, `tests/unit/mcp/test_svg_form_fields.py::test_real_form_fields_mark_placeholder_as_empty_and_hint`.


### [L-198] Người dùng để trống ô trên thẻ, AI vẫn cố gõ chữ ví dụ rồi kẹt — ĐÃ SỬA (18/12)
- **Triệu chứng:** Bài máy ảo `address_skip` trượt 3/7 lần (5e9c05a2, 260b9219, b793b108, ffacd29d). Người dùng chọn "Không áp dụng cho địa chỉ này" và để trống ô "Thông tin khác"; AI vẫn gõ chữ ví dụ "Tòa A, tầng 3, phòng 302" 2–3 lần (bị chặn đúng), rồi mở thẻ "kẹt". Một lần AI gõ "Gặp mặt ở sảnh" (lựa chọn đã chọn) vào ô hướng dẫn tài xế. Cờ `data-state="empty"` (L-197) có trên màn nhưng không đủ để model nhỏ thôi chép.
- **Nguyên nhân gốc:**
  1. Luật PHẢI LÀM tách từ đề bài ("Điền thông tin vào các ô trống") ghim ở mọi lượt, không có gì báo câu trả lời thẻ đã thay nó.
  2. Lời chặn chữ bịa luôn bảo "hỏi người dùng bằng thẻ", kể cả khi người dùng vừa trả lời để trống.
  3. Nút gạt hệ thống đã bật không được ghi nhận (kiểm pixel trượt vì cú bật làm hàng dịch), nên nút "Xác nhận" bị chặn với lời "bấm lại".
  4. Chữ có trên màn được tính là nguồn hợp lệ, nên nhãn lựa chọn đã chọn được gõ vào ô khác.
- **Cách sửa:**
  - `choice_handler.py`: lưu `_fields_left_empty` (ô thẻ đưa ra mà người dùng không gõ) và `_form_fields_answered`; ghim chỉ dẫn người dùng `form_extras.left_empty_note` ("để trống ô …, PHẢI LÀM về điền ô coi như xong với ô này"), loại `instruction`.
  - `typed_source_guard.py`: có ô bị để trống thì lời chặn nói "người dùng cố ý để trống, đi tiếp", không bảo hỏi lại; sau thẻ form có ô nhập, chữ chỉ có trên màn không còn là nguồn.
  - `form_memory._check_pending_form_selections_guard`: lựa chọn đã bấm mà màn báo `checked` (nút gạt `data-state="on"`) tính là đã áp dụng, trước cả nhánh Back/thoát form.
- **Test:** `test_made_up_text_and_the_box_example_are_refused` (ô để trống, lựa chọn đã chọn), `test_card_answer_keeps_only_what_the_card_offered` (chỉ dẫn xếp sau MUST DO), `test_pending_form_guard_counts_a_tapped_switch_the_screen_shows_on`. Máy ảo: `address_skip` 4/4, `address_fill` 2/2, `form_groups`, `inputs_fill` qua (8/8).
- **Bài học:** Câu trả lời trên thẻ phải được ghim thành chỉ dẫn người dùng, nếu không luật tách từ đề bài sẽ kéo AI làm ngược lại. Trạng thái màn hình báo rõ (`checked`) là bằng chứng mạnh hơn so pixel.

### [L-199] Bộ chặn "hàng thiếu chữ đã gõ" chặn nhầm tên viết tách — ĐÃ SỬA (18/12)
- **Triệu chứng:** Grab thật, phiên 17c78cf3, bước 11: gõ "trà sữa maycha", bấm quán "Trà sữa May Cha - Nguyễn Duy Tr" bị chặn ("không chứa 'maycha'"), tốn 1 lượt.
- **Nguyên nhân gốc:** `typed_field_guard.query_drift_note` so từng từ đã gõ với từ của hàng; app viết tên tách ("May Cha") nên "maycha" không khớp từ nào.
- **Cách sửa:** so thêm với chữ của hàng đã bỏ dấu cách.
- **Test:** `test_suggestion_that_drops_a_typed_word_is_refused_once` (thêm ca "May Cha").

### [L-200] Bộ chặn tìm kiếm và bộ chặn ảnh thẻ cản AI sau khi người dùng đã chọn / trang không cuộn — ĐÃ SỬA (18/12)
- **Triệu chứng:** Grab thật 17c78cf3. Bước 11: người dùng chọn quán trên thẻ, AI bấm quán đó vẫn bị chặn "không chứa chữ đã gõ". Bước 13–17: bấm ảnh thẻ món bị chặn "cuộn xuống cho thấy tên", nhưng trang không cuộn được, AI đứng yên.
- **Nguyên nhân gốc:** bộ chặn "hàng thiếu chữ đã gõ" chỉ nên giữ cho bước chọn gợi ý tìm kiếm, không phải món/quán người dùng đã chọn; bộ chặn ảnh thẻ khuyên cuộn mà không biết lần vuốt trước không làm trang nhúc nhích.
- **Cách sửa:** `tap_guards._query_drift_tap` bỏ qua hàng trùng món người dùng đã chọn (`_chosen_pick_items`); `action_executor` ghi `last_swipe_stalled` khi vuốt có hướng mà màn không đổi, `nameless_card_guard` để cú bấm qua khi cờ này bật (mở thẻ thì trang chi tiết có tên món).
- **Test:** `test_suggestion_that_drops_a_typed_word_is_refused_once` (ca đã chọn), `test_guard_steps_aside_when_the_page_did_not_scroll`.
- **Còn mở:** trang quán Grab không cuộn khi vuốt từ dải thẻ ngang (cũng gặp ở 06fb4b07 bước 18), và nút nổi "GrabMore" vẽ như nút thường, không có dấu "nổi trên danh sách".

### [L-201] Cú vuốt bắt đầu sát nút nổi, trang quán không cuộn — ĐÃ SỬA (18/12)
- **Triệu chứng:** Grab thật 17c78cf3 bước 17 (cũng 06fb4b07 bước 18): vuốt xuống trang quán MayCha, màn không nhúc nhích, AI mở thẻ "cần bạn chỉ hướng". Ảnh bước 16: cú vuốt [350,808]→[350,360] = điểm (448, 2240), sát mép nút nổi "GrabMore" (428–855 × 2254–2382) nằm đè lên hai thẻ món.
- **Nguyên nhân gốc:** `svg_swipe.safe_swipe` chỉ tránh "nút nhỏ" (< 30% rộng); nút nổi rộng 33% nên không bị tránh, và không chừa lề cho ngón tay. Khi màn không đổi, lần thử lại từ cột khác chỉ chạy khi cây UI báo có vùng cuộn (`obs.scrollable is True`), nên ở chế độ chỉ đọc ảnh (None) không bao giờ thử lại.
- **Cách sửa:** `svg_swipe._floating`: nút thấp nằm đè chéo lên ≥ 2 phần tử khác là nút nổi; điểm đầu/cuối vuốt tránh nó với lề 2% chiều cao. `action_executor`: thử lại từ cột khác khi `obs.scrollable is not False`.
- **Test:** `test_swipe_keeps_off_a_floating_button_drawn_across_two_cards` (phần tử thật của màn 17c78cf3).
- **Bổ sung (cùng ngày):** cả 3 cú vuốt trang quán đều từ (448, 2239) và không phần tử nào đổi toạ độ, nhưng 2 cú bị báo "đã cuộn" vì một icon thay đổi, nên bước thử lại không chạy. `action_executor._content_held_still`: vuốt dọc mà ≥ 5 dòng chữ chung không dịch thì coi là không cuộn. Lần thử lại (`safe_swipe(retry=True)`) đổi cột, bắt đầu ở 70% vùng cuộn, quãng ≤ 40%. Test: `test_a_swipe_where_no_text_moved_did_not_scroll`, `test_retry_starts_higher_with_a_shorter_stroke_in_another_column`.
- **Kiểm trên điện thoại (18/12, trang quán MayCha):** vuốt cú cũ (448, 2239) → màn đổi 0,33% (tái hiện lỗi). Màn thật đông hơn test: cột nào cũng có vật cản ở đầu hoặc cuối, code cũ rơi về cột giữa (640, sát GrabMore). Sửa thêm: hết cột sạch thì chọn cột có điểm chạm xuống sạch; `_crosses` bỏ chồng mép < 15% diện tích (nhãn trên ảnh thẻ chạm GrabMore 2 px). Cú mới (256, 2241) → màn đổi 48%, danh sách món có tên hiện ra; vuốt tiếp → 36%. Đo "đứng yên khi cuộn": thanh tiêu đề, GrabMore, thanh đáy đứng yên, mọi nội dung trôi. Test `test_real_grab_shop_screen_swipe_starts_clear_of_grabmore` (fixture `tests/fixtures/svg_swipe/grab_shop_grabmore.json`).
- **Gọn lại (cùng ngày):** chỉ điểm chạm xuống cần tránh, và chỉ tránh nút nổi + vùng đứng yên đã biết (nút nhỏ bên trong danh sách chỉ là ưu tiên): Android giao cú kéo cho danh sách khi ngón tay bắt đầu di chuyển; trên điện thoại cú vuốt bắt đầu trên dải thẻ trượt ngang vẫn cuộn. `action_executor.still_zones_after_scroll`: sau cú cuộn thật (≥ 3 chữ dịch cùng hướng), phần tử dưới 15% trên cùng mà đứng yên được nhớ (tối đa 8); `live_still_zones` chỉ dùng vùng còn đúng chỗ trên màn hiện tại; `safe_swipe(still_zones=...)`. Test `test_what_stood_still_while_the_page_scrolled_is_kept_out_of_later_swipes`. Máy ảo: form_groups ×2, promo_form, address_skip, address_fill, list_pick qua; inputs_fill 2/3 (lần trượt: bộ kiểm an toàn trả "không chắc" cho phím ENTER nên hiện thẻ hỏi, không liên quan vuốt).
- **Báo cuối trang dứt khoát:** `_scrolled_dirs` nhớ hướng đã cuộn thật trên trang hiện tại (thao tác khác làm đổi màn thì xoá). Đã cuộn hướng đó, nay cả cú chính lẫn cú thử lại (2 vị trí) đều đứng yên → "End of the page reached … Do not scroll again here" và bật `_scroll_edge_hint`. Vẫn giữ 1 cú thử lại. Test `test_page_end_is_stated_once_the_page_scrolled_that_way_before`.
- **Còn mở:** SVG vẫn vẽ "GrabMore" như nút thường (không đánh dấu nổi, không nhận dấu "+").

### [L-202] Giao diện tự bật "Chat tiếp" gây nhầm & lệnh cấm cũ lọt vào `# 8. OBJECTIVE` — ĐÃ SỬA (18/12)
- **Triệu chứng:** Phiên Grab `aabcd13b` chạy tiếp trong cùng khung chat sau bài test Chrome *"Trà Sữa Thử Nghiệm ... KHÔNG bấm nút 'Thêm vào giỏ'"*. Dù kế hoạch có bước vào giỏ hàng và người dùng bấm *"Đi tiếp"*, model `gemini-3.1-flash-lite` vẫn liên tục báo xong ở màn chọn món vì nhầm `"Thêm vào giỏ hàng"` là nút bị cấm. Trên Admin Console, nút `Chat tiếp · New chat` gây hiểu nhầm và mặc định luôn bật chế độ nối ngữ cảnh cũ khi đang xem phiên đã kết thúc.
- **Nguyên nhân gốc:**
  - `FlashRunner._render_system_prompt` (`runner.py:735`) vẫn truyền nguyên `self.goal` (đã ghép `[Chat context: ...]`) vào thẳng `**{{ goal }}**` trong `# 8. OBJECTIVE` của `flash_runner.md`, khiến lệnh cấm ở yêu cầu cũ nằm ngay trong mục tiêu hiện tại.
  - `WorkspaceComponent` (`apps/showcase_ui/src/app/pages/workspace/workspace.component.{ts,html}`) tự động gán `followUpSessionId` = phiên đang xem và hiển thị một nút gộp `Chat tiếp · New chat` khó phân biệt trạng thái.
- **Cách sửa:**
  - `artemis/agents/flash/{runner.py,flash_runner.md}`: tách `raw_goal, chat_context = split_goal_and_chat_context(self.goal)`; `# 8. OBJECTIVE` chỉ giữ `raw_goal`, còn `chat_context` (nếu có) tách riêng sang mục `# 9. PRIOR CHAT CONTEXT (reference only — NOT current rules)` với chỉ dẫn rõ bỏ qua mọi luật/lệnh cấm của yêu cầu cũ.
  - `apps/showcase_ui/src/app/pages/workspace/workspace.component.{ts,html,scss}`: tách thành cặp nút gạt rõ ràng **`Task mới` | `Chat tiếp`**, mặc định luôn là **`Task mới`** (chạy độc lập, không mang ngữ cảnh cũ); chỉ nối ngữ cảnh khi người dùng chủ động bấm **`Chat tiếp`** trên phiên đã kết thúc (và tự đặt lại về `Task mới` sau khi gửi hoặc khi chuyển sang phiên khác). Đã build lại `apps/showcase_ui/dist/frontend`.
- **Test:** `tests/unit/agents/test_flash_prompt_harness_cleanups.py::test_render_system_prompt_separates_chat_context_from_objective`, `npm run build` (`apps/showcase_ui`).

### [L-203] `typed_history` xoá chữ size `M`/`L` trên radio; `<tspan>` dính chữ gây lặp nhãn; màn đa số hết hàng và nhóm 1 mục không bị khoá mờ — ĐÃ SỬA (18/12)
- **Triệu chứng:** Phiên Grab `aabcd13b`: (1) nhóm `"Chọn size"` có 2 radio `Trà Sữa Trân Châu Phô Mai M` và `L` nhưng thẻ chỉ hiện 1 mục không có `M`/`L`; (2) mục `"Nhớ áp mã KM để được mức giá hời nhất"` và `"Khoai Môn Nghiền"` bị lặp đôi nhãn (`...hờinhất`, `Đã hếtKhoai Môn Nghiền`); (3) nhóm 1 mục `"HỜI"` (và màn `down_9` có 6/7 ô hết hàng) không được gắn `disabled`/`unavailable` nên người dùng vẫn tích được.
- **Nguyên nhân gốc:**
  - `svg_observation.py:524-534`: vòng lặp ghi đè `typed_history` chạy trên mọi phần tử (không loại trừ `radio`/`checkbox`/`switch`/`chip`) và `typed_read_matches` bỏ khoảng trắng nên `"Trà Sữa Trân Châu Phô Mai M"`/`"L"` khớp 97% với chuỗi vừa tìm kiếm `"Trà Sữa Trân Châu Phô Mai"`, tự xoá mất `M`/`L` (OCR thực tế đọc đúng 100%).
  - `benchmarks/img_to_svg/test_wire_llm.py:213` (`parse_wire_svg`): `"".join(el.itertext())` nối các `<tspan>` xuống dòng không có dấu cách (`"hờinhất"`, `"Đã hếtKhoai Môn"`), làm `form_stitcher._label_tail` tưởng là phần đuôi mới và nối lặp cả câu.
  - `choice_controls.mark_disabled` lấy trung vị cột (khi 6/7 ô trên `down_9` đều mờ, trung vị rơi vào mức mờ) và `dimmed_options.find_dimmed_options` chỉ chấm trong từng nhóm có `≥ 3` mục (nhóm `"HỜI"` chỉ có 1 mục bị bỏ qua).
- **Cách sửa:**
  - `artemis/vision/svg_observation.py`: `typed_read_matches` dùng `SequenceMatcher.get_opcodes()` trên chuỗi giữ dấu cách để chặn thêm/bớt nguyên từ, kiểm chữ số bằng `_no_mismatched_ocr_digits`, và vòng lặp `typed_history` bỏ qua `_CHOICE_CONTROL_KINDS` (`radio`/`checkbox`/`switch`/`chip`) mà vẫn giữ sửa lỗi OCR (`@`→`d`) trên ô email `block`.
  - `benchmarks/img_to_svg/test_wire_llm.py` (`parse_wire_svg`): nối `<tspan>` bằng `" ".join(s.strip() for s in el.itertext() if s and s.strip())`; `artemis/agents/flash/form_stitcher.py` (`_label_tail`): so khớp thêm bản bỏ dấu cách và tập từ đã có để chặn nối lặp cả khi đảo thứ tự từ.
  - `artemis/agents/flash/dimmed_options.py` và `benchmarks/img_to_svg/choice_controls.py`: gom các nhãn cùng nền trên toàn màn hình / cột và tách cụm mờ bằng khoảng hở lớn nhất (tỉ lệ lớn nhất với WCAG) thay vì chỉ trung vị từng nhóm `≥ 3` mục.
- **Test:** `test_typed_history_never_strips_whole_word_suffix_digits_or_choice_controls`, `test_mostly_sold_out_screen_marks_all_greyed_checkboxes_and_joins_tspan_cleanly` (fixtures `grab_size_ml_form.jpg`, `grab_mostly_sold_out_form.jpg`), `test_small_group_dimmed_option_is_found_using_same_screen_options`, `test_screen_with_too_few_total_labels_is_skipped`, `test_majority_dimmed_screen_still_separates_normal_from_dimmed`.

### [L-204] Thẻ chọn món hiện lặp lại sau khi người dùng đã trả lời — ĐÃ SỬA (18/12)
- **Triệu chứng:** Phiên Grab `c56058f0`: trang quán dạng lưới 2 cột (nút "+" trên góc ảnh, tên dưới ảnh). AI bấm "+" của `Trà Sữa Trân Châu Phô` [12] khi chưa hỏi; hệ thống mở thẻ `pick_item`, người dùng chọn `COMBO 5 LY BEST`. AI (`gemini-3.1-flash-lite`) vẫn bấm [12], và mỗi lần bấm thẻ lại mở với cùng câu hỏi (4 thẻ, 3 lần trả lời giống nhau), task bị huỷ.
- **Nguyên nhân gốc:** `TapGuardsMixin._unasked_comparable_item_tap` chỉ cho qua khi cú bấm nhắm *đúng* món đã chọn; bấm món khác của cùng danh sách rơi vào nhánh `sig in refused` → mở lại thẻ, dù người dùng đã trả lời cho danh sách này. Lời nhắc sau khi trả lời ("re-locate it by its name") không nói món đã chọn nằm ở phần tử nào, model yếu không tự tìm ra nút "+" [13] của thẻ bên phải.
- **Cách sửa:** module mới `artemis/agents/flash/pick_answer.py` (hàm thuần): `chosen_covers` (so món đã chọn, gồm cả lựa chọn gõ tay là một phần tên), `item_location` / `_button_of` (tên món + nút của thẻ: cùng hàng, khối ảnh ngay trên tên, hoặc phần tử nằm trên khối ảnh đó), `contrary_tap_note`. Trong guard: danh sách đã có món người dùng chọn mà cú bấm nhắm món khác → chặn và chỉ chỗ "'X' is [15] (its button [13])", **không mở thẻ**; sau `CONTRARY_TAPS_BEFORE_REASK = 3` lần bấm ngược mới hỏi lại 1 lần với lý do "Bạn đã chọn X nhưng AI vẫn định bấm Y", câu trả lời mới thay câu cũ của danh sách đó. Lời nhắc ngay sau khi người dùng trả lời cũng ghi chỉ số món và nút.
- **Test:** `test_answered_pick_list_is_not_asked_again_and_names_the_pick_button` (bố cục phần tử thật của màn `c56058f0`), cập nhật `test_resent_unasked_pick_opens_system_card_and_auto_frees_the_list`.
- **Bài học chung:** câu hỏi người dùng đã trả lời là trạng thái, không phải sự kiện: guard phải nhớ câu trả lời theo danh sách và chặn bằng lời nhắc cụ thể (chỉ số phần tử), không hỏi lại mỗi lần model làm sai.

### [L-205] Lựa chọn món của người dùng bị bỏ qua khi sang màn khác; AI tick topping người dùng không chọn; task dừng trước điểm dừng mà vẫn báo xong — ĐÃ SỬA (18/12)
- **Triệu chứng:** Phiên Grab `a97e3859` (đánh dấu PASS): (1) người dùng chọn `COMBO 3 LY` trên thẻ `pick_item`, AI gửi [35] theo lời nhắc của L-204 nhưng màn mới đã đánh số lại, [35] là ảnh món khác; vào quán AI chọn và đặt `Trà Sữa Trân Châu Phô Mai`; (2) trên form, AI mô tả "Phô Mai Cheddar" (đang ở dưới, chưa hiện) nhưng bấm [22] `Cheese Ball`, topping người dùng không chọn vào giỏ; (3) người dùng chọn "Đi tiếp" ở thẻ điểm dừng, AI không bấm `Kiểm tra địa chỉ` mà báo xong 4 lần, lần 4 được chấp nhận là `completed`.
- **Nguyên nhân gốc:**
  - `pick_answer.where_note` ghi chỉ số phần tử, mà chỉ số được vẽ lại mỗi lượt. Lựa chọn của người dùng (`_chosen_pick_items`) chỉ được giữ khi danh sách món đang hiện chứa món đó; sang danh sách khác (menu quán) không còn gì giữ, và món đã chọn không có trong PHẢI LÀM nên bước kiểm cuối không phát hiện giỏ sai món.
  - Guard bấm nhầm (`_mis_aimed_tap`, `_row_label_mismatch`) chỉ đối chiếu khi lựa chọn được nêu đang hiện, hoặc khi phần tử đích không có nhãn; không có guard chặn tick lựa chọn mà người dùng không chọn trên thẻ form (`_declined_option_tap` chỉ xử lý câu trả lời gõ chữ).
  - `stop_point_guard`: lời nhắc "đi tiếp" chỉ nằm trong kết quả tool, kết bằng câu cấm; hết `_GO_ON_REMINDERS` thì báo cáo được nhận nguyên `completed`.
- **Cách sửa:**
  - `pick_answer.py`: lời nhắc chỉ theo tên ("đọc số của nó trên màn mới nhất"); `pick_must_do` (dòng PHẢI LÀM có trích dẫn), `off_list_note`.
  - Module mới `user_pick_guard.py` (`UserPickGuardMixin`): `_remember_pick_answer` (lựa chọn mới nhất vào PHẢI LÀM, câu trả lời mới thay câu cũ; gọi từ thẻ hệ thống và `ask_user_choice`); `_off_list_pick_tap` (gọi từ guard món: món thuộc danh sách không chứa lựa chọn → chặn kèm "tìm '<món>' trên trang này", sau 3 lần hỏi lại bằng thẻ; bỏ qua khi tên lựa chọn đứng trên trang ngoài danh sách món, tức lựa chọn là quán chứa trang này); `_named_option_mismatch_tap` (mô tả nêu một lựa chọn của thẻ form, chỉ số trỏ vào lựa chọn khác → chặn 1 lần, nói lựa chọn đó có hiện hay phải cuộn); `_unpicked_form_option_tap` (tick lựa chọn người dùng không chọn trên form đang hiện → chặn; cho qua khi gỡ tick, khi tên được chọn ở nhóm khác, khi người dùng đã nói thêm sau câu trả lời, và cú bấm của bộ áp form).
  - `stop_point_guard.py`: chọn "Đi tiếp" thì ghim chỉ dẫn vào USER INSTRUCTIONS (`NOTE_KIND_INSTRUCTION`); lời nhắc nói rõ nút kế tiếp không phải nút cuối; hết lượt nhắc thì báo cáo thành `failed` với giải thích "Chưa tới điểm dừng …" (`_mark_stopped_short`).
- **Test:** `tests/unit/agents/test_flash_user_pick_guard.py` (6 test, phần tử theo màn thật của `a97e3859`), `test_go_on_is_pinned_and_a_run_that_never_goes_on_ends_failed`; cập nhật `test_early_stop_asks_the_user_never_offers_the_forbidden_button_and_never_blocks` và 2 test pick của L-204.
- **Còn mở:** (a) thẻ `pick_item` vẫn hiện trên ô quán có ảnh món xem trước (cả ô là một đích bấm), cần quy tắc hình học + fixture `step_10`; (b) ~~bộ áp form báo `tick=cleared` cho `Phô Mai Cheddar` khi trang trôi `-351`~~ → đã sửa ở L-206.
- **Bài học chung:** chỉ số phần tử chỉ đúng trong lượt nó được vẽ: lời nhắc gửi model phải nêu tên. Câu trả lời của người dùng phải theo task qua các màn (PHẢI LÀM), không chỉ trên màn đã hỏi. Hết lượt nhắc không được biến thành "xong".

### [L-206] Bộ áp form báo thiếu tick sai khi trang tự nhảy sau cú tick — ĐÃ SỬA (18/12)
- **Triệu chứng:** Phiên `aabcd13b` và `a97e3859`: bộ áp form tick `Phô Mai Cheddar` rồi ghi `tick=cleared, layout_dy=-351`; guard nút xác nhận chặn "Thêm vào giỏ hàng" vì "tapped but no tick seen: 'Phô Mai Cheddar'", model đi tick lại và bấm nhầm `Cheese Ball` (L-205).
- **Nguyên nhân gốc:** ảnh trước/sau cú tick (bước 28 của `a97e3859`) cho thấy cú tick **thành công** (ô xanh, giá 66.000 → 82.000). Ngay sau đó trang tự cuộn lên 351 px: ô "Thêm lưu ý cho quán" vừa được hệ thống điền vẫn giữ focus, và khi thanh đáy đổi giá Android cuộn để giữ ô đang focus trong tầm nhìn (vì vậy con số lặp y hệt ở hai phiên). `_apply_form_selections` đo tick ở **vị trí cũ** của ô (`tick_change(pre, post, [box])`), nơi giờ là hàng khác → "cleared" → lựa chọn không được xác nhận → báo thiếu sai.
- **Cách sửa:** `form_applier.tick_after_layout_shift` (hàm thuần): khi `vertical_layout_shift` khác 0 và lần đo đầu không ra "filled", đo lại ở ô đã dịch theo độ trôi (`pre_boxes=[box]`, ô mới = box + dy); ra "filled" thì nhận. Ô trôi ra ngoài màn thì giữ kết quả cũ. Không tick lại mù (nhánh khôi phục toggle vẫn chỉ chạy khi không trôi). Sự kiện trace thêm `tick_read_moved`. Giữ thứ tự điền ghi chú trước (trang đang ở đáy, nơi có ô ghi chú), vì đo đúng chỗ đã đủ và không phải cuộn thêm.
- **Test:** `test_tick_is_read_where_the_page_jump_carried_the_row` (fixture `grab_tick_page_jump_pre.jpg` / `_post.jpg`, ảnh thật bước 28: đo chỗ cũ ra "cleared", chỗ dịch ra "filled").
- **Bài học chung:** kiểm tra kết quả một thao tác phải đo ở chỗ đối tượng đang nằm sau thao tác, không ở chỗ nó nằm trước đó; báo thiếu sai đẩy model đi "sửa" và gây lỗi thật.

### [L-207] Lỗ hổng của L-205: chặn ở danh sách khác chặn nhầm bước chọn quán/chi nhánh; bỏ sót `click_sequence`; báo cáo "đi tiếp" lọt `completed`; lời ghim hệ thống tắt guard — ĐÃ SỬA (18/12)
- **Triệu chứng (rà code sau L-205, chưa gặp trên máy):** (1) `_off_list_pick_tap` coi mọi danh sách không chứa món đã chọn là sai chỗ — bảng chi nhánh quán (không bao giờ có món) cũng bị chặn "tìm 'COMBO 3 LY' ở đây"; (2) `_unpicked_form_option_tap` / `_named_option_mismatch_tap` chỉ xét `click`/`long_press`, một `click_sequence` tick nhầm rồi bấm thêm vào giỏ lọt qua; (3) `_stopped_short_refusal` trả `None` ngay ở điều kiện đầu khi `_stop_point_settled`, nên báo cáo sau khi lần `failed` bị chốt khác chặn lại thành `completed`; (4) lời ghim "Go on: …" thêm bằng `_note_user_instruction` bị đếm là lời người dùng, làm `_unpicked_form_option_tap` tự tắt; (5) tên bị cắt `"… M..."` nằm nguyên trong PHẢI LÀM.
- **Cách sửa:**
  - Bỏ chặn ở danh sách (`_off_list_pick_tap`, `off_list_note`). Chặn ở **trang chi tiết món**: `_wrong_item_page_note` — trang không hiện tên lựa chọn → không hỏi tuỳ chọn của nó (`ask_user_choice(kind='form_options')`, `choice_handler`) và không bấm nút chính ở đáy (`_wrong_item_cta_tap`), mỗi trang 1 lần; PHẢI LÀM vẫn chặn ở bước cuối. `_note_pick_container`: tên lựa chọn nằm ở dải tiêu đề của trang **có danh sách món** → lựa chọn là quán, không kiểm trang món (trang của chính món đó có tiêu đề là tên món nhưng không có danh sách món nên không bị hiểu nhầm).
  - `_TAPS` gồm `click_sequence`; lớp 2 duyệt mọi `targets`; lớp 1 bỏ qua `click_sequence` (một mô tả cho nhiều cú bấm không nêu riêng cú nào).
  - `stop_point_guard`: nhánh `_stop_point_settled` luôn gọi `_mark_stopped_short`; lời ghim "Go on" ghi vào `_system_note_texts`, chỉ giữ 1 dòng (dòng của màn trước bị gỡ); `user_notes_since` không đếm ghi chú hệ thống.
  - `pick_answer.untruncated`: bỏ dấu nháy, bỏ `...`/`…` và từ cụt trước nó; dùng cho dòng PHẢI LÀM và `_latest_pick`.
- **Test:** `test_flash_user_pick_guard.py`: `test_store_branch_and_menu_taps_are_not_blocked_by_an_earlier_pick`, `test_item_page_that_is_not_the_pick_is_refused_once`, `test_a_picked_store_is_a_place_not_an_item`, `test_main_button_of_an_item_page_that_is_not_the_pick_is_refused`, `test_pick_line_drops_a_cut_word_and_quotes`, `test_click_sequence_ticking_an_unpicked_option_is_refused`, `test_a_note_the_system_pinned_is_not_the_users_word`; `test_go_on_is_pinned_and_a_run_that_never_goes_on_ends_failed` thêm ca báo cáo sau khi đã chốt.
- **Bài học chung:** chặn theo "danh sách" không biết danh sách đó là món, quán hay chi nhánh; chặn ở chỗ hành động có hậu quả (trang món, nút chính) thì không vướng bước trung gian. Ghi chú hệ thống tự ghim phải tách khỏi lời người dùng.

### [L-208] Dải ảnh xem trước dưới thẻ quán bị gộp vào danh sách `pick_item` (mục `1a`, `a97e3859` bước 10) — ĐÃ SỬA (19/12)
- **Triệu chứng:** Trên màn hình *"Nhà hàng nổi tiếng"* (`a97e3859` bước 10), chỉ có 1 quán (`Trà Sữa MayCha`) kèm dải 3 ảnh món xem trước bên dưới (bấm đâu trong ô cũng mở quán), nhưng `svg_comparable_items` gộp tên quán với 2 ảnh xem trước thành danh sách `['Trà Sữa MayCha', 'COMBO 3 LY', 'COMBO 5 LY']` rồi bật thẻ hỏi thừa. Trên trang có 2 quán kèm dải ảnh xem trước (`case_07`), bộ cũ chọn dải 3 món của quán đầu và bỏ qua quán thứ 2.
- **Nguyên nhân gốc:** `svg_choice.py:482-485` chỉ tách riêng `rows` (ảnh trái – chữ phải) và `cards` (ảnh trên – chữ dưới) khi cả hai nhóm đều có `≥ 2` mục; khi chỉ có 1 mục dạng hàng (`rows`) đứng trên 1 dải ảnh xem trước (`cards`), nó gộp chung `rows + cards`. Khi có 2 mục hàng kèm 1 dải 3 thẻ, nó lại chọn dải 3 thẻ vì nhiều phần tử hơn.
- **Cách sửa:** Thêm `_drop_preview_strips(rows, cards, texts, w, h)` trong `artemis/agents/flash/svg_choice.py`: gom `cards` theo hàng ngang; một dải `≥ 2` thẻ nằm sát ngay dưới một mục dạng hàng (`gap ≤ 0.14 * h`, cùng lề trái, không có tiêu đề đậm ngăn giữa) là dải ảnh xem trước thuộc mục hàng phía trên nên bỏ khỏi danh sách lựa chọn. Nhờ đó: 1 quán + dải xem trước → `[]` (AI mở quán thẳng); 2+ quán + dải xem trước → chỉ hỏi chọn giữa các quán; lưới món thật (không có mục hàng ngay trên, hoặc có tiêu đề mục đậm ngăn giữa) giữ nguyên.
- **Test:** `test_flash_svg_choice.py`: `test_single_shop_with_preview_strip_is_not_a_pick_list` (fixture `tests/fixtures/svg_choice/shop_with_preview_strip.json`), `test_two_shops_with_preview_strips_offer_only_the_shops`, `test_real_card_grid_under_bold_section_heading_stays_selectable`, `test_real_screenshot_shop_preview_strip_has_no_comparable_items` (fixture ảnh thật `tests/fixtures/svg_regression/grab_shop_preview_strip.jpg`); cập nhật `case_07` trong `test_product_grid_and_dish_carousel_are_comparable_items` sang trả 2 quán `["Phở Bò Thuần Việt", "Phở Tuấn"]`.
- **Bài học chung:** Với lỗi hình học/đọc ảnh, luôn lưu kèm cả fixture JSON (chạy nhanh cho unit test) lẫn ảnh chụp thật trong `tests/fixtures/svg_regression/` để mọi thay đổi về sau trong `img_to_svg` / `svg_observation` / `svg_choice` không làm hồi quy lại ca đã sửa.

### [L-209] Màn hình "Chi tiết địa chỉ" (Grab `2cc0de39`) mất thẻ hỏi, chặn nhầm `query_drift_tap`, chữ báo lỗi đỏ không vào SVG và nhóm radio bị ẩn trong viền lỗi — ĐÃ SỬA (19/12)
- **Triệu chứng (`2cc0de39`, Grab):**
  1. Ở Turn 17 trên màn `"Chi tiết địa chỉ"`, AI gọi `ask_user_choice(kind='form_options')` nhưng bị guard L-207 (`_wrong_item_page_note`) chặn với lý do trang không hiện `'Trà sữa MayCha - Nguyễn Duy'` → mất thẻ hỏi người dùng.
  2. Ở Turn 12 trên màn giỏ hàng, bấm nút `[36] Kiểm tra địa chỉ` bị chặn nhầm bởi `query_drift_tap` vì tiêu đề quán còn chữ `"trà sữa maycha"` và `"kiểm tra"` bỏ dấu trùng từ `"tra"`.
  3. Trên màn `"Chi tiết địa chỉ"`, ô `"Thông tin khác"` giữ viền xám, chỉ có dòng chữ bên dưới màu đỏ (`"Vui lòng điền thông tin..."`), nhưng SVG chỉ kiểm `_is_error_color` cho viền khung chứ không kiểm cho màu chữ → cả dòng báo lỗi lẫn ô nhập đều không có `data-state="error"`, khiến AI bấm lặp `"Xác nhận địa chỉ"` rồi báo `stuck`.
  4. Ở Turn 15–16, viền đỏ báo lỗi bọc khung `"Giao trực tiếp đến tôi"` làm tiêu đề con bên trong mất `data-i`, khiến khoảng cách từ heading `"Hướng dẫn giao đơn"` xuống hai radio vượt `0.12 * H` → `svg_form_groups` trả rỗng và không bật gợi ý hỏi người dùng.
- **Nguyên nhân gốc:**
  1. `_wrong_item_page_note` áp cho mọi màn có `form_options` không hiện tên lựa chọn, không phân biệt trang form nhập liệu (có switch hoặc ô nhập nằm phía trên nhóm radio/checkbox) với trang chi tiết món; đồng thời `_note_pick_container` chỉ chạy khi có `_pending_comparable_pick >= 2`, bỏ sót trang quán/giỏ hàng không có danh sách món tương đồng.
  2. `_query_drift_tap` lấy `screen_text` từ toàn bộ chữ trên màn thay vì chỉ ô tìm kiếm đang mở, và không bỏ qua nút hành động chính ghim ở đáy màn hình.
  3. `img_to_svg.text_colors` chưa áp `_is_error_color(fg)` cho chữ; `svg_observation` chưa truyền `data-state="error"` từ dòng chữ đỏ lên ô nhập / nhóm lựa chọn ngay phía trên nó.
  4. `img_to_svg` đưa `outline` báo lỗi dạng khung chứa vào `labelled` sau khi mượn nhãn từ dòng chữ phía trên, vô tình xoá `data-i` của tiêu đề con bên trong; `_contiguous_runs` vứt luôn nhóm radio/checkbox khi khoảng cách từ heading > `0.12 * H`.
- **Cách sửa:**
  1. `artemis/agents/flash/user_pick_guard.py`: thêm `_looks_like_data_form` (thuần hình học: có `switch`, hoặc `>= 2` ô `input` ngoài thanh tìm kiếm, hoặc 1 ô `input` nằm phía trên nhóm `radio`/`checkbox` — không coi 1 ô ghi chú đơn lẻ khi trang món cuộn xuống đáy là form nhập liệu) để miễn kiểm `_wrong_item_page_note` trên trang form không phải trang món; mở rộng `_note_pick_container` nhận trang không có nhóm chọn (trang quán, giỏ hàng) có tên lựa chọn ở vùng tiêu đề (loại trừ `input` tìm kiếm) và so khớp bỏ dấu câu (`_pick_match_fold`, không bị trượt khi OCR mất gạch nối `-`).
  2. `artemis/agents/flash/tap_guards.py` (`_query_drift_tap`): chỉ kiểm `query_drift_note` khi từ khoá còn nằm trong ô `input` (hoặc ô thanh tìm kiếm đầu trang có icon `search`) và bỏ qua nút CTA ghim ở đáy (`y1 >= 0.82 * H`, rộng `>= 0.45 * W`).
  3. `artemis/vision/form_fields.py` (`is_error_hex`, `propagate_error_states`) & `artemis/vision/svg_observation.py`: đọc màu chữ đỏ từ kết quả `img_to_svg` (không gắn `error` tràn lan trên mọi chữ đỏ như giá/`%`/tab/logo), chỉ đánh dấu `data-state="error"` cho dòng chữ đỏ không phải số/giá/`%` khi nằm ngay dưới ô `input`, dòng lỗi phía trên (xuống hàng), hoặc nhóm `radio`/`checkbox`/`outline` (đòi ≥ 4 từ chữ cái dưới nhóm chọn/khung), rồi truyền `data-state="error"` lên ô nhập hoặc nhóm chọn đang hoạt động phía trên; bổ sung chú giải `data-state="error"` vào `_EXTRA_LEGEND`.
  4. `benchmarks/img_to_svg/img_to_svg.py`: khung `outline` báo lỗi chứa chữ bên trong (`error_containers`) không chặn `data-i` của tiêu đề con bên trong. `artemis/agents/flash/svg_choice.py`: chỉ giữ cụm `>= 2` radio/checkbox cách heading quá `0.12 * H` khi có khung `outline` nối liền giữa heading và cụm chọn (`bridged == True`), tránh sinh nhóm giả không tiêu đề trên màn giỏ hàng.
  5. Gộp các cơ chế của `benchmarks/device_pages/hard.html` (dịch dòng `.tline` khi tick topping, nút chat nổi `#chat`, nhóm `"Ghi chú thêm"`, ô `"Lưu ý cho quán"` và bộ đếm `− 1 +`) vào `benchmarks/device_pages/promo_form.html` thành 1 bài `promo_form` (7 nhóm / 60 lựa chọn, dưới trần `max_form_options = 100`) trong `run_tests.py`. Chạy máy ảo lộ thêm ca `169974ef`: tiêu đề `"Ghi chú thêm"` có nhãn luật `"Tuỳ chọn"` bị loại ở `form_stitcher.py` khi `bold=False` và hộp chữ ~35 px < `0.82 × 46 px` (chiều cao ô vuông checkbox) → hạ ngưỡng `min_h` về `0.65 × med_opt_h` cho dòng có `bold` hoặc `rule`.
- **Fixture & Test:** lưu ảnh chụp thật Turn 15 vào `tests/fixtures/svg_regression/grab_address_error_form.jpg` và ảnh âm tính giá đỏ Shopee vào `tests/fixtures/svg_regression/shopee_red_price_sheet.jpg`; thêm `test_address_data_form_is_not_blocked_as_wrong_item_page`, `test_store_or_cart_page_without_options_marks_pick_as_container` (`test_flash_user_pick_guard.py`), `test_query_drift_ignores_off_search_screens_and_bottom_cta_buttons` (`test_flash_typed_field_guard.py`), `test_propagate_error_states_marks_input_and_option_group_above_red_text`, `test_real_address_error_form_marks_red_text_input_and_preserves_radio_group`, `test_real_red_price_screenshot_has_no_error_states` (`test_svg_form_fields.py`), `test_radio_group_inside_tall_error_border_is_not_dropped` (`test_flash_svg_choice.py`), `test_heading_with_rule_chip_shorter_than_checkbox_box_stays_separate` (`test_flash_form_stitcher.py`). Máy ảo `Grab_API34` (`promo_form`): `63ce3c03` **PASS** 139 s (1 thẻ, 11/11 mục ở 7 nhóm, `qty=2`, `note="it ngot"`, `promo_closed=True`, `forbidden=[]`).
- **Bài học chung:** Màu báo lỗi ở ảnh chụp cần được giữ thành dấu hiệu ngữ nghĩa (`data-state="error"`) cho cả chữ lẫn khung, rồi truyền lên control gắn với nó; mọi guard theo ngữ cảnh (tìm kiếm, chọn món) phải gắn chặt với loại màn hình thực tế (còn ô tìm kiếm, có phải trang món không) để không chặn nhầm ở các bước tiếp theo.

### [L-210] Chọn nhầm món, cắt tên món 2 dòng và chặn nhầm thẻ form do OCR nhiễu ký tự (Grab `adca94c7`) — ĐÃ SỬA (19/12)
- **Triệu chứng (`adca94c7`, Grab):**
  1. Ở Turn 12 trên thực đơn 2 cột của quán, thẻ hỏi `pick_item` hiển thị thiếu dòng thứ 2 của tên món (`"COMBO 5 LY BEST"` mất `"SELLER"`, `"Trà Sữa Trân Châu Phô"` mất `"Mai"`, `"COMBO 3 LY TRÁI CÂY"` mất `"TƯƠI"`) và đọc nhầm món thứ 4 thành `"Phách XL"` (bỏ mất dòng 1 `"Milo Dầm Trân Châu Hồ"`).
  2. Ở Turn 17 sau khi người dùng chọn `COMBO 5 LY BEST`, AI bấm nút `+` góc dưới-phải ảnh thẻ `[13] (add icon)` nhưng bị `_mis_aimed_tap` chặn nhầm (`[13] is '(add icon)', while 'COMBO 5 LY BEST' is [15]`).
  3. Ở Turn 20 và Turn 23 trên trang chi tiết đúng của `COMBO 5 LY BEST SELLER`, AI đã chủ động gọi `ask_user_choice(kind='form_options')`, nhưng bị guard L-207 (`_wrong_item_page_note`) chặn cả 2 lần vì OCR đọc tiêu đề món thành `"COMBOSLYBEST"` (Turn 20) và `"COMBO SILYBEST SELLER"` (Turn 23) → AI bỏ thẻ hỏi và tự bấm chọn radio ở Turn 21, 24–27.
- **Nguyên nhân gốc:**
  1. `_below_title` trong `artemis/agents/flash/svg_choice.py` gọi `_named_line`, vốn chỉ lấy **1 dòng** có chiều cao hộp chữ ≥ `0.85 × tallest` trong 3 dòng đầu dưới ảnh; với tiêu đề 2 dòng bị ngắt dòng, nó bỏ dòng 2, thậm chí khi dòng 2 có dấu chữ cao hơn dòng 1 (`"Phách XL"` 50 px vs `"Milo Dầm Trân Châu Hồ"` 40 px) thì dòng 2 loại luôn dòng 1.
  2. `_mis_aimed_tap` trong `artemis/agents/flash/tap_guards.py` chỉ nới cho phần tử không có chữ (`not own`), không tính nhãn icon tự sinh `"(... icon)"` của SVG (L-169); đồng thời `icon_caption_pair` đòi chồng ngang ≥ 50%, không nhận nút `+` nhỏ ở góc dưới-phải ảnh thẻ nằm ngay phía trên tên món của chính thẻ đó.
  3. `_pick_shown` trong `artemis/agents/flash/user_pick_guard.py` chỉ so chuỗi con tuyệt đối (`pf in cf`), nên trượt hoàn toàn khi OCR mất khoảng trắng và nhầm 1 ký tự (`"5"` → `"S"` / `"SI"`).
- **Cách sửa:**
  1. `artemis/agents/flash/svg_choice.py` (`_below_title`): ghép tối đa 3 dòng chữ liên tiếp ngay dưới ảnh thẻ khi cùng lề trái (`≤ 0.04 * W`), khoảng cách dọc hợp lý (`-4..0.85 × line_h`), cùng thuộc tính `bold`, cỡ chữ gần nhau (`0.68..1.45 × first_h`) và là dòng chữ thật (dừng trước giá tiền/nhãn số); chọn dòng đầu tiên trừ khi nó là huy hiệu rất nhỏ (`< 0.65 × tallest`).
  2. `artemis/agents/flash/tap_guards.py`: thêm hàm thuần `card_corner_icon_pair(icon_bounds, label_bounds, screen_w)` (thuần hình học: icon gọn vuông góc dưới-phải thẻ `≤ 0.20 * W`, khoảng cách dọc `0..1.2 * ih`, nằm từ mép trái tiêu đề trong phạm vi 1 bề rộng thẻ `≤ 0.48 * W`, loại trừ `top_bar_icon`) và coi nhãn tự sinh `"(... icon)"` tương đương không nhãn trong `_mis_aimed_tap`.
  3. `artemis/agents/flash/user_pick_guard.py` (`_pick_matches`): so khớp tên món chịu lỗi OCR mất khoảng trắng / nhầm ký tự bằng cửa sổ trượt đối xứng (`SequenceMatcher >= 0.82`), đòi mảnh ngắn phủ tối thiểu `max(6, 55% len(pick))` để không khớp nhầm nhãn chung (`"COMBO"`, `"SELLER"`), và từ chối tuyệt đối khi chữ số tường minh xung đột (`"COMBO 3 LY"` vs `"COMBO 5 LY"`).
- **Fixture & Test:** lưu ảnh thật Turn 12 vào `tests/fixtures/svg_regression/grab_two_line_menu_grid.jpg`; thêm `test_pick_shown_tolerates_ocr_dropped_spaces_and_glyph_noise_but_rejects_wrong_digit` (`test_flash_user_pick_guard.py`), `test_grid_card_two_line_titles_are_joined_without_dropping_first_line` + `test_real_screenshot_two_line_menu_grid_returns_full_titles` (`test_flash_svg_choice.py`), `test_card_corner_add_icon_above_own_title_is_not_refused_but_other_card_icon_is` (`test_flash_mis_aim.py`); `choice_bench.py` giữ 14/14.
- **Bài học chung:** Khi tên sản phẩm 2 dòng được tách thành nhiều `<text>` trên SVG và tiêu đề trang chi tiết chịu nhiễu OCR (mất dấu cách, nhầm `5`/`S`), mọi bước trích tên thẻ và đối chiếu lựa chọn phải ghép đủ dòng bị ngắt và chịu sai số 1–2 ký tự nhưng khóa chặt chữ số định danh để không mở nhầm biến thể khác.

### [L-211] Giữ `card_id` xuyên suốt từ `<g data-kind="card">` + `PickApplierMixin` tự mở món và ghi nhận danh tính nhân quả — ĐÃ SỬA (19/12)
- **Vấn đề kiến trúc (đúc kết sau `2cc0de39` & `adca94c7`):**
  1. `card_group.py` đã gom ảnh + nút `+` + tên món vào `<g data-kind="card">` trong SVG, nhưng (a) biên ngang cố định `0.04 * w` làm rớt tên món Thẻ 1 (`x=48..53` dưới ảnh `x=85`) ra ngoài thẻ, và (b) `svg_observation.py` vứt bỏ thông tin thẻ khi tạo `elements` phẳng nên `svg_choice` và `tap_guards._mis_aimed_tap` phải đoán lại bằng heuristic tọa độ.
  2. Sau khi người dùng trả lời thẻ `pick_item`, hệ thống thả cho model nhỏ tự bấm lại (gây vòng lặp bấm nhầm `[12]` 4 lượt liên tiếp ở `adca94c7` Turn 13–16) rồi phải phụ thuộc vào so chuỗi OCR tiêu đề ở trang đích cho guard L-207.
- **Cách sửa:**
  1. `benchmarks/img_to_svg/card_group.py`: tính biên cột mỗi thẻ theo rãnh giữa 2 ảnh cùng hàng (và mở biên ngoài tối đa `max(0.10*w, 0.04*W)` không lấn cột kề) để gom đủ tên cho cả thẻ có ảnh thụt vào.
  2. `artemis/vision/svg_observation.py`: thêm `_card_membership(trimmed)` gán `el["card_id"]` (1-based) cho mọi phần tử nằm trong `<g data-kind="card">`. `svg_choice._below_title` ưu tiên các dòng chữ cùng `card_id`; `tap_guards._mis_aimed_tap` tin trực tiếp vào `card_id` khi cả hai phần tử đều có `card_id` (cùng thẻ → cho qua; khác thẻ → không cho fallback hình học ghép nhầm).
  3. Module mới `artemis/agents/flash/pick_applier.py` (`PickApplierMixin` + hàm thuần `resolve_pick_tap_target`): khi người dùng chọn 1 mục cụ thể trên thẻ `pick_item` (cả đường `choice_handler.py` lẫn thẻ thoát `_open_pick_escape_card` ở `tap_guards.py`), hệ thống tự bấm mở món đó qua `executor.execute("click", ...)` — **luôn bấm vào tên hoặc ảnh thẻ, tuyệt đối tránh nút `+` góc thẻ** (vì nút `+` có thể thêm thẳng vào giỏ), và chỉ bấm khi xác định duy nhất trên màn hiện tại.
  4. **Danh tính nhân quả (`_system_opened_pick`):** sau khi `pick_applier` mở trang chi tiết món (không phải trang quán/container và không phải danh sách `>= 2` món mới), ghi `_system_opened_pick = _latest_pick` để L-207 tin trang do chính hệ thống mở kể cả khi OCR đọc nhiễu nặng (`"COMBOSLYBEST"`, `"CITULU"`). Tự động xóa `_system_opened_pick` khi AI điều hướng rời trang (`BACK`/`HOME`/`manage_app`, bấm nút đầu trang, bấm CTA đáy, hoặc xuất hiện danh sách món mới) nên nếu AI tự quay ra mở món sai thì L-207 vẫn chặn.
- **Đo thực tế trên `traces/` (314 phiên ≥ 3 turn, 12.669 thao tác):** tổng cộng 174 lần guard chặn (`1.37%`), trong đó các guard có tỉ lệ gửi lại thành công cao nhất là `query_drift_tap` (2/2, đã siết ở L-209), `wrong_group_pick_tap` (5/8), `mis_aimed_tap` (6/25, đã giảm mạnh bằng `card_id`), `unasked_comparable_item` (4/22, trong đó 5 ca `contrary_to_user_pick` được `pick_applier` triệt tiêu), và L-207 (`this page does not show it`) trong `ai_io.log` chạm 2/2 phiên thật đều là chặn oan (nay đã giải quyết bằng `_system_opened_pick`).
- **Sửa sau review (nhánh `skip_observe`):** đường thật trong `choice_handler.py` bấm với `skip_observe=True`, và `_reobserve_after_resume` chỉ chụp ảnh, nên `_finalize_system_opened_pick` đọc lại danh sách của màn menu vừa bấm (≥ 2 món) và không bao giờ ghi `_system_opened_pick`. Nay `choice_handler` dựng lại phần tử màn mới (`_refresh_live_state`) trước khi chốt; `_finalize_system_opened_pick(before=...)` không ghi danh tính khi màn không đổi (`same_screen`, cú bấm không mở gì). Test chạy đúng nhánh: `test_real_choice_path_with_skip_observe_records_identity_on_the_opened_page`, `test_real_choice_path_tap_that_opened_nothing_records_no_identity`, `test_finalize_without_a_screen_change_records_no_identity`.
- **Test:** `benchmarks/img_to_svg/test_card_group.py` (`test_inset_thumbnail_still_groups_card_title_at_outer_margin`), `tests/unit/agents/test_flash_pick_applier.py` (4 test), `test_flash_svg_choice.py` (`card_id` trên ảnh thật `grab_two_line_menu_grid.jpg`), `test_flash_mis_aim.py` (`test_mis_aim_trusts_svg_card_id_directly_for_same_and_different_cards`).
- **Bài học chung:** Truyền sự thật cấu trúc sẵn có từ perception (`card_id`) và thực thi trực tiếp quyết định đơn nghĩa của người dùng (`pick_applier` + danh tính nhân quả) sạch và ít gãy hơn nhiều so với đoán lại tọa độ hay so chuỗi OCR ở nhiều guard tách rời.

### [L-212] Lưới nhiều cột tách dòng tên món, ảnh nhạt nuốt dòng tiêu đề, mất `max_select=1` ở checkbox tuỳ chọn & kẹt vòng lặp ô `unavailable` (Grab `de0134c1`) — ĐÃ SỬA (19/12)
- **Triệu chứng (`de0134c1`, Grab):**
  1. Ở Turn 10, tên món `Trà Sữa Trân Châu Phô Mai` bị mất hẳn dòng 1, chỉ còn lại mỗi `"Mai"` (3 ký tự); AI bấm thẳng nút `+` `[27]` mà không bị `unasked_comparable_item` chặn nên tự vào món thay vì bật thẻ `pick_item` cho người dùng.
  2. Ở Turn 11–14, nhóm `Chọn đá` (`"Không bắt buộc, tối đa 1"`, dạng `checkbox`) không có `max_select=1` nên thẻ cho chọn cả `Không Đá` lẫn `Đá Riêng`; sau khi `form_applier` tick `Đá Riêng`, Grab khoá mờ `Không Đá` (`skip_unavailable`), nhưng guard `pending_form_selections` vẫn giữ cứng `Không Đá` làm rào chặn nút `"Thêm vào giỏ hàng"` → lặp lỗi `"System ticked 0 of the 1 form picks still to apply"`.
  3. Ở Turn 6→7, `pick_applier` chạy `skip_observe=True` rồi gọi `_reobserve_after_resume` không đợi trang quán chuyển xong → Turn 7 AI bấm lại rồi vấp `target_moved`.
- **Nguyên nhân gốc:**
  1. `benchmarks/img_to_svg/img_to_svg.py` (`merge_paragraphs`) sắp xếp chữ theo `(y, x)` nhưng chỉ so với `out[-1]`, nên trên lưới 2–3 cột hai cột xen kẽ nhau khiến mọi tiêu đề xuống dòng không bao giờ gộp thành 1 `<text>` / 1 `data-i`.
  2. `benchmarks/img_to_svg/photo_grow.py` (`grow_photos`) không loại ô `busy` của chữ nằm trên nền trắng `page_bg`, nên khi nới ảnh nhạt màu đã ăn xuống `y=1722` và xoá dòng `'Trà Sữa Trân Châu Phô'` `(y=1678..1719)`.
  3. `svg_choice._multi` và `user_choice.infer_group_selection_mode` chỉ trả `max_select=1` khi `kind != "checkbox"` (`widget_multi is not True`), làm rơi mất `max_select=1` trên nhóm checkbox tuỳ chọn `"tối đa 1"`. Đồng thời `form_applier` bỏ qua hàng `unavailable` nhưng giữ `verified=False` khiến guard CTA chặn cứng mãi.
  4. `_unasked_comparable_item_tap` đòi `len(head) >= 4` và kiểm `not target_own_text` (trượt trên `"(add icon)"`) mà chưa dùng `card_id`.
- **Cách sửa:**
  1. `benchmarks/img_to_svg/img_to_svg.py` (`merge_paragraphs`): duyệt ngược tìm dòng gần nhất cùng cột trong `out` (dừng ở dòng liền trên đầu tiên cùng cột; cận chiều cao `0.85..1.30`) để gộp tên 2–3 dòng trên lưới nhiều cột thành **1 `data-i` duy nhất**.
  2. `benchmarks/img_to_svg/photo_grow.py` (`grow_photos`): thêm `_text_on_page_bg` trừ ô `busy` và bảo vệ chữ nằm trên nền trang phẳng `page_bg` khỏi bị nới ảnh nuốt mất.
  3. `artemis/agents/flash/svg_choice.py` (`_multi`) & `user_choice.py` (`infer_group_selection_mode`): `len(nums) == 1 and nums[0] == 1` trên `checkbox` trả `(True, 1)`. `form_applier.py` + `choice_handler.py`: hàng xác nhận `unavailable` trên màn sống được xả khỏi rào chặn CTA (`verified=True, unavailable_skipped=True`) và báo rõ cho AI không cố bấm vào ô bị app khoá.
  4. `tap_guards.py` (`_unasked_comparable_item_tap`): kiểm trực tiếp `card_id` trước (bắt cả `"(add icon)"` và tên ngắn `≥ 2` ký tự trong cùng thẻ), đồng thời nhận `"(... icon)"` trong nhánh dự phòng. `pick_applier.py` + `choice_handler.py` + `runner.py`: dùng `skip_observe=False` (chờ chuyển màn chuẩn `expects_change=True`) và tái sử dụng ảnh/SVG quan sát được (bỏ chụp thừa ở cả hai nhánh).
- **Fixture & Test:** lưu ảnh thật Turn 10 vào `tests/fixtures/svg_regression/grab_pale_photo_below_title.jpg`; thêm `test_real_screenshot_pale_photo_does_not_swallow_title_and_merges_two_lines`, `test_optional_max_1_checkbox_group_sets_max_select_1` (`test_flash_svg_choice.py`), kiểm xả `unavailable` trong `test_flash_form_applier.py`, `test_unasked_comparable_item_tap_catches_plus_icon_by_card_id_even_for_short_title` (`test_flash_pick_applier.py`).
- **Bài học chung:** Sửa sạch tầng đọc SVG (`merge_paragraphs`, `grow_photos`) giải quyết tận gốc nhiều lỗi guard cùng lúc; với guard trải nghiệm như `pending_form_selections`, khi chính app đã khoá một lựa chọn (`unavailable`) cần fail-open có thông báo thay vì chặn cứng gây kẹt vòng lặp.

### [L-213] `dimmed_options` thời XML đánh nhầm hết hàng trên ô vuông SVG, thiếu gợi ý `form_options` sau `pick_applier` & `input_text` báo thành công giả trên banner đếm ngược (Grab `dd5fe8de`) — ĐÃ SỬA (19/12)
- **Triệu chứng (`dd5fe8de`, Grab):**
  1. Ở Turn 9, AI gọi `input_text(target=2, text='trà sữa maycha')` vào banner cam đếm ngược `14:58 → 14:34` trên bảng quảng cáo; chữ không hề được gõ nhưng vẫn báo `"Typed 'trà sữa maycha'"` và ghi `[Typed so far]` → sau khi vuốt đóng quảng cáo ở Turn 10, AI tưởng đã tìm kiếm rồi nên bấm nhầm `Highlands Coffee` ở Turn 11 rồi bấm `BACK` / `search` sai luồng.
  2. Ở Turn 23, `pick_applier` tự mở trang chi tiết `COMBO 5 LY BEST SELLER`, nhưng sang Turn 24 AI tự bấm `[15] Trà Sữa Truyền Thống L` trước rồi sang Turn 25 mới gọi `ask_user_choice(kind='form_options')`.
  3. Trên thẻ `form_options` ở Turn 25, hàng loạt món **không hết hàng** (`Sợi Pha Lê`, `Hạt Nổ Củ Năng`, `Pudding Trứng Sữa`, `Sương Sáo`, `Trân Châu Dừa`, `Triple Luck Choco M`, `Choco Mint The Mát M`) bị đánh dấu `"không chọn được"` (`unavailable=True`).
- **Nguyên nhân gốc:**
  1. Trong chế độ SVG, `_refuse_non_input_target` bỏ qua kiểm `EditText` và `_typed_field_mismatch` chỉ dò `EditText` XML (luôn `None` ở SVG); pixel ở vùng `[2]` đổi do đồng hồ đếm ngược nhảy `14:58 → 14:34`, nên không phát hiện chữ hoàn toàn không vào màn hình.
  2. `runner.py:4087` bỏ qua `_add_comparable_items_hint(state, pending_notices)` khi `_turn_ended_by_user_choice == True` — nên khi `pick_applier` mở sang trang mới ngay trong lượt `ask_user_choice`, trang mới đó bị mất gợi ý `form_options`/`pick_item` ở lượt kế tiếp.
  3. Hàm `dimmed_options.py` (viết từ thời XML L-107 cho khung chữ `TextView`) lấy `bounds` của các phần tử `radio`/`checkbox` trong SVG (vốn chỉ là hộp icon 68×68 px viền xám, không phải chữ) để đo độ đậm mực `label_ink`, làm hàng loạt ô bình thường bị đánh nhầm `unavailable=True` dù `choice_controls.mark_disabled` đã đọc đúng 100% trên chữ thật.
- **Cách sửa:**
  1. `artemis/agents/flash/dimmed_options.py` (`_label_elements_in_span`): bỏ qua phần tử `radio`/`checkbox`/`switch` dạng hộp icon gọn (`w <= 1.6 * h`) để không bao giờ đo mực nhầm trên viền ô chọn SVG (vẫn giữ hoạt động với khung chữ rộng). Xác nhận trên ảnh thật `down_13` của `dd5fe8de`: giảm từ 7 món báo hết hàng oan xuống **0**.
  2. `artemis/agents/flash/runner.py` & `choice_handler.py`: thêm cờ `_pick_applied_this_turn` — khi `pick_applier` vừa mở trang mới trong lượt `ask_user_choice`, vẫn chạy `_add_comparable_items_hint(state, pending_notices)` ngay cuối lượt đó để lượt kế tiếp có ngay câu nhắc `form_options`/`pick_item`.
  3. `artemis/mcp/action_executor.py` (`_svg_input_did_not_land`): sau `input_text` ở chế độ SVG, nếu không có bàn phím, không có ô `focused`, chữ vừa gõ (hoặc dấu `•` mật khẩu) không xuất hiện trên màn, và tập nhãn chữ (đã bỏ số đếm ngược) trùng `≥ 80%` với màn trước → báo thất bại trung thực và gỡ khỏi `_typed_values` + `caret.sticky.typed_history` để không ghi `[Typed so far]` giả.
- **Test:** `test_dimmed_options_skips_svg_elements_with_checkbox_icon_bounds` (`test_flash_dimmed_options.py`), kiểm `_pick_applied_this_turn` + gợi ý `form_options` (`test_flash_pick_applier.py`), `test_svg_input_did_not_land_catches_countdown_promo_sheet_and_allows_real_typing` (`test_input_fields.py`).
- **Bài học chung:** Các bộ quét thiết kế cho cây XML (như `dimmed_options` đo `bounds` nhãn) có giả định hình học khác hẳn phần tử SVG (nơi `radio`/`checkbox` mang `bounds` là ô vuông icon); khi một thao tác hệ thống (`pick_applier`) tự chuyển trang trong lượt `ask_user_choice`, phải chạy lại bước quan sát gợi ý cho trang mới đó; và kiểm tra `input_text` ở chế độ ảnh phải bỏ qua số nhảy của đồng hồ đếm ngược.

### [L-214] Xoá bộ quét `dimmed_options` thời XML (hậu quả L-213) — ĐÃ SỬA (19/12)
- **Vấn đề:** `dimmed_options.py` (L-107) đo độ đậm mực trong `bounds` nhãn của cây XML. Từ L-153 runtime chỉ còn SVG: ô `radio`/`checkbox` mang `bounds` là ô vuông icon, còn trạng thái `disabled` đã được `choice_controls.mark_disabled` đo trên đúng chữ thật (L-163/L-203). Bộ quét cũ vừa thừa vừa gây báo hết hàng oan (L-213) và còn phải vá thêm.
- **Cách sửa:** xoá hẳn `dimmed_options.py`. `unavailable_options.py` (mới, ~50 dòng) chỉ chép cờ `unavailable` của nhóm SVG lên lựa chọn của thẻ; `probe_shots.py` giữ `load_screenshot`/`screenshot_of`. `form_probe` bỏ `flag_dimmed_options` ở đường không cuộn, đường ghép trang và đường cũ (stitcher đã mang sẵn cờ `unavailable` từ phần tử SVG).
- **Test:** `test_flash_dimmed_options.py` → `test_flash_unavailable_options.py` (bỏ 12 test quét ảnh, giữ merge/khoá đáp án/đường không cuộn).
- **Bài học chung:** khi bỏ một nguồn dữ liệu (XML), rà và xoá luôn các bộ xử lý viết riêng cho nó thay vì vá tiếp.

### [L-215] Grab `28e8879e`: guard "trang món sai" chặn câu hỏi topping sau khi người dùng chọn **quán**, `mis_aimed_tap` chặn nhầm nút `+` của hàng có ảnh, AI cuộn trang đang tải — ĐÃ SỬA (20/12, chưa chạy lại trên máy thật)
- **Triệu chứng:**
  1. Thẻ `pick_item` hỏi "chọn quán nào", người dùng chọn quán MoonChaa. Vào món "Trà sữa hạnh nhân", AI gọi `ask_user_choice(form_options)` (turn 19, 21) thì bị trả `"Not done: the user picked 'Trà Sữa MoonChaa…', and this page does not show it, so it is another item"` → AI tự bấm Size L và Thêm vào giỏ, người dùng không được hỏi topping.
  2. Turn 17: `click([34] '(add icon)', "Nút thêm món Trà sữa hạnh nhân vào giỏ hàng")` bị chặn "`'Trà sữa hạnh nhân' is [28]`" dù đúng nút `+` của hàng đó → mất 1 lượt.
  3. Turn 13→14: bấm gợi ý tìm kiếm, trang kết quả chỉ là khung xương (8 thanh xám, không chữ); settle chụp 2 khung giống nhau nên báo `stable`, AI nhận khung xương và vuốt.
- **Nguyên nhân gốc:**
  1. Guard L-207 (`_wrong_item_page_note` / `_wrong_item_cta_tap`) nhớ lựa chọn gần nhất mà không biết đó là quán hay món; bộ nhận "lựa chọn là nơi chứa" (`_note_pick_container`) thoát sớm vì `find_comparable_items` đếm tiêu đề quán là một món. Rà trace: guard chặn ở 3 phiên (`2cc0de39` form địa chỉ, `adca94c7` OCR tiêu đề, `28e8879e` quán) — **cả 3 đều chặn nhầm**, không ca đúng nào; mỗi lần chặn nhầm AI lại tự chọn thay người dùng (đúng loại lỗi guard muốn ngăn). Ca gốc (AI mở món khác) nay do L-211 `pick_applier` tự mở đúng món, và dòng PHẢI LÀM kiểm ở cuối.
  2. `_mis_aimed_tap` có luật ghép icon với nhãn cùng hàng / góc thẻ / chú thích, nhưng không có kiểu **hàng danh sách có ảnh bên cạnh**: `+` ở góc dưới, cách tiêu đề ~145 px.
  3. Ổn định pixel ≠ đã tải: khung xương đứng yên. Dò khung xương cũ chỉ chạy sau `manage_app`/`press_key`/settle ≥ 1 s, chờ cố định 1 s, không nhìn thanh xám. Kiểm "màn đổi trong lúc AI nghĩ" (L-181) chỉ có cho `click`/`long_press`/`input_text`, không cho `swipe`.
- **Cách sửa:**
  1. Bỏ hẳn guard L-207: xoá `_wrong_item_page_note`, `_wrong_item_cta_tap`, `_note_pick_container`, `_pick_shown`, `_looks_like_data_form` (`user_pick_guard.py`), chỗ gọi trong `choice_handler.py`/`runner.py`, và danh tính trang `_system_opened_pick` (`pick_applier.py`, chỉ phục vụ L-207). Giữ `_remember_pick_answer` (PHẢI LÀM), `_named_option_mismatch_tap`, `_unpicked_form_option_tap`, `_pick_matches` (pick_applier dùng).
  2. `tap_guards.row_thumbnail_icon_pair`: icon gọn (không phải `image`, không thuộc `top_bar_icon`, cỡ ≤ 22% bề ngang) và tiêu đề cùng thuộc một hàng khi tâm cả hai nằm trong khoảng dọc của một ảnh cỡ hàng (≤ 25% chiều cao màn) đặt bên cạnh và không có ảnh hàng khác chen giữa (chặn ghép chéo lưới 2 cột; hỗ trợ cả ảnh đặt bên phải). `+` của hàng/cột khác vẫn bị chặn.
  3. `mcp/loading_wait.py` (mới): trang đang tải = SVG vẽ ≥ 3 thanh giữ chỗ **và** có ≤ 1 chữ phía dưới thanh xám trên cùng nếu thanh đó bắt đầu trong 35% trên của màn (hàng chip lọc/tab phía trên không tính), còn nếu thanh chỉ nằm thấp hơn thì đếm mọi chữ dưới 15% đầu (trang đã tải có đuôi lazy-load không bị coi là đang tải) (khối bị động không `data-i`/nhãn, rộng ≥ 20%, cao 1–12% màn, không có chữ bên trong). Khi có `screenshot_b64`, poll ảnh nhẹ mỗi 0,5 s so bằng `page_moved_share` và chỉ gọi `session.observe()` (OCR+SVG) khi pixel đổi ≥ 20% (dự phòng gọi `observe` trực tiếp nếu không có `screenshot_b64`), tới khi tải xong hoặc hết 8 s; quan sát xong mà vẫn là khung xám (shimmer mạnh, vẽ dở) thì poll chậm lại 1,5 s và tối đa 3 lần `observe`; còn tải thì báo AI kèm số giây đã chờ (soft handover). `observe_after_move` cũng đi qua `wait_out_loading`. Dò cũ (≤ 1 chữ, sau `manage_app`/phím) giữ nguyên 1 s.
  4. `stale_field_guard.ensure_page_unmoved`: trước cú vuốt trang của AI (không target, không phải vuốt của probe/applier, không ngay sau bước burst chưa quan sát), so phần thân với khung AI đã thấy theo **24 dải ngang**; ≥ 50% dải có nội dung bị đổi → không vuốt, chụp lại, trả màn mới (`PageMovedError`, `hard=False`), tối đa 1 lần liên tiếp (cờ `_page_moved_refused` được reset khi mọi lệnh model khác chạy giữa hai lần vuốt). Đo trên 14 ảnh fixture: banner chạy ≤ 0,32; cuộn (kể cả 1/30 màn), khung xương → trang, nhảy trang ≥ 0,62. Tỉ lệ điểm ảnh cả màn không tách được (banner 0,23 vs cuộn 0,06–0,81) nên không dùng. Chi phí: 1 lần chụp (~0,4 s) mỗi cú vuốt của AI.
- **Fixture & Test:** SVG thật `tests/fixtures/loading_pages/{search_results_skeleton,store_menu_loaded}_28e8879e.svg`; `tests/unit/mcp/test_loading_wait.py` (11, gồm poll ảnh nhẹ không gọi `observe` thừa, chip lọc trên khung xám, đuôi lazy-load, shimmer), `test_page_share_tells_a_moved_page_from_a_carousel`, `test_swipe_on_a_page_that_loaded_meanwhile_is_not_sent_once`, `test_swipe_is_not_checked_for_a_carousel_targets_bursts_or_system_swipes`, `test_swipe_refusal_flag_resets_after_other_model_action`, `test_observe_after_move_waits_out_skeleton_loading_page` (`test_stale_field_guard.py`), `test_add_icon_at_the_bottom_of_a_thumbnail_row_is_named_by_the_row_title`, `test_row_thumbnail_icon_pair_rejects_second_column_and_image_targets` (`test_flash_mis_aim.py`), `test_store_pick_does_not_block_the_item_form_card`, `test_pick_matches_tolerates_…` (`test_flash_user_pick_guard.py`); bỏ các test của guard L-207 và danh tính trang. Hồi quy: **1560 passed, 5 skipped**.
- **Bài học chung:** một guard phải được đo bằng số lần chặn đúng/chặn nhầm trên trace thật; guard chỉ có ca chặn nhầm và hậu quả chặn nhầm trùng với lỗi nó muốn ngăn thì bỏ, không vá tiếp. "Ảnh đứng yên" không có nghĩa "đã tải"; so ảnh toàn màn bị banner chạy làm nhiễu, phải đếm theo dải.

### [L-216] Người dùng chọn "Bật" trên thẻ hỏi quyền vị trí mà AI vẫn không được bấm, cuối cùng bấm BACK (từ chối) (Grab `eb0133a2`) — ĐÃ SỬA (20/12)
- **Triệu chứng:** hộp thoại "Độ chính xác của vị trí" (gói `com.google.android.gms`). AI bấm "Bật" → bị guard L-176 chặn, đúng. AI hỏi `ask_user_choice(kind='stuck')`, người dùng chọn "Bật" (2 lần). Mọi cú bấm "Bật"/"Không, cảm ơn"/"Quản lý" sau đó **vẫn bị chặn** (turn 5–12), AI bấm BACK ở turn 13 → hộp thoại đóng = từ chối quyền, ngược với lựa chọn của người dùng; phiên FAIL.
- **Nguyên nhân gốc:** `DataEngine.current_session_id` là `UUID`. `wait_for_user_choice` đếm câu trả lời dưới khoá `str(uuid)`; `permission_guard` lấy phiên qua `_diagnostic_log_target()`, hàm này bỏ id không phải `str` → `None` → đọc khoá `''` → số câu trả lời luôn 0 → guard không bao giờ mở. Test cũ giả `_diagnostic_log_target` trả `str` nên không lộ. Lần `28e8879e` không gặp vì AI hỏi `form_options` và `form_applier` tự bấm (không đi qua guard).
- **Cách sửa:** `PermissionGuardMixin._answer_session_key`: đọc `ctx.data_engine.current_session_id` (`str` hoặc `UUID`) và `str()` đúng như `wait_for_user_choice`; chỉ dùng `_diagnostic_log_target` khi không có engine. Các chỗ khác dùng `_diagnostic_log_target` chỉ để ghi log (đã rà).
- **Test:** `test_answer_unlocks_the_dialog_when_the_session_id_is_a_uuid` (`test_flash_permission_guard.py`). Hồi quy: **1565 passed, 1 skipped**.
- **Còn mở:** `press_key BACK` trên hộp thoại quyền không bị guard xét (test `test_app_windows_and_non_tap_actions_are_not_judged` cố ý), nên khi bị kẹt AI vẫn có thể "từ chối" bằng BACK.
- **Bài học chung:** khoá dùng chung giữa nơi ghi và nơi đọc phải chuẩn hoá cùng một cách; test giả kiểu dữ liệu "đẹp" (`str`) che lỗi kiểu thật (`UUID`).

### [L-217] Form 3 ly giống nhau: thẻ hỏi có 2 nhóm "Chọn Ly 2" (12 lựa chọn), lựa chọn Ly 1 bị tick vào Ly 2, hệ thống còn báo "đã tick xong" (Grab `21687d99`) — ĐÃ SỬA (20/12)
- **Triệu chứng:** COMBO 3 LY: thẻ `form_options` hiện "Chọn Ly 2" với 12 lựa chọn (thật 8, 4 còn bán; người dùng thấy 5 món chọn được). Hệ thống tự áp 6/7, báo Ly 2 `not_found` sau 17 cú vuốt / 87 s. Trên máy thật thì ngược lại: **Ly 2 được tick, Ly 1 trống**. AI hỏi lại thì nhận "the system has already ticked every one of those picks (confirmed)", rồi cuộn lên xuống và báo xong.
- **Nguyên nhân gốc:**
  1. Một cú vuốt thăm dò bị văng 1182 px (gấp đôi bình thường). `pair_scroll_shift` loại đúng độ lệch đó vì 3 "xung đột": chữ OCR rác ("Chaco", "Mint Tha Mát", "- NON") của **hàng bị cắt ở mép dưới** màn trước rơi lên hàng nguyên "Choco Mint The Mát L" ở màn sau. Ranh giới không neo được → không khử trùng qua đó → "Chọn Ly 2" ra 2 nhóm (4 + 8), và độ lệch trang của các màn sau sai 0,65·H.
  2. Ba ly cùng một danh sách món, bản đồ màn lệch nên `locate_on_probe_map` khớp nhầm màn của Ly 1 khi đang ở Ly 2 (`agree=2`) → cú bấm "Ly 1" rơi vào hàng của Ly 2 và được ghi là đã tick (pixel đổi thật).
  3. Ghi nhận "đã tick" không bao giờ bị huỷ khi màn sau cho thấy hàng đó trống dưới đúng tiêu đề nhóm của nó; câu nhắc mỗi turn không cho hướng cuộn khi nhóm đang hiện một phần nhưng hàng của lựa chọn đã trôi khỏi màn.
- **Cách sửa:**
  1. `form_stitcher._off_edge_rows`: đếm xung đột không tính dòng chữ cuối của màn trước và dòng đầu của màn sau (hàng bị mép màn cắt). Trace này ra đúng 4 nhóm, mỗi ly 8 lựa chọn.
  2. `form_applier.visible_group_headings` + `heading_group_above`: trong `match_screen_rows`, tiêu đề nhóm nhìn thấy phía trên hàng trên màn thật quyết định nhóm của hàng (tiêu đề hai nhóm dùng chung thì bỏ qua).
  3. `form_memory.radio_shows_empty`: lựa chọn đã ghi "đã tick" mà radio của hàng đọc rõ `unchecked` dưới đúng tiêu đề nhóm, không phải ngay sau cú bấm → huỷ `verified`/`tapped` (chỉ radio).
  4. `form_memory._form_row_direction`: nhóm đang hiện một phần mà hàng của lựa chọn không có → so thứ tự hàng trong nhóm, ra "swipe up/down"; câu bàn giao sau khi tự áp không còn nói "on screen" và nhắc chỉ bấm dưới đúng tiêu đề nhóm.
- **Test:** fixture ảnh thật `tests/fixtures/form_stitcher/21687d99.json` (13 màn dựng lại từ ảnh, kiểm không có thông tin cá nhân) + `ground_truth.json` (4 nhóm, 8/8/8); `test_visible_heading_overrides_a_twin_group_screen_match` (`test_flash_form_applier.py`); `test_flash_form_twin_cup_tick.py` (3 test). Hồi quy: **1570 passed, 1 skipped**. Chưa chạy lại trên máy thật.
- **Bài học chung:** khi nhiều nhóm có cùng danh sách tên, tên lựa chọn không định vị được; tiêu đề nhóm thì có. Mép màn là nơi OCR đọc rác: đừng để nó phủ quyết phép đo độ cuộn. "Đã xong" ghi từ một cú bấm phải bị huỷ được khi màn sau cho thấy ngược lại.

### [L-218] Thông báo nổi kính mờ của app khác che hàng phím tắt, bộ dò không bắt được vì video quảng cáo giữa trang đang chạy → AI bấm "Đi Ăn Nhà Hàng" thay "Đồ ăn" (Grab `16f0c81f`) — ĐÃ SỬA (20/12)
- **Triệu chứng:** turn 4 AI bấm "Đồ ăn" ([110, 216]); kiểm đích L-181 chặn đúng ("Not sent: the target … changed on the live screen"). Màn gửi lại cho AI không báo có thông báo nào, chữ "Đồ ăn" cũng mất (SVG gộp vùng 0..686 thành một ô `IMG`), nên AI bấm mục gần nghĩa "Đi Ăn Nhà Hàng". Ảnh thật: thông báo MoMo dạng kính mờ (nền xám trong, thấy icon phía sau) che header xanh và hàng icon.
- **Nguyên nhân gốc:**
  1. `banner_by_diff` đòi phần màn ngoài thông báo gần như đứng yên (≤ 1% ô đổi), nhưng video quảng cáo giữa trang đổi khung (6,6% ô) → coi là trang đổi, bỏ.
  2. Khi tách khối thông báo, `card_in` lấy theo màu trội trong vùng: header xanh đậm không đổi có màu gần màu thông báo nên dính vào, ra khối full-width (0..1280) → không phải thẻ nổi.
  3. Câu báo chặn L-181 bảo AI "tìm đích trên màn mới và bấm ở đó"; khi đích không còn thấy, câu này đẩy AI chọn mục khác thay thế.
  (Chẩn đoán ban đầu "Grab vẽ lại hàng dịch vụ" là sai: đã đoán từ SVG mà không mở ảnh trong `traces/images/`.)
- **Cách sửa:**
  1. `overlay_banner._far_changes_only`: phần đổi ngoài thông báo được bỏ qua khi nó nằm xa phía dưới, cách một dải không đổi `QUIET_BELOW` = 0,08·H ngay dưới thông báo, và chiếm ≤ `FAR_CHANGED` = 15% ô (video/carousel). Cuộn hay chuyển trang thì dải ngay dưới cũng đổi → vẫn bỏ.
  2. `overlay_banner.changed_card`: khối thông báo lấy từ **pixel vừa đổi** có màu trội, không lấy cả vùng cùng màu không đổi (header). Ra đúng (47, 176, 1233, 589); `card_in` giữ làm dự phòng.
  3. `commitment_gate.TargetMovedError`: thêm "nếu món định bấm không có trên màn hiện tại thì đừng bấm món khác thay thế: có thể đang vẽ / bị che (`wait_for_screen_change`) hoặc ở chỗ khác trên trang"; "popup, ad or notification".
- **Kiểm chứng:** chạy bộ dò cũ và mới trên 1492 cặp ảnh liên tiếp gần nhất trong `traces/images/`: chỉ đúng 1 cặp đổi kết quả, chính ca này (không có ca bắt nhầm mới).
- **Test:** ảnh thật `tests/fixtures/heads_up_translucent_{before,after}.jpg` (màn chủ + thông báo khuyến mãi, không có thông tin cá nhân); `test_translucent_heads_up_over_a_header_is_found_while_a_video_plays_mid_page`, `test_a_banner_is_found_while_a_video_far_below_changes_but_not_when_the_page_moves_under_it` (`tests/unit/mcp/test_overlay_banner.py`; cả hai fail khi chưa sửa). Hồi quy: **1568 passed, 5 skipped**.
- **Phần 2 — SVG nuốt chữ (ĐÃ SỬA 21/12):** OCR đọc đủ "Đồ ăn", "Ô tô", "Quan tâm"…; bộ dò ảnh nhận vùng header + thông báo (0,142,910,370) là ảnh, rồi `photo_grow.grow_photos` nới nó tới (0,0,1274,686) theo vùng ô "bận" và **xoá mọi chữ trong phần mới nới** (coi là chữ in trên ảnh). Sửa (`benchmarks/img_to_svg/photo_grow.py`): `_ring_flat` = tỉ lệ vòng quanh dòng chữ gần một màu. (1) Phần sắp nới chứa ≥ `UI_TEXT_LINES`=3 dòng có vòng ≥ `UI_TEXT_FLAT`=0,7 → là giao diện, không nới. (2) Khi nới, chữ có vòng ≥ `KEEP_TEXT_FLAT`=0,9 (toast, chip, ô tìm kiếm, đồng hồ) không bị xoá. **Kiểm chứng A/B** (cũ và mới trên cùng đầu vào, 806 màn thật gồm 400 màn holdout): 20 màn khác; 18 tốt hơn (toast "Đã mở…", ô tìm kiếm header, thanh dịch trang Chrome, thông báo VinaPhone/MoMo, chip dưới ảnh bìa không còn bị xoá); 2 màn (cùng một quán) là đánh đổi: ảnh bìa không còn được nới nên thêm chữ in trên ảnh ("119K", "CHA") — vòng quanh chữ in trên mảng ảnh phẳng không tách được khỏi chữ giao diện. Golden SVG 152/152 như mốc. Test: `tests/unit/mcp/test_svg_photo_grow_ui_text.py` (3 test, ảnh `svg_regression/grab_home_translucent_heads_up.jpg`, `grab_home_header_search.jpg`; test ca MoMo fail khi chưa sửa). Hồi quy: **1571 passed, 5 skipped**.
- **Bài học chung:** chẩn đoán màn hình phải mở ảnh thật (`traces/images/<hash>.jpg`), không đoán từ SVG. "Phần còn lại của màn đứng yên" không đúng trên trang có nội dung tự chạy: kiểm dải ngay sát vùng đổi, không kiểm cả màn.

### [L-219] Chốt "hàng gợi ý thiếu chữ đã gõ" tốn 1 lượt AI khi trên màn có sẵn hàng đúng tên, và chặn cả khi không có hàng nào đúng (Grab `4a244be7`) — ĐÃ SỬA (21/12)
- **Triệu chứng:** bước 8, AI gõ "trà sữa maycha" rồi bấm [10] "Trà Sữa Matcha"; chốt `query_drift_tap` (L-176) chặn và bảo AI tự tìm hàng khác, dù hàng "Trà Sữa Maycha" nằm ngay trên. Mất thêm 1 lượt AI (~18 s), AI chọn "Tìm kiếm … trong Nhà hàng" thay vì hàng gợi ý.
- **Nguyên nhân gốc:** chốt chỉ nhìn hàng được bấm, không nhìn các hàng khác trên màn: không biết có hàng đúng để chỉ ra, cũng không biết khi nào không có hàng nào đúng (khi đó chặn chỉ tốn lượt).
- **Cách sửa:** `typed_field_guard.query_drift_verdict` nhận `other_rows` (chữ của mọi hàng trên màn, `TapGuardsMixin._row_text_from`). (1) Không hàng nào chứa đủ chữ đã gõ → cho bấm. (2) Đúng 1 hàng đọc đúng cả câu đã gõ (bỏ dấu cách) → hệ thống dời cú bấm sang hàng đó (`args["target"]`), kết quả trả AI có dòng "System moved your tap … to [N] …", không tốn lượt AI. (3) Còn lại → chặn 1 lần, nêu tên các hàng chứa đủ chữ. Dời cú bấm chỉ xảy ra khi còn ô tìm kiếm giữ câu đã gõ trên màn (hàng gợi ý, không phải nút cam kết); các chốt phía sau vẫn kiểm đích mới.
- **Test:** `tests/unit/agents/test_flash_typed_field_guard.py`: `test_suggestion_that_drops_a_typed_word_moves_to_the_one_exact_row` (bố cục thật của bước 8), `..._is_refused_once_when_several_rows_hold_the_query`, `test_suggestion_is_not_refused_when_no_row_holds_the_typed_query`. Hồi quy: **1577 passed, 1 skipped**.
- **Bài học chung:** chốt chặn một cú bấm phải nhìn cả màn: nếu có đích đúng duy nhất thì tự sửa, nếu không có đích nào tốt hơn thì đừng chặn.

### [L-220] Form địa chỉ: AI bấm "Xác nhận" qua form chưa trả lời, thẻ hỏi thiếu ô nhập (hiện "g1"), và không biết ô bắt buộc đang báo lỗi đỏ (Grab `4a244be7`) — ĐÃ SỬA (21/12)
- **Triệu chứng:** (1) bước 61–62: màn "Chi tiết địa chỉ" có nhóm radio "Hướng dẫn giao đơn *" chưa chọn, AI vẫn bấm "Xác nhận địa chỉ" vì câu "Đi tiếp" (L-184) bảo "tap [10] now". (2) Bước 68: thẻ hỏi do form probe dựng có nhóm không tên (giao diện hiện mã `g1`), không có ô "Thông tin khác *", ô ghi chú lại lấy thẻ mờ "Giao gián tiếp". (3) Bước 69–70: người dùng chọn "Khác" và để trống ô "Thêm hướng dẫn… *"; app hiện dòng đỏ "Vui lòng cho tài xế biết họ cần giao đơn đến đâu", AI chỉ nhận "New: …" rồi "(no visible change)", bấm lại 3 lần và báo xong.
- **Nguyên nhân gốc:**
  1. Ô nhập nhiều dòng (khung cao 375 px, gợi ý nhạt 2 dòng + bộ đếm "0/255") không được nhận là ô nhập: `find_input_fields` chỉ nhận khung ≤ 80 dp và 1 dòng chữ. L-209 chỉ gắn `error` cho dòng đỏ nằm ngay dưới một ô/nhóm đã nhận ra → dòng đỏ thành chữ thường (màu `#af4a3c` vẫn được `is_error_hex` nhận là đỏ).
  2. Kết quả cú bấm chỉ báo lỗi qua `el["error"]` của cây XML; ở chế độ SVG (chỉ có `data_state="error"`) không bao giờ có. Không có tín hiệu "bấm nút mà trang không chuyển, có câu mới dưới ô" nào.
  3. OCR làm rơi dấu `*` đỏ ("Thông tin khác", "Hướng dẫn giao đơn", "Thêm hướng dẫn…"): khung chữ kết thúc trước dấu, `fix_required_marks` chỉ sửa ca dấu bị đọc thành 1 ký tự lẻ. **Không sửa trong lần này** (xem "Đã thử, bỏ").
  4. `stop_point_guard.go_on_text` ra lệnh bấm nút kế tiếp, không nhìn form trên màn.
  5. Thẻ form chỉ có 1 ô ghi chú dò bằng hình (`find_note_box` lấy khung trống thấp nhất, kể cả thẻ mờ có ảnh), không đưa các ô nhập SVG đã nhận vào `text_fields`; nhóm không tiêu đề hiện `grp.id`.
- **Cách sửa:**
  1. `vision/input_fields.multiline_field_boxes`: khung chưa đánh số, rộng ≥ 0,6 W, cao > 80 dp và ≤ 0,3 H, nền trung tính, bên trong chỉ có chữ nhạt (`_ink_contrast` < 160) bắt đầu ở góc trên-trái, tối đa 1 bộ đếm `n/N` ở góc dưới-phải → ô nhập (`editable`, `empty`), tên = nhãn ngay trên. L-209 tự gắn `error` cho ô và dòng đỏ.
  2. `flash/form_errors.tap_form_error_note` (gọi trong `history_context.enrich_tool_outcome`): cùng màn, có dòng `error` mới (hoặc còn lỗi mà cú bấm không đổi gì) → " Form error on screen: '…' under [N] '…' (empty) … ask the user …". Không có dòng đỏ nhưng bấm một nút (`block`) làm hiện câu ≥ 4 từ ngay dưới ô/nhóm → "most likely the form rejecting".
  3. `flash/required_field_guard` (`RequiredFieldGuardMixin`): bấm nút đáy (block, đỉnh ≥ 0,8 H, rộng ≥ 0,45 W) khi `open_required_items` thấy ô/nhóm `error` hoặc dãy radio chưa chọn → chặn 1 lần, bảo hỏi người dùng (`text_fields`). Không dựa vào dấu `*` (OCR hay làm rơi); ô trống bắt buộc do app tự báo lỗi khi bấm.
  4. `go_on_text(..., open_items)` và dòng ghi chú "Go on": còn mục thiếu thì "hỏi người dùng trước, rồi mới bấm".
  5. Thẻ form: `form_extras.find_text_boxes` + `merge_text_fields` đưa mọi ô nhập trống của các màn probe vào `text_fields` (kèm `required`); `find_note_box` bỏ khung có ảnh/icon cao ≥ 1/3 khung (thẻ mờ), gợi ý ô ghi chú lấy dòng nhạt bên trong; giao diện hiện "Tùy chọn khác" thay mã nhóm.
- **Test:** ảnh thật `tests/fixtures/svg_regression/grab_address_multiline_field_error.jpg` (form, không có thông tin cá nhân) + `grab_address_error_form.jpg` có sẵn: `test_real_multiline_field_is_a_field_and_the_red_line_under_it_is_an_error`, `test_multiline_field_needs_a_pale_hint_at_its_top_left` (`tests/unit/mcp/test_svg_form_fields.py`); `tests/unit/agents/test_flash_form_errors.py` (7 test: lỗi sau cú bấm, tín hiệu nhân quả, mục bắt buộc, chốt nút đáy, câu "Đi tiếp", runner, thẻ có ô "Thông tin khác"). Hồi quy **1582 passed, 5 skipped**; golden `img_to_svg` **134 passed**. A/B 400 ảnh ngẫu nhiên trong `traces/images` (379 màn khác nhau sau khi gộp ảnh gần trùng): ô nhập nhiều dòng chỉ nhận trên 2 màn, đều là ô "Thêm hướng dẫn…" thật.
- **Đã thử, bỏ:** đo dấu `*` OCR làm rơi ngay sau khung chữ (`trailing_mark(beyond=True)`). Bắt đúng "Thông tin khác *", "Delivery instructions *"… nhưng A/B ra bắt nhầm toast "… pasted from your clipboard" (góc icon), "Giao hàng ⌄", "FLASH SALE >"; sau 2 vòng siết vẫn chưa đủ tin cậy → người dùng chọn để sau, đã hoàn nguyên `required_mark.py`.
- **Bài học chung:** một quy ước nhận diện (chữ đỏ = lỗi) phụ thuộc vào cả chuỗi nhận diện phía trước (ô nhập); cần ít nhất một tín hiệu độc lập (nhân quả sau cú bấm) để không mất lỗi khi một mắt xích hỏng. Câu hệ thống ra lệnh "bấm X ngay" phải kiểm form trên màn trước.

### [L-221] Người dùng chọn "Đi tiếp" mà AI vẫn báo xong, hệ thống hỏi lại cùng nút, rồi run kết thúc "failed" trước điểm dừng (Grab `900accb5`) — ĐÃ SỬA (21/12)
- **Triệu chứng:** ở màn giỏ hàng ("Tổng cộng 239.000đ"), AI báo xong 3 vòng (13 lần `report_task_status`). Mỗi vòng bị từ chối theo thứ tự: "còn nội dung bên dưới", "thiếu mục PHẢI LÀM 'User pick…'", "người dùng muốn đi tiếp, bấm 'Kiểm tra địa chỉ'". Người dùng đã chọn "Đi tiếp" trên thẻ L-184, vậy mà khi AI bấm "Kiểm tra địa chỉ" lại hiện thẻ thứ hai "Chốt an toàn chưa chắc… Cho bấm lần này?". Sang màn "Chi tiết địa chỉ", AI báo xong 1 lần, bị từ chối 1 lần, và lần kế tiếp thì run kết thúc **failed** ("Completion check failed after repeated unverified reports").
- **Nguyên nhân gốc:**
  1. `runner._check_completion_verification`: bộ đếm `_completion_check_refusals` không bao giờ reset, nên các lần từ chối ở màn giỏ hàng cộng dồn sang màn mới. Lần báo sai đầu tiên ở màn địa chỉ đã vượt ngưỡng 3, run bị chốt failed thay vì được nhắc đi tiếp.
  2. Sau "Đi tiếp", hệ thống chỉ nhắc AI bấm nút kế tiếp. AI (Qwen) vẫn báo xong thêm 2 lần rồi mới bấm.
  3. Thẻ "Đi tiếp" chỉ hiện khi bộ thẩm định đánh giá nút kế tiếp là `safe`. Nhưng lúc AI bấm, chốt cam kết lại thẩm định lần nữa, ra `unsure`, và hỏi người dùng lần hai cho cùng một câu trả lời.
- **Cách sửa:**
  1. Bộ đếm từ chối báo xong tính theo màn: khi `screen_keys` khác màn trước (`stop_point_guard.same_screen`) thì đặt lại về 0.
  2. `stop_point_guard._tap_go_on`: người dùng chọn "Đi tiếp" và form trên màn không còn mục thiếu → hệ thống tự bấm nút kế tiếp (`_system_click`, cùng đường với bộ áp form). Câu trả về là `go_on_tapped_text` ("the system tapped [N] '…' for you…"). Dòng ghi chú ghim đổi thành "the system already tapped…; keep going". Nếu bấm lỗi thì quay về câu cũ "tap [N] now". Sau cú bấm, runner chụp lại màn hình (`_reobserve_after_resume`, cờ `_stop_point_tapped`), vì `_system_click` chạy `skip_observe=True` và nhánh này trước đó trả về ảnh + SVG của màn cũ cho lượt sau (lỗi tìm ra khi review).
  3. `commitment_gate._go_on_approved`: kết quả `unsure` trên đúng nút người dùng vừa chọn "Đi tiếp", cùng trang (chung ≥ 50% chữ, chịu cuộn nhẹ) → cho bấm, không hiện thẻ thứ hai. Kết quả `forbid` và các nút khác vẫn hỏi như cũ.
- **Ghi chú người dùng:** chữ trong ô "Ghi chú" của thẻ form (ví dụ "dừng lại đi") chỉ được gõ vào ô ghi chú của app. Nó không phải lệnh cho agent và không làm run dừng.
- **Test:** `test_go_on_is_tapped_by_the_system_and_not_asked_again_by_the_safety_check`, `test_go_on_tap_failure_falls_back_to_telling_the_model`, `test_completion_refusals_are_counted_per_screen`, `test_runner_reads_the_new_screen_after_the_system_go_on_tap` (`tests/unit/agents/test_flash_form_safety_and_extras.py`). Hồi quy **1590 passed, 1 skipped**.
- **Bài học chung:** một câu trả lời của người dùng phải được thực hiện đúng 1 lần, không hỏi lại qua một chốt khác. Bộ đếm "lặp lại" phải gắn với trạng thái (màn hình), không cộng dồn cả run.

### [L-222] Yêu cầu mới bắt đầu ở trang cũ, và AI đi vòng "Giao hàng → hộp thoại → quay lại" 4 lần (Grab `22d349df`) — ĐÃ SỬA (21/12; chốt ngõ cụt đang ở chế độ chỉ ghi log)
- **Triệu chứng:** `manage_app launch` chỉ đưa Grab lên trước, nên run mở ra đúng trang quán còn lại từ run trước. Trên trang quán, AI bấm "Chi tiết", bấm "Giao hàng", gặp hộp thoại "Quán này hiện chỉ cung cấp lựa chọn Giao…", đóng nó (lúc bằng "Đã hiểu", lúc bằng Back) rồi lại bấm "Giao hàng". Vòng này lặp 4 lần, `loop_guard` chỉ cảnh báo 1 lần, và người dùng phải tự dừng run.
- **Nguyên nhân gốc:**
  1. Lệnh launch chỉ đưa app lên trước, không tắt app; không có lệnh nào dừng rồi mở lại app ở trang chủ.
  2. `loop_guard` khóa theo chữ ký "màn + thao tác + thao tác trước đó". Cách quay về đổi giữa các vòng ("Đã hiểu" ↔ Back), nên chữ ký không lặp đúng. Màn quay về lần đầu cũng lệch 1 nhãn tải chậm ("Bình Trưng") so với màn xuất phát.
- **Cách sửa:**
  1. `actuators/adb.manage_app("restart")`: force-stop rồi launch. `flash/fresh_start.py` (`FreshStartMixin`) đổi lần `manage_app(launch)` đầu tiên của run thành `restart`; các lần launch sau giữ nguyên. Cấu hình `flash.fresh_start_app` (mặc định bật). Mô tả tool cho model không đổi.
  2. `flash/navigation_memory.py`: khóa một "đường đi" theo màn xuất phát + thao tác đầu tiên (click/long_press). Đường được tính khi run quay về màn đó mà màn không đổi gì, và cách quay về không quan trọng. So màn bằng chữ + trạng thái điều khiển trong SVG, có 3 mức:
     - `exact`: giống hệt.
     - `sure`: cùng trạng thái, lệch ≤ 2 nhãn và ≤ 15%, nhãn lệch không có chữ số.
     - `near`: Jaccard ≥ 0,7.
     Các trường hợp không tính là đường: thao tác đóng một đường không mở đường mới; đường có `input_text` hoặc `ask_user_choice` là có làm việc; đã về màn xuất phát từ trước thì không đếm lại.
  3. `flash/dead_end_guard.py` (`DeadEndGuardMixin`), cấu hình `flash.dead_end_guard` gồm `off` / `shadow` (mặc định) / `warn` / `block`:
     - `shadow`: chỉ ghi `dead_end.jsonl` trong thư mục trace.
     - `warn`: khi đóng một đường `exact`/`sure`, kết quả cú bấm kèm "Route note… Other ways: …". Chỉ liệt kê hướng có thật trên màn: cuộn, tab khác, ô nhập `[n]`.
     - `block`: thêm việc chặn 1 lần cùng thao tác đầu tiên trên cùng màn, sau 2 đường đều khớp chắc chắn. Mức `near` chỉ được ghi log.
- **Chạy lại offline** (`benchmarks/navigation/replay_dead_end.py`, 146 run / 1310 thao tác của AI trong `traces/data_engine.db`):
  - Chặn: **1 lần**, đúng (`22d349df` bước 9, lần "Giao hàng" thứ 3).
  - Nhắc (`exact`/`sure`): 9 lần trên 5 run. 8 lần là vòng thừa thật: 3 lần ở `22d349df`; `10ffc5dd` xoá ô tìm rồi bấm lại cùng gợi ý, và bấm "Tìm" rồi Back; `4f5f3bff` bấm mở/đóng cùng báo thức 2 lần; `091abac1`. 1 lần là nhắc thừa: `020d63ce`, mục tiêu chính là chuyển tab rồi quay về; câu nhắc viết trung tính ("If that is not what the task needs…").
  - Run form `900accb5` (21 thao tác): không nhắc, không chặn.
  - Lần chạy thử đầu còn bắt nhầm danh bạ "lưu xong về danh sách" (`e2eb8a81`) và một vòng đếm trùng sau khi vuốt. Đã sửa bằng luật "có gõ chữ/hỏi người dùng thì không tính" và "đã về từ trước thì không đếm lại".
- **Test:** `tests/unit/agents/test_flash_fresh_start.py` (2), `tests/unit/agents/test_flash_dead_end_guard.py` (5, dùng SVG thật của `22d349df` trong `tests/fixtures/navigation/run_22d349df_route_loop.json`, số điện thoại đã che). Hồi quy **1597 passed, 1 skipped**.
- **Sửa sau review (21/12):**
  - *Gợi ý hướng khác chỉ theo bằng chứng:* trước đây câu nhắc luôn có "scroll the page" và "another tab or control" kể cả trên hộp thoại không cuộn được, AI có thể chuyển sang vuốt lặp. Giờ chỉ gợi ý cuộn khi một lần vuốt trước trên cùng màn đã làm màn đổi (`NavigationMemory.scrolls`), hoặc ảnh có nội dung bị cắt ở mép dưới (`svg_scrollable`); vuốt rồi mà màn không đổi thì ghi "đã thử cuộn" vào "Already tried". Bỏ gợi ý tab (SVG không có loại phần tử tab). Không còn hướng nào thì gợi ý quay lại màn trước.
  - *Nút cùng nhãn trên nhiều hàng là nhiều đường:* khóa đường cũ là `click:<nhãn>`, nên 3 nút "Chi tiết" của 3 món bị gộp làm một và món thứ 3 sẽ bị chặn nhầm. `route_key` ghép thêm chữ gần nhất cùng hàng (hoặc ngay phía trên, hoặc vị trí làm tròn) khi nhãn trùng với phần tử khác hoặc chỉ là icon.
  - *Chặn 1 lần thật sự là 1 lần:* ghi nhớ "đã chặn" trước dùng `hash(chữ của màn)`, lệch 1 nhãn OCR là chặn thêm lần nữa. Giờ so bằng `match_level` (`exact`/`sure`) như khi nhận đường. Đồng hồ/đếm ngược (`12:30`, `02:31:05`) đọc thành một ký hiệu chung nên không làm màn thành "màn mới".
  - *Log thao tác ngay sau câu nhắc/chặn* (`after_note`, ghi cả ở `shadow`): AI đổi đường hay lặp lại, để so `shadow` với `warn`.
  - Test thêm 6 (`test_flash_dead_end_guard.py`, tổng 11). Chạy lại offline 146 run: vẫn chặn 1 (đúng, `22d349df` bước 9), nhắc 9. Hồi quy **1599 passed, 5 skipped**.
- **Bài học chung:** khóa một vòng lặp theo điểm xuất phát và kết quả, không theo cả chuỗi thao tác, vì model nhỏ hay đổi bước giữa mà vẫn lặp cùng một sai lầm. Bật một chốt mới ở chế độ chỉ ghi log trước, rồi đếm đúng/sai trên run thật.


### [L-223] Phản ứng sau cảnh báo, giờ đã chọn và nút trùng nhãn (21/12/2026)

- **Triệu chứng:** chế độ `warn` ghi phản ứng sau `block`. Giờ vừa đổi vẫn khớp `exact`. Hai hàng có cùng thuộc tính phụ dùng chung khóa nút.
- **Nguyên nhân:** quyết định dự kiến ghi đè cảnh báo đang chờ, mọi chuỗi giờ đều bị thay thế, nhãn gần nhất có thể lặp ở nhiều hàng.
- **Sửa:** ghi lựa chọn đầu lượt trước các guard, thêm `delivered` cho `after_note`, chỉ theo dõi chặn khi thực sự từ chối. Replay dừng khi đường đi phân nhánh. Chỉ chuẩn hóa giờ có dấu hiệu thanh trạng thái hoặc timer. Chọn nhãn riêng cùng hàng, loại khóa mơ hồ khỏi số vòng đủ điều kiện chặn.
- **Hồi quy:** `test_warn_and_shadow_keep_both_warning_responses`, `test_block_logs_attempt_before_refusal_then_waits_for_next_choice`, `test_selected_time_preserves_progress`, `test_shared_attribute_does_not_merge_rows`.

### [L-224] Một run đặt combo bị 3 lần chặn oan và báo xong sai (Grab `37370bba`, 21/12/2026)

- **Triệu chứng:** (1) hệ thống đã tự gõ ghi chú vào ô "Thêm lưu ý cho quán" nhưng vẫn báo "còn phải gõ ghi chú" và chặn nút "Thêm vào giỏ hàng"; (2) AI gõ lại ghi chú nhắm vào chính nút "Thêm vào giỏ hàng" (lệnh gõ bấm vào nút trước); (3) AI bấm thanh "Giỏ hàng • 2 món" bị chặn 2 lần "the user already chose 'COMBO 3 LY…', not 'Giỏ hàng 2 m nón'"; (4) AI báo xong "đã tới giỏ hàng" khi còn ở menu và được nhận; (5) trước khi dò form, hệ thống vuốt lên trên trang món để "bù" lần AI cuộn trang menu (chốt màn-đã-đổi chặn kịp; giao diện hiện "Swiping Screen (UP) – Failed" ở bước 4).
- **Nguyên nhân gốc:** (1) kiểm ghi chú đòi khớp từng ký tự; OCR đọc "…hết hàng r|" thành "…hết hàng" vì con trỏ dính chữ cuối. (2) không có chốt nào chặn `input_text` vào nút. (3) bộ đọc danh sách món lấy chữ trên thanh giỏ hàng ghim đáy làm tên món thứ 5. (4) giám khảo an toàn hết giờ (15 s) → "unsure" → chốt điểm dừng coi như chấp nhận báo xong. (5) bộ đếm "AI đã cuộn" không gắn với màn nó cuộn.
- **Sửa:** (1) `form_extras.note_seen`: so không dấu, không khoảng trắng, cho thiếu tối đa 2 ký tự (10%) ở cuối; chốt ghi chú còn kiểm chữ trên màn hiện tại. (2) `typed_field_guard.typing_target_note`: chặn `input_text` vào ô chọn/công tắc/icon hoặc nút rộng ghim đáy (chỉ ca chắc chắn; khối chưa rõ như thanh tìm kiếm không chặn). (3) `svg_observation.pinned_bottom_bars` gắn cờ `pinned_bar` cho chữ in trên thanh hành động ghim đáy; `svg_comparable_items` bỏ các chữ đó; chốt món bỏ qua cú bấm vào thanh này. (4) giám khảo "unsure" vẫn hiện thẻ "Đi tiếp / Dừng ở đây" nhưng hệ thống không tự bấm; chỉ "forbid" mới chấp nhận báo xong. (5) lưu chữ ký màn lúc AI cuộn (`_own_scroll_keys`); form probe chỉ vuốt bù khi vẫn là màn đó.
- **Test:** `tests/unit/agents/test_flash_run_37370bba.py` (5, 2 ảnh thật `grab_menu_basket_bar.jpg`, `grab_note_typed_cursor.jpg`), `test_flash_form_probe_top.py::test_probe_does_not_undo_scrolls_made_on_another_page`. Hồi quy **1613 passed, 1 skipped**.


### [L-225] Đọc sai ghi chú, cuộn bù qua trang, chặn chồng và hết giờ khi form còn tiến triển (21/12/2026)

- **Triệu chứng.** Nhận hai số tầng khác nhau là cùng ghi chú, chặn nhập vào khối chưa rõ ở đáy, cộng lượt cuộn qua trang. Nhiều chốt lần lượt giữ cùng thao tác. Trace `37370bba` dừng tự áp ở 12/15 sau 151,641 giây.
- **Nguyên nhân.** So chữ toàn màn với dung sai tăng theo độ dài, suy loại nút từ vị trí, bộ đếm thiếu đối chiếu trước vuốt. Mỗi chốt có bộ đếm riêng và pha áp form có trần 150 giây.
- **Sửa.** Chỉ đọc trong ô ghi chú đã xác định, giữ nguyên dãy số, cho thiếu tối đa hai chữ cái cuối. Nút ghim cần nhãn đậm có nội dung, đủ tương phản. So trang trước vuốt với trang sau lần vuốt trước. Ba chốt suy đoán dùng chung một lần tạm dừng cho cùng thao tác trên cùng trạng thái. Giữ bảo vệ lựa chọn rõ ràng, màn đã dịch và kiểm tra báo hoàn thành. Theo dõi vị trí tốt nhất trên bản đồ, mục tiêu mới và tick có bằng chứng. Bàn giao khi không tiến triển 30 giây hoặc chạm 600 giây.
- **Hồi quy.** `test_numeric_and_truncated_notes`, `test_allow_uncertain_bottom_fields_but_protect_real_step_80_button` (ảnh thật `form_bottom_action_37370bba.jpg`), `test_page_transition_then_scroll_only_undoes_the_new_page`, `test_guards_share_a_pause_but_cannot_release_user_conflicts_or_old_targets`, `test_long_form_new_best_distance_extends_idle_window_but_oscillation_does_not`, `test_form_probe_writes_trace_snapshots_and_guard_telemetry`.

### [L-260] Các chốt tự bấm gây lặp lẫn nhau, "Đi tiếp" dùng nhầm sang trang khác, ẩn nhầm nhóm cùng lựa chọn (22/12/2026)

- **Triệu chứng.** Rà lại L-259 và run `2755d873`. (1) Bộ nhớ đường đi (L-222) không thấy cú bấm của hệ thống, nhắc AI rằng "Oreo Mint" là đường sai trong khi hệ thống mở quán. (2) Sau câu trả lời của người dùng, sau khi danh sách đổi, hoặc sau chuyến đi dài hơn 8 bước, lần vào lại trang bị tính là một đường xuất phát từ chính trang đó và nút "Quay lại" bị đổ lỗi. (3) Quyền "Đi tiếp" nhớ theo tên nút: trang khác có nút cùng tên bị tự bấm, kể cả khi AI kiểm nói đó là nút cuối. (4) Nhóm mới có cùng lựa chọn (Có/Không) với nhóm đã trả lời bị ẩn khỏi thẻ. (5) Lần chặn ảnh nhớ theo index, màn khác cùng index thì bỏ qua.
- **Nguyên nhân.** Mỗi chốt được test riêng trên một màn. (3)–(5) do L-259 nhớ theo tên hoặc index mà không kèm ngữ cảnh. (2) `record` chỉ biết đường quay về khi nhận ra màn xuất phát.
- **Sửa.** `navigation_memory`: mỗi thao tác có nguồn; `entries` nhớ trang được mở từ đâu, vào lại bằng đường cũ thì không phải quay về. `dead_end_guard._note_system_tap` ghi cú bấm của hệ thống ở mọi chế độ, `_led_back_before` chặn hệ thống tự bấm lại sau một lần quay về; lời nhắc chỉ nói về cú bấm của AI. `_apply_pick_selection(source=...)`: kiểm sau khi cuộn, mục người dùng chọn thì luôn mở. `goal_pick`: đường đã quay về thì hiện thẻ. `go_on_consent.GoOnConsent`: quyền "Đi tiếp" chỉ để hoàn tất bước người dùng đã đồng ý. Mốc so là màn lúc đồng ý, không dời theo từng cú bấm; cùng bước khi tiêu đề khớp và còn ≥ 40% chữ (không có tiêu đề: ≥ 60%), không tính tên nút; đọc lại màn sau khi người dùng trả lời mà khác bước thì không bấm. Chỉ tự bấm lại khi app đã giữ người dùng ở bước đó (báo lỗi, nút mờ, focus vào ô, hiện ô mới, còn mục bắt buộc) và màn đã đổi từ lúc đó, tối đa 3 cú; sang trang khác thì hết quyền. Trang mở ra trống (chỉ có thanh trên, không có ảnh) không tính là đã mở: hệ thống mở lại 1 lần rồi hỏi. Hai kết luận trái nhau thì hỏi người dùng, nhóm chưa hỏi thì chưa bấm. `form_card_trim._same_title`: khớp tiêu đề (chịu lỗi OCR "dẫn"/"oan") và dấu tick của chính nhóm. Thao tác thay thế được ghi tên chốt vào `turns.jsonl`.
- **Hồi quy.** `test_flash_guard_chains.py` (38 ca, `flash_phone.py`: chốt thật, điện thoại/AI/người dùng giả; có ca ngoài mua hàng: thư mục); 16 ca đỏ trên code trước L-260, 11 ca đỏ trên bản L-260 đầu (quyền trôi A → B → C, màn đổi khi thẻ đang mở, trang trống). Phát lại vòng thật step 22–47. 147 run cũ qua bộ nhớ cũ và mới: không đổi quyết định nào.
- **Còn lại.** Chưa chạy lại trên máy thật. Hai bước cùng tiêu đề, giống phần lớn chữ, mà bước sau vừa mở đã báo lỗi thì vẫn có thể bị coi là một bước; chốt cam kết vẫn kiểm từng cú bấm.

### [L-259] Hệ thống tự mở lại trang quán 5 lần, thẻ hỏi thừa sau khi app báo lỗi form, vuốt tiếp khi đã hết trang (22/12/2026)

- **Triệu chứng (Grab `2755d873`).** (1) Người dùng đã chọn quán; mỗi lần AI bấm món thì hệ thống chặn, cuộn lên và mở lại thẻ quán (trang đánh giá), 5 lần ở step 23–45. (2) AI bấm ảnh món, bị trả lời "'Oreo Mint' là [1]" (chữ in trên banner), hai lần vì đổi cách gọi, rồi bấm vào banner. (3) Hệ thống tự bấm "Xác nhận địa chỉ" sau thẻ "Đi tiếp", app báo thiếu một ô nhưng không ai hỏi ô đó; AI bịa chữ rồi hiện thẻ có cả nhóm đã trả lời và ô nhập lặp lại thành một lựa chọn để tick. (4) Người dùng tick lựa chọn đó: hệ thống tìm nó, vuốt 8 lần ở cuối trang (step 98–108). (5) Ô đã có "abc" của người dùng vẫn bị hỏi lại dưới tên 'abd 3/255'. (6) Thẻ "Đi tiếp" cho cùng một nút hiện 3 lần, cuối cùng run được nhận là xong ngay trước nút đó.
- **Nguyên nhân.** (1) L-258: thẻ tiêu đề của trang quán được đọc như một mục của danh sách món, khớp "trà sữa maycha" nên thành "mục yêu cầu chỉ ra". `_see_list` chỉ bỏ tiêu đề khi nó là hàng đầu, ở đây hàng đầu là "Giao hàng". (2) Chốt nhớ theo câu mô tả, không theo cú bấm. (3) `_tap_go_on` không đi qua `_ask_after_form_error` như cú bấm của AI. (4) "End of the page reached" không nằm trong các câu mà `form_applier` coi là đứng yên. (5) Ô có chữ được đọc tên theo chữ trong ô. (6) Câu trả lời "đi tiếp" chỉ nhớ theo màn; AI kiểm điểm dừng coi nút đó là nút cuối dù người dùng đã đi tiếp qua nó.
- **Sửa.** `list_memory._without_page_titles`: mục đã mở không phải là mục trên trang của chính nó, trừ khi các mục khác của danh sách cũ cùng hiện. `goal_pick`: mở một mục tối đa 1 lần, lần sau hỏi người dùng. `_mis_aimed_tap`: chặn 1 lần cho mỗi cặp phần tử, nêu tên món của ảnh (`picture_title`). `stop_point_guard`: `_error_after_go_on` hỏi đúng ô bị báo lỗi; nút đã được đồng ý thì không hỏi lại (tối đa 2 lần, chốt cam kết vẫn kiểm từng cú) và không được coi là nút cuối. `form_card_trim.py`: bỏ lựa chọn trùng tên ô nhập và nhóm đã trả lời còn tick. `form_applier` dừng ngay khi hết trang (`end_of_page`); ghi chú vẫn được gõ khi không có gì để tick. `typed_source_guard._users_text_on_screen`: ô đã có chữ của người dùng thì không gõ, không hỏi.
- **Hồi quy.** `test_flash_run_2755d873.py` (19 ca, 4 ảnh thật); các ca lỗi đỏ trên code cũ.
- **Còn lại.** Chưa chạy lại trên máy thật. Trang trắng khi mới mở quán (step 19–21): AI bấm Back rồi vào lại, vẫn là quyết định của AI.

### [L-258] Yêu cầu đã chỉ rõ một mục mà AI bấm mục khác vẫn qua; yêu cầu khớp hai chi nhánh thì không hỏi (22/12/2026)

- **Triệu chứng (dựng lại bằng hàm thật, chưa gặp trên máy).** (1) "Mở quán gần nhất" hoặc "Mở Gamma shop": AI bấm Alpha vẫn được cho qua. (2) "tìm trà sữa maycha" mà màn có hai quán trùng tên đó, hoặc một quán có tên dài hơn: cho qua, không hỏi ai. (3) Câu trả lời "yêu cầu đã chỉ rõ" được tin ngay, không cần bằng chứng.
- **Nguyên nhân.** Câu hỏi riêng về danh sách (L-254) chỉ trả lời có/không, không nêu mục nào. `goal_names` so yêu cầu với một mục, không xem mục khác trong danh sách.
- **Sửa.** `flash/goal_pick.py`: AI nêu mục, đoạn yêu cầu, nhóm được so và dòng của thẻ chứng minh. `verified_pick` kiểm: đoạn chép có thật trong lời người dùng; chỉ rõ bằng tên thì chữ khớp (tên và các dòng của thẻ) chỉ có ở một mục; bằng quy tắc thì dòng chứng minh có thật và không mục nào trong nhóm có số tốt hơn cùng đơn vị (khác đơn vị thì tin AI), hoặc đúng vị trí đầu/cuối. Không đạt thì hỏi người dùng. Bấm mục khác thì hệ thống tự mở mục đúng (`_hold_to_goal_pick`), hai lần không mở được thì hỏi. `_goal_names_only` xét cả danh sách đã cuộn qua. Danh sách do yêu cầu quyết định mà hiện mục mới thì hỏi AI lại. Quy tắc so sánh thì báo cáo phải nói rõ chỉ trong các mục đã xem.
- **Hồi quy.** `test_flash_goal_pick_l258.py` (18 ca; 14 đỏ trên code cũ). Gemini 3.1 flash-lite: 14/14 câu. Số dòng chứng minh từng bị nhầm với số mục, nên dòng được đánh chữ cái.
- **Còn lại.** Chưa thử với Qwen. AI hiểu sai quy tắc (nhỏ nhất hay lớn nhất) hoặc nêu thiếu nhóm so sánh thì code không phát hiện được. Yêu cầu là "X" mà có cả "X" và "X Pro" thì có thể hỏi thừa một lần.

### [L-257] Mục trùng tên: mở nhầm chi nhánh, mất mục chỉ khác giá, AI bấm sang mục cùng tên (22/12/2026)

- **Triệu chứng (dựng lại bằng hàm thật, chưa gặp trên máy).** (1) Hai quán cùng tên được phân biệt bằng "25 phút"/"30 phút"; cuộn lại thì số phút đổi chỗ và quán kia được mở. (2) Hai mục chỉ khác giá hoặc số sao bị gộp; ba áo đen/L, đen/M, trắng/M mất áo đen/M. (3) Màn chỉ có các chi nhánh cùng tên không được nhận là danh sách. (4) Chọn mục không có dòng riêng thì hệ thống không tìm được để bấm. (5) Đã chọn chi nhánh này mà AI tự bấm chi nhánh kia thì chốt cho qua, vì chỉ so tên. (6) Tên ngắn kèm dòng phân biệt dài không khớp lúc kiểm báo xong.
- **Nguyên nhân.** Một mục được nhận bằng một dòng khác nhau đầu tiên (L-256), không bằng cả thẻ.
- **Sửa.** `flash/twin_items.py`: `which_card` so mọi dòng của thẻ với các thẻ cùng tên. Khác ở chữ thì quyết; khác ở số chỉ dùng khi không có chữ, và mọi số phải cùng chỉ một mục; mâu thuẫn thì không bấm. Tên trên thẻ = ít dòng nhất đủ để không trùng (`shortest_mark`), phần còn lại ở `detail`. Không rõ thì hỏi một lần các mục đang thấy (`_ask_which_twin`); hai mục đọc giống hệt thì người dùng tự bấm. `_twin_tap` chặn cú bấm của AI vào mục cùng tên khác, sau 3 lần thì hỏi lại. PHẢI LÀM và bằng chứng giữ tên gốc (`_plain_name`). `svg_choice._is_choice`: các thẻ cùng tên có dòng khác nhau cũng là danh sách, mọi hàng được coi là chưa chắc nên AI chỉ ra dòng tên. `_strip_price_suffix` không cắt nửa số "1,200".
- **Hồi quy.** `test_flash_twin_items_l257.py` (21 ca; 16 đỏ trên code cũ). 61 ảnh mẫu: danh sách đọc được không đổi.
- **Còn lại.** Hai mục chỉ khác số mà các số đổi chỗ cho nhau thì không phát hiện được. Hai mục cùng tên ở hai màn khác nhau, chưa từng đứng chung một màn, vẫn là một. Mục chỉ phân biệt bằng số phút mà số đổi sau khi cuộn có thể hiện thêm một dòng thừa. Thẻ chưa hiện ảnh của từng mục.

### [L-256] Chuỗi bấm trúng nút của trang mới, chữ của thẻ gõ nhầm trang, hai quán cùng nhãn bị gộp thành một (22/12/2026)

- **Triệu chứng (dựng lại bằng hàm thật, chưa gặp trên máy).** (1) `click_sequence`: cú đầu mở trang khác, cú sau vẫn được bấm. (2) Tick một lựa chọn làm app sang trang khác có ô trùng tên: chữ của thẻ vẫn được gõ. (3) Đã gửi chữ nhưng không đọc lại được mà vẫn báo AI "đã gõ, đừng gõ lại". (4) Mọi mục trên thẻ đều đọc nhầm dòng: AI chỉ đúng tên nhưng thẻ vẫn hiện nhãn cũ. (5) Hai quán cùng có nhãn "Best seller" bị gộp trước khi hỏi AI, kể cả khi ở hai màn khác nhau; hai chi nhánh trùng tên cũng bị gộp.
- **Nguyên nhân.** (1) Mọi điểm được kiểm trên màn trước cú đầu rồi gửi trong một lệnh. (2) `_fill_card_fields` không so trang. (3) `sent` được tính như `ok`. (4) Không còn mục nào hợp lệ thì giữ thẻ cũ. (5) Bộ nhớ nhận một hàng theo chữ của dòng tiêu đề, không theo thẻ chứa nó.
- **Sửa.** (1) `mcp/checked_sequence.py`: khi có luật cấm, gửi từng cú; trước mỗi cú từ cú thứ hai, chờ màn đứng yên, so vùng nút và tỷ lệ trang đã đổi, khác thì dừng và đưa màn mới. Không có luật cấm thì giữ một lệnh như cũ (thanh điều khiển tự ẩn). (2)(3) `card_fields.py`: đọc lại màn, so với các màn của form trước khi cuộn và trước khi gõ; báo riêng "đã gửi, chưa đọc lại được"; cuộn theo bản đồ form nên không kéo quá đầu trang. (4)(5) `svg_choice.list_rows` cho mỗi thẻ một hàng kèm các dòng khác của nó; `ListMemory` nhận hàng theo tiêu đề + các dòng đó; mục trùng tên hiện kèm dòng phân biệt ("tên · dòng") và được tìm lại theo dòng đó.
- **Hồi quy.** `test_checked_sequence.py` (5 ca), `test_flash_list_rows_l256.py` (11 ca), `test_flash_card_fields.py` (5 ca).
- **Còn lại.** Mạng chậm: trang cũ đứng yên lâu hơn thời gian chờ rồi mới chuyển thì cú sau vẫn lọt. Hai mục trùng tên ở hai màn khác nhau vẫn bị coi là một. Màn chỉ có các thẻ trùng tên không được nhận là danh sách. Không có bản đồ form thì vẫn cuộn dò tới hết trang.

### [L-255] "Đi tiếp" có thể bấm trúng nút đặt hàng khi trang vừa tải xong, thẻ quán có dòng rác, ô nhập trên thẻ không được gõ ngay (22/12/2026)

- **Triệu chứng (máy thật, `5737f914`).** (1) AI báo xong khi vòng tải còn quay; nút đáy còn là nút trung gian. (2) Sau "Xem thêm", thẻ có ba dòng phí giao hàng nằm lẫn với tên quán. (3) Người dùng ghi chữ cho một ô ở đầu trang, AI bấm xác nhận khi ô còn trống, app báo lỗi. (4) Các lần tự cuộn của "Xem thêm" không có trong danh sách bước.
- **Nguyên nhân.** (1) `_tap_go_on` không truyền ảnh nên `_system_click` chụp ảnh mới sau khi người dùng trả lời và so ảnh đó với chính màn hiện tại: nút đã đổi vẫn khớp. Cú bấm còn bỏ qua giám khảo an toàn. (2) Hàng trôi nửa chừng dưới thanh ghim mất tên, dòng kế tiếp bị lấy làm tên. Khung chữ của tên chồng 11 px lên nhãn nhỏ đứng trước nên tên bị loại. (3) Chữ của ô chỉ được chuyển cho AI dưới dạng lời nhắc.
- **Sửa.** (1) Đọc lại màn trước khi xét điểm dừng và sau khi người dùng trả lời; không thấy lại đúng một nút cùng tên thì không bấm; cú bấm đi qua mọi chốt (`trusted=False`). (2) `svg_choice._unlike_the_names` so kiểu chữ với các tên khác trong cùng danh sách, không dùng từ khoá: không đậm và nhỏ hơn thì bỏ. Chỉ một dấu hiệu, hoặc cả danh sách không có tên in đậm, thì `_settle_doubtful_rows` đưa AI các dòng của từng hàng (`doubtful_rows`) để chỉ ra dòng nào là tên, hoặc không dòng nào; không trả lời thì giữ hàng. (3) `flash/card_fields.py` cuộn tới ô và gõ trước khi giao lại cho AI. (4) `_plain_swipe` ghi mỗi lần cuộn thành bước.
- **Hồi quy.** `test_flash_run_5737f914.py` (19 ca, 2 ảnh thật), đỏ trên code cũ.
- **Còn lại.** AI không trả lời hoặc không chắc thì dòng rác vẫn có thể lọt vào thẻ.

### [L-254] AI tự chọn quán rồi thêm nhầm món dù đã bị chặn, thẻ một lựa chọn bị từ chối, cú bấm vô hại bị hỏi vì Gemini hết giờ (22/12/2026)

- **Triệu chứng (máy thật, `65d68f1e`).** Ba quán trên màn, AI bấm lại lần ba thì vào quán mà không hỏi. AI có gọi thẻ nhưng chỉ đưa một quán nên bị từ chối. Trong quán, AI bấm chữ trên ảnh quảng cáo, rồi bấm "+" của một món khác món nó định. Hai cú bấm vô hại hiện thẻ "Cho bấm lần này?".
- **Nguyên nhân.** (1) Lời chặn để AI chính tự quyết có hỏi không, `GuardPolicy` cho lần gửi lại đi qua. (2) Thẻ bị kiểm số lựa chọn trước khi hệ thống bù mục đã thấy. (3) Tên món nằm dưới mép màn nên `add_control_item` trả `None`, chốt coi như không phải nút thêm món. (4) Google trả 503 sau khoảng 8 giây rồi client nghỉ thêm hơn 5 giây; một lần gọi chờ đủ 30 giây.
- **Sửa.** `flash/list_choice.py`: khi cú bấm sắp chọn một mục, một câu hỏi riêng cho biết danh sách để làm gì, yêu cầu đã chỉ rõ mục chưa, dòng nào không phải mục; hỏi một lần mỗi danh sách và mỗi chỉ dẫn mới. Cần chọn hoặc không có câu trả lời thì hệ thống tự mở thẻ (có "Xem thêm"); gửi lại không cho qua. Màn có thẻ món kèm "+" không bao giờ là "đi ngang qua". `is_nameless_add`: "+" trên ảnh mà chưa đọc được tên thì cuộn đọc tên rồi mở thẻ. `_fill_pick_args` bù thẻ một lựa chọn trước khi kiểm. `ask_twice`: gọi song song lần hai sau 6 giây, tổng giới hạn giữ nguyên, vẫn không chắc thì hỏi người dùng.
- **Hồi quy.** `test_flash_list_choice.py` (2 ảnh thật), `test_a_hanging_judge_call_is_asked_again_within_the_same_time`. Trên code cũ: gửi lại được bấm thật 2 lần, "+" không tên đi qua, giám khảo trả "unsure".
- **Bổ sung.** Chốt chỉ nhận tên và ảnh chính; bấm giá, mô tả, số sao trong thẻ hay ảnh món có tên dưới mép màn vẫn đi qua, còn mũi tên "xem tất cả" phía trên thẻ bị nhận là món. `svg_choice.card_item_at` xét cả khung thẻ (ảnh và phần bên cạnh hoặc bên dưới), `nameless_add_photo` xử lý ảnh chưa rõ tên; màn chỉ có một món cũng được hỏi. Ca hồi quy: `test_every_part_of_a_card_opens_its_item`, `test_the_arrow_of_a_section_is_not_the_item_below_it`.
- **Còn lại.** Danh sách mà bộ đọc không nhận ra thì không có câu hỏi, trừ nút "+".

### [L-253] Gửi trống thẻ form bị bắt chọn nhóm radio không bắt buộc, rồi nút đáy lại bị chặn để hỏi lại (22/12/2026)

- **Triệu chứng (review L-252).** Gửi trống thì thẻ báo "Hãy chọn ở: Đá", nhưng chọn topping mà vẫn bỏ trống "Đá" thì gửi được.
- **Nguyên nhân.** Nhánh gửi trống coi "chỉ được chọn một" là "bắt buộc chọn". Sau đó `required_field_guard` thấy nhóm radio trống nên chặn nút đáy và bảo AI hỏi lại nhóm người dùng vừa bỏ qua.
- **Sửa.** Mọi câu trả lời dùng một luật: chỉ nhóm có dấu `*` ở chính tiêu đề mới bị giữ (`_open_required_groups`). Lựa chọn của nhóm bị bỏ trống được nhớ trong `_form_options_left`, chốt nút đáy không coi là thiếu; xoá khi rời form. App tự báo lỗi thì AI vẫn được hỏi lại.
- **Test.** 3 ca đỏ trên code cũ: `test_nothing_chosen_is_refused_only_for_a_group_known_to_be_required`, `test_a_radio_group_the_user_left_empty_does_not_hold_the_submit_button`. Đối chứng: thẻ chưa hiện thì chốt vẫn giữ.

### [L-252] Gọi Gemini song song làm khoá tốt bị khoá oan, thẻ gửi được khi còn nhóm bắt buộc trống, ô khác cùng chữ xác nhận nhầm việc gõ (22/12/2026)

Review L-251. 7 ca đỏ trên code cũ (3 ca `llm.py`, 4 ca form), xanh sau khi sửa:
- **Khoá Gemini** (`services/llm.py`, `key_pool.rotate_key`). Nhiều câu dùng chung một model; câu lỗi sau đọc khoá model **đang** giữ (đã được câu trước đổi) rồi khoá nhầm nó. 7 câu cùng lúc với 1 khoá hỏng làm mất cả 7 khoá. Sửa: mỗi câu nhớ khoá lúc gửi (`sent_key`), chỉ khoá đó bị phạt; model đã được đổi sang khoá tốt thì giữ nguyên. Bộ tóm tắt bước chạy 2 câu song song trên một model nên có thể gặp trong tác vụ thật.
- **Nhóm bắt buộc** (`user_choice._open_required_groups`). Chọn một phần thì thẻ không báo nhóm còn thiếu. Sửa: nhóm có dấu `*` ở **chính tiêu đề** phải có lựa chọn. Dấu ở tiêu đề cha ("Hướng dẫn giao đơn *" trên hai cách giao) không tính cho nhóm con vì chỉ cần chọn một. OCR mất dấu `*` thì không chặn. Ô nhập đã điền chữ thì công tắc cùng tên không bắt buộc.
- **Xác nhận gõ** (`form_box_text.boxes_holding`). Ô khác đã có sẵn đúng chữ đó trước khi gõ thì không dùng cách tìm toàn màn; báo "đã gõ, chưa đọc lại được".
- **Đo cú vuốt trên máy ảo** (Cài đặt > Ứng dụng, 720x1280, 3 lần mỗi kiểu). Kiểu cũ của step 14: ngón kéo 606 px, trang trôi 719–777 px. Kiểu mới: ngón kéo 576 px, trang trôi 560–564 px, còn 4/7 dòng chung. Trang không trôi quá quãng ngón kéo (tối đa 45% màn) nên chưa thêm cuộn lùi. Máy ảo vẽ bằng CPU, quán tính không đại diện cho máy thật.
- **Hồi quy.** `tests/unit/llm/test_gemini_key_concurrency.py`, các ca L-252 trong `test_flash_run_1a916c5c.py`.
- **Chưa làm.** Chưa đo cú vuốt mới trên máy thật. `explorer/native_runner.py` còn lỗi khoá oan tương tự (khoá chung và client riêng lệch nhau) nhưng chỉ Pro gọi, Pro đã đóng băng nên không sửa; `ask_explorer` của Flash đi qua `svg_locate.py` và `services/llm.py`.

### [L-251] Thẻ form thiếu ô nhập và lấy chữ trên bản đồ làm tên nhóm, thẻ có "không điền" khi app bắt điền, vuốt quá mất quán, gõ xong vẫn bảo AI gõ lại (22/12/2026)

Run `1a916c5c` (máy thật). Các ca tái hiện đỏ trên code cũ, xanh sau khi sửa:
- **Ô nhập trống không được nhận** (`vision/input_fields.py`, `caret_mark`). Con trỏ nháy trong ô bị đọc thành icon nên ô "không trống". Sửa: bỏ qua vạch mảnh sát lề trái ô.
- **Tên nhóm sai** (`form_stitcher.py`). Chữ trên bản đồ được cộng điểm vì có chữ cùng hàng, địa chỉ bị đọc thành "tối đa 70000". Sửa: dòng đặt tên cho ô nhập ngay dưới nó được cộng điểm làm tiêu đề (`names_box`).
- **Ô nhập và công tắc thay thế nhau** (`form_either_or.py`). Vị trí không cho biết nghĩa công tắc (L-196) nên AI đọc hai tên một lần; trả lời "có" thì thẻ chỉ nhận một trong hai. AI không trả lời thì giữ như lựa chọn thường.
- **"Không thêm gì", "Giữ nguyên, không điền"** (`item_choice_guard.py`, `form_error_ask.py`, `user_choice._missing_choice`, giao diện thẻ). Bỏ dòng "Không thêm gì": gửi trống là không chọn gì; nhóm chọn một chưa có sẵn lựa chọn thì báo tên nhóm. "Giữ nguyên" chỉ còn khi AI tự muốn điền ô người dùng để trống, không còn khi app đang báo lỗi.
- **Vuốt quá** (`list_memory._list_swipe_override`). Cú vuốt của AI có quán tính, step 14 không còn quán nào của màn trước. Sửa: trên danh sách so sánh được, kéo ngắn và giữ ngón cuối nét. Gõ "xem thêm" được đọc như bấm nút.
- **Gõ xong vẫn bảo gõ lại** (`form_box_text.box_holding`). Đóng bàn phím làm trang trôi và ô mang tên là chữ vừa gõ kèm bộ đếm, nên đọc lại ở chỗ cũ không thấy. Sửa: tìm ô duy nhất đang chứa chữ đó. Vẫn không thấy thì nói "đã gõ, chưa đọc lại được" thay vì bảo gõ.
- **Báo xong bị đánh trượt** (`completion_evidence._record_opened_pick`). PHẢI LÀM ghi tên món đã bỏ từ bị cắt, bằng chứng ghi tên còn từ bị cắt. Sửa: ghi cả hai.
- **Nút cuối bị mờ** (`stop_point_guard._dimmed_final_note`). Vẫn tính là tới nơi, nhưng AI phải ghi nguyên nhân app đưa ra vào báo cáo.
- **Hồi quy.** `test_flash_run_1a916c5c.py`, `test_a_dimmed_final_button_ends_the_run_with_the_reason_in_the_report`, `test_typed_show_more_works_like_the_button`, các ca "leave it" trong `test_flash_form_error_ask.py`.
- **Chưa làm.** Chưa chạy lại máy thật; quãng vuốt mới chưa đo trên máy.

### [L-250] Bấm toạ độ mở khoá quyền, "Tổng cộng" bị coi là nút cuối, "Xem thêm" phải chờ AI, đổi ý hỏi sau khi đã mở quán (22/12/2026)

Review L-248/L-249. 15 ca đỏ trên code cũ, cộng 1 ca từ câu trả lời thật của Gemini, xanh sau khi sửa:
- **Quyền hệ thống** (`permission_guard.py`). Người dùng chọn "Deny", cú bấm toạ độ vào "Allow" vẫn đi; chữ gõ trên thẻ khác, hoặc câu trả lời cho hộp thoại trước, cũng mở khoá. Sửa: mọi điểm bấm quy về nút qua `tap_targets`, chỉ nút đã chọn được qua, lời chặn nêu đúng số nút; hộp thoại nhận theo câu hỏi dài nhất trên màn.
- **Điểm dừng** (`stop_point_guard.py`). Dòng chữ được nhận là nút cuối; không có phần tử hoặc không có AI kiểm thì tính là xong. Sửa: `is_control` xét theo hình (icon, khung chỉ chứa nhãn của nó, chữ trong khung đó, nút ghim đáy); thiếu dữ liệu thì hỏi người dùng; `no_final_action` phải chỉ ra phần tử chứng minh.
- **Xem thêm** (`list_memory.py`, `_ask_from_list`). Hệ thống tự cuộn tới khi có khoảng 4 mục mới (tối đa 4 màn mới) rồi hiện lại thẻ. Chỉ ẩn nút khi đứng yên 2 lần liên tiếp hoặc đủ 60 mục. Vuốt lỗi thì trả cho AI. Màn mới không còn chữ nào của màn cũ là trang khác, không gộp.
- **Đổi ý** (`pick_change.py`, `_settle_goal_lines`). Hỏi trước khi mở mục, ba lựa chọn: đổi / quay lại / giữ cả hai. Quay lại thì danh sách còn nguyên; đã có lựa chọn trước thì mở lại nó.
- **Hồi quy.** `test_flash_permission_guard.py`, `test_flash_stop_point.py`, `test_flash_pick_change.py`, `test_flash_user_choice.py` (các ca `show_more`, `conflict`, `going_back`, `another_page`).
- **Bài học.** Bắt AI nêu bằng chứng chưa đủ: Gemini từng nêu chính nút đi tiếp làm bằng chứng đã xong. Phải kiểm các trường của câu trả lời có mâu thuẫn nhau không.
- **Chưa làm.** Nút chỉ có chữ, không khung thì hỏi người dùng thêm một lần. Chưa chạy lại máy thật.

### [L-249] Thẻ chỉ có quán của màn cuối, chọn quán đã cuộn qua thì không quay lại được (22/12/2026)

- **Triệu chứng.** Run `a082a63b`: màn có 3 quán, thẻ có 2; cuộn 4 lần, thẻ chỉ có màn cuối; chọn lại quán ở màn đầu thì AI báo kẹt, không cuộn lui.
- **Nguyên nhân.** Thẻ chỉ gồm lựa chọn AI ghi. Không ai nhớ mục ở các màn giữa và mục nào ở màn nào.
- **Sửa.** Module `list_memory.py`: mỗi lần quan sát sẵn có ghi các mục và số màn; thẻ chọn món được bù mục AI bỏ sót và mục của các màn trước (tối đa 60), có thêm "Xem thêm lựa chọn". Chọn mục ở màn khác thì hệ thống cuộn không quán tính tới đó, tìm lại theo tên rồi mở. Bấm, gõ, Back, đổi app thì bắt đầu danh sách mới. Hai hàng trên cùng một màn luôn là hai mục.
- **Hồi quy.** `test_flash_list_memory.py`.
- **Bài học.** So tên gần đúng khi mở món là nguy hiểm: test đầu tiên mở nhầm chi nhánh "Nguyễn Duy Tr.." thay cho "Nguyễn D..". Hàng đã là một mục khác trong danh sách thì không được mở thay.
- **Chưa làm.** AI gửi nhiều lần cuộn trong một lượt thì màn ở giữa có thể không được đọc. Danh sách tải lại khác thứ tự thì tìm tối đa 25 lần cuộn rồi trả cho AI.

### [L-248] Kiểm không ra kết quả vẫn tính là đạt; chốt hỏi người dùng tự hết hạn (22/12/2026)

Review L-245..L-247, mỗi ý có test fail trước khi sửa:
- **Điểm dừng.** `{}`, JSON hỏng, "chưa tới" mà thiếu nút kế tiếp đều bị coi là đã tới; prompt còn dặn "không chắc thì trả lời có". Sửa: ba trạng thái REACHED / NOT_REACHED / UNKNOWN; REACHED phải chỉ được nút có trên màn; không chắc thì hỏi lại rồi hỏi người dùng. Thử gemini-3.1-flash-lite trên 8 màn thật: đúng 8/8.
- **Topping.** Lần bấm thứ ba được cho qua; thẻ có 2 trên 6 lựa chọn cũng tính là đã hỏi. Sửa: không bao giờ cho qua; cần 70% lựa chọn đang thấy đã có trên thẻ; hệ thống tự hiện thẻ ngay cú bấm đầu (`system_ask.py`, dùng lại form probe và applier).
- **Giỏ cũ.** Bấm "+" mở form rồi Back vẫn tính là đã thêm. Sửa: chỉ tính khi số trên thanh giỏ đổi.
- **Đổi ý.** AI không trả lời thì hai yêu cầu trái nhau cùng nằm trong PHẢI LÀM. Sửa: hỏi lại một lần rồi hỏi người dùng. Quán không có từ chung với yêu cầu gốc được xét qua danh sách đã chọn.
- **Quyền hệ thống.** Trả lời một thẻ không liên quan cũng mở khoá hộp thoại. Sửa: lựa chọn chỉ mở đúng nút đã chọn. Hệ thống tự đọc nút và hiện thẻ; không đọc rõ thì AI tạo thẻ như cũ.
- **Hồi quy.** `test_flash_stop_point.py`, `test_flash_item_choice_guard.py`, `test_flash_pick_change.py`, `test_flash_permission_guard.py`, `test_flash_system_ask.py` (ảnh `gms_location_accuracy_dialog_ea1d0137.jpg`), `test_a_tap_past_an_unasked_form_shows_the_card_and_never_reaches_the_phone`.
- **Bài học.** Hàm trả `None` cho cả "đạt" lẫn "không biết" sẽ biến lỗi thành đạt.

### [L-247] AI tự thêm món, bỏ qua topping, dùng giỏ hàng cũ mà không hỏi (22/12/2026)

- **Triệu chứng.** Run `a082a63b`: AI bấm "+" thêm một món rồi bấm nút thêm vào giỏ, không hỏi món, không hỏi topping. Run `ea1d0137`: vào quán rồi bấm luôn giỏ có sẵn từ trước, báo đã chọn món.
- **Nguyên nhân.** Chốt món so tên AI ghi với tên trên màn; AI ghi thiếu nửa sau tên thì lọt, còn chốt hình học chỉ xét 120 px. Màn này không có `card_id`. Danh sách ứng viên còn đếm tên quán là một món. Chốt form chỉ xét nhóm bắt buộc. Không có chốt nào cho giỏ cũ.
- **Sửa.** Module `item_choice_guard.py`, đọc theo hình, không theo chữ của app. (1) Nút cộng thuộc thẻ có ảnh nhỏ + tên bên cạnh/bên dưới: chưa chọn thì chặn và bảo AI cuộn, hỏi; bấm lại thì hệ thống tự mở thẻ. Nút cộng của bộ "− số +" không tính. (2) Nút đáy của form còn nhóm checkbox/radio người dùng chưa thấy: chặn (L-248: không giới hạn). (3) Thanh ghim đáy có số tiền trên trang danh sách khi run chưa thêm gì: thẻ "Chọn món mới / Dùng những món có sẵn". Thẻ form có checkbox có thêm "Không thêm gì".
- **Hồi quy.** `test_flash_item_choice_guard.py`, ba ảnh thật `grab_menu_add_button_a082a63b.jpg`, `grab_optional_topping_a082a63b.jpg`, `grab_menu_old_cart_ea1d0137.jpg`.
- **Chưa làm.** Nút cộng trên thẻ không đọc được tên thì không chặn. Goal kiểu "món rẻ nhất" có thể bị hỏi thêm một lần.

### [L-246] Người dùng đổi ý nhưng run vẫn đòi lựa chọn cũ và báo FAIL (22/12/2026)

- **Triệu chứng.** Run `a082a63b`: "cho tôi xem thêm vài món nữa đi" thành lựa chọn của người dùng; quán mới gõ trên thẻ "bị kẹt" không được ghi nhận; báo xong bị từ chối rồi FAIL vì PHẢI LÀM vẫn là quán cũ.
- **Nguyên nhân.** Mọi câu gõ từ 3 ký tự trên thẻ chọn món đều bị coi là tên món. Chỉ thẻ `pick_item` cập nhật lựa chọn. Dòng yêu cầu gốc không bao giờ nhường.
- **Sửa.** Module `pick_change.py`: so câu trả lời với các mục đã thấy trong run (bỏ số thứ tự, chấp nhận tên bị cắt); không rõ mới hỏi AI một câu ngắn, AI không trả lời thì chỉ nhận khi trùng nửa số từ. Thẻ loại khác nêu tên một mục thì mục đó thành lựa chọn mới. Dòng yêu cầu gốc chỉ bỏ khi AI xác nhận bị thay thế; không hỏi được thì giữ. Điều cấm và điểm dừng không bị đụng tới.
- **Hồi quy.** `test_flash_pick_change.py`. Thử với gemini-3.1-flash-lite: đọc ý 6/6, thay dòng yêu cầu 10/10 (chọn món trong quán không làm mất tên quán).
- **Bài học.** Hỏi AI "có thay thế không" mà thiếu lựa chọn trước và danh sách được chọn thì AI bỏ nhầm tên quán khi người dùng chọn món.

### [L-245] AI kiểm điểm dừng hết giờ thì báo xong luôn, không hỏi người dùng (22/12/2026)

- **Triệu chứng.** Run `ea1d0137` báo hoàn thành ở màn chỉ có nút kiểm tra địa chỉ, chưa có nút đặt hàng. Thẻ "Đi tiếp / Dừng ở đây" không hiện.
- **Nguyên nhân.** Câu hỏi ngầm "đã có nút cuối chưa" gửi cho AI quá 15 giây; code nuốt lỗi (log mức DEBUG) và nhận báo cáo.
- **Sửa.** Hỏi lại một lần. Vẫn không có câu trả lời đọc được thì người dùng quyết trên thẻ, chờ không giới hạn.
- **Hồi quy.** `test_flash_stop_point.py`, `test_early_stop_asks_the_user_never_offers_the_forbidden_button_and_never_blocks`.
- **Bài học.** Bước kiểm tra hỏng không được tính là đạt.

### [L-244] Sửa dấu không được gõ mà báo đã gõ; gõ vào trang khác; chữ đã dùng vẫn điền cho món sau (22/12/2026)

Review L-243 (tái hiện bằng hàm thật, chưa chạy máy thật):
- **"A12" sửa thành "A-12" không được gõ nhưng báo đã gõ (L-243 gây ra), và chữ người dùng sửa nhẹ trên máy bị gõ đè.** Quyền ghi đè dùng `note_seen`, vốn bỏ dấu và cho thiếu chữ để chịu lỗi OCR. Sửa: `same_text` so chặt (chỉ bỏ khoảng trắng và xuống dòng), so **lần đọc ô trước khi hỏi** với lần đọc sau, không so với chữ người dùng đưa vì OCR có thể đọc sai cả hai lần như nhau. Ô trống sau khi hỏi thì vẫn gõ: người dùng vừa đưa chữ mới cho ô đó.
- **Gõ vào trang khác có ô cùng tên** khi người dùng chuyển trang lúc thẻ mở. Sửa: `same_page` so chữ của trang lúc hỏi với trang hiện tại, bỏ tên của chính ô.
- **Món A chuyển thẳng sang món B cùng mẫu.** Không nhận diện tên món (có thể bị cuộn khuất, OCR sai). Sửa: chữ đã thấy nằm trong ô (`seen`) mà ô trống lại và app báo lỗi thì hỏi người dùng, không tự điền. Ô cuộn khuất không tính là ô trống.
- **Rời form rồi AI vẫn gõ được chữ của form cũ** vì `_user_given_texts` còn giữ. Sửa: chữ đã thấy trong ô hết hiệu lực khi rời form; chữ chưa gõ chỉ hợp lệ cho ô cùng tên (trang sau mới có ô). Yêu cầu ban đầu và chỉ dẫn chung giữ nguyên. Danh sách ô để trống và dòng ghim của nó xoá khi rời form.
- **Hồi quy.** 11 ca trong `test_flash_form_error_ask.py`, 3 ca trong `test_flash_form_answer_scope.py`. Hồi quy 1.740 pass, 5 skip.
- **Chưa làm.** Ghi chú món A chưa bao giờ đọc được trong ô mà AI gõ sang ô cùng tên của món B (hiếm: nút chính của form bị giữ tới khi ghi chú điền xong, tối đa vài lần).
- **Bài học.** Phép so chịu lỗi OCR chỉ dùng để xác nhận sau khi gõ, không dùng để cho phép xoá chữ.

### [L-243] Câu trả lời của form cũ vẫn dùng cho món khác cùng mẫu; gõ đè chữ người dùng vừa sửa; thẻ không cho để trống (22/12/2026)

Review L-242 (tái hiện bằng hàm thật, chưa chạy máy thật):
- **Nhầm form.** `same_form` nhận một tên trùng ("Khác") là đủ. Hai món dùng chung mẫu form thì trùng mọi tên, nên so tên chặt hơn vẫn gõ ghi chú món A vào món B. Sửa: module `form_answer_scope.py`. Cần một tiêu đề nhóm, hoặc hai tên trên hai dòng khác nhau; câu trả lời của thẻ bị xoá khi rời form (Back, đổi app, bấm ở đầu/đáy màn sang trang khác, hoặc mở form cùng mẫu từ trang khác). Bấm giữa màn mở bảng chọn rồi quay lại thì giữ. Xoá nhầm chỉ tốn một câu hỏi lại.
- **Gõ đè chữ người dùng tự sửa trên máy trong lúc thẻ mở.** `replace=True` bỏ qua kiểm ô. Nếu chỉ chặn hệ thống thì `_not_typed_note` lại bảo AI gõ đè. Sửa: truyền `rejected`; ô trống hoặc còn đúng chữ bị từ chối thì gõ, đã có chữ mới thì coi là xong, có chữ khác thì giữ và báo AI không gõ đè.
- **Thẻ bảo "để trống" nhưng validator không nhận.** Sửa: thẻ một ô có lựa chọn "Giữ nguyên, không điền" (hoặc "không sửa"), bỏ "Để AI tự chọn" (`allow_auto=False`), ghi nhớ vào `_fields_left_empty`.
- **Lần nhập sai thứ hai cùng câu lỗi không được hỏi lại.** Khoá dùng `given` sau khi đã xoá. Sửa: `rejected or given`.
- **Ghi chú xuống dòng luôn bị coi là không khớp** vì `value_in_box` so từng dòng. Sửa: so cả các dòng ghép lại, bỏ bộ đếm "3/255".
- **`_type_note` bỏ qua kết quả quan sát lại** nên có thể xác nhận bằng màn trước khi gõ. Sửa: quan sát hỏng thì chưa xác nhận.
- `record_step`: `post_ui_tree` chuyển xuống cuối danh sách tham số.
- **Hồi quy.** `test_flash_form_answer_scope.py` (14 ca), 8 ca L-243 trong `test_flash_form_error_ask.py`, `test_note_is_not_confirmed_from_the_screen_read_before_typing`. Hồi quy 1.726 pass, 5 skip.
- **Chưa làm.** Từ form món A sang thẳng form món B cùng mẫu mà màn gần như không đổi thì chưa phân biệt được. Dòng ghim "để trống" của form cũ vẫn giữ tới hết phiên.
- **Bài học test.** Chạy test song song làm lộ hai ca nhạy thời gian: luồng OCR của onnxruntime quay vòng chờ, tốn gấp 4 lần CPU. `scripts/test_fast.py` giới hạn luồng.

### [L-242] Hỏi/gõ ô form sau review: chữ của form khác, chữ bị app từ chối, màn cũ, ô để trống vẫn bị gõ (22/12/2026)

Review L-235..L-237 (chưa chạy máy thật) tìm ra 5 chỗ:
- **Chữ của form A gõ vào form B.** `_ask_after_form_error` lấy chữ đã cho chỉ theo tên ô. Sửa: `card_context` lưu tên lựa chọn / nhóm / ô chữ của thẻ người dùng trả lời; `same_form` đòi màn sau cú bấm hiện ít nhất một tên đó (trừ tên chính ô). Không thấy thì hỏi lại người dùng (an toàn), không gõ.
- **App từ chối chữ người dùng đã đưa** (ô có chữ + lỗi mới) trước đây bị bỏ qua. Sửa: `askable_error_field(filled_ok=True)`. Ô đang chứa đúng chữ người dùng đưa (`value_in_box`) thì mở thẻ "Ứng dụng không nhận '…'. Bạn muốn sửa thành gì?" kèm câu lỗi, gõ đè (`replace=True`, `input_text` xoá chữ cũ). Ô chứa chữ khác thì để AI xử lý. Không hỏi lại cùng một lỗi cho cùng một chữ.
- **Quan sát lại thất bại vẫn gõ theo màn cũ.** `_refresh_live_state` trả `True/False` (sai khi `obs.ok` sai hoặc không có phần tử). `_type_into_error_box` và bước đọc lại của `_type_plain_box` không gõ / không xác nhận khi `False`.
- **Ô người dùng để trống, AI gõ lặp, app không hiện lỗi đọc được** thì không có lối thoát (L-237 cố ý không hỏi). Sửa: lần gõ thứ 2 vào ô đó hỏi người dùng một lần, thẻ nói rõ họ đã để trống. Từ chối lần 1 vẫn nói "đừng gõ".
- **Ô không khớp vẫn bị liệt kê tên các ô để trống.** Bỏ: lời chặn chỉ nêu ô để trống khi đó đúng là ô đang gõ.
- **Hồi quy.** `test_card_context_and_same_form`, `test_an_answer_from_another_form_is_never_typed_into_a_box_of_the_same_name`, `test_text_the_app_refused_goes_back_to_the_user_with_the_app_message`, `test_text_in_the_box_that_the_user_never_gave_is_left_to_the_model`, `test_nothing_is_typed_when_the_screen_cannot_be_read_again`, `test_typing_again_into_a_box_left_empty_asks_the_user_once`; cập nhật `test_left_empty_reason_only_for_the_field_being_typed`, `test_no_go_on_advice_while_the_field_shows_an_error`, `test_made_up_text_and_the_box_example_are_refused`. Hồi quy 1.703 pass, 5 skip.

### [L-241] Ảnh trước thao tác mang SVG của màn sau thao tác (22/12/2026)

- **Triệu chứng.** Replay `f8fa4fee` hiện SVG lệch một bước so với JPG (turn 8: JPG trang quán, SVG lưới món). Đối chiếu `traces/data_engine.db` trên 5 session: 85/88, 62/66, 54/56, 42/45, 15/15 cặp có SVG của ảnh trước khớp ảnh sau.
- **Nguyên nhân.** `DataEngine.record_step` chỉ có một `ui_tree` và gắn nó cho ảnh trước; ảnh sau lưu không có cây. Flash truyền vào đó cây sau thao tác (`exec_result.ui_elements_text or xml_list` ở `runner.py`, `post_xml_list or xml_list` ở `choice_handler.py`, `ui_elements_text` của cú vuốt ở `form_probe` / `form_applier`). Ảnh sau lại là ảnh trước của bước kế, nên cây của bước kế đè vào. Ảnh nào được `mcp/observation.py` lưu ngay lúc quan sát thì đúng (ghi trước thắng), nên vẫn có vài cặp khớp.
- **Sửa.** `record_step(..., ui_tree=<cây của ảnh trước>, post_ui_tree=<cây của ảnh sau>)`, mỗi ảnh nhận cây đọc từ chính nó. Flash: `ui_tree=xml_list` (cây của `pre_screenshot_bytes`, cùng cập nhật trong burst), `post_ui_tree=exec_result.ui_elements_text`; `record_internal_step` đổi `ui_tree` thành `post_ui_tree`. Trace cũ không sửa lại được.
- **Hồi quy.** `tests/unit/agents/test_flash_trace_ui_tree.py`: `test_pre_and_post_images_keep_their_own_trees_across_consecutive_steps`, `test_a_step_without_a_post_tree_leaves_the_post_image_for_the_next_step`, `test_internal_steps_store_the_swipe_tree_on_the_post_image`.

### [L-240] Dòng "Xem tất cả 13 quán" thành ứng viên chọn quán vì nhãn QC bị đọc thành icon (22/12/2026)

- **Triệu chứng.** Trace `f8fa4fee` turn 6: chốt `unasked_comparable_item` liệt kê 'Xem tất cả 13 quán', 'Trà sữa MayCha…', 'Trà Hú…'. Quán đầu (KOI Thé, quảng cáo) bị thiếu, dòng điều hướng thế chỗ.
- **Nguyên nhân.** Không phải bộ lọc hàng điều hướng thiếu. Nhãn "QC" trước tên quán KOI bị bộ đọc SVG ra `icon` (`letter q`, rộng 22 px), nên tên bắt đầu ở x=544, ngoài vùng tên cạnh ảnh của `_beside` (nhãn ngắn đứng trước tên chỉ được nhận khi là chữ). Quán không có tên bên cạnh, `_below_title` lấy dòng ngay dưới ảnh ("Xem tất cả 13 quán"), rồi quy tắc "một mục lẻ là hàng xóm đọc sai" gộp nó vào danh sách.
- **Sửa.** `_beside` nhận thêm `tags`: icon nhỏ (≤ 5% bề rộng màn) ở đầu dòng trong vùng tên cũng là nhãn đứng trước tên, như nhãn chữ. Không thêm luật theo chữ, không lọc theo "toàn chiều rộng".
- **Đối chứng.** Chạy bộ đọc SVG trên 42 ảnh thẻ `pick_item` thật trong `traces/`: 41 màn không đổi, 1 màn đổi (chính turn 6, đổi đúng).
- **Hồi quy.** Ảnh thật `tests/fixtures/svg_regression/grab_search_shops_icon_tag_f8fa4fee.jpg`, JSON `tests/fixtures/svg_choice/shops_icon_tag_f8fa4fee.json`; `test_full_width_row_between_store_groups_is_not_a_candidate`, `test_a_star_icon_before_the_rating_does_not_take_the_name`, `test_a_wide_icon_is_no_tag`, `test_real_search_screen_lists_the_three_shops`. Hồi quy 1.695 pass, 5 skip.

### [L-238] Một neo giả (tiêu đề mục ↔ chip thanh tab vừa ghim) cho độ dịch cuộn trông hợp lệ (21/12/2026)

- **Triệu chứng.** Trace `f8fa4fee` turn 8 (vuốt từ trang quán xuống lưới món): `scroll_shift` = `(1658.5, 1)` trên ảnh thật qua bộ đọc SVG. Không có hàng nội dung chung giữa hai màn; con số đến từ việc ghép tiêu đề mục "Dành cho bạn" (chữ đậm, rộng 394 px, y≈2070) với chip "Dành cho bạn" của thanh tab vừa ghim (`outline`, rộng 681 px, y≈412). Một neo giả đủ làm `form_probe` (phục hồi khi `n_anchor == 0`) bỏ qua bước vuốt ngược và `pinned_keys` (nhận `n >= 1`) suy luận trên độ dịch sai.
- **Nguyên nhân.** Neo chỉ là "chữ xuất hiện một lần trên mỗi màn", không xét vai trò phần tử. Dấu hiệu "vào dải ghim" không dùng được: tiêu đề ở màn trước cũng nằm trong dải đáy 0.75.
- **Sửa.** `scroll_anchor.shared_anchors` là bước chọn cặp neo dùng chung: bỏ cặp **chữ thường ↔ khung** (`outline`/`block`/`input`/`chip`/`button`) có bề rộng chênh > 30% (`same_role`). Chỉ đổi loại (đọc khác nhau một phần tử) hay chỉ đổi chiều cao (mép màn cắt) không bị bỏ. Dùng ở `scroll_shift` (kéo theo `pinned_keys`, `still_zones_after_scroll`, form probe), `same_scroll_position`, `form_applier._anchor_match`, `action_executor._content_held_still`. Ngưỡng từng nơi giữ nguyên; `_anchor_texts` giữ giao diện. `form_stitcher.pair_scroll_shift` có thuật toán riêng, không đổi.
- **Đối chứng.** 86 lần form probe trong `traces/*/form_probe/*/probe.json`, 886 cặp màn, 6.323 cặp neo: không cặp nào bị bỏ, độ dịch / số neo / thanh ghim không đổi.
- **Hồi quy.** Ảnh thật `tests/fixtures/svg_regression/list_scroll_pinned_tab_f8fa4fee_{pre,post}.jpg` (lấy theo nội dung: JPG `step_08`, không dùng SVG metadata lệch bước), `test_heading_matched_to_a_newly_pinned_tab_chip_is_not_a_scroll_shift`, `test_role_needs_both_a_kind_change_and_a_width_change`, `test_two_independent_anchors_still_give_the_distance`, `test_executor_still_screen_check_ignores_a_role_changed_label`. Hồi quy 1.691 pass, 5 skip.

### [L-237] Lời chặn gõ chữ nêu sai ô và bảo "đi tiếp" khi app đang báo lỗi (21/12/2026)

- **Triệu chứng.** Trace `f8fa4fee` turn 19–25: AI gõ vào ô ghi chú nhưng lời chặn nói người dùng để trống 'Thông tin khác' (ô khác), khẳng định công tắc "đã được áp dụng" và bảo "Go on with the next step" dù app đang báo lỗi ô đó.
- **Nguyên nhân.** `typed_source_guard` dùng cả `_fields_left_empty` mà không so với ô đang gõ. Ô ghi chú của thẻ (`extras.note`) bị để trống không được tính vào danh sách.
- **Sửa.** `form_extras.left_empty_labels`: ô `text_fields` không có chữ + ô ghi chú khi câu trả lời không có ghi chú; chỉ với câu trả lời chọn trên thẻ (custom/manual/auto không tính). `typed_source_guard.left_empty_match` so tên ô và dòng nhãn ngay phía trên ô (ô SVG hay mang tên là chữ ví dụ) với danh sách. Khớp: lời chặn nêu đúng ô đó; ô đang `error` thì bỏ "đi tiếp", nói app cần ô này và chỉ người dùng đưa được chữ. Không khớp: lời chung, không khẳng định gì về ô. Ô người dùng cố ý để trống không bị chốt L-236 hỏi lại (chỉ lỗi của app mới hỏi, L-235). Khi người dùng đưa chữ cho ô đó sau này, `_drop_left_empty` gỡ ô khỏi danh sách và thay chỉ dẫn đã ghim.
- **Hồi quy.** `test_note_left_empty_counts_as_left_empty`, `test_left_empty_reason_only_for_the_field_being_typed`, `test_no_go_on_advice_while_the_field_shows_an_error`, `test_a_box_left_empty_on_purpose_is_never_asked_for_by_the_typing_guard`, `test_a_later_answer_drops_the_box_from_the_left_empty_memory_and_its_pinned_line`; ca L-198 `test_made_up_text_and_the_box_example_are_refused` thêm dòng nhãn trên ô và ca ô không khớp. Hồi quy 1.687 pass, 5 skip.

### [L-236] AI tự bịa chữ cho cùng một ô nhiều lần, chốt chặn mãi mà không hỏi người dùng (21/12/2026)

- **Triệu chứng.** Trace `f8fa4fee` turn 19–25: 7 lần `input_text` chữ bịa vào cùng ô ghi chú, mỗi lần bị `unsourced_text` chặn y hệt; AI đổi câu thì judge lại tốn thêm một lượt LLM.
- **Nguyên nhân.** `unsourced_text` chặn cứng ngoài `guard_policy`, không đếm theo ô, không có đường mở thẻ. Cache judge theo chữ nên câu mới là lần đầu.
- **Sửa.** `GuardPolicy` có bộ nhớ gõ chữ theo ô (`typing_refused`, `decide_typing`, `clear_typing`): lần đầu `protect`, lần hai trên cùng ô `ask_user`, sau đó `protect`; **không bao giờ `warn`**. Ô nhận dạng bằng `typing_field` (ô `target`, không có thì ô đang focus): tên đã chuẩn hoá + thứ tự trong các ô cùng tên, nên bàn phím đổi index không tạo ô mới; ô không tên không được đếm. Ô đã bị chặn thì không gọi judge cho câu bịa tiếp theo. `ask_user` mở thẻ một ô (dùng chung `_ask_for_box` với L-235), chữ người dùng đưa được hệ thống gõ và ô được gỡ khỏi bộ nhớ chặn. Tắt hỏi, ô không tên, hoặc ô này người dùng đã được hỏi (L-235): giữ lời chặn, không hỏi lại. Phần còn lại của burst dừng.
- **Hồi quy.** `test_flash_guard_policy.py`: `test_unsourced_text_never_resolves_to_warn`, `test_second_unsourced_typing_into_the_same_field_asks_the_user_even_with_new_text`, `test_unsourced_typing_into_another_field_starts_fresh`, `test_two_boxes_with_one_name_are_two_fields_and_a_focused_box_is_found`, `test_a_value_given_after_the_refusal_is_typed_and_the_field_is_freed`, `test_without_asking_or_after_the_user_was_asked_the_refusal_stands`. Hồi quy 1.682 pass, 5 skip.

### [L-235] App báo lỗi ô ghi chú sau cú bấm nhưng AI tự gõ chữ bịa 7 lần mới hỏi (21/12/2026)

- **Triệu chứng.** Trace `f8fa4fee` (Grab, form địa chỉ). Người dùng trả lời thẻ: chọn "Khác", để trống ô ghi chú. Bấm "Xác nhận địa chỉ" thì app hiện "Vui lòng cho tài xế biết họ cần đến đâu" dưới ô ghi chú. Turn 19–25: AI gõ "Giao đến sảnh tòa nhà" 7 lần, lần nào cũng bị `unsourced_text` chặn. Turn 26 AI mới hỏi bằng thẻ `stuck`.
- **Nguyên nhân.** Chọn một lựa chọn làm ô khác thành bắt buộc (phụ thuộc giữa trường), thẻ không biết trước. `tap_form_error_note` thấy lỗi nhưng chỉ trả chuỗi cho AI; không đường nào tự hỏi người dùng. Đường tự gõ ghi chú (`_apply_form_extras`) nằm trong cổng `tracked` của câu trả lời thẻ chọn, nên thẻ không có lựa chọn không gõ được.
- **Sửa (P0.1a).** `form_errors.tap_form_errors` trả lỗi có cấu trúc (dòng lỗi, ô sở hữu, mới/cũ, `error` hay câu mới), so trước/sau theo ô + câu lỗi; `tap_form_error_note` dùng lại, chữ ToolMessage giữ nguyên. Module mới `flash/form_error_ask.py`: sau cú bấm thành công có quan sát mới, cùng màn, đúng một dòng `error` mới dưới một ô nhập trống, và ô đó là ghi chú của thẻ người dùng vừa trả lời (`_card_note_offer`) → hệ thống mở thẻ `form_options` không lựa chọn, một `text_fields`, `reason` là câu lỗi của app. Có chữ thì làm mới màn, tìm lại ô theo tên (đúng một, còn trống) và gõ qua `_type_note(target=…)` (không tìm ô theo hình nữa), không bấm lại nút. Người dùng đã đưa ghi chú trên thẻ gốc thì gõ luôn, không hỏi. `custom` / `manual` / `auto` / để trống: không gõ gì. Mỗi (ô, câu lỗi, giá trị) chỉ hỏi một lần. Không đi qua `_apply_form_selections`, không đổi lựa chọn form đã nhớ. Câu trả lời nằm trong ToolMessage của cú bấm; các lệnh còn lại của burst trả "Action not executed".
- **Hồi quy.** `tests/unit/agents/test_flash_form_error_ask.py` (20 test, JSON trước/sau cú bấm turn 18 `tests/fixtures/svg_choice/form_error_note_f8fa4fee.json`): `test_new_error_under_an_empty_field_opens_a_card_for_that_field`, `test_note_repair_applies_once_without_touching_form_choices`, `test_error_present_before_the_tap_is_not_new`, `test_two_boxes_with_the_same_message_are_two_errors`, `test_same_issue_does_not_reopen`, `test_the_repair_card_payload_and_its_answers_pass_the_real_validator`, `test_card_answer_lands_in_the_tap_tool_message_and_stops_the_burst`. Hồi quy 1.670 pass, 5 skip.
- **Sửa (P0.1b).** Mở rộng sang ô nhập thường: chỉ hỏi khi **mọi** dòng `error` mới thuộc cùng một ô trống (app còn báo nhóm lựa chọn thì để AI gom vào một thẻ). Ô không phải ghi chú: gõ qua executor vào ô tìm lại theo tên trên màn mới (đúng một ô, còn trống), ẩn bàn phím, đọc lại từng dòng chữ trong ô (`value_in_box`; bộ đếm "3/255" không làm hỏng phép so như `note_in_box`). Chữ người dùng đã điền cho ô đó trên thẻ gốc (`_card_field_values`) được gõ luôn, không hỏi lại. Thêm 6 test (`test_plain_box_is_asked_for_and_typed_through_the_executor_then_read_back`, `test_plain_box_found_again_by_name_after_its_index_moved`, `test_a_group_error_next_to_the_box_leaves_the_whole_form_to_the_model`, …). Hồi quy 1.676 pass, 5 skip.
- **Còn lại.** Chống lặp `unsourced_text` khi app không báo lỗi (P0.2), lời chặn nêu sai ô (P0.3): `docs/KE_HOACH_SUA_LOI_F8FA4FEE.md`.

### [L-234] Báo xong thiếu bước trung gian hoặc ngược trạng thái cuối (21/12/2026)

- **Triệu chứng.** Khi công tắc đang tắt, báo `match=yes` với chữ OFF hoặc `not_on_screen` vẫn qua dù yêu cầu giữ ON. Hai ô cùng tên cách đều có thể nhận chung một kết quả.
- **Nguyên nhân.** L-233 đối chiếu câu báo với màn hình nhưng chỉ giữ trạng thái cuối, thiếu đối chiếu với PHẢI LÀM. Trace `d0b680c8` cho thấy ảnh đầu sau bấm còn OFF, lần đọc tiếp theo khi chặn `target_moved` mới thấy ON. Trace `60cc995a` gặp cả hai ảnh sau bấm chỉ có thanh tiêu đề. Trong `1d27c663`, đọc lại ngay vẫn trống.
- **Sửa.** Khi trang trống sau bấm đơn vào control, chờ màn ổn định theo executor (dự phòng 400 ms), quan sát lại một lần và đồng bộ ảnh, danh sách phần tử cùng mốc so sánh của executor. Lưu tối đa 300 sự kiện theo thứ tự trong run, tách khỏi bộ nhớ nhãn loại trùng. Đối chiếu yêu cầu trạng thái rõ ràng với các thay đổi đã thấy, ưu tiên màn hiện tại cho đích cuối. Thiếu bước bắt buộc không được tự chuyển thành hoàn thành chưa xác minh sau ba lần. Khi hai ô cách đều hoặc trùng tên thiếu ngữ cảnh, không dùng nhãn chung làm bằng chứng. Chỉ theo dõi thay đổi trễ gần vị trí cú bấm đơn thành công, tới lần làm mới tiếp theo hoặc trước thao tác mới.
- **Test.** `test_verify_completion_checks_end_to_end`, `test_intermediate_step_requires_ordered_observations`, `test_equidistant_twins_cannot_both_claim_the_same_switch`, `test_runner_repeated_missing_transition_never_completes`, `test_runner_confirms_ordered_taps_with_an_offscreen_intermediate_step`, `test_late_switch_transition_on_target_moved_refresh`, `test_loading_after_both_taps_preserves_the_verified_order`, `test_refresh_replaces_loading_frame_and_executor_baseline`.

### [L-233] Trạng thái công tắc từng đạt được che trạng thái cuối; công tắc trùng tên bị nhận nhầm (21/12/2026)

- **Triệu chứng (review offline).** "Bật Dark theme và giữ bật": AI làm OFF → ON → OFF, báo "Dark theme switch: on" trên màn đang OFF và được chấp nhận vì bằng chứng ON cũ. Hai công tắc "Alerts", công tắc được bấm rời màn: công tắc kia (đang ON) được lấy làm trạng thái mới của nó. "Dark theme schedule: on" được chấp nhận nhờ chứa chuỗi "Dark theme". `_add_evidence` bỏ chuỗi trùng nên ON → OFF → ON để lại "off" là mục cuối.
- **Nguyên nhân.** L-232 nhận mọi trạng thái từng thấy, so tên bằng "chứa chuỗi", ghép control chỉ theo loại + nhãn.
- **Sửa.** `control_state_verdict`: control có trên màn cuối thì màn quyết định; không có thì chỉ trạng thái **cuối cùng** đã thấy; từ chối kèm hướng dẫn ghi `on_screen='not_on_screen'` cho bước đã qua. Câu kiểm phải là đúng tên control + một từ trạng thái (bỏ từ loại như switch/checkbox). `_record_control_evidence` giữ một mục trạng thái cuối mỗi control. `_same_control`: nhãn lặp thì chỉ nhận control gần chỗ cũ (±60 px) và một-một, không chắc thì "không đọc được". Bấm 2 lần ghi thêm "states between the taps were not read".
- **Test.** `test_completion_check_reads_the_final_state_first`, `test_the_store_keeps_the_last_state_of_each_control`, `test_a_twin_of_the_tapped_switch_is_not_taken_for_it`, `test_verify_completion_checks_end_to_end`.
- **Chưa kiểm trên máy ảo.** Lần chạy lại gặp máy ảo đã tắt. Cần xem Flash Lite có ghi `not_on_screen` cho bước "bật" của bài "bật rồi tắt" không.

### [L-232] AI không thấy công tắc đã đổi trạng thái; báo xong bị từ chối vì trạng thái cũ không còn trên màn (21/12/2026)

- **Triệu chứng.** Máy ảo, Cài đặt, "bật Dark theme rồi tắt" (Flash Lite). Run `5f3f6dc6`: SVG có `data-state="on"`/`"off"` mỗi lượt, nhưng kết quả cú bấm chỉ báo "Tapped [5]… New: (close icon), …"; AI bấm công tắc 6 lần rồi hỏi "stuck". Lượt 3 thấy trang trống (ảnh thật: kết quả tìm kiếm đang tải lại sau khi đổi theme, chỉ có thanh tiến trình mảnh) và kết luận "không có công tắc". Run `a5bf4568`: làm đúng bật → tắt nhưng báo xong bị từ chối: "Dark theme switch: on" không có trên màn cuối (màn cuối đã tắt).
- **Nguyên nhân.** Kết quả cú bấm chỉ liệt kê chữ mới, không nói trạng thái control. Bộ kiểm báo xong chỉ nhận chữ trên màn cuối hoặc nhãn đã bấm, không nhận trạng thái control đã đạt ở bước trước.
- **Sửa.** Module `flash/control_states.py`: kết quả `click`/`long_press`/`click_sequence` thêm `Control state: [5] 'Dark theme' switch: off → on` (cùng nút ghép theo loại + nhãn; `still off (tapped 2 times)`; `not readable now (not a failure)`; tối đa 3 control khác cũng đổi). Chỉ khi màn sau là màn mới chụp (không phải lượt giữa của burst). Trang dưới thanh trên cùng trống → "may still be loading, wait_for_screen_change". Trạng thái control đã đổi được ghi thành bằng chứng hệ thống (`control_state:<nhãn>|<loại>|<trạng thái>`), `user_rules.control_state_covered` nhận câu kiểm nêu đúng control và trạng thái đó.
- **Test.** `tests/unit/agents/test_flash_control_states.py` (6 ca) trên phần tử dựng từ ảnh thật của `5f3f6dc6` (`tests/fixtures/svg_choice/settings_dark_theme_switch_5f3f6dc6.json`).
- **Máy ảo sau sửa.** `517241ce` xong 4 lượt; `229e515e` xong 6 lượt, không bị từ chối báo xong; `a5bf4568` thao tác đúng, chết vì Gemini quá tải (hết 180 giây). Trước sửa: `5f3f6dc6` 11 lượt rồi kẹt.

### [L-231] Chốt lựa chọn người dùng và chốt bấm lệch bỏ qua cú bấm bằng toạ độ (21/12/2026)

- **Triệu chứng (review offline).** Cùng một lựa chọn người dùng không chọn: `click(target=22)` bị chặn, `click(target=[375, 785])` lọt. Cú bấm toạ độ vào "Car" mô tả là "Food" không được kiểm.
- **Nguyên nhân.** `user_pick_guard` (`_target_index`/`_target_indexes`) và `_mis_aimed_tap` chỉ đọc index.
- **Sửa.** Cả hai dùng `tap_targets`: điểm trên một phần tử đã biết được kiểm như index của phần tử đó. `input_text` giữ cách đọc cũ (mục tiêu của nó khác cú bấm).
- **Test.** `test_point_on_an_unpicked_option_is_checked_like_its_index`, `test_point_described_as_another_element_is_checked_like_its_index` (fail khi bỏ phần sửa).

### [L-230] Cùng một nút: bấm bằng toạ độ bị chặn oan hoặc bị tạm dừng lần hai; trần chặn hoàn nhầm (21/12/2026)

- **Triệu chứng (review offline).** `click(target=[55, 890])` vào checkbox sát đáy bị coi là nút đáy, còn `click(target=8)` vào đúng checkbox đó thì qua. AI bấm lại nút bị tạm dừng bằng toạ độ thay vì index thì bị tạm dừng lần nữa. Bấm nút đáy bị chặn rồi bấm nút thoát form (hệ thống tự tick lại) thì lượt chặn của nút đáy bị hoàn lại.
- **Nguyên nhân.** Điểm ở 15% dưới đáy được coi là nút đáy trước khi xét phần tử dưới điểm. `guard_policy.action_signature` tự đọc mục tiêu, không dùng `tap_targets`. Hoàn lượt dựa vào biến `_last_unseen_budget` chỉ được đặt lại ở một nhánh.
- **Sửa.** Có phần tử dưới điểm thì xét theo phần tử; ô chọn/ô nhập không bao giờ là nút đáy; vị trí chỉ dùng khi không biết phần tử. `action_signature` dùng `tap_targets`, điểm không trúng phần tử nào so theo pixel ±40 px. Chốt form tách "xem" (`commit=False`) và "đếm" (`_commit_form_refusal`): chỉ đếm khi hệ thống không tự tick lại được; bỏ `_last_unseen_budget`.
- **Test.** `test_checkbox_near_the_bottom_tapped_by_point_is_not_a_cta`, `test_policy_sees_index_then_coordinates_on_the_same_button_as_one_resend`, `test_exit_after_a_cta_refusal_does_not_refund_the_cta_budget` (cả ba fail khi bỏ phần sửa).

### [L-229] Chuỗi [nút thoát, nút đáy] mất bảo vệ nút đáy; chốt nhóm bỏ qua toạ độ (21/12/2026)

- **Triệu chứng (review offline).** `click_sequence(targets=[7, 5])` (7 = icon thoát form, 5 = nút đáy) với lựa chọn chưa từng áp: bị xử lý như thoát form, chặn 1 lần rồi cho qua. `click_sequence(sequence=[[273, 620]])` vào hàng thay lựa chọn người dùng lọt chốt sai nhóm (chỉ đọc index). Trần chặn bị tính cả lần hệ thống tự tick lại thành công.
- **Nguyên nhân.** Nhánh thoát form xét trước nút đáy. Mỗi chốt tự đọc `target`/`targets`/`sequence` theo cách riêng. Bộ đếm tăng trước khi tự tick lại.
- **Sửa.** Module mới `flash/tap_targets.py`: một bộ phân giải cho mọi dạng thao tác bấm (index hoặc toạ độ 0-1000, mọi vị trí trong chuỗi, toạ độ → phần tử nhỏ nhất chứa điểm). Chốt nhóm và chốt form dùng chung. Chuỗi có cả thoát form và nút đáy được giữ như nút đáy. Lần chặn mà hệ thống tự tick lại được thì hoàn lại vào trần.
- **Test.** `test_tap_targets_reads_every_shape`, `test_sequence_with_back_icon_and_cta_is_held_as_a_cta`, `test_wrong_group_guard_resolves_coordinates`, `test_refusal_the_system_resolved_itself_does_not_spend_the_cap` (3 test sau fail khi bỏ phần sửa).

### [L-228] Thứ tự trong click_sequence quyết định có bảo vệ lựa chọn người dùng hay không (21/12/2026)

- **Triệu chứng (review offline).** `click_sequence(targets=[43, 62])`: 43 chỉ là nghi chọn sai nhóm, 62 thay lựa chọn người dùng đã chọn. Lần gửi lại được `guard_policy` cho qua, trong khi `[62, 43]` bị giữ. `click_sequence(targets=[5])` vào nút đáy không qua chốt form; chỉ `sequence` toạ độ và điểm cuối được đọc. Trần 4 lần chặn dùng chung cho mọi lựa chọn trong cùng ngữ cảnh.
- **Nguyên nhân.** `_wrong_group_pick_tap` trả về ở mục tiêu nghi ngờ đầu tiên. Nhận nút đáy/nút thoát form chỉ đọc `target` hoặc điểm cuối `sequence`. Bộ đếm `_form_unseen_refusals` khoá theo `context`.
- **Sửa.** Xét mọi mục tiêu; mục tiêu thay lựa chọn người dùng thắng mục tiêu suy đoán. Đọc mọi điểm của `target`/`targets`/`sequence` (index hoặc toạ độ). Trần chặn theo `(context, tập lựa chọn chưa áp)`.
- **Test.** `test_sequence_order_does_not_hide_a_tap_that_replaces_the_users_pick`, `test_cta_in_a_click_sequence_by_index_is_guarded`, `test_unseen_cap_is_per_set_of_picks` (cả ba fail khi bỏ phần sửa).

### [L-227] Ba chốt suy đoán còn bộ nhớ chặn riêng chồng lên guard_policy (21/12/2026)

- **Triệu chứng.** Sau L-225, `guard_policy` cho qua lần gửi lại, nhưng ba chốt vẫn tự quyết số lần chặn. `unasked_comparable_item` mở thẻ hỏi người dùng khi AI gửi lại (bộ nhớ `_comparable_pick_refused`), nếu màn đổi quá mức `sure` thì người dùng bị hỏi thừa. `wrong_group_pick_tap` (`_wrong_group_refused`) và nhánh thoát form (`_form_exit_refused`) giữ thêm một tầng quyết định.
- **Nguyên nhân.** Hai tầng quyết định cho cùng một chốt: chốt có bộ nhớ riêng, policy có bộ nhớ riêng.
- **Sửa.** Bỏ ba bộ nhớ riêng. Chốt chỉ báo bằng chứng (lời chặn + `_last_guard_event`), `guard_policy` quyết: tạm dừng 1 lần, gửi lại thì chạy kèm nhắc. Ngoại lệ có chủ đích: ở nút đáy, lựa chọn của người dùng **chưa từng thấy hoặc chưa từng bấm** là sự kiện chứ không phải suy đoán (bài học L-103/L-104, run 62a3f568, ec488adf), nên chốt gắn `unapplied_user_choice` và policy không cho qua; chỉ trần `_FORM_UNSEEN_MAX_REFUSALS` của chốt kết thúc nó. Kiểm báo xong vẫn giữ bộ đếm riêng (không qua policy). Thẻ hỏi L-100 vẫn mở khi người dùng trả lời thẻ hoặc khi bấm ngược câu trả lời 3 lần.
- **Test.** `test_a_user_pick_never_tapped_is_not_released_by_a_resend`; các test cũ của ba chốt giờ chạy qua `_guard_response` (`test_unasked_comparable_item_tap_and_intermediate_stop_guards`, `test_pick_of_another_group_is_refused_once_in_this_group`, `test_pending_form_guard_reminds_once_on_top_icon_and_back`, `test_tap_that_replaces_a_users_pick_is_refused_until_the_user_writes`, `test_tapped_pick_without_tick_blocks_cta_once`).

### [L-226] Gửi lại cùng nút vẫn bị giữ do OCR và biên ô tọa độ (21/12/2026)

- **Triệu chứng.** Trong runner, sau khi chữ ngoài mục tiêu lệch một ký tự và tâm nút dịch 499 → 501 px, cả hai lượt đều bị chặn.
- **Nguyên nhân.** Hash toàn màn và lượng tử hóa tâm nút theo ô 25 px tạo hai khóa khác nhau.
- **Sửa.** So với lần tạm dừng đầu bằng `screen_sig` và `match_level` (exact/sure), giữ trạng thái control. So nhãn và từng trục của tâm nút đã phân giải với dung sai 40 px. Mục tiêu tọa độ thô cần khớp chính xác. Không cộng dồn độ lệch qua các lần gửi lại.
- **Test.** `test_runner_retries_same_cta_across_ocr_and_position_drift`, `test_movement_is_measured_from_first_pause_and_near_or_changed_state_cannot_release`.
- **Lịch sử chặn form.** Thử bấm nút nhiều lần từng làm hết lượt kiểm tra báo hoàn thành và ngược lại. Hai nhánh dùng chung lịch sử. Tách số lần theo ngữ cảnh và phân biệt nhóm của lựa chọn đã bấm chưa xác minh. Test `test_form_cta_and_completion_have_independent_refusals` kiểm hai chiều với lựa chọn chưa thấy và đã bấm.

### [L-261] Hỏi "đi tiếp không" mà không hiện danh sách món, bấm nút "+" nằm dưới popup, cú vuốt kiểm tra trượt qua vài món (23/12/2026)

- **Triệu chứng.** Run `d666eea5`. Step 13: popup thứ hai còn mở (nút "Đã hiểu" đọc được, là `[18]`) nhưng AI bấm dấu "+" mờ `[20]` phía sau, popup đóng, AI tưởng đã thêm món. Step 16: vuốt trôi qua vài hàng món. Sau đó báo xong ở trang món, thẻ chỉ hỏi "Nút kế tiếp là '(bag icon)'. Đi tiếp không?". Step 21: AI tự bấm "+" của một món mà không ai hỏi.
- **Nguyên nhân gốc.** (1) `overlays.scrim_bands` cần thanh trạng thái sáng hơn nền mờ; popup này làm mờ cả thanh trạng thái nên mọi thứ phía sau vẫn có `data-i`. (2) Cú vuốt là của hệ thống (`_probe_unseen_content`, kiểm nội dung bên dưới trước khi nhận báo cáo), không dùng kiểu kéo không trôi như cú vuốt của AI (L-251). (3) Thẻ chọn món chỉ bật khi AI bấm vào món; báo cáo sai thì đi thẳng vào thẻ "Đi tiếp". (4) `is_nameless_add` cần thấy ảnh dưới dấu "+"; ảnh nhạt bị header cắt không được nhận là ảnh nên cú bấm lọt. (5) `verified_pick` nhận "đầu tiên" khi danh sách chỉ còn một mục, nên câu "add sản phẩm vào đi" bị hiểu là đã chọn 'Bạch Oreo'.
- **Cách sửa.** `overlays._dimmed_page`: có popup sáng, phần còn lại có nội dung nhưng không gì sáng hơn nền của nó → phía sau là `covered`; có chữ sáng trên cùng nền → app nền tối, bỏ qua. Cú vuốt của `_probe_unseen_content` kéo không trôi (nay là mặc định của bộ thực thi, L-263). `ListChoiceMixin._ask_unchosen_list`: chưa tới điểm dừng, đang ở danh sách có nút thêm, chưa ai chọn gì → hiện thẻ chọn món thay cho thẻ "Đi tiếp". `is_nameless_add`: dấu "+" giống dấu "+" của thẻ món khác trên màn cũng là nút thêm món. `verified_pick`: "đầu/cuối" cần ít nhất hai mục.
- **Hồi quy.** `test_flash_run_d666eea5.py`, `test_svg_dimmed_page.py` (5 ca đỏ trước khi sửa; đối chứng: app nền tối có bàn phím sáng, trang danh sách chính là điểm dừng, đã thêm món, "+" khác cỡ). Đo trên khoảng 2600 ảnh cũ: nhận thêm các popup mà luật cũ bỏ sót (hộp "Remove this item?", bảng "Sort By"…).
- **Còn lại.** Chưa chạy lại trên máy thật. App nền tối có popup tối: xem L-262.

### [L-262] Popup tối trên app nền tối: nút mờ phía sau popup vẫn bấm được (23/12/2026)

- **Triệu chứng.** App ở chế độ tối mở hộp thoại xám đậm (hộp chọn giờ của app báo thức): các mục phía sau vẫn có `data-i`, AI có thể bấm nhầm vào đó.
- **Nguyên nhân gốc.** `overlays.scrim_bands` / `_dimmed_page` chỉ nhìn một ảnh và cần popup sáng nổi trên nền xám. Ở nền tối, popup và trang gần cùng màu nên một ảnh không đủ để phân biệt.
- **Cách sửa.** `artemis/vision/popup_backdrop.py`: so với màn gần nhất không có popup (`BackdropMemory`, giữ trên `ctx`). Nét chữ cũ còn nguyên chỗ và cùng tối đi một tỉ lệ → phía sau là lớp mờ; phần tử nào nằm trọn trong vùng đó thì thành `covered` (`apply_overlays(hidden=...)`). Xét từng phần tử, nên nút vẽ đè lên lớp mờ vẫn bấm được. `observation._svg_observation` là chỗ gọi chung cho mọi lần đọc màn.
- **Hồi quy.** `test_dark_popup.py` trên cặp ảnh thật `dark_alarms_page.jpg` / `dark_alarms_popup.jpg` (3 ca đỏ trước khi sửa; đối chứng: trang tối khác, popup đóng lại). Đo trên 4200 cặp màn liên tiếp đã ghi: 24 cặp được nhận, xem ảnh cả 24 đều là popup hoặc bảng trượt thật, không nút nào trong popup bị khoá. Mỗi lần so khoảng 1,4 ms, chưa tính giải mã ảnh.
- **Còn lại.** Popup tối hiện ngay ở màn đầu tiên, hoặc trang phía sau đã cuộn/đổi giữa hai lần đọc, thì không có màn để so. Chưa chạy trên máy thật.

### [L-263] Vuốt quá đà mất hết dòng cũ, vuốt trúng nút nổi, chọn quán xong thì không hiện danh sách món (23/12/2026)

- **Triệu chứng.** Kéo không trôi chỉ có ở form và danh sách nhận ra được; mọi cú vuốt khác vẫn trôi. Đo 289 cú vuốt trang đã ghi: 63 cú (22%) không còn dòng nào của màn trước, tất cả là vuốt thường; 6 cú kéo giữ tay không mất cú nào. Ngoài ra, người dùng chọn quán trên thẻ thì ở trang món thẻ chọn món (L-261) không hiện nữa.
- **Nguyên nhân gốc.** (1) Kiểu kéo được bật riêng ở từng nơi gọi (`_list_swipe_override`, `_probe_unseen_content`), nơi nào quên thì trôi. (2) `safe_swipe` chỉ đổi cột: nút nổi che hết các cột thì vẫn đặt tay lên nút; vuốt ngang không né nút nổi. (3) `_ask_unchosen_list` chỉ xét người dùng đã từng chọn gì trong run, không xét có thuộc danh sách này không.
- **Cách sửa.** `McpActionExecutor._swipe_manner`: mọi cú vuốt dọc theo hướng là kéo giữ tay (`svg_swipe.HELD_DRAG`), trừ khi màn có dưới 3 dòng chữ (ảnh, video, canvas). `safe_swipe`: quãng kéo không dài hơn đường đi của dòng cuối tới mép vùng cuộn; nút nổi che mọi cột thì đổi độ cao. `_lost_rows_note`: vuốt xong mất hết dòng cũ thì báo AI và rút ngắn cú sau. Màn đứng yên thì cú thử lại vuốt nhanh, vì trang lật nguyên màn (video) chỉ lật khi hất; `_flick_pages` nhớ để lần sau hất ngay. Đã xoá `_list_swipe_override` và `NO_FLING`. `_ask_unchosen_list` dùng `_item_is_users` trên các mục của danh sách đang hiện.
- **Hồi quy.** `test_swipe_keeps_anchor.py`, `test_flash_run_d666eea5.py` (10 ca đỏ trước khi sửa, 1 ca trong đó phải sửa cách dựng). Tính lại trên 4000 màn đã ghi: 0 cú đặt tay lên nút nổi; 3811/3831 màn có dòng chữ còn giữ ít nhất một dòng.
- **Còn lại.** Đo trên máy thật ở L-264. Cú vuốt AI tự cho toạ độ (`start`/`end`) và vuốt ngang không giữ neo. Máy dưới Android 11 không có `input motionevent` thì vẫn trôi, chỉ có phần báo và rút ngắn.

### [L-264] Kéo giữ tay chỉ cuộn được nửa quãng, trang đã cuộn bị coi là đứng yên nên vuốt thêm một cú nhanh và nhảy qua món (23/12/2026)

- **Triệu chứng.** Đo trên máy thật (1280x2772, Android 16): trong Cài đặt và trang quán Grab, ngón tay kéo 1004–1247 px mà trang chỉ chạy 50%; danh sách quán Grab lúc 50% lúc 98%; Shopee 98%. Riêng trang quán Grab và YouTube còn bị thêm một cú vuốt nhanh ngay sau cú kéo.
- **Nguyên nhân gốc.** (1) `_drag_without_fling` chia quãng kéo thành 2 bước bằng nhau; nhiều danh sách chỉ dùng bước vượt ngưỡng chạm (touch slop) để bắt đầu cuộn, nên mất nguyên bước đầu. (2) `_content_held_still` chỉ cần vài chữ khớp và đứng yên. OCR đọc "Bưới" rồi "Bưởi" nên không món nào khớp, chỉ còn thanh ghim, và trang chạy 934 px bị kết luận là đứng yên.
- **Cách sửa.** (1) Bước đầu ngắn, 2,5% chiều cao màn (`_DRAG_LEAD`), chỉ vừa vượt ngưỡng chạm. (2) Chỉ là đứng yên khi chữ đứng yên chiếm hơn nửa số chữ trên màn.
- **Hồi quy.** `test_flash_scroll_anchor.py`: `test_a_held_drag_carries_the_page_as_far_as_the_finger`, `test_a_page_whose_pinned_bar_alone_is_found_again_did_scroll` (fixture `shop_page_scrolled_pinned_bar.json`), 3 ca đỏ → xanh. Trên các cú vuốt đã ghi, mọi cặp màn xem ảnh có tỷ lệ từ 0,5 trở xuống đều là trang đã cuộn. Máy thật sau khi sửa: trang chạy 93–98% quãng kéo; qua executor thật, YouTube 3 cú và trang quán Grab 5 cú không còn vuốt đúp.
- **Còn lại.** Khi bàn phím đang mở, chữ trên phím chiếm đa số nên trang đã cuộn vẫn có thể bị coi là đứng yên. Vuốt nhanh (`input swipe`) trên cùng các trang hầu như mất hết dòng cũ.

### [L-265] Danh sách món lúc hiện lúc không, "tiếp tục đi" bị hiểu là chọn món đầu tiên, hệ thống tự cuộn bỏ sót món (23/12/2026)

- **Triệu chứng.** Cùng một trang món, thẻ chọn món chỉ hiện khi AI bấm một món hoặc báo xong; AI chờ, vuốt hay hỏi chung chung thì không hiện. "add sản phẩm vào đi" bị coi là chọn món đầu tiên. Tự cuộn quá đà thì món ở giữa thiếu trên thẻ mà không ai biết.
- **Nguyên nhân gốc.** (1) Thẻ được kích hoạt theo thao tác của AI, không theo màn hình. (2) Câu hỏi về danh sách bắt AI nêu một mục, nên nó gán câu chung chung thành "mục đầu"; code chỉ kiểm vị trí, không kiểm lời nói. (3) `swipe_outcome` thấy còn chữ chung là "đã cuộn", mà tiêu đề ghim luôn là chữ chung. (4) Lựa chọn ở danh sách trước còn chặn thẻ khi danh sách sau có mục trùng tên.
- **Cách sửa.** `_look_between_turns` → `_ask_list_on_sight`: màn có từ 2 món có nút "+" riêng, chưa ai chọn, và câu hỏi về danh sách trả lời `ask_now` thì hiện thẻ trước lượt AI; mỗi danh sách một lần. `_says_which`: chọn theo quy tắc phải qua một câu hỏi riêng, chỉ đưa câu nói của người dùng; không trả lời thì để người dùng chọn. `_list_swipe`: không còn mục nào của màn trước thì lùi nửa quãng một lần để đọc phần giữa; danh sách lật nguyên trang (lùi là về đúng màn cũ) thì đi tiếp và không lùi nữa. `_chosen_from`: lựa chọn mở từ danh sách khác không tính cho danh sách này.
- **Hồi quy.** `test_flash_ask_on_sight.py`: 13 ca đỏ → xanh, có ca đi từ quán tới món. Ca lật nguyên trang thêm sau khi `test_flash_list_memory.py` chỉ ra bản sửa đầu bị đứng một chỗ. Hai câu hỏi đã thử với Gemini 3.1 flash-lite trên màn món thật.
- **Còn lại.** Chưa chạy trọn trên máy thật. Yêu cầu chỉ hỏi giá các món vẫn có thể bị hỏi chọn một lần. Danh sách không có nút "+" riêng (quán, kết quả tìm kiếm) vẫn hỏi lúc AI bấm. Gemini không trả lời thì thẻ chờ tới lúc AI bấm hoặc báo xong như trước.

### [L-266] Tới nút đặt hàng rồi mà báo thất bại, chọn món lại bấm vào bộ lọc, tick nhầm size sau khi gõ ghi chú, ô tìm kiếm có chữ chạy bị báo "đã đổi" (23/12/2026)

- **Triệu chứng (run 8e3f3281).** (1) Màn đã có "Đặt đơn" nhưng run báo failed vì "AI không bấm 'Kiểm tra địa chỉ'". (2) Chọn "Combo Best Seller", hệ thống bấm bộ lọc "Ăn chay". (3) Topping người dùng chọn không vào giỏ, size bị tick nhầm. (4) Cuộn danh sách hai cột bị lùi lại rồi cuộn tiếp. (5) "Not sent: the target ... changed" ở ô tìm kiếm.
- **Nguyên nhân gốc.** (1) `_go_on_already_answered` nhận ra "vẫn màn cũ" theo tỉ lệ chữ giống nhau; tóm tắt đơn chỉ đổi đúng một nút nên lời "đi tiếp" cũ còn hiệu lực. (2) Ảnh món cuộn xuống dưới thanh ghim nên nút lọc nằm trong cùng thẻ; `_open_element_in_card` lấy chữ đầu tiên của thẻ. (3) `_type_note` trả về ngay khi lệnh gõ báo lỗi, không đọc lại màn, trong khi trang đã nhảy; cú tick kế tiếp theo vị trí cũ. (4) `_items_lost` (L-265) chỉ so tên món: lưới hai hàng không giữ trọn thẻ nào sau một quãng cuộn bình thường. (5) Ô tìm kiếm đổi chữ gợi ý theo thời gian; chỉ lúc gõ mới bỏ qua, lúc bấm thì không.
- **Cách sửa.** (1) Nút của lời "đi tiếp" không còn trên màn thì bỏ lời đó, kiểm điểm dừng lại từ đầu. (2) Trong thẻ, ưu tiên chữ khớp tên món. (3) Gõ lỗi vẫn đóng bàn phím, đọc lại màn và tìm chữ trong ô. (4) Từ 2 chữ cùng dời một quãng (`scroll_shift`) là đủ chứng minh hai màn nối nhau. (5) `only_hint_changed` trong `mcp/commitment_gate.py`: nền sáng không đổi, chữ xám nhạt nằm bên trái ở cả hai ảnh; không áp dụng cho nút đã qua kiểm an toàn.
- **Hồi quy.** `test_flash_run_8e3f3281.py`, `test_stale_field_guard.py`: 8 ca đỏ → xanh, có ca đối chứng (nút đổi nhãn vẫn bị chặn, nút "đi tiếp" còn đó vẫn được nhắc).
- **Còn lại.** Vì sao lệnh gõ báo lỗi sau ~30s chưa rõ (log không ghi). Lựa chọn "đã bấm nhưng không thấy tick" vẫn được cho qua sau vài lần nhắc (L-227). Chưa chạy lại trên máy thật.

### [L-267] Chụp màn hình qua Wi-Fi mất 3–4 s mỗi ảnh (23/12/2026)

- **Triệu chứng.** Run 8e3f3281 chạy qua Wi-Fi: mỗi lần nhìn màn 5–16 s; chốt an toàn có lúc hết 8 s chờ ảnh.
- **Nguyên nhân gốc.** L-170 đổi sang PNG do điện thoại nén: vẫn 2,5 MB trên trang nhiều ảnh, riêng nén đã 1,3 s, truyền 2,3–2,8 s.
- **Cách sửa.** `_helper_jpeg` trong `clients/accessibility_client.py`: qua Wi-Fi thì lấy JPEG do app hỗ trợ chụp (`/snapshot`, bỏ qua cây giao diện đi kèm); lỗi hoặc quá 2 s thì về PNG. Qua cáp giữ nguyên ảnh thô.
- **Số đo (cùng một màn, xen kẽ 7 lần).** PNG trung vị 3,33 s / 2,54 MB; JPEG 0,46 s / 0,32 MB. Chữ đọc được trên 9 màn app nén lại ở mức 80: 18/293 dòng khác, chủ yếu dấu câu, tên icon, chữ trên ảnh quảng cáo; không mất tên món hay nút.
- **Hồi quy.** `test_accessibility_client.py`: đỏ → xanh, có ca về PNG khi app hỗ trợ lỗi và ca qua cáp không đổi.
- **Còn lại.** Mức nén 80 nằm trong APK; muốn nét hơn phải build và cài lại app hỗ trợ. Chưa chạy trọn một yêu cầu với cách chụp này.

### [L-268] Topping bấm rồi nhưng không có tick vẫn được báo "đã áp dụng" và vào giỏ thiếu; nút mờ đổi giá bị coi là ô tìm kiếm; AI bấm ô tìm kiếm chung thay vì vào mục (23/12/2026)

- **Triệu chứng (run 8e3f3281, 1a916c5c, 10ffc5dd).** (1) Giỏ thiếu "Topping Thập Cẩm 6 Loại". Cùng một lượt AI đọc hai câu trái nhau: "System applied … Topping Thập Cẩm" và "still to apply … Topping Thập Cẩm". (2) Gõ ghi chú lỗi mà đọc lại màn cũng lỗi thì hệ thống vẫn tick theo màn cũ. (3) Kế hoạch ghi "chọn mục đồ ăn" nhưng AI bấm ô "Tìm món ăn" ở trang chủ; ở 10ffc5dd cú này lọt và ra màn chọn điểm đến của dịch vụ khác. (4) Bước mở món ghi ảnh "trước" chụp từ 3 phút trước.
- **Nguyên nhân gốc.** (1) `_apply_form_selections` tính "applied" là đã bấm xong, không xét `verified` (trace: `tick: null`); sau một lần tạm dừng, `GuardPolicy` cho nút chính đi qua (L-227). (2) `_type_note` và nhánh đọc lại sau khi trang dời không xử lý lần đọc hỏng. (3) AI coi ô có chữ gợi ý "Tìm món ăn" là lối vào mục. Chốt "mục tiêu đã đổi" từng chặn nhầm cú bấm này nên che lỗi. (4) `_apply_pick_selection` không trả ảnh nó đã dùng để bấm.
- **`only_hint_changed` (L-266) quá rộng.** Đo trên 2.440 cặp ảnh trace: 38 lần miễn chặn, chỉ 4 lần là ô tìm kiếm; còn lại là nút "Thêm vào giỏ hàng" mờ đổi giá và ô ghi chú bị cuộn.
- **Cách sửa.** (1) Thêm nhóm `unconfirmed` trong tóm tắt, câu báo cho AI nói rõ chưa xác nhận; nút chính gửi lại lần hai thì `GuardPolicy` trả `ask_user` và `_ask_unconfirmed_picks` hỏi người dùng còn thiếu mục nào, mục thiếu được hệ thống tick lại. Tắt hỏi hoặc trả lời "AI tự chọn" thì giữ cách cũ (cho qua kèm nhắc). (2) Đọc lại hỏng thì xoá danh sách phần tử cũ, bộ tick tự dừng. (3) **Không sửa**, xem dòng đã thử bên dưới. (4) Trả `pre_screenshot_bytes`. (5) `only_hint_changed` đòi icon nhỏ ở đầu ô giữ nguyên ở cả hai ảnh.
- **Hồi quy.** `test_flash_unconfirmed_picks.py`, `test_stale_field_guard.py` (ảnh cắt thật trong `fixtures/rotating_hint/`): đỏ → xanh, có ca đối chứng. Đo lại: 1.498 cặp chỉ còn 3 lần miễn, đều là ô tìm kiếm; ca ô tìm kiếm thứ tư kiểm riêng vẫn được miễn.
- **Đã thử và bỏ.** Ba cách viết lại luật 4 ("ô tìm kiếm không phải là mục…"), đo bằng `scripts/replay_turn.py` trên 6 lượt trang chủ, nhiệt độ 0,7. Số lần bấm ô tìm kiếm: bản cũ 0/48, bản viết dài 13/48 (riêng 8e3f3281 là 12/12), bản ngắn 1/48 và 3/24. Nhắc tới ô tìm kiếm làm AI chú ý vào nó, nên giữ bản cũ.
- **Còn lại.** Phần (3) chưa sửa: phát lại với prompt cũ không ra lỗi gốc (2 trong khoảng 27 run Grab). Chưa rõ vì sao lệnh gõ lỗi sau ~30 s; từ nay log có ghi lý do. Chưa chạy lại trên máy thật.

### [L-269] Người dùng cuộn, tự tick hoặc chuyển trang khi thẻ đang mở, hệ thống vẫn thao tác theo màn cũ; báo thiếu một món thì các món khác bị coi là đủ (23/12/2026)

- **Triệu chứng (soi lại L-268, tái hiện bằng điện thoại giả, chưa gặp trong run thật).** (1) Ba lựa chọn chưa rõ tick, người dùng báo thiếu một: hai cái kia thành `verified`. (2) Sau câu trả lời, hệ thống tick ngay theo `state.indexed_elements` cũ: người dùng cuộn đúng một hàng thì tick nhầm hàng bên cạnh, tự tick rồi thì bị bấm lần nữa. (3) Người dùng sang form khác có một lựa chọn trùng tên thì hệ thống tick vào form đó.
- **Nguyên nhân gốc.** Thời gian chờ người dùng không được coi là lúc màn có thể đổi, dù L-260 và L-266 cùng gốc này. Thẻ một đáp án không phân biệt "không nhắc tới" với "đã đủ". Ô vuông đã tick vẫn bị bấm (bỏ tick rồi tick lại).
- **Cách sửa.** `after_wait.py`: `_read_after_wait` chụp một ảnh sau câu trả lời, ảnh khác thì đọc lại màn, đọc hỏng thì bỏ danh sách cũ; `_form_still_open` xét còn đúng form không; `tap_still_aims` chỉ cho cú bấm dự định trước thẻ đi tiếp khi vẫn cùng màn, cùng nút, cùng chỗ. Nối vào `system_card`, thẻ form, thẻ chọn món, thẻ mục trùng tên, thẻ giỏ cũ. `unconfirmed_picks.py`: trước khi hỏi thì tự tìm lại từng hàng theo bản đồ form (thấy tick thì xong, thấy ô trống thì tick, không rõ mới hỏi); thẻ chọn nhiều, kèm tên nhóm; mục không được nhắc giữ nguyên chưa xác nhận. Tự bấm lại một lần mỗi mục, chỉ tính cú đã tới máy; tìm không thấy có giới hạn riêng là hai lần; hết lượt thì để người dùng tự bấm.
- **Hồi quy.** `test_flash_after_wait.py` chạy chuỗi trên ảnh vẽ thật (`flash_phone.py` nay vẽ màn và bấm theo vị trí). Tắt phần đọc lại: 8 ca đỏ; trả lại cách tự xác nhận: 1 ca đỏ. Đối chứng: không ai chạm máy, và form đã xác nhận đủ thì không thêm lượt AI, lần đọc màn hay thẻ.
- **`score_runs.py`** tách AI muốn gì, cú bấm có được gửi không, màn sau đó hiện gì (trước đây lời AI nói bị trình bày như kết quả).
- **Còn lại.** Chưa chạy trên máy thật. Thẻ "Cho bấm lần này": xem L-270.

### [L-270] Ghi chú trên thẻ form không được gõ khi người dùng đã cuộn lúc thẻ mở; cho phép bấm một lần nhưng trang đã đổi vẫn bấm (23/12/2026)

- **Triệu chứng.** (1) Run 8e3f3281: thẻ form mở ở giây 66,7 (tính từ lúc mở món), trả lời ở giây 112,9, ghi chú `xx` không được gõ, ảnh đầu tiên sau đó ở giây 151,4; AI bị nhắc gõ `xx` hai lần. (2) Thẻ "Cho bấm lần này": sau câu trả lời chỉ so ảnh tại chỗ nút, nên nút giống hệt trên trang khác (hoặc cùng trang nhưng tổng tiền đã đổi) vẫn được bấm.
- **Nguyên nhân gốc.** (1) Trước thẻ, màn ở cuối form và chưa chọn size. Sau thẻ, màn ở đầu form và size L đã chọn. Hệ thống không ghi cú vuốt hay cú bấm nào như vậy, nên nhiều khả năng người dùng đã thao tác trong lúc thẻ mở (suy ra từ ảnh và giờ, không có log xác nhận). Hệ thống nhắm ô ghi chú ở chỗ cũ rồi bỏ. Không phải do chốt an toàn hết hạn 30 giây: `tap_safety_judge.jsonl` của run không có lần nào hết hạn. (2) Câu "cho bấm" được hiểu là cho nút, không phải cho màn người dùng đang xem.
- **Cách sửa.** (1) Đọc lại màn sau thẻ (L-269); ô ghi chú hoặc bộ "− số +" không còn trên màn thì `_scroll_to_extra` cuộn xuống cuối form, thấy thì gõ, hết trang thì dừng. (2) `_moved_since_asked` so cả trang (bỏ thanh trạng thái); khác thì không bấm, để AI nhìn lại, và không nhớ sự cho phép đó.
- **Hồi quy.** `test_flash_after_wait.py`, `test_flash_form_safety_and_extras.py`: bỏ hai phần sửa thì 6 ca đỏ. Đối chứng: đồng hồ đổi phút vẫn bấm; ô đang trên màn thì không cuộn.
- **Còn lại.** Chưa rõ lệnh gõ mất thời gian vào bước nào (run cũ không ghi); log từ L-268 sẽ cho biết. Chưa chạy trên máy thật.

### [L-271] Form địa chỉ có bàn phím đang mở: AI bấm nút xác nhận mà không hỏi người dùng (23/12/2026)

- **Triệu chứng.** Run 5157f50d step 36: trang mở ra đã có con trỏ trong ô nhập và bàn phím mở (AI không bấm vào ô). AI bấm "Xác nhận địa chỉ" ngay, app báo lỗi đỏ, thẻ hỏi chỉ hiện ở lượt sau.
- **Nguyên nhân gốc.** Bàn phím đẩy nút chính lên 53% chiều cao màn, còn `is_bottom_cta` cần từ 80%, nên `_unasked_form_groups` và `_required_field_tap` đều bỏ qua. Nhóm radio cũng bị bàn phím che.
- **Cách sửa.** `system_ask._look_under_keyboard` (runner gọi trước `_system_ask_args`): nút rộng, nằm cuối trang, dưới một ô nhập, và `_keyboard_shown` xác nhận bàn phím mở → Back đóng bàn phím, đọc lại màn, tìm lại nút theo tên rồi để các chốt có sẵn xét. Không có gì phải hỏi thì bấm luôn trong cùng lượt.
- **Hồi quy.** `test_flash_form_under_keyboard.py`: 3 ca đỏ trên code cũ, 5 ca xanh sau khi sửa. Đối chứng: không có bàn phím, nút đáy bình thường, gợi ý dưới ô tìm kiếm.
- **Chi phí.** Mỗi lần bấm nút form khi bàn phím mở tốn thêm một phím Back và một lần đọc màn.
- **Còn lại.** Chưa chạy trên máy thật.

### [L-272] AI bấm lệch vào ô không tên bị chặn dù hệ thống biết mục đúng; giao diện không báo lần hệ thống chặn (23/12/2026)

- **Triệu chứng.** AI mô tả "Đồ ăn" nhưng trỏ vào icon không tên bên cạnh; hệ thống biết "Đồ ăn" là mục số mấy mà vẫn bắt AI làm lại một lượt. Trên giao diện, cú bấm bị hệ thống chặn chỉ hiện "Failed" như lỗi thiết bị; lời báo xong bị từ chối thì không hiện gì.
- **Nguyên nhân gốc.** `_mis_aimed_tap` chỉ biết từ chối. Bước trong trace không ghi ai là bên chặn, còn `report_task_status` không tạo bước.
- **Cách sửa.** `_mis_aimed_tap` đổi đích khi đủ mọi điều kiện: ô bị trỏ không có tên và không thuộc thẻ nào, không phải nút cộng, không phải `input_text`, mô tả trùng hẳn tên một mục (`tap_targets.names_exactly`), chỉ một mục mang tên đó, mục đó không phải nút đáy. Còn lại vẫn chặn như cũ. `block_notice.step_notice` ghi `extra_metadata.system_notice` (`blocked` / `corrected` / `taken_over`), `publish_report_refusals` ghi trace `system_block`; `system-notice.util.ts` đổi thành câu tiếng Việt.
- **Số liệu.** Trong 25 lần chặn loại này đã ghi, 11 lần đủ điều kiện để tự sửa.
- **Hồi quy.** `test_flash_block_notice.py`: ca đổi đích đỏ trên code cũ, xanh sau khi sửa; đối chứng: ô có tên, mô tả thừa chữ, cú bấm bình thường. Bốn ca trong `test_flash_mis_aim.py` đổi từ "bị chặn" sang "bấm đúng mục" vì hành vi đổi có chủ ý.
- **Còn lại.** Chưa chạy trên máy thật. Run cũ chỉ hiện được lần chặn của executor vì trace cũ không ghi phần còn lại.

### [L-273] Chụp màn hình qua Wi-Fi vẫn chậm sau L-267: đường JPEG nhanh chưa từng chạy (23/12/2026)

- **Triệu chứng.** Run 5157f50d (sau L-267) vẫn chụp 1,1–2,4 s mỗi ảnh; vài bước mất thêm đúng 2, 4 hoặc 6 s không có dòng log nào giải thích.
- **Nguyên nhân gốc.** `FallbackScreenClient.get_screenshot_jpeg` đọc `self._mode` (không tồn tại) và gọi `self._helper()` (là đối tượng, không phải hàm). Lỗi bị driver bắt ở mức debug nên mọi ảnh đi đường PNG rồi nén lại ở mức 92; đường JPEG của L-267 không bao giờ được gọi. Có từ 15/12. L-267 chỉ test `AccessibilityClient`, không test lớp bọc mà driver dùng. Các khoảng 2 s khớp với ảnh thăm dò của `_wait_screen_settled` hết giờ (2 s mỗi ảnh).
- **Cách sửa.** Lớp bọc gọi thẳng `self._helper.get_screenshot_jpeg`; app hỗ trợ lỗi thì về ảnh thường như cũ. Nhãn "screen capture" / "ADB" đổi tên vì gồm cả chờ màn đứng yên và đọc chữ.
- **Bằng chứng.** Bảng lượng tử của ảnh đã lưu: 90/90 ảnh của run là mức 92, ảnh của app hỗ trợ phải là mức 80.
- **Hồi quy.** `test_screen_client_factory.py`: 3 ca đỏ trên code cũ, xanh sau khi sửa.
- **Bài học.** Test đường nhanh phải đi qua đúng lớp mà lúc chạy dùng; đường dự phòng im lặng cần có dấu hiệu để biết nó đang được dùng.
- **Còn lại.** Chưa đo lại trên máy thật.

### [L-274] Bảng thời gian gộp chờ, chụp và đọc màn thành một số; bước hệ thống tự làm không có số nào (23/12/2026)

- **Triệu chứng.** Giao diện hiện "ADB 26,9 s" nên tưởng chụp ảnh mất mấy chục giây. Các bước tự cuộn / tự tick (25/46 bước của run 5157f50d) không ghi thời gian từng phần.
- **Cách sửa.** `utils/step_clock.py`: ghi khoảng thời gian tại các chỗ dùng chung (driver chụp ảnh, `build_svg_observation`, `ActionSession.call`, `_wait_screen_settled`, `RobustChatModelWrapper`, `wait_for_user_choice`); `DataEngine.record_step` gom lại vào `extra_metadata.phases` nên bước nào cũng có. Việc chồng nhau chỉ tính một lần, phần không ai nhận là "Khác". Hiện ở đầu mỗi bước, trong bảng "Thời gian" và ở `python -m artemis.utils.timing_report`.
- **Hồi quy.** `test_step_clock.py` (có ca chạy qua phiên MCP thật với ảnh thật), `test_timing_report.py`, `step-phases.util.spec.ts`.
- **Còn lại.** Run cũ không có số này. Chưa chạy trọn một yêu cầu trên máy thật.

### [L-275] Máy thiếu model đặt tên icon thì đọc màn bị lỗi; cài từ wheel không có bộ đọc ảnh (24/12/2026)

- **Triệu chứng.** Thiếu file Dekho (bị gitignore, máy mới clone không có), màn có icon không chữ làm `convert` ném lỗi `NO_SUCHFILE`. Cài từ wheel thì `svg_observation` không tìm thấy bộ chuyển đổi.
- **Nguyên nhân gốc.** `IconDekho()` không mở file lúc tạo mà chờ tới cú đọc đầu, nên `try` trong `icon_names._load` không bắt được. Code chạy thật nằm ở `benchmarks/`, nạp bằng `sys.path`, kể cả hai hàm trong `test_wire_llm.py`; `setup.py` không đóng gói thư mục đó.
- **Cách sửa.** Chuyển nguyên bộ chuyển đổi sang `artemis/vision/svg_convert/` (không đổi luật hay ngưỡng), hai hàm kia sang `wire_svg.py`. `choice_cnn.onnx` đi kèm gói; Dekho và SigLIP 2 nằm ở `<app dir>/models/icons`, cài bằng `python -m artemis.vision.svg_convert.icon_models --from <thư mục>`. `icon_names._load` kiểm file trước khi mở; `IconModelProbe` báo trong `artemis doctor`.
- **Hồi quy.** `test_svg_icon_models.py` (thiếu model vẫn đọc được màn; code cũ ném `NO_SUCHFILE`). So trước/sau bằng `benchmarks/svg_snapshot.py`: 126 màn, 147 lần đọc, 0 khác.
- **Bài học.** Bước "tuỳ chọn" phải được thử ở trạng thái thiếu thật; `try` quanh hàm tạo không bảo vệ việc nạp trễ.
- **Còn lại.** Wheel cài từ PyPI kéo nhầm gói `artemis-client` của người khác (trùng tên); phải cài kèm wheel của `packages/artemis-client`.

### [L-276] Tự tick sai món khi trang tự nhảy giữa lúc tick, vẫn báo đã chọn đúng (24/12/2026)

- **Triệu chứng.** Run 758919ec bước 31–33, 57–58: "Trân châu khoai môn" được báo đã chọn, thực tế tick "Pudding phô mai"; trượt công tắc trong form địa chỉ.
- **Nguyên nhân gốc.** `form_applier._apply_form_selections` bấm theo toạ độ đọc trước khi trang nhảy (bàn phím đóng, dòng mới hiện) và ghi `verified` cho radio/chip hoặc khi không có ảnh mà không cần thấy tick. Cú bấm "khôi phục" cũng dùng toạ độ cũ.
- **Cách sửa.** `row_hold.RowNames` so phần tên của hàng sắp bấm và các hàng quanh nó với ảnh lúc đọc màn; lệch thì đọc lại màn, tìm theo tên + nhóm. Chỉ `verified` khi thấy tick và tên vẫn đúng chỗ. Lần xét cuối so tên + nhóm. Bỏ cú bấm khôi phục.
- **Số liệu.** 293 cặp ảnh cũ: bắt 22/22 lần hàng đã dời, 0 báo nhầm trong 258 lần trang đứng yên. 4 lần còn lại trong 26 lần "đổi nhiều" xem ảnh thì hàng không dời.
- **Hồi quy.** `test_flash_page_jump.py` (ảnh thật, `tests/fixtures/page_jump/`): 3 ca đỏ trên code cũ vì bấm nhầm món / nhầm nhóm, xanh sau khi sửa. `test_flash_form_applier.py` và `test_flash_user_choice.py` đổi mỗi file một ca: không có ảnh thì là "chưa xác nhận".
- **Còn lại.** Chưa chạy trên máy thật.

### [L-277] Đã gõ ghi chú mà báo chưa nhập; AI nhận màn trước khi hệ thống gõ (24/12/2026)

- **Triệu chứng.** Run 758919ec bước 48, 50, 62: chữ đã nằm trong ô nhưng hệ thống nói chưa điền, AI gõ lại.
- **Nguyên nhân gốc.** Đọc lại ô theo tên, trong khi ô có chữ thì tên biến thành chữ đó kèm bộ đếm "n/255". Sau khi hệ thống tự gõ, lượt sau vẫn dùng ảnh và danh sách mà công cụ trả về trước đó.
- **Cách sửa.** `form_box_text.TypedBox` nhớ ô (vị trí, tên, chữ gợi ý) lúc gõ rồi đọc lại đúng ô đó. `observe()` ghi `ctx.last_look`; `runner._screen_as_left` đưa lần đọc mới nhất cho lượt sau, không đọc thêm.
- **Hồi quy.** `test_flash_typed_box.py` (5 ca đỏ trên code cũ), `test_flash_runner_ledger.py::test_the_next_turn_starts_from_the_screen_the_system_left`.
- **Còn lại.** Chưa chạy trên máy thật.

### [L-278] Hỏi quyền vị trí 2 lần; chọn "Bật" mà không bấm vì nút bị ghi "already selected" (24/12/2026)

- **Triệu chứng.** Run 758919ec bước 4–6: người dùng trả lời hai thẻ cho cùng một hộp thoại quyền.
- **Nguyên nhân gốc.** Thẻ do AI hỏi trước không được tính là đã trả lời, vì chốt chỉ đếm từ cú bấm đầu tiên. Nút tô màu của hộp thoại đi qua bộ tick form nên bị coi là lựa chọn đã chọn sẵn và không được bấm.
- **Cách sửa.** `permission_guard._settle_permission_dialogs` hiện thẻ ngay giữa hai lượt AI, `_press_dialog_button` tự bấm nút người dùng chọn (bấm lại tối đa 1 lần khi hộp thoại vẫn còn). Chỉ hỏi máy cửa sổ nào đang mở khi màn giống hộp thoại (`looks_like_dialog`). Hộp thoại quyền không đi qua bộ tick form; thẻ không có dòng "để AI tự chọn".
- **Bổ sung.** Cách nhớ câu trả lời của mục này đã thay ở L-284.
- **Hồi quy.** `test_flash_permission_on_sight.py`: 8 ca đỏ trên code cũ. Đối chứng: hộp thoại khác cùng nút vẫn hỏi, "Tôi tự thao tác" thì không bấm, hộp thoại đã đóng trong lúc chờ thì không bấm, màn thường không tốn lệnh hỏi máy.
- **Còn lại.** Chưa chạy trên máy thật.

### [L-279] Chờ vô ích 27 giây trên form đã điền xong và đang đứng yên (24/12/2026)

- **Triệu chứng.** Run 758919ec bước 60: hệ thống gõ xong, AI tưởng form đang gửi nên gọi `wait_for_screen_change` và chờ hết giờ.
- **Nguyên nhân gốc.** Lời báo không nói form chưa được gửi. Lệnh chờ không phân biệt trang đứng yên với trang đang tải.
- **Cách sửa.** Lời báo trong `form_error_ask.py` nói rõ form chưa gửi lại, không có gì đang tải. `AdbActuator.wait_for_screen_change` với `after="my_action"` trả về sau 8 giây (`STILL_PAGE_S`) khi trang có nội dung (`screen_diff.shows_content`) và không có gì chuyển động (`something_moves`). `after="external"`, màn trắng, khung tải và vòng xoay vẫn chờ đủ.
- **Số liệu.** Trace cũ: thay đổi chậm nhất sau thao tác của mình là 6,6 giây, nên không cắt ở 5–6 giây.
- **Hồi quy.** `test_wait_still_page.py`: 2 ca đỏ trên code cũ (25,5 giây), 4 ca đối chứng xanh cả hai bên.

### [L-280] Thẻ chọn món lấy dòng mô tả nhỏ làm tên món (24/12/2026)

- **Nguyên nhân gốc.** `svg_choice._named_line` chọn khối chữ cao nhất; mô tả 2 dòng cao hơn tên 1 dòng.
- **Cách sửa.** So chiều cao một dòng (`_type_size` ước số dòng từ độ dài chữ và khung), bằng nhau thì lấy dòng đậm, rồi dòng trên.
- **Hồi quy.** `test_flash_run_758919ec.py`: "Trà sữa hạnh nhân" đỏ trên code cũ. So tên đọc được trên các màn đã lưu trước/sau: chỉ đúng một tên này đổi.

### [L-281] Thẻ form hiện một nhóm 2 lần, lần sau mang tên ô ghi chú (24/12/2026)

- **Nguyên nhân gốc.** Cú cuộn cuối chỉ dời 410 px và OCR đọc "0" ở màn này, "O" ở màn kia. `_same_line_reading` coi đó là hai dòng khác nhau, một va chạm trên quãng cuộn ngắn đủ để `pair_scroll_shift` trả `None`. Ngoài ra tên ô nhập được cộng điểm làm tiêu đề nhóm (L-251).
- **Cách sửa** (`form_stitcher.py`). "O" đứng riêng đọc như "0". Tên ô nhập không làm tiêu đề cho radio/chip; vẫn làm tên cho công tắc thay cho ô đó. Không thêm luật gộp nhóm giống nhau.
- **Hồi quy.** `test_flash_run_758919ec.py`; đối chứng: "Mức đá" và "Mức đường" cùng lựa chọn vẫn là hai nhóm.

### [L-282] "Hệ thống làm thay" không nói AI định bấm gì và hệ thống đã bấm gì (24/12/2026)

- **Cách sửa.** `block_notice.step_notice` ghi thêm `asked` và `done` (thao tác, mục, ai làm); `system-notice.util.ts` hiện "AI định bấm X → hệ thống đã bấm Y". Bước hệ thống tự cuộn ghi lý do (`why` của `_plain_swipe`). Run cũ thiếu dữ liệu vẫn hiện câu chung.
- **Hồi quy.** `test_flash_block_notice.py`, `system-notice.util.spec.ts`.

### [L-283] Thăm dò form chứng minh hết trang 2 lần, thừa 4,5 giây (24/12/2026)

- **Nguyên nhân gốc.** Lần chứng minh đầu, OCR đọc lệch 3 px nên màn bị coi là đã đổi; lùi đọc bù rồi về đúng màn đó thì lại vuốt chứng minh lần nữa.
- **Cách sửa.** `form_probe._collect_form_groups_across_scrolls` nhớ màn đã chứng minh là cuối trang, về đúng màn đó thì dừng (`page_end_revisited`).
- **Hồi quy.** `test_flash_run_758919ec.py`; đối chứng: về màn khác thì vẫn cuộn tiếp.

### [L-284] Chọn "Tôi tự thao tác" mà AI vẫn bấm nút quyền; câu trả lời của một hộp thoại quyền dùng luôn cho hộp thoại sau (24/12/2026)

- **Triệu chứng.** Review L-278, tái hiện trên điện thoại giả: sau "Tôi tự thao tác" lượt AI kế tiếp bấm "Bật" vẫn được gửi. Hai hộp thoại chỉ khác một chữ thì hỏi 1 lần mà bấm 2 lần.
- **Nguyên nhân gốc.** Câu trả lời nằm rải ở ba biến. "Không chọn nút nào" bị hiểu là "nút nào cũng được". Hộp thoại được nhận ra bằng chữ OCR giống 85%, trong khi hai quyền khác nhau có khi chỉ khác một chữ.
- **Cách sửa.** Một bản ghi duy nhất `dialog_consent.DialogConsent`: hộp thoại nào, trả lời gì, được bấm nút nào; hết hiệu lực khi hộp thoại đổi hoặc đóng. Nhận ra hộp thoại bằng `same_writing`: so nét chữ của phần câu hỏi trên ảnh, bỏ đồng hồ, nút và hình lựa chọn bên trong. Bấm lần hai chỉ khi ảnh chụp ngay trước đó còn đúng hộp thoại; không có ảnh thì không bấm. "Tôi tự thao tác" xong mà hộp thoại còn mở thì hỏi lại, tối đa 3 thẻ rồi mới tới lượt AI. Bỏ `same_question`, bộ đếm câu trả lời theo phiên (L-216).
- **Hồi quy.** `test_flash_permission_on_sight.py`, `test_flash_permission_guard.py`, `test_flash_real_pictures_758919ec.py` (ảnh thật). Đối chứng: OCR đọc sai chữ, đồng hồ đổi, nút đổi màu, đổi lựa chọn bên trong thì không hỏi lại.
- **Còn lại.** Ngưỡng `_OTHER_WORDS` mới đo trên một loại hộp thoại thật. Hộp thoại đổi trong khoảng giữa lần chụp và cú bấm thì không thấy được.

### [L-285] Tự tick: mất ảnh sau cú bấm thì mục kế tiếp dùng vị trí cũ; trang trượt muộn tick thừa món mà không báo (24/12/2026)

- **Nguyên nhân gốc.** Không chụp được ảnh thì `form_applier` lấy lại ảnh trước cú bấm, nên trang trông như đứng yên. Trang trượt sau lần kiểm cuối thì cú bấm rơi vào hàng khác, không ai so hàng nào được bật thừa.
- **Cách sửa.** Không có ảnh để đo thì đọc lại màn trước cú bấm kế. `ExtraTicks` so các lần đọc màn vốn có: hàng đang trống mà bật lên, người dùng không chọn, thì ghi vào `extra` và báo AI bỏ. Không chụp thêm ảnh nào trên đường chạy bình thường.
- **Hồi quy.** `test_flash_page_jump.py`. Máy giả trong ba file test tick giờ trả ảnh sau cú bấm: trước đây chúng xanh nhờ chính chỗ lấy lại ảnh cũ.

### [L-286] Ô nhập trên thẻ: màn đọc ra số khác mà không báo AI; lời nhắn chờ nói quá điều hệ thống thấy (24/12/2026)

- **Cách sửa.** `card_fields._card_fields_note` kèm cảnh báo số khác như hai đường gõ kia. Lời nhắn dừng chờ sớm (`adb.py`, `STILL_PAGE_S`) chỉ nói không thấy thay đổi, app vẫn có thể đang xử lý.
- **Hồi quy.** `test_flash_card_fields.py`, `test_wait_still_page.py`. Thêm ca đối chứng cho L-281: lựa chọn "O" và "0" trên cùng màn vẫn là hai.

### [L-287] Gemini treo, tác vụ chết sau 180 giây vì gọi lại đúng key đang treo (24/12/2026)

- **Triệu chứng.** Run `532fc83d`: "LLM call timed out after 180 seconds", dù key khác vẫn trả lời dưới 3 giây.
- **Nguyên nhân gốc.** Timeout không đổi key (`services/llm.py`). Mỗi lần chờ 60 giây, thử lại cùng key tới khi chạm trần 180 giây của lượt. Log không ghi key nào treo.
- **Cách sửa.** `_skip_hanging_google_key` + `GeminiKeyPool.skip_key`: timeout (kể cả 504 từ máy chủ) thì chuyển ngay sang key kế tiếp, không khoá key chậm. Lượt chính của Flash chờ Gemini tối đa 30 giây (`runner._GEMINI_TURN_TIMEOUT_S`); model chạy trên máy giữ giới hạn cũ. Mỗi key còn dùng được đều được thử một lần rồi mới tạm dừng; trần thời gian của lượt tính theo số key (`runner._turn_time_limit`). 503 và khi chỉ có 1 key thì giữ key, chờ rồi thử lại như cũ.
- **Sửa lại lần hai.** Bản đầu giữ giới hạn 3 lần gọi nên run `74b34e17` dừng khi mới thử 3 trong 12 key (4 ca mới đỏ → xanh). Gửi lại yêu cầu của run đó 24 lượt trên 12 key: đều có trả lời trong 0,9–1,9 giây, nên lỗi là Google nghẽn từng lúc, không phải do key.
- **Hồi quy.** `tests/unit/llm/test_gemini_key_timeout.py`: 5 ca đỏ → xanh, 3 ca đối chứng. Máy chủ giả bị treo, giới hạn 3 giây: đổi key và có kết quả sau 3,1 giây.
- **Đo với key thật.** 24 lượt gọi trên 12 key, `gemini-3.1-flash-lite`: 1 lượt treo thật (về dưới dạng 504), tự đổi key, xong sau 30,8 giây; 24/24 có trả lời, không key nào bị khoá. Lượt treo rơi vào key vừa chạy tốt trước đó.
- **Sửa kèm.** `reliability._RATE_LIMIT_MARKERS` nhận cả "resource exhausted" viết cách; trước đây lỗi hạn mức viết kiểu này bị coi là không rõ, làm `test_run_with_recovery_auto_key_switch` kẹt vô hạn.
- **Còn lại.** Chưa chạy cả tác vụ trên điện thoại thật.

### [L-288] Thẻ hiện lựa chọn và món bị lặp, tên lạ ("Z7", "1914"), nhiều topping dính thành một; mục đã chọn không được tick (24/12/2026)

- **Triệu chứng.** Run `36ef56da`: thẻ topping có 16 mục thay vì 11, mục số 8 là tên của 4 hàng ghép lại; "Không đá" người dùng chọn không tìm thấy; thẻ món lặp món và thiếu hai món.
- **Nguyên nhân gốc.** (1) VietOCR chỉ có chữ Latin nên đọc chữ Hán thành chữ bịa, mỗi màn một kiểu: cùng một hàng thành hai. (2) `merge_paragraphs` chạy trước khi biết ô tick, hàng sát nhau như các dòng của một đoạn nên bị gộp.
- **Cách sửa.** Dòng VietOCR không chắc được đọc lại bằng model tiếng Trung có sẵn của RapidOCR (`utils/foreign_script.py`), chỉ để biết chỗ nào là chữ Hán; phần tiếng Việt vẫn do VietOCR đọc. Chữ Hán bỏ khỏi tên (`_without_han`), trừ trang tiếng Trung và khi hai tên chỉ khác nhau ở chữ Hán. `choice_controls.split_by_controls` cắt đoạn theo ô tick.
- **Hai món bị thiếu.** Bộ nhớ danh sách có đủ (dựng lại bằng code cũ), nên nhiều khả năng AI loại vì tên lẫn chữ bịa (`_settle_doubtful_rows`); chưa có log xác nhận.
- **Hồi quy.** `test_flash_run_36ef56da.py` trên 6 ảnh thật của run.

### [L-289] Giá thêm bị đọc sai dấu: "+8.000" thành "48.000", "+5.000" thành "-5.000" (24/12/2026)

- **Nguyên nhân gốc.** VietOCR yếu ở dấu và số. Gặp trên nhiều màn cũ, không liên quan chữ Hán.
- **Cách sửa.** `foreign_script.read_again`: số tiền đủ dạng hàng nghìn, cùng các chữ số và model kia chắc >= 0,95 thì lấy theo model kia.
- **Hồi quy.** `test_an_extra_price_keeps_its_plus`.

### [L-290] Cuộn trang thì phần lớn dòng chữ bị đọc lại dù đã đọc ở màn trước (24/12/2026)

- **Nguyên nhân gốc.** Bộ đệm dòng chữ so cả hộp OCR, hộp này lệch vài px sau khi cuộn.
- **Cách sửa.** `_line_vec` / `_cache_lookup` so nét mực cắt sát chữ; `same_line` (L-183) vẫn quyết định theo từng ký tự. Đo trên 16 màn của run: trúng 37% → 63%. Trên 138 ảnh, 1.708 lần dùng lại: không thấy lần nào lấy nhầm chữ.
- **Hồi quy.** `test_rows_that_only_scrolled_are_not_read_again`, `test_svg_line_cache.py`.

### [L-291] Tự tick không thấy mục thì cuộn lên xuống giữa hai màn tới khi hết 30 giây (24/12/2026)

- **Cách sửa.** `FormProgress.returns`: quay lại cùng một màn lần thứ ba mà không có gì mới thì dừng và báo mục còn thiếu.
- **Hồi quy.** `test_going_back_and_forth_between_two_screens_ends_before_the_idle_window`.

### [L-292] OCR đọc ký hiệu và chữ lạ thành chữ bịa: "★ Quán" thành "4 Quán", "$$" thành "SS", icon thành số cạnh chữ (24/12/2026)

- **Triệu chứng.** "4 Dưới 18.000đ", "17:46 4 1", "4.7 (467) - SS", "test Wexample com"; chữ Hàn, Nhật ra "HISTIES", "1011001".
- **Nguyên nhân gốc.** VietOCR không có các ký hiệu và chữ này trong bảng chữ, nên luôn chọn chữ gần giống nhất.
- **Cách sửa.** `foreign_script._settle` so dòng không chắc với model thứ hai theo chữ bỏ dấu: ký hiệu `$` `@` `★` lấy theo model kia khi nó chắc và đúng vị trí; từ đứng ở đầu/cuối mà model kia không thấy thì bỏ; hai bên gần như không có chữ chung (< 0,35, từ 4 ký tự) thì là `UNREAD`. `★` đầu dòng phải được model icon xác nhận (`ocr_symbols.starts_with_star`). `img_to_svg.settle_labels` thay tên ở **bước cuối**: các bước dò hình cần chữ gốc, vì chính chữ sai ("4", "Đ") cho biết ở đó có icon; bỏ sớm thì mất cả nút quay lại. Hàng không đọc được giữ ô, tên thành "(unread text)".
- **Giới hạn.** Chữ Thái, Nga và dòng chữ lạ dưới 4 ký tự vẫn lọt: siết thêm thì mất chữ tiếng Việt.
- **Hồi quy.** `test_ocr_second_look.py`.

### [L-293] Hết trang vẫn cuộn ngược, thẻ form lặp nhóm và đưa radio vào ô ghi chú (24/12/2026)

- **Triệu chứng.** Run `48bcaeb0` có 3 nhóm nhưng thẻ hiện 5 nhóm. Sau khi bộ vuốt xác nhận hết trang, hộp chữ trên một hàng lệch 1–2 px.
- **Nguyên nhân.** So khớp toạ độ tuyệt đối coi đây là màn mới. Không có neo dịch chuyển nên probe lùi tìm hàng bị bỏ qua. Màn lùi nằm trên vùng đã đọc, bị ghép thêm vào cuối.
- **Sửa.** `form_probe._collect_form_groups_across_scrolls` dùng `_same_form_viewport` khi bộ vuốt báo hết trang. Neo giữa màn phải đứng yên, các hàng phải cùng chữ, cùng thứ tự và chỉ lệch nhẹ. Dừng trước bước tìm khoảng trống. Có thêm hàng vẫn giữ đường đọc bù.
- **Hồi quy.** `test_flash_form_end.py::test_jitter_at_bottom_keeps_the_note_out_of_choice_groups` đỏ với 2 nhóm thừa → xanh với 11, 5, 5 lựa chọn và 5 lần vuốt xuống. `test_flash_run_758919ec.py` kiểm thêm rung 3 px và ca xuất hiện hàng mới. Đối chiếu điều kiện dừng trên 792 lượt vuốt xuống của 109 probe cũ, chỉ đổi ở `48bcaeb0` và `758919ec`.

### [L-294] Mô tả lựa chọn trên thẻ form lặp tên của chính nó (24/12/2026)

- **Nguyên nhân.** Cùng một nhãn có ở control và dòng chữ cùng hàng. `form_stitcher._screen_items` coi dòng chữ là mô tả.
- **Sửa.** Đánh dấu đã dùng dòng chữ khớp toàn bộ tên sau chuẩn hoá, giữ chi tiết khác và phần nối tên.
- **Hồi quy.** `test_control_label_is_not_its_own_description` đỏ với 4 tên lặp ở màn đầu `48bcaeb0` → xanh. `test_a_different_detail_on_the_same_row_survives` giữ chi tiết khác.

### [L-295] Cuộn ngược ở cuối form khi OCR đổi chữ, mất icon hoặc đổi độ đậm (24/12/2026)

- **Gốc lỗi.** L-293 so toàn bộ phần tử theo thứ tự và chữ chính xác. Hai lần đọc cùng vị trí trong `36ef56da` khác cả chữ lẫn số phần tử.
- **Sửa.** `form_probe._same_form_viewport` chỉ xét khi bộ vuốt báo hết trang. Giữ kiểm tra neo giữa màn, đối chiếu vị trí và nhãn control bằng `_same_line_reading`, bỏ icon và kiểm tra hàng mới. Không bỏ qua số khác trong nhãn.
- **Đỏ → xanh.** `test_jitter_at_bottom_keeps_the_note_out_of_choice_groups` trên `48bcaeb0` với lỗi dấu, mất icon, thêm hậu tố từng hiện 5 nhóm, nay đúng 3 nhóm và đủ 21 tên theo thứ tự. `test_noisy_end_still_distinguishes_a_new_option` dùng SVG lưu từ `36ef56da`, đổi 50 thành 60 vẫn phải đọc tiếp. `test_same_bottom_after_rereading_both_real_screens` chạy lại bộ đọc ảnh trên hai ảnh thật.

### [L-296] Mất neo làm hàng cuối nhóm trước chen vào nhóm sau, tự tick dùng quãng cuộn khác thẻ (24/12/2026)

- **Gốc lỗi.** Bỏ màn giữa trong `48bcaeb0` làm mất neo. Khi đó `_dedup_and_order` tự cộng 65% chiều cao màn, đưa một topping vào nhóm đá. Bộ áp lựa chọn tự đo lại, lệch 19 px ở cuối `caa16367`.
- **Sửa.** `form_stitcher.stitch_and_group` lưu độ dịch, vị trí và đoạn trên từng màn đã lọc thanh ghim. `_dedup_and_order` và `_group_segment` chỉ so toạ độ trong một đoạn. `form_probe._collect_form_groups_across_scrolls` cảnh báo khi có đoạn mất neo. `form_applier.probe_screen_segments` dùng lại độ dịch đã lưu, không dùng một neo đơn để lập quãng vuốt dài.
- **Giới hạn.** Đoạn chỉ có lựa chọn thiếu tiêu đề có thể tiếp tục nhóm chọn nhiều có luật nếu cùng kiểu, cùng cột và vị trí đầu/cuối phù hợp. Đây là suy luận, vẫn cảnh báo thiếu dữ liệu. Dãy nút ở đáy trùng cả nhãn và khung được giữ một lần.
- **Đỏ → xanh.** `test_a_missing_middle_screen_cannot_move_an_option_into_the_next_group`, `test_applier_keeps_the_same_position_for_repeated_bottom_screens`, `test_fixed_pair_below_moving_text_appears_once`. Ca đối chứng `test_probe_merges_same_title_missing_rule_and_split_headerless_tail` giữ phần tiếp theo của nhóm.

### [L-297] OCR đọc lệch một chữ số là thẻ form lại thừa nhóm: đo quãng cuộn bằng ảnh (24/12/2026)

- **Triệu chứng.** Trên dữ liệu `48bcaeb0`, màn cuối đọc "0% đường" thành "O% đường" hoặc "50%" thành "5O%" thì thẻ ra 5 đến 7 nhóm thay vì 3. Form 3 ly `f8fa4fee` thiếu 9 topping của ly 3 và thừa một nhóm không tên.
- **Gốc lỗi.** Vị trí màn trên trang suy ra từ tên hàng do OCR đọc, nên một chữ sai làm hệ thống không biết trang đứng yên, cuộn bù ngược rồi nối màn đó vào cuối. Các nhóm có lựa chọn trùng tên ("Ít", "Không") còn làm neo ra quãng cuộn sai.
- **Sửa.** `scroll_picture.page_move` so nét vẽ của hai ảnh, tên hàng chỉ kiểm chéo khi ảnh chưa đủ rõ, không rõ thì trả `None`. `PageTrack` giữ vị trí từng màn kể cả khi cuộn ngược, `page_order` xếp màn theo trang. `form_stitcher._in_same_place` coi hai lần đọc ở cùng chỗ là một hàng dù chữ khác. `_without_half_read_rows` bỏ dòng bị cắt nửa và nhãn luật bị nhận nhầm. `_has_unnamed_control` và đoạn mất vị trí làm thẻ báo có thể thiếu. Thiếu ảnh thì dùng lại đường neo cũ (L-293 đến L-296).
- **Bất biến.** Phải giới hạn hướng dò theo hướng vuốt: Ly 2 và Ly 3 vẽ giống hệt nhau, dò cả hai hướng thì ảnh khớp tuyệt đối ở quãng sai.
- **Đo.** 773 cặp màn cũ: 617 khớp neo, 7 khác neo (neo sai), 137 cặp neo không đo được thì ảnh đo được, 12 không rõ. 15 form đọc lại từ 176 ảnh qua cả vòng cuộn: 14 giống bản trước, `f8fa4fee` đủ lại 23 topping cho cả ba ly.
- **Giới hạn.** OCR sót hẳn cả ô chọn lẫn tên ở mọi màn thì không biết là thiếu. Tên AI tự đưa khác tên OCR thì giữ cả hai dòng, vì có thể là hai món thật.
- **Đỏ → xanh.** `tests/unit/agents/test_flash_scroll_picture.py`. Ca đối chứng: hàng chỉ đọc được ở lần thứ hai vẫn được giữ, không ai biết vị trí thì báo thiếu.

### [L-298] Vuốt đóng bảng khuyến mãi đầu run báo lỗi `'McpActionExecutor' object has no attribute '_held_drag'` (24/12/2026)

- **Gốc lỗi.** `_held_drag` chỉ được gán trong nhánh cuộn trang của `_translate_swipe`; kéo thanh nắm bảng, thanh trượt và banner trả về trước đó, nên lần vuốt đầu chưa có biến, lần sau dùng nhầm cách vuốt của lần trước.
- **Sửa.** `action_executor._translate_swipe` đặt lại `_held_drag` ngay đầu hàm.
- **Đỏ → xanh.** `tests/unit/agents/test_drag_handle.py::test_a_sheet_dragged_shut_is_not_read_as_a_held_page_scroll`.

### [L-299] Form có nhiều nhóm giống hệt nhau (combo 5 ly): tự tick lạc nhóm, báo "không tìm thấy", trả trang về giữa chừng (24/12/2026)

- **Triệu chứng.** Trên máy thật, combo 5 ly chỉ tick được 3/6 rồi 5/6, dừng với `reached_top` khi trang còn ở ly 2. Đọc form xong, trang trả về dừng ở ly 4 thay vì đầu trang. Combo mua 1 tặng 1 vuốt sai hướng.
- **Gốc lỗi.** Bộ tự tick biết mình ở đâu nhờ tên hàng; ly 1 đến ly 5 có cùng 10 tên nên khớp nhầm ly khác. Phép kiểm "đã về đầu trang" (`same_scroll_position`) cũng khớp nhầm. Hướng vuốt tính theo số thứ tự màn chứ không theo vị trí trên trang.
- **Sửa.** `form_applier.drag_toward_pick` tính hướng và độ dài vuốt theo vị trí mục trên trang. `form_applier._locate_after_drag` dùng quãng `scroll_picture.page_move` đo trên ảnh, bỏ kết quả khớp tên trái với nó. `page_move` nhận thêm `finger`: quãng ngón tay kéo (kéo giữ, trang đi kém ngón tay dưới 6% chiều cao màn) để chọn giữa các chỗ vẽ giống nhau. `_scroll_form_probe_back` theo dõi bằng `PageTrack.at_start`.
- **Đỏ → xanh.** `test_flash_apply_position.py`: trang combo thật ghép từ 12 ảnh, chạy trọn đọc → tick → trả về đầu trang. Chạy lại máy thật: 6/6, và 6/6 trên một combo 4 nhóm nước giống nhau của quán khác.

### [L-300] Thẻ form không có giá cộng thêm của từng lựa chọn; món hết hàng lặp tên trong mô tả (24/12/2026)

- **Gốc lỗi.** `form_stitcher._screen_items` loại mọi dòng bắt đầu bằng "+" để không lấy giá làm tên, nên mất luôn giá. Tên của món hết hàng nằm trong nhãn "tên + trạng thái" nên phép so bằng nhau không bắt được.
- **Sửa.** Dòng "+" là giá thì vào mô tả; dòng là phần đầu của chính nhãn thì bỏ.
- **Đỏ → xanh.** `test_the_card_tells_the_extra_price_of_each_option_and_never_repeats_its_name`.

### [L-301] Tiêu đề nhóm xuống hai dòng: thẻ chỉ còn dòng cuối ("đậu)") và mất luật "tối đa 6" (24/12/2026)

- **Gốc lỗi.** Bộ đọc ảnh lúc gộp hai dòng thành một khối, lúc để rời. Để rời thì dòng gần lựa chọn nhất thành tên nhóm; gộp thì khối cao bị coi là đoạn mô tả.
- **Sửa.** `svg_choice.whole_headings` nối dòng in đậm khi từ đầu của dòng dưới không còn chỗ ở dòng trên. Dùng chung ở `svg_form_groups`, `stitch_and_group` và `visible_group_headings` (thiếu chỗ cuối thì hàng bị gán cho nhóm phía trên). `_rule_text` tìm luật cạnh dòng đầu.
- **Đỏ → xanh.** `test_flash_wrapped_heading.py`; ca đối chứng: hai tiêu đề còn chỗ trống ở giữa vẫn là hai.

### [L-302] Mục app đã chọn sẵn không được tick trên thẻ, bỏ tick cũng không có tác dụng (24/12/2026)

- **Gốc lỗi.** Trạng thái đã chọn có trong SVG nhưng chỉ đi tới thẻ dưới dạng chữ "already selected".
- **Sửa.** `merge_form_options_across_screens` giữ cờ `selected`; thẻ tick sẵn và gửi `unselected_ids` cho mục người dùng bỏ tick. Module `preselected.py` kiểm câu trả lời, `form_applier` bấm bỏ tick và kiểm lại dấu tick. Câu trả lời không có `unselected_ids` (dòng lệnh) thì không bỏ gì.
- **Đỏ → xanh.** `test_flash_preselected.py`, 2 ca trong `user-choice-card.component.spec.ts`. Máy thật: bỏ một, thêm một, giữ một, đúng cả ba.

### [L-303] Danh sách món, quán, sản phẩm trên thẻ sai tên, thiếu mục, trùng mục (24/12/2026)

- **Triệu chứng (máy thật).** Shopee: thẻ lấy chữ in trên ảnh và nhãn làm tên, 0 sản phẩm đúng. Grab: sót quán, lẫn món vào danh sách quán, tên hai dòng bị cắt, "Quán trứ danh Grab" thành món.
- **Gốc lỗi.** Danh sách được tìm theo ảnh thẻ rồi lấy chữ gần ảnh; mỗi app đặt chữ một kiểu. Ghép các màn chỉ theo tên, nên một tên đọc hai kiểu thành hai mục.
- **Sửa.**
  - `vision/text_look.py`: phần tử chữ mang màu chữ, màu nền, cỡ chữ (`ink`, `paper`, `line_h`).
  - `flash/list_cards.py` `text_cards`: tên là nhóm chữ cùng kiểu, lặp lại, có giá hoặc điểm đi kèm; bỏ chữ trên ảnh, nhãn, tiêu đề trang, dải món dưới quán. Trang không có giá/điểm vẫn đọc theo ảnh như cũ; form thì không đọc.
  - `list_memory.py`: nhớ kiểu chữ của tên; ghép thẻ theo vị trí đo trên ảnh (`PageTrack`) trước, theo tên sau; mục do hệ thống thêm có giá, điểm, phút giao trong `detail`.
  - `scroll_picture.page_move`: tên trong phần đầu trang đứng yên không còn chứng minh "trang đứng yên". Trước đó hai quán khác nhau bị gộp làm một.
  - `list_cards.style_across`: trang mỗi màn chỉ có một quán thì học kiểu chữ từ hai màn, rồi đọc lại các màn đã qua. Trước đó danh sách rỗng.
  - Thẻ của một danh sách phải có giá/điểm cùng phía với tên (quán: điểm ở dưới, món dưới quán: giá ở trên). Độ đậm của chữ đôi khi đọc sai nên không dùng một mình.
  - `list_cards._left_out`: chữ đầu dòng hai bị bộ đọc bỏ rơi được trả về tên của nó.
- **Giới hạn.** Thứ tự chữ trong tên bị tách có thể đảo; Lazada còn sót vài mục khi thẻ quảng cáo có cỡ chữ khác.
- **Đỏ → xanh.** `test_flash_list_cards.py` (dữ liệu bốn app), ảnh `shopee_product_grid.jpg`. Kỳ vọng đổi có chủ ý: `test_flash_svg_choice.py` (thứ tự theo hàng, thêm món bị sót), `test_flash_run_5737f914.py` (thêm quán thứ ba có thật trên ảnh), `test_flash_list_choice.py` ("Giao hàng" không còn là món), `test_flash_twin_items_l257.py` (mục đứng một mình cũng có mô tả).

### [L-304] Số tiền đọc sai khi có biểu tượng đứng trước: 39.000 thành 30.000, 17.000 thành 0011.000 (24/12/2026)

- **Gốc lỗi.** Biểu tượng bị cắt chung với số nên VietOCR đọc sai chữ số (độ chắc 11–17%). Model thứ hai đọc đúng nhưng bị bỏ: nó đọc "đ" thành "g" nên không khớp mẫu số tiền, và luật cũ chỉ cho sửa dấu.
- **Sửa.** `utils/foreign_script.py` `_amount`: dòng số tiền VietOCR không chắc thì lấy chữ số của model thứ hai khi mọi chữ số đạt 0,9. "g" chỉ giữ khi cả hai cùng đọc là "g". Dấu "·" sau số được bỏ qua khi so mẫu; "10.0000" (4 số sau dấu chấm) luôn được đọc lại.
- **Đo.** 195 dòng số tiền không chắc của màn cũ: hai model lệch nhau 23 lần, model thứ hai đúng cả 23.
- **Đỏ → xanh.** `test_ocr_second_look.py` (7 ca số tiền, ảnh `prices_after_a_badge.png`).

### [L-305] Trang đang tải với thanh xám mảnh, nhạt không được nhận ra, AI bấm lại nút vừa bấm (24/12/2026)

- **Triệu chứng.** Run 48bcaeb0: bấm "Trà sữa" đã ăn, trang đang tải, AI bấm lần nữa thành bỏ chọn.
- **Gốc lỗi.** Thanh mảnh hơn 1% chiều cao nên không vào SVG; phần đầu trang cao hơn 35% màn nên chữ trên đó bị tính là nội dung.
- **Sửa.** `mcp/loading_wait.py` `pale_bars`: tìm thanh xám nhạt trên ảnh, chỉ khi giữa trang gần như không có chữ; thanh phải trải qua 45–65% màn.
- **Đo.** 3.191 ảnh cũ: báo 10, cả 10 đang tải thật. 184 màn đã tải: 0 báo nhầm. Khoảng 12 ms mỗi lần đọc.
- **Đỏ → xanh.** `test_loading_wait.py` (`pale_skeleton_669f403f.jpg`, 2 ca đối chứng).

### [L-306] Ô ghi chú đã có chữ không hiện trên thẻ; dấu "-" thừa sau tên có chữ Hán ở dòng dưới (24/12/2026)

- **Ghi chú.** `find_note_box` bỏ mọi ô có chữ đậm để tránh nhầm nút. Giờ ô cao mà chữ nằm ở nửa trên là ô nhập; chữ nằm giữa vẫn là nút. Thẻ ghi "Đang có sẵn: …", để trống thì giữ nguyên, gõ mới thì thay.
- **Dấu "-".** `merge_paragraphs` bỏ dòng chữ Hán nhưng để lại dấu nối ở cuối dòng trên.
- **Giới hạn.** Ô chứa nhiều dòng chữ kín quá nửa ô thì chưa nhận ra.
- **Đỏ → xanh.** `test_flash_form_safety_and_extras.py`, `test_flash_run_36ef56da.py`, `user-choice-card.component.spec.ts`. `system.service.spec.ts` hết 7 ca đỏ: test chưa trả lời hai yêu cầu mà service gửi lúc khởi tạo.

### [L-307] Nhóm có tiêu đề 2 chữ cái bị nhập vào nhóm trên, nhãn "Chọn 1" thành một lựa chọn (24/12/2026)

- **Triệu chứng.** Máy thật: nhóm "Ớt" mất tiêu đề, ba lựa chọn của nó nằm trong "Nước Chấm".
- **Gốc lỗi.** `img_to_svg._short_word` chỉ tin chữ 2 ký tự khi khung rộng từ 1,3 lần chiều cao; "Ớt" là 1,25 nên bị vẽ thành icon.
- **Sửa.** `foreign_script.same_word`: hai model OCR đọc giống nhau thì là chữ (`El.word`). Không nới ngưỡng hình học. Ảnh cũ: chữ thật (QC, Ít, HA, he) đều giống, hình và chữ cắt dở đều khác.
- **Đỏ → xanh.** `test_ocr_second_look.py::test_a_two_letter_title_is_a_word_and_starts_its_group` (`two_letter_group_title.jpg`).

### [L-308] Mở danh sách quán giữa một dải món: thẻ liệt kê món của dải thay vì quán (24/12/2026)

- **Gốc lỗi.** `list_cards.py` chỉ bỏ dải món còn sót ở đầu màn khi đã biết có dải khác; logo ít màu được đọc là khối màu nên quán đó không có ảnh.
- **Sửa.** Có quán trên màn thì dải ở đầu màn cũng bị bỏ; khối gần vuông được tính là logo (`_is_flat_logo`).
- **Đo.** 150 màn cũ: danh sách không đổi.
- **Đỏ → xanh.** `test_flash_list_cards.py::test_a_list_opened_at_the_dishes_of_a_shop_that_scrolled_away`.

### [L-309] Bấm từ khoá vô hại cũng bị hỏi "Cho bấm lần này?" vì Gemini treo 30 giây (25/12/2026)

- **Triệu chứng.** Run `fdfbd945` step 6: bấm gợi ý "trà sữa", người dùng phải tự cho phép.
- **Gốc lỗi.** `ask_twice` gọi lần hai sau 6 giây nhưng vẫn trên key đang treo; việc đổi key (L-287) chỉ xảy ra sau 30 giây, đúng lúc bước kiểm hết giờ.
- **Sửa.** Lần gọi đầu còn treo thì `services/llm.leave_slow_google_key` chuyển sang key khác trước khi gọi lần hai; không khoá key nào. Chỉ có một key thì gọi lại như cũ. Vẫn không có trả lời thì vẫn hỏi người dùng.
- **Đỏ → xanh.** `test_gemini_key_timeout.py::test_the_second_call_of_a_short_question_goes_out_on_another_key`; đối chứng: 1 key, trả lời nhanh thì giữ key.

### [L-310] Thẻ chọn món hiện dòng mô tả thay cho tên món (25/12/2026)

- **Triệu chứng.** Run `fdfbd945` step 15: "Kem vani mát lạnh…" thay cho "(Lạnh) Super Sundae Trân Châu Đường Đen (MT)", không có giá.
- **Gốc lỗi.** `svg_choice._text` coi mọi chữ mở đầu "(" và kết thúc ")" là tên icon, nên tên món bị bỏ và dòng dưới thế chỗ. Món đọc theo ảnh (chỉ một món hiện đủ) lại được coi là chắc chắn, không mang theo giá.
- **Sửa.** Tên icon là đúng một cặp ngoặc (`_ICON_NAME`, `scroll_anchor._ICON`). Món đọc theo ảnh là "chưa chắc" và mang đủ các dòng (`rows_with_lines`). Trước khi hiện thẻ, AI chỉ xem **một món mẫu cho mỗi kiểu trình bày** và trả về số dòng của tên và của giá/sao/thời gian; hệ thống áp cho các món cùng kiểu chữ (`_ask_row_lines`). AI không viết lại chữ. Kiểu chữ của tên trùng với dòng khác thì không suy ra cho món khác mà hỏi tiếp, tối đa 3 lượt. Câu mô tả không có số bị bỏ, giá gạch ngang ghi "giá cũ".
- **Đỏ → xanh.** `test_flash_run_fdfbd945.py` (`dishes_fdfbd945.json`).

### [L-311] Thẻ địa chỉ: mất dấu * bắt buộc, ô nhập nằm xa công tắc của nó, gửi rồi mới báo "chỉ chọn một" (25/12/2026)

- **Gốc lỗi.** OCR bỏ hẳn dấu * đỏ, `required_mark` chỉ xét ký tự cuối đã đọc được. Giao diện vẽ mọi ô nhập sau tất cả nhóm và không biết `or_option`.
- **Sửa.** `mark_after`: dấu nhỏ, nhô cao, có màu, đứng ngay sau dòng chữ không màu thì là "*". `merge_text_fields` giữ dấu bắt buộc khi AI đã khai cùng ô. Giao diện đặt ô ngay trên công tắc, bật công tắc thì khoá ô và không gửi chữ, thiếu mục bắt buộc thì báo trước khi gửi.
- **Đo.** 5.540 dòng chữ của 1.047 màn form cũ: 29 dấu *, đều đúng.
- **Đỏ → xanh.** `test_flash_run_fdfbd945.py` (`address_form_red_stars.jpg`), 4 ca trong `user-choice-card.component.spec.ts`.

### [L-312] AI gửi toạ độ pixel thay vì 0–1000: hỏi người dùng "Cho bấm lần này?" với 'point [118, 529]' (25/12/2026)

- **Triệu chứng.** Run `409329d1`: AI muốn tick 5 ô theo đúng tên, gửi pixel của SVG; hai điểm nằm ngoài màn hình, người dùng bị hỏi 4 lần.
- **Gốc lỗi.** `snap_to_named_element` chỉ dời điểm trong 6% chiều cao màn, điểm pixel lệch xa hơn. Điểm trên 1000 không bị từ chối.
- **Sửa.** `tap_targets.from_pixels`: mọi điểm đọc theo pixel đều nằm trên đúng phần tử mà mô tả gọi tên, còn đọc theo 0–1000 thì không, thì đổi thang trước khi qua các chốt. `_resolve_sequence` trả điểm ngoài 0–1000 về cho AI.
- **Đỏ → xanh.** `test_flash_run_409329d1.py`; đối chứng: điểm đã đúng thang, tên không khớp chỗ, thiếu tên.

### [L-313] Bấm ảnh của món có tên ngay bên cạnh vẫn bị chặn "nothing on this screen is called that" (25/12/2026)

- **Gốc lỗi.** `_unseen_target_tap` chặn khi một từ bất kỳ trong mô tả không có trên màn; AI thêm chữ "item" sau tên.
- **Sửa.** `tap_targets.named_beside`: từ 2/3 số từ của mô tả nằm trong một nhãn ngay cạnh hoặc dưới ảnh thì cho bấm.
- **Đỏ → xanh.** `test_flash_run_409329d1.py`; đối chứng: món khác vẫn bị chặn.

### [L-314] Combo cần 6 món, người dùng chọn 1, AI hỏi thêm thì bị chặn "Not asked again" rồi tự chọn (25/12/2026)

- **Gốc lỗi.** `_form_reask_decision` coi nhóm có một lựa chọn là đã trả lời xong.
- **Sửa.** Nhóm còn chỗ (`max_select`) và nút đáy vẫn mờ thì hiện lại thẻ. Không dựa vào chữ "Chọn 6" vì nhóm "tối đa 6" có thể đã đủ. Thẻ hiện "Đã chọn 1/6".
- **Đỏ → xanh.** `test_flash_run_409329d1.py`; đối chứng: nút đã sáng, nhóm đã đủ, nhóm không có giới hạn.

### [L-315] Mục bắt buộc: giao diện cho gửi nhưng máy chủ từ chối; ô bắt buộc đứng riêng bỏ trống không được nhắc (25/12/2026)

- **Gốc lỗi.** Hai nơi tự viết luật riêng.
- **Sửa.** `required_answers.py` ghi vào thẻ mỗi mục được đáp ứng bằng lựa chọn hoặc ô nào, cả hai nơi cùng đọc. Ô đứng riêng chỉ nhắc một lần rồi cho gửi, vì trang có thể có công tắc chưa nhận ra (L-189).
- **Đỏ → xanh.** `test_flash_run_409329d1.py`, `user-choice-card.component.spec.ts`.

### [L-316] Tên món suy từ món mẫu lấy nhầm dòng cùng kiểu chữ; note bị nhắc thiếu sau khi hỏi người dùng (25/12/2026)

- **Tên món.** Bổ sung L-310: chỉ suy ra khi món đích có đúng một dòng cùng kiểu; các món còn lại được hỏi chung trong một câu, tối đa 2 câu mỗi lần.
- **Note.** `has_no_missing_note`: lượt chỉ có `ask_user_choice` không bị nhắc "no progress note". Câu nhắc yêu cầu nói kết quả bước trước, lý do, bằng ngôn ngữ của yêu cầu. Thử với Gemini thật: đã viết tiếng Việt, nhưng thường vẫn không nhắc bước trước thất bại.
- **Đỏ → xanh.** `test_flash_run_409329d1.py`, `test_flash_step_note.py`.

### [L-317] "COMBO 5 LY" bấm vào ảnh của COMBO 7 LY vẫn được cho qua: số trong tên không được so (25/12/2026)

- **Gốc lỗi.** Các chốt so tên chỉ xét từ có từ 3 ký tự nên bỏ qua số 5, 17. L-313 cho qua khi khớp 2/3 số từ nên lọt thêm "COMBO 100 LY".
- **Sửa.** `tap_targets.other_name`: mỗi bên có số mà bên kia không có thì là món khác (bỏ qua số tiền); bấm vào ảnh mà một thẻ khác khớp nhiều từ hơn thì cũng vậy. `_other_name_tap` chặn một lần. `named_beside` không còn đếm số.
- **Giới hạn.** Từ lạ không có trên thẻ nào ("VIP") vẫn cho qua, vì không phân biệt được với "item" nếu không hardcode.
- **Đỏ → xanh.** `test_flash_run_409329d1.py`. Chạy lại trên 354 cú bấm của các run cũ (62 cú mô tả có số): không báo nhầm lần nào.

### [L-318] Nút form mờ vì nhóm khác còn trống nhưng lại hỏi lại nhóm đã chọn (25/12/2026)

- **Gốc lỗi.** L-314 coi nút mờ là do nhóm chưa đủ số tối đa.
- **Sửa.** `_form_reask_decision` gọi `open_required_items` trước; còn mục khác trống thì chỉ AI tới mục đó, một lần cho mỗi form. Lần sau vẫn mờ thì hiện thẻ, vì mục kia có thể không bắt buộc.
- **Đỏ → xanh.** `test_flash_run_409329d1.py`; đối chứng: nhóm kia đã chọn.

### [L-319] Bấm xong màn không đổi nhưng giao diện không cho biết; note của cả lượt tính đủ khi chỉ một thao tác có (25/12/2026)

- **Sửa.** `step_notice` thêm loại `no_change`, giao diện hiện "Màn không đổi" ngay trên thao tác đó. Kết quả là việc của hệ thống nên `note` chỉ còn lý do và điều cần nhớ (Gemini không chịu ghi bước trước thất bại, xem L-316). `has_no_missing_note` kiểm từng thao tác.
- **Đỏ → xanh.** `test_flash_block_notice.py`, `test_flash_step_note.py`, `system-notice.util.spec.ts`.

### [L-320] AI bấm gợi ý tìm kiếm có thêm một hãng mà người dùng không nói, kết quả chỉ còn hãng đó (25/12/2026)

- **Triệu chứng (`b221a7f3` step 10).** Gõ "trà sữa", AI bấm "Trà Sữa Maycha" dù có dòng "Trà Sữa". Phát lại lượt đó: 5/8 lần chọn Maycha.
- **Gốc lỗi.** `query_drift_verdict` chỉ xét dòng *thiếu* chữ đã gõ, và chỉ đọc nửa bên phải của dòng ("Maycha").
- **Sửa.** `typed_field_guard.added_words_verdict`: chữ vừa gõ còn trong ô tìm kiếm thì các dòng một hàng chữ, cùng lề, cách đều, dòng nào cũng có từ đang tìm là gợi ý (`_suggestion_lines`; bản đầu đòi icon đầu dòng nên app không có icon bị lọt). Dòng thêm chữ mà người dùng chưa từng nói thì dời cú bấm sang dòng đọc đúng câu đã gõ; không có dòng đó thì nhắc một lần là bấm ENTER. Trang kết quả có ảnh hoặc nhiều dòng chữ mỗi mục nên không bị coi là gợi ý.
- **Đỏ → xanh.** `test_flash_run_b221a7f3.py`; đối chứng: hãng có trong yêu cầu, trang kết quả. Chạy lại 224 cú bấm sau khi gõ của các run cũ: chỉ cú Maycha đổi.

### [L-321] Món trùng tên với quán bị mất khỏi thẻ chọn món (25/12/2026)

- **Triệu chứng (`e4b84fe7` step 6).** Thiếu "Trà Sữa Hongkong" 31.000 trong quán "Trà Sữa HongKong Baley".
- **Gốc lỗi.** L-259 bỏ tiêu đề của trang quán theo tên; tên món khớp một phần tên quán.
- **Sửa.** `list_memory._has_peer`: thẻ đứng cùng màn với thẻ khác cùng cỡ là một mục, không phải tiêu đề trang.
- **Đỏ → xanh.** `test_flash_run_b221a7f3.py`; đối chứng: `test_flash_run_2755d873.py` (L-259).

### [L-322] Quán trong bảng quảng cáo app tự hiện bị đem ra hỏi người dùng (25/12/2026)

- **Triệu chứng (`e4b84fe7` step 5, `b221a7f3` step 5).** Vào mục đồ ăn, bảng "Deal chớp nhoáng" trượt lên; hệ thống lập thẻ chọn quán từ bảng đó.
- **Gốc lỗi.** Câu hỏi về danh sách không biết danh sách nằm trong bảng. Thêm ý đó vào `LIST_PURPOSE_PROMPT` không đủ: Gemini vẫn trả "choose" 8/8.
- **Sửa.** `flash/offer_panel.py`: có thanh kéo của bảng và sắp hiện thẻ chọn thì hỏi AI một câu riêng "quảng cáo hay một bước cần làm". Là quảng cáo mà yêu cầu không nhắc tới thì trả lại cho AI một lần kèm cách đóng; hệ thống không tự đóng (từ L-345: tự kéo xuống một lần). Gemini đúng 23/23 lần có trả lời (quảng cáo, gợi ý; đối chứng địa chỉ, chi nhánh, size, người dùng muốn xem deal).
- **Giới hạn.** Bảng không có thanh kéo thì không nhận ra.
- **Đỏ → xanh.** `test_flash_run_b221a7f3.py` (điện thoại giả). Không có bảng thì không thêm câu hỏi nào.

### [L-323] Vài mục trên thẻ chọn chỉ có số sao, mục khác đủ giá và số phút (25/12/2026)

- **Gốc lỗi.** `_complete_pick_options` chỉ bù mô tả khi AI để trống; AI ghi mỗi số sao thì giữ nguyên.
- **Sửa.** Mục nào hệ thống đã đọc được thì dùng mô tả hệ thống đọc; không đọc được mới giữ của AI.
- **Đỏ → xanh.** `test_flash_run_b221a7f3.py`.

### [L-324] Câu báo "Hệ thống làm thay", "chưa chấp nhận báo xong" khó hiểu (25/12/2026)

- **Sửa.** `tap_guards` ghi `picked_by_user`, `step_notice` ghi `picked_by`, giao diện nói "Bạn đã chọn X, hệ thống mở giúp"; run cũ thiếu dữ liệu giữ câu cũ (L-282). `getSystemBlockNotice` nói lý do bằng tiếng Việt, lời nhắn gốc cho AI thu gọn bên dưới.
- **Đỏ → xanh.** `test_flash_block_notice.py`, `system-notice.util.spec.ts`.

### [L-325] Phát lại một lượt AI không giống lượt thật; run bị huỷ mất lượt cuối trong log (25/12/2026)

- **Gốc lỗi.** `replay_turn.py` dùng 6 công cụ viết tay, không có `note`, dựng nhầm nhánh prompt. `turns.jsonl` chỉ ghi khi lượt kết thúc.
- **Sửa.** `utils/turn_capture.py` lưu nguyên tin nhắn và khai báo công cụ của mỗi lượt vào `requests/` trước khi gọi AI; `events.jsonl` ghi từng mốc (`model_requested`, `model_replied`, `action_done`, `turn_finished`) kèm mã lệnh gọi và mã bước. Replay dùng bản đó ("exact"); run cũ dựng lại từ `ai_io.log` đúng vai trò và mã gọi, với khai báo công cụ của hôm nay ("rebuilt"). Chỉ ghi khi bật log AI. `score_runs.py` chỉ ra lượt dừng giữa chừng.
- **Giới hạn.** Chỉ phát lại một quyết định; màn hình sau một quyết định khác thì không biết được.
- **Đỏ → xanh.** `test_flash_turn_capture.py`, `test_trace_scripts.py`.

### [L-326] Giá cũ bị gạch ngang nhưng thẻ hiện như giá thật (25/12/2026)

- **Triệu chứng.** Thẻ chọn món ghi "37.050 · 39.000", không biết 39.000 là giá cũ.
- **Gốc lỗi.** `img_to_svg._strikethrough` đòi vùng quanh nét gạch phải thưa, nhưng xét cả chân số 0, 9, chỗ phủ hơn nửa bề ngang (0,60 đến 0,69), nên bỏ sót tuỳ khung chữ lệch 1 đến 2 px.
- **Sửa.** Chỉ xét sát nét gạch; nét phải liền qua khe giữa các ký tự, vì nét ngang của hai chữ Hán liền nhau cũng phủ đủ bề ngang. Giao diện gạch ngang giá cũ (`option-detail.component.ts`).
- **Đỏ → xanh.** `test_svg_strikethrough.py` (hai giá cũ đỏ trên code cũ; đối chứng: giá bên cạnh, chữ Hán), `option-detail.component.spec.ts`.
- Cùng ngày: log AI bật mặc định (`is_ai_io_debug_enabled`), tắt bằng `ARTEMIS_DEBUG_AI_IO=false`; test luôn tắt để không ghi vào trace thật.

### [L-327] Log thiếu kết quả của thẻ hỏi, thao tác bị chặn giữa chuỗi; sửa một chốt không biết ảnh hưởng gì (25/12/2026)

- **Triệu chứng (`2e915bc2` lượt 5).** `ask_user_choice` có trong `turns.jsonl` nhưng `events.jsonl` không có `action_done`.
- **Gốc lỗi.** Mốc này chỉ được ghi ở một chỗ trong `runner.py`; thẻ hỏi, chốt giữa chuỗi, thao tác bị bỏ qua và lỗi giữa chừng đi đường khác.
- **Sửa.** `_note_unrecorded_results`: mỗi lệnh gọi có đúng một `ToolMessage`, cái nào chưa ghi thì ghi ở cuối lượt. Thẻ hỏi (`choice_handler.py`) ghi thêm mã lệnh và mã step để nối được với `form_apply/`. `requests/turn_NNN.json` giữ thêm ảnh, danh sách phần tử và những gì các chốt nhớ lúc đó.
- **Công cụ.** `scripts/replay_guards.py` chạy lại 6 chốt trên mọi cú bấm cũ và chỉ ra quyết định nào đổi (`--save`, `--against`); `flash/guard_replay.py` ghi rõ 16 chốt chưa chạy lại được. `tests/fixtures/guard_cases/cases.json`: 47 ca có đáp án, 30 ca là cú bấm đúng. Ca có `open` là ca code hiện tại còn sai; sửa xong thì bỏ dấu đó, không sửa đáp án.
- **Bằng chứng.** `utils/form_evidence.py`: form được chứng minh bằng tick đọc lại (`VERIFIED`, `CONTRADICTED`, `UNKNOWN`), không theo lời báo. `score_runs.py` và cửa sổ "Chi tiết" cùng dùng.
- **Giao diện.** Danh sách "Ghi chú" có nút "Chi tiết" (`step-debug`, `utils/turn_debug.py`). Dùng `<dialog>` của trình duyệt vì cột phải có tầng riêng, đè lên lớp phủ thường.
- **Đỏ → xanh.** `test_flash_turn_capture.py`, `test_flash_guard_cases.py`, `test_trace_scripts.py`, `test_step_debug_endpoint.py`, `step-debug.component.spec.ts`.

### [L-328] Thẻ chọn quán thiếu số phút, phí giao hàng của vài quán dù màn hình có đủ (25/12/2026)

- **Triệu chứng (`2e915bc2` step 4).** Quán thứ 3 không có số phút; ToCoToCo chỉ còn điểm đánh giá.
- **Gốc lỗi.** Hai chỗ. (1) `list_memory` chỉ giữ 4 mẩu mỗi mục, mà dòng đánh giá bị đọc thành 2 mẩu nên số phút là mẩu thứ 5. (2) `list_cards._in_card` gặp icon bị đọc thành một chữ cao ("7") đứng trước dòng của nó thì tưởng là chữ in trên ảnh kế tiếp và ngừng đọc thẻ.
- **Sửa.** Bỏ mức 4 mẩu (câu mô tả dài vẫn bị `_is_fact` loại); mẩu một ký tự thì bỏ qua, không ngừng.
- **Đã thử và bỏ.** Cho nối theo mọi dòng cùng hàng: một sản phẩm dính chữ in trên ảnh của món kế tiếp.
- **Đỏ → xanh.** `test_flash_run_2e915bc2.py`. So trên 46 màn mẫu: chỉ ToCoToCo đổi.

### [L-329] Chặn nhầm "target changed" khi nền sau nút chỉ nhạt màu (25/12/2026)

- **Triệu chứng (`2e915bc2`).** Bấm "Chỉnh sửa" bị chặn "Not sent: the target … changed", nút vẫn ở chỗ cũ.
- **Gốc lỗi.** Nền vàng quanh món vừa thêm tự nhạt đi, `region_pixels_changed` tính cả màu nền.
- **Sửa.** `commitment_gate.only_highlight_faded`: nền hai lần đều sáng, nét chữ trùng chỗ và cùng màu thì là cùng một nút. Chữ khác, chữ mờ đi, lớp phủ tối, dòng bị dời vẫn bị chặn.
- **Đỏ → xanh.** `test_flash_run_2e915bc2.py` (ảnh thật `fixtures/fading_highlight/`). Trên 629 vùng đã đổi của các run cũ: không vùng nào được cho qua thêm.

### [L-330] Báo xong sớm một bước, trước màn có nút đặt hàng (25/12/2026)

- **Triệu chứng (`2e915bc2` step 51).** Run được nhận là xong ở màn có nút "Kiểm tra địa chỉ".
- **Gốc lỗi.** AI kiểm hiểu `no_final_action` là "màn này không có nút cuối" (5/5 lần có trả lời), còn code hiểu là "yêu cầu không có bước cuối". Chỉ `next_control` cứu được; thiếu nó thì thành "đã tới". Câu trả lời gốc của run không được lưu nên đây là nguyên nhân khả dĩ nhất, chưa chứng minh được.
- **Sửa.** Đổi câu hỏi thành `request_has_final_step` (hỏi về yêu cầu, không về màn hình); chưa thấy nút cuối thì là "chưa tới", không có nút kế tiếp thì hỏi người dùng. Câu trả lời được ghi vào `events.jsonl` (`stop_point_checked`).
- **Đo.** Hỏi lại màn đó 12 lần: 12/12 "chưa tới, nút kế tiếp là Kiểm tra địa chỉ". Màn có nút đặt đơn 8/8 "đã tới"; việc chỉ xem 6/6 lần có trả lời đúng.
- **Đỏ → xanh.** `test_flash_stop_point.py`.
- Cùng ngày: nhóm chỉ chọn 1 báo rõ khi lựa chọn sau thay lựa chọn trước (`user-choice-card.component.ts`).

### [L-331] Bấm nhầm "Size L" khi nói "Size M" vẫn qua; ô tìm kiếm, ô lưu ý, nút "+" đúng món lại bị chặn (25/12/2026)

- **Triệu chứng.** 8/47 ca có đáp án của `guard_cases` sai: 3 cú sai được cho qua, 5 cú đúng bị chặn.
- **Gốc lỗi.** `_mis_aimed_tap` chỉ so chữ mô tả với chữ của chính phần tử. (1) Bỏ từ dưới 3 ký tự nên "Size M" và "Size L" cùng là "size"; chữ "add" trùng nhãn "(add icon)" cũng được tính là đúng tên. (2) Không xét thẻ, tiêu đề phía trên, icon trong ô, chữ đang được gõ.
- **Sửa.** `flash/tap_context.py`, không thêm chốt mới: phần tử cùng loại có trọn tên trong lời mô tả thì cú bấm bị giữ lại; nút và dòng đánh giá nằm cạnh cùng một ảnh với tên món là của món đó; ô nhập nhận tên từ tiêu đề ngay trên nó hoặc icon trong nó; khung hiện đúng chữ vừa gõ và nằm trên cùng là ô tìm kiếm.
- **Đo.** `guard_cases` 39 → 47/47. Trên các cú bấm cũ: 10 quyết định đổi, đã xem, cả 10 đúng. Đọc tên lựa chọn bên cạnh trên các form mẫu: chặn 816 → 1273 trên 1280; tên đúng qua 1285/1285.
- **Giới hạn.** Nút "+" của thẻ không có ảnh bên trái thì vẫn theo luật hình học cũ. Chốt chỉ chặn một lần, AI gửi lại y hệt thì qua.
- **Đỏ → xanh.** `test_flash_guard_cases.py` (8 dấu `open` đã bỏ), `test_flash_tap_context.py`.

### [L-332] Thẻ chọn ghi hai quán khác nhau cùng một tên, không cho biết quán nào có nhãn quảng cáo (25/12/2026)

- **Triệu chứng.** Run `910058aa`: app hiện "Hồng Trà Ngô Gia - Nguyễn..." (tag QC) và "Hồng Trà Ngô Gia - Nguyễn Thị Đị..", thẻ ghi cả hai là "… Nguyễn Thị Đị..".
- **Gốc lỗi.** AI gửi cùng một tên cho cả hai mục. `ListMemory` có tên đúng, nhưng `complete_options` ghép gần đúng trước khi xét hết các tên khớp hẳn, rồi giữ chữ của AI.
- **Sửa.** `list_memory.complete_options`: ghép tên khớp hẳn cho mọi mục trước; tên của AI hợp với nhiều mục thì dùng tên trên màn và bỏ `index` của AI. Tag app đặt trước tên (`list_cards._Row.tag` → `ListRow.tag`) hiện ở cuối dòng thông tin, không nằm trong tên. Không gộp mục.
- **Đo.** Tag đọc được trên các màn mẫu của Grab, Shopee, Lazada; chữ của tag có thể sai dấu do OCR.
- **Đỏ → xanh.** `test_flash_run_910058aa.py`.

### [L-333] Đã tick đúng nhưng hàng trôi khuất, nút "Thêm vào giỏ" bị giữ lại 2 lần (25/12/2026)

- **Triệu chứng.** Run `910058aa`: "Trân châu trắng" đã được chọn (giá nút tăng), app tự đẩy trang nên hàng khuất dưới ảnh; AI mất 2 lượt mới qua được nút.
- **Gốc lỗi.** Việc cuộn lại xem tick (L-268) chỉ chạy khi AI bấm nút của form.
- **Sửa.** `unconfirmed_picks._look_up_hidden_ticks`, gọi ngay sau bộ tự tick trong `choice_handler`: đọc lại màn rồi xem các hàng chưa thấy tick. Đã thấy hết tick, chưa tick xong, hoặc không đọc được màn thì không làm gì.
- **Giới hạn.** Test dùng bộ tự tick giả; đường cuộn lại là đường của L-268 đã chạy thật trong run này. Chưa chạy lại trên điện thoại.
- **Đỏ → xanh.** `test_flash_run_910058aa.py`.

### [L-334] Ô có dấu `*` trên thẻ không được tìm thấy trên màn: chữ người dùng ghi bị bỏ sót, trang bị cuộn thừa 6 lần (25/12/2026)

- **Triệu chứng.** Run `910058aa`: người dùng ghi "axxx" cho "Thông tin khác *", hệ thống vuốt lên 3, xuống 3 rồi bỏ, dù ô nằm ngay trên màn.
- **Gốc lỗi.** `find_text_box` so tên bằng nhau tuyệt đối; thẻ ghi tên có `*`, bộ đọc màn ghi tên không có.
- **Sửa.** `form_errors.box_key` bỏ `*` ở cuối trước khi so; dùng trong `form_box_text`, `form_answer_scope`, `given_for`, `_screen_shows_form`.
- **Đỏ → xanh.** `test_flash_form_before_leaving.py`.

### [L-335] Hệ thống tự bấm nút đáy khi form còn ô bắt buộc trống hoặc chữ của người dùng chưa gõ (25/12/2026)

- **Triệu chứng.** Run `910058aa`: người dùng chọn "Đi tiếp", hệ thống bấm "Xác nhận địa chỉ" khi "Thông tin khác *" còn trống; app báo lỗi, người dùng phải nhập lại.
- **Gốc lỗi.** `open_required_items` không tính ô trống có `*`; đường "Đi tiếp" không xem ghi chú, lựa chọn còn nợ.
- **Sửa.** `open_required_items` tính ô trống có `*`, trừ khi công tắc ngay dưới đang bật. `required_field_guard.still_lacking` là chỗ hỏi chung cho cú bấm của AI và "Đi tiếp": bỏ mục người dùng để trống, ô đã có chữ thì bảo gõ chữ đó. "Đi tiếp" gọi thêm `_pending_extras_tap` và xem lựa chọn chưa tick.
- **Đổi quy ước L-220.** Trước đây không xét `*` vì OCR hay làm rơi. Rơi dấu chỉ làm quay về cách cũ (app tự báo lỗi).
- **Ô đã cuộn khuất** (lượt 16 của run): `_untyped_out_of_view` giữ lại 1 lần khi chữ người dùng ghi trên thẻ chưa từng thấy trong ô, dù ô không ở trên màn.
- **Giới hạn.** Ô bắt buộc nằm khuất mà người dùng chưa được hỏi thì chưa thấy. Run không có điểm dừng thì lời báo xong không đi qua bước này.
- **Đỏ → xanh.** `test_flash_form_before_leaving.py`; `test_flash_form_errors.py` đổi kỳ vọng theo quy ước mới.

### [L-336] Ghi chú một chữ cái đã gõ mà vẫn báo chưa gõ (25/12/2026)

- **Triệu chứng.** Run `910058aa`: ghi chú "s" có trên màn (1/255), AI vẫn bị chặn và bảo gõ lại.
- **Gốc lỗi.** Chữ đứng một mình được đọc thành icon `(letter s icon)`; bộ đếm "1/255" cũng bị tính là chữ trong ô.
- **Sửa.** `form_box_text.written` đọc icon chữ/số thành chữ khi xét trong ô; `note_in_box` bỏ qua bộ đếm.
- **Đỏ → xanh.** `test_flash_form_before_leaving.py`.

### [L-337] Bộ chấm form báo "mâu thuẫn" khi người dùng muốn bỏ tick (25/12/2026)

- **Gốc lỗi.** `form_evidence` coi mọi ô trống là sai; log `tapped` không ghi là người dùng muốn bỏ tick.
- **Sửa.** `form_applier` ghi `off`; bộ chấm so theo trạng thái mong muốn, thêm `still_on` (bỏ chọn mà vẫn còn tick). Log cũ không có `off` nên giữ kết quả cũ.
- **Đỏ → xanh.** `test_trace_scripts.py`.

### [L-338] `replay_guards.py --against` đếm cú bấm mới là "không đổi" (25/12/2026)

- **Sửa.** `compare` tách `unchanged / changed / added / removed / error`; báo cáo nói rõ "sent" chỉ là các chốt chạy lại được cho qua.
- **Đỏ → xanh.** `test_trace_scripts.py`.

### [L-339] Chạy lại chốt: hai lượt cùng ảnh lấy nhầm bộ nhớ của lượt sau (25/12/2026)

- **Triệu chứng.** Chưa gặp trên trace thật (35 màn đã lưu không trùng ảnh); rủi ro thấy khi đọc code.
- **Sửa.** `KeptScreens` tìm theo (lượt, ảnh), lượt lấy từ mã bước qua `turn_debug.turn_of_step`; không cần thêm mã mới vào log.
- **Đỏ → xanh.** `test_trace_scripts.py`.

### [L-340] Tự tick form cứ cuộn lên cuộn xuống, có mục không bao giờ được tick (26/12/2026)

- **Triệu chứng.** Run `6bdd96a1`: hệ thống vuốt lên, vuốt xuống nhiều lần rồi dừng, "Để đá riêng -" không được chọn dù người dùng đã chọn trên thẻ.
- **Gốc lỗi.** Tick một mức đường làm nhãn cạnh tiêu đề dài ra, tiêu đề xuống dòng, mọi hàng bên dưới tụt khoảng 102 px. Bản đồ form chỉ có một độ lệch cho cả màn, nên `match_screen_rows` bỏ mất các hàng đang nằm ngay trên màn.
- **Sửa.** Tên chỉ có ở một nhóm của form thì nhận theo tên, ở đâu cũng được. Tên có ở nhiều nhóm vẫn phải đúng vị trí hoặc tiêu đề.
- **Đỏ → xanh.** `test_flash_run_6bdd96a1.py`: màn thật của run; trang giả mọc thêm một dòng (code cũ tick 3/4 sau 5–6 lần vuốt, code mới 4/4 sau tối đa 3 lần).

### [L-341] Chặn nhầm "lựa chọn này ở nhóm khác", hỏi lại form đã trả lời (26/12/2026)

- **Triệu chứng.** Run `6bdd96a1`: topping bị coi là thuộc nhóm đường; thẻ form hiện lại dù người dùng đã điền đủ.
- **Gốc lỗi.** Tiêu đề bị đọc thành 3 mảnh nên không khớp tên nhóm. Nút đáy mờ vì còn lựa chọn hệ thống chưa tick xong, nhưng lại bị hiểu là nhóm topping cần chọn thêm.
- **Sửa.** `_owning_form_group` hỏi bản đồ form trước, chỉ dùng tiêu đề trên màn khi tên có ở nhiều nhóm. `whole_headings` nối mảnh cùng dòng. `_form_reask_decision` không hiện thẻ khi hệ thống còn tự tick được: tick luôn, tối đa `_MAX_REAPPLY` lần; không có bản đồ form thì hiện thẻ như cũ.
- **Kiểm phụ.** Ghép lại 116 form đã lưu: không form nào đổi kết quả.
- **Đỏ → xanh.** `test_flash_run_6bdd96a1.py`.

### [L-342] Món đã hết hàng vẫn chọn được trên thẻ, rồi chặn nút "Thêm vào giỏ" (26/12/2026)

- **Gốc lỗi.** Hệ thống đọc "Trân Châu Đường Đen Đã hết" (mờ), AI ghi "Trân Châu Đường Đen": thẻ có hai dòng, dòng của AI chọn được. Form đọc lại từ giữa trang nên nhóm đầu mất tên.
- **Sửa.** `merge_form_options_across_screens` coi hai dòng là một khi dòng đọc được đang mờ. `form_card_trim.groups_from_memory` trả lại tên nhóm và các lựa chọn đã biết. Đã lỡ chọn thì `_rows_of` nhận ra hàng hết hàng và bỏ qua, không giữ nút.
- **Đỏ → xanh.** `test_flash_run_6bdd96a1.py`.

### [L-343] Chọn "Để AI tự chọn" mà AI vẫn hỏi lại danh sách đó (26/12/2026)

- **Gốc lỗi.** Hai lời nhắc trái nhau trong cùng một lượt: "người dùng cho bạn chọn" và "có nhiều mục, hãy hỏi người dùng". AI làm theo câu sau.
- **Sửa.** `ListChoiceMixin._list_is_left_to_ai` là chỗ hỏi chung cho lời nhắc, chốt bấm và `ask_user_choice`. AI vẫn hỏi thì bị trả lại một lần; hỏi lại lần nữa thì thẻ hiện.
- **Đỏ → xanh.** `test_flash_run_6bdd96a1.py`.

### [L-344] Thẻ chọn món mất giá, tên cụt "… Đài", chữ Hán thành "LÊ F" (26/12/2026)

- **Gốc lỗi.** Dòng chữ Hán không đọc được để lại khoảng trống giữa tên và giá, lớn hơn mức cho phép. Hàng cuối dừng ngay mép màn nên mất dòng hai. "烏龍茶" được mô hình thứ hai đọc với độ chắc 0,80, dưới ngưỡng 0,85.
- **Sửa.** `list_cards._in_card` cho giá đứng xa tên hơn khi danh sách để giá dưới tên. `cut_names` + `_finish_cut_cards`: sau "Xem thêm", hàng cuối bị cắt thì cuộn thêm một đoạn ngắn. `foreign_script`: dòng từ 3 chữ và toàn chữ Hán dùng ngưỡng 0,75 (70 màn: không dòng tiếng Việt nào rơi vào).
- **Tiếp theo.** Thẻ đầu tiên cũng cuộn thêm khi hàng cuối cụt: L-346.
- **Đỏ → xanh.** `test_flash_run_6bdd96a1.py`.

### [L-345] Bảng quảng cáo: hệ thống biết nhưng để AI tự đóng (26/12/2026)

- **Sửa.** `offer_panel._close_offer_panel`: đã xác định là quảng cáo mà yêu cầu không nhắc tới thì hệ thống tự kéo thanh kéo xuống một lần rồi đọc lại màn. Bảng còn đó thì trả lại cho AI như L-322. Bảng là một bước cần làm (địa chỉ, chi nhánh, size) thì không đụng tới.
- **Đỏ → xanh.** `test_flash_run_b221a7f3.py` (điện thoại giả, đổi kỳ vọng của L-322); câu hiển thị trong `system-notice.util.spec.ts`.

### [L-346] Thẻ hiện món đọc dở ở hàng cuối; popup quảng cáo không có thanh kéo không được nhận ra (26/12/2026)

- **Hàng cuối.** `cut_names` tìm món ở mép dưới còn thiếu giá trong khi món khác có giá. Trước khi hiện thẻ đầu tiên, hệ thống cuộn thêm một đoạn ngắn. Món vẫn đọc dở thì chưa hiện (`_without_cut_items`), bấm "Xem thêm" sẽ có.
- **Quảng cáo.** `vision/popup_panel.panel_box` nhận bảng nằm trên trang bị làm tối: 48 lần báo trên 8.642 màn cũ, 47 lần là bảng thật. `_close_offer_on_sight` xét bảng giữa hai lượt AI: hỏi AI một câu cho mỗi bảng, là quảng cáo thì bấm X, kéo thanh kéo hoặc kéo tấm xuống. Không có lối đóng thì để AI xử lý, không tự bấm BACK (popup GrabMore tự biến mất, BACK sẽ thoát khỏi quán).
- **Bẫy đã gặp khi đo.** Câu hỏi chỉ có chữ trên bảng thì bảng chọn chi nhánh có nhãn "QUẢNG CÁO" bị coi là quảng cáo 8/8 lần. Thêm thao tác vừa làm vào câu hỏi: còn 1/8. Tên vừa bấm có trên bảng thì không hỏi nữa, coi là một bước cần làm.
- **Đỏ → xanh.** `test_flash_offer_popup.py`, `test_flash_run_6bdd96a1.py`.

### [L-347] Bỏ sót món còn hàng vì tên giống phần đầu của món hết hàng; "Để AI tự chọn" lan sang danh sách khác (26/12/2026)

- **Gốc lỗi 1.** L-342 so phần đầu của tên: chọn "Trân Châu" thì hàng "Trân Châu Đường Đen Đã hết" bị coi là chính nó. Gặp hàng đó trước là bỏ qua lựa chọn mà vẫn báo xong; lúc ghép thẻ thì "Trân Châu" biến mất.
- **Sửa 1.** `form_stitcher.name_alone` lấy tên đứng riêng, không kèm chữ báo hết hàng. `_rows_of` và `merge_form_options_across_screens` chỉ nhận khi tên đó trùng khít.
- **Gốc lỗi 2.** Trùng một tên món là coi như cùng danh sách. **Sửa 2.** `list_choice._same_list`: phải trùng ít nhất hai món và nửa danh sách ngắn hơn.
- **Đỏ → xanh.** `test_flash_run_6bdd96a1.py`, có ca chạy cả luồng tick, gặp hàng hết hàng trước.

### [L-348] Quảng cáo có dấu X mà hệ thống không thấy X, hoặc không có X nào để bấm (26/12/2026)

- **Triệu chứng.** Popup Shopee trên máy thật: danh sách phần tử không có dấu X. Cùng một dấu X, model icon lúc gọi "close", lúc "auto delete", lúc không đặt tên, chỉ do ảnh nén lại. Popup GrabMore không có X.
- **Sửa.** `vision/popup_panel.close_mark` tìm hình hai nét chéo trên ảnh ở góc trên phải, góc trên trái và dưới giữa bảng, không dùng tên icon. Trên 48 bảng thật: mọi X đạt từ 0,877, phần còn lại cao nhất 0,625, ngưỡng 0,8. Không có X: `empty_spot` chọn chỗ trống nhất của trang bị làm tối để bấm, vì popup có thể vừa tự biến mất và cú bấm sẽ rơi xuống trang. Tấm sát đáy không có X, không có thanh kéo: chỉ bấm ra ngoài, không kéo (L-351). Tối đa hai cách, không bao giờ BACK. `panel_box` nối các phần của popup màu tối.
- **Chậm.** Lần đầu trên máy thật mất 23 giây vì đọc lại cả màn trước khi bấm; nay so một ảnh chụp mới (`_still_there`). Chưa đo lại trên máy.
- **Bảng nói về món vừa chọn.** Bấm vào ảnh món thì không có tên để so, bảng chi nhánh bị coi là quảng cáo 6/6 lần. `_is_about` so thêm với món người dùng đã chọn (`_chosen_pick_items`).
- **Đã đo, không làm.** Gửi thêm ảnh của bảng cho AI: đúng ngang với chỉ gửi chữ trên 11 ca.
- **Đỏ → xanh.** `test_flash_offer_popup.py`.

### [L-349] SVG gửi AI thiếu dấu X của quảng cáo, AI không tắt được khi hệ thống tắt không xong (26/12/2026)

- **Triệu chứng.** Popup ShopeeVIP: SVG không có dấu X và không cho biết phần nào là bảng, phần nào là trang phía sau. Có lời nhắc "đóng nó" AI vẫn gõ vào ô tìm kiếm bên dưới.
- **Sửa.** `popup_panel.mark_close` (gọi trong `build_svg_observation`) luôn ghi dấu X vào SVG: đặt tên `close` cho phần tử có sẵn, hoặc thêm phần tử mới ở cuối. `popup_panel.framed` vẽ khung `data-kind="popup"` **chỉ khi** AI đã xác nhận là quảng cáo mà bảng vẫn mở (`_frame_offer`). Lời nhắc nói rõ thao tác kế tiếp là đóng bảng (`Panel.still_open`).
- **Đã thử, bỏ.** Vẽ khung cho mọi bảng: AI đóng luôn tấm "mua ngay" mà tác vụ đang cần (6/6 lần), kể cả khi chú thích trung tính. Bảng nào liên quan tới bước đang làm phải do câu hỏi quảng cáo/bước quyết định, không do SVG gợi ý.
- **Đo (Gemini, màn dựng lại, mỗi ca 6 lần).** 5 quảng cáo thật: tắt đúng 6/30 → 24/30; tấm trượt không X vẫn 0/6. 4 bảng cần thiết: giữ 24/24. Hộp thoại dịch: AI hay gõ xuống trang dưới, trước đó cũng vậy.
- **Đỏ → xanh.** `test_flash_offer_popup.py` (`reads_the_x_of_an_offer_in_the_svg`, `stays_open_is_framed_for_the_model`).

### [L-350] Hộp thoại xin đồng ý của app bị AI bỏ qua hoặc tự trả lời; AI gõ chữ xuống trang nằm dưới quảng cáo (26/12/2026)

- **Triệu chứng.** Thông báo "chữ bạn gõ sẽ gửi cho Google" (Cancel / OK) và tấm khuyến mãi không có X: AI gõ luôn vào ô ở trang phía sau (6/6 lần mỗi màn).
- **Sửa, xin đồng ý.** Câu hỏi về bảng (`OFFER_PANEL_PROMPT`) có thêm loại `consent`. `app_consent.py` hiện thẻ cho người dùng rồi bấm đúng nút đã chọn, dùng chung `DialogConsent`, `_carry_out` và chốt `_system_permission_tap` với hộp thoại quyền; không thêm lượt AI. `form_probe` không cuộn thử trên hộp thoại này.
- **Sửa, gõ chữ.** `_typing_behind_offer`: quảng cáo chưa đóng được mà AI gõ xuống trang dưới thì đóng bảng trước rồi bảo gõ lại; chỉ chặn một lần cho mỗi bảng.
- **Đo (Gemini, 8 lần mỗi ca, 17 ca).** Xin đồng ý (dịch, bật thông báo, điều khoản), quảng cáo, và bước của tác vụ (xoá món, rời trang, chọn ngày, mua ngay) đều đúng 8/8. "Đánh giá app 5 sao" lúc là quảng cáo (5), lúc là xin đồng ý (3). Bảng chi nhánh có nhãn quảng cáo vẫn sai 8/8, do `_is_about` giữ lại.
- **Đỏ → xanh.** `test_flash_app_consent.py`, ảnh `consent_dialog_over_page.jpg`.

### [L-351] Tấm khuyến mãi không X, không thanh kéo: hệ thống kéo xuống vô ích, AI không biết bấm gì (26/12/2026)

- **Triệu chứng.** Người dùng báo tấm này không kéo được. Lời nhắc cũ bảo AI "bấm ra ngoài" lần nữa, AI gõ luôn vào trang phía sau (0/6).
- **Sửa.** `_ways_out` chỉ kéo khi có thanh kéo. Bấm ra ngoài không được thì `Panel.still_open` nêu đúng nút duy nhất trên tấm (`Panel.button`) để AI bấm rồi nhìn màn mới.
- **Nút trả tiền.** Dặn "trừ nút mua, đăng ký" trong lời nhắc không có tác dụng: nút "Mua gói 99.000đ/tháng" vẫn bị bấm 6/6. Câu hỏi về bảng trả thêm `button_commits`; không phải `false` thì lời nhắc cấm bấm nút và bảo dùng BACK (6/6 làm theo). Còn sót: "Thanh toán 1 chạm" bị coi là không trả tiền (4/4), lúc đó chỉ còn chốt cam kết chặn.
- **Đo (Gemini, 6 lần).** Bấm đúng nút 0/6 → 6/6.
- **Đỏ → xanh.** `test_flash_offer_popup.py`, ảnh `sheet_without_bar_or_x.jpg`.
