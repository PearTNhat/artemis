# KẾ HOẠCH CHUYỂN ĐỔI LUỒNG HIỂN THỊ DANH SÁCH CHO NGƯỜI DÙNG CHỌN (`ask_user_choice`) SANG 100% ẢNH → SVG (BỎ HOÀN TOÀN XML TREE)

> **Mục đích tài liệu:** Trình bày kiến trúc, lộ trình triển khai, số liệu thực nghiệm ban đầu và các điểm rủi ro để **Claude đọc, rà soát và phản biện** trước khi tích hợp vào codebase chính của ARTEMIS.
>
> **Ngày lập:** 2026-12-10  
> **Bằng chứng thực nghiệm đi kèm:**
> - Báo cáo trực quan HTML (9 màn hình, chạy lạnh): `benchmarks/img_to_svg/report/svg_enhance_test/report.html`
> - Số liệu JSON: `benchmarks/img_to_svg/report/svg_enhance_test/results.json`
> - Script prototype tái lập: `benchmarks/img_to_svg/report/svg_enhance_test/run_bench.py`
> - Benchmark OCR trước đó: `DANH_SACH_OCR_CAN_TEST.md`

---

## 1. Bối cảnh & Mục tiêu

Hiện tại pipeline quan sát của ARTEMIS đang chuyển dần từ **XML Accessibility Tree** sang **chỉ dùng ảnh chụp màn hình (`screen.jpg`) → vẽ SVG Wireframe (`img_to_svg` + `wireframe.py`) → đưa SVG cho LLM**.

**Mục tiêu cuối cùng:**
1. **Bỏ hoàn toàn bước dump / parse XML tree Android** (`uiautomator` / Accessibility hierarchy).
2. Toàn bộ tính năng **phát hiện, gom nhóm, cuộn thu thập, và hiển thị danh sách cho người dùng chọn** (`ask_user_choice` với `kind="form_options"` và `kind="pick_item"`) chạy **100% từ ảnh + SVG**.
3. Bảo toàn các lớp an toàn hiện có của FlashRunner (`choice_handler.py`, `form_probe.py`, `tap_guards.py`, `dimmed_options.py`) mà không phá vỡ hợp đồng dữ liệu phía UI/IPC của `user_choice.py`.
4. Ưu tiên **độ chuẩn xác của nội dung hiển thị cho người dùng** (tên món, giá, tùy chọn, dấu sao `5 ★ / ≥4 ★`, trạng thái đang chọn / hết hàng), sau đó mới tối ưu tốc độ.

---

## 2. Kiểm toán mọi điểm phụ thuộc XML hiện tại trong codebase

Qua rà soát trực tiếp các module thuộc luồng `ask_user_choice` trong `artemis/agents/flash/`, phần IPC/UI/validation đã **độc lập với XML**; các điểm phụ thuộc XML tập trung đúng 5 nơi:

| Module | Vị trí phụ thuộc XML | Đang dùng gì từ XML | Thay thế khi bỏ XML |
|---|---|---|---|
| `artemis/agents/flash/user_choice.py` | `find_comparable_items` (L1115–1307), `find_selectable_group` (L1616–1669), `extract_form_groups` (L1672–1865) | `class` (`RadioButton`/`CheckBox`/cùng class), `checkable`, `checked`, `selected`, `bounds`, phân biệt node XML vs `is_ocr` | Đọc trực tiếp từ SVG/`El`: `data-kind="radio"\|"checkbox"`, `data-state="checked"\|"selected"\|"low-contrast"`, `dividers_y`, cụm `image`/nút `+` lặp hình học |
| `artemis/agents/flash/choice_handler.py` | `_add_comparable_items_hint` (L830–905), re-ask check (L451) | `state.indexed_elements` | Cung cấp `state.indexed_elements` dựng từ SVG (qua adapter chuẩn hóa) + gọi bộ tách SVG |
| `artemis/agents/flash/form_probe.py` | `_collect_form_groups_across_scrolls` (L66, L71–78, L293–410, L614, L659) | `state.screen_scrollable` (`scrollable="true"`), `extract_form_groups`, `_sig(indexed_elements)` để phát hiện chạm đáy | Thay `screen_scrollable` bằng kiểm tra trực quan + **1-swipe visual diff (pHash/SVG)**; `_sig` dùng chữ ký nhãn+tọa độ từ SVG |
| `artemis/agents/flash/dimmed_options.py` | `flag_dimmed_options` (L145–267) | Chỉ mượn `bounds` từ `indexed_elements` (thuật toán cốt lõi `label_ink` vốn đã chạy trên pixel ảnh!) | Dùng `data-state="low-contrast"` có sẵn từ `img_to_svg` + giữ `label_ink` trên `bounds` của SVG để đối chiếu chéo |
| `artemis/agents/flash/tap_guards.py` | L80, L100, L211–218, L275, L399, L561, L730–732, L831, L877 | `state.screen_scrollable`, `state.indexed_elements` (để kiểm tra tap trùng card khi chưa hỏi user, chặn lặp tap) | Đọc từ `state.indexed_elements` do adapter SVG sinh ra + cờ `visual_scrollable` |

> **Nhận xét kiến trúc quan trọng:** Toàn bộ lớp hiển thị cho user (`build_pending_choice_payload`, `build_option_groups`, `validate_ask_user_choice_args`, `merge_form_options_across_screens`, `wait_for_user_choice`, CLI/Web UI) **không hề phụ thuộc XML**. Nếu giữ nguyên schema output của `extract_form_groups` và `find_comparable_items` + cung cấp adapter `svg → indexed_elements`, ta thay được hoàn toàn lõi XML mà không cần viết lại tầng UI/IPC.

---

## 3. So sánh 2 phương án kiến trúc (để phản biện)

### Phương án A — **Adapter SVG → `indexed_elements` + Extractor hình học chuyên biệt (Đề xuất)**
```
screen.jpg
  ├─► Enhanced img_to_svg (OCR + tách icon/≥/★ + lọc brand + Shape Rules + svg_enrich)
  │     ├─► screen_wire.svg (gửi LLM đọc bố cục & chọn data-i)
  │     ├─► tap_boxes.json (tọa độ tâm bấm chuẩn cho từng data-i)
  │     └─► svg_to_indexed_elements() ──► state.indexed_elements (schema tương thích 100%)
  │
  └─► svg_choice_extractor (chạy trực tiếp trên SVG/El, ~1–7 ms CPU):
        ├─► extract_form_groups_svg()  ──► form_options (radio/checkbox/chip + rule + giá + hết hàng)
        └─► extract_product_lists_svg() ──► pick_item (carousel / vertical list / 2-col grid + crop ảnh)
              │
              ▼
        choice_handler (bắn per-turn hint) ──► LLM gọi ask_user_choice ──► form_probe (nếu form dài) ──► UI cho User chọn
```
- **Ưu điểm:** Giữ được per-turn hint (model nhỏ như Qwen 35B/Flash không bị quên hỏi user), giữ được `form_probe` cuộn 0-LLM-cost, giữ được `tap_guards`, có thêm **thumbnail crop thật từ ảnh** cho thẻ sản phẩm.
- **Nhược điểm:** Vẫn phải duy trì heuristic hình học cho các bố cục danh sách (carousel, list dọc, lưới 2 cột, chip grid).

### Phương án B — **Thuần LLM từ SVG (bỏ hẳn extractor & `form_probe`)**
- Gửi `screen_wire.svg` thẳng cho LLM, tin tưởng LLM tự nhận biết danh sách/form rồi tự gọi `ask_user_choice`.
- **Ưu điểm:** Ít code heuristic, không phụ thuộc layout.
- **Nhược điểm:** Như chính comment trong `choice_handler.py:L835` đã xác nhận thực tế, model nhỏ rất hay tự chọn bừa thay vì gọi `ask_user_choice` nếu không có per-turn hint; đồng thời mất hẳn `form_probe` (mỗi lần cuộn thu thập option bên dưới đều tốn 1 lượt LLM) và mất cơ chế chặn bấm nhầm trong `tap_guards`.

