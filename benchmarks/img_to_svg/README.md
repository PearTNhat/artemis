
## Tên icon trong SVG: thử Qwen 35B chọn phần tử (110 ca, `report/icon_ab/index.html`)

Chỉ có ảnh, không dùng XML của điện thoại. `icon_names.py`: Dekho S ≥ 0.95 → SigLIP 2 base-patch32-256 (ONNX,
`assets/siglip2/`, thay CNN), trên ảnh cắt thật, ~0.17s mỗi màn (trung vị, CPU). `make_icon_ab_svgs.py` sinh các bản
từ cùng một lần chuyển; chạy `test_wire_llm.py --modes wire_trim`; trang tổng hợp `make_icon_ab_report.py`.

| SVG gửi 35B | Đúng /110 | Chữ /70 | Icon /40 | Token vào | Thời gian/lần (trung vị / TB) |
|---|---|---|---|---|---|
| Chưa có tên icon | 89 | 55 | 34 | 2582 | 3.58s / 4.78s |
| Có tên icon | 92 | 57 | 35 | 2624 | 2.75s / 4.88s |
| Tên icon + rút gọn (`compact_named_icons`) | 95 | 60 | 35 | 2151 | 2.77s / 3.61s |
| Gắn icon vào chữ, bản 1 (`attach_icons_to_text`) | 95 | 60 | 35 | 2136 | 2.50s / 3.22s |
| Gắn icon vào chữ, bản 2 (+ khung bấm gộp, sao đầy/rỗng, cùng khung chứa) | 94 | 59 | 35 | 2136 | 3.22s / 3.76s |

- Cùng một bản chạy hai lần (chỉ khác một dòng CSS) ra 92 và 95: dao động của model ~±3 ca. Các bản có tên icon đều
  ≥ bản chưa có tên; khác biệt giữa chúng nằm trong dao động. Lợi ích chắc chắn là token: −17% so với chưa có tên.
- Ca duy nhất bản 2 sai mà bản rút gọn đúng (emu_09) không có icon nào bị gắn trên màn đó: là dao động, không do luật gộp.
- Gắn icon vào chữ: 124 icon trên 58 màn (tab, hàng menu, ★ trước điểm đánh giá, 🚚 trước "3-5 ngày"); không gắn icon
  sau chữ, không gắn icon hành động (`ACTION_ICON`: back, close, more, like, share, checkbox, toggle...).
  `tap_boxes.json` cạnh SVG: data-i của chữ → khung gộp icon + chữ, code bấm vào tâm khung này.
