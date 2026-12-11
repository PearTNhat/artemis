# KẾ HOẠCH: HIỂN THỊ DANH SÁCH LỰA CHỌN CHO NGƯỜI DÙNG TỪ SVG (BỎ XML)

Ngày: 2026-12-11 · Trạng thái: **đã chốt, chưa làm** · Nối tiếp mục 12.3 của `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md`; thẻ hỏi đã có giữ nguyên (tóm tắt ở mục 0 — thay cho bản cũ `KE_HOACH_HOI_USER_CHON_LUA_CHON.md` thời XML, đã xoá 2026-12-11).

---

## 0. Thẻ hỏi người dùng đã có (giữ nguyên, không làm lại)

Phần **hỏi thế nào** đã làm xong từ 25/11; kế hoạch này chỉ thay phần **nhận ra trên màn có gì để hỏi**.

- **Tool `ask_user_choice`** (`flash/user_choice.py`, `flash/choice_handler.py`), 3 loại:
  - `form_options`: nhóm tuỳ chọn của form (size, đá, topping, bộ lọc); có `groups` / `multi_select` / `title`, gom qua nhiều màn bằng cuộn thăm dò (`form_probe.py`).
  - `pick_item`: nhiều món cùng loại mà đề bài không nói chọn cái nào; người dùng có thể gõ tên món khác (`custom`, L-096).
  - `stuck`: AI không biết đi tiếp thế nào; liệt kê các hướng đang nghĩ tới.
  - Runner tự thêm các lựa chọn hệ thống (để AI tự quyết, gõ câu trả lời khác…); AI không tự thêm.
- **Công tắc** (UI web ở ô nhập task, đổi được giữa chừng; MCP `ask_on_choice` / `ask_when_stuck`; config `flash.user_choice`):
  - "Hỏi khi có nhiều lựa chọn" (mặc định bật) — tắt thì AI tự chọn theo đề bài, nêu lý do.
  - "Hỏi khi AI bí" (mặc định bật) — tắt thì AI **dừng và báo cáo**, không đoán.
  - `enabled` là công tắc tổng, tắt khi chạy benchmark/CI không người trông.
- **AI bí thì không bao giờ bấm bậy**: chỉ bấm khi đoán trước được kết quả. Bí → hỏi (`stuck`), hoặc dừng và báo cáo. "Cho AI thử các hướng trên" = thử có kiểm soát: chỉ các hướng đã liệt kê, mỗi hướng 1 lần, chỉ thao tác quay lui được (mở menu, cuộn, back, tìm kiếm), sai thì `back` rồi thử hướng sau; hết hướng thì hỏi lại / dừng.
- **Chờ trả lời không giới hạn thời gian**, không giới hạn số lần hỏi; chỉ chặn hỏi lại y hệt câu vừa được trả lời.
- **Kênh trả lời**: file trong thư mục trace (thẻ đang chờ, câu trả lời, lịch sử); UI web / MCP `mobile_manage_task(answer_choice)` / CLI đều ghi vào đó. Thẻ có 1 ảnh màn thu nhỏ.
- **Agent gọi qua MCP không trả lời thay người dùng** trong task thật (ngoại lệ: lần chạy thử do Claude tự mở, Claude tự trả lời và không bao giờ chọn hướng dẫn tới đặt hàng/thanh toán).
- Sau khi nhận trả lời, AI quan sát lại màn hình rồi làm tiếp.

---

## 1. Hiện trạng đo được (code đang chạy, 2026-12-11)

Script đo: chạy `build_svg_observation` trên ảnh rồi đúng logic của `choice_handler._add_comparable_items_hint` (có nhóm → `form_options`; không có nhóm mà có món giống nhau → `pick_item`; không có gì → không hỏi).