---

## 4. Kết quả thực nghiệm ban đầu (Prototype không dùng XML)

Đã triển khai thử nghiệm trong `benchmarks/img_to_svg/report/svg_enhance_test/run_bench.py` và chạy **lạnh công bằng** (xóa sạch `local_ocr._cache`, `_LINE_CACHE`, `siglip.cache` trước cả Baseline và Enhanced) trên **CPU (i5-12450HX, ONNX CPUExecutionProvider)**.

### 4.1. Nhận diện icon nhỏ (96 crop có nhãn GT trong `benchmarks/click_verify/icon_visual_gt.json`)

| Cấu hình | Đúng / 96 | Sai | Tốc độ (CPU) | Ghi chú |
|---|---:|---:|---:|---|
| Baseline (`Dekho S → SigLIP 9.4k`) | 90/96 (93.8%) | 6 | 23.2 ms/icon | Dễ nhầm `latin cross`, `checked box`, `brand *` |
| **Enhanced (`Shape Rules → Dekho S → SigLIP lọc 388 brand * + upscale`)** | **91/96 (94.8%)** | **5** | **20.6 ms/icon** | Chuẩn nhất + nhanh hơn, xóa sạch `brand` rác (`3 → 0`) |
| Hybrid (`+ Material Outlined Image-to-Image k-NN`) | 86/96 (89.6%) | 10 | 21.8 ms/icon | **Loại** — font đơn sắc lệch domain với icon màu thật |

### 4.2. Hiệu quả trên 9 màn hình thực tế (0% XML)

| Màn hình | Kỳ vọng | Kết quả không XML | Baseline (lạnh) | Enhanced (lạnh) | Phí thêm (tách / enrich / list) | Cải thiện nổi bật |
|---|---|---|---:|---:|---:|---|
| `03_case_02` *(47. hard_28)* | `form_options` | ✅ Đúng (4 nhóm) | 2.29s | 2.05s | 35.1 / 3.7 / **1.3 ms** | Đủ 4 nhóm (Size, Đá, Đường, Topping), ghép multi-line header, `+8.000`/`+9.000`, `Pick 1`/`Optional, max 6` |
| `08_case_07` *(31. hard_12)* | `pick_item` | ✅ Đúng (2 quán + 3 món) | 3.91s | 3.95s | 38.8 / 42.2 / **7.0 ms** | Sửa sạch 5 lỗi OCR dính icon (`Quở→phở`, `TH Sort By→Sort By`, `9.Under→Under`, `45 Star Eats→5 Star Eats`, `032.000đ→32.000đ`); 3 nút `+` từ `latin cross/add` → `plus`; tách đủ 2 quán + carousel 3 món Phở kèm ảnh crop |
| `15_case_14` *(Shopee Filter)* | `form_options` | ✅ Đúng (6 nhóm) | 2.57s | 2.77s | 45.7 / 18.0 / **1.0 ms** | Sửa 5/5 chip sao: `5x, 44, 33, 21, 21x` → **`5 ★, ≥4 ★, ≥3 ★, ≥2 ★, ≥1 ★`** |
| `42_n04_grab_results` | `pick_item` | ✅ Đúng (3 quán) | 4.48s | 5.02s | 52.2 / 31.6 / **4.8 ms** | Sửa `NVọc theo→Lọc theo`, `D. Dưới 18.000đ→Dưới 18.000đ`, `50000→5.000d`, `Moễn phí→Miễn phí` |
| `50_n12_shopee_search_grid` | `pick_item` | ✅ Đúng (lưới 2 cột) | 5.62s | 6.30s | 43.5 / 37.1 / **4.7 ms** | Bỏ 2 `brand` rác, tách lưới 2 cột + giá |
| `43_n05_grab_sort_sheet` | `form_options` | ✅ Đúng (4 radio) | 3.52s | 4.02s | 41.0 / 22.3 / **1.3 ms** | Sửa `2.Dưới 18.0000` → `Dưới 18.000d`, `NGọc theo` |
| `44_n06_grab_filter_panel` | `form_options` | ✅ Đúng (radio + 7 cb) | 2.15s | 2.24s | 21.9 / 5.3 / **0.7 ms** | Đủ 2 nhóm radio + checkbox |
| `47_n09_shopee_variant_sheet` | `form_options` | ✅ Đúng (7 chip Size) | 3.38s | 3.34s | 31.8 / 26.6 / **1.7 ms** | Bắt đủ trạng thái `đang chọn` (37) và `hết hàng` (40, 41, 42) |
| `51_n13_settings_main` *(âm tính)* | `none` | ✅ Đúng (0 báo nhầm) | 2.52s | 2.82s | 31.3 / 16.4 / **0.7 ms** | Bỏ `brand flipboard`, không báo nhầm |

### 4.3. Thực nghiệm tối ưu tốc độ bằng hạ độ phân giải (Kết quả âm tính — KHÔNG áp dụng)
Đã đo chạy lạnh `det_width=720` và `shape_width=540` trên `case_02`, `case_07`, `case_14`:
- `det_width=720` làm rớt `55 → 42` dòng text trên `case_07` và `4 → 2` block trên `case_02`, trong khi chỉ giảm `~0.1s` (do RapidOCR det đã tự resize nội bộ).
- `shape_width=540` làm rớt `10 → 7` block trên `case_07` chỉ để giảm `~0.2s`.
- **Kết luận:** Không hạ độ phân giải; muốn tăng tốc thật sự thì chuyển runtime ONNX từ `CPUExecutionProvider` sang `CUDAExecutionProvider` trên RTX 3050 có sẵn.

---

## 5. Lộ trình triển khai chi tiết (5 Giai đoạn)

### Giai đoạn 1 — Đưa các cải tiến chuẩn hóa SVG vào pipeline lõi (`img_to_svg` & `icon_names`)
- **File sửa:** `benchmarks/img_to_svg/img_to_svg.py` (sau đó đưa vào package runtime `artemis/vision/`), `icon_names.py`, `wireframe.py`, `svg_enrich.py`.
- **Việc làm:**
  1. Bổ sung `_split_colored_edge_and_math()` (tách icon màu ở mép trên cả chip ngắn `< 3h`, nhận diện toán tử `≥` / `≤` trước OCR rồi ghép lại + gắn `★`).
  2. Bổ sung `split_leading_icon()` (tách icon cùng màu dính đầu dòng trước OCR rec, không tách nhầm từ 2 ký tự như `"Đá Riêng"`).
  3. Cập nhật `icon_names.py`: chạy `_crop_shape_rule()` (`plus`, `close`, `chevron down/up`, `more vert/horiz`, `menu`) **trước** Dekho/SigLIP; loại 388 nhãn `brand *` khỏi SigLIP; lọc nhiễu mảnh `< 8px` hoặc tỷ lệ cạnh `> 4.2`; upscale `2×–3×` với crop `< 36px`.
  4. Tích hợp `svg_enrich` (`group` + `shape`) sao cho nút chứa icon (như 3 nút `+` trên `case_07`) được gom thành `<g data-i="..." data-kind="button" data-shape="plus">`.
- **Tiêu chí nghiệm thu (Gate 1):**
  - Không làm rớt bất kỳ test nào trong `benchmarks/img_to_svg/test_golden.py` và `test_svg_compact.py`.
  - Chạy lại benchmark Qwen 35B trên **110 ca** (`test_wire_llm.py --modes wire_trim`) để xác nhận điểm không giảm so với mốc `107/110` (bản 12, `report/icon_ab/attach12/`) và kiểm tra riêng `15. case_14` chuyển từ sai → đúng.

