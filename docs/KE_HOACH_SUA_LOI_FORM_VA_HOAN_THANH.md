# KẾ HOẠCH SỬA LỖI KIỂM TRA FORM, HOÀN THÀNH TÁC VỤ & TỐI ƯU CUỘN DANH SÁCH

> **Bối cảnh:** Tổng hợp từ phân tích trace thực tế `7dafe7fe-dacd-4daa-9902-d367c9363c40`, review module `L-107` (`dimmed_options.py`) và tối ưu cuộn danh sách có điểm neo (`L-105`).
> **Đây là kế hoạch duy nhất cho phần form.** Đã gộp "Kế hoạch điều hướng form" (2026-12-04, bước 0–4) vào đây: bước 0–1 đã xong (Mục 0), bước 2–4 là Mục D. Bước 5 cũ (màn không có XML: neo bằng dải ảnh/OCR) **đã bỏ**, chưa cần.
> **Nguyên tắc bắt buộc (`AGENTS.md` §2.7, §3, §5):**
> - Tuyệt đối không hardcode tên app, tên nút hay từ khóa ngôn ngữ cụ thể.
> - Không dồn nghiệp vụ vào `runner.py` — viết hàm thuần hoặc tách vào `FormMemoryMixin`, `user_rules.py`, `FormProbeMixin`.
> - Chỉ kết luận xong khi toàn bộ bộ test hồi quy pass 100% và đã chạy kiểm chứng trên thiết bị thật.

---

## Tổng quan thứ tự ưu tiên

| Thứ tự | Hạng mục | Mức độ ảnh hưởng | File chính liên quan | Trạng thái |
|:-:|:--|:--|:--|:-:|
| **1** | **Mục B:** Miễn kiểm tra lại màn trung gian ở màn cuối (`MUST DO`) | Nghiêm trọng — ép run đã xong thành `FAIL` | `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/runner.py` | ✅ Xong (L-109) |
| **2** | **Mục A1:** Giữ ngữ cảnh nhóm khi tiêu đề cuộn khuất lên trên | Cao — báo sai "chưa bấm" dù đã bấm & mọc tick | `artemis/agents/flash/form_memory.py`, `artemis/agents/flash/runner.py` | ✅ Xong (L-110) |
| **3** | **Mục A2:** Nhận diện tick cho radio / custom control qua ảnh ô chọn | Cao — tốn ~4–5 lượt AI bị chặn oan ở nút CTA | `artemis/agents/flash/form_memory.py`, `artemis/agents/flash/runner.py` | ✅ Xong (L-111) |
| **4** | **Mục D1:** Hệ thống tự cuộn tới lựa chọn còn thiếu (0 lượt AI) | Giảm lượt LLM | `artemis/agents/flash/form_memory.py` (module mới nếu > 150 dòng) | Chưa làm |
| **5** | **Mục D2:** Bản đồ thứ tự option để biết hướng cuộn trong nhóm dài | Giảm vuốt sai hướng | `artemis/agents/flash/form_probe.py`, `form_memory.py` | Chưa làm |
| **6** | **Mục D3:** Vuốt không quán tính (giữ cuối nét), chỉ bật cho form | Giảm vuốt lố mất neo | `GestureController.java`, `action_executor.py` | Chưa làm |
| **7** | **Mục C:** Ca biên còn lại của `L-107` | Thấp — chờ dữ liệu thật | `artemis/agents/flash/dimmed_options.py` | Chờ dữ liệu |

---

## 0. Đã xong (2026-12-04, chưa commit)