| Màn | Kỳ vọng | Ra | Lỗi |
|---|---|---|---|
| case_02 (trà sữa: size, đá, đường, topping) | form_options | ✅ | — |
| case_07 (kết quả tìm "phở": quán + món) | pick_item | ❌ không gì | thẻ món có trong SVG (`<g data-kind="card">`) nhưng danh sách phần tử không mang thông tin thẻ |
| case_14 (bộ lọc Shopee, chip sao) | form_options | ❌ không gì | chip không có `checked` / radio, không được nhận là lựa chọn |
| n04 (danh sách quán Grab) | pick_item | ❌ form_options | nhóm rác từ chữ thường ("Series": "4.7 (4K+) - SS", "SS"); hàng quán (ảnh trái + chữ phải) không được gom thành thẻ |
| n12 (lưới sản phẩm Shopee) | pick_item | ❌ form_options | nhóm rác ("FREESHIP": "45.000d", "75.000d") |
| n05 (sắp xếp Grab) | form_options | ✅ loại, nhưng 5 nhóm rác ("KOI THẾ", "(grab icon)"…) | như trên |
| n06 (bộ lọc Grab) | form_options | ✅ | — |
| n09 (chọn size Shopee) | form_options | ✅ loại, nhưng nhóm Size lặp 3 lần | |
| n13 (Cài đặt, âm tính) | không hỏi | ✅ | — |

**5/9 đúng loại; chỉ 3/9 đúng cả nội dung.** Lỗi "mọi lựa chọn đều (selected)" đã sửa riêng (L-134).

Nguyên nhân chung: `extract_form_groups` / `find_selectable_group` / `find_comparable_items` (`flash/user_choice.py`, file 2097 dòng) viết cho cây XML — dựa vào `class` Android, `checkable`, `content_desc`, `is_ocr`, độ rộng theo `class`. Ở SVG các trường này hoặc giả lập (`class` suy từ `data_kind`) hoặc trống, nên:
- chữ thường bị coi là lựa chọn (sinh nhóm rác);
- cấu trúc thật mà SVG đã có (thẻ, chip có trạng thái, vị trí tab) không được dùng.

## 2. Nguyên tắc

1. **Lựa chọn = phần tử có trạng thái chọn được**: `radio`, `checkbox`, `switch`, hoặc khối/khung (`block`/`outline`) có `data_state` `selected` / `unselected` (chip, nút size). Chữ thường KHÔNG BAO GIỜ là một lựa chọn. → hết nhóm rác.
2. **Món để chọn = thẻ lặp lại**: ≥ 2 thẻ cùng bố cục (ảnh + tên, thường kèm giá) xếp theo cột hoặc lưới. Lấy từ nhóm thẻ của SVG, không từ `class`.
3. Không danh sách chữ, không theo app (AGENTS 2.7); chỉ `data_kind`, `data_state`, hình học, cỡ chữ.
4. Giữ nguyên schema đầu ra (`groups` / `options` / `multi_select` / `title`, danh sách món) để `choice_handler`, `form_probe`, `form_memory`, `dimmed_options` không phải đổi.
5. Code mới ở module riêng `flash/svg_choice.py` (hàm thuần; AGENTS mục 5 — `user_choice.py` đã quá 1500 dòng).

## 3. Các bước

### Bước 0 — Tính `screen_scrollable` từ SVG (làm trước, 5 tính năng phụ thuộc)
Ở SVG, `mcp/observation.py:449` luôn đặt `scrollable = None`, nên mọi chỗ kiểm `screen_scrollable is not True` đang **tắt ngầm**:
- `flash/form_probe.py:66` — cuộn thăm dò gom nhóm `form_options` (không vuốt lần nào);
- `flash/runner.py:2525` — tự cuộn kiểm hết trang trước khi nhận `completed` (quy tắc AGENTS 2.8);
- `flash/tap_guards.py:211`, `:732` — chốt hàng bị thanh đáy che;
- `flash/runner.py:799`.