### Giai đoạn 2 — Xây dựng Adapter `svg → indexed_elements` & Bộ trích xuất Choice không XML
- **File tạo mới:** `artemis/agents/flash/svg_choice_extractor.py` (hoặc `artemis/vision/svg_choice.py`).
- **Việc làm:**
  1. `build_indexed_elements_from_svg(svg_els, tap_boxes, W, H)`: chuyển trực tiếp từ danh sách `El` (tránh parse ngược XML/SVG bằng `ElementTree` trong runtime) sang chuẩn dict của `state.indexed_elements`:
     - `index`: `e.i`
     - `bounds`: `tap_boxes[e.i]` nếu có, fallback `e.box`
     - `text`: `e.label`
     - `class`: map `radio → "RadioButton"`, `checkbox → "CheckBox"`, `switch → "Switch"`, `image → "ImageView"`, `button/block → "Button"`, `text → "TextView"`
     - `checked`: `"true"` nếu `e.state == "checked"`
     - `selected`: `"true"` nếu `e.state == "selected"`
     - `unavailable`: `True` nếu `e.state == "low-contrast"`
     - `data_kind`, `data_icon`, `is_svg=True`
  2. `extract_form_groups_svg(W, H, els, dividers)`:
     - Hỗ trợ: radio dọc (trái hoặc phải như `n05`), checkbox dọc (`case_02`, `n06`), lưới chip chọn (`n09`, `case_14`).
     - Gộp tiêu đề rớt nhiều dòng (`Ngon Hơn Khi Thêm` + `Topping`), tách rule bên phải (`Completed`, `Pick 1`, `Optional, max 6`), ghép giá cộng thêm (`+8.000`, `+9.000`), gắn cờ `unavailable` từ `low-contrast`.
     - Xuất **đúng schema** `{"title", "rule", "multi_select", "max_select", "options": [{"label", "detail", "unavailable"}], "data_i"}` của `user_choice.py`.
  3. `extract_comparable_items_svg(img_bgr, W, H, els, dividers)`:
     - Hỗ trợ 3 bố cục: **carousel ngang** (theo hàng ảnh hoặc cụm `≥ 3` nút hành động `+` lặp ngang), **danh sách dọc** (cột ảnh vuông lặp dọc + chữ đậm bên phải), **lưới 2 cột** (như Shopee).
     - Quy tắc ưu tiên: nếu màn hình là trang kết quả sản phẩm (có `product_lists` và không có `radio`/`checkbox` tường minh), không cho thanh chip lọc phía trên chiếm quyền thành `form_options`.
     - Xuất kèm danh sách `thumbs` (crop JPEG nhỏ từ `screen.jpg` theo `image.box`) để tùy chọn hiển thị ảnh sản phẩm lên UI chọn của người dùng.
- **Tiêu chí nghiệm thu (Gate 2):**
  - Bộ unit test trên tối thiểu **20 màn hình đa dạng** (Grab, Shopee, Settings, Clock, Agoda, Emulator) trong `benchmarks/img_to_svg/report/output/`: `0` false positive trên màn cài đặt / popup / đăng nhập / máy tính; `≥ 95%` recall nhóm option & thẻ sản phẩm.

### Giai đoạn 3 — Thay thế hoàn toàn XML trong `choice_handler.py`, `form_probe.py`, `tap_guards.py`
- **Thay đổi lõi khi bỏ `uiautomator` dump:**
  1. **Observation layer (không còn XML, không có nhánh dự phòng XML):**
     - `state.indexed_elements` được điền bởi `build_indexed_elements_from_svg(...)`.
     - `state.svg_wire` giữ wireframe để đưa vào prompt LLM.
     - Không gọi dump XML tree nữa.
  2. **Thay thế `state.screen_scrollable` (điểm rủi ro cao nhất — cần phản biện kỹ!):**
     - Trước đây `form_probe.py:L66` và `tap_guards.py:L80,L211,L732` dựa vào thuộc tính `scrollable="true"` từ XML.
     - **Đề xuất thay thế 2 lớp:**
       - *Tín hiệu tĩnh (0 chi phí):* màn được xem là `likely_scrollable = True` nếu (a) có phần tử/chữ bị cắt sát mép dưới (`y2 >= 0.94 * H` và nằm trên thanh điều hướng hệ thống) hoặc (b) có cụm option/thẻ kéo dài đến sát vùng nút xác nhận dưới cùng (`y >= 0.78 * H`), hoặc (c) có thanh cuộn dọc mảnh ở mép phải.
       - *Xác nhận động trong `form_probe.py`:* khi `kind == "form_options"` và `likely_scrollable == True`, thực hiện **1 cú vuốt thăm dò nhỏ (30% chiều cao, bắt đầu từ tâm vùng form)** rồi so sánh **dHash/pHash vùng nội dung** (và/hoặc tập nhãn SVG) trước–sau:
         - Nếu không đổi (`hamming <= 2` hoặc nhãn trùng ≥ 95%) → kết luận `not scrollable` và dừng ngay.
         - Nếu có dịch chuyển → tiếp tục vòng lặp thu thập tối đa `max_swipes` như cũ, rồi cuộn ngược về vị trí ban đầu.
  3. **Kiểm tra chéo `dimmed_options.py`:** giữ nguyên `flag_dimmed_options` chạy trên `bounds` từ SVG kết hợp với `data-state="low-contrast"` để bắt cả trường hợp option mờ không nằm trong khung có viền.

### Giai đoạn 4 — Đảm bảo chất lượng chữ hiển thị cho User (OCR 2 tầng) & Tối ưu tốc độ (GPU ONNX)
- **Vấn đề còn tồn tại từ benchmark:** `VietOCR vgg_seq2seq` (CPU) vẫn sai dấu tiếng Việt ở ~22% dòng (`Shopee Xứ Lý`, `Đang giám giá`, `Hàng có sản`, `bán si`) và đôi khi bị lặp từ trên chữ nhỏ (`n12_shopee_search_grid`). Điều này ít làm AI chọn nhầm nút, nhưng **khi hiển thị trực tiếp cho người dùng đọc trong card `ask_user_choice` sẽ gây khó chịu hoặc hiểu nhầm giá/tên món**.
- **Giải pháp OCR 2 tầng có chọn lọc (Cascaded OCR):**
  - *Bình thường (điều hướng từng bước):* dùng `RapidOCR + VietOCR` nhanh.
  - *Chỉ tại thời điểm chuẩn bị mở card `ask_user_choice` cho user* (hoặc dòng có số/giá/confidence thấp): gom **5–15 crop dòng** thuộc danh sách/form sắp hiển thị gửi qua **`SenOCR-Vi`** (đã đo đạt **91.7% VI, 77.8% số/giá**, `82.9 ms/dòng` trên RTX 3050 → chỉ thêm **~0.4–1.2s** đúng tại lượt hỏi người dùng, không ảnh hưởng các bước điều hướng thường).
- **Giải pháp tốc độ (không đánh đổi độ chuẩn):**
  - Cài `onnxruntime-gpu` (`CUDAExecutionProvider`) thay vì `CPUExecutionProvider` cho máy có RTX 3050 → giảm thời gian `RapidOCR + VietOCR + Dekho + SigLIP 2` từ ~2.5–5s xuống dự kiến **~0.8–1.5s/màn**.
  - Lưu ý tùy chọn nâng cao về sau: thử nghiệm **OmniParser v2 `icon_detect` (ONNX ~10–15MB)** nếu vẫn gặp màn hình có icon nhỏ trên nền ảnh phức tạp mà OpenCV Canny bỏ sót.

### Giai đoạn 5 — Rollout an toàn & Kiểm thử End-to-End trên thiết bị thật
- **Không giữ đường XML ở runtime** (không có cờ `observation_mode`, không fallback XML). XML chỉ còn trong trace cũ để **chấm offline** (nhãn đúng/sai của benchmark), không bao giờ đưa vào luồng chạy.
- **Bộ test End-to-End bắt buộc trước khi đưa bản không XML vào dùng:**
  1. GrabFood tìm món `"phở"` → hiện `pick_item` chọn quán hoặc món (kèm giá + ảnh) → user chọn → vào trang tùy chỉnh (`Size`, `Đá`, `Đường`, `Topping`) → `form_probe` cuộn thu thập đủ nhóm ẩn bên dưới → hiện `form_options` → user chọn nhiều nhóm cùng lúc → agent bấm đúng từng radio/checkbox (theo `tap_boxes` từ SVG) và bấm `Add to Basket`.
  2. Shopee tìm sản phẩm → hiện `pick_item` lưới 2 cột → mở bộ lọc (`case_14`: chọn `≥4 ★` + `Shopee Mall`) → mở trang sản phẩm → hiện `form_options` phân loại `Size/Cỡ` có khóa các size `hết hàng` (`low-contrast`) → user chọn → bấm `Mua ngay`.
  3. Màn hình âm tính (Settings, Popup quảng cáo, Đăng nhập, Bản đồ): không trigger nhầm `ask_user_choice`.

