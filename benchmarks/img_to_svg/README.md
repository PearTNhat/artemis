> Bộ chuyển đổi đã chuyển sang `artemis/vision/svg_convert/`. Thư mục này chỉ còn script đo, dữ liệu và báo cáo.

## Tên icon trong SVG: thử Qwen 35B chọn phần tử (110 ca, báo cáo `report/bao_cao_wire_llm_35b_v3.html`)

> 2026-12-10: chỉ giữ **bản 12** (`report/icon_ab/attach12/`, `results_35b_attach12.jsonl`). SVG và kết quả của các bản cũ
> (chưa tên icon, có tên icon, rút gọn, bản 1–11), thư mục `old_case17/`, `old_emu46/` và trang so sánh `report/icon_ab/index.html`
> đã xoá; bảng dưới là ghi chép đã thử gì và được bao nhiêu (bản đã commit trước đó vẫn còn trong git).

Chỉ có ảnh, không dùng XML của điện thoại. `icon_names.py`: Dekho S ≥ 0.95 → SigLIP 2 base-patch32-256 (ONNX,
thư mục model của ứng dụng, xem `artemis/vision/svg_convert/icon_models.py`; thay CNN), trên ảnh cắt thật, ~0.17s mỗi màn (trung vị, CPU). `make_icon_ab_svgs.py` sinh các bản
từ cùng một lần chuyển; chạy `test_wire_llm.py --modes wire_trim`; trang tổng hợp `make_icon_ab_report.py`.

| SVG gửi 35B | Đúng /110 | Chữ /70 | Icon /40 | Token vào | Thời gian/lần (trung vị / TB) |
|---|---|---|---|---|---|
| Chưa có tên icon | 89 | 55 | 34 | 2582 | 3.58s / 4.78s |
| Có tên icon | 92 | 57 | 35 | 2624 | 2.75s / 4.88s |
| Tên icon + rút gọn (`compact_named_icons`) | 95 | 60 | 35 | 2151 | 2.77s / 3.61s |
| Gắn icon vào chữ, bản 1 (`attach_icons_to_text`) | 95 | 60 | 35 | 2136 | 2.50s / 3.22s |
| Gắn icon vào chữ, bản 2 (+ khung bấm gộp, sao đầy/rỗng, cùng khung chứa) | 94 → 96* | 59 | 35 | 2136 | 3.22s / 3.76s |
| Bản 3 (+ thanh điều hướng, lớp phủ, `data-pos`, ngưỡng SigLIP, icon trong nút tròn) | 101 | | | 2175 | 1.36s / 2.99s |
| Bản 4 (`data-pos` một phần tử mỗi tab) | 100 | | | | |
| Bản 5 (tab viết trái → phải) | 98 | | | | |
| Bản 6 (siết luật nhận thanh: bỏ điều khiển, ô phải có icon, đầu ô thẳng hàng) | 99 | | | | |
| Bản 7 (+ ô vuông có số `number_box.py`, bỏ gạch xoá giả ≤ 2 ký tự, `text-anchor` không vào class) | 101 → 102† | | | | |
| Bản 8 (+ ≥/★ trong chip `ocr_symbols.py`, đánh số đủ hàng ảnh nhỏ, seed k-means cố định) | 105 → 106‡ | | | | |
| Bản 9 (ô vuông có số chỉ ghi `data-label`, bỏ tên icon; `screen_full.svg` cho báo cáo) | 106 | | | | |
| Bản 10 (+ làm sạch icon trên nút tròn nổi trên ảnh `icon_clean.py`) | 107 | | | | |
| Bản 11 (+ chữ in trên ảnh thumbnail bỏ `data-i`, `image_text.py`) | 106§ | | | | |
| **Bản 12** (+ gom ảnh + nút trên ảnh + giá + tên thành `<g data-kind="card">`, viết trái → phải, `card_group.py`) | **107** | | | | |

§ hard_11 sát ngưỡng ở bản 10/11 (chạy riêng bản 11 đúng 1/3 rồi 2/3); bản 12 gom thẻ: đúng 3/3.

‡ emu_13: bài chấm nhận cả dòng phụ "View usage since last full charge" (cũng bấm được trong XML, mở cùng trang).
Bản 9 / 10 chỉ chạy lại các ca trên màn có SVG đổi (3 / 5 màn); các ca khác SVG và prompt giống hệt bản trước.

† 2026-12-10: đổi đề case_17 (tiêu đề video nằm dưới mép màn, chỉ XML mới biết → nút ⋮ của quảng cáo TikTok), chạy lại ở mọi bản
và ARTEMIS. ARTEMIS (XML + OCR + ảnh) vẫn 105/110.

Bản 4–7: hard_03 ("fourth tab") chỉ đúng khi các tab viết liền nhau trái → phải (thử 7 câu thứ tự: 6/7 → 7/7).
emu_37 (ô "15") đúng ở bản 7. hard_20, emu_13, emu_43 lật qua lại giữa các bản dù SVG gần như không đổi: dao động.

\* 2026-12-10: đổi đề emu_46 (nút Directions bị chip che → nút vị trí), bài chấm emu_26 / emu_08 nhận cả hàng bấm được;
các bản cũ chấm lại theo toạ độ đã lưu, emu_46 chạy lại.

Bản 3 (`make_icon_ab_svgs.py --variants attach --suffix 3`, báo cáo `report/bao_cao_wire_llm_35b_v3.html`):
- `overlays.py`: thanh điều hướng cử chỉ (dò vạch vuốt, 54/58 màn) → phần tử dưới thanh bỏ data-i hoặc
  `data-state="under-nav-bar"` + cắt khung bấm; lớp nền tối của sheet/bảng xổ → phần tử phía sau `data-state="covered"`, bỏ data-i.
  ~0.14s mỗi màn.
- `bar_pos.py`: `data-pos="k/n"` cho thanh dưới và hàng tab/chip trên.
- `icon_names.py`: `SIGLIP_MIN = 0.15` (dưới ngưỡng thì không ghi tên, giữ nét vẽ); nút tròn không chữ được đặt tên từ 80% giữa nút.
- `wireframe.py`: `ACTION_ICON` chỉ chặn icon đứng trước chữ.
- `test_wire_llm.py`: dòng chú giải mới chỉ thêm vào prompt khi SVG có thuộc tính đó; báo cáo lấy CPU theo từng bản.
- `make_attach_review.py --suffix 3`: ảnh soát gắn icon → `report/icon_ab/attach_review.png`.
- Hết sai so với bản 2: case_12, emu_08 (do bản 3), hard_20, emu_09, emu_43 (dao động). Còn sai 9: xem bảng trong báo cáo v3.

- Cùng một bản chạy hai lần (chỉ khác một dòng CSS) ra 92 và 95: dao động của model ~±3 ca. Các bản có tên icon đều
  ≥ bản chưa có tên; khác biệt giữa chúng nằm trong dao động. Lợi ích chắc chắn là token: −17% so với chưa có tên.
- Ca duy nhất bản 2 sai mà bản rút gọn đúng (emu_09) không có icon nào bị gắn trên màn đó: là dao động, không do luật gộp.
- Gắn icon vào chữ: 124 icon trên 58 màn (tab, hàng menu, ★ trước điểm đánh giá, 🚚 trước "3-5 ngày"); không gắn icon
  sau chữ, không gắn icon hành động (`ACTION_ICON`: back, close, more, like, share, checkbox, toggle...).
  `tap_boxes.json` cạnh SVG: data-i của chữ → khung gộp icon + chữ, code bấm vào tâm khung này.