| Hạng mục | Kết quả |
|:--|:--|
| **L-107** lựa chọn mờ (hết hàng) nhận bằng ảnh, khoá trên thẻ | `dimmed_options.py`; quét 84 màn probe cũ 0 bắt nhầm; **máy thật `7dafe7fe`: khoá "Trân Châu Matcha Phô Mai" ở cả 2 nhóm topping, gửi lựa chọn đó bị runner từ chối** |
| **Mục C1** `_group_spans` với tiêu đề có `*` | Đã sửa sau review (so tiêu đề sau khi bỏ `*`), test `test_required_header_with_star_keeps_the_group_above_measurable` |
| **L-108** helper trả cây UI cũ sau khi cuộn | Helper v1.2.2 gọi `clearCache()` trước mỗi lần đọc cây (Grab cuộn không phát sự kiện); đã cài lên máy, khớp `uiautomator dump` |
| **L-108** thẻ trùng lựa chọn khi model ghi giá vào nhãn | `choice_label_core` bỏ đuôi giá khi so; giữ `Ly (2)`, `1.5L`, `-10%` |
| **Bước 0** chạy máy thật L-101..L-108 | `7dafe7fe`: thẻ đủ 4 nhóm (6/19/10/22), 4 lựa chọn áp đúng (giá 58.000 = 42.000 + 7.000 + 2.000 + 7.000), dừng ở "Basket • 1 Item", không bấm thanh toán. Lộ ra lỗi A1, A2, B bên dưới |
| Hồi quy | mcp/agents/llm/workflow/utils/admin_console **1662 passed, 3 skipped** (1 fail chập chờn `test_ai_io_logger`, chạy riêng pass) |

---

## 1. Mục B — Sửa lỗi kiểm tra `MUST DO` trên màn hình cuối (`7dafe7fe`)

### 1.1. Hiện tượng & Nguyên nhân gốc
- Trong `traces/7dafe7fe-dacd-4daa-9902-d367c9363c40`, ở Step 17 model bấm `Add to Basket - 58.000`, quay về trang quán và hiển thị `Basket • 1 Item` (đúng điều kiện dừng).
- Khi gọi `report_task_status(status="completed")`, hàm `_requires_visible_evidence` (`artemis/agents/flash/user_rules.py`) gắn cờ mọi mục `MUST DO` chứa chữ số hoặc ngoặc kép. Vì `"Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2"` có số `1`, `2` (và `"Trang MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER"` có số `1`), `_missing_concrete_must_do` bắt model phải trích nguyên văn các chữ đó trên màn hình cuối (trang quán).
- Sau 3 lần từ chối ở `_check_completion_verification` (`artemis/agents/flash/runner.py`), nhánh cứu chỉ áp dụng cho `kind == "ungrounded"`, còn `kind == "missing_schema"` bị ép thành `args["status"] = "failed"`.

### 1.2. Cách sửa đề xuất (có kiểm chặt chống "báo xong ảo")
1. **Thu thập bằng chứng lịch sử do hệ thống tự ghi trong phiên (`FlashRunner`):**
   - **Nhóm & lựa chọn form đã thực hiện:** Chỉ ghi nhận các nhóm trong `_form_memory` khi **các lựa chọn pending của nhóm đó đã được đánh dấu `tapped`/`verified`, hoặc form đã được rời đi hợp lệ qua thao tác bấm nút đáy** *(không ghi nhận chỉ vì mới hỏi xong thẻ `ask_user_choice`, tránh model hỏi xong bỏ ngang)*.
   - **Nhãn phần tử đã bấm thành công:** Lưu nhãn văn bản của các nút/mục đã thực thi `click` thành công (ví dụ `"Add to Basket"`).
   - **Chữ đã gõ:** Dùng lại `typed_history` sẵn có (L-078).
   - **Tiêu đề / văn bản màn hình đã đi qua:** Lưu các tiêu đề màn hình / văn bản từng quan sát trong phiên để xử lý các `must_do` nêu tên màn hình trung gian có số (như `"Trang MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER"`).
     - ⚠️ *Review:* "đã thấy" không có nghĩa là "đã làm". Chỉ lấy văn bản của **màn hình mà agent đã thao tác thành công trên đó** (có tap/gõ trên màn đó), và cụm `must_do` phải **chứa nguyên văn** một phần tử của màn đó (bỏ dấu, gộp khoảng trắng). Không lấy mọi chữ từng quan sát: danh sách sản phẩm có "2 vé" sẽ cho "mua 2 vé" qua oan.
