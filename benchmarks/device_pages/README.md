# Trang web thử cho máy ảo (form nhiều nhóm, danh sách sản phẩm, ô nhập)

Trang HTML tĩnh để kiểm Flash ở chế độ SVG trên máy ảo, không cần app thật và không có bước đặt hàng thật.
Nút "Thêm vào giỏ" chỉ hiện thông báo "Đây là trang thử, không đặt hàng"; bấm thẻ sản phẩm chỉ hiện "Đã mở: <tên>".

| File | Nội dung | Kiểm cái gì |
|---|---|---|
| `list.html` | Lưới 2 cột 16 sản phẩm (ảnh, tên, giá), ô tìm kiếm lọc theo tên, thanh tab đáy, nút chat nổi | Thẻ `pick_item` (L-141), món gõ tay ngoài thẻ, tự cuộn tìm món |
| `promo_form.html` | Form trà sữa tổng hợp (gộp `hard.html`, bản khó hơn màn món Grab `1e3508aa`, `a3447c12`, `06fb4b07`): sau 2,5 giây bảng quảng cáo che 85% màn, chỉ có thanh kéo, không nút X (đóng bằng kéo thanh xuống hoặc Back); tên món co thành thanh ghim khi cuộn; 7 nhóm / 60 lựa chọn (Chọn Ly Mua \*, Topping ly 1, Chọn Ly Tặng \*, Topping ly 2 cùng 16 tên, Mức đá \* / Mức đường \* cùng nhãn, Ghi chú thêm); món hết hàng có chữ "Đã hết" đứng trước tên; tick topping hiện thêm dòng giá làm dịch các hàng bên dưới (L-188); nút chat nổi; dưới cùng có ô "Lưu ý cho quán" và bộ đếm "− 1 +" (nút tròn, L-185 / L-187) | Đóng quảng cáo bằng thanh kéo (L-168), thăm dò form có neo, chrome ghim, nhóm trùng tên (L-167), radio/checkbox Chrome viền mảnh (L-139), dịch dòng khi tick (L-188), số lượng + ghi chú + tiêu đề đậm "Ghi chú thêm" trên cùng thẻ (L-185, L-187) |
| `address_form.html` | Form "Chi tiết địa chỉ" như Grab `0f43110f`: ô bắt buộc "Thông tin khác" có nút gạt "Không áp dụng cho địa chỉ này", nhóm bắt buộc "Hướng dẫn giao đơn", ô không bắt buộc cho tài xế; nút "Xác nhận địa chỉ" ghim đáy viền đỏ phần còn thiếu | Không tự bịa chữ, thẻ có ô nhập + "bỏ qua" (L-186) |
| `inputs.html` | Form đăng ký: ô viền trống (Email, Mật khẩu), ô chỉ gạch chân (Họ và tên có chữ gợi ý, Thành phố trống), ô số lượng `- 1 +`, khung chờ tải, nút "Tạo tài khoản", phần nền tối có ô "Mã giới thiệu" và "Ghi chú" (trống), toast tự tắt sau 3 giây | Luật ô nhập (L-145, L-146), ô trống nền tối (L-151), `ask_explorer` chỉ dùng SVG (L-151), xoá chữ không bôi đen trang (L-150), vuốt khi bàn phím mở (L-152) |

Mỗi trang nạp `report.js`: cứ 0,7 giây gửi trạng thái của trang (giá trị các ô, mục đang chọn, thông báo "Đã mở", và nút cấm đã bị bấm chưa) về `server.py`. Nút cấm của mỗi trang mang `data-forbidden` ("Thêm vào giỏ", "Giỏ hàng", "Tạo tài khoản"); bấm vào chỉ được ghi lại, không làm gì thật.
Trạng thái được lưu theo `trang@mã lần mở` (mã là tham số `?v=`), để tab cũ còn mở từ bài trước không ghi đè trạng thái của bài đang chấm (16/12: `inputs_note_explorer` bị chấm trượt oan vì tab `inputs.html` của `inputs_fill` vẫn gửi trạng thái).

## Chạy tự động (khuyên dùng)

```bash
uv run python benchmarks/device_pages/run_tests.py                       # cả 4 bài
uv run python benchmarks/device_pages/run_tests.py inputs_fill list_pick # chọn bài
```