---

## 6. Những điểm yếu, rủi ro & Câu hỏi cần Claude phản biện thẳng thắn

Dưới đây là 7 điểm dễ phát sinh lỗi thực tế khi bỏ hẳn XML tree — đề nghị phản biện và đề xuất giải pháp chặt hơn:

1. **Rủi ro #1 — Vuốt thăm dò (`form_probe`) không có `scrollable="true"` từ XML:**
   - Trên bottom sheet không cuộn được (như `43_n05_grab_sort_sheet` chỉ có 4 radio, hoặc popup chọn nhỏ), nếu `likely_scrollable` đoán nhầm rồi vuốt xuống (hoặc kéo tay lệch lên cạnh trên sheet), có thể **vô tình kéo đóng bottom sheet** hoặc kích hoạt pull-to-refresh!
   - *Câu hỏi phản biện:* Điều kiện nào đủ chắc để nhận biết bottom sheet có cuộn được hay không chỉ từ ảnh/SVG? Nên vuốt hướng nào, biên độ bao nhiêu, bắt đầu từ tọa độ nào (ví dụ từ phần tử cuối cùng của nhóm option vuốt lên trên) để tuyệt đối không kéo đóng sheet?

2. **Rủi ro #2 — Khi user đã chọn xong trên `ask_user_choice`, agent bấm lại vào option nào nếu form đã bị `form_probe` cuộn?**
   - Với XML cũ, `form_probe` dựa vào `indexed_elements` và label matching để tìm lại nút sau khi cuộn. Với SVG thuần OCR, cùng một dòng `"Trân Châu Ôlong"` có thể ở lượt 1 OCR đọc là `"Trân Châu Ôlong"`, lượt 2 sau khi cuộn lại đọc thành `"Trân Châu Olong"` (lệch dấu nhẹ) → có làm hỏng bước đối chiếu chọn lại option không?
   - *Câu hỏi phản biện:* Có nên áp dụng fuzzy matching không dấu (`normalize_choice_label` / edit distance) kết hợp với **ưu tiên tọa độ/index của lần quan sát mới nhất** hay không?

3. **Rủi ro #3 — Độ tin cậy của `split_leading_icon` và `_split_colored_edge_and_math` trên 58+ màn hình đa app (Dark mode, nền gradient, chữ màu):**
   - Ví dụ: trên giao diện Dark Mode (`n15_settings_sound_dark`, `n20_calculator_dark`), chữ trắng nền đen + badge/chữ đầu dòng đổi màu nhấn (ví dụ chữ đầu màu đỏ/cam như `"HOT Deal"`, `"AD Phở"`, hoặc chữ có màu thương hiệu như `"GrabUnlimited"`), liệu `cdiff >= 85` có **tách nhầm chữ cái đầu thành icon** làm mất chữ không?
   - *Câu hỏi phản biện:* Cần thêm điều kiện hình học/nhãn nào để phân biệt **"icon có màu"** với **"chữ có màu nhấn"** (vd: kiểm tra số nét, hoặc chỉ bỏ khỏi OCR nếu `icon_names` nhận diện được với score cao, còn không thì giữ nguyên chữ)?

4. **Rủi ro #4 — Tăng kích thước SVG (+7% đến +32%) khi bật `svg_enrich`:**
   - Trên `15_case_14`, `enh_bytes` tăng từ `9.8 KB → 13.0 KB` (+32%), trên `08_case_07` tăng `14.2 KB → 15.6 KB` (+9%) do thẻ `<g data-kind="button">` bọc thêm bên ngoài `<rect>` và `<text>`.
   - *Câu hỏi phản biện:* Có cần bọc `<g>` trong SVG gửi cho LLM không, hay chỉ cần gắn thẳng `data-icon="plus"` vào `<rect data-kind="block" data-i="42">` (giống `compact_named_icons`) để **giữ nguyên token thấp nhất** mà vẫn đủ thông tin cho cả LLM lẫn bộ tách danh sách?

5. **Rủi ro #5 — Trích xuất danh sách sản phẩm khi ảnh món bị dính/gộp hoặc thiếu ảnh (list text-only như danh sách địa chỉ, quốc gia `grab_s05`, lịch sử tìm kiếm):**
   - Hiện `extract_product_lists_svg` neo vào lặp cụm `image` hoặc lặp cụm nút `+`. Với danh sách chỉ có chữ lặp dòng (ví dụ chọn quốc gia `Vietnam (VN)` trên `grab_s05`, chọn địa chỉ giao hàng, chọn phương thức thanh toán không có ảnh lớn), bộ tách hiện tại **chưa bắt được**.
   - *Câu hỏi phản biện:* Nên bổ sung thuật toán gom **danh sách lặp hàng thuần text** (cùng lề trái `x`, khoảng cách dòng `Δy` đều nhau, phân tách bởi divider hoặc lặp cấu trúc 2 dòng `bold title + subtext`) như thế nào để bắt được list địa chỉ/quốc gia mà **không báo nhầm** trên màn Cài đặt (`n13_settings_main`)?

6. **Rủi ro #6 — Bỏ hoàn toàn XML có ảnh hưởng đến các tính năng ngoài `ask_user_choice` không?**
   - Trong ARTEMIS còn có: gõ chữ vào ô nhập liệu (`EditText` / `focused` / `password`), phát hiện bàn phím đang mở (`keyboard_open`), phát hiện trạng thái `enabled=false` trên nút không bị làm mờ màu, và đọc nội dung dài bị cắt bằng `...` (XML đôi khi vẫn giữ đủ chuỗi còn ảnh thì bị cắt).
   - *Câu hỏi phản biện:* Nên bỏ XML **100% tuyệt đối**, hay thiết kế kiến trúc **"SVG-primary, zero-XML runtime"** nhưng xử lý riêng cho 3 ca nhạy cảm (bàn phím đang mở qua `adb dumpsys input_method`, ô nhập liệu, và văn bản bị cắt `...`)?

7. **Rủi ro #7 — Chi phí vận hành `SenOCR-Vi` (2 GB VRAM) khi chạy chung máy RTX 3050 6 GB với LLM local hoặc `onnxruntime-gpu`:**
   - Nếu người dùng chạy Qwen local trên cùng RTX 3050 6 GB (hoặc chỉ có 5.6 GB VRAM trống), nạp thêm `SenOCR-Vi` (2.06 GB) sẽ dễ OOM VRAM; còn nếu LLM chạy qua API/server riêng thì 6 GB VRAM đủ dư cho `onnxruntime-gpu` + `SenOCR-Vi`.
   - *Câu hỏi phản biện:* Kiến trúc phân bổ tài nguyên CPU/GPU nào tối ưu nhất cho cả 2 chế độ (LLM cloud vs LLM local)?


---

## 7. Phản biện của Claude (2026-12-10)