Sửa gốc, không vá từng chỗ "coi None là cuộn được":
- Hàm thuần `svg_scrollable(elements, W, H, bands)` (module mới, cạnh `vision/svg_swipe.py`): `True` khi có nội dung bị **cắt ở mép dưới dải cuộn** hoặc nằm **dưới thanh ghim đáy / thanh điều hướng** (`under-nav-bar`, phần tử bị che); `False` khi màn không có dải cuộn (toàn màn là thanh cố định, hộp thoại nhỏ giữa màn); `None` khi không chắc.
- Chỗ nào cần biết chắc mà nhận `None`: vuốt thử 1 lần, so ảnh (che đồng hồ/status bar); không đổi → coi là hết trang, đổi → có nội dung ẩn.
- Đo trên 74 màn mẫu so với `scrollable` của cây XML (chỉ làm đáp án): mục tiêu không báo `False` sai ở màn cuộn được (báo sai `False` = tắt kiểm hết trang).


### Bước 1 — Đưa cấu trúc SVG ra danh sách phần tử
- `svg_observation`: gắn `data_card` (mã thẻ) cho mọi phần tử thuộc `<g data-kind="card">` (lấy từ log của `group_cards`, đã có `members`), giống cách đã truyền `data_pos`. Không đổi chuỗi SVG gửi AI.
- `group_cards` (`benchmarks/img_to_svg/card_group.py`): thêm bố cục **hàng ngang** (ảnh trái, khối chữ phải — danh sách quán n04, case_07) bên cạnh bố cục ảnh trên / chữ dưới đang có. Đo A/B toàn bộ 74 màn mẫu như L-133 (chỉ màn có danh sách được đổi).

### Bước 2 — Nhóm lựa chọn (`form_options`) từ trạng thái
`svg_form_groups(elements, W, H)`:
- Ứng viên: `radio` / `checkbox` / `switch` + `block`/`outline` có `selected`/`unselected` (và `low-contrast` = hết hàng, gắn `unavailable` như L-107).
- Nhãn: chữ trong khối, hoặc chữ cùng hàng ngay cạnh radio/checkbox.
- Gom nhóm: cùng loại điều khiển + liền nhau theo cột (danh sách radio) hoặc theo hàng/lưới (chip), khoảng cách đều; tiêu đề nhóm = dòng chữ gần nhất phía trên, cỡ chữ ≥ nhãn lựa chọn.
- `multi_select`: checkbox → nhiều; radio → một; chip đang có ≥ 2 cái `selected` → nhiều. **Chip chưa rõ** (0–1 cái đang chọn; nhìn ảnh không phân biệt được chip Size chọn-một với chip bộ lọc chọn-nhiều) → thẻ cho chọn nhiều, ghi `multi_select="unknown"`; khi áp lựa chọn, hệ thống kiểm trạng thái thật: bấm chip thứ hai làm chip thứ nhất bỏ chọn → nhóm chọn-một → báo lại người dùng ("nhóm X chỉ chọn được 1, đang giữ Y") thay vì bấm qua lại.
- Chip đang chọn (bộ chuyển `_chip_rows`): đã có cho hàng ≥ 2 chip (khác màu số đông; hàng 2 chip so với màu nền trang). **Thiếu:** nhóm nhiều hàng (đang so trong từng hàng) → so trên cả nhóm theo tiêu đề; nhóm chỉ 1 chip ("0% TRẢ GÓP") → so với màu chip chưa chọn của các nhóm khác trên cùng màn.
- Bỏ trùng: một phần tử chỉ thuộc một nhóm (sửa lặp 3 lần ở n09).

### Bước 3 — Danh sách món (`pick_item`) từ thẻ
`svg_comparable_items(elements, W, H)`:
- ≥ 2 phần tử `data_card` khác nhau, kích thước thẻ gần nhau (± 25%), thẳng cột hoặc lưới đều.
- Tên món = chữ lớn nhất / dòng đầu trong thẻ (không phải giá, không phải badge); kèm giá nếu có (chữ có số + đơn vị tiền theo hình dạng số, không danh sách tiền tệ).
- Chỉ khi màn không có nhóm lựa chọn ở Bước 2 (thứ tự quyết định như hiện tại).

