# KẾ HOẠCH: GHÉP TRANG DÀI GOM NHÓM BẰNG TÍN HIỆU SVG + MỞ RỘNG `INPUT` & `STEPPER` TRÊN THẺ FORM

Ngày: 2026-12-16 · Trạng thái: **Bản thiết kế v1 — chờ review trước khi code** · Nối tiếp L-167, L-171, L-172, L-173

---

## 1. Hiện trạng & Vấn đề cốt lõi

### 1.1. Điểm yếu của cách gom nhóm hiện tại (`form_probe.py` + `svg_choice.py`)
Hiện tại, hệ thống trích nhóm **từng màn hình rời rạc** rồi dùng `_merge_batch` ghép dần vào `accum`. Cách này có 2 giới hạn cấu trúc:
1. **Nhận tiêu đề bằng phương pháp loại trừ:** chữ nào không phải nhãn của ô chọn và không phải giá tiền thì bị coi là tiêu đề nhóm → dễ nhận nhầm dòng OCR lỗi, tên món bị thanh ghim cắt, hoặc nhãn trạng thái thành tiêu đề.
2. **Đắp vá nhiều quy tắc ghép từng trường hợp (~8 quy tắc trong `form_probe.py`):** `matched_key`, `merged_title_marks` (`Chọn`/`Chon`), `_stem_twin` (`*` đọc thành số), `_misread_twin` (`Chọn Ly Mua`/`Chọn Ly viua`), `dropped_subset_of_last`, `dropped_subset_of_earlier`, `merged_into_last_headerless`, `merged_misread_heading_over_overlap` (`over_overlap`). Sang app mới (không có chip luật, tiêu đề cùng cỡ chữ, bố cục 2 cột, dùng switch/chip/stepper) dễ phát sinh tiếp trường hợp mới.

### 1.2. Dữ liệu thị giác SVG đã có nhưng chưa được truyền/dùng
Trong chuỗi SVG gửi cho AI, mỗi phần tử text vốn đã mang `font-size`, `class` (đậm/thường), `x` (lề trái), nhưng `svg_observation._element()` (`artemis/vision/svg_observation.py:123-148`) hiện **chưa đưa `font_size` và `bold` vào dict phần tử của `state.indexed_elements`**.

### 1.3. Nhu cầu mở rộng cho mọi form thực tế (Grab và các app khác)
Ngoài nhóm lựa chọn `radio`/`checkbox`/`switch`/`chip`, các trang form thực tế còn có:
- **Ô nhập liệu ngắn (`data-kind="input"`):** ví dụ ô ghi chú cho quán (`Note`), số tầng/phòng (`Block / floor / unit no.`). Bộ chuyển SVG đã nhận sẵn (L-145, L-146, L-164).
- **Bộ chọn số lượng (`−  1  +`):** ví dụ chọn số lượng ly/món ở chân trang Grab hoặc từng mục. Bộ chuyển SVG đã nhận sẵn qua `artemis/vision/stepper.py` (L-157, viết 2 nút `−`/`+` thành `data-kind="block"` kèm text số ở giữa).

---

## 2. Giai đoạn 1 — Ghép trang dài (Page Stitching) & Gom nhóm 1 lần bằng tín hiệu SVG

Mục tiêu Giai đoạn 1: **thay toàn bộ logic gom nhóm từng màn + ~8 quy tắc ghép** bằng 1 pipeline ghép trang thuần hình học, chỉ dựa vào tọa độ, kiểu chữ và loại control (100% app-agnostic).

### 2.1. Bổ sung thuộc tính thị giác từ SVG (`artemis/vision/svg_observation.py`)
- Khi dựng `elements` từ SVG trong `parse_wire_svg` / `_element`:
  - Truyền thêm **`font_size: int`** (từ thuộc tính `font-size` của `<text>`, nếu không có thì ước lượng từ chiều cao `bounds[3] - bounds[1]` để tương thích ngược với fixture cũ).
  - Truyền thêm **`bold: bool`** (khi `<text>` có `font-weight="bold"` hoặc dùng CSS class có `font-weight:bold` trong `<style>` của SVG).
  - Không đổi schema các trường cũ → 100% tương thích ngược với toàn bộ test hiện có.