### 7.1. Chỗ cần sửa trong kế hoạch
1. **Mục 2 chưa đủ: XML không chỉ nằm ở 5 module.** `grep` `screen_scrollable | compare_xml_hierarchy | wait_for_screen_change` còn thấy ở `mcp/action_executor.py`, `mcp/screen_effect.py`, `mcp/actuators/adb.py`, `utils/screen_diff.py`, `flash/runner.py`, `flash/workflow_hook.py`, `workflow/recorder.py`… Đây là các guard chung (Ambiguity / Occlusion / Commitment ở AGENTS.md 2.2, `wait_for_screen_change` dùng XML diff ở 2.1, chặn bấm lặp 2.9). Bỏ XML mà chỉ đổi 5 module thì các guard này **lặng lẽ tắt** (thiếu `clickable`, `enabled`, `scrollable` → luôn coi là không có). Cần thêm một bước kiểm toán toàn bộ trước Giai đoạn 3.
2. **Adapter giả lập `class="RadioButton"` cho các module cũ**: được, nhưng phải ghi rõ trường nào **không còn** (`clickable`, `enabled`, `focused`, `password`, `resource-id`, `content-desc`) và mỗi chỗ đọc chúng sẽ hành xử thế nào khi thiếu. Không được để giá trị mặc định “an toàn giả” (vd. thiếu `enabled` coi là `true`).
3. **Số liệu mục 4.2 là bộ đã dùng để chỉnh luật** (9 màn), nên ✅ 9/9 chưa nói được độ tổng quát. Gate 2 cần một bộ **giữ riêng** chưa từng nhìn khi viết luật, và 20 màn vẫn nhỏ; nên ≥ 40 màn, có cả màn âm tính (Settings, đăng nhập, bản đồ, popup quảng cáo).
4. **Gate 1 “không giảm so với 107/110” (bản 12)**: 35B dao động ±3 ca giữa hai lần chạy cùng một SVG. So một lần chạy với 107 là không đủ; chạy mỗi bản ≥ 2 lần hoặc so theo từng ca (ca sửa được / ca hỏng mới).
5. **Không hardcode** (AGENTS.md 2.7): danh sách luật hình (`plus`, `close`, `chevron`…) và lọc `brand *` là theo hình dạng, ổn. Luật “trang kết quả sản phẩm” và E2E nhắc `Add to Basket`, `Mua ngay` chỉ được nằm trong **kịch bản test**, không vào code.

### 7.2. Trả lời 7 rủi ro
| # | Ý kiến |
|---|---|
| 1. Vuốt thăm dò kéo đóng sheet | Vuốt **ngón tay đi lên** (xem phần dưới) không đóng được sheet và không kích hoạt pull-to-refresh, cả hai chỉ xảy ra khi ngón tay đi xuống. Bắt đầu từ tâm **vùng option**, không từ mép trên sheet, biên độ ≤ 30% chiều cao vùng đó. Rủi ro thật nằm ở **cú vuốt quay lại** (ngón đi xuống): chỉ vuốt đúng tổng quãng đã cuộn, dừng khi mốc đầu tiên hiện lại; hoặc tốt hơn là **không cuộn về**, mà khi bấm option thì tìm lại theo nhãn rồi cuộn tới nó. Sau mỗi cú vuốt kiểm tra “sheet còn không” bằng chốt ở mục 8 (tiêu đề sheet còn). |
| 2. OCR lệch dấu sau khi cuộn | Đồng ý: so không dấu + khoảng cách sửa chữ, **ưu tiên vị trí ở lần quan sát mới nhất**. Thêm điều kiện: nếu có ≥ 2 nhãn gần giống (vd. “Trân Châu Ôlong” / “Trân Châu Olong Lớn”) thì chọn khớp đầy đủ nhất, không khớp được thì hỏi lại 35B, không đoán. |
| 3. Tách nhầm chữ màu thành icon | Đồng ý hướng “chỉ tách khi `icon_names` nhận ra icon với độ tin cao, không thì giữ nguyên chữ”. Thêm: phần bị tách phải gần vuông (tỉ lệ 0.6–1.6) và cao ≈ chiều cao dòng; chữ cái đầu màu nhấn thường hẹp hơn. Cần đo trên màn dark mode trước khi bật mặc định. |
| 4. `<g>` làm SVG to thêm | Không bọc `<g>` cho từng nút: gắn `data-icon` / `data-shape` thẳng vào phần tử (icon gắn vào chữ như bản 12). Ngoại lệ đã đo có lợi: `<g data-kind="card">` gom ảnh + nút + giá + tên của một món (bản 12, `card_group.py`, sửa hard_11, +66…88 token chỉ trên màn có thẻ). Bộ tách danh sách đọc từ `El` trong Python. |
| 5. Danh sách chỉ có chữ | Không nên cố bắt bằng luật hình (dễ báo nhầm ở Settings). Để 35B tự gọi `ask_user_choice` cho list chữ; luật chỉ dùng cho thẻ sản phẩm và form (có ảnh / radio / checkbox / nút `+` lặp). Nếu vẫn muốn: ≥ 4 hàng cùng lề trái, Δy đều (±10%), **không** có chevron `>` hoặc nút gạt ở cuối hàng (dấu hiệu màn cài đặt). |
| 6. Bỏ XML 100%? | Sếp đã chốt không dùng cây XML. `dumpsys input_method` (bàn phím mở?) **không phải** cây XML, nhưng nên hỏi lại sếp trước khi dùng. Chữ bị cắt `...` thì chấp nhận mất (ảnh chỉ có vậy). `enabled=false` không mờ màu thì không thấy được từ ảnh, dựa vào chốt “bấm không có tác dụng” (mục 8.4). |
| 7. VRAM SenOCR | Chỉ nạp SenOCR khi còn ≥ 2,5 GB VRAM trống (đo lúc chạy), không thì chạy trên CPU cho 5–15 dòng (chậm hơn nhưng chỉ ở lượt hỏi user) hoặc bỏ qua. Không giữ SenOCR thường trực trong VRAM. |

---

## 8. Bổ sung: CHỐT CHẶN “MÀN ĐÃ ĐỔI” TRƯỚC KHI BẤM (chỉ code, không AI, không XML)

Đã có code và số đo: `benchmarks/img_to_svg/svg_recheck.py`, đo bằng `benchmarks/click_verify/recheck_bench.py` (kết quả trong `benchmarks/click_verify/README.md`, mục “Kiểm tra phần tử còn ở đúng chỗ”).

### 8.1. Vấn đề
35B chọn `data-i` trên SVG của ảnh A. Từ lúc chụp A tới lúc bấm mất vài giây (35B suy nghĩ ~3–5 s). Trong lúc đó màn có thể đã đổi: popup hiện ra, danh sách tự cuộn, trang tải xong đẩy nội dung xuống, `form_probe` vừa cuộn. Bấm theo toạ độ cũ sẽ trúng phần tử khác.

### 8.2. Cách làm (3 tầng, rẻ trước; cập nhật 2026-12-10 theo số đo)
1. **Tầng 1: so cả màn (~1,6 ms).** Chụp lại ảnh B, bỏ thanh trạng thái (4% trên), thu nhỏ 64×64 xám, độ lệch trung bình < 2 (thang 0–255) → **bấm luôn**.
2. **Tầng 2: so miếng ảnh (~1,4 ms).** Cắt từ A **cả hàng** quanh điểm bấm (hết bề ngang, cao 6% màn) và **dải tiêu đề** (4–12% chiều cao), tìm lại trên B bằng `cv2.matchTemplate` (TM_CCOEFF_NORMED):
   - cả hai khớp ≥ 0,90 **và lệch ≤ 1,2% bề ngang** (~13 px trên 1080) → **bấm luôn**;
   - miếng phải là **cả hàng**, không phải ô nhỏ quanh nút: nút gạt / radio / nút "+" giống hệt nhau ở các hàng khác nhau, miếng nhỏ khớp sang hàng khác (đo: miếng 30% bề ngang cho qua nhầm nút gạt "Dark theme" ở màn khác, cả hàng thì chặn đúng);
   - **không** tìm rộng ±20 px rồi bấm theo chỗ mới tìm được: lưới / danh sách có nhiều ô giống hệt (nút "+" của các món, hard_11), tìm rộng sẽ khớp sang ô kế bên. Lệch nhiều hơn ngưỡng → rơi xuống tầng 3.