### Bước 4 — Nối vào Flash, bỏ XML
- `choice_handler`, `form_probe`, `user_choice` (chỗ gọi ở 1648/1697) chuyển sang `svg_form_groups` / `svg_comparable_items`.
- Xoá các nhánh chỉ dành cho XML trong `user_choice.py` (`class` Android, `checkable`, `content_desc`, nhánh OCR+nút không nhãn 1207–1270); sửa test cũ đang dựng dữ liệu kiểu XML.
- Prompt: không đổi (thẻ hỏi giữ nguyên).

### Bước 4b — Danh sách dài (chốt 2026-12-11)
Hai loại, xử lý khác nhau:
- **Form tuỳ chọn có hạn** (size, topping, bộ lọc — vài chục lựa chọn):
  - *Gom:* cuộn thăm dò (`form_probe.py`, không tốn lượt AI) — chạy lại được nhờ Bước 0. Sửa thêm: `_svg_safe_swipe` phải theo `max_span_norm` của bước thăm dò (`mcp/action_executor.py:3401` đang lấy toạ độ SVG vuốt 60% dải, đè mất độ dài vuốt ngắn → nhảy qua nhóm / mất tiêu đề); trần `max_swipes` 6 → 10 (vẫn dừng sớm khi chạm đáy hoặc 2 lần không thấy lựa chọn mới).
  - *Áp lựa chọn sau khi người dùng trả lời* (hệ thống tự làm, không tốn lượt AI): **không** nhớ "lần vuốt thứ mấy" (vuốt không lặp lại chính xác từng pixel). Nhớ **thứ tự nhóm từ trên xuống** lúc thăm dò → biết lựa chọn cần bấm nằm trên hay dưới màn hiện tại → vuốt đúng hướng, mỗi lần vuốt so lại trên SVG mới.
  - Khớp theo cặp **(tiêu đề nhóm, nhãn)**, không chỉ nhãn: nhiều nhóm dùng chung nhãn ("Ít", "Bình thường" ở cả Đá và Đường; hai nhóm topping trùng tên). Hàng thuộc nhóm = nằm dưới tiêu đề đó và trên tiêu đề kế tiếp (L-103).
  - **Kiểm trạng thái trước khi bấm:** lựa chọn đã `checked` / `selected` đúng ý → bỏ qua (bấm vào checkbox/chip đã chọn sẽ bỏ chọn nó). Bấm xong kiểm lại (cờ SVG hoặc đo tick L-111).
  - Không tìm thấy sau khi vuốt hết theo hướng đó → giao lại cho AI kèm bộ nhớ form (`form_memory.py` đã nhắc lựa chọn còn thiếu và chặn CTA/`completed` khi chưa đủ).
- **Danh sách món mở** (quán, sản phẩm — hàng trăm, cuộn vô hạn): không cuộn gom hết. Thẻ hiện các món đang thấy + lựa chọn "Món khác: gõ tên" (đường trả lời gõ tay `custom` đã có, L-096). Khi người dùng gõ tên: AI ưu tiên ô tìm kiếm của app (nhanh, chính xác), không có ô tìm kiếm thì cuộn tìm theo nhãn, có giới hạn số lần vuốt rồi báo lại người dùng nếu không thấy.

### Bước 5 — Kiểm chứng
1. **Bộ đo 9 màn chuẩn + 6 màn âm tính** (Cài đặt n13/n15/n16, launcher n14, máy tính n20, form Danh bạ): đo **đúng loại** và **đúng nội dung** (nhóm/lựa chọn/tiêu đề/đang chọn/món) so với nhãn tay. Mục tiêu: 9/9 đúng loại, ≥ 8/9 đúng nội dung, 0 báo nhầm ở màn âm tính. Script đo đặt trong `benchmarks/` (không để ở thư mục tạm như lần trước).
2. Test đơn vị cho từng hàm thuần (danh sách phần tử dựng tay).
3. Hồi quy `mcp/ agents/ llm/` 100%; 14 ca SVG ảnh thật.
4. Bước 0: bảng đo `svg_scrollable` trên 74 màn so với XML (số báo `False` sai phải = 0).
5. Bước 4b: test đơn vị cho áp lựa chọn — nhãn trùng ở 2 nhóm, lựa chọn đã chọn sẵn không bị bấm lại, chip chọn-một bị phát hiện.
6. Máy ảo: 1 task có danh sách món, 1 task form tuỳ chọn dài phải cuộn (Claude tự trả lời thẻ hỏi trong lần chạy thử), **dừng trước bước đặt hàng**.