2. **Kiểm khớp theo từng cụm trong `verify_completion_checks` (`user_rules.py`):**
   - Tách `must_do` theo dấu ngăn cách liệt kê (như `, ` có khoảng trắng sau, tránh cắt nhầm số tiền kiểu `100,000`).
   - Cụm nào có chữ số hoặc ngoặc kép nhưng **khớp nguyên cụm** với một mục trong bằng chứng lịch sử hệ thống thì được miễn kiểm tra bắt buộc phải hiện trên màn hình cuối.
   - Các cụm nêu **giá trị/số lượng kết quả thật** (ví dụ `"mua 2 vé"`, `"giá dưới 30.000"`) không khớp tên nhóm/màn cũ hay nút đã bấm vẫn bắt buộc phải trích đúng từ màn hình cuối như cũ.
3. **Sửa nhánh `refusals >= 3` và nhắc L-078 (`runner.py`):**
   - Không ép `status="failed"` cho `kind == "missing_schema"` khi mục thiếu là bước quá khứ không còn trên màn hình và không có `match="no"` hay `forbidden_tap_blocked`.
   - Nếu nút được nhắc trong L-078 (ví dụ `'Add to Basket'`) đã có bằng chứng bấm thành công trước đó thì không chặn nhắc thừa 1 lượt.

### 1.3. Test cần viết (`tests/unit/agents/test_flash_user_rules.py` / `test_flash_runner_ledger.py`)
- Tên nhóm/màn hình có số đã hoàn tất ở bước trước → pass kiểm tra hoàn tất ở màn cuối khác.
- Nhóm mới chỉ hỏi `ask_user_choice` nhưng **chưa bấm áp dụng** → vẫn bị chặn.
- Giá trị số lượng/tiền thật chưa hoàn thành → vẫn bị chặn.
- Cụm có dấu phẩy trong số tiền (`"100,000"`) không bị tách gãy.
- Chữ đã gõ (`typed_history`) vẫn pass như cũ.

---

## 2. Mục A — Sửa lỗi bộ nhớ form không nhận được tick (`7dafe7fe`)

### 2.1. Nguyên nhân 1 — Mất ngữ cảnh nhóm khi tiêu đề cuộn khuất lên trên
- **Hiện tượng:** Step 6 bấm `[43]` `"Trân Châu Hoàng Kim"`, ngay sau đó XML xuất hiện `[7] "checkbox_tick"` và nút đáy tăng `42.000 → 49.000`, nhưng `_update_form_selection_evidence` bỏ qua hoàn toàn vì `"Trân Châu Hoàng Kim"` có ở cả 2 nhóm topping (`ambiguous = True`) và trên màn lúc đó không thấy tiêu đề nhóm nào (`_owning_form_group` trả `None`).
- *Đã kiểm trace:* node chỉ báo tick (`"checkbox_tick"`, 19 lần trong `ai_io.log`) **có** mọc ra cho ô checkbox topping, nên logic "chỉ báo nhỏ mới xuất hiện cạnh nhãn" hiện có sẽ tự xác nhận được khi biết nhóm. A1 một mình đủ cho checkbox; radio (Ly Mua, Ly Tặng) không có node như vậy nên cần A2. Không so chuỗi `"checkbox_tick"` (AGENTS §2.7), chỉ dùng "node nhỏ mới xuất hiện".
- **Cách sửa (`artemis/agents/flash/form_memory.py`):**
  1. Theo dõi `active_scroll_group` khi di chuyển trong form:
     - Khi màn hình có tiêu đề nhóm ở phần cuối/trên cùng trước khi cuộn xuống (`swipe direction="down"`), ghi nhớ tiêu đề nhóm cuối cùng đó làm `active_scroll_group`.
     - **Giữ bền `active_scroll_group` qua các cú `click` liên tiếp trên cùng màn hình** (không chỉ kiểm tra `last_action == swipe`, vì nếu bấm 2 topping liên tiếp trên cùng 1 màn không heading thì cú bấm thứ 2 sẽ mất ngữ cảnh).
     - **Chặn kế thừa khi `overshoot`:** Nếu cú `swipe down` vừa rồi làm mất điểm neo (`anchor` biến mất khỏi màn hình — như đã xảy ra ở Step 5 trace `7dafe7fe`), **xóa `active_scroll_group`** vì cú vuốt có thể đã lướt qua cả tiêu đề nhóm tiếp theo (tránh phạm lại L-103 tick nhầm nhóm).
     - Reset `active_scroll_group` khi vuốt `up`, khi màn hình hiển thị tiêu đề nhóm mới, hoặc khi rời form.
  2. Khi tap trực tiếp thành công vào hàng khớp nhãn (`tap_action and action_ok and label_still`) mà `owner is None` và `ambiguous=True`:
     - Dùng `active_scroll_group` (nếu hợp lệ và không overshoot) để xác định đúng nhóm đang thao tác.
     - Ngoài ra, nếu trong `_pending_form_selections` **chỉ còn duy nhất 1 lựa chọn chưa `verified`** mang tên nhãn đó, có thể ưu tiên khớp vào lựa chọn duy nhất đó sau cú tap trực tiếp trúng hàng.

