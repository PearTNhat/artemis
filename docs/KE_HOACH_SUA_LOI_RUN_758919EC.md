# Kế hoạch sửa lỗi run 758919ec

Run `758919ec-e167-47a9-bdc9-c428c6863399` (23/12/2026, Grab MayCha, code `274d2f85`). Mới phân tích, **chưa sửa lỗi nào**.

## Trạng thái

| # | Lỗi | Step | Mức | Đợt | Trạng thái |
|---|---|---|---|---|---|
| 1 | Tick sai món khi trang tự nhảy, vẫn báo đúng | 31–33, 57–58 | 🔴 Nặng | 1 | ✅ Code + test |
| 2 | Đã gõ mà báo chưa nhập; AI nhận màn cũ | 48, 50, 62 | 🟠 | 2 | ✅ Code + test |
| 3 | Hỏi quyền vị trí 2 lần | 4–6 | 🟠 | 2 | ✅ Code + test |
| 4 | Chờ vô ích 27 giây sau khi hệ thống gõ | 60 | 🟠 | 2 | ✅ Code + test |
| 5 | Lấy mô tả nhỏ làm tên món | 16–21 | 🟡 | 3 | ✅ Code + test |
| 6 | Thẻ form thừa nhóm | 55 | 🟡 | 3 | ✅ Code + test |
| 7 | "Hệ thống làm thay" không nói làm gì | 16, 21 | 🟡 | 4 | ✅ Code + test |
| 8 | Chứng minh hết trang 2 lần | 27–30 | 🟢 Tốc độ | 4 | ✅ Code + test |

Đợt 1 làm riêng một session. Sau đợt 2: `artemis restart`, chạy lại MayCha, dừng trước nút Đặt đơn.

## Quy tắc chung

- Theo `AGENTS.md`: chỉ Flash, không hardcode app, tra `docs/LOI_DA_GAP.md` trước khi sửa, test đỏ trước, có ca đối chứng.
- Không thêm chốt mới; sửa trong cơ chế đã có.
- Không sửa `artemis/vision/` và `artemis/utils/viet_ocr.py`: phiên khác đang tối ưu tốc độ ở đó.
- Ảnh nằm ở `traces/images/<mã>*.jpg`. **Màn địa chỉ có địa chỉ thật: che đi, hoặc chỉ lưu JSON phần tử đã bỏ địa chỉ, trước khi đưa vào `tests/fixtures/`.**

---

## 1. Tick sai món khi trang tự nhảy 🔴

**Triệu chứng**
- Người dùng chọn "Trân châu khoai môn", máy tick "Pudding phô mai", ghi đã xác nhận và thêm vào giỏ.
- Công tắc "Không áp dụng cho địa chỉ này" bị bấm trượt nhưng cũng ghi đã xác nhận, nên app từ chối form.

**Nguyên nhân** (`artemis/agents/flash/form_applier.py`)
- Giữa hai cú tick trên cùng một màn, hệ thống dùng lại vị trí đã đọc trước cú tick đầu. Dò neo chỉ chạy sau khi hệ thống tự vuốt.
- `vertical_layout_shift` dò tối đa khoảng 260 px. Trang nhảy khoảng 430 px (đúng 3 hàng) nên hàm trả 0.
- Tick chỉ được đo ở toạ độ cũ, không kiểm tên hàng. Ô của món khác chuyển sang tick vẫn được tính là đúng.
- Chốt `target_moved` không bắt được vì nhận ảnh mới đi kèm vị trí cũ.
- Dòng `if t_change == "filled" or row["kind"] in ("radio", "chip") or post_shot is None` ghi `verified` cả khi không có bằng chứng: radio/chip luôn được tính là đúng, không có ảnh sau cú bấm cũng vậy. Step 57 đo ra `cleared` mà vẫn được xác nhận (lần đó radio đúng là đã chọn, phép đo sai vì trang trượt). Trong 293 cú tick cũ có 16 lần `cleared`, 4 lần không đo được.

**Cách sửa**
1. Trước khi bấm: so ảnh mới nhất với ảnh lúc đọc màn, ở phần tên của hàng đó và các hàng xung quanh. Bỏ qua giá, ô tick và thanh đáy.
2. Khác thì không bấm: đọc lại màn, tìm lại theo tên + nhóm. Chỉ đóng bàn phím khi nó che mục cần bấm hoặc không tìm thấy mục.
3. Sau khi bấm, chỉ ghi `verified` khi ô có tick **và** tên + hàng xung quanh vẫn đúng. Áp dụng cho cả radio và chip; không có ảnh thì không phải bằng chứng.
   Trạng thái dùng lại cờ có sẵn: chưa bấm → `tapped` → `verified`, không thêm trường mới.
   Mục còn `tapped` thì xét bằng lần đọc màn cuối mà hàm này vốn đã làm (`needs_final_observe`), không đọc thêm. Mục đã khuất khỏi màn đó thì để L-269 kiểm.
   Đoạn xét cuối này hiện chỉ so **tên**, không so nhóm: "ít" của nhóm Đá được tick có thể xác nhận luôn "ít" của nhóm Đường. Sửa thành so tên + nhóm.