### Bước 6 — Tài liệu
`LOI_DA_GAP.md` (mục mới), `FLOW_DIEU_KHIEN_THIET_BI.md` (bản đồ file + nhật ký), `KE_HOACH_TOI_UU_ARTEMIS.md`, mục 12.3 của `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md`.

## 4. Rủi ro

| Rủi ro | Cách xử lý |
|---|---|
| Chip chưa chọn cái nào (case_14: mọi chip cùng màu xám) → bộ chuyển không ghi trạng thái (`_chip_rows` chỉ ghi khi có chip khác màu số đông) → không nhận là lựa chọn | Chip = khối bo góc có chữ, cao bằng nhau; gom theo **tiêu đề phía trên** (chữ đậm/to hơn), nhóm có thể chỉ 1–2 chip và nhiều hàng. Cả nhóm cùng màu = "chưa chọn cái nào" (chốt 2026-12-11). Chip đang chọn = chip khác màu số đông (viền đỏ / nền đậm hơn) — bộ chuyển đã làm, chỉ áp theo **từng hàng**: cần áp theo cả nhóm nhiều hàng |
| Mục đang chọn của **thanh điều hướng dọc** (case_14: "Đánh Giá" bên trái chữ đỏ + vạch đỏ) không có trạng thái trong SVG | Không phải lựa chọn để hỏi người dùng (là mục nhảy tới nhóm), nhưng AI cần biết đang ở mục nào: thêm luật "mục khác màu số đông trong cột chữ dọc" vào bộ chuyển (đợt sau, ngoài phạm vi thẻ hỏi) |
| Thẻ quảng cáo / banner bị coi là món | Thẻ phải cùng kích thước với ≥ 1 thẻ khác; banner rộng toàn màn bị loại |
| Đổi `group_cards` làm thay đổi SVG gửi AI | Đo A/B 74 màn, xem tận mắt mọi màn đổi (như L-133) |
| Xoá nhánh XML làm gãy test cũ | Sửa test theo dữ liệu SVG; không giữ code chết |

### Phản biện đã nhận (2026-12-11)
- Cuộn thăm dò tắt ngầm ở SVG, vuốt SVG đè `max_span_norm`, định vị theo số lần vuốt không tin được, nhãn trùng giữa nhóm, bấm lại làm bỏ chọn → đã đưa vào Bước 0, Bước 2, Bước 4b.
- Không theo: "quét từ đầu form mỗi lần" (tốn vuốt — dùng thứ tự nhóm để biết hướng); "chip chưa rõ mặc định chọn nhiều" không kèm kiểm (nhóm Size chọn-một cũng là chip — thêm kiểm sau khi bấm); "hàng 2 chip không có số đông" (bộ chuyển đã so với nền trang; chỗ hở thật là nhóm 1 chip và nhóm nhiều hàng).
- Bổ sung: `scrollable=None` còn tắt 4 tính năng khác (kiểm hết trang trước `completed`, chốt hàng bị thanh đáy che) → sửa gốc ở Bước 0.

## 5. Cần bạn chốt
1. ~~Chip không có trạng thái~~ — đã chốt: gom chip theo tiêu đề, cả nhóm cùng màu = chưa chọn; chip khác màu = đang chọn.
2. ~~Xoá nhánh XML~~ — đã chốt: xoá hẳn. Runtime chỉ dùng ảnh + SVG, gửi AI chỉ SVG; XML chỉ dùng làm đáp án khi đo.