### 2.2. Module mới `artemis/agents/flash/form_stitcher.py` (hàm thuần, AGENTS §5)

Quy trình 4 bước từ danh sách `screens = [screen_0, screen_1, ..., screen_{M-1}]` do `form_probe` thu được:

```
screens[0..M-1] (mỗi màn có els + shot)
   │
   ▼
Bước 1 — Bỏ phần tử cố định (Pinned Chrome)
   • Dùng scroll_anchor.pinned_keys + exact_pinned (phần tử đứng yên ở dải trên/dưới
     trong khi các neo nội dung dịch chuyển) để loại bỏ thanh tiêu đề ghim, nút CTA đáy,
     thanh địa chỉ trình duyệt khỏi mọi màn.
   │
   ▼
Bước 2 — Ghép lên trục tọa độ trang chung (Y_page)
   • offset[0] = 0.0
   • Với mỗi màn k = 1..M-1:
     - Đo shift_k = scroll_shift(screens[k-1], screens[k], height)
     - Nếu mất neo (shift_k is None): dùng khoảng ước lượng từ swipe_debug (span * height)
       (bước lùi nửa nhịp của form_probe đã hạn chế tối đa trường hợp mất neo).
     - offset[k] = offset[k-1] + shift_k
   • Mỗi phần tử e ở màn k nhận tọa độ trang:
     y_page = offset[k] + (b[1] + b[3]) / 2.0
     box_page = [b[0], b[1] + offset[k], b[2], b[3] + offset[k]]
   │
   ▼
Bước 3 — Khử trùng theo vị trí & bầu chọn chữ đa số (Spatial Deduplication)
   • Hai phần tử cùng loại (text với text, control với control) từ các màn khác nhau
     có |y_page_1 - y_page_2| <= tol_y (max(18 px, 0.015 * H)) và chồng ngang X >= 40%
     được gộp thành 1 thực thể duy nhất trên trang dài!
   • Chọn nhãn đại diện cho thực thể đã gộp:
     - Bỏ qua các bản đọc bị cắt sát mép trên/dưới (cut-off hoặc sát 8% mép vùng nội dung).
     - Nếu xuất hiện trên ≥ 3 màn: lấy cách đọc xuất hiện nhiều lần nhất (majority vote).
     - Nếu hòa (2 màn đọc khác dấu, vd "Củ"/"Cú" hay "Chọn Ly Mua"/"Chọn Ly viua"):
       ưu tiên bản đọc nằm gần giữa màn hình hơn (ít bị mép thanh ghim che) và nhiều dấu
       tiếng Việt chuẩn hơn.
   • Lưu kèm `screen_refs: list[tuple[int, float]]` (danh sách `(screen_idx, y_on_screen)`
     mà thực thể xuất hiện) để cấp trực tiếp cho `form_applier`!
   │
   ▼
Bước 4 — Gom nhóm 1 lần trên toàn bộ trang dài (Single-Pass Visual Grouping)
   • Trích tất cả các hàng lựa chọn trên trang dài (radio / checkbox / switch / chip),
     sắp xếp theo y_page tăng dần.
   • Tính thống kê chuẩn của trang:
     - `med_opt_fs` = trung vị `font_size` của nhãn lựa chọn.
     - `med_row_gap` = trung vị khoảng cách dọc giữa 2 hàng lựa chọn liền kề.
     - `ctrl_col_x` = cột lề trái của ô chọn (hoặc nhãn nếu ô chọn ở bên phải).
   • Chấm điểm ứng viên tiêu đề nhóm (cho các dòng text không thuộc hàng lựa chọn &
     không phải giá tiền), dùng **điểm đa tín hiệu (soft score)** để không phụ thuộc 1 dấu hiệu:
     - +2.0: `font_size >= 1.15 * med_opt_fs` (chữ to hơn nhãn option)
     - +1.5: `bold == True` (chữ đậm hơn)
     - +1.0: nằm thẳng lề trái `x <= ctrl_col_x + 0.04 * W` (trong khi nhãn option thụt vào)
     - +1.5: có chip luật hình viên thuốc (pill/block) hoặc chữ luật ngắn nằm cùng hàng bên phải
     - +1.0: khoảng trống phía trên `gap_above >= 1.35 * med_row_gap` hoặc có đường kẻ phân cách
     - -3.0: nằm cùng hàng với ô chọn hoặc cùng hàng với giá tiền (`+10.000`, `42.000đ`)
     - Ngưỡng chấp nhận tiêu đề: `score >= 2.0` (và có ít nhất 1 hàng lựa chọn bên dưới trước
       tiêu đề kế tiếp).
   • Gán mỗi hàng lựa chọn vào tiêu đề gần nhất phía trên nó:
     - Hai nhóm trùng tên món ("Topping ly 1" ở y_page=1400 và "Topping ly 2" ở y_page=3600)
       **tự động tách riêng hoàn toàn** vì nằm ở 2 đoạn y_page khác nhau.
     - Nhóm chọn 1 hay chọn nhiều: ưu tiên suy từ **loại ô chọn** (`radio` → single-select,
       `checkbox` → multi-select) trước, chỉ đọc số tối đa từ chip luật nếu có.
     - Hỗ trợ bố cục 2 cột / chip ngang: các hàng có cùng `y_page` (± 0.5 * row_height) được
       gom chung vào cùng nhóm phía dưới tiêu đề chung.
```