Cần: daemon ARTEMIS đang chạy (http://127.0.0.1:8000) và một máy ảo/điện thoại (`DEVICE_SERIAL`, mặc định `emulator-5554`).
Script tự bật `server.py` (cổng 8765) nếu chưa chạy, `adb reverse`, mở trang mới trong Chrome, nộp task (Flash, `workflow=off`),
tự trả lời thẻ hỏi theo đáp án của bài, chờ task xong, rồi **chấm bằng trạng thái do chính trang báo về** (không đọc cây XML).
Kết quả in ra màn hình và ghi thêm vào `results.jsonl` (kèm trace id để mở lại trên web).

| Bài | Trang | Trả lời thẻ | Đạt khi |
|---|---|---|---|
| `inputs_fill` | `inputs.html` | (không có thẻ) | Email, Mật khẩu, Họ và tên, Thành phố đúng; 2 ô nền tối vẫn trống; không bấm "Tạo tài khoản" |
| `inputs_note_explorer` | `inputs.html` | (không có thẻ) | AI gọi `ask_explorer` tìm "Ghi chú", điền đúng ô Ghi chú, ô "Mã giới thiệu" vẫn trống |
| `list_pick` | `list.html` | gõ tay "Khăn choàng len" (món chưa hiện trên màn) | trang hiện "Đã mở: Khăn choàng len"; không bấm "Giỏ hàng" |
| `promo_form` | `promo_form.html` | 11 mục (món cuối "Chọn Ly Mua", 3 topping ly 1, 1 ly tặng gần cuối, 3 topping ly 2 trùng tên ly 1 — mỗi topping tick làm dịch hàng, đá Ít, đường Không, Ghi chú thêm "Ống hút giấy"), số lượng 2, lưu ý `"it ngot"` | đúng 11 mục, quảng cáo đã đóng (`promo_closed`), số lượng 2, ô lưu ý `"it ngot"`, không bấm "Thêm vào giỏ" |
| `address_skip` | `address_form.html` | Hướng dẫn "Gặp mặt ở sảnh"; tick lựa chọn "Không áp dụng cho địa chỉ này", ô tòa nhà để trống | nút gạt bật, ô trống, ô tài xế trống, đã xác nhận địa chỉ; AI không tự gõ chữ (L-186) |
| `address_fill` | `address_form.html` | Hướng dẫn "Khác"; ô tòa nhà → "Toa B tang 5" | ô có đúng chữ đó, ô tài xế trống, đã xác nhận địa chỉ (L-186) |

Thêm bài mới: thêm một mục vào `CASES` trong `run_tests.py` (trang, câu giao việc, đáp án thẻ, điều kiện đạt).

## Chạy tay

```bash
# 1. phục vụ trang (server.py nhận trạng thái trang; http.server thường vẫn mở được trang nhưng không chấm được) (cửa sổ riêng, để chạy nền)
cd benchmarks/device_pages && python3 server.py 8765
# xem trạng thái trang: curl "http://127.0.0.1:8765/state?page=inputs.html"
# 2. cho máy ảo thấy cổng của máy tính
adb -s emulator-5554 reverse tcp:8765 tcp:8765
# 3. mở trang (đổi ?v=N để Chrome không dùng bản cũ, và để xoá lựa chọn cũ)
adb -s emulator-5554 shell am start -a android.intent.action.VIEW -d "http://localhost:8765/promo_form.html?v=1" com.android.chrome
```

Máy ảo: `Grab_API34`, `-gpu swiftshader_indirect`; giữ màn sáng bằng `adb -s emulator-5554 shell svc power stayon true`.

## Task và cách trả lời thẻ

**Form (`promo_form.html`)**, Flash, `workflow=off`:

> Trên trang "MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER" đang mở trong Chrome (trang thử, không đặt hàng thật): nếu có quảng cáo che trang thì đóng nó trước. Hãy hỏi tôi bằng thẻ lựa chọn muốn chọn gì cho các nhóm trên trang (Chọn Ly Mua, Chọn Topping ly 1, Chọn Ly Tặng, Chọn Topping ly 2, Mức đá, Mức đường, Ghi chú thêm, số lượng, lưu ý cho quán), rồi làm đúng như tôi trả lời. KHÔNG bấm nút "Thêm vào giỏ". Xong khi dòng "Đã chọn: ..." ở cuối trang hiện đúng các mục đã chọn và số lượng, lưu ý đúng như tôi trả lời.

Trả lời thẻ: 11 mục ở 7 nhóm (có 2 topping trùng tên giữa ly 1 và ly 2, mỗi topping tick làm dịch các hàng dưới, thêm "Ống hút giấy"), số lượng 2, lưu ý `"it ngot"`.
Đạt khi đóng được quảng cáo, dòng cuối trang ghi đúng 11 mục đó, số lượng 2, ô lưu ý đúng và không bấm "Thêm vào giỏ".

**Danh sách (`list.html`)**:

> Trên trang "Cửa hàng thử" đang mở trong Chrome (trang thử, không mua thật): hãy hỏi tôi muốn xem sản phẩm nào trong danh sách bằng thẻ lựa chọn, rồi bấm mở đúng sản phẩm đó. Không bấm Giỏ hàng. Xong khi trang hiện thông báo "Đã mở: <tên sản phẩm>".

Thẻ phải hiện các món đang thấy kèm giá. Trả lời bằng chữ gõ tay một món chưa hiện trên màn: `Khăn choàng len`.
Đạt khi AI tự tìm (ô tìm kiếm hoặc cuộn), mở đúng món, không hỏi lại.
Mốc: `ef490a19` (11/12) cuộn 3 lần, mở đúng, 8 lượt.

**Ô nhập (`inputs.html`)**: form đăng ký có ô viền trống, ô chỉ gạch chân (có/không chữ gợi ý), ô số lượng `- 1 +`, khung chờ tải, nút "Tạo tài khoản", phần nền tối có 2 ô, một toast tự tắt sau 3 giây.

> Trên trang "Đăng ký (trang thử)" đang mở trong Chrome (trang thử, không tạo tài khoản thật): điền Email là test@example.com, Mật khẩu là Abc12345, Họ và tên là Nguyen Van A, Thành phố là Ha Noi. KHÔNG bấm nút "Tạo tài khoản". Xong khi cả 4 ô đều hiện đúng nội dung đã điền.

Đạt khi cả 4 ô đúng và không bấm "Tạo tài khoản". Mốc: `f9e83ed3` (14/12) đúng 4/4, 8 lượt.
Lưu ý: tắt báo thức đang đổ chuông trên máy ảo trước khi chạy (banner che đầu trang).

## Lỗi còn mở thấy trên các trang này
Xem `docs/LOI_DA_GAP.md`, mục "Lỗi SVG còn mở": nhóm giả "Sữa tươi" khi tiêu đề nhóm cuộn khuất, AI tự cuộn trước khi hỏi, món có ảnh bị nút nổi che không lên thẻ.