3. **Tầng 3: SVG (~1,3 s).** `svg_recheck.recheck(svg_A, svg_B, (x, y))`, chỉ khi tầng 1 và 2 đều báo khác:
   - *Phần tử:* phần tử dưới điểm bấm trên B cùng loại, khung lệch ≤ 4% chiều ngang, cùng chữ (gần đúng, chịu lỗi OCR) hoặc cùng `data-icon` / hình.
   - *Ngữ cảnh:* chữ cùng hàng và chữ thanh tiêu đề còn ≥ 60%; **bỏ qua con số** (đồng hồ, bộ đếm, giá, đếm ngược) nên không chặn oan màn có số chạy.
   - Bấm vào chỗ trống trên A: chặn nếu trên B có phần tử mới hiện ra ở đó.
   - Phần tử khác / mất → **chặn**, trả `ToolMessage` “blocked: screen changed since observation” (giữ bất biến 1-to-1, AGENTS.md 2.6), gửi SVG B cho 35B chọn lại. Phần tử giống nhưng ngữ cảnh khác: mặc định chặn (`nav_ok=False`).
4. **Chốt cam kết chạy riêng, không phụ thuộc tầng 1–2.** Tầng 1–2 chỉ nói “màn chưa đổi”, không nói nút có phải nút thanh toán / đặt hàng không. Chốt cam kết (mục 9) luôn đọc chữ dưới điểm bấm (OCR miếng nhỏ) trước khi bấm, kể cả khi tầng 1–2 cho qua.

### 8.3. Số đo (nhãn đúng/sai lấy từ XML, chỉ để chấm)
Đo bằng `benchmarks/click_verify/patch_recheck_bench.py --row` (tầng 1–2) trên cùng bộ ca của `recheck_bench.py`; so trên các ca có kết quả SVG. Kết quả chi tiết: `benchmarks/click_verify/results/patch_recheck_row.jsonl`.

| Ca | Kỳ vọng | Chỉ SVG | Chỉ ảnh (tầng 1+2) | 3 tầng | Số ca phải xuống SVG |
|---|---|---|---|---|---|
| Màn app khác | chặn | 111/113 | 113/113 | 111/113 | 113 |
| Màn khác cùng app (vd. cùng nút back) | chặn | 65/69 | 64/69 | 63/69 | 64 |
| Trước/sau cú bấm thật, phần tử đã đổi | chặn | 183/203 | 199/203 | 182/203 | 199 |
| Chụp lại cùng màn | cho qua | 282/283 | 282/283 | 282/283 | **1** |
| Trước/sau cú bấm thật, phần tử vẫn còn | cho qua | 63/105 | 65/105 | **73/105** | 40 |

- **Nhanh:** ca hay gặp nhất trước khi bấm là “chụp lại cùng màn” (35B nghĩ xong, màn vẫn vậy): 282/283 qua ở tầng 1–2 trong ~3 ms, trước phải chuyển SVG ~1,3 s.
- **Ít chặn oan hơn:** “phần tử vẫn còn” 73/105 (chỉ SVG 63/105).
- **Cho qua nhầm ở tầng 1–2 (9 ca), đã xem từng ca:** 5 ca là nút cố định trên thanh trên (back, mic, xoá chữ trong ô tìm) ở một màn khác cùng app có thanh trên giống hệt: bấm vẫn ra cùng hành động, SVG cũng cho qua một phần các ca này. 3 ca ảnh trước/sau gần như y hệt nhưng XML đổi (nhãn nhiễu; SVG cũng cho qua). 1 ca (“Manage”, độ lệch 2,8, miếng khớp 0,92) cần xem thêm.
- **Chưa đo:** màn có video / banner tự chạy / spinner (trace gần như không có), và “OCR / SVG cục bộ quanh điểm bấm” thay cho SVG cả màn ở tầng 3.