### 2.3. Liên kết với `form_applier.py` (không mất lợi ích của L-172)
- Vì mỗi hàng trên trang dài đã giữ sẵn `screen_refs = [(screen_idx, y_on_screen), ...]`, bước stitch xuất ra luôn cấu trúc `self._form_probe_map` tương thích 100% với `FormApplierMixin` hiện tại:
  - `form_applier` vẫn dùng **bản đồ màn đã lưu + `locate_on_probe_map`** (không bị sai số cộng dồn khi vuốt ngược).
  - Các hàng trên mỗi màn `screen_idx` giờ được gán `group_idx` trực tiếp từ kết quả gom nhóm 1 lần trên trang dài → sạch và nhất quán hơn nữa!

### 2.4. Điều kiện thay thế code cũ (A/B Gate bắt buộc)
- Chạy `stitch_and_group(screens)` đối chiếu song song với cách gom nhóm cũ trên **tất cả các fixture hiện có**:
  - `promo_form_probe.json`, `promo_form_probe_2.json`, `promo_form_probe_3.json`, `promo_form_probe_4.json`
  - `grab_combo_probe.json` / `sticky_title_probe.json`
  - `sold_out_badge_rows.json`
  - Fixture lỗi `6e5b39b7` (`Chọn Ly Mua` / `Chọn Ly viua`)
  - Các màn thật trong `tests/fixtures/flash_form_screens/`
- **Chỉ chuyển sang dùng `form_stitcher` làm đường chính khi kết quả bằng hoặc tốt hơn trên 100% fixture**, sau đó mới xóa dần các quy tắc vá thừa trong `form_probe.py` (`_misread_twin`, `_stem_twin`, `over_overlap`, `dropped_subset_*`).

---

## 3. Giai đoạn 2 — Mở rộng hỗ trợ `text_input` (Note) và `stepper` (`− số +`) trên thẻ Form

Khi Giai đoạn 1 đã ổn định và pass trên Grab máy thật, mở rộng **Stitched Page** để nhận diện thêm 2 loại khối tương tác chuẩn (100% app-agnostic, không dựa vào tên `"Note"` hay `"Số lượng"`):