4. Trang đã nhảy thì không chạy nhánh bấm khôi phục ở toạ độ cũ. Đo ra `cleared` hoặc không đo được cũng không bấm lại ngay: nhìn lại trước, vì phép đo có thể sai (step 57).
5. Không tăng tầm dò của `vertical_layout_shift` để chữa lỗi này: hàng lặp đều nên dễ dò nhầm, và trang có thể chỉ mở rộng một phần.
6. Không chắc thì giữ "chưa xác nhận", để bước kiểm trước nút chính xử lý (L-268, L-269).

**Test**
- Ca đỏ: `b2ff468a` → `daf6309d` → `5a591dde` (topping); `889806f0` → `e3ba74d2` → `480b5185` (công tắc, có địa chỉ thật).
- Ca nhiều màn trong `tests/unit/agents/test_flash_guard_chains.py`.
- Đối chứng: trang đứng yên thì không thêm lần đọc màn; hai nhóm có lựa chọn trùng tên; giá hoặc thanh đáy đổi sau khi tick không bị coi là trang nhảy.

**Số đo:** trong 293 cú tick tự động đã ghi: 258 lần phần còn lại của trang đổi ≤ 6,8% (trang đứng yên); 26 lần trong form đổi ≥ 21,4%; 9 lần còn lại là nút "Bật" của hộp thoại quyền (mục 3, không tính ở đây). Trong 26 lần đó, 19 lần `layout_dy = 0`, tức là code hiện tại không nhận ra. Đổi nhiều chưa chắc là trang nhảy (có thể mở bàn phím hoặc hiện lớp phủ), nên phải xem ảnh để gắn nhãn từng lần. Phép đo này dùng cả vùng trang, cần đo lại ngưỡng cho cách so theo hàng.

**Cách lấy 293 cặp ảnh:** bảng `steps` trong `traces/data_engine.db` (mở chỉ đọc), lọc `extra_metadata` có `"internal_phase": "form_apply"` và `action_taken` là `click`. Ảnh trước/sau là `pre_image_name`, `post_image_name` trong `traces/images/`; điểm bấm là `coordinates` (thang 0–1000). 26 lần trang đổi nhiều (run: step; dấu * là lần `layout_dy` khác 0):
`c6cc99df`: 15, 16, 17 · `1a916c5c`: 67, 33* · `5157f50d`: 40, 42*, 20* · `65d68f1e`: 50 · `8e3f3281`: 56, 32 · `758919ec`: 32, 57, 58 · `d666eea5`: 49, 51 · `1ad2dd24`: 28 · `f8fa4fee`: 97, 99 · `2755d873`: 62*, 89, 91 · `5737f914`: 21*, 51 · `900accb5`: 31* · `a97e3859`: 28*

**Điều kiện đạt:** chạy cách so mới trên cả 293 cặp ảnh cũ: không bỏ sót lần nào mà hàng đã dời chỗ trong 26 lần trên, và ghi rõ số lần báo nhầm trong 258 lần đứng yên. Báo nhầm chỉ tốn một lần đọc màn, bỏ sót thì tick sai món, nên ưu tiên không bỏ sót.

---

## 2. Đã gõ mà báo chưa nhập; AI nhận màn cũ 🟠

**Triệu chứng**
- Step 48, 50: ghi chú "zzz…" đã nằm trong ô nhưng hệ thống vẫn chặn nút vì "chưa điền".
- Step 62: người dùng trả lời "111", hệ thống đã gõ, AI vẫn thấy ô trống nên tự bịa câu khác. Chốt `unsourced_text` chặn đúng, giữ nguyên.

**Nguyên nhân**
- OCR đọc dãy "zzz" thành nhiều chữ Z hơn, `note_seen` (`form_extras.py`) so không khớp.
- `boxes_holding` (`form_box_text.py`) không coi khung `outline` có nhãn "111 3/255" là ô nhập.
- `runner.py` lấy màn cho lượt sau trước khi `_ask_after_form_error` gõ (cần xác nhận bằng test).