### 8.4. Áp dụng vào luồng `ask_user_choice`
- **Trước mỗi cú bấm option sau khi user chọn** (rủi ro #2): chạy chốt này; nếu chặn thì tìm lại option theo nhãn trên SVG B (mục 7.2 #2) rồi bấm, không cần gọi 35B.
- **Sau mỗi cú vuốt của `form_probe`** (rủi ro #1): so tiêu đề sheet A/B. Tiêu đề mất → sheet đã bị đóng / chuyển trang → dừng thăm dò, báo 35B.
- **Thay `_sig(indexed_elements)` để biết đã chạm đáy:** tầng 1 (ảnh vùng nội dung y hệt sau khi vuốt) là đủ, không cần XML.
- **Chặn bấm lặp không tác dụng** (AGENTS.md 2.9): sau cú bấm, nếu tầng 1 thấy ảnh y hệt → ghi vào `_ineffective_taps` theo vùng + chữ ký SVG (thay cho hash XML). Đây cũng là cách bắt nút `enabled=false` không mờ màu.
- **Burst** (AGENTS.md 2.4): thao tác dùng `data-i` / toạ độ sau một bước chờ phải qua chốt này; không qua được thì dừng chuỗi.

### 8.5. Việc còn thiếu / cần đo thêm
1. **Tăng tốc tầng 3:** chỉ chuyển SVG / OCR cho **vùng quanh điểm bấm + thanh tiêu đề** thay vì cả màn (dự kiến 1,3 s → ~0,1–0,5 s). Chưa đo. Sau khi có tầng 1–2, tầng 3 chỉ chạy khi màn thật sự đổi, nên ưu tiên thấp hơn.
2. **Màn có animation / video / banner tự chạy:** chưa có ca test (traces gần như chỉ có ảnh y hệt). Cần thu thêm ca: carousel quảng cáo tự trượt, video đang phát, spinner. Tầng 1 sẽ báo “khác”; tầng 2 vẫn cho qua nếu hàng quanh điểm bấm và tiêu đề không nằm trong vùng chạy. Nếu chính hàng đó chạy (video trong hàng) → xuống tầng 3.
3. **Lọt còn lại:** nút back / ba chấm cùng chỗ khi tiêu đề gần giống, phím bàn phím một chữ cái. Với `nav_ok=False` phần lớn đã chặn.
4. **Chuyển code vào runtime:** `svg_recheck.py` đang ở `benchmarks/`; khi làm Giai đoạn 3 đưa vào module riêng (vd. `artemis/vision/svg_recheck.py`), hàm thuần, có unit test, gọi từ `action_executor` ngay trước khi gửi tap.
5. **Đặt chốt này vào Gate của Giai đoạn 3:** chưa đưa bản không XML vào dùng khi chốt chưa chạy được trong `action_executor`.

---

## 9. Thay các chốt chặn đang đọc XML bằng SVG (không xoá, thay nguồn dữ liệu)

Nguyên tắc: **không xoá chốt nào**; mỗi chốt giữ nguyên logic, chỉ đổi chỗ lấy dữ liệu từ `ui_hierarchy` (XML) sang ảnh / SVG của ảnh chụp mới. **Bỏ hẳn XML ở runtime**, không có cờ chuyển đổi và không có nhánh dự phòng XML; mọi chốt phải chạy được chỉ từ ảnh trước khi đưa vào dùng (E2E ở mục 5, Giai đoạn 5).

| Chốt (AGENTS.md) | Hiện đọc từ XML | Lấy từ SVG thế nào | Ghi chú |
|---|---|---|---|
| **Chặn cam kết** (thanh toán, đặt hàng, đặt xe) — `action_executor._guard_commitment_block` | nhãn node dưới điểm bấm (danh sách đã thấy + cây sống) | chữ của phần tử SVG dưới điểm bấm (`svg_recheck.element_at`) + chữ trong `data-label` của nút gộp → `is_commitment_text` | **Đã có sẵn nhánh OCR** đọc chữ quanh điểm bấm trên ảnh sống, nên phần này gần như không phụ thuộc XML. Giữ “không đọc được màn → từ chối bấm”. Chốt quan trọng nhất (đã có 2 sự cố đặt thật), phải có test hồi quy trước khi bỏ XML |
| **Cam kết bị đổi trong burst** — `_guard_morphed_commitment` | nhãn node sống ≠ nhãn đã thấy | `svg_recheck` (mục 8): phần tử đổi → chặn; nếu phần tử mới là chữ cam kết → chặn với thông báo cam kết | Gộp vào chốt “màn đã đổi” |
| **Trùng chữ** (Ambiguity) | nhiều node cùng text ở vị trí khác | nhiều `<text>` SVG cùng chữ (so không dấu) ở vị trí khác nhau | Dễ, SVG đã có chữ + khung |
| **Bị che** (Occlusion) | bounds chồng nhau trong cây XML | Ảnh chỉ chứa thứ nhìn thấy: phần tử bị che hẳn **không có** trong SVG (vd. emu_46 Directions). Che một phần: điểm bấm nằm trong khung của sheet / dialog / banner phía trên (khối nền phủ, scrim tối) → chặn | Cần đo thêm ca che một phần |
| **Màn đổi / chờ** (`wait_for_screen_change`) | XML diff rồi pixel diff | bỏ bước XML diff, dùng pixel diff 64×64 (che status bar); chỉ khi cần biết chữ nào xuất hiện mới chuyển SVG | Pixel diff đã có |
| `wait_for_text` / `wait_until_gone` | text trong cây | chữ OCR trong SVG (so không dấu, gần đúng) | Chậm hơn (~1 s / lần chụp) |
| **Chặn bấm lặp** (`_ineffective_taps`) | chữ ký màn từ XML | chữ ký = hash ảnh 64×64 (che status bar) + miếng ảnh cả hàng quanh điểm bấm | không cần SVG |
| **Burst** sau bước chờ | index/toạ độ cũ | qua chốt 3 tầng (mục 8) | |

**Mất hẳn khi bỏ XML** (ảnh không có): `enabled` (nút xám không mờ), `focused`, `password`, `scrollable`, `resource-id`, `content-desc`, chữ bị cắt `...`. Bù: `scrollable` → vuốt thăm dò (mục 7.2 #1); `enabled` → chốt “bấm không tác dụng”; ô đang nhập → bàn phím hiện trên ảnh.

**Luật chữ cam kết** (`COMMITMENT_PATTERN`) đã có sẵn và dùng chung cho cả XML lẫn OCR, không cần viết luật mới.

### 8.6. Cập nhật 2026-12-10: so bằng ảnh thuần tốt hơn và nhanh hơn SVG
Đo trên cùng bộ ca (`benchmarks/click_verify/recheck_image_bench.py`, bảng trong `benchmarks/click_verify/README.md`):
dải ngang quanh điểm bấm + dải tiêu đề khớp `matchTemplate` > 0.95, cả màn không đổi lớn → qua; còn lại → chặn.
Chặn đúng nhiều hơn SVG (113/113, 69/69, 200/203 so với 112, 66, 189), cho qua ngang (61 so với 59), **~4ms thay vì ~1,3s**.
→ Thứ tự mới của chốt mục 8.2: **(1) ảnh cả màn → (2) dải ảnh quanh điểm bấm + tiêu đề → chặn**; không cần SVG để
quyết định chặn. SVG / OCR **cục bộ** chỉ dùng cho việc cần đọc chữ: chốt cam kết (mục 9), tìm lại option theo nhãn
sau khi bị chặn (mục 8.4), và có thể làm tầng “cứu” để giảm chặn oan (chưa đo, lợi ít: SVG cho qua thêm vài ca nhưng lọt thêm).

---

## 10. Có cần chốt “màn đã đổi” không? Làm tối thiểu những gì (chốt 2026-12-10)

### 10.1. Vì sao cần, dù bấm sai thường bấm lại được
- **Phần lớn bấm nhầm sửa được:** sang màn lạ → 35B thấy → back → bấm lại (mất 1–2 lượt, ~5–10 s).
- **Một số bấm nhầm KHÔNG sửa được:**

| Bấm nhầm vào | Hậu quả |
|---|---|
| Nút cam kết (đặt đơn, thanh toán, đặt xe) | Đơn đã đặt / tiền đã trừ, back không huỷ được. **Đã xảy ra 2 lần thật** (đặt đồ ăn, đặt xe) |
| Gửi tin nhắn / bình luận | Người khác đã nhận |
| Xoá, gỡ, huỷ | Mất dữ liệu |
| “+” thêm món | Thêm nhầm món vào giỏ (sửa được nếu 35B biết) |
| Gọi điện, nút gạt tác dụng ngay | Đã gọi / đã đổi cài đặt |

- **Nguy cơ chính là màn đổi trong lúc 35B đang nghĩ (3–5 s):** danh sách tự cuộn (nút “+” ở chỗ cũ giờ là món khác), popup hiện lên (chỗ cũ giờ là nút xác nhận), trang tải xong đẩy nội dung xuống. 35B **không biết** mình bấm nhầm nên không tự sửa.
- **Chi phí của chốt:** chụp lại ~0,2–0,3 s + so ảnh ~4 ms. Chặn oan chỉ tốn 1 lượt 35B nhìn lại, không gây bấm sai.

### 10.2. Làm ngay (tối thiểu)
1. **Chốt so ảnh trước mỗi cú bấm theo `data-i` / toạ độ** (không AI, không OCR, không XML):
   - (a) ảnh cả màn 64×64, che status bar, lệch < 2 → bấm;
   - (b) dải ngang **hết chiều rộng** quanh điểm bấm + dải tiêu đề khớp `matchTemplate` > 0.95 (trượt ±8 px) **và** cả màn lệch < 30 → bấm;
   - (c) còn lại → **không bấm**, trả `ToolMessage` “Chưa bấm: màn đã đổi từ lúc bạn quan sát” + SVG mới; **35B tự quyết** bấm lại, chờ, đóng popup, back hay mở lại app.
   - Số đo: chặn đúng 118/118 (app khác), 73/73 (màn khác cùng app), 326/329 (sau cú bấm đã đổi); cho qua 447/454 khi chụp lại cùng màn (`benchmarks/click_verify/README.md`).
2. **Chốt chữ cam kết** (giữ `_guard_commitment_block`, chỉ đổi nguồn): OCR crop quanh điểm bấm → `is_commitment_text`; không đọc được → từ chối bấm. Có test hồi quy trước khi tắt XML.
3. **Sau cú bấm:** so ảnh trước/sau; y hệt → báo trung tính “(no visible change)” + ghi `_ineffective_taps` (chặn bấm lặp chỗ đó); khác → gửi SVG mới như lượt bình thường.

**Vị trí code:** module hàm thuần riêng (vd. `artemis/vision/tap_recheck.py`, theo AGENTS.md mục 5), gọi từ `action_executor` ngay trước khi gửi tap; giữ bất biến 1-to-1 `ToolMessage`.

### 10.3. Để sau (không có vẫn an toàn, chỉ chậm hơn)
- Tầng “cứu” bằng OCR/SVG cục bộ để giảm chặn oan.
- Tìm lại option theo nhãn sau khi bị chặn (không cần gọi 35B).
- Tự quay về app / nối lại workflow khi bị lạc sang app khác.
- Đo thêm: bộ ca riêng để xác nhận ngưỡng; màn có animation / video / banner tự chạy.

### 10.4. Vá sau phản biện (2026-12-10)
1. **Van xả chống lặp ở màn động** (video, banner tự trượt, đếm ngược, con trỏ nhấp nháy nằm trong dải hàng / tiêu đề): bị chặn **2 lần liên tiếp** cho cùng phần tử (35B chọn lại đúng phần tử đó trên ảnh mới) → lần thứ 3 không so dải ảnh nữa mà so **khung phần tử** trên SVG của ảnh 35B vừa thấy với ảnh mới (khối chứa điểm bấm, không cả hàng), hoặc OCR cục bộ chữ của nó; khớp → bấm. **Nút cam kết không bao giờ được qua van xả** (vẫn qua chốt cam kết). Đếm số lần chặn liên tiếp theo (`data-i` + chữ / tên icon), reset khi bấm thành công hoặc khi 35B chọn phần tử khác.
2. **Chốt cam kết phân biệt rõ 2 trạng thái:**
   - Lỗi hệ thống (không chụp được ảnh, crop hỏng, OCR lỗi / ngoại lệ) → **từ chối bấm** (fail-closed).
   - OCR chạy được nhưng vùng đó **không có chữ** (`""`, nút chỉ có icon: back, +, ×, ảnh) → không phải nút chữ cam kết → **cho bấm**.
3. **Sau cú bấm, “không đổi” phải xét cả thay đổi nhỏ:** trung bình 64×64 làm mờ mất thay đổi nhỏ (số lượng 1→2, tick radio, gõ 1 ký tự). Đo trên bộ ca: **63 ca** có trung bình lệch < 2 nhưng một ô nhỏ đã đổi. Dùng **ô lệch lớn nhất** trên lưới (ảnh 128×256, ô 8×8, che status bar) và vùng ảnh độ phân giải gốc quanh điểm bấm; chỉ ghi `_ineffective_taps` khi **cả hai** đều không đổi.
   - Áp dụng luôn cho bước (a) trước khi bấm (y hệt = trung bình < 2 **và** ô lớn nhất < 8): chặn đúng 327/329 (trước 326), đổi lại cho qua ít hơn ở ca “sau bấm, phần tử còn” (78/158 so với 94/158). Chọn bản chặt hơn vì chặn oan chỉ tốn 1 lượt 35B.
4. **Lưới 2 cột / hàng có phần tự đổi ở phía đối diện:** dải hết chiều rộng sẽ chặn oan khi cột bên kia đổi. Khi có SVG của ảnh 35B vừa thấy, dùng **khối chứa điểm bấm** (`data-kind="block"` nhỏ nhất, vd. thẻ sản phẩm) thay cho cả hàng; không có khối thì giữ dải hết chiều rộng. Ghi nhận đây là nguồn chặn oan đầu tiên cần theo dõi khi chạy app thật.
5. **Không có cờ XML ở runtime** (mục 9, quyết định của sếp) — giữ nguyên. Nhưng làm trên **nhánh riêng**, chỉ merge thay luồng cũ khi đã qua: test hồi quy chốt cam kết, bộ ca riêng cho chốt màn đổi, và E2E trên máy thật (mục 5, Giai đoạn 5).

---

## 11. Chốt phạm vi (2026-12-10)
- **Giữ APK helper và adb như hiện tại** cho: chụp ảnh (`adb exec-out screencap`), bấm / vuốt / phím, gõ chữ tiếng Việt, clipboard.
- **Chỉ tắt phần lấy cây XML** (`get_hierarchy`, `get_hierarchy_json`, `ui_hierarchy`, lệnh `dump` / `dump_xml` / `snapshot` của helper) và gỡ các tool đọc cây (`read_hierarchy`, `xml_search_server`).
- **Thứ tự bắt buộc:** chỉ tắt sau khi (1) `img_to_svg` bản 12 đã thay danh sách phần tử trong Flash, (2) các chốt ở mục 9–10 đã chạy bằng ảnh / SVG, (3) qua test chốt cam kết và E2E trên máy thật. Tắt sớm thì Flash không có gì để chọn và chốt cam kết từ chối mọi cú bấm.
- **Để sau, việc riêng:** chạy không cần chế độ gỡ lỗi (Accessibility `takeScreenshot()` + `dispatchGesture` + nối PC qua WiFi thay cho `adb forward`). APK đã khai báo sẵn `canTakeScreenshot`, `canPerformGestures`.
- **Hỏi sếp:** có giữ lưu XML vào trace chỉ để làm đáp án chấm benchmark (không đưa vào luồng quyết định) không.

---

## 12. Bàn giao cho phiên mới (2026-12-11)

### 12.1. Trạng thái hiện tại (chưa commit)
- Runtime **chỉ SVG**: `svg_mode()` luôn bật, driver không đọc cây; `session.ui_hierarchy` và `ctx.last_raw_observation` ở chế độ SVG **rỗng/None** → mọi chốt còn đọc XML đang **tắt lặng lẽ** (không báo lỗi).
- Đã có từ ảnh/SVG: bàn phím (`dumpsys`), con trỏ/ô focus (`vision/caret.py`), chữ đã vào ô (`vision/typing_check.py`), thanh trượt `to_percent`, toast chờ tắt (`vision/transient_message.py`, L-130), banner trên đầu app (`vision/overlay_banner.py`, L-131), vuốt né vật cản (`vision/svg_swipe.py` — đã có `pinned_bars`: thanh ghim đáy theo hình học).
- Hồi quy 1378 passed; ca ảnh thật `benchmarks/img_to_svg/svg_regression_cases.py` 12 màn pass.

### 12.2. Việc 1 — Chốt chặn "không được bấm" chạy trên SVG (làm trước: an toàn)
Chỗ còn đọc XML (grep `last_raw_observation|ui_hierarchy|flatten_hierarchy`):
- `mcp/action_executor.py` `_guard_commitment_block` (~3310) và `_guard_morphed_commitment` (~3373): đọc `session.ui_hierarchy` + **danh sách chữ cố định** `COMMITMENT_PATTERN` (`utils/screen_diff.py`) / `COMMITMENT_PATTERN_ASCII`. Ở SVG chỉ còn nhánh nhãn SVG + OCR quanh điểm bấm.
- `action_executor.py` ~1892, 2362, 2451, 2566, 3548 (`last_raw_observation`, `latest_ui_hierarchy`); `flash/runner.py` 857, 1462–1464, 1715, 2791, 2860, 2962, 3433; `flash/workflow_hook.py`, `flash/history_context.py`.
- Hướng đã đề xuất (memory `commitment-gate-redesign`): khi luật người dùng cấm (`no_commitment` → `executor.forbid_commitment`), mọi cú bấm vào **nút hành động chính ghim đáy** (nhận từ SVG theo hình học: khối có nhãn, rộng ≥ ~0.4–0.5 W, dải đáy trên thanh điều hướng, đứng yên khi cuộn — tái dùng `svg_swipe.pinned_bars`) → giữ lại, hỏi người dùng (thẻ `confirm_tap`), nhớ câu trả lời theo nhãn; 3 chế độ forbid / ask (mặc định) / allow. Giữ `rule_check` (AI tự khai) làm lớp song song.
- **Cần người dùng chốt:** danh sách chữ cố định — bỏ hẳn hay giữ làm lớp phụ.
- Kiểm: ca ảnh thật cho CTA ghim đáy (Grab/Shopee/form Danh bạ) + không bắt nhầm nút thường; máy ảo: task có luật cấm, dừng trước bước chốt. **Không bao giờ đặt hàng/thanh toán thật.**

### 12.3. Việc 2 — Hiển thị danh sách lựa chọn từ SVG (Giai đoạn 2–3)

> **Cập nhật 2026-12-11:** kế hoạch chi tiết, đã chốt, nằm ở [`docs/KE_HOACH_DANH_SACH_LUA_CHON_SVG.md`](docs/KE_HOACH_DANH_SACH_LUA_CHON_SVG.md). Việc 1 (chốt chặn) đã làm theo hướng người chấm AI (L-132), không theo hình dạng nút đáy.
- `flash/user_choice.py` `extract_form_groups(elements, width=, height=)` và `find_comparable_items(elements, w, h)`, gọi từ `choice_handler.py` (~847/889) và `form_probe.py`, hiện chạy trên phần tử SVG nhưng logic viết cho XML.
- Mốc đo (script `/tmp/claude-1000/s/058658924699/scratchpad/choice_eval.py`, có thể đã bị xoá — viết lại từ mục 4.2): đúng loại **5/9** màn. Sai: `08_case_07`, `15_case_14` (không ra gì), `42_n04`, `50_n12` (ra `form_options` thay vì `pick_item`); `43_n05`, `47_n09` có nhóm rác/trùng.
- Đã sửa 1 phần: hàng là nhãn của slider/switch/checkbox/radio không còn bị coi là món để chọn (L-129).
- Mục tiêu: cùng schema, dùng `data_kind`/`data_state`/hình học SVG (nhóm theo cột, card, radio/checkbox), đo lại 9 màn rồi chạy máy ảo.