### 3.1. Nhận diện trên trang dài (`form_stitcher.py`)
1. **Khối `text_input`:**
   - Nguồn: mọi phần tử có `data_kind == "input"` (đã được `input_fields.py` + `form_fields.py` nhận diện từ ảnh, kể cả ô không viền / ô nền xám / ô gạch chân).
   - Nhãn: lấy dòng chữ tiêu đề/nhãn gần nhất phía trên trong khoảng `<= 1.5 * row_height` (hoặc `placeholder` bên trong ô nếu không có nhãn trên).
   - Loại trừ: ô bị `disabled` / `unavailable` (ví dụ ô `Block / floor / unit no.` khi switch `Not applicable` đang bật) vẫn ghi `disabled=True` để hiển thị rõ trên thẻ hoặc bỏ qua nếu không sửa được.
   - Dữ liệu xuất ra:
     ```json
     {
       "id": "g_input_1",
       "kind": "text_input",
       "title": "Ghi chú cho quán",
       "placeholder": "Không bắt buộc",
       "value": "",
       "required": false,
       "screen_refs": [[12, 820.0]]
     }
     ```
2. **Khối `stepper` (`−  số  +`):**
   - Nguồn: bộ 3 cùng hàng do `artemis/vision/stepper.py` (L-157) đã chuẩn hóa: nút `data-kind="block"` nhãn `"−"` + text số nguyên `val` ở giữa + nút `data-kind="block"` nhãn `"+"` (cách nhau `<= 4×` bề rộng nút).
   - Nhãn: dòng text bên trái cùng hàng (nếu là stepper của 1 mục cụ thể) hoặc tiêu đề gần nhất phía trên / `"Số lượng"` mặc định nếu stepper đứng độc lập ở chân trang (kiểu Grab food).
   - **Phân biệt 2 vị trí stepper thường gặp:**
     - *Stepper ghim ở thanh đáy (cùng hàng nút "Thêm vào giỏ"):* nằm trong vùng thanh đáy cố định (`y >= 0.85H`) — bước 1 (`pinned_keys`) cần **giữ riêng metadata của thanh đáy nếu nó chứa stepper** để không vứt mất bộ chọn số lượng chính của món!
     - *Stepper nằm trong thân trang cuộn:* đi qua bước ghép trang bình thường.
   - Dữ liệu xuất ra:
     ```json
     {
       "id": "g_qty_1",
       "kind": "stepper",
       "title": "Số lượng",
       "value": 1,
       "min": 1,
       "max": 20,
       "screen_refs": [[13, 1150.0]],
       "pinned_bottom": true
     }
     ```

### 3.2. Mở rộng Schema `ask_user_choice` & UI `user-choice-card`
- **Tương thích ngược 100%:** trường `groups[]` hiện tại thêm `kind?: "choice" | "text_input" | "stepper"` (mặc định `"choice"` khi không truyền).
- **UI Angular (`apps/showcase_ui/src/app/components/user-choice-card/user-choice-card.component.ts`):**
  - `kind === "choice"`: giữ nguyên giao diện radio/checkbox theo nhóm như hiện tại.
  - `kind === "text_input"`: render `<input type="text">` (hoặc `<textarea rows="2">`) với `placeholder`, giá trị mặc định rỗng (người dùng bỏ trống nếu không muốn ghi chú).
  - `kind === "stepper"`: render cụm nút **`−  [value]  +`** gọn gàng.
- **Format câu trả lời trả về (`answer.group_selections`):**
  - Với `choice`: giữ nguyên `{"id", "title", "option_ids", "labels"}`.
  - Với `text_input`: `{"id", "title", "kind": "text_input", "text": "Ít ngọt giúp mình"}` (bỏ qua nếu rỗng).
  - Với `stepper`: `{"id", "title", "kind": "stepper", "value": 2, "initial_value": 1}` (chỉ cần thao tác nếu `value != initial_value`).

### 3.3. Tự áp dụng trong `form_applier.py`
Khi `FormApplierMixin` duyệt ngược từ đáy lên:
- Gặp **`stepper`** có `value != initial_value`:
  - Tính `delta = value - initial_value`. Nếu `delta > 0` → bấm nút `"+"` đúng `delta` lần; nếu `delta < 0` → bấm nút `"−"` đúng `|delta|` lần (mỗi cú bấm `skip_observe=True`, cách nhau ~150 ms; cuối chuỗi kiểm lại số ở giữa bằng `stepper.read_value()` để xác nhận đúng số).