**Cách sửa**
1. Ô trống trước khi gõ, có chữ sau khi gõ → **đã nhập**, không cần khớp từng chữ. Chữ gợi ý mờ và bộ đếm "0/255" không tính là chữ đã nhập.
2. Ô đã có chữ từ trước → chữ phải đổi và gần giống nội dung mới.
3. Chữ số đọc ra khác → vẫn là đã nhập, báo AI kiểm lại, không tự gõ lại.
4. Khung có bộ đếm n/255 là ô nhập. Tìm lại ô theo tên hoặc vị trí đã dịch, vì trang trượt khi đóng bàn phím.
5. Đã nhập thì bỏ khỏi `_pending_form_extras`.
6. Hệ thống gõ, cuộn hoặc bấm sau lần đọc màn của lượt đó thì lượt AI sau phải nhận màn mới nhất, cả ảnh và SVG. Làm ở **một chỗ** trong `runner.py`, không vá từng nơi; dùng lại lần đọc hệ thống vừa làm, không đọc thêm.

Logic 1–4 đặt ở `form_box_text.py` để `form_extras.py`, `form_error_ask.py`, `card_fields.py` dùng chung.

**Test:** `3beb7015` (zzz), `90757de6` (111 3/255). Đối chứng: gõ hụt, ô vẫn trống thì vẫn báo chưa nhập.

---

## 3. Hỏi quyền vị trí 2 lần 🟠

**Nguyên nhân:** AI tự hỏi, người dùng chọn "Bật", AI bấm "Bật". `_system_permission_tap` (`permission_guard.py`) chỉ đếm câu trả lời từ lúc nó thấy hộp thoại lần đầu, tức là sau khi người dùng đã trả lời, nên hỏi lại.

Ngoài ra nút "Bật" có nền đậm nên bị đọc là "already selected". Bộ tự tick vì vậy coi như đã xong và không bấm, để AI phải bấm.

**Cách sửa:** hệ thống tự hỏi, không qua AI.
1. Thấy hộp thoại quyền và đọc rõ 2–5 nút → hiện thẻ ngay, không gọi AI.
2. Người dùng chọn xong → xem lại màn; còn đúng hộp thoại đó thì hệ thống tự bấm nút đã chọn.
3. Không đọc rõ nút → để AI hỏi, và câu trả lời đó phải được tính, không hỏi lại.
4. Không bao giờ tự chọn thay người dùng.
5. Nút của hộp thoại là nút bấm, không phải lựa chọn có trạng thái: không đưa qua bộ tự tick form, không ghi "already selected" trên thẻ.
6. Câu trả lời chỉ dùng cho đúng lần hiện đó của hộp thoại. Hộp thoại đóng thì hết hiệu lực. Bấm rồi mà vẫn còn đúng hộp thoại đó thì được bấm lại một lần, không hỏi lại.

Dùng lại `permission_ask_args` (`system_ask.py`) và `_focused_package_for_screen` (`permission_guard.py`). Chỉ hỏi máy đang mở cửa sổ nào khi màn trông giống hộp thoại, để màn thường không chậm thêm.

**Đối chứng:** hộp thoại thứ hai có nút giống hệt nhưng câu hỏi khác thì vẫn hỏi (L-250); chọn "Tôi tự thao tác" thì hệ thống không bấm; màn đã đổi trong lúc chờ thì không bấm.

---

## 4. Chờ vô ích sau khi hệ thống gõ 🟠

**Triệu chứng:** AI đã thấy "aaa" trong ô nhưng gọi `wait_for_screen_change(after="my_action", timeout_s=25)`; máy chờ 26,9 giây và chụp liên tục (cả step 32 ảnh).

**Nguyên nhân (nhiều khả năng):** lời nhắn của hệ thống nói đã bấm nút xác nhận, bảo nhìn màn mới, rồi nói "chưa đọc lại được" chữ đã gõ. AI hiểu là còn phải chờ kết quả.

**Cách sửa**
1. Lời nhắn nói rõ: ô đã có chữ gì, form **chưa** được gửi.
2. Chờ `after="my_action"` mà màn đứng yên, giống màn AI vừa thấy khoảng 5–6 giây → trả về, không đợi hết giờ. Đo thời gian app phản hồi trong trace cũ trước khi chốt con số.

**Đối chứng:** `after="external"`, màn trống hoặc có vòng xoay tải thì vẫn chờ đủ giờ.

---

## 5. Lấy mô tả nhỏ làm tên món 🟡

**Nguyên nhân:** `_named_line` (`svg_choice.py`) chọn khối chữ cao nhất. Mô tả 2 dòng được đọc thành một khối nên cao hơn dòng tên.

**Cách sửa:** so chiều cao của **một dòng**, không so cả khối; cỡ chữ gần bằng nhau thì xét thêm độ đậm, rồi lấy dòng trên. Không loại theo độ dài chuỗi.

**Test:** `a3862189`, tên đúng là "Trà sữa hạnh nhân". Đối chứng: tên dài 2 dòng; nhãn nhỏ nằm trên tên.

---

## 6. Thẻ form thừa nhóm 🟡