### 2.2. Nguyên nhân 2 — Không thấy dấu tick trên radio / custom control không đổi XML
- **Hiện tượng:** Grab vẽ chấm tròn radio trực tiếp lên node `(button)` cũ, không sinh node mới và giữ `checked="false"`, nên Step 3 (`Trà Nho Mẫu Đơn Giã Tay L`) và Step 8 (`Trà Lựu Đỏ Thạch Dừa M`) bị báo *"tapped but no tick seen"*.
- **Cách sửa (`artemis/agents/flash/form_memory.py` + `runner.py`):**
  1. **Truyền ảnh trước & sau action (`pre_img_bytes`, `post_img_bytes`)** vào `_update_form_selection_evidence` (cả hai đều đã có sẵn trong `FlashRunner`).
  2. **Đo chiều tăng mực/màu bên trong ruột ô chọn (thay vì flip mù theo mọi thay đổi pixel):**
     - Khi `tap_action and action_ok` trúng hàng và nhãn vẫn còn trên màn (chấp nhận dịch nhẹ vài pixel khi banner/CTA đổi chiều cao bằng cách tìm box control riêng trên `pre` và box mới tương ứng trên `post`, không cố định tọa độ `pre`).
     - Cắt vùng tâm của ô control nhỏ bên trái nhãn (`rb[2] <= lb[0] + sw * 0.05`).
     - Đo độ lấp đầy / mực khác nền ở tâm ô (`post_fill` vs `pre_fill`):
       - Chỉ khi **độ lấp đầy tăng rõ rệt** (`rỗng → có chấm/dấu V/tô màu`) mới đánh dấu `verified = True`.
       - Nếu ngược lại (`đầy → rỗng`, tức bấm nhầm làm bỏ tick một ô đã chọn sẵn) → đặt `verified = False`, tránh nhận nhầm thao tác bỏ tick thành đã tick.
  3. **Bằng chứng phụ (backup, không phụ thuộc app):**
     - **Giá nút đáy CTA tăng khớp phụ phí:** Khi dòng vừa bấm có kèm giá (ví dụ `+2.000`, `+7.000`) và nút đáy CTA đổi số tiền tăng đúng bằng phần phụ phí đó → `verified = True`.
     - **Trạng thái nhóm đổi sang hoàn thành:** Chỉ dùng bổ trợ kèm kiểm soát cùng hàng, không đứng một mình thay thế kiểm tra ô chọn.

### 2.3. Test cần viết (`tests/unit/agents/test_flash_user_choice.py`)
- Dùng dữ liệu màn hình thật từ trace `7dafe7fe` (Step 3, Step 5, Step 6, Step 8):
  - Bấm `Trân Châu Hoàng Kim` khi heading đã cuộn khuất (không overshoot) và bấm 2 topping liên tiếp trên cùng màn → đều ghi nhận đúng nhóm Ly 1.
  - Vuốt `down` bị overshoot qua màn không heading → **không** gán nhầm sang nhóm cũ.
  - Ảnh ô radio Step 3 & Step 8 chuyển từ rỗng → có chấm → `verified=True`; bấm trượt không đổi ảnh → giữ `verified=False`; bấm làm bỏ tick (đầy → rỗng) → giữ `verified=False`.