- Gặp **`text_input`** có `text` khác rỗng:
  - Cuộn tới màn chứa ô `data-kind="input"`, gọi `executor.execute("input_text", {"target": idx, "text": text}, ..., state)` → bấm `BACK` đóng bàn phím nếu bàn phím mở lên che form → tiếp tục áp dụng các nhóm còn lại phía trên.
  - Nếu gõ không vào hoặc xuất hiện lỗi (ví dụ ô vẫn đang bị khóa) → ghi vào `remaining` bàn giao AI.
- Gặp **`choice`**: giữ nguyên cơ chế tick + `tick_pixels` + 1D row-profile hiện tại.

---

## 4. Giới hạn & Trường hợp biên cần lưu ý

| Trường hợp | Cách xử lý |
|---|---|
| **Mất neo cuộn giữa 2 màn** | Giữ nguyên cơ chế lùi nửa nhịp đọc bù của `form_probe`; nếu vẫn không có neo, ước lượng `shift = span * height` và không gộp nhầm hàng nếu không trùng nhãn. |
| **Fixture cũ không có `font_size` / `bold`** | Tự suy `font_size` từ chiều cao hộp chữ (`b[3] - b[1]`) và cho phép các tín hiệu khác (lề trái, chip luật, khoảng trống trên) đủ đạt ngưỡng `score >= 2.0`. |
| **Tiêu đề cùng cỡ chữ với option** | Chấm điểm đa tín hiệu: vẫn đạt ngưỡng nhờ `bold` (+1.5) + lề trái (+1.0) hoặc khoảng trống trên (+1.0) / chip luật (+1.5). |
| **Stepper nằm trên thanh ghim đáy** | Nhận diện riêng trên màn cuối trước khi lọc thanh đáy (`pinned_bottom=True`), không bị `drop_pinned` nuốt mất; khi áp dụng không cần cuộn mà bấm trực tiếp. |
| **Nhóm thu gọn (phải bấm mới mở) / danh sách cuộn ngang / vùng cuộn lồng nhau** | Nằm ngoài phạm vi tự động của bộ ghép trang 1D dọc → vẫn để AI xử lý như hiện tại (Soft Handover). |
| **Commitment Gate khi tự điền `text_input` / `stepper`** | `input_text` vốn đã thuộc nhóm vô hại khi `pure_no_commitment=True` (`tap_safety_judge.py:184`). Với nút `"+"`/`"−"` của `stepper`, chỉ miễn Prompt-2 khi `pure_no_commitment=True` và nằm trong `_form_applier_trusted_tap`; nếu có `MUST NOT` tùy chỉnh vẫn qua Commitment Gate đầy đủ. |

---

## 5. Lộ trình triển khai & Tiêu chí kiểm chứng

### Đợt A — Giai đoạn 1 (Ghép trang dài & gom nhóm bằng tín hiệu SVG)
1. **Bước A1:** Truyền `font_size` và `bold` từ SVG vào `elements` trong `artemis/vision/svg_observation.py` + unit test.
2. **Bước A2:** Viết `artemis/agents/flash/form_stitcher.py` (4 bước thuần: bỏ chrome ghim → ghép trục `Y_page` → khử trùng vị trí & bầu chọn nhãn → chấm điểm tiêu đề & gom nhóm 1 lần + xuất `probe_map`).
3. **Bước A3:** Viết script/test so sánh A/B trên **toàn bộ fixture đã lưu** (`promo_form_probe{,_2,_3,_4}`, `grab_combo_probe`, `sticky_title_probe`, `sold_out_badge_rows`, `6e5b39b7`, `flash_form_screens`). Xác nhận kết quả **bằng hoặc tốt hơn 100%**.
4. **Bước A4:** Nối `form_stitcher` vào `form_probe.py`, gỡ dần các quy tắc ghép vá thừa sau khi A/B đạt; chạy hồi quy `mcp/ agents/ llm/ utils/` + kiểm chứng `promo_form` trên máy ảo + **Grab trên máy thật**.