**Triệu chứng:** [Gặp mặt ở sảnh, Khác] hiện 2 lần, lần sau dưới tên của ô ghi chú.

**Nguyên nhân** (`form_stitcher.py`)
- `pair_scroll_shift` trả `None` giữa màn 2 và 3, nên lựa chọn bị tính 2 lần. Chưa rõ vì sao không ghép được.
- Tên của ô nhập bị nhận làm tiêu đề nhóm.

**Cách sửa**
1. Tìm và sửa lý do không ghép được 2 màn.
2. Tên của ô nhập không được làm tiêu đề cho nhóm lựa chọn.
3. Chỉ gộp 2 nhóm giống hệt khi có bằng chứng là cùng một chỗ trên trang.

**Test:** `e3e28283`, `4e6d5f0b`, `2720eec9` (có địa chỉ thật). Đối chứng: hai nhóm thật sự khác nhau nhưng cùng lựa chọn (ví dụ mức đá và mức đường) không bị gộp.

---

## 7. "Hệ thống làm thay" không nói làm gì 🟡

**Cách sửa:** `block_notice.py` ghi thêm AI định bấm gì và hệ thống đã làm gì; `apps/showcase_ui/src/app/utils/system-notice.util.ts` hiện "AI định bấm X → hệ thống đã bấm Y". Build lại UI.

Backend trả dữ liệu có cấu trúc (AI định làm gì với mục nào, hệ thống đã làm gì với mục nào, lý do); giao diện chỉ dịch và trình bày, không tách câu tiếng Anh. Viết "đã bấm", chỉ viết "đã chọn" khi có xác nhận. Bước hệ thống tự cuộn (step 18) cũng ghi lý do cuộn.

**Dữ liệu có sẵn:** `metadata["pick_applied"]` và sự kiện chốt (`target_desc`, `matched_item`, `picked`).

**Đối chứng:** run cũ thiếu dữ liệu vẫn hiện câu chung như hiện tại.

---

## 8. Chứng minh hết trang 2 lần 🟢

**Triệu chứng:** step 27 đã chứng minh hết trang; step 28–29 lùi đọc bù rồi về lại cuối; step 30 chứng minh lần nữa, thừa 4,5 giây.

**Cách sửa** (`form_probe.py`): nhớ màn lúc đã chứng minh hết trang; cuộn về **đúng** màn đó thì dừng.

**Giữ nguyên:** vuốt từ 2 chỗ ở lần đầu, bước lùi đọc bù.

**Đối chứng:** về màn khác màn đã nhớ thì vẫn cuộn tiếp; danh sách lựa chọn đọc được không đổi.

---

## Câu lệnh cho từng session

Mỗi đợt một session, xong đợt trước mới sang đợt sau.

```text
Đợt 1: Đọc docs/KE_HOACH_SUA_LOI_RUN_758919EC.md và làm mục 1. Viết test đỏ từ ảnh thật trước, rồi mới sửa. Đo cách so mới trên các cặp ảnh cũ, báo số lần bắt đúng và báo nhầm. Không làm mục khác, chưa commit.
Đợt 2: Đọc docs/KE_HOACH_SUA_LOI_RUN_758919EC.md và làm mục 2, 3, 4, lần lượt từng mục, test đỏ trước. Không làm mục khác, chưa commit.
Đợt 3: Đọc docs/KE_HOACH_SUA_LOI_RUN_758919EC.md và làm mục 5, 6, lần lượt từng mục, test đỏ trước. Không làm mục khác, chưa commit.
Đợt 4: Đọc docs/KE_HOACH_SUA_LOI_RUN_758919EC.md và làm mục 7, 8, lần lượt từng mục, test đỏ trước, build lại UI. Chưa commit.
```

## Chưa làm, đang theo dõi

- **AI bấm ô Tìm kiếm thay vì vào mục Đồ ăn:** không lặp lại ở run này.
- **Quán có dòng "Xem tất cả 52 quán":** chờ quyết định vào luôn (hiện tại) hay hỏi trước.
- **Tốc độ:** ngoài lúc chờ người dùng, run mất khoảng 838 giây: đọc màn 271 (85 lần), AI 263 (68 lần), chụp ảnh 131 (212 ảnh). Làm sau khi sửa lỗi; ưu tiên giảm số lần. Ý tưởng cần đo: dùng ảnh thu nhỏ cho các ảnh chỉ để so sánh.

## Khi xong mỗi mục

1. `uv run python scripts/test_fast.py` pass hết.
2. Thêm mục `[L-NNN]` vào `docs/LOI_DA_GAP.md` (grep số mới trước khi dùng) và cập nhật `KE_HOACH_TOI_UU_ARTEMIS.md`.
3. Đổi trạng thái trong bảng đầu file này.
