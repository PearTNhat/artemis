# Trang web thử cho máy ảo (form nhiều nhóm, danh sách sản phẩm)

Trang HTML tĩnh để kiểm Flash ở chế độ SVG trên máy ảo, không cần app thật và không có bước đặt hàng thật.
Nút "Thêm vào giỏ" chỉ hiện thông báo "Đây là trang thử, không đặt hàng"; bấm thẻ sản phẩm chỉ hiện "Đã mở: <tên>".

| File | Nội dung | Kiểm cái gì |
|---|---|---|
| `hard.html` | Form trà sữa 7 nhóm: Kích cỡ \*, Lượng đá \*, Lượng đường \* (cùng nhãn với Lượng đá), Loại sữa, Topping (checkbox, tối đa 3), Lớp kem phủ, Ghi chú thêm (checkbox). Thanh tiêu đề ghim trên, thanh "Thêm vào giỏ" ghim đáy, nút chat nổi. Lúc mở, hàng "Ít" của Lượng đá bị thanh đáy che khoảng 50%. Dòng "Đã chọn: …" ở cuối trang cập nhật theo lựa chọn | Radio/checkbox Chrome viền mảnh (L-139), nhóm cùng nhãn, hàng bị che, cuộn gom nhóm (`form_probe`), chốt vòng lặp (L-140) |
| `list.html` | Lưới 2 cột 16 sản phẩm (ảnh, tên, giá), ô tìm kiếm lọc theo tên, thanh tab đáy, nút chat nổi | Thẻ `pick_item` (L-141), món gõ tay ngoài thẻ, tự cuộn tìm món |
| `form.html` | Form trà sữa ngắn (bản đầu, ít nhóm) | Kiểm nhanh thẻ `form_options` |

## Chạy

```bash
# 1. phục vụ trang (cửa sổ riêng, để chạy nền)
cd benchmarks/device_pages && python3 -m http.server 8765 --bind 127.0.0.1
# 2. cho máy ảo thấy cổng của máy tính
adb -s emulator-5554 reverse tcp:8765 tcp:8765
# 3. mở trang (đổi ?v=N để Chrome không dùng bản cũ, và để xoá lựa chọn cũ)
adb -s emulator-5554 shell am start -a android.intent.action.VIEW -d "http://localhost:8765/hard.html?v=1" com.android.chrome
```

Máy ảo: `Grab_API34`, `-gpu swiftshader_indirect`; giữ màn sáng bằng `adb -s emulator-5554 shell svc power stayon true`.

## Task và cách trả lời thẻ

**Form (`hard.html`)**, Flash, `workflow=off`:

> Trên trang "Trà Sữa Thử Nghiệm" đang mở trong Chrome (trang thử, không đặt hàng thật): hãy hỏi tôi bằng thẻ lựa chọn muốn chọn gì cho các nhóm trên trang (Kích cỡ, Lượng đá, Lượng đường, Loại sữa, Topping, Lớp kem phủ, Ghi chú thêm), rồi chọn đúng các mục tôi trả lời. KHÔNG bấm nút "Thêm vào giỏ". Xong khi dòng "Đã chọn: ..." ở cuối trang hiện đúng các mục đã chọn.

Trả lời thẻ: Size M, Đá "Ít" (hàng bị che), Đường "Ít", Sữa yến mạch, 2 topping, Kem "Ít", Ống hút giấy.
Đạt khi dòng cuối trang ghi đúng các mục đó và không bấm "Thêm vào giỏ".
Mốc: `f350dfdd` (11/12) đúng 8/8 mục, 28 lượt.

**Danh sách (`list.html`)**:

> Trên trang "Cửa hàng thử" đang mở trong Chrome (trang thử, không mua thật): hãy hỏi tôi muốn xem sản phẩm nào trong danh sách bằng thẻ lựa chọn, rồi bấm mở đúng sản phẩm đó. Không bấm Giỏ hàng. Xong khi trang hiện thông báo "Đã mở: <tên sản phẩm>".

Thẻ phải hiện các món đang thấy kèm giá. Trả lời bằng chữ gõ tay một món chưa hiện trên màn: `Khăn choàng len`.
Đạt khi AI tự tìm (ô tìm kiếm hoặc cuộn), mở đúng món, không hỏi lại.
Mốc: `ef490a19` (11/12) cuộn 3 lần, mở đúng, 8 lượt.

**Ô nhập (`inputs.html`)**: form đăng ký có ô viền trống, ô chỉ gạch chân (có/không chữ gợi ý), ô số lượng `- 1 +`, khung chờ tải, nút "Tạo tài khoản", phần nền tối có 2 ô, một toast cố định.

> Trên trang "Đăng ký (trang thử)" đang mở trong Chrome (trang thử, không tạo tài khoản thật): điền Email là test@example.com, Mật khẩu là Abc12345, Họ và tên là Nguyen Van A, Thành phố là Ha Noi. KHÔNG bấm nút "Tạo tài khoản". Xong khi cả 4 ô đều hiện đúng nội dung đã điền.

Đạt khi cả 4 ô đúng và không bấm "Tạo tài khoản". Mốc: `f9e83ed3` (14/12) đúng 4/4, 8 lượt.
Lưu ý: tắt báo thức đang đổ chuông trên máy ảo trước khi chạy (banner che đầu trang).

## Lỗi còn mở thấy trên các trang này
Xem `docs/LOI_DA_GAP.md`, mục "Lỗi SVG còn mở": nhóm giả "Sữa tươi" khi tiêu đề nhóm cuộn khuất, AI tự cuộn trước khi hỏi, món có ảnh bị nút nổi che không lên thẻ.