### Đợt B — Giai đoạn 2 (Mở rộng `text_input` và `stepper` trên thẻ & applier)
5. **Bước B1:** Bổ sung trích `text_input` và `stepper` (kể cả stepper ghim đáy) vào `form_stitcher.py` + chuẩn hóa schema `groups[].kind` trong `user_choice.py` & `choice_handler.py`.
6. **Bước B2:** Cập nhật Angular `user-choice-card` hỗ trợ render & trả lời `text_input` và `stepper`, build `showcase_ui`.
7. **Bước B3:** Mở rộng `form_applier.py` tự điền `text_input` và bấm `stepper` (`+`/`−` + xác nhận số qua `stepper.read_value()`).
8. **Bước B4:** Viết unit test + thêm trường hợp có **Note + Stepper** vào trang thử máy ảo (`promo_form.html` hoặc trang mới) để kiểm chứng end-to-end + chạy trên Grab máy thật.

---

## 6. Điểm cần chốt trước khi bắt đầu code

1. **Thứ tự thực hiện:** Chốt làm xong hoàn chỉnh **Đợt A** (đo A/B trên toàn bộ fixture + kiểm chứng Grab máy thật) rồi mới sang **Đợt B** (`text_input` + `stepper`), để không trộn 2 thay đổi lớn cùng lúc?
2. **Với `text_input` (ô ghi chú) trên thẻ:** Mặc định người dùng **được bỏ trống** (chỉ khi nào người dùng gõ chữ vào ô ghi chú trên thẻ thì `form_applier` mới cuộn tới bấm & gõ; nếu để trống thì bỏ qua hoàn toàn để tiết kiệm thời gian), trừ khi ô đó có dấu `*` bắt buộc — bạn đồng ý quy ước này chứ?


---

## 7. Phản biện (Claude, 2026-12-16)

**Kết luận chung:** hướng đi đúng. Ghép trang theo vị trí rồi gom nhóm một lần là cách bỏ được các quy tắc vá, và đúng tinh thần app-agnostic. Nhưng kế hoạch dựa vào vài giả định sai về dữ liệu SVG, và cách kiểm A/B ở §2.4 chưa đo được điều nó muốn đo. Cần sửa các điểm dưới đây trước khi code.

### 7.1. Tín hiệu SVG: không mạnh như kế hoạch giả định (§1.2, §2.1)
- **`font-size` không phải tín hiệu riêng.** Bộ chuyển tính `font-size = 0.78 × chiều cao dòng OCR` (`benchmarks/img_to_svg/img_to_svg.py:2356`). Nó chính là chiều cao hộp chữ, nên dùng thẳng `bounds[3] - bounds[1]` là đủ, không cần thêm trường `font_size`.
- **`class="w0".."w7"` không có nghĩa "đậm/thường".** Đó là tên lớp nén tự sinh cho các bộ thuộc tính lặp lại (`svg_compact.py:125`), và mỗi SVG mỗi khác. Không được dùng `class` làm tín hiệu.
- **`bold` có thật nhưng chưa biết độ tin cậy.** Nó do `_mark_bold` ước lượng theo độ dày nét chữ so với cả màn (`img_to_svg.py:434`, hệ số 1.3). Nên lấy `bold` thẳng từ phần tử của bộ chuyển (`e.bold`) chứ không đọc lại CSS trong SVG. Trước khi cho nó trọng số +1.5, phải đo trên ảnh thật xem nó đúng bao nhiêu với tiêu đề nhóm.
- **Hệ quả:** các tín hiệu thật sự độc lập là chiều cao chữ, lề trái, chip luật cùng hàng, khoảng trống phía trên và (có thể) `bold`. Bảng điểm §2.2 Bước 4 cần hiệu chỉnh lại theo đúng các tín hiệu này.