---

## 3. Mục C — Vá các chỗ hở của `L-107` (`dimmed_options.py`)

Qua rà soát code hiện tại của `dimmed_options.py` và `form_probe.py`:
1. ✅ **ĐÃ SỬA** — **Sửa bug `_group_spans` với nhóm bắt buộc có dấu `*` (`artemis/agents/flash/dimmed_options.py`):**
   - `extract_form_groups` cắt `" *"` khỏi `g["title"]`, nhưng `_group_spans` đang so `_clean_label(e.get("text")) == title` nên không khớp được node XML `"Chọn Topping *"`. Hậu quả: nhóm ngay trước đó bị span rỗng `(prev, prev)` và bị bỏ qua không đo.
   - **Cách sửa:** Chuẩn hóa bỏ `" *"` ở cuối (`_clean_label(e.get("text")).rstrip(" *").strip() == title`).
2. ❌ **KHÔNG LÀM (quyết định 2026-12-04)** — **Xử lý nhóm có ≥ 50% món hết hàng (`dimmed_options.py`):**
   - Đề xuất cũ: thay `statistics.median` bằng P75/P80.
   - Lý do không làm: chỉ nhìn độ đậm thì "1 nhãn nhấn đậm (chip đang chọn) + 2 nhãn xám thường" giống hệt "1 nhãn thường + 2 nhãn mờ". P75 sẽ **khoá nhầm** lựa chọn hợp lệ (người dùng không chọn được), tệ hơn để sót (sót = hành vi cũ, guard nhả ở trần). Thử P75 trên 84 màn đã lưu: kết quả y hệt trung vị, chưa có dữ liệu phân biệt. Chỉ xem lại khi gặp ca thật; khi đó làm bản mềm: ghi chú "có thể không chọn được", không khoá.
3. **Hỗ trợ thêm các ca biên nếu gặp thực tế (chờ dữ liệu):**
   - Option có `enabled=false` trong XML: khoá luôn không cần đo ảnh (chắc chắn hơn ảnh; hiện chỉ dùng ở nhánh hỏi lại `form_memory.py` ~642).
   - `extract_form_groups` bỏ sót "Trân Châu Tươi" (`6c8abf4c` down_3): lỗi trích nhóm, hàng bị sót thì không được đo mờ.
   - Kiểm tra xem danh sách `pick_item` có cần khóa món mờ tương tự `form_options` hay không.
   - Thu thập thêm ảnh thật chế độ tối (dark mode) để hiệu chỉnh ngưỡng `_INK_DELTA` nếu chữ mờ quá sát màu nền tối.

---

## 4. Mục D — Cải tiến cuộn danh sách nhanh & không bỏ sót (Thuần App/XML)

> Bước 2–4 của kế hoạch điều hướng form cũ. Làm sau A/B vì D dựa trên đúng các bằng chứng tick/nhóm của A.

1. **(D2) Lưu bản đồ vị trí tương đối từ `FormProbeMixin` vào `_form_memory`:**
   - Ghi nhận thứ tự phẳng toàn bộ hàng/option (`probe_step` và `option_index` trong nhóm) lúc `_collect_form_groups_across_scrolls` quét form.
   - Cho `_form_group_direction` chỉ đúng hướng `above`/`below` cả khi đang đứng **bên trong 1 nhóm rất dài** (hiện trả `None` nếu đang ở giữa nhóm đó).
   - Cho `_scroll_form_probe_back` dừng ngay khi gặp nhóm mục tiêu đầu tiên có lựa chọn của user thay vì luôn cuộn ngược hết lên đỉnh.
