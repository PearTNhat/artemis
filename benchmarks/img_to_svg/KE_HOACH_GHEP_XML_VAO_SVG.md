# Kế hoạch: ghép XML (cây UI Android) vào SVG

Ngày lập: 2026-12-09. Trạng thái: **chưa làm**.

## 1. Mục tiêu

Qwen 35B chọn phần tử cần bấm bằng cách đọc **một** SVG. Khi có XML (cây UI Android), dùng nó để SVG chính xác hơn:
tên icon chắc chắn, biết ô nhập, trạng thái chọn / tắt, chỗ bấm được. Khi không có XML (web, game, Flutter,
WebView, canvas), SVG vẫn tạo như hiện tại, chỉ từ ảnh (OCR + OpenCV + nhận icon Dekho / CNN).

Sếp đã xác nhận (2026-12-09): phần icon dùng model nhận icon, không dùng prompt cho model nhỏ; được dùng XML.

## 2. Nguyên tắc

1. **SVG là "cái nhìn thấy".** XML chỉ bổ sung thông tin cho phần tử **đã có trong SVG**. Phần tử XML bị che hoặc
   không hiện (ví dụ "Directions" bị khung "See where you are" che ở emu_46) **không** được thêm vào SVG.
2. **Một đầu vào duy nhất cho 35B**: ghép vào SVG, không gửi XML riêng.
3. **Ghi rõ nguồn**, để 35B biết mức tin cậy:
   - `data-label` = từ XML (app tự khai, tin được);
   - `data-icon` = model nhận icon đoán (Dekho / CNN);
   - `data-shape` = luật hình học.
4. **Không có XML thì bỏ qua bước ghép**, không lỗi, kết quả giống hệt hiện tại.
5. **Không hardcode chữ riêng của app nào** (AGENTS.md mục 2.7). Chỉ dùng thuộc tính chuẩn của Accessibility.
6. Mọi xử lý cây XML đi qua `flatten_hierarchy` (AGENTS.md mục 2.5): cây có thể phẳng hoặc lồng `children`.

## 3. Ghép phần tử XML với phần tử SVG

1. Làm phẳng cây XML, bỏ node của `com.android.systemui` (thanh trạng thái, thanh điều hướng hệ thống).
2. Quy đổi toạ độ XML (pixel màn hình) về pixel ảnh: `kx = img_w / screen_w`, `ky = img_h / screen_h`.
   Kích thước màn hình lấy từ node gốc, hoặc từ `wm size` nếu có.
3. Với mỗi phần tử SVG có `data-i`, tìm node XML khớp nhất:
   - ưu tiên node **nhỏ nhất** có khung chứa tâm phần tử SVG và IoU >= 0.3;
   - chữ: node có `text` gần giống chữ OCR (SequenceMatcher >= 0.75) thì được cộng điểm;
   - icon: node `clickable` hoặc có `content-desc` bao quanh icon (khung icon nằm trong node, node <= 3 lần khung).
4. Một node XML chỉ gán cho một phần tử SVG chính. Ngoại lệ: hàng / thẻ bấm được bao nhiều phần tử, ghi thành nhóm.
5. Node XML không khớp phần tử SVG nào thì **bỏ**, vì bị che hoặc không hiện.

## 4. Thông tin lấy từ XML

| XML | Ghi vào SVG | Ghi chú |
|---|---|---|
| `content-desc` (icon, ảnh, nút không chữ) | `data-label="Add alarm"` | Bỏ nhãn chung chung: rỗng, trùng tên class ("Button", "ImageView") |
| `text` | Không ghi đè chữ OCR; nếu OCR khác nhiều thì thêm `data-xml-text` | Giúp sửa lỗi OCR (ví dụ emu_37 "15" tab) |
| `editable="true"` hoặc class `*EditText` | `data-kind="input"`, `hint` -> `data-label` | Ô nhập (ca grab_08 chỉ là đường kẻ xám) |
| `checkable` + `checked` | `data-state="checked"` / `"unchecked"` | Nút gạt, checkbox, radio |
| `selected="true"` | `data-state="selected"` | Tab đang chọn |
| `enabled="false"` | `data-state="disabled"` | Nút mờ, không bấm được |
| `clickable` / `long-clickable` | `data-clickable="1"` | Phần tử SVG nằm trong node bấm được |
| `scrollable="true"` | `data-scroll="1"` trên vùng chứa | Còn nội dung cần cuộn (form dài, AGENTS.md 2.8) |
| `password="true"` | `data-kind="input"` + `data-password="1"` | |
| `error` (nếu có) | `data-error="..."` | Lỗi form |