### 7.2. Fixture hiện có không kiểm được tín hiệu hình ảnh (§2.4)
- Các fixture `promo_form_probe*`, `grab_combo_probe` được dựng lại từ `probe.json`. Chúng chỉ có `text`, `bounds` và `data_kind` suy từ `class`: không có `bold`, không có hộp chip luật đúng như SVG thật. Chạy A/B trên đó thì tín hiệu `bold` luôn vắng, và kết quả không phản ánh lúc chạy thật.
- **Đề xuất:** dựng lại fixture từ **ảnh chụp đã lưu** (`probe.json` có `screenshot_path` cho từng màn) qua `build_svg_observation`, để có đúng phần tử như lúc chạy.
- **"Bằng hoặc tốt hơn" cần đáp án chuẩn.** Mỗi fixture cần một file kết quả đúng (danh sách nhóm, mỗi nhóm có tên và các lựa chọn theo thứ tự). Không có đáp án thì không so được hai cách. Mình đề xuất viết đáp án cho ít nhất 8 bộ, gồm `promo_form_probe{,_2..5}`, `grab_combo_probe` và 2 bộ trong `tests/fixtures/flash_form_screens/`.

### 7.3. Ghép trục `Y_page`: sai số cộng dồn (§2.2 Bước 2–3)
- `offset[k]` là tổng các quãng cuộn đo từng cặp màn. Mỗi cặp lệch vài px, qua 15–30 màn có thể lệch vài chục px, vượt `tol_y = 18 px`. Khi đó khử trùng theo vị trí tuyệt đối sẽ để lọt hàng trùng, hoặc gộp nhầm hai hàng khác nhau.
- **Đề xuất:** khử trùng **theo từng cặp màn liền nhau** (hàng ở màn k khớp với hàng ở màn k-1 tại `y + shift_k`), rồi nối chuỗi các cặp lại (union-find). Tọa độ trang chỉ dùng để sắp thứ tự, không dùng để quyết định hai hàng có trùng không.
- **Khi mất neo, đừng ước lượng `span × height`.** Cú kéo còn bị giới hạn bởi `TRAVEL = 0.6` vùng cuộn và chỗ bắt đầu vuốt, nên ước lượng này sai. Hãy coi chỗ đó là **ranh giới không ghép được**: không khử trùng qua ranh giới, và ghi cảnh báo. Nên dùng lại `page_offset` mà `form_probe` đã tính (có cả màn đọc bù sau khi mất neo) thay vì đo lại.
- Chỉ tin quãng cuộn khi có ít nhất 2 điểm neo đồng thuận. Một điểm neo có thể ghép nhầm hai món trùng tên của hai nhóm sinh đôi; đã gặp trong test `test_probe_merges_shared_option_tail_into_last_group…`.

### 7.4. Bầu chọn chữ: bỏ tiêu chí theo ngôn ngữ (§2.2 Bước 3)
- Tiêu chí "nhiều dấu tiếng Việt chuẩn hơn" chỉ đúng với tiếng Việt, trái với §2.7 của `AGENTS.md`.
- **Đề xuất:** ưu tiên bản đọc mà hộp chữ **nằm trọn trong vùng nội dung và xa thanh ghim nhất**, sau đó đến bản đọc xuất hiện trên nhiều màn hơn. Nếu vẫn hoà thì lấy bản dài hơn, vì bản bị cắt thường ngắn.
- Chỉ áp dụng cho chữ hiển thị trên thẻ. Phần định vị khi tự tick vẫn so khớp mờ như hiện tại.

### 7.5. Gom nhóm: các trường hợp còn thiếu (§2.2 Bước 4)
- **Form không có tiêu đề nhóm** (chỉ một nhóm): phải ra một nhóm, lấy tên từ tiêu đề trang hoặc để trống. Không được bỏ các hàng.
- **Dòng phụ trong nhóm** ("Đã chọn: (chưa có)", mô tả món, giá gốc gạch ngang): điều kiện "có ít nhất 1 hàng lựa chọn bên dưới trước tiêu đề kế tiếp" chặn được phần lớn. Cần test với `promo_form` vì trang này có đúng dòng "Đã chọn".
- **Tên món ở đầu trang** (chữ to, đậm, sát lề trái) sẽ đạt điểm tiêu đề cao. Nó chỉ bị loại vì không có hàng lựa chọn ngay bên dưới, mà còn ảnh và mô tả chen giữa. Cần quy định rõ: khoảng cách từ tiêu đề tới hàng lựa chọn đầu tiên không được vượt quá khoảng 2 lần khoảng cách giữa các hàng.
- **Trọng số điểm** (+2.0, +1.5, …) đang là con số đoán. Phải hiệu chỉnh trên bộ đáp án ở 7.2, và ghi lại độ chính xác đo được.