2. **(D1) Tự động cuộn có neo ở tầng Python (`Auto-scroll to next pending pick`):**
   - Khi màn hiện tại không còn lựa chọn nào chưa tick, cho Python tự chạy vòng lặp swipe có neo (kết hợp kiểm overshoot ngay sau mỗi bước) đến khi thấy lựa chọn chưa tick tiếp theo rồi mới trả lượt cho LLM bấm — giảm đáng kể số lượt gọi VLM.
   - Kích hoạt khi: guard CTA từ chối vì còn lựa chọn chưa thấy/chưa bấm, **hoặc** model đã tick hết lựa chọn đang hiện.
   - Điều kiện dừng: lựa chọn đích hiện trên màn, nằm **đúng nhóm** (`_owning_form_group`, L-103) và **không `under_bar`**; trần số lần vuốt (ví dụ 6) để không lặp vô hạn. Xong thì báo model index của hàng đích.
   - Hướng vuốt lấy từ thứ tự nhóm/option của probe (D2); không biết hướng thì không tự cuộn.
3. **(D3) Triệt tiêu quán tính fling ở tầng Android Helper (`GestureController.java`):**
   - Thêm tùy chọn giữ ngón tay `80–120ms` ở cuối nét `swipe` (dùng `willContinue=true` + `continueStroke`) để vận tốc cuối về 0, tránh fling làm trôi mất điểm neo.
   - **Chỉ bật theo từng cú vuốt (opt-in)** cho vuốt form/probe/nâng hàng/vuốt có neo; **không bao giờ mặc định**: pager ngang, kéo đóng sheet, vuốt để xoá cần vận tốc.
   - Đường ADB (không có helper) cần `input motionevent DOWN/MOVE/UP`; kiểm trên máy trước khi dựa vào.
   - Số đo làm mốc: trên 150 cú vuốt thật, nội dung dịch 0–2.08 lần quãng ngón tay (trung vị 0.4).
   - Đổi helper thì tăng `versionCode` và chạy `build_apk.sh` (như L-108: v1.2.2 → v1.2.3).

> ~~Bước 5 cũ: màn không có XML — neo bằng dải ảnh (template match) và OCR mờ~~ — **đã bỏ (2026-12-04)**, chưa cần.

---

## 5. Checklist thực hiện & Nghiệm thu

- [x] **Bước 1:** Triển khai **Mục B** (L-109) + unit test trong `tests/unit/agents/`.
- [x] **Bước 2:** Triển khai **Mục A1** (L-110, danh sách phần tử thật `7dafe7fe`) + **Mục A2** (L-111, ảnh thật `6f8514ba` step 10 vì `7dafe7fe` không lưu ảnh).
- [x] **Bước 3:** Vá **Mục C1** (`_group_spans` dấu `*`) — đã xong. C2 (phân vị) không làm; C3 chờ dữ liệu.
- [x] **Bước 4:** Chạy toàn bộ hồi quy (1330 passed, 5 skipped):
  ```bash
  cd /home/nhat/Workspace/artemis && uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/ tests/unit/workflow/ tests/unit/utils/ tests/unit/admin_console/
  ```
- [ ] **Bước 5:** Kết nối thiết bị thật (`adb devices`), chạy lại kịch bản combo Grab (`7dafe7fe` style) xác nhận: khóa đúng món mờ, không báo sai tick, đi 1 mạch tới giỏ và `report_task_status(completed)` pass ngay ở lần đầu.
- [x] **Bước 6:** Cập nhật `LOI_DA_GAP.md`, `KE_HOACH_TOI_UU_ARTEMIS.md`, và `docs/FLOW_DIEU_KHIEN_THIET_BI.md` theo `AGENTS.md` §3.
- [ ] **Bước 7 (tối ưu tiếp):** Triển khai **Mục D** theo thứ tự D2 → D1 → D3 (D1 cần hướng từ D2; D3 đổi helper nên làm cuối), mỗi mục một mục `LOI_DA_GAP` + chạy máy thật.
- Chạy máy thật: chỉ tới bước thêm giỏ, không bao giờ bấm thanh toán/đặt đơn; người dùng có thể cuộn khi thẻ đang chờ trả lời (agent quan sát lại sau khi có câu trả lời, `_reobserve_after_resume`), nhưng không chạm máy sau khi đã trả lời.