**Thứ tự đặt tên icon:** `data-label` từ XML -> Dekho (>= 0.95) -> CNN (>= 0.5) -> luật hình học.
Có `data-label` từ XML thì vẫn giữ `data-icon` (nếu có), để đo độ khớp giữa model và XML.

## 5. Kiểm tra trước khi bấm

- Có XML: dùng `compare_xml_hierarchy` có sẵn trong ARTEMIS (vài ms, không cần OCR lại).
  Kiểm tra node đích vẫn còn, cùng `text` / `content-desc` / `resource-id`, khung gần trùng; ngữ cảnh như `svg_recheck`.
- Không có XML, hoặc XML rỗng (WebView, canvas): dùng `svg_recheck.py` (so SVG A với SVG B).
- Kết quả hiện tại của `svg_recheck` (chế độ chặn mọi ngữ cảnh đổi): màn đổi khác app 117/118 chặn đúng,
  cùng app 70/73, trace thật 189/203. Xem `click_verify/README.md`.

## 6. Các file dự kiến

| File | Việc |
|---|---|
| `benchmarks/img_to_svg/xml_merge.py` (mới) | `merge_xml(els, ui_tree, img_size) -> els`: ghép, đặt thuộc tính |
| `benchmarks/img_to_svg/img_to_svg.py` | `convert(..., ui_tree=None)`: gọi `merge_xml` sau `_renumber`, trước `name_icons` (icon đã có `content-desc` thì không cần chạy Dekho) |
| `benchmarks/img_to_svg/wireframe.py`, `to_svg` | Ghi `data-clickable`, `data-scroll`, `data-password`, `data-error`, `data-xml-text` |
| `benchmarks/img_to_svg/svg_recheck.py` | Thêm nhánh dùng XML khi có |
| `benchmarks/click_verify/...` | Thêm nguồn `named+xml` để đo |

## 7. Đo để biết có đáng không

1. **Độ khớp ghép:** trên 42 màn của bộ test, tỉ lệ phần tử SVG nhận được node XML đúng (kiểm tay 50 mẫu),
   số node bị bỏ vì không khớp (phải là phần tử bị che / ẩn).
2. **Qwen 35B chọn phần tử** (server 192.168.1.70:18080, khoá qua biến môi trường `SVG_API_KEY`):
   cùng 110 bài `payload_grounding`, so 3 bản: SVG gốc / SVG + icon (hiện tại) / SVG + icon + XML.
   Mốc hiện có: 35B với SVG làm giàu, không XML, khoảng 92%.
3. **Kiểm tra trước khi bấm:** `recheck_bench.py` chạy cả nhánh XML và nhánh SVG, so số ca lọt / chặn oan và thời gian.
4. **Hồi quy:** SVG không có XML phải giống hệt hiện tại (so chuỗi SVG trên 42 màn).

**Đạt** nếu: 35B chọn đúng tăng rõ (McNemar p < 0.05) và không có màn nào hỏng khi thiếu XML.

## 8. Rủi ro

- Nhiều app không có `content-desc` cho icon, hoặc ghi chung chung: vẫn cần Dekho / CNN.
- XML có thể cũ hơn ảnh vài trăm ms (chụp không cùng lúc): chỉ ghép khi node khớp vị trí, không tin node lệch.
- Node bao lớn (cả hàng bấm được) dễ gán nhầm `content-desc` của hàng cho icon con: ưu tiên node nhỏ nhất.
- Chữ XML khác chữ trên màn (ví dụ text bị cắt "..."): không ghi đè chữ OCR, chỉ thêm `data-xml-text`.