### 7.6. Thay code cũ: cần đường lui (§2.4, §5 A4)
- Thêm cấu hình `form_grouping: "stitch" | "legacy"`. Giữ đường cũ cho tới khi đường mới **PASS ít nhất 3 lượt `promo_form` trên máy ảo và 2 lượt Grab trên máy thật**.
- Xoá các quy tắc vá ở **commit riêng** sau đó, theo `AGENTS.md` §5: không trộn refactor với thay đổi hành vi.

### 7.7. Thanh ghim nhận theo chữ sẽ hỏng khi giá đổi (ảnh hưởng §3)
- Nút đáy "Thêm vào giỏ - 42.000đ" đổi chữ mỗi khi tick một món có giá ("49.000đ"…), và đổi theo số lượng của stepper. Khoá thanh ghim theo chữ (`pinned_keys`) tính từ lúc thăm dò không còn khớp khi tự tick.
- **Đề xuất:** ngoài khoá chữ, lưu **dải hình học của thanh ghim** (vùng y cố định ở đỉnh và đáy màn, đo khi thăm dò). Phần tử nằm trong dải đó coi là chrome, bất kể chữ.

### 7.8. Giai đoạn 2 (`stepper`, `text_input`): các rủi ro cần ghi rõ
- **`stepper` ở thanh đáy nằm sát nút cam kết** ("Thêm vào giỏ"). Vì vậy:
  - Không miễn Commitment Gate cho nút "+"/"−" ở dải đáy, kể cả khi `pure_no_commitment=True`.
  - Bấm từng cú một, sau mỗi cú đọc lại số bằng `stepper.read_value` (`artemis/vision/stepper.py:88`). Số không đổi như kỳ vọng thì dừng và bàn giao cho model.
  - Làm stepper **sau cùng**, sau khi đã tick xong các lựa chọn.
- **Không bịa `min`/`max`** (ví dụ `"max": 20` ở §3.1): màn hình không cho biết các giá trị này. Chỉ lưu `value` đọc được.
- **`text_input`:**
  - Bàn phím mở ra làm đổi bố cục; sau khi gõ phải đóng bàn phím rồi định vị lại.
  - Một số app bấm vào ô ghi chú thì **mở một màn hoặc bảng soạn riêng**. Applier phải nhận ra màn đã đổi (định vị lại không khớp bản đồ) và bàn giao cho model, không gõ mù.
- **Thẻ có thêm stepper và ô ghi chú** có thể làm người dùng rối. Chỉ hiện stepper khi yêu cầu có nói tới số lượng, hoặc mặc định để giữ nguyên giá trị hiện tại.

### 7.9. Trả lời §6
1. **Đồng ý** làm xong Đợt A (gồm đáp án chuẩn, A/B, máy ảo và Grab máy thật) rồi mới sang Đợt B.
2. **Đồng ý** để trống ô ghi chú thì bỏ qua. Ô có dấu `*` (ký hiệu chung, không phụ thuộc ngôn ngữ) thì thẻ phải bắt nhập.

### 7.10. Thứ tự đề xuất cho Đợt A
1. Dựng lại fixture từ ảnh đã lưu và viết đáp án chuẩn (7.2).
2. Đo `bold` và chiều cao chữ trên tiêu đề nhóm thật, rồi chốt bảng điểm (7.1, 7.5).
3. Viết `form_stitcher.py`, khử trùng theo cặp màn (7.3, 7.4).
4. Chạy A/B với đường cũ trên bộ đáp án, cùng cờ cấu hình (7.6).
5. Chạy máy ảo và Grab máy thật, rồi mới gỡ quy tắc cũ ở commit riêng.
