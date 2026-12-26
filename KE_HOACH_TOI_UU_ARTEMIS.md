# KẾ HOẠCH TỐI ƯU ARTEMIS (MOBILE AUTOMATION AGENT) — BẢN 3

> **Mục tiêu:** Giảm số lượt gọi AI và thời gian tác vụ trên **MỌI APP ANDROID**, bằng tín hiệu đọc từ màn hình, tuyệt đối không dùng luật riêng cho từng app.
> - Tuyệt đối không hardcode hay tối ưu cục bộ thiên vị cho bất kỳ ứng dụng đơn lẻ nào (Grab, Cờ vua, Shopee, v.v. chỉ là benchmark đo đạc thực nghiệm).
> - Giảm thời gian tác vụ từ ~232s xuống ~70–85s, giảm số lượt AI từ 23 lượt xuống 9–11 lượt trên tác vụ phức tạp; giảm từ 2 lượt xuống 1 lượt/thao tác trên các tương tác lặp lại.
>
> **Thay đổi lớn nhất của Bản 3:** Thêm **Trụ cột G — "AI giao việc, thiết bị tự chờ và kiểm tra"**, thay cho cách AI cầm tay chỉ việc từng bước.

---

## LỊCH SỬ PHIÊN BẢN (VERSION CHANGELOG)

- **L-351 (26/12/2026).** Tấm khuyến mãi không X, không thanh kéo: bấm ra ngoài, không được thì AI bấm nút duy nhất trên tấm (0/6 → 6/6).
- **L-350 (26/12/2026).** Hộp thoại app xin đồng ý được hỏi người dùng như hộp thoại quyền; AI không gõ chữ xuống trang nằm dưới quảng cáo.
- **L-349 (26/12/2026).** Dấu X của quảng cáo được ghi vào SVG; khung bảng chỉ vẽ khi đã xác nhận là quảng cáo mà chưa tắt được. AI tự tắt đúng 6/30 → 24/30.
- **L-348 (26/12/2026).** Tắt quảng cáo: tìm dấu X theo hình trên ảnh, không có X thì bấm chỗ trống bên cạnh. Đã tự tắt một popup thật trên điện thoại.
- **L-346, L-347 (26/12/2026).** Thẻ chọn món không còn hiện món đọc dở. Popup quảng cáo không có thanh kéo được nhận ra và tự đóng. Sửa hai lỗi do L-342/L-343 gây ra (bỏ sót món còn hàng, "Để AI tự chọn" lan sang danh sách khác). `scripts/ai_cases.py` + `tests/fixtures/ai_cases/turns.json`: phát lại các lượt AI từng làm sai, so cách cũ với cách mới, có ca đối chứng.
- **L-340 → L-345 (26/12/2026).** Form: nhóm của một hàng lấy từ bản đồ form thay vì đoán lại trên từng màn, nên tick đủ khi trang mọc thêm dòng, không chặn nhầm, không hỏi lại; món hết hàng không chọn được. Danh sách: đủ giá, tên không cụt, "Để AI tự chọn" được giữ. Bảng quảng cáo: hệ thống tự kéo xuống.
- **L-334 → L-339 (25/12/2026).** Form: nhận ô có dấu `*`, một chỗ hỏi chung "form còn thiếu gì" trước nút đáy và "Đi tiếp", đọc được ghi chú một chữ cái. Bộ đo: chấm đúng khi bỏ tick, so sánh trước/sau đếm đúng, màn đã lưu tìm theo lượt.
- **L-332, L-333 (25/12/2026).** Thẻ chọn ghi đúng tên từng mục như app và hiện tag đặt trước tên (QC, Mall…); tick xong thì tự cuộn xem hàng bị khuất, bớt 2 lượt AI.
- **L-331 (25/12/2026).** Chốt "bấm nhầm tên" xét cả thẻ, tiêu đề và icon: ca có đáp án 39 → 47/47, lựa chọn bên cạnh bị chặn 816 → 1273/1280, không chặn thêm cú đúng nào.
- **L-328 đến L-330 (25/12/2026).** Thẻ quán hiện đủ phí và số phút; nền nhạt màu không còn làm chặn nút; chưa thấy nút cuối thì không nhận là xong. Đo trên 46 màn danh sách, 629 vùng ảnh, 12 lần hỏi lại AI.
- **L-327 (25/12/2026).** Mọi thao tác đều có kết quả trong log; chạy lại chốt trên cú bấm cũ kèm 47 ca có đáp án; chấm form theo tick đọc lại; cửa sổ "Chi tiết" cho từng step.
- **L-326 (25/12/2026).** Nhận đủ giá cũ bị gạch và gạch ngang trên thẻ; log AI bật mặc định.
- **L-320 đến L-325 (25/12/2026).** Gợi ý tìm kiếm không tự thêm hãng; món trùng tên quán không bị mất; bảng quảng cáo không thành thẻ chọn; mục nào cũng đủ giá, sao, phút; câu báo dễ hiểu; phát lại đúng lượt AI đã chạy và ghi mốc từng bước.
- **L-312 đến L-319 (25/12/2026).** Điểm viết theo pixel được đổi thang; nhóm chưa đủ số món thì được hỏi tiếp; thẻ và máy chủ dùng chung danh sách mục bắt buộc; note của AI hiện thành khung riêng trên giao diện; số trong tên món phải khớp; "Màn không đổi" do hệ thống báo.
- **L-309 đến L-311 (25/12/2026).** Bước kiểm an toàn đổi key khi Gemini treo; thẻ món hiện đúng tên và giá, AI chỉ xem một món mẫu; thẻ form giữ dấu * bắt buộc, ô nhập nằm cạnh công tắc của nó.
- **L-304 đến L-308 (24/12/2026).** Nhóm có tiêu đề 2 chữ cái không còn nhập vào nhóm trên; mở danh sách quán giữa dải món vẫn ra quán. Số tiền có biểu tượng đứng trước đọc đúng; nhận ra trang đang tải có thanh mảnh; ô ghi chú có sẵn chữ hiện trên thẻ.
- **L-303 (24/12/2026).** Danh sách món, quán, sản phẩm đọc theo kiểu chữ lặp lại thay vì theo ảnh; ghép các màn theo vị trí đo trên ảnh; thẻ có giá, điểm, phút giao. Đo trên máy thật với Grab, Shopee, Lazada, Tiki.
- **L-299 đến L-302 (24/12/2026).** Form nhiều nhóm giống nhau được tick theo vị trí đo trên ảnh; thẻ có giá cộng thêm, tên nhóm hai dòng đầy đủ, mục app chọn sẵn được tick và bỏ tick được. Chạy máy thật trên 6 form của 4 quán.
- **L-297 (24/12/2026).** Vị trí các màn của form đo trên ảnh thay vì suy từ chữ OCR, chữ đọc sai không còn làm thừa hay thiếu nhóm.
- **L-295, L-296 (24/12/2026).** Flash dùng chung kết quả ghép màn giữa thẻ form và bước lập quãng cuộn. Đoạn mất neo có hệ toạ độ riêng.

### 📌 Bản 3.42 (Chính sách chốt và tiến triển form, L-225, 2026-12-21)

- **L-292** (24/12): ký hiệu ($, @, ★) và chữ lạ không còn bị đọc thành chữ bịa; chữ không đọc được ghi "(unread text)", ô vẫn bấm được. Chưa chạy trên máy thật.
- **L-288 … L-291** (24/12, run 36ef56da): tên món có chữ Hán không còn bị đọc bịa, lựa chọn và món không lặp trên thẻ; giá thêm giữ đúng dấu "+"; trang cuộn dùng lại chữ đã đọc nhiều hơn (37% → 63% số dòng); tự tick không cuộn qua lại vô ích. Chưa chạy trên máy thật.
- **L-287** (24/12): Gemini treo quá 30 giây thì chuyển ngay sang key khác, thử hết mọi key rồi mới tạm dừng, không khoá key chậm; trước đây gọi lại cùng key tới khi tác vụ chết ở 180 giây. Test nhanh: 2203 đạt, 0 đỏ. Chưa chạy trên máy thật.
- **L-284 … L-286** (24/12, sửa theo review L-276…L-283): câu trả lời về quyền gắn với đúng một hộp thoại, nhận ra bằng ảnh phần câu hỏi; "Tôi tự thao tác" thì AI không bấm được; mất ảnh khi tick thì đọc lại màn, tick thừa thì báo AI; cảnh báo số đọc khác đến AI ở mọi đường gõ. Test nhanh: 2187 đạt, 0 đỏ. Chưa chạy trên máy thật.
- **L-276 … L-283** (24/12, run 758919ec): không tick nhầm khi trang nhảy; đọc lại đúng ô đã gõ và đưa AI màn mới nhất; hỏi quyền một lần rồi tự bấm; không chờ trang đã đứng yên; tên món, nhóm form, lời giải thích trên giao diện, bớt một lần dò cuối trang. Chưa chạy trên máy thật.
- **Đọc màn nhanh hơn** (24/12): đọc các dòng chữ song song, dò lớp nền mờ bằng phép tính mảng, loại sớm ứng viên nút nổi. 12 cặp màn thật, máy rảnh, trung bình: màn mới 2,64 → 2,16 s, màn kế tiếp 1,98 → 1,66 s. 125 màn, 146 lần đọc: SVG, phần tử và điểm bấm không đổi. Chưa đo trên điện thoại thật.
- **L-275** Bộ đọc ảnh → SVG chuyển từ `benchmarks/` vào gói `artemis/vision/svg_convert`; thiếu model đặt tên icon không còn làm hỏng việc đọc màn.
- **L-271** Bàn phím che form: đóng bàn phím, xem cả form rồi mới cho bấm nút xác nhận; còn lựa chọn chưa hỏi thì hiện thẻ.
- **L-274** Mỗi bước hiện thời gian từng phần: AI, thao tác, chờ màn, chụp, đọc màn, chờ người dùng, khác.
- **L-273** Đường chụp JPEG nhanh qua Wi-Fi (L-267) chưa từng chạy vì gọi sai trong lớp bọc; đã nối lại. Chưa đo trên máy thật.
- **L-272** AI trỏ vào ô không tên nhưng mô tả đúng một mục khác: hệ thống bấm luôn mục đó. Giao diện hiện mỗi lần hệ thống chặn, sửa đích hoặc làm thay AI.
- **L-270** Ghi chú / số lượng khuất màn thì tự cuộn tới rồi gõ; "Cho bấm lần này" chỉ có hiệu lực trên đúng màn đã hỏi.
- **L-269** Sau khi chờ người dùng trả lời, hệ thống xem lại màn rồi mới tự thao tác; lựa chọn chưa rõ tick được tự kiểm lại trước khi hỏi, thẻ chọn được nhiều mục.
- **L-268** Lựa chọn đã bấm mà chưa thấy tick không còn được báo là "đã áp dụng", hỏi người dùng trước khi gửi form; siết ngoại lệ chữ gợi ý động. Công cụ đo ngoài máy: `scripts/score_runs.py` (chấm run), `scripts/replay_turn.py` (so prompt cũ/mới trên lượt đã ghi).
- **L-267** Chụp qua Wi-Fi bằng JPEG của app hỗ trợ: 3,3 s → 0,5 s mỗi ảnh.
- **L-266** Không báo thất bại khi nút cuối đã hiện; mở đúng món khi thẻ nằm dưới thanh ghim; đọc lại màn sau khi gõ ghi chú lỗi; ô tìm kiếm đổi chữ gợi ý vẫn bấm được.
- **L-265** Thẻ chọn món hiện ngay khi danh sách món có trên màn, không chờ thao tác của AI; câu chung chung không phải lựa chọn; tự cuộn không bỏ sót món.
- **L-264** Đo vuốt trên máy thật: trang chạy đúng theo ngón tay (93–98%, trước đó có trang chỉ 50%), trang đã cuộn không còn bị coi là đứng yên.
- **L-263** Mọi cú vuốt trang dọc giữ lại dòng của màn trước và không đặt tay lên nút nổi; lựa chọn ở danh sách trước không còn chặn thẻ của danh sách sau.
- **L-262** Nhận popup tối trên app nền tối bằng cách so với màn trước: phần phía sau tối đi cùng một tỉ lệ thì không bấm được.
- **L-261** Báo xong khi đang ở danh sách chưa ai chọn thì hiện thẻ chọn món; phần nằm sau popup không bấm được; cú vuốt kiểm tra của hệ thống không trôi; dấu "+" không thấy ảnh vẫn phải hỏi.
- **L-260** Cú bấm của hệ thống vào chung bộ nhớ đường đi; hệ thống không tự mở lại đường đã quay về; quyền "Đi tiếp" chỉ thuộc đúng form; có bộ test chuỗi nhiều màn chạy đủ chốt.
- **L-259** Trang của mục đã mở không bị mở lại; app báo lỗi form sau cú bấm của hệ thống thì hỏi đúng ô đó; thẻ chỉ còn phần chưa trả lời; dừng vuốt khi hết trang.
- **L-258** Yêu cầu đã chỉ rõ mục thì chỉ mở đúng mục đó, kèm bằng chứng trên màn; khớp nhiều mục thì không tự cho qua.
- **L-257** Mục trùng tên được nhận bằng cả thẻ: mở đúng chi nhánh, không mất mục chỉ khác giá, chặn AI bấm sang mục cùng tên.
- **L-256** Chuỗi bấm kiểm lại màn trước mỗi cú khi có luật cấm; chữ của thẻ chỉ gõ vào đúng form; hàng trong danh sách nhận theo thẻ, không theo một dòng chữ.
- **L-255** "Đi tiếp" đọc lại màn và qua mọi chốt trước khi bấm; tên trong danh sách nhận theo kiểu chữ, chưa chắc thì hỏi AI; ô nhập trên thẻ do hệ thống gõ.
- **L-254** Danh sách cần chọn: câu hỏi riêng cho AI, hệ thống tự mở thẻ, bấm lại không qua được chốt; "+" chưa rõ tên món không được bấm; Gemini chậm thì gọi song song lần hai.
- **L-253** Gửi trống thẻ form: chỉ giữ nhóm chắc chắn bắt buộc, nút đáy không bị chặn vì nhóm người dùng đã bỏ qua.
- **L-252** Review L-251: gọi Gemini song song chỉ khoá đúng khoá đã gửi lỗi, thẻ báo nhóm bắt buộc còn trống khi chọn một phần, ô khác cùng chữ không xác nhận nhầm việc gõ. Đo cú vuốt mới trên máy ảo. Hồi quy 1.850 pass.
- **L-251** Run `1a916c5c`: nhận ô nhập có con trỏ, ô và công tắc là một lựa chọn, bỏ các dòng "không điền", gõ "xem thêm" tự cuộn, cú vuốt của AI trên danh sách không trôi, không bảo AI gõ lại chữ đã gõ, báo cáo nêu nguyên nhân nút cuối bị mờ. Hồi quy 1.841 pass.
- **L-250** Review L-248/L-249: bấm toạ độ phải trúng nút quyền đã chọn, nút cuối phải là nút thật, "Xem thêm" tự cuộn rồi hiện lại thẻ, đổi ý hỏi trước khi mở quán với ba lựa chọn. 19 ca mới, hồi quy 1.819 pass.
- **L-248, L-249** Review L-245..L-247: điểm dừng ba trạng thái, topping không bao giờ tự qua, giỏ tính theo số trên thanh, đổi ý không để hai yêu cầu trái nhau, hệ thống tự hiện thẻ form và thẻ quyền; nhớ danh sách qua nhiều màn và cuộn lại. Hồi quy 1.794 pass.
- **L-245, L-246, L-247** Run `ea1d0137`, `a082a63b`: không kiểm được điểm dừng thì hỏi người dùng; lựa chọn mới nhất thay lựa chọn cũ trên mọi thẻ; món, topping và giỏ cũ phải do người dùng quyết. 27 test mới, hồi quy 1.767 pass.
- **L-244** Review L-243: chỉ ghi đè khi ô đọc y như trước lúc hỏi, sửa dấu được gõ thật, không gõ sang trang khác, chữ đã dùng không điền lại cho món sau, ô để trống hết hiệu lực khi rời form. 14 test mới, hồi quy 1.740 pass.
- **L-243** Review L-242: câu trả lời của thẻ bị xoá khi rời form, `same_form` chặt hơn, giữ chữ người dùng vừa sửa trên máy, thẻ có "Giữ nguyên, không điền", hỏi lại lần nhập sai thứ hai, so ghi chú nhiều dòng. Hồi quy 1.726 pass. Thêm `scripts/test_fast.py`: bộ hồi quy từ 147 giây còn 52 giây.
- **L-242** Review L-235..L-237: chữ chỉ gõ vào đúng form, chữ bị từ chối hỏi lại, không gõ trên màn cũ, ô để trống bị gõ lặp thì hỏi 1 lần, lời chặn không nêu ô khác. 6 test mới, hồi quy 1.703 pass.
- **L-241** Trace lưu đúng cây UI cho từng ảnh (`post_ui_tree`); trước đây ảnh trước mang SVG của màn sau ở ~95% cặp trên 5 session. 3 test mới.
- **L-240** Nhãn quảng cáo đọc thành icon nhỏ được nhận là nhãn trước tên quán: dòng "Xem tất cả 13 quán" không còn thành ứng viên. 42 màn `pick_item` thật: 1 đổi (đúng), 41 không đổi. 4 test mới, hồi quy 1.695 pass.
- **L-238** Neo cuộn bỏ cặp tiêu đề ↔ chip ghim (chữ ↔ khung, bề rộng khác) ở bước chọn neo dùng chung. Đối chứng 886 cặp form probe cũ: không đổi. 4 test mới (1 cặp ảnh thật), hồi quy 1.691 pass.
- **L-237** Lời chặn gõ chữ nêu đúng ô đang gõ, tính cả ô ghi chú để trống, bỏ "đi tiếp" khi ô đang lỗi. 5 test mới, hồi quy 1.687 pass.
- **L-236** Chữ bịa gõ lại vào cùng một ô: lần 2 hệ thống hỏi người dùng, không gọi judge lại, không bao giờ cho qua. 6 test mới, hồi quy 1.682 pass. Chưa chạy lại máy thật.
- **L-235** Lỗi form mới dưới ô ghi chú của thẻ vừa trả lời: hệ thống tự hỏi người dùng đúng ô, tự gõ, không qua AI (trace `f8fa4fee`, 7 lượt AI gõ chữ bịa). P0.1b mở rộng sang ô nhập thường (một ô duy nhất bị báo lỗi). 26 test mới, hồi quy 1.676 pass, 5 skip. Chưa chạy lại máy thật.
- **L-234** Đối chiếu các lần đổi trạng thái theo thứ tự và đích cuối với PHẢI LÀM. Ghép trùng tên thận trọng, đọc lại một lần nếu màn trống sau khi bấm. 17 test control, gồm 7 test mới. Hồi quy 1.654 pass, 1 skip do thiếu jetski cũ.
- **L-233** Báo xong theo trạng thái control: màn cuối quyết định, ngoài màn chỉ trạng thái cuối; control trùng tên ghép theo vị trí. Hồi quy 1.642 pass. Chưa chạy lại máy ảo.
- **L-232** Kết quả cú bấm nêu trạng thái control trước → sau, trang trống báo đang tải, trạng thái đã đạt được tính là bằng chứng báo xong. Hồi quy 1.643 pass, 1 skip.
- **L-231** Chốt lựa chọn người dùng và chốt bấm lệch dùng `tap_targets`. Hồi quy 1.637 pass, 1 skip.
- **L-230** Toạ độ xét theo phần tử dưới điểm, policy dùng `tap_targets`, chốt form chỉ đếm khi hệ thống không tự tick được. Hồi quy 1.635 pass, 1 skip.
- **L-229** Bộ phân giải mục tiêu bấm dùng chung (`tap_targets.py`), chuỗi có nút đáy giữ mức nút đáy, toạ độ qua chốt nhóm, trần không tính lần hệ thống tự tick. Hồi quy 1.632 pass, 1 skip.
- **L-228** Chuỗi bấm xét mọi mục tiêu (bảo vệ thắng suy đoán), nút đáy nhận cả `targets`, trần chặn theo từng tập lựa chọn. Hồi quy 1.628 pass, 1 skip.
- **L-227** Bỏ bộ nhớ chặn riêng của ba chốt suy đoán, chỉ `guard_policy` quyết; lựa chọn người dùng chưa từng bấm vẫn được giữ ở nút đáy tới trần. Hồi quy 1.625 pass, 1 skip.
- **L-226** So màn bằng `exact`/`sure`, so nhãn và khoảng cách tâm thay cho ô lưới. Tách bộ đếm bấm nút và báo xong. Thêm 6 ca, gồm một ca qua runner thật với executor mô phỏng.

- Ba chốt suy đoán dùng chung một lần tạm dừng cho mỗi thao tác trên cùng trạng thái. Kết quả thao tác ghi `guard_advice` khi chuyển sang nhắc. Kiểm tra báo hoàn thành và các chốt bảo vệ vẫn chạy riêng.
- Ghi chú so trong ô, bảo toàn chữ số. Nút đáy cần bằng chứng nhãn đậm. Đếm cuộn theo trang. Pha tự áp bàn giao sau 30 giây không tiến triển hoặc 600 giây mỗi lượt.
- Hồi quy 1.618 pass, 1 skip do thiếu gói cũ `jetski`. Thêm 5 test và ảnh thật bước 80.

### 📌 Bản 3.41 (Mở app sạch + nhớ đường đi / ngõ cụt, chế độ chỉ ghi log — 2026-12-21)
- **L-223 (21/12/2026)** Ghi quyết định đầu lượt trước guard. Phân biệt cảnh báo thật và dự kiến bằng `delivered`. Giữ giá trị giờ khi thiếu dấu hiệu timer hoặc thanh trạng thái. Chỉ chặn khi nhận diện được hàng. Thêm 4 test hồi quy.
- **Vấn đề (Grab `22d349df`, L-222):** run mở ra ở trang quán của run trước, rồi đi vòng "Giao hàng → hộp thoại → quay lại" 4 lần. `loop_guard` không bắt được vì cách quay về đổi giữa các vòng.
- **Giải pháp:**
  - `fresh_start.py` đổi lần launch đầu của run thành `restart` (force-stop + launch).
  - `navigation_memory.py` nhớ đường theo màn xuất phát + thao tác đầu tiên, so màn ở 3 mức `exact` / `sure` / `near`.
  - `dead_end_guard.py` có các chế độ `shadow` / `warn` / `block`. Mặc định là `shadow` (chỉ ghi `dead_end.jsonl`).
- **Kiểm chứng:** 7 test mới; hồi quy 1597 passed. Chạy lại offline 146 run / 1310 thao tác: chặn 1 lần (đúng); nhắc 9 lần trên 5 run, 8 đúng và 1 thừa (`020d63ce`, mục tiêu là quay về tab cũ); run form `900accb5` không bị đụng. Chưa chạy máy thật. Bước tiếp theo: chạy vài run thật ở `shadow`, rồi bật `warn`, sau đó `block`.

### 📌 Bản 3.40 ("Đi tiếp" là đi tiếp: hệ thống tự bấm, không hỏi lại, đếm từ chối theo màn — 2026-12-21)
- **Vấn đề (Grab `900accb5`, L-221):** người dùng chọn "Đi tiếp" mà AI vẫn báo xong thêm 2 lần, chốt cam kết hỏi lại cùng nút, và bộ đếm từ chối báo xong cộng dồn từ màn giỏ hàng làm run kết thúc failed ngay ở màn địa chỉ, trước điểm dừng.
- **Giải pháp:** `stop_point_guard._tap_go_on` để hệ thống tự bấm nút kế tiếp sau "Đi tiếp" (khi form không còn mục thiếu). `commitment_gate._go_on_approved` bỏ thẻ `unsure` thứ hai cho đúng nút đó. `_completion_check_refusals` đặt lại khi sang màn mới.
- **Kiểm chứng:** 4 test mới (có test chụp lại màn sau cú bấm của hệ thống); hồi quy 1590 passed, 1 skipped. Chưa chạy lại trên máy thật.

### 📌 Bản 3.39 (Lỗi form: ô nhập nhiều dòng, báo lỗi sau cú bấm, chốt nút đáy & thẻ có ô nhập — 2026-12-21)
- **Vấn đề:** Grab `4a244be7`: AI bấm "Xác nhận địa chỉ" qua nhóm bắt buộc chưa chọn; thẻ hỏi thiếu ô "Thông tin khác", nhóm hiện `g1`; dòng đỏ dưới ô "Thêm hướng dẫn… *" không được gắn lỗi, AI bấm lại 3 lần rồi báo xong (FAIL).
- **Giải pháp (L-220):** `multiline_field_boxes` (ô nhập nhiều dòng); `form_errors.tap_form_error_note` (lỗi `error` mới + tín hiệu nhân quả sau khi bấm nút); `required_field_guard` (chặn 1 lần nút đáy khi có ô/nhóm báo lỗi hoặc radio chưa chọn; không dựa vào dấu `*`); `go_on_text` hỏi form trước; thẻ form tự thêm ô nhập trống vào `text_fields`, ô ghi chú bỏ thẻ có ảnh; UI không hiện mã nhóm.
- **Kiểm chứng:** 9 test mới (2 ảnh thật); hồi quy 1582 passed, 5 skipped; golden `img_to_svg` 134 passed; A/B 379 màn: ô nhiều dòng chỉ nhận 2 màn đúng. Đo dấu `*` OCR làm rơi: thử rồi bỏ (bắt nhầm mũi tên/icon), để sau. Chưa chạy lại trên máy thật.

### 📌 Bản 3.38 (Chốt gợi ý tìm kiếm tự dời cú bấm sang hàng đúng tên — 2026-12-21)
- **Vấn đề:** Grab `4a244be7` bước 8: gõ "trà sữa maycha", AI bấm "Trà Sữa Matcha"; chốt L-176 chặn và để AI tự tìm lại dù hàng "Trà Sữa Maycha" có sẵn (thêm 1 lượt AI ~18 s).
- **Giải pháp (L-219):** `typed_field_guard.query_drift_verdict` nhìn mọi hàng trên màn: không hàng nào đủ chữ → cho bấm; đúng 1 hàng đọc đúng câu đã gõ → tự dời cú bấm; còn lại chặn 1 lần kèm danh sách hàng đúng.
- **Kiểm chứng:** 3 test (bố cục thật bước 8); hồi quy 1577 passed, 1 skipped. Chưa chạy lại trên máy thật.

### 📌 Bản 3.37 (Thông báo nổi kính mờ trên trang có video & câu chặn không chọn món thay thế — 2026-12-20)
- **Vấn đề:** Grab `16f0c81f`: thông báo MoMo dạng kính mờ che "Đồ ăn"; bộ dò thông báo bỏ lọt vì video quảng cáo giữa trang đổi khung và header xanh dính vào khối; AI bấm nhầm "Đi Ăn Nhà Hàng".
- **Giải pháp (L-218):** `overlay_banner._far_changes_only` (chỉ đòi dải 0,08·H ngay dưới thông báo đứng yên, phần đổi xa ≤ 15% bỏ qua) + `changed_card` (khối từ pixel vừa đổi); `TargetMovedError` dặn không bấm món khác thay thế.
- **Kiểm chứng:** 1492 cặp ảnh thật: chỉ ca này đổi kết quả; 2 test mới (ảnh thật); hồi quy 1568 passed, 5 skipped.
- **Phần 2 (21/12):** `photo_grow.grow_photos` không nuốt chữ giao diện (≥ 3 dòng trên nền phẳng → không nới; chữ trên nền đặc không xoá). A/B 806 màn: 18 tốt hơn, 2 đánh đổi (chữ in trên ảnh bìa hiện lại); golden 152/152; hồi quy 1571 passed, 5 skipped.

### 📌 Bản 3.36 (Form nhiều ly giống nhau: ghép màn khi vuốt văng xa, tiêu đề nhóm làm chuẩn, huỷ "đã tick" sai & hướng cuộn khi bàn giao — 2026-12-20)
- **Dữ liệu:** Grab `21687d99` (COMBO 3 LY, FAIL): thẻ có 2 nhóm "Chọn Ly 2" (4 + 8); tự áp 6/7 trong 87 s / 17 vuốt; Ly 1 bị tick vào Ly 2; AI được báo "đã tick xong".
- **Giải pháp (L-217):** `form_stitcher._off_edge_rows` (bỏ dòng mép màn khi đếm xung đột độ cuộn); `form_applier.visible_group_headings`/`heading_group_above` (tiêu đề nhìn thấy quyết định nhóm của hàng); `form_memory.radio_shows_empty` (huỷ "đã tick" khi radio trống dưới đúng tiêu đề); `form_memory._form_row_direction` (hướng cuộn theo thứ tự hàng trong nhóm) + câu bàn giao mới.
- **Kiểm chứng:** fixture ảnh thật 13 màn + 4 test mới; `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`: **1570 passed, 1 skipped**. Chưa chạy lại trên máy thật.

### 📌 Bản 3.35 (Bỏ guard "trang món sai" L-207, nút `+` của hàng có ảnh, không đưa trang đang tải cho AI & kiểm cú vuốt trên trang đã đổi — 2026-12-20)
- **Dữ liệu:** Grab `28e8879e` (33 lượt, PASS): người dùng chọn **quán** trên thẻ `pick_item`, vào món thì 2 lần AI hỏi topping (turn 19, 21) đều bị L-207 chặn → AI tự chọn Size L và thêm vào giỏ; turn 17 `mis_aimed_tap` chặn nhầm nút `+` (mất 1 lượt); turn 14 AI vuốt trang khung xương. Rà trace: L-207 chặn ở 3 phiên, cả 3 chặn nhầm.
- **Giải pháp:**
  1. Bỏ L-207 (`user_pick_guard`, `choice_handler`, `runner`, `pick_applier._system_opened_pick`); giữ PHẢI LÀM và 2 chốt trong cùng form (L-205).
  2. `tap_guards.row_thumbnail_icon_pair`: icon gọn (không phải `image`/`top_bar_icon`) + tiêu đề cùng nằm trong khoảng dọc của ảnh hàng và không có ảnh cột khác chen giữa → cùng hàng.
  3. `mcp/loading_wait.py`: thân trang ≤ 1 chữ + ≥ 3 thanh giữ chỗ → poll ảnh nhẹ (`screenshot_b64`, 0,5 s/lần), chỉ gọi `observe` khi pixel đổi ≥ 20% (≤ 8 s), còn tải thì báo AI kèm số giây; nối cả vào `observe_after_move`.
  4. `stale_field_guard.ensure_page_unmoved`: so 24 dải ngang trước cú vuốt trang của AI; ≥ 50% dải đổi → không vuốt, trả màn mới (reset `_page_moved_refused` sau mọi lệnh model khác; banner chạy ≤ 0,32, cuộn/tải xong ≥ 0,62 trên 14 ảnh fixture).
- **Kiểm chứng:** +11 test mới, bỏ test của L-207; `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`: **1552 passed, 5 skipped**. Chưa chạy lại trên máy thật.

### 📌 Bản 3.34 (Chặn nhiễu `dimmed_options` trên ô vuông SVG, gợi ý ngay sau `pick_applier` & bắt `input_text` trượt trên banner đếm ngược — 2026-12-19)
- **Dữ liệu:** Grab `dd5fe8de` (Turn 9 `input_text` vào banner cam đếm ngược `14:58 → 14:34` ghi giả `[Typed so far]` làm Turn 11 bấm nhầm `Highlands Coffee`; Turn 23 `pick_applier` mở trang món nhưng Turn 24 thiếu gợi ý `form_options` nên AI tự chọn `[15]`; Turn 25 `dimmed_options` thời XML đo nhầm viền ô vuông 68×68 px làm 7 món bình thường bị báo hết hàng). Chi tiết: **L-213**.
- **Giải pháp:**
  1. `agents/flash/dimmed_options.py` (`_label_elements_in_span`): bỏ qua ô vuông `radio`/`checkbox`/`switch` gọn (`w <= 1.6*h`) để không đo mực nhầm trên viền ô chọn SVG (chế độ SVG đã có `choice_controls.mark_disabled` đo đúng trên chữ thật). Trên ảnh thật `down_13` của `dd5fe8de`: giảm từ 7 món báo hết hàng oan xuống **0**.
  2. `agents/flash/runner.py` & `choice_handler.py`: thêm cờ `_pick_applied_this_turn` — khi `pick_applier` vừa mở trang mới trong lượt `ask_user_choice`, vẫn chạy `_add_comparable_items_hint` ngay cuối lượt đó để lượt kế tiếp có ngay câu nhắc `form_options` / `pick_item`.
  3. `mcp/action_executor.py` (`_svg_input_did_not_land`): sau `input_text` ở chế độ SVG, nếu không có bàn phím, không có ô `focused`, chữ vừa gõ không xuất hiện và tập nhãn chữ (đã bỏ số đồng hồ đếm ngược) trùng `≥ 80%` với màn trước → báo lỗi rõ và gỡ khỏi `_typed_values` + `caret.sticky.typed_history` để không ghi `[Typed so far]` giả.
- **Kiểm chứng:** +3 test hồi quy (`test_flash_dimmed_options.py`, `test_flash_pick_applier.py`, `test_input_fields.py`); xác nhận trực tiếp trên ảnh thật `down_13` (`00123fef...jpg`); toàn bộ `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` **1563 passed, 1 skipped**.

### 📌 Bản 3.33 (Sửa gốc đọc SVG lưới 2 cột + xả ô `unavailable` & `max_select=1` + tối ưu `pick_applier` — 2026-12-19)
- **Dữ liệu:** Grab `de0134c1` (ảnh nhạt nuốt dòng 1 `'Trà Sữa Trân Châu Phô'` chỉ còn `'Mai'`, lưới 2 cột tách tên 2 dòng thành 2 `data-i`, nhóm checkbox `"Không bắt buộc, tối đa 1"` mất `max_select=1` và kẹt vòng lặp `System ticked 0 of 1` trên ô `Không Đá` bị app khoá, Turn 6→7 `pick_applier` chưa đợi chuyển màn). Chi tiết: **L-212**.
- **Giải pháp:**
  1. `benchmarks/img_to_svg/img_to_svg.py` (`merge_paragraphs`): duyệt ngược tìm dòng liền trên cùng cột trong `out` (thay vì chỉ `out[-1]`) → tên món 2–3 dòng trên lưới 2 cột gộp thành **1 `data-i` duy nhất**.
  2. `benchmarks/img_to_svg/photo_grow.py` (`grow_photos`): thêm `_text_on_page_bg` xoá ô `busy` quanh chữ nằm trên nền trang phẳng trước khi nối vùng ảnh → ảnh nhạt không nuốt dòng tên món phía dưới (giữ nguyên hành vi xoá chữ in trên ảnh như `test_43_cut_thumbnail_is_one_image`).
  3. `agents/flash/svg_choice.py` (`_multi`) & `user_choice.py` (`infer_group_selection_mode`): nhóm `checkbox` có luật duy nhất số `1` trả `(True, 1)` (vẫn bỏ chọn về 0 được, nhưng khóa tối đa 1 trên thẻ). `form_applier.py` + `choice_handler.py`: xả lựa chọn xác nhận `unavailable` trên màn sống khỏi rào chặn CTA (`verified=True, unavailable_skipped=True`) và báo rõ AI bỏ qua ô bị app khoá.
  4. `tap_guards.py` (`_unasked_comparable_item_tap`): kiểm trực tiếp `card_id` (bắt cả `"(add icon)"` và tên ngắn `≥ 2` ký tự trong cùng thẻ). `pick_applier.py` + `choice_handler.py` + `runner.py`: dùng `skip_observe=False` (đợi chuyển màn chuẩn `expects_change=True`) và tái sử dụng ảnh/SVG quan sát được (bỏ chụp thừa ở cả hai nhánh).
- **Kiểm chứng:** lưu ảnh thật Turn 10 `tests/fixtures/svg_regression/grab_pale_photo_below_title.jpg`, +3 test hồi quy; `benchmarks/img_to_svg/` 165/165 (sau vá `test_43_cut_thumbnail_is_one_image`); toàn bộ `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` **1561 passed, 1 skipped**.

### 📌 Bản 3.32 (Giữ `card_id` xuyên suốt từ SVG + `PickApplierMixin` tự mở món & danh tính nhân quả — 2026-12-19)
- **Mục tiêu:** Chấm dứt chắp vá tọa độ rời rạc giữa các guard và vòng lặp AI bấm nhầm sau khi người dùng trả lời thẻ `pick_item` (`adca94c7`). Chi tiết: **L-211**.
- **Giải pháp:**
  1. `benchmarks/img_to_svg/card_group.py`: tính biên cột mỗi thẻ theo rãnh giữa các ảnh cùng hàng (mở biên ngoài tối đa `max(0.10*w, 0.04*W)`) để không làm rớt tên thẻ có ảnh thụt vào (Thẻ 1 của `adca94c7`).
  2. `vision/svg_observation.py` (`_card_membership`), `agents/flash/svg_choice.py` (`_below_title`), `agents/flash/tap_guards.py` (`_mis_aimed_tap`): truyền `card_id` từ `<g data-kind="card">` xuống `elements`; ghép tên thẻ và kiểm cùng/khác thẻ dùng `card_id` trực tiếp.
  3. Module mới `agents/flash/pick_applier.py` (`PickApplierMixin` + `resolve_pick_tap_target`): tự bấm mở mục người dùng chọn trên thẻ `pick_item` (cả `choice_handler.py` và `_open_pick_escape_card`) vào **tên hoặc ảnh thẻ** (tránh nút `+`), rồi ghi danh tính nhân quả `_system_opened_pick` cho L-207 (tự xóa khi AI rời trang / vào danh sách mới).
  4. Đo thực nghiệm guard trên 314 phiên (`12.669` thao tác): tổng tỉ lệ guard chặn `1.37%` (`174` lượt); các nguồn chặn oan chính (`query_drift_tap` 2/2, `mis_aimed_tap` 6/25, `unasked_comparable_item` 4/22, `L-207` 2/2 phiên) đã được xử lý theo gốc; còn lại `wrong_group_pick_tap` (5/8) đáng khảo sát tiếp.
- **Kiểm chứng:** `test_card_group.py` 6/6; thêm `test_flash_pick_applier.py` (+4 test) & kiểm `card_id` trên ảnh thật `grab_two_line_menu_grid.jpg`; toàn bộ `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` **1551 passed, 5 skipped**.

### 📌 Bản 3.31 (Tên món 2 dòng trên lưới, nút `+` góc ảnh thẻ & đối chiếu món chịu nhiễu OCR — 2026-12-19)
- **Dữ liệu:** Grab `adca94c7` (thẻ chọn món cắt mất dòng 2 & đọc nhầm `"Phách XL"`, `_mis_aimed_tap` chặn nhầm nút `+` `[13] (add icon)` của thẻ `COMBO 5 LY BEST`, và L-207 chặn nhầm `ask_user_choice(kind='form_options')` ở Turn 20 & 23 do OCR đọc tiêu đề món thành `"COMBOSLYBEST"` / `"COMBO SILYBEST SELLER"` khiến AI tự điền form). Chi tiết: **L-210**.
- **Giải pháp:**
  1. `agents/flash/svg_choice.py` (`_below_title`): ghép tối đa 3 dòng tên thẻ lưới liên tiếp cùng lề trái, cùng kiểu chữ (`bold`), cỡ gần nhau và là chữ thật (dừng trước giá tiền/nhãn số).
  2. `agents/flash/tap_guards.py`: thêm `card_corner_icon_pair` (thuần hình học: icon gọn góc dưới-phải không phải `image`/`top_bar_icon`, nằm trên tên thẻ trong phạm vi 1 bề rộng thẻ) và coi nhãn tự sinh `"(... icon)"` là icon trong `_mis_aimed_tap` (vẫn chặn chéo cột và chặn nhầm ô ảnh liền kề).
  3. `agents/flash/user_pick_guard.py` (`_pick_matches`): so khớp tên món chịu lỗi OCR mất khoảng trắng / nhầm 1–2 ký tự bằng cửa sổ trượt đối xứng (`SequenceMatcher >= 0.82`), đòi mảnh ngắn phủ tối thiểu `max(6, 55% len(pick))` và từ chối tuyệt đối khi chữ số định danh xung đột (`3` vs `5`).
- **Kiểm chứng:** lưu ảnh thật Turn 12 `tests/fixtures/svg_regression/grab_two_line_menu_grid.jpg` (đọc đủ cả 4 món 2 dòng), +4 test hồi quy (`test_flash_user_pick_guard.py`, `test_flash_svg_choice.py`, `test_flash_mis_aim.py`); `choice_bench.py` 14/14; toàn bộ `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` **1546 passed, 5 skipped**.

### 📌 Bản 3.30 (Sửa chặn nhầm màn địa chỉ & chữ báo lỗi đỏ trong SVG + gộp trang thử form — 2026-12-19)
- **Dữ liệu:** Grab `2cc0de39` (màn `"Chi tiết địa chỉ"` bị chặn mất thẻ hỏi, `query_drift_tap` chặn nhầm nút `"Kiểm tra địa chỉ"`, chữ báo lỗi đỏ dưới ô `"Thông tin khác"` không có dấu hiệu lỗi trong SVG, nhóm radio ẩn trong viền đỏ). Chi tiết: **L-209**.
- **Giải pháp:**
  1. `user_pick_guard.py`: `_looks_like_data_form` miễn kiểm `_wrong_item_page_note` trên trang form nhập liệu (có `switch`, hoặc ô `input` ngoài thanh tìm kiếm nằm trên nhóm chọn / độc lập); `_note_pick_container` nhận trang quán/giỏ không có nhóm chọn khi tiêu đề mang tên lựa chọn.
  2. `tap_guards.py`: `_query_drift_tap` chỉ kiểm khi từ khoá còn trong ô tìm kiếm (`input` hoặc thanh tìm kiếm đầu trang có icon `search`), bỏ qua nút CTA đáy màn hình.
  3. `vision/form_fields.py`, `vision/svg_observation.py`: chỉ gắn `data-state="error"` cho chữ đỏ không phải giá/`%`/nhãn ngắn khi nằm ngay dưới ô nhập, dòng lỗi nối tiếp, hoặc nhóm chọn/khung lỗi (`is_error_hex` + `propagate_error_states`), đồng thời truyền lên ô nhập/nhóm chọn phía trên và bổ sung legend `data-state="error"` (0 nhận nhầm trên giá/tab đỏ Shopee).
  4. `img_to_svg.py` & `svg_choice.py`: khung `outline` báo lỗi chứa chữ (`error_containers`) giữ `data-i` cho tiêu đề con bên trong; `svg_form_groups` chỉ giữ nhóm radio/checkbox cách heading > `0.12 * H` khi có khung `outline` nối liền (`bridged == True`).
  5. Gộp các cơ chế riêng của `benchmarks/device_pages/hard.html` (dịch dòng `.tline` khi tick topping, nút chat nổi `#chat`, nhóm `"Ghi chú thêm"`, ô `"Lưu ý cho quán"`, bộ đếm `− 1 +`) vào `promo_form.html` thành 1 bài `promo_form` (7 nhóm / 60 lựa chọn, dưới trần `max_form_options = 100`); nới `min_h` ở `form_stitcher.py` (`0.65 × med_opt_h` khi có `bold` hoặc `rule`) sau ca `169974ef`.
- **Kiểm chứng:** lưu ảnh thật `tests/fixtures/svg_regression/grab_address_error_form.jpg` và ảnh âm tính `shopee_red_price_sheet.jpg`, +8 test hồi quy; `choice_bench.py` 14/14; toàn bộ `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` **1546 passed, 1 skipped**; máy ảo `Grab_API34` (`promo_form` gộp): `63ce3c03` **PASS 139 s** (1 thẻ, 11/11 lựa chọn ở 7 nhóm, `qty=2`, `note="it ngot"`, `promo_closed=True`, `forbidden=[]`).

### 📌 Bản 3.29 (Trang tải dở, danh sách quán đủ tên, câu dặn một lần — 2026-12-17)
- **Dữ liệu:** Grab `bb54c25d` (18 bước, dừng ở trang quán vì bộ kiểm an toàn chặn nhầm). Chi tiết: L-179.
- **Giải pháp:** kiểm ô nhập còn đúng chỗ trước khi gõ (`mcp/stale_field_guard.py`); đồng hồ đếm ngược không còn là thông báo nổi; ảnh nhạt màu vào SVG là `image` (`img_to_svg/photo_frame.py`); danh sách `pick_item` đủ và đúng tên; câu dặn giữa chừng chỉ phần cấm mới thành luật; chưa hiện tên các món khác thì chưa được bấm món.
- **L-180:** chốt an toàn chia theo hậu quả (`irreversible`): bị chặn một lựa chọn không còn làm dừng cả phiên.
- **L-181:** một chốt chung kiểm vùng đích ngay trước khi bấm / giữ / gõ, sau cả bước thẩm định.
- **Kiểm chứng:** hồi quy 1464 passed, 5 skipped; bộ chuyển SVG 163 passed. Chưa chạy lại trên máy thật.

### 📌 Bản 3.28 (Trang quán không phải form + chốt ảnh thẻ món chưa thấy tên + thông báo nổi — 2026-12-17)
- **L-178 (Grab `4399a689`):** huy hiệu in trên ảnh món không còn là nhóm chip (`svg_choice._badge_on_picture`), nên form probe không chạy trên trang quán và nhắc `pick_item` được chạy; module mới `flash/nameless_card_guard.py` chặn bấm vào ảnh thẻ món khi tên thẻ chưa hiện (chặn cả lần gửi lại, trần 2 lần/ảnh); `overlay_banner.banner_by_shape` bắt được thông báo nổi có bóng nối với đường kẻ ngang của trang, phần tử `overlay` bị bỏ khỏi gom nhóm và ghép form.
- **Thông báo nổi = tác động bên ngoài:** mặc định chỉ gắn `overlay` và báo model bỏ qua; khi form probe/tự tick thì `observation._hide_overlay_banner` vuốt nó vào thanh thông báo rồi chụp lại (vuốt hỏng thì chờ ≤ 7 s); cú bấm rơi vào nó thì guard `flash/banner_guard.py` vuốt ẩn trước. `banner_by_shape` tách thẻ theo màu khi dính thanh tiêu đề cùng tông (máy ảo Chrome tối).
- **Máy ảo (`promo_form`, Gemini 3.1-flash-lite, SMS gửi liên tục tạo thông báo nổi):** `a1c38791` FAIL (2 cú tick thừa do AI bấm sai hàng, guard L-102 lọt; không do thông báo) → sửa `_card_option_labels` + so cả tên; `eff37b4f` **PASS** 185 s, thông báo xuất hiện 2 lần, 1 lần bị vuốt ẩn lúc probe/tự tick. Lưu ý: app Tin nhắn chạm trần ~50 thông báo thì SMS không còn bật thông báo nổi (`71628507` PASS nhưng không có thông báo nào).
- **Kiểm chứng:** +23 test; quét 1500 ảnh trace: 3 ảnh mới bắt được đều là thông báo nổi thật; hồi quy `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` **1427 passed, 5 skipped**.

### 📌 Bản 3.27 (Ghép cặp màn hình + gom nhóm form 1 lần theo tín hiệu thị giác — Đợt A, 2026-12-16)
- **L-175 (`docs/KE_HOACH_GHEP_TRANG_FORM_VA_INPUT.md` Đợt A):**
  - Sửa `svg_observation._element()` để truyền `bold=True` từ `img_to_svg` (khớp `bold_boxes` theo tâm hộp `±4 px`). Dựng lại 8 bộ fixture từ ảnh thật trong `traces/` và viết `tests/fixtures/form_stitcher/ground_truth.json`: đo thực nghiệm **72/72 (100%)** tiêu đề nhóm có `bold=True`, **0/28 (0%)** lựa chọn có `bold=True`, tỉ lệ chiều cao hộp chữ tiêu đề/lựa chọn trung vị **1.31x**.
  - Thêm `artemis/agents/flash/form_stitcher.py`: lọc thanh ghim hình học (`geometric_pinned_boxes` / `drop_geometric_pinned`, bắt cả nút đáy đổi giá), đo dịch chuyển từng cặp màn có kiểm xung đột (`pair_scroll_shift`), khử trùng Union-Find theo cặp liền kề (giữ ranh giới mất neo, bầu nhãn theo vị trí trung tâm vùng nội dung — app-agnostic), gom nhóm 1 lần bằng tín hiệu thị giác (`bold`, chiều cao chữ, lề trái, chip luật bên phải) và xuất `probe_screens` + `pinned_boxes` cho `FormApplierMixin`.
  - Thêm cờ `agent.flash.user_choice.form_grouping` (`"stitch"` | `"legacy"`, mặc định `"stitch"`) trong `config/agent.py`, nối vào `runner.py` và `form_probe.py` (giữ nhánh `legacy` để so sánh/fallback).
- **Kiểm chứng:** `test_flash_form_stitcher.py` **11/11 passed** (**8/8** bộ fixture ảnh thật khớp `ground_truth.json`); `form_probe`/`form_applier` **32/32 passed**; hồi quy `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`: **1392 passed, 5 skipped**.

- **Rà lại (Claude):** sửa 4 lỗi gom nhóm mà đáp án lỏng để lọt (món hết hàng mang tên nhãn "Đã hết", nhãn OCR tách đôi làm 2 món thành 1, quãng cuộn đúng bị loại vì xung đột giả, chọn bản đọc bị cắt làm tên) + đường lui về cách gom cũ; `ground_truth.json` thêm số món chính xác `n_options`. 12 test `form_stitcher`. Máy ảo: `e39bed2f` PASS nhưng hỏi lại lần 2 → sửa so tên nhóm kèm luật / tên món kèm giá ở `_form_reask_decision`; `70babe43` FAIL 9/10 (applier vuốt quá màn cuối) → `stride_span_norm` kéo đúng quãng đo được + `probe_screen_segments`; `1de7d05a` **PASS** 142 s, 1 thẻ, tự tick 10/10 trong 25 s. Hồi quy 1400 passed. Đợt rà tiếp: sửa ghép tên tách đôi ở applier (`fc0fc166`), quãng cuộn ngắn ở đáy trang (`caa16367`), applier lạc sang danh sách sinh đôi (`1ad2dd24`); mô phỏng cuộn liên tục 132/132 trên 11 bộ màn thật; máy ảo 3 lượt PASS liền (`5eb42731`, `224578ec`, `ef0604f6`: 1 thẻ, tự tick 10/10 trong 24–28 s, 114–134 s/lượt). Hồi quy 1403 passed. L-176 (Grab `acd1d347`): chốt hộp thoại quyền hệ thống, chốt gợi ý lệch chữ đã gõ, icon + chú thích, applier đưa khung hiện tại cho chốt cam kết, không vuốt lên quá màn đầu. Hồi quy 1407 passed.

### 📌 Bản 3.26 (Tăng tốc vuốt/quan sát form + gộp tiêu đề nhóm đọc sai — 2026-12-16)
- **L-173:** kéo không quán tính 2 bước MOVE; quan sát sau khi màn ổn định dùng lại khung hình cuối (không chụp lại); applier vuốt dài bỏ qua màn không có món. Đã thử và gỡ nhịp thăm dò đo động (mất neo, chậm hơn) và cache dòng VietOCR (0 lần trúng khi chạy thật). Sửa nhóm bị tách vì OCR đọc sai tiêu đề (`_misread_twin`).
- **Kiểm chứng:** 6 test mới; hồi quy 1626 passed; `promo_form` máy ảo PASS 116 s, applier 34,3 → 27,9 s.

### 📌 Bản 3.25 (Tự động áp dụng lựa chọn form `form_applier` — 2026-12-16)
- **L-172 (`docs/KE_HOACH_TU_DONG_TICK_FORM.md`):** tách module mới `artemis/agents/flash/form_applier.py` (`FormApplierMixin` + hàm thuần). `form_probe.py` lưu bản đồ màn đã gán nhóm (`_form_probe_map`) và giữ màn ở đáy (`keep_at_bottom=True`); sau khi người dùng trả lời thẻ `form_options`, applier duyệt ngược `bottom-up` định vị lại bằng neo `scroll_anchor` (ưu tiên cửa sổ lân cận chống nhầm nhóm lặp), bấm từng `control_box` với `skip_observe=True`, kiểm chứng trực tiếp bằng `tick_pixels.tick_change(..., [control_box], ...)` (hỗ trợ cả ô chọn bên phải), phát hiện form động bằng tương quan 1D row-profile (miễn nhiễm đồng hồ đếm ngược), trần 90 s + hủy task/offline an toàn; mở rộng `_check_pending_form_selections_guard` chặn nhắc 1 lần nút góc trên (`y <= 0.15H`) và `Back`. Đồng thời bỏ gắn `unavailable=True` vô điều kiện cho `_dimmed_boxes` trong `svg_choice.py` để tránh khóa oan trên app khác.
- **Kiểm chứng:** 10 test mới (`test_flash_form_applier.py` 9 + `test_flash_scroll_anchor.py` 1); hồi quy `mcp/ agents/ llm/` **1356 passed, 5 skipped** (chờ bật máy ảo `Grab_API34` để chạy `run_tests.py promo_form`).

- **Chạy máy ảo `promo_form` (Gemini 3.1-flash-lite):** sửa thêm 7 lỗi (ảnh live của applier, hàng bị thanh ghim cắt, bằng chứng món applier tick, mục kiểm món đã cuộn khỏi màn, nhắc nhở L-078 với `...` và chữ OCR lệch dấu, MUST DO viết ngắn hơn tên nhóm, hỏi lại dưới tên nhóm khác). Lượt `e4a75bfa` **PASS**: 112 s, 5 lượt model, 1 thẻ, 0 lần từ chối; applier 10/10 (34 s, 10 bấm, 10 vuốt). Trước applier: 0/9 lượt đạt. Hồi quy **1371 passed**.
### 📌 Bản 3.24 (Miễn chặn thừa icon SVG + tối ưu chụp ảnh Wireless ADB — 2026-12-16)
- **L-169 (`1e3508aa` step 9):** `_unseen_target_tap` (`tap_guards.py`) coi các icon nhỏ (`< 20%` bề rộng) mang nhãn tự sinh dạng `"(... icon)"` tương đương icon không nhãn → không chặn thừa khi AI mô tả chức năng bằng tiếng Việt.
- **L-170 (`a3447c12` step 3):** `AccessibilityClient` (`accessibility_client.py`) nhận diện serial Wireless ADB (`._adb` hoặc `host:port` không phải loopback) để ưu tiên kéo PNG đã nén trên điện thoại (`exec:screencap -p`, ~1 MB) thay vì kéo 14 MB ảnh thô qua Wi-Fi (USB vẫn giữ đường raw ~0.4 s); `commitment_gate._capture_live_bytes` nâng timeout live screenshot từ `5.0s` lên `8.0s`.
- **Kiểm chứng:** 2 test mới (`test_flash_mis_aim.py`, `test_accessibility_client.py`); hồi quy `mcp/ agents/ llm/` **1337 passed, 5 skipped**; `clients/test_accessibility_client.py` 21/21 passed.

### 📌 Bản 3.23 (Cuộn có neo cho thăm dò form + thanh kéo bảng trượt — 2026-12-16)
- **L-167 (`1e3508aa`, máy thật):** thăm dò form đo quãng cuộn thật bằng dòng chữ chung giữa hai màn (neo), nhận chrome ghim chịu rung vài px, gộp nhóm sau khi gom đủ màn; vuốt thăm dò không quán tính (`hold_ms`, `input motionevent`) — trước đó vuốt ~1000 px làm trang trôi ~1770 px. Mất neo → lùi nửa nhịp đọc phần bị bỏ.
- **L-168 (`a3447c12`, máy thật):** thanh kéo bảng trượt (quảng cáo không nút X) thành `data-kind="drag-handle"` có số; `swipe(target=thanh)` kéo xuống đáy để đóng.
- **Kiểm chứng:** 11 test mới (`test_flash_scroll_anchor.py`, `test_drag_handle.py`); hồi quy `mcp/ agents/ llm/` **1336 passed, 5 skipped**; chưa chạy lại trên máy thật.
- **L-171 (trang thử `benchmarks/device_pages/promo_form.html`, máy ảo, Gemini 3.1-flash-lite):** bảng quảng cáo chỉ có thanh kéo + form 6 nhóm / 57 món (hai nhóm topping trùng tên, món hết hàng có nhãn "Đã hết" đứng trước, tiêu đề ghim). 4 lượt chạy lộ 6 lỗi (vuốt đóng bảng bị đảo ngược → Chrome tải lại trang; "Đã hết" thành tiêu đề; ô mờ mất; tiêu đề bị thanh ghim cắt thành nhóm rác; thăm dò dừng sớm ở nhóm trùng tên; OCR lệch dấu). Sau sửa: thẻ đủ 6 nhóm / 57 món đúng thứ tự, bài trả lời đúng 10 lựa chọn có cấu trúc (lượt `f45553c3`, `d7e1572e`). Bài vẫn FAIL ở bước sau thẻ: Gemini flash-lite cuộn 1 lần rồi hỏi lại "không thấy món". Phát lại 4 lượt thăm dò thật thành test; hồi quy **1350 passed**.

### 📌 Bản 3.22 (Chốt chặn "không bấm bước cấm" thuần SVG, hội thoại thẩm định độc lập — 2026-12-11)
- **L-132 (`docs/KE_HOACH_CHOT_CHAN_CTA_SVG.md`):** gỡ hoàn toàn nhánh XML (`ui_hierarchy`) và mọi danh sách chữ cố định (`COMMITMENT_PATTERN`, `is_commitment_text`, `goal_forbids_commitment`); thay bằng Prompt 2 thẩm định độc lập (stateless, tái dùng model đang chạy hoặc `safety_judge`), gửi toàn bộ nhãn hiển thị rút gọn (bỏ phần tử `covered`, tự đính crop ảnh quanh nút khi model là VL), bộ lọc đảo ngược chỉ bật cho `no_commitment` thuần (không bỏ qua `image`), cache `safe` theo `(action, label, screen_signature)`, kiểm pixel live trong `bounds` phần tử đích (dung sai + retry 1 lần), thẻ hỏi 2 nút (`Cho bấm lần này` / `Không bấm`) chỉ cho `unsure` hoặc lần thử 2 sau `forbid`. Module mới: `artemis/mcp/tap_safety_judge.py`, `artemis/mcp/commitment_gate.py`, `artemis/agents/flash/commitment_gate.py`; truyền `data_pos` trong `vision/svg_observation.py` + `test_wire_llm.py`.
- **Kiểm chứng:** 17 unit test mới (`test_tap_safety_judge.py`, `test_commitment_gate.py`); hồi quy `mcp/ agents/ llm/` **1238 passed, 5 skipped** (chưa chạy đo model thật / máy thật — bàn giao người dùng & Claude kiểm chứng).
- **Rà soát & sửa (Claude, 2026-12-11):** trích luật lỗi → chốt `ask` (không mở hẳn); lời dặn giữa chừng bật chốt và vào danh sách cấm gửi người chấm; câu báo fail-closed đúng nghĩa; từ chối nhớ theo nút + màn. Máy ảo: 4/4 lần chấm thật đúng (2.4–5.4 s); chấm trên ảnh form thật 5/5 đúng (Save góc trên phải → `forbid`, ô Company → `safe`). Hồi quy **1245 passed**.
- **L-133 (bộ chuyển SVG):** khối `image` giả ghép từ nhiều vật rời màu phẳng (ngôi sao + mép nút Save, nút AM/PM) → không còn là ảnh, ngôi sao thành `(star icon)`. A/B 74 màn mẫu: chỉ 7 màn lỗi đổi, 67 màn giống hệt; `test_loose_cluster.py` 4 test, `svg_regression_cases.py` +4 kiểm.
- **Luật trích lẫn chữ Trung:** bỏ cụm tiếng Anh bắt chép trong lời nhắc trích luật + lớp kiểm hệ chữ Unicode (`foreign_scripts`, trích lại 1 lần, vẫn lẫn thì gỡ). Model thật 6/6 sạch.

### 📌 Bản 3.21 (Thông báo trượt từ trên xuống ở chế độ SVG — 2026-12-11)
- **L-131:** nhận banner đè lên đầu app chỉ từ ảnh (so với ảnh lượt trước, hoặc theo hình thẻ đặc bo góc), báo AI các `data-i` thuộc thông báo + chữ của nó, `swipe` vào thông báo = vuốt lên ẩn đi. `artemis/vision/overlay_banner.py` (mới), `mcp/observation.py`, `mcp/action_executor.py` (`_banner_swipe`).
- **Kiểm chứng:** hồi quy **1378 passed, 1 skipped**; 0/230 màn + 0/298 cặp bắt nhầm; máy ảo `faece32f` (thông báo bật lên giữa task): AI ẩn thông báo và xong, `verified`, 134.6 s.

### 📌 Bản 3.20 (Thông báo nổi toast/snackbar ở chế độ SVG — 2026-12-11)
- **L-130:** observation SVG nhận thông báo nổi (viên thuốc màu trung tính, nửa dưới màn) từ ảnh, chờ nó tự tắt (≤ 4 s), chụp lại và báo chữ thông báo cho AI trên một dòng riêng; khối không tắt được nhớ là nút thật. `artemis/vision/transient_message.py` (mới), `mcp/observation.py`.
- **Kiểm chứng:** hồi quy **1374 passed, 1 skipped**; ca ảnh thật 11 màn pass hết; 0/170 màn bắt nhầm. Máy ảo Đồng hồ: `007fe9ba` 167 s `verified` (chờ thông báo 1.9 s), trước đó `fe96aca0` 285 s chưa verified.

### 📌 Bản 3.19 (SVG chạy thật vòng 2: gõ chữ, icon, thanh trượt, giao diện — 2026-12-10)
- **L-126..L-129 (`docs/LOI_DA_GAP.md`):** ô đang gõ + tay cầm con trỏ không còn thành thanh trượt; kiểm chữ đã vào ô bằng ảnh trước/sau (`vision/typing_check.py`) để tầng gõ dự phòng chạy khi dán bị nuốt; icon bị OCR đọc thành chữ ngắn ("01", "gia") được trả về icon; `swipe(target, to_percent)` đặt thanh trượt không cần toạ độ; hàng điều khiển (slider/switch) không còn bị coi là món để chọn. Giao diện: thêm lại cột "SVG gửi AI" (template bị phiên khác ghi đè).
- **Kiểm chứng:** hồi quy **1370 passed, 1 skipped**; golden `img_to_svg` 134 passed; ca ảnh thật 10 màn pass hết. Máy ảo: Danh bạ sửa số (`4df5f4ae`, `verified`), Cài đặt 70% (`9084851b`, 11/15), Đồng hồ 9:15 PM tạo đúng nhưng sửa nhầm báo thức có sẵn (`ce21fd03`, còn mở).

### 📌 Bản 3.18 (SVG: bàn phím, con trỏ, chữ ngắn, công tắc — 2026-12-10)
- **L-121..L-125 (`docs/LOI_DA_GAP.md`):** con trỏ sát chữ không còn bị đọc thành "l" (đọc lại ô sau khi che con trỏ, chỉ nhận khi bỏ đúng một ký tự giống con trỏ; giữ ô focus qua ảnh con trỏ tắt nếu bố cục không đổi); chữ 2 ký tự thật (AM/PM/OK) giữ là chữ; bàn phím ảo gộp thành một hộp `data-kind="keyboard"` (cạnh trên từ `dumpsys`), chú giải dạy `press_key("delete"/"enter")`; ô có con trỏ được gắn `data-state="focused"` (`vision/caret.py`); công tắc đọc trạng thái theo đoạn núm kẹp giữa rãnh (giao diện tối, núm to).
- **Kiểm chứng:** hồi quy `mcp/ agents/ llm/ workflow/` **1363 passed, 5 skipped** (4 skip là test cần thiết bị, máy ảo đang tắt); golden `img_to_svg` 134 passed; ca ảnh thật 6 màn pass hết. Máy ảo: Đồng hồ báo thức 6:45 AM (`f3e43cfc`, 13 bước, `verified`) — trước đó FAIL.

### 📌 Bản 3.17 (SVG là đường duy nhất, chạy thật trên máy ảo — Flash + UI, 2026-12-10)
- **Bỏ XML ở runtime:** `svg_mode()` luôn bật (chỉ unit test tắt được); chặn mọi lần đọc cây trong driver (`get_ui_elements`, kiểm chữ đã gõ, nudge khi paste) và tool `get_ui_hierarchy`. Prompt `flash_runner.md` viết lại chỉ cho SVG: 14.4k → ~7.3k ký tự.
- **Sửa lỗi chạy thật (L-114..L-120, `docs/LOI_DA_GAP.md`):** `data-i` đánh lại 1..n (trước lệch 1 phần tử); bounds swipe tự chế quá nhỏ bị bỏ qua; `input_text` không từ chối theo class ở SVG, chờ focus bằng `dumpsys input_method`; ô viền có nhãn nổi (`_notched_label`); bấm nhãn nổi = bấm giữa ô; vuốt né bàn phím / thanh ghim đáy / nút nhỏ (`vision/svg_swipe.py`); UI hiển thị cột "SVG gửi AI".
- **Model:** preset `qwen35` (Qwen4-35B-A3B Q4, không thinking, `QWEN35_*` trong `.env`).
- **Kiểm chứng:** hồi quy `mcp/ agents/ llm/ workflow/` **1360 passed, 1 skipped**; golden `img_to_svg` 134 passed; ca ảnh thật `benchmarks/img_to_svg/svg_regression_cases.py` pass hết. Máy ảo: Danh bạ tạo "Svg Two"/0907654321 đúng (`bcd41901`, 9 bước, ~3 phút, `verified`).

### 📌 Bản 3.16 (Quan sát chỉ từ ảnh → SVG, bỏ cây XML — Flash, 2026-12-10)
- **`flash.element_list = "svg"`** (đặt trong `config/artemis*.jsonc`): driver chỉ chụp ảnh, không lấy cây XML (`adb_driver.get_screen_data`); `observe()` chuyển ảnh → SVG bản 12 (`artemis/vision/svg_observation.py`, dùng `benchmarks/img_to_svg`; 35B 107/110 so với ảnh + XML 105/110). Model nhận SVG + chú giải thay cho danh sách phần tử, **không nhận ảnh**; `index` = `data-i`, toạ độ bấm từ `tap_boxes`. SVG lưu cạnh ảnh (`.svg`, `.full.svg`); cache theo hash ảnh.
- Các chốt đọc XML (trùng chữ, bị che, né bàn phím, so XML khi chờ) nhận cây rỗng → tạm tắt; so ảnh vẫn chạy; chốt cam kết còn nhánh OCR. Kế hoạch đổi chốt sang ảnh: `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md` mục 9–11.
- Unit test chạy đường XML (fixture `tests/conftest.py`) trừ khi test tự bật SVG; 3 test mới `tests/unit/mcp/test_svg_observation.py`. Hồi quy `mcp/ agents/ llm/` **1210 passed, 5 skipped**. Chưa chạy trên máy (không có thiết bị kết nối).

### 📌 Bản 3.15 (Độ chính xác form/card `ask_user_choice`, chống dừng sớm trước thanh toán & UI Step/Nhóm — Flash + UI, 2026-12-03)
- **Thăm dò & gom nhóm `form_options` (`user_choice.py`, `coordinates.py`, `action_executor.py`, `flash/runner.py`):** (1) `_collect_selectable_clusters` hạ ngưỡng bỏ nút custom top-bar xuống `y < 9%` (giữ option sát mép như `10%–12.3%`) và `_collect_form_groups_across_scrolls` lọc tiếp các phần tử ghim đứng yên trên các lượt cuộn thật (`curr_sig != prev_sig`); (2) `compute_smart_swipe_coordinates(max_span_norm=...)` + `ctx._form_probe_swipe_override` giúp thăm dò form vuốt ngắn có chồng lấn (`360/380`‰, `max_swipes=6`); (3) `_merge_batch` gộp đúng nhóm cùng tiêu đề bị cắt `rule`, chỉ so cụm đầu màn không tiêu đề với nhóm cuối `accum[-1]` (bỏ qua nếu đã nằm trọn trong `accum[-1]` để không đẻ nhóm `title=""`, ngược lại nối phần đuôi vào `accum[-1]` kể cả khi các lựa chọn trùng với nhóm cũ hơn); (4) `_add_comparable_items_hint` theo dõi `(title_key, options)` theo từng nhóm; (5) Rule 6 trong `flash_runner.md` ưu tiên `ask_user_choice(kind='form_options')` khi bật hỏi trước khi tự chọn mặc định.
- **Nhận diện danh sách món dùng chữ OCR + nút XML & chặn chọn tắt / dừng sớm (`user_choice.py`, `user_rules.py`, `flash/runner.py`):** (1) `find_comparable_items` nhận nút `is_icon`/`is_hint` không chữ thật (gồm nút `ocr_label` như `[30]` trong Turn 13), loại hàng nhiều icon xếp ngang kiểu toolbar (`< 28%` sw), chọn cụm nút đồng cỡ (`1.35x`) và siết lệch ngang `0.34*sw` để ghép với tiêu đề OCR phía dưới; (2) `_unasked_comparable_item_tap` từ chối 1 lần nếu bấm chọn món so sánh trước khi gọi `ask_user_choice(kind='pick_item')`; (3) `_mis_aimed_tap` bổ sung gợi ý lệch cột/thẻ và lớp phủ nổi (vẫn giữ lần 2); (4) `_check_intermediate_commitment_stop` (bỏ qua hàng bottom nav `>= 3` phần tử ngang, yêu cầu nút đáy rộng `>= 28%`, ưu tiên nút thấp nhất như `"Reviewaddress"` 31.4%) + `EXTRACT_PROMPT` tổng quát chặn 1 lần khi dừng sớm ở màn trung gian.
- **Showcase UI (`stream-aggregator.util.ts`, `agent-stream.component.*`, `artemis/resources/showcase_ui`):** (1) lan truyền `step_number` và `groups` sang block lịch sử `user_choice` trong `deduplicateUserChoiceSteps`; (2) hiển thị huy hiệu `Step {{ stepNo }}` trên mọi thẻ phase trong timeline; (3) hiển thị lại tiêu đề nhóm + luật chọn trên thẻ lịch sử `user-choice-history-card`.
- **Sửa lỗi thực chiến từ phiên `b95ea0d0` (`user_choice.py`, `visualization.py`, `action_executor.py`, `flash/runner.py`):** (1) **Trùng `id` & nhóm con `required`**: `merge_form_options_across_screens` bỏ `"id"` cũ khi nối tùy chọn dư và lọc bỏ tùy chọn AI trùng tiêu đề một nhóm đã trích xuất; `visualization.py` gắn `element["required"] = True` khi gấp dấu `*` và `extract_form_groups` cho tiêu đề con chưa có rule kế thừa rule của tiêu đề mẹ ngay phía trên (khi giữa chúng không có option nào chen ngang); (2) **Bộ nhớ chọn món & kiểm chứng tick form**: lưu `_offered_pick_options` qua các lượt "Xem thêm"/`manual`, tự nhận khớp câu gõ tay của user với danh sách đã hiện (tránh đi search lại), ghi nhớ `_chosen_pick_items` (so sau khi bỏ `, giá`) để `_unasked_comparable_item_tap` không chặn lại món đã chọn (và không áp suy luận hàng sang nút có nhãn chữ như `Basket`); theo dõi `_pending_form_selections` qua `checked="true"` hoặc indicator mới xuất hiện trong ô chọn để nhắc 1 lần trước nút CTA đáy hoặc `completed` khi còn tùy chọn chưa tick / bị chạm sát thanh đáy; (3) **Lớp phủ & ô nhập**: hậu kiểm sau tap chỉ báo vừa đóng lớp phủ khi phần tử trước đó chỉ có ở `OCR` và sau tap hiện thành node `XML` ở cùng vùng; `_mis_aimed_tap` không bao giờ khớp nhầm ô nhập liệu (`editable`/`EditText`/`hint`) và cho qua nút `+` nằm trong khung thẻ món sau khi bỏ `, giá`; (4) **`click_sequence` vào `_ineffective_taps`**: chỉ ghi mọi điểm khi cả chuỗi không đổi màn, chỉ chặn chuỗi khi mọi điểm đều đã thất bại, và dùng chung bộ nhớ cho cả `click`/`long_press`.
- **Log chẩn đoán thăm dò cuộn, chọn điểm vuốt & lớp chặn (`targets.py`, `coordinates.py`, `action_executor.py`, `ai_io_logger.py`, `turn_log.py`, `flash/runner.py`):** (1) `_collect_form_groups_across_scrolls` và `_scroll_form_probe_back` lưu vết đầy đủ ra `traces/<session>/form_probe/<tc_id>/probe.json` (+ `choice_merge.json` kèm `id` trước/sau gộp và ảnh từng bước cuộn), ghi quyết định từng cụm của `_merge_batch`, `swipe_debug` (`container`, `start`, `end`, `adjustments`) vào `turns.jsonl` và `[DIAGNOSTIC]` vào `ai_io.log`; (2) các lớp chặn ở `FlashRunner` và `McpActionExecutor` (`repeated_tap`, `disabled_or_edge_target`, `commitment_block`) đều ghi cấu trúc `guard` (`matched_index`, `matched_text`, `reason`…) vào `turns.jsonl` và `ai_io.log`.
- **Siết bộ nhớ lựa chọn & hậu kiểm (L-097, `flash/runner.py`):** (1) bằng chứng tick chỉ lấy sau thao tác bấm và khi nhãn tùy chọn không đổi vị trí (cuộn không còn "xác nhận" nhầm); (2) chặn CTA/`completed` một lần cho MỌI lựa chọn chưa xác nhận (kể cả đang hiện mà chưa bấm), một lần chung cho cả CTA lẫn `completed`; (3) xoá `_pending_form_selections` khi rời form (bấm dải đáy/BACK thay hẳn màn hình); (4) hậu kiểm lớp phủ dùng bàn phím/ô nhập thay cờ `focused` không tồn tại; (5) `_match_custom_pick`: chỉ khớp tên chính xác hoặc phần tên của đúng một món; (6) `_offered_pick_options` chỉ cộng dồn khi giữa hai lần hỏi chỉ có cuộn. Hồi quy `mcp/ agents/ llm/ workflow/` **1269 passed, 5 skipped**.
- **Hàng bị tấm đáy che (L-098, `flash/runner.py`):** vẽ ○ tại điểm tap không tác dụng cho cả tap index; `_clipped_bottom_retap` từ chối 1 lần tap lại cùng hàng ở dải đáy màn cuộn (đổi index/x không lách được) và yêu cầu cuộn nhẹ. Hồi quy **1275 passed, 1 skipped**.
- **Phát hiện hàng bị thanh ghim đáy che từ cây accessibility (L-099, `visualization.py`, `flash/runner.py`):** thanh đáy là View rỗng vẽ sau vùng cuộn → `find_pinned_bar_cover` gắn `under_bar` cho hàng bên dưới (đo trên máy: mép 845‰ chính xác), guard chặn 1 lần tap vào hàng đó ngay từ đầu. Hồi quy **1284 passed, 1 skipped**.
- **Bộ nhớ lựa chọn form & thẻ hỏi do hệ thống mở (L-100, `flash/runner.py`):** `_form_memory` giữ nhóm/thứ tự/lựa chọn của câu `form_options` đã trả lời; (A) app tự cuộn tới nhóm thiếu không còn bị coi là rời form (`_screen_shows_form`: tiêu đề nhóm hoặc ≥ 2 option chưa chọn); (3a) dòng nhắc per-turn các lựa chọn chưa áp dụng kèm hướng cuộn; (3b) hỏi lại nhóm đã trả lời → trả lời từ bộ nhớ 1 lần, thẻ hiện lại khi nhóm trống / option bị `enabled=false` / đã tự trả lời; (2) lựa chọn chưa từng thấy chặn CTA tới khi màn đổi (trần 4); (L-098) `click_sequence` qua hàng bị che bị chặn; (1) gửi lại tap món chưa hỏi → hệ thống tự mở thẻ `pick_item`, "Để AI tự chọn" giải phóng danh sách. 8 test mới; hồi quy **1280 passed, 5 skipped**.
- **Thanh đáy chỉ có node con, tự nâng hàng bị che, đồng hồ đếm ngược (L-101, `visualization.py`, `tap_guards.py`, `runner.py`, `action_executor.py`):** nhận thanh đáy từ dải nội dung vẽ sau các hàng (lần nhảy ngược cuối, không nằm trong hàng trước, đè hàng trước, rộng ≥ 80%, sát đáy; mép = đỉnh − 2.5%), kiểm trên 3170 cây UI không bắt nhầm; chặn tap vào hàng bị che thì hệ thống tự vuốt nâng hàng và báo index mới (model nhỏ từng vuốt ngược chiều); vuốt mà chỉ chữ số đổi = không đổi. 5 test mới; hồi quy **1299 passed, 1 skipped**.
- **Ô tick gọi tên theo nhãn cùng hàng (L-102, `tap_guards.py`):** chặn 1 lần cú bấm ô không nhãn khi mô tả là tên lựa chọn khác với nhãn hàng của ô (model từng tick "Pudding" thay cho "Trân Châu Phô Mai" chưa cuộn tới). 5 test; hồi quy **1305 passed, 1 skipped**.
- **Lựa chọn form theo (nhóm, tên) và "đã bấm" (L-103, `form_memory.py`, `tap_guards.py`, `runner.py`):** lựa chọn đã cuộn qua mà chưa bấm không còn qua được bằng cách gửi lại CTA; nhãn dưới tiêu đề nhóm khác không được tính; chặn tick món trùng tên ở nhầm nhóm; câu trả lời tự gõ không nêu món thì danh sách vẫn được bảo vệ. 4 test mới + 2 test sửa; hồi quy **1309 passed, 1 skipped**.
- **Thanh đáy dạng nút lồng trong hàng cuối, chuỗi tap bị nâng, luật nhả guard form, dừng sớm (L-104):** nhận thanh chỉ có một nút inset (kiểm 3352 cây, 7 lần đều đúng); hàng bị che một nửa tính là bị che; thông báo chuỗi tap liệt kê từng tap chưa gửi; lựa chọn chưa áp dụng chỉ nhả ở trần 4; báo xong sớm bị từ chối 2 lần kèm điều kiện dừng. Hồi quy **1312 passed, 1 skipped**.
- **Dọn prompt: chat context và nhắc progress note (`conversation_context.py`, `runner.py`):** yêu cầu lặp lại (chạy lại sau lỗi) chỉ ghi 1 lần; "Last steps" đọc mô tả tap trong `args` (trước chỉ còn "- click"), câu hỏi + câu trả lời của `ask_user_choice`, bỏ dòng chỉ có tên tool; nhắc "no progress note" chỉ ở 2 turn im lặng liên tiếp đầu (trước: 25/26 turn ở `ec488adf`). 2 test mới; hồi quy + admin_console **1452 passed, 3 skipped**.
- **Vuốt có neo khi điền form (L-105, `form_memory.py`, `runner.py`):** khi còn lựa chọn chưa áp dụng, quãng vuốt không vượt quá khoảng từ hàng neo (hàng thấp nhất còn rõ) lên đầu form trên màn (150–400‰); neo biến mất sau vuốt → báo vuốt ngược kiểm tra. 2 test; hồi quy **1450 passed, 7 skipped**.
- **LoopGuard không đếm tap bị guard cục bộ từ chối (L-106, `runner.py`):** tránh dừng phiên trước trần của guard form; chặn của executor (nút cam kết) vẫn đếm. Hồi quy **1450 passed, 7 skipped**.
- **Lựa chọn mờ (hết hàng) bị khoá trên thẻ (L-107, `flash/dimmed_options.py` mới, `form_probe.py`, `user_choice.py`, thẻ UI):** đo độ đậm nét chữ từng nhãn so với trung vị nhóm trên ảnh (không so chữ, không cần `enabled`); bỏ qua hàng bị thanh che, nền khác, chữ màu. Thẻ hiện "không chọn được" và khoá ô, server từ chối nếu vẫn gửi. Quét 84 màn probe đã lưu: 0 bắt nhầm. 12 test; hồi quy **1311 passed, 5 skipped** + utils/admin_console **346 passed**.
- **Báo xong không bị đánh FAIL oan + bằng chứng tick form (L-109, L-110, L-111; `completion_evidence.py`, `form_memory.py`, `tick_pixels.py`):** mục PHẢI LÀM nêu bước đã qua ("Chọn Topping ly 1") được tính bằng bằng chứng hệ thống tự ghi (nhãn đã bấm, màn đã thao tác, lựa chọn form đã áp); nhớ nhóm đang lấp màn khi tiêu đề cuộn khuất; radio không có `checked` được xác nhận bằng độ lấp của ô chọn trên ảnh (0.09 → 0.24). Hồi quy **1330 passed**; chờ chạy máy thật.
- **Helper đọc cây mới mỗi lần + thẻ form không trùng lựa chọn (L-108, helper v1.2.2 `HierarchyDumper.java`, `user_choice.py`):** `clearCache()` trước mỗi dump (app cuộn không phát sự kiện làm helper trả cây cũ); so nhãn bỏ đuôi giá. Chạy máy thật `7dafe7fe`: thẻ đủ 4 nhóm, khoá món hết hàng, 4 lựa chọn áp đúng (58.000), dừng ở giỏ. Hồi quy **1662 passed**.
- **Kiểm thử:** `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/ tests/unit/workflow/` **1261 passed, 5 skipped** (gồm test mới cho trùng `id`/kế thừa `required`, hậu kiểm lớp phủ OCR→XML, nhớ `pick_item`/bỏ nút có chữ `Basket`, kiểm chứng tick `form_options`, `EditText`/khung thẻ `_mis_aimed_tap`, xen `click`/`click_sequence` trong `_ineffective_taps`, `form_probe` + `choice_merge` + `guard` telemetry); Showcase UI `npm run build` pass, `ng test` 136 passed (7 fail sẵn ở `SystemService readiness polling` chưa mock endpoint `/api/system/debug-ai-io` & `/api/system/recording`).

### 📌 Bản 3.14 (Tối ưu Context Prefix Cache & Lịch sử Gọn cho Flash P0–P5 — Flash, 2026-11-29)
- **Đo đạc KV-cache & đầu dò Ollama (`ai_io_logger.py`, `turn_log.py`, `scripts/probe_prefix_cache.py`, `agents/flash/history_context.py`):** Thêm `PrefixStabilityTracker` (đo `messages[:turn_base]` — chỉ `S + H` không tính tail) ghi `prefix_stable`, `prefix_status`, `prefix_diff_idx`, `prompt_tokens`/`completion_tokens` vào `ai_io.log` và `turns.jsonl`; cảnh báo khi vượt `num_ctx_warning`; script `scripts/probe_prefix_cache.py` hỗ trợ so `scrub` vs `frozen` trên `/api/chat`.
- **Chế độ lịch sử cố định theo tham chiếu (`agent.flash.history.mode: "scrub" | "frozen"`, mặc định `"frozen"` cho Flash):**
  - **P1 (`memory/transcript.py`, `agents/flash/runner.py`):** Khi bật `"frozen"`, `TranscriptLedger.stage_turn(..., history_observation=...)` chèn header gọn `# STEP n [T+mm:ss] screen: "<title>" (pkg)` (chỉ nhận text heading không bấm được ở toolbar, bỏ qua `clickable`/`ImageButton` như `Navigate up`, không có thì để trống) và giữ nguyên `AIMessage`/`ToolMessage` theo tham chiếu (bất biến 1-1); làm giàu nhãn phần tử thật trong `ToolMessage` tại Flash runner mà không đổi đầu ra actuator.
  - **P2 (`ScreenMemoryTracker` + `visual_hints`):** Chỉ giữ thông báo nhất thời ở Tail; lưu nhớ thao tác lặp/ngõ cụt gắn với dấu vân tay màn qua `A -> B -> Back -> A`. Bổ sung tín hiệu thị giác v4 (`flash.history.visual_hints`, tự bật cùng `frozen`): bấm toạ độ không tác dụng vẽ vòng rỗng `○` + notice ở tail; XML giữ nguyên nhưng pixel đổi (che nhiễu status bar qua `mask_noise`) ghi `(pixels changed in [x1,y1,x2,y2]; element list unchanged)` vào tool result và kèm ảnh crop trước đó ở tail khi vùng đổi nhỏ (≤ `visual_hint_max_area_ratio`).
  - **P3 (`compact_frozen_history_if_needed`):** Nén tất định 0 LLM calls nửa cũ các lượt khi vượt `budget_tokens` (tính cả 80+ lượt), giữ trích đoạn reasoning ngắn của AI, chỉ giữ chỉ dẫn người dùng thực sự (`User instruction:` / `User choice:`) và không tách cặp tool-call.
  - **P5 (`config/agent.py`, `agents/flash/flash_runner.md`):** Tách ước lượng token System/Tools (`measure_system_and_tools_tokens`), cờ tĩnh `include_recall_tools` và cờ tuỳ chọn `situational_hints_in_tail` nhận diện hoàn toàn theo thuộc tính/hình học UI (không hardcode từ khoá theo `AGENTS.md 2.7`).
- **Kiểm thử offline:** `tests/unit/agents/flash/test_flash_frozen_history.py` (**13/13 passed**); hồi quy `tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/ tests/unit/test_config_package.py` (**997 passed, 5 skipped, 2 failed** — 2 lỗi có sẵn: `test_gemini_model_without_google_key_uses_universal_engine` và `test_final_summary_wait_caps_the_shutdown_flush`). Đo trên emulator 2026-11-29: Mục 1.16 (`frozen` 28/28 lượt `appended_only`, LLM 7–12 s/lượt không tăng; `scrub` trượt cache tại message 1 ở lượt 6 → 22,5 s). Sửa thêm khi chạy thật: L-064 (mở nhầm gói provider), L-065 (tên màn lấy gói bàn phím / nhãn nút).

### 📌 Bản 3 (Hiện tại - Đột phá: Trụ cột G & Kiến trúc App-Agnostic hoàn thiện)
- **Trụ cột G ("AI giao việc, thiết bị tự chờ và kiểm tra"):**
  - Bổ sung bộ 3 công cụ chờ sự kiện: `wait_for_text` (chờ text xuất hiện), `wait_until_gone` (chờ spinner/dialog biến mất), `wait_for_screen_change` (so khớp XML diff trước và pixel diff 64x64 sau, che nhiễu đồng hồ/status bar).
  - Bổ sung `target_text` xuyên màn hình mới với đầy đủ Anchor Guard, Ambiguity Guard, Occlusion Guard, và Commitment Guard.
  - Chuẩn hóa luồng lấy dữ liệu mới cho `target_text` qua `session.observe()`, chống lỗi dữ liệu thô và bảo vệ `state.indexed_elements`.
  - Cơ chế **Burst Safety**: Sau bước chờ chỉ cho phép `target_text` và các action không có mục tiêu cũ (`press_key`, `input_text` vào ô focus, `swipe(direction)`, `back`, `manage_app`). Chặn ngay lập tức nếu trỏ vào index hoặc tọa độ cũ.
  - **Soft Handover thông minh**: Hết giờ chờ không ngắt ngang tác vụ; chụp ảnh gửi AI kèm thông tin đếm số lần và thời gian chờ để AI nhìn thực tế và phán đoán.
  - **Phòng thủ cấu trúc phẳng (`flatten_hierarchy`)**: Tương thích 100% mọi dòng máy và Accessibility Service dù XML lồng nhau nhiều cấp.
  - **Tín hiệu Timeout có cấu trúc**: Bổ sung `timed_out: bool = False` trên `ActionResult` và metadata thay vì tìm chuỗi thô.
- **Tối ưu Fail-Fast & Phản hồi trung tính độc lập ngôn ngữ (Trace cờ vua & Grab Food):**
  - **Cắt chờ khi màn hình đã đổi xong (`after="my_action" | "external"`):** Thêm tham số `after` cho `wait_for_screen_change`. Khi `after="my_action"` (mặc định), nếu thao tác trước đó của chính AI đã làm màn hình đổi và ổn định xong (ví dụ bấm vào Food, mở giỏ), hệ thống lập tức hoàn thành lệnh chờ và trả về kết quả, tiết kiệm ~66s chờ vô ích mỗi tác vụ (cắt 1/4 tổng thời gian). Khi `after="external"`, hệ thống giữ lệnh chờ để đợi đối thủ/bên ngoài phản hồi (cờ vua, chat).
  - **Bộ nhớ chặn lặp bền vững (`_ineffective_taps`):** Chặn bấm lặp lại cùng một nút trên cùng trạng thái màn hình (ngưỡng 20 đơn vị tọa độ) ngay cả khi có các thao tác khác (như `wait_for_delay`, bấm thử mục khác) xen vào giữa.
  - **Visibility Guard nâng cấp (`find_matching_text_elements`):** Bỏ qua các phần tử có `visible-to-user="false"` hoặc bị cắt ở mép màn hình (chiều cao nhìn thấy `< 14px` hoặc bị che `> 60%`), giải quyết triệt để lỗi "nhìn xuyên thấu" text `Total` trên thanh đáy trước khi chuyển trang.
  - **Quy tắc UI Pattern tổng quát (Sticky Bottom CTA & Form Review):** Xóa toàn bộ hardcode tên nút tiếng Anh khỏi prompt. Hướng dẫn AI nhận diện thanh hành động ghim đáy và cuộn kiểm tra hết các trường bắt buộc khi màn hình có dấu hiệu còn nội dung (`[Scroll: scrollable container detected]`).
  - **Kiểm tra trạng thái có sẵn (Pre-existing state caution):** Bổ sung vào Operator, Planner và Checker quy tắc coi giỏ hàng hoặc form điền sẵn từ phiên trước là trạng thái lạ, bắt buộc đối chiếu nội dung thực tế (tên món, số lượng) với yêu cầu người dùng thay vì "nhận vơ" hoàn thành.
  - **Khóa cứng chuẩn mực trong `AGENTS.md`:** Thêm các mục 2.7, 2.8, 2.9 cấm hardcode tên nút/từ khóa, bắt buộc tư duy theo UI Pattern và thuộc tính Accessibility chuẩn.
- **Kiểm thử hồi quy:** Vượt qua 100% các bộ unit test (toàn bộ 263 tests trong `mcp` và `agents/flash`). Test mới: bỏ chờ ngay khi màn hình đã đổi cho `my_action`, giữ chờ cho `external`, chặn lặp qua thao tác xen giữa, lọc text cắt mép màn hình/ẩn.

### 📌 Bản 3.13 (Sửa lỗi thực chiến workflow & gõ form L-043..L-047 — Flash, 2026-11-27)
- **L-043 (`visualization.py`, `action_executor.py`, `flash/runner.py`):** Khi `input_text(target=<index>)` rơi ra ngoài màn vì bàn phím bật làm form cuộn, executor ưu tiên tìm lại theo `resource_id` duy nhất (hoặc `hint`/`text`), nếu không thấy và có bàn phím (`keyboard_box`) thì tự bấm `BACK` đúng 1 lần (không vuốt) rồi tìm lại duy nhất 1 `EditText` không bị che; bật `has_waited=True` cho chuỗi burst (`AGENTS.md 2.4`) và truyền màn sau `BACK` cho recorder.
- **L-044 (`workflow/autopilot.py`):** Bỏ qua node có thể sửa (`not is_editable`) khi tự kiểm L-039 và không cho kết thúc theo L-042 khi form vẫn còn giữ giá trị vừa gõ trong `EditText`.
- **L-045 & L-049 (`workflow/fingerprint.py`, `workflow/targets.py`, `workflow/autopilot.py`, `mcp/action_executor.py`):** Siết kiểm giá trị sau khi gõ bằng so khớp đúng giữ nguyên dấu Unicode NFC (`normalize_field_value`, chỉ bỏ khác biệt hoa/thường, khoảng trắng và `- ( ) .`, bắt được rơi dấu như `"Ha Noi"` != `"Hà Nội"`); hỗ trợ ô `password=true` kiểm theo độ dài ký tự che (không cảnh báo nếu không đọc được mặt nạ); báo rõ `field now holds ...` ở cả Autopilot lẫn Executor khi thực sự lệch.
- **L-046 (`workflow/store.py`, `workflow/recorder.py`, `agents/flash/workflow_hook.py`):** Lưu `app_version` (`dumpsys package`); khi đổi phiên bản, hạ các cạnh `nav` đang `active` về `provisional` (reset `seen = 0`, tự thăng lại `active` sau 2 lần chạy thấy lại trên mọi workflow) và giữ nguyên cạnh `slot`. Đếm `Node.miss_count` trên từng lần chạy thành công (tính cả màn do `autopilot` đi qua) và dọn node + edge gắn theo khi quá 10 lần không khớp (bảo vệ `start_nodes` và `end_nodes`).
- **L-047 (`workflow/targets.py`, `workflow/recorder.py`, `workflow/autopilot.py`, `workflow/playbook.py`):** Hỗ trợ slot ghép theo thứ tự xuất hiện trong yêu cầu (ví dụ `slot1+slot2` nối bằng `" "`) xuyên suốt từ lúc ghi, kiểm tra form, phát lại cho tới sinh playbook.
- **L-048 (`workflow/selector.py`, `agents/flash/workflow_hook.py`, `agents/flash/runner.py`, `mcp_server/*`, `cli/commands/run.py`):** So prompt mới với khung đã ghi (`goal_deviation_summary`); nếu có chỉ dẫn/yêu cầu khác ngoài các slot, autopilot tạm dừng gửi danh sách bước định làm cho AI duyệt (`workflow_autopilot(decision='proceed'|'manual')` hoặc tự thao tác trực tiếp để nhường hoàn toàn); thêm tham số `workflow` (`off|record|replay`) theo từng task qua MCP (`mobile_run_task`) và CLI (`--workflow`).
- **L-050 & L-051 (`utils/visualization.py`, `mcp/action_executor.py`, `agents/flash/runner.py`):** (1) `_unlabeled_controls` giữ lại `EditText` không nhãn kể cả khi nhãn tĩnh nằm bên trong, in `[n] (input field: "<nhãn gần nhất>")` từ chữ XML/OCR, và executor từ chối `input_text(target=i)` vào control không phải ô nhập (gợi ý gõ không kèm `target` nếu con trỏ đã nằm sẵn trong ô); (2) khi sau khi gõ giá trị trong ô bị lệch (L-045/L-049), `input_text` trả `failed` (`status="error"`, vẫn kèm ảnh/XML mới) yêu cầu `clear_exist=true` và gõ lại, đồng thời nhắc lại đúng 1 lần khi AI gọi `report_task_status(completed)` nếu ô đó vẫn chưa được sửa.
- **L-053, L-054 & L-055 (`utils/visualization.py`, `mcp/{observation,action_executor}.py`, `workflow/targets.py`, `agents/flash/{runner.py,flash_runner.md}`, `config/{agent.py,artemis.jsonc}`):** (1) **L-055**: `normalize_field_value` bỏ dấu `,` phân cách nghìn khi cả giá trị là số (`1,000,000` == `1000000`), executor cho phép gõ nối có chủ ý (`clear_exist=False` trên chữ đã gõ trong lượt/phiên), chỉ trả `status="error"` khi dính nội dung có sẵn không do lần chạy gõ (`+1`), rơi dấu L-049 hoặc mật khẩu lệch độ dài, và hạ xuống ghi chú mềm nếu `clear_exist=True` gõ lại mà app vẫn định dạng y như cũ (`+84...`, `100.000 đ`); (2) **L-053**: `_keyboard_window_info` / `_is_ime_action_key` nhận diện cửa sổ IME bất kỳ, in phần tử app TRƯỚC rồi gộp phím chữ/số thành 1 dòng chỉ giữ phím hành động (`Done`/`Next`/`Search`/`Hide keyboard`…) còn nguyên index hợp lệ (`is_keyboard=True`) và bỏ qua vùng phím khi gộp OCR (`ignore_boxes`); (3) **L-054**: `draw_som_marks` (`som_image_v2`) vẽ khung đỏ + nhãn số ngoài khung chỉ lên phần tử không nhãn, ô nhập và dòng `ocr` lấp chỗ trống (không vẽ phần tử XML có nhãn và phím bàn phím) trước khi resize `max_side`, bật mặc định qua `flash.model_image.marks: "unlabeled" | "off"`.
- **L-057, L-058 & L-059 (`workflow/{targets,recorder}.py`, `agents/flash/runner.py`):** (1) **L-057**: `recorder._unverified_run_outcome` chặn ghi/gộp workflow khi còn literal/slot yêu cầu chưa từng gõ và không hiện trên màn kết quả, rơi giá trị ở màn kết quả có lặp dữ liệu, hoặc gõ nhầm sang ô khác nhãn từ khoá ngay cạnh giá trị trong prompt; (2) **L-058**: trước khi nhận `report_task_status(completed)`, `_consume_missing_requested_literals` kiểm các số ≥3 chữ số / chuỗi ngoặc kép / email trong prompt so với màn cuối (UI + OCR) và lịch sử gõ, thiếu → nhắc lại đúng 1 lần trên mọi phiên Flash; (3) **L-059**: `_record_typed_field_entry` + `_typed_progress_line` chèn dòng trạng thái `[Typed so far: ... | Requested values: ...]` đồng bộ theo cây UI live khi phiên có literal nhập liệu hoặc đã gọi `input_text`.
- **L-060 (`mcp/action_executor.py`, `agents/flash/runner.py`):** `_apply_swipe_outcome_feedback` so cây phần tử trước/sau `swipe` trả về hướng trôi trang + `New:` / `Hidden:`, ghi nhận `scroll_edge_state` (`'top'`/`'bottom'`) chỉ sau khi `swipe(direction=...)` đụng mép không đổi để gợi ý đổi chiều cả trong kết quả tool lẫn dòng `[Scroll: ...]`.

### 📌 Bản 3.12 (App workflow v6: W0–W4 + sửa L-021..L-026 — Flash, 2026-11-27)
- **W0 (`scripts/workflow_replay_eval.py`, L-022):** chạy lại offline các phiên `completed` trong `traces/data_engine.db` (chế độ chỉ đọc `?mode=ro`) qua recorder + autopilot; siết `input_text` đúng ô (đối chiếu `gt.post` khi trace cũ gõ nhầm overlay) và chuyển thiết bị giả sang `gt.post` khi bước bấm/phím lệch GT để bắt mọi lỗi tự nhận sai (`Undet`). Kết quả trên 35 phiên / 6 nhóm lặp lại: `GT=305`, `AP=23 (7.5%)`, `Mis=3`, **`Undet=0`**.
- **L-026 (`workflow/store.py`, `workflow/recorder.py`, `workflow/autopilot.py`):** thêm `stats.seen` đếm số lần chạy độc lập; trong workflow có `commitment_stop` hoặc phân nhánh `judgement`, bước `nav` khởi đầu là `provisional` và chỉ tự chạy (`active`) khi `seen >= 2` (chặn bước phụ thuộc trạng thái 1 lần như `"Make another"` trên Grab).
- **W1b (`workflow/recorder.py`, `workflow/targets.py`, `agents/flash/loop_guard.py`):** dùng chung `screen_content_key`, cắt chu trình đi nhầm `n_X → … → n_X` không có slot ở giữa và không đổi trạng thái/nội dung.
- **W1 (`workflow/playbook.py`, `workflow/store.py`, `workflow/recorder.py`, `agents/flash/workflow_hook.py`):** lưu `label` + `description` cho mọi edge, `start_nodes`; sinh playbook tất định từ Turn 1 và đánh dấu `[done]`/`[NEXT]`.
- **W2 (`workflow/selector.py`, `workflow/store.py`):** fast-path chọn workflow không gọi LLM bằng regex neo khung chữ tĩnh (0 LLM calls khi chỉ đổi slot); thêm `index.json` gọn mỗi app + xếp hạng ưu tiên màn live (`filter_by_live_screen`).
- **W3 (`workflow/recorder.py`, `workflow/fingerprint.py`, `workflow/targets.py`, L-021, L-025):** mở rộng `detect_slots` cho thao tác bấm chọn option/tab (`selected`/`checked` trong `app_fingerprint()`); lọc tên app lấy trực tiếp từ `manage_app(app_name=...)`, nhãn icon Launcher khi vào app và `ctx.package_cache` (không dùng từ khoá viết cứng); nhận diện dòng `wrap_content` trong `RecyclerView`/`ListView`/`GridView` kể cả `scrollable=False` (`_inside_list_container`) là mục danh sách.
- **W4 (`agents/flash/workflow_hook.py`, L-024):** hỏi Android launcher mặc định một lần mỗi thiết bị (`cmd package resolve-activity -a android.intent.action.MAIN -c android.intent.category.HOME`) và chỉ tự `manage_app(action="launch")` khi đang đứng ở chính package launcher đó + khớp mẫu câu tất định (`select_workflow_fast`, 0 LLM calls).
- **L4 / L-023 (`workflow/targets.py`, `utils/coordinates.py`, `mcp/action_executor.py`, `workflow/autopilot.py`):** `safe_swipe_in_norm` vuốt trong vùng cuộn tránh FAB/control và bàn phím/cửa sổ khác dùng chung cho Flash `swipe` và `Autopilot`.
- **Kiểm chứng:** bổ sung 6 file unit test mới (`test_w1b_pruning.py`, `test_w1_playbook.py`, `test_w2_selector_index.py`, `test_w3_tap_slots_selected.py`, `test_w4_launcher_open.py`, `test_l1_l4_fixes.py`); `W5` (benchmark máy ảo `qwen3-vl:8b-32k`) sẵn sàng chạy trên `emulator-5554`.

### 📌 Bản 3.11 (Chống lặp vô hạn + chờ UI đứng yên — Flash, 2026-11-26)
- **Trả lời model hỏng JSON (Ollama 500 "invalid character … looking for beginning of object key"):** phân loại riêng `MALFORMED_OUTPUT` trong `llm/reliability.py` (không thử lại y hệt, không Pause); Flash hỏi lại kèm lời nhắc (prompt khác → câu trả lời khác ở temperature 0), 3 lần liên tiếp → `failed`. 3 unit test.
- **Workflow "chỉ đi tiến":** đổi từ thứ tự bước trong file sang tập bước đã chạy trong lần này (workflow gộp nhiều lần chạy không giữ thứ tự đường đi).
- **Chốt vòng lặp (`agents/flash/loop_guard.py`, luôn bật):** chữ ký mỗi thao tác của AI = nội dung + trạng thái (checked/selected/enabled/error) màn của app foreground, công cụ, điểm bấm (bậc 25/1000) / phím / chữ gõ, kèm thao tác ngay trước. Trùng lần 2 → notice `[Loop warning]`; lần 3 → phiên dừng `failed` kèm lý do. Lặp hợp lệ làm đổi màn (bấm "+" tăng số lượng) không bị tính. Kiểm offline 72 phiên: bắt 2/2 vòng lặp thật (Qwen làm lại việc đã xong), chặn nhầm 1/57 phiên thành công (Lichess). 8 unit test + 1 test tích hợp runner.
- **Chờ UI đứng yên (`McpActionExecutor._wait_screen_settled`, chỉ Flash):** thay settle cố định 400 ms bằng chụp nhanh dHash: chờ màn bắt đầu đổi (≤ 1 s) rồi chờ 2 khung liền nhau lệch ≤ 2 bit (≤ 3 s). Đo emulator: màn đứng yên 0–2 bit, chuyển cảnh 12–35 bit, hiệu ứng bắt đầu ~0.3–0.5 s sau khi bấm. 5 unit test.
- **Workflow:** nhớ màn kết thúc của lần chạy thành công → báo AI "đã xong, đừng làm lại"; autopilot cuộn tìm target tối đa 3 lần; prompt Flash thêm luật "không thấy thì cuộn ≤ 3 lần, màn không đổi = hết danh sách".

### 📌 Bản 3.10 (App workflow: ghi luồng + autopilot phát lại có kiểm màn đích — Flash, 2026-11-26, thử nghiệm, mặc định tắt)
- **Ý tưởng:** lần đầu AI làm một tác vụ trên một app → ghi luồng; lần sau tác vụ cùng loại (giá trị khác) → máy tự bấm các bước điều hướng / gõ giá trị đã ghi, chỉ gọi AI ở bước cần chọn, cần phán đoán hoặc khi màn không như đã ghi. Kế hoạch chi tiết: `docs/KE_HOACH_APP_WORKFLOW.md` (v5).
- **Ghi (record):** phân loại tất định, không chuỗi cứng: chữ gõ có trong goal → slot; bấm mục có nhãn chứa giá trị slot → slot; mục danh sách (lặp theo mẫu), bấm ngay sau `ask_user_choice` → judgement; nút cam kết → commitment_stop; còn lại + ENTER/SEARCH/BACK → nav.
- **Phát lại (replay):** mỗi bước: khớp màn (vân tay bố cục, chỉ node app foreground) → bước duy nhất → target duy nhất, không bị che (cả bởi bàn phím/hộp thoại), không chữ cam kết → thực thi qua executor → kiểm màn đích (node + neo; gõ chữ: giá trị nằm trong ô). Chọn trong danh sách chỉ khi danh sách có đúng 1 mục; so khớp bỏ dấu. Chỉ đi tiến trong 1 lần chạy. Bàn giao: notice `[Autopilot]` + ép gửi ảnh, nhắc cuộn khi màn cuộn được.
- **Kiểm chứng:** 29 unit test mới `tests/unit/workflow/test_autopilot.py` (tổng `tests/unit/workflow` 48); regression `tests/unit/mcp agents llm workflow` 982 pass, 2 fail có sẵn từ trước. Số liệu emulator ở mục 1.15.

 khi gặp phân vân hoặc bí đường — Flash, 2026-11-25)
- **Tool `ask_user_choice` (chỉ Flash):** Khi AI gặp nhiều lựa chọn ngang nhau (`kind="pick_item"`, tối thiểu 2 lựa chọn) hoặc bí đường không có nút khớp rõ (`kind="stuck"`, tối thiểu 1 hướng thử), gọi `ask_user_choice` sẽ tạm dừng vòng lặp trên máy (giữ nguyên `status="running"` trong `status.json`/DB và giữ lock thiết bị theo PID sống) và ghi IPC nguyên tử (`pending_choice.json` ↔ `choice_answer.json`), đồng thời phát SSE `user_choice_requested`/`user_choice_resolved` (Admin Console) và thông báo `needs_input` (MCP). Bật/tắt độc lập `ask_on_choice` và `ask_when_stuck` ở `config/agent.py` (`FlashUserChoiceConfig`), `user_choice_mode.json` (đổi nóng khi đang chạy), Showcase UI, CLI (`--no-ask-user`, `--ask-on-choice`, `--ask-when-stuck`), và MCP (`mobile_run_task`, `mobile_manage_task`).
- **Quy tắc bấm an toàn & chống lặp vòng:** Bổ sung bảng phân biệt hành động hiển nhiên vs. hành động phải hỏi vào `flash_runner.md` (khi `ask_user_choice` bật); bổ sung chế độ "thử có kiểm soát" cho `stuck + auto` với ngân sách `2 × số hướng` lượt có thao tác máy; tính `back` vào `_no_progress_turns` để bắt vòng bấm nhầm rồi quay lại (ngưỡng 2 lượt); chỉ lượt có thao tác máy mới đếm vào `max_turns` (`turns.jsonl` ghi thêm `user_wait_s`, lượt 1-2-3 không trùng); gán `extra_metadata["injected_instruction"]` và `extra_metadata["user_choice"]` để bền vững qua nén lịch sử; ép `_force_image = True` ở lượt ngay sau khi người dùng trả lời.

### 📌 Bản 3.8 (Nút ghim đáy vào list + prompt cache-friendly, 2026-11-25)
- **OCR dải đáy** (`find_unlisted_bottom_band`, chỉ list gọn, khi không có tấm đè): vùng dưới phần tử thấp nhất đã liệt kê, cao ≥ 4% màn, không phải nền trơn → OCR riêng dải đó (`recognize_screenshot(region=...)`) → `[n] ocr "..."`. Gộp từ cùng dòng (`_merge_ocr_words`: "Place"+"Order" → "Place Order"). Offline 40 màn Grab (trace `178f8fff`…): kích hoạt 13 màn, 0.3–0.8 s; bắt được "Place Order", "Confirm address", "Add to Basket - 103.000", "Basket • 1 Item".
- **Bật OCR `auto`** trong `config/artemis.jsonc` và `artemis.qwen.jsonc` (trước đó thiếu khối `ocr` → mặc định `off`, lấp chỗ trống không chạy).
- **Prompt Flash**: mục tiêu (`{{ goal }}`) chuyển xuống cuối (`# 7. OBJECTIVE`) để system prompt giống nhau giữa các tác vụ (prefix cache); dòng "Timed Waiting" khuyên `wait_for_delay` cho spinner (mâu thuẫn Rule 7, gây `wait_for_delay(2000)` ở lượt 7 trace `178f8fff`) → "Loading & Transitions" trỏ sang `wait_until_gone` / `wait_for_text` / `wait_for_screen_change`.
- **Gộp OCR "XML trước" cho Flash** (yêu cầu sếp, 2026-11-25): `merge_ocr_into_list` — chữ XML luôn thắng (OCR chồng lên phần tử có nhãn hoặc cùng chữ ở gần → bỏ), OCR trong control không nhãn → thành nhãn, OCR ngoài mọi phần tử → `[n] ocr "..."`. Config Flash `ocr.mode=always`. Offline 40 màn Grab: 0.78 s/màn, +6.3 dòng/màn (cách gộp cũ: +17, 42% trùng), list +25%; thêm được tiêu đề, tên món, "Place Order".
- **Chốt chặn cam kết khi chạy thử** (`ARTEMIS_BLOCK_COMMITMENT_TAPS=true`): từ chối mọi cú bấm vào nút đặt hàng / thanh toán (index, toạ độ, `click_sequence`), kiểm cả list đã thấy, cây sống và OCR quanh điểm bấm (khớp cả khi OCR mất dấu: "Dat don"); không đọc được màn → từ chối. Mặc định tắt; `tests/conftest.py` cô lập test khỏi cờ trong `.env`.
- **OCR tiếng Việt: VietOCR là bộ đọc chữ duy nhất** (`ocr.recognizer="vietocr"`, `utils/viet_ocr.py`): RapidOCR chỉ **tìm vùng chữ** (`use_rec=False`, dòng mang cờ `unread`), VietOCR `vgg_seq2seq` (Apache-2.0, ONNX qua `scripts/export_vietocr_onnx.py`, không cần torch lúc chạy) chỉ đọc dòng cần: dòng XML không phủ (sau bước loại trùng theo vị trí của `merge_ocr_into_list`), dòng trên node có thể bị tấm đè che (`verified_overlay_hidden`), dòng tại điểm bấm (chốt chặn cam kết); đường gộp toàn màn cũ (Pro) đọc hết. Thiếu model → tự dùng recognizer Paddle. Prompt Flash: chữ `ocr "..."` có thể sai chính tả/dấu/số nhưng toạ độ đúng, chữ XML luôn chuẩn, kiểm số/giá trên ảnh. Đo offline 40 màn Grab: **0.86 s/màn** (tìm vùng 0.42 + đọc ~9 dòng 0.26; 11 màn có tấm đè đọc thêm ~20 dòng ≈ +0.8 s) so với Paddle 0.80 s; đúng dấu ("Phở 24", "Ưu đãi", "Bún Đậu"), nhưng số sai ở ~38% dòng có số ("46.000đ"→"46.0000"). Đã thử và bỏ: ghép 2 bộ đọc từng ký tự (1.0 s/màn, rối), gom lô có đệm (chậm ×2), chạy song song (không nhanh hơn), lượng tử hoá int8 (chậm hơn, 5% dòng khác). 7 test mới (`tests/unit/utils/test_viet_ocr.py`).
- 5 test mới (`test_overlay_gap_list.py` ×3, `test_local_ocr.py` ×1, `test_prompt_assembly.py` ×1); hồi quy `mcp`+`agents`+`llm`+`utils`: 1058 pass, 2 fail có sẵn không liên quan (`test_explorer_tiers`, `test_flash_turn_log`).

### 📌 Bản 3.7 (Gói gửi AI gọn cho Flash — list gọn, O3, output ngắn, 2026-11-20)
- **List phần tử dạng gọn** (`agent.flash.element_list="compact"`): bỏ status bar + trạng thái mặc định, `[n] "text" l,t,r,b`, cảnh báo che khuất ngắn; chỉ Flash (cờ `ctx.flash_compact_list`), Pro giữ dạng cũ.
- **O3 — control không nhãn có index** (`[n] (icon|button|input|toggle) l,t,r,b`): thêm sau bước cảnh báo che khuất, bỏ container/wrapper trùng.
- **Prompt Flash**: ghi chú 1–2 câu (~40 từ), milestone 1 dòng; mô tả list theo dạng đang dùng.
- **LLM theo node**: `media_resolution` (Gemini: low/medium/high) và `max_tokens` đọc từ config node; preset `artemis.qwen.jsonc` ảnh 768, `artemis.gemini.jsonc` có gợi ý `media_resolution`.
- Số liệu Mục 1.11; 10 unit test mới (`tests/unit/mcp/test_compact_element_list.py`); hồi quy 852 pass.
- **`media_resolution` theo từng ảnh** (langchain bỏ qua tham số cấp model với Gemini 3) — đo thật: `low` thêm lượt, không khuyến nghị.
- **`turns.jsonl`** (tự động bật khi bật `ARTEMIS_DEBUG_AI_IO`): 1 dòng/turn với thời gian model/action/chụp, token, cỡ list, từng tool call (điểm bấm, `no_effect`). 7 test mới; hồi quy 863 pass.
- **Sửa O3 sau review** (2026-11-20): ngưỡng icon 15% → **5%** màn hình (ô nhập `EditText` giữ 15% vì rộng cả màn); wrapper bọc control khác → **chỉ giữ control con**; icon bị node vẽ **sau** trong cây (dialog, bottom sheet, scrim) che ≥ 50% → `(may be occluded)` + cờ `occluded` (chỉ trên icon, không lan sang phần tử có nhãn). Bỏ gợi ý `media_resolution: "low"` khỏi preset Gemini (ảnh Gemini luôn ~1078 token, nén ảnh chỉ giảm dung lượng upload). Kiểm trên 36 màn hình thật: 178 icon, 0 cờ sai. 3 test mới; hồi quy 862 pass (5 skip: cần thiết bị/jetski).
- **Cắt chờ thừa phía thiết bị** (2026-11-20, Mục 1.13): observe MCP bỏ settle 0.3 s lần hai (O1); `input_text` nhanh hơn ~0.7 s; Flash xả tóm tắt/capsule tối đa `agent.flash.final_summary_wait_s` (3 s) khi xong thay 30 s + 30 s; `turns.jsonl` có thời gian từng pha chụp. 9 test mới/sửa (`test_capture_speed.py`, `test_actuators.py`, `test_flash_turn_log.py`), fixture `observe_screen` tạo lại; hồi quy 871 pass.
- **Phân chia log AI I/O theo session** (2026-11-20): ghi riêng vào `traces/<session_id>/ai_io.log` bên cạnh `turns.jsonl`, thêm banner phân cách phiên vào file tổng `logs/ai_io.log`, API `/ai-io-log?session_id=...`. 3 unit test mới (`tests/unit/utils/test_ai_io_logger.py`).
- **Khắc phục & Xác thực Model Local Qwen2.5-VL 3B** (Ollama, 2026-11-20): Nâng `num_ctx: 16384` chống cắt cụt system prompt + danh sách UI; bổ sung Modelfile template Tool Calling chuẩn; đạt 13/13 tiêu chí đọc thông tin màn hình Grab và 5/5 pass trên benchmark thao tác đa màn hình thật (~1.86 s/lượt, 100% GPU RTX 3050 6GB).

### 📌 Bản 3.6 (Thu nhỏ ảnh gửi AI ở Flash — O8, 2026-11-20)
- **`artemis/utils/model_image.py` (mới) — `shrink_for_model`:** cạnh dài ≤ `max_side`, resize Lanczos (không làm mờ), JPEG `jpeg_quality`; ảnh đã nhỏ giữ nguyên; lỗi giải mã → gửi ảnh gốc; nhớ kết quả frame gần nhất.
- **Chỉ ảnh trong tail gửi AI** (`FlashRunner._build_tail`) bị thu nhỏ; OCR, guard, so sánh màn hình, trace vẫn dùng ảnh gốc. Toạ độ 0–1000 nên không ảnh hưởng dịch lệnh.
- **Cấu hình `agent.flash.model_image`:** mặc định code `max_side=0` (tắt); `config/artemis.jsonc` bật `1280` / q75.
- Số liệu offline: Mục 1.7. Kiểm chứng: 1010 unit test pass (7 test mới `tests/unit/agents/test_flash_model_image.py`).

### 📌 Bản 3.5 (OCR cục bộ ONNX cho Flash, 2026-11-20)
- **`artemis/utils/local_ocr.py` (mới):** RapidOCR (detector) + recognizer PaddleOCR `latin_PP-OCRv5_mobile_rec` (ONNX, Apache-2.0, ghim commit + SHA-256, tải 1 lần). Chạy trên ảnh điện thoại đã gửi về (không truyền thêm), `use_cls=False`, 4 luồng CPU (2.1 s → ~0.7–1 s/màn hình), cache 4 frame theo hash, lỗi thì bỏ qua OCR không làm hỏng quan sát.
- **Cấu hình `agent.flash.ocr`:** `mode` = `off` (mặc định code) / `auto` (bật trong `config/artemis.jsonc`: chỉ khi < 5 node app có nhãn) / `always`; `threads`; `rec_model_path` + `rec_keys_path` để thay model (vd tiếng Việt).
- **`fuse_ocr_with_xml(xml_first=True)`** (chỉ Flash dùng): XML `text` thắng OCR; dòng OCR ngoài mọi node thành node ảo (trước đây bị bỏ nên OCR vô dụng trên màn hình canvas/game). Pro giữ nguyên hành vi.
- **Cảnh báo che khuất** bỏ qua node OCR ảo (trước đó có thể đặt `occluded=True` sai và khiến Occlusion Guard chặn bấm).
- **Sửa lỗi Pro:** `operator.py` thiếu `import time` (từ commit `0f7693b`) làm Operator crash ngay lượt đầu và 28 unit test hỏng.
- Kiểm chứng: 1003 unit test pass (`tests/unit/mcp`, `agents`, `llm`, `utils`), gồm 19 test mới `tests/unit/mcp/test_local_ocr.py`; chạy thật trên ảnh trace: màn hình XML trống từ 0 → 18 dòng `OCR Text` có toạ độ.

### 📌 Bản 3.4 (Gộp PR upstream google/artemis — đợt 1, 2026-11-19)
- Gộp 4 PR đang mở của `google/artemis` vào nhánh `adopt/upstream-prs-1`: **#216, #244, #181, #171**. Danh sách đầy đủ và trạng thái ở **Mục 11** (tránh gộp lại lần nữa).
- **#216** `launch_app`: `monkey --pct-syskeys 0` — trên emulator / máy không phím cứng, lệnh `monkey` cũ không mở được app (mất ~45s cho 3 lần thử rồi agent phải tự mở từ app drawer).
- **#244** `parse_swipe_parameters`: `duration=0` (số) không còn bị thay bằng 800ms.
- **#181** `ui_filter` / `ocr_xml_fusion`: hộp thoại SystemUI / permissioncontroller toàn màn hình không còn bị coi là thanh trạng thái/điều hướng (nút trong hộp thoại bấm được, tọa độ OCR không lệch). Thanh hệ thống bị giới hạn cao ≤ 12% (trên) / ≤ 15% (dưới).
- **#171** `AndroidAdbDriver.input_text`: chạy local cũng dán qua clipboard (Accessibility Helper), đọc lại ô đang focus để xác nhận chữ đã vào; trả `False` khi thấy rõ ô vẫn trống thay vì luôn báo thành công.
  - **Sửa thêm so với PR gốc:** PR gọi `clear_text` của helper cả khi `clear_existing=False` → xóa mất chữ có sẵn ở chế độ gõ nối. Đã chỉ xóa khi `clear_existing=True`, thêm test `test_input_text_append_mode_does_not_clear_via_helper`.
- **Sửa thêm lỗi có sẵn (không do PR):** lệnh xóa `input keyevent --meta 1 122` (Shift+MOVE_HOME) chỉ đưa con trỏ về đầu ô, không bôi đen → `input_text(clear_existing=True)` không xóa được gì. Đổi sang `MOVE_END; Ctrl+A (keycombination 113 29); DEL; 20×backspace` (dùng `;` để vẫn chạy backspace trên Android < 12). Luồng chạy thật của actuator không bị ảnh hưởng (nó xóa bằng `erase_text` trước, rồi gõ với `clear_existing=False`).
- **Kiểm thử:** `tests/unit` 2639 passed, 5 skipped (bao gồm bộ regression bắt buộc `mcp/`, `agents/`, `llm/`).
- **Kiểm thử trên emulator `Grab_API34` (Android 14, 2026-11-19):**
  - #171: `adb input text` cũ với chữ có dấu → exception, ô trống. `input_text` mới (dán qua Accessibility Helper) → đúng nguyên văn `Xin chào, hôm nay trời đẹp quá`, `Đường phố Hà Nội – 36 phố phường`; gõ nối giữ chữ cũ; ~0,6–1,8 s/lần gõ.
  - #216: AVD này khai báo `hw.keyboard=yes` nên lệnh `monkey` cũ vẫn mở được app (Settings, Chrome, Maps); lệnh mới cũng đúng. Lợi ích chỉ thấy trên máy không có phím (chưa đo).
  - Lưu ý môi trường: `-gpu host` (NVIDIA PRIME) làm emulator crash (`DisplaySurfaceGlContextHelper context was preempted`); test chạy bằng `-gpu swiftshader_indirect`.

### 📌 Bản 3.3 (Kiểm chứng phủ toàn bộ đề bài)
- **Vấn đề:** review cuối của Checker chỉ chấm các dòng Planner khai báo; Planner (quy tắc "tiết chế") có khi chỉ khai 1 dòng → Shopee 64c570f2 báo 1/1 passed mà không xem tag Mall, rẻ nhất, phân loại, số lượng.
- **Checker** (`checker.py`, `checker.json`): `CheckReport.goal_requirements` — review cuối liệt kê MỌI yêu cầu cụ thể trong đề gốc chưa có dòng khai báo, chấm từng cái có bằng chứng; `verify` (kết quả phải đạt, failed → Operator nhận gợi ý và sửa) hoặc `assert` (điều cấm / trạng thái cuối). `merge_goal_requirements` đổi chúng thành dòng `[goal] ...` nên ledger, bảng pass/fail, vòng sửa lỗi, giao diện dùng nguyên. Mỗi verify failed phải có `suggestion` cụ thể.
- **Nhất quán giữa các lần kiểm:** dòng `[goal]` của lần trước được khai báo lại nguyên văn ở lần review cuối tiếp theo (`_goal_items_from_ledger` trong `graph.py`).
- **Planner** (`planner.json`): quy tắc "Goal coverage" — mỗi yêu cầu người dùng nêu (đối tượng, giá trị thuộc tính/bộ lọc, số lượng, tiêu chí chọn, điều kiện dừng/điều cấm) thành một dòng kiểm; quy tắc tiết chế chỉ áp dụng cho kiểm tra tự nghĩ ra.
- **Chạy thật qua Gemini CLI:** ca Shopee đúng → 7 yêu cầu `[goal]` đều passed (29 s); ca sai cố ý (không Mall, không rẻ nhất trong nhóm, số lượng 2) → bắt đủ 3 lỗi, mỗi lỗi kèm gợi ý sửa (21 s).
- **Kiểm thử:** 7 test mới (`tests/unit/agents/test_checker_goal_requirements.py`); `tests/unit` 2626 passed.

### 📌 Bản 3.2 (Gemini CLI thay hẳn API key)
- **Vấn đề:** preset "Gemini CLI" chỉ đưa các agent (Flash/Operator/Planner/Checker/Outputter) lên agy; các helper vẫn gọi Gemini API bằng key miễn phí (Hopper, summarizer, step summarizer mỗi bước, nén lịch sử, pixel safety net, planner_validation) → hết quota ngày (flash-lite 500/ngày) là task kẹt (Hopper retry mãi). Giao diện vẫn hiện "Gemini CLI" nên không ai biết.
- **Provider mới `agy_oneshot`** (`artemis/llm/agy_oneshot.py`): mỗi lần gọi là một `agy -p --mode plan --output-format json`, ảnh ghi ra thư mục tạm (`--add-dir`), `with_structured_output` dùng `--json-schema` của agy; tối đa 4 tiến trình song song. Đo thật: Hopper 9,2s, step summary có ảnh 8,7s.
- **`agy:<model>`** cho các helper cấu hình bằng tên model (`flash.step_summarizer.model`, `memory.chunking.model`) qua `get_model_by_spec`; tên thường vẫn là Gemini API.
- **`AgyChatModel.with_structured_output`** đi qua one-shot `--json-schema` thay cho tool-call giả (nguồn gốc khả dĩ của Checker trả report rỗng / sai key).
- **Config** (`artemis.jsonc` + preset `artemis.agy.jsonc`): fallback mặc định chuyển sang agy medium; hopper, summarizer, pixel safety net, planner_validation → `agy_oneshot`; step summarizer + nén lịch sử → `agy:gemini-3.8-flash-low`. Giữ Explorer `flash` (model ER định vị tọa độ, chỉ có trên API, chỉ gọi khi `ask_explorer`).
- **Sửa lỗi có sẵn:** khai báo `planner_validation` / `validator_pixel_safety_net` dưới `nodes` trước đây bị bỏ qua (`_expand_default_into_nodes`).
- **Giao diện:** `/api/system/model-config-env` trả `model_routing` (từng node chạy CLI hay API key); badge chỉ ghi "Gemini CLI" khi mọi node bắt buộc chạy CLI, ngược lại ghi "+ API key (N node)" và liệt kê; node chỉ gọi API khi cần (ER, video) hiện dạng ghi chú.
- **Kiểm thử:** `tests/unit` 2610 passed, 0 failed (2 test admin_console fail sẵn đã sửa để không phụ thuộc config máy). Test mới: `tests/unit/llm/test_agy_oneshot.py` (8, dùng agy giả), `tests/unit/test_model_routing.py` (3).

### 📌 Bản 3.1 (Lớp thực thi dùng chung Flash + Pro)
- **Chờ thông minh chuyển xuống action server** (`artemis/mcp/screen_effect.py`, móc trong `action_server.py`): server ghi nhận màn hình cuối cùng đưa cho agent (`observe_screen` của Flash, `take_screenshot` của Pro) và có thao tác thiết bị nào sau đó không. `wait_for_screen_change(after="my_action")`: màn hình đã đổi → chờ ổn định rồi trả ngay; không đổi mà đã có thao tác → trả `[NO_EFFECT]` (`ActionResult.no_effect=True`); không đổi và chưa thao tác → chờ thật. `after="external"` luôn chờ thật. Không có ảnh để so → chờ thật (uncertain).
- **Flash runner bỏ ~240 dòng logic trùng**; chỉ còn: gặp `[NO_EFFECT]` hoặc timeout thì huỷ phần còn lại của burst (lệnh không chạy báo `error`).
- **Guard nút cam kết bị "biến hình" cho Flash** (`McpActionExecutor._guard_morphed_commitment`): tap tọa độ/index sau thao tác đầu tiên trong burst đọc lại hierarchy thật; nếu điểm đó giờ là nút cam kết (`COMMITMENT_PATTERN`) mà trên màn model đã thấy thì không phải → chặn. Pro đã có safety net riêng.
- **Checker chịu được verdict sai định dạng** (`verdict` thay `status`, thiếu `status`/`kind`).
- **Checker:** review cuối trả report rỗng → hỏi lại một lần, liệt kê từng mục; bản ghi inconclusive kiểu "không có phán quyết" (no verdict / timeout / error) không còn ghi đè verdict có bằng chứng trước đó (`resolve_item_status`).
- **Báo cáo Flash ngang Pro** (`artemis/agents/flash/report.py`): mọi run Flash lưu báo cáo cuối (Markdown, bảng khi so sánh — quy tắc mới trong `flash_runner.md`) vào `notes/output.md`; khi có `expected_output_desc` thì chạy Outputter (như Pro) dựng lại báo cáo từ toàn bộ lịch sử. MCP không còn bỏ `expected_output_desc` với Flash. 5 test mới. `tests/unit`: 2600 passed, 2 failed có sẵn từ trước ở `tests/unit/admin_console/test_model_service.py` (không liên quan).
- Chưa làm: Operator của Pro chưa có `wait_for_screen_change` trong bộ công cụ (chỉ `wait_for_delay`), nên Pro chưa dùng được chờ thông minh.
- **Kiểm thử:** 791 passed, 1 skipped (`tests/unit/mcp/ agents/ llm/`). Test mới: `tests/unit/mcp/test_screen_effect.py` (8, chạy qua MCP tool thật), guard biến hình (4), burst abort khi `[NO_EFFECT]`, cờ `verify_live_target`. Fixture `action_server_manifest.json` tái tạo: chỉ thêm `no_effect` vào output schema.

### 📌 Bản 2 (Tối ưu phản hồi & Giảm tải tài nguyên cơ bản)
- **Trụ cột A:** Làm mới session agy khi context vượt ngưỡng (≥ 80k và tăng ≥ 15k; trần cứng 120k) để chống phình to token.
- **Trụ cột C:** Tự động điều chỉnh thời gian chờ ổn định màn hình (settle) theo loại action (`manage_app` 1500ms, ENTER 1000ms, thao tác thường 400ms). Chụp lại kiểm tra bằng dHash khi màn hình nghi vấn chưa đổi.
- **Trụ cột D:** Chặn thao tác bấm lặp cùng tọa độ (< 2%) khi màn hình không thay đổi; phát hiện gợi ý lỗi validation/form feedback.
- **Trụ cột E1:** Fast-burst thực thi chuỗi thao tác trên cùng một màn hình mà không cần quan sát trung gian (`fast_burst: true`).

### 📌 Bản 1 (Baseline & Phân tích điểm nghẽn ban đầu)
- Khảo sát các trace thực tế, nhận diện nguyên nhân cốt lõi gây chậm: một thao tác = một lượt AI, AI phải chờ cứng `wait_for_delay`, mở ảnh chụp tiêu tốn thêm lượt gọi.
- Thiết lập nguyên tắc cốt lõi: Phân định theo trạng thái kỳ vọng, tuyệt đối không viết luật riêng cho từng app.

---

## 0. NGUYÊN TẮC THIẾT KẾ

1. **App-agnostic (Phân định theo Trạng thái kỳ vọng, không theo tên app):** Không có bất kỳ luật nào dựa trên tên app hay tên nút. Mọi tương tác chỉ phân loại theo điều kiện ta đang chờ đợi:
   - *Biết rõ text sẽ xuất hiện:* Dùng `wait_for_text` (chờ chuyển trang, kết quả tìm kiếm).
   - *Biết rõ text sẽ biến mất:* Dùng `wait_until_gone` (chờ loading spinner, dialog đóng).
   - *Chờ biến chuyển chưa biết trước nội dung:* Dùng `wait_for_screen_change` (đối thủ đi cờ, tin nhắn chat mới, animation — kiểm tra XML diff trước, pixel diff sau).
   - *Bản thân thời gian là mục tiêu:* Dùng `wait_for_delay` (nghe nhạc 30s).
2. **AI quyết định, thiết bị tự chờ và kiểm tra:** Một lượt AI trả về **mọi thao tác nó đã chắc chắn, kèm cách chờ kết quả**. Thiết bị tự chạy, tự chờ, tự kiểm tra. AI chỉ được hỏi lại khi (a) cần một quyết định mới, hoặc (b) có chuyện ngoài dự kiến.
3. **Không chạy mù (Anchor & Visibility Guard):** Mọi bước tự động trên màn hình AI chưa nhìn thấy phải có **điều kiện neo (Anchor Guard)**: thấy đúng text đó mới bấm; không thấy, thấy nhiều kết quả mơ hồ, hoặc màn hình lạ → dừng chuỗi và hỏi AI. Phần tử XML bắt buộc phải có `bounds` hiển thị trên màn hình (loại bỏ prefetch ngoài màn hình hoặc tab ẩn).
4. **Code chặn những lỗi mà prompt không chặn được:** cấu trúc chuỗi (không click màn hình chưa thấy), nút cam kết ở cuối chuỗi, chặn bấm lặp, giới hạn thời gian và số lần timeout liên tiếp.
5. **Model-agnostic & Future-proof (Độc lập mô hình):** Chuẩn hóa toàn bộ hành động thành **Tool phẳng tuần tự** theo chuẩn Function Calling toàn cầu (OpenAI/Anthropic tool schema). Mọi tool call trong lượt đều bắt buộc phải có `ToolMessage` tương ứng (trả về `skipped`/`interrupted` khi chuỗi dừng sớm) để chống lỗi API 400 Bad Request.
6. **Đo trước khi tin:** mọi giả định phải kiểm chứng trên trace thật; mọi phase có tiêu chí đo được (thêm chỉ số tỷ lệ chọn đúng tool chờ, số lần timeout liên tiếp, số lần dừng vì anchor).

**Chỉ số chính:** **số action trên mỗi lượt AI** (hiện ~1.0, mục tiêu ≥ 2.0) và **số lượt AI mỗi tác vụ**.

### 0.1. HƯỚNG ĐI CHIẾN LƯỢC: CHỈ TỐI ƯU FLASH, SAU ĐÓ GỘP PRO VÀO FLASH (quyết định 2026-11-19)

> [!IMPORTANT]
> **Không đầu tư tối ưu riêng cho Pro nữa.** Mọi công sức tối ưu dồn vào **Flash** (`artemis/agents/flash/runner.py`, `artemis/mcp/action_executor.py`, `artemis/mcp/observation.py` và tầng thiết bị dùng chung). Pro chỉ sửa khi có lỗi làm hỏng tác vụ hoặc test hồi quy, không thêm tính năng/tối ưu mới.

**Lý do:**
- Người dùng chỉ muốn **một chế độ vừa chính xác vừa nhanh**; phải chọn giữa 2 chế độ là gánh nặng.
- Số liệu thực nghiệm: cùng đề, Flash ra **kết quả giống Pro** nhưng nhanh hơn (Mục 1.5: 3p35s vs 4p45s, cùng sản phẩm và tổng tiền; Mục 1.4: ~268s vs ~7 phút). Pro tốn thêm lượt gọi AI ở Planner, Checker và pixel safety net (~67s riêng safety net ở Mục 1.5).

**Đích triển khai (quyết định 2026-11-20): Gemini API key với model bản thấp** (preset `config/artemis.gemini.jsonc`: Flash chính + `flash-lite` cho tác vụ phụ), không phải agy/Gemini CLI. Tối ưu model chỉ nhắm đường API:
- Context do ARTEMIS kiểm soát (transcript ledger: ảnh giữ 3 lượt gần nhất, list XML 1 lượt, nén chunk) → giữ prompt ổn định, không phình như agy.
- **Prompt cache**: giữ phần S (system prompt) byte-ổn định để Gemini cache ngầm; đo `cached_ratio`.
- **Token ảnh**: thu nhỏ ảnh (đã có `agent.flash.model_image`) + cân nhắc `media_resolution` của Gemini API (chưa có trong code).
- **Model bản thấp** suy luận yếu hơn → danh sách phần tử phải rõ (O3 icon không nhãn, OCR) và guard bằng code quan trọng hơn.
- Bỏ các tối ưu riêng cho agy (ngưỡng làm mới phiên `max_context_tokens`, giao thức `finish`).
- Điểm nghẽn ngoài model vẫn giữ: `wait_for_screen_change` (~29% thời gian), `hopper` (~6%).

**Lộ trình:**
1. **Tối ưu Flash** theo danh sách O1–O8 (danh sách gốc 2026-11 đã bỏ khỏi tài liệu luồng, xem lại trong lịch sử git):
   - Đợt 1 (tốc độ, rủi ro thấp): O1 bỏ settle 0.3s cộng dồn, O2 bọc HTTP snapshot bằng `asyncio.to_thread`, O6 lưu ảnh nền trong `observe()`.
   - Đợt 2 (chính xác): O3 đưa icon không nhãn nhưng clickable vào list; đưa vào Flash các thành phần **thuần code** của Pro: XML safety net trước khi bấm, Execution Incident.
   - Đợt 3: O5 tap/swipe qua RPC helper thay `adb shell input` (thử trên máy thật).
2. **Kiểm chứng Flash trên các loại task Pro mạnh hơn** trước khi gộp: task dài nhiều nhánh, có nút cam kết (thanh toán/xác nhận/xoá), UI khó (icon không chữ, popup, load chậm), task giám sát/chờ lâu (`[Loop:continuous]`).
3. **Gộp:** Flash thành chế độ duy nhất. Các phần tốn LLM của Pro chỉ bật **theo tình huống**: plan qua tool `update_plan` khi task dài, Checker duyệt 1 lần lúc `report_task_status`, pixel safety net chỉ cho nút cam kết hoặc khi XML không đủ, tự nâng Explorer khi bấm trượt liên tiếp. Tham số `profile` giữ làm alias tương thích; `verification_level` giữ làm tuỳ chọn mức kiểm tra. Chỉ xoá đồ thị LangGraph khi Flash đạt tỉ lệ thành công ≥ Pro trên benchmark.

---

## 1. DỮ LIỆU THỰC NGHIỆM

**Form, đối chiếu offline L-295, L-296 (24/12/2026).** 0 lượt AI, không đo thời gian thiết bị. 14 bộ có đáp án giữ nguyên dữ liệu của 71 nhóm và 727 lựa chọn. Trong 100 probe nhiều màn, 89 có đủ SVG lưu để dựng lại gần đúng. So tiêu đề và dãy nhãn trước/sau cho 85 kết quả giống, 4 khác. Có 9 bộ mất neo trước và 7 sau khi bỏ màn cuối bị đọc lặp. Đây là so sánh thay đổi, chưa có đáp án cho tất cả trace cũ. Đọc lại ảnh bằng SVG hiện tại cho cả `36ef56da` và `48bcaeb0` đều ra 11, 5, 5 lựa chọn đúng thứ tự. Bản dựng từ SVG cũ còn các đoạn không có tiêu đề ở `7f6fc0f6`, `5567b4ab` và `36ef56da`.

**L-234, Grab_API34, Gemini 3.1 Flash Lite (21/12/2026).** Tính cả lượt báo xong trong `turns.jsonl`. Thời gian tính từ lúc bắt đầu đến khi kết thúc trace.

| Trace | Lượt AI | Giây | Kết quả |
|---|---:|---:|---|
| `065c288a` | 2 | 92,55 | Dừng ở thẻ xác nhận do ràng buộc bổ sung về cài đặt khác. |
| `d0b680c8` | 9 | 53,85 | Trạng thái ON đến muộn, bản thử kết thúc chưa xác minh. Sau sửa, phát lại trạng thái với fixture xác minh được OFF → ON → OFF. |
| `60cc995a` | 15 | 175,90 | Dừng khi AI lặp lại vì màn hình trống sau đổi giao diện. Đã bổ sung một lần quan sát lại. |
| `5280e92c` | 10 | 70,83 | Hoàn thành ở trang Display. Ghi nhận OFF → ON → OFF, báo bước ON bằng `not_on_screen`, màn cuối OFF. |
| `29d49a88` | 1 lượt bắt đầu | 46,78 | Dừng ở thẻ xác nhận mở Settings, chưa thao tác công tắc. |
| `24f1fad5` | 1 lượt bắt đầu | 44,10 | Dừng vì thẻ xác nhận coi việc bật tạm thời là trái mục tiêu cuối. |
| `1d27c663` | 8 | 57,42 | Thiếu bằng chứng ON, hai lần đọc sát nhau cùng thấy vùng trống. Đã bổ sung chờ ổn định trước khi đọc lại. |
| `eef34999` | 4 | 44,15 | Bản cuối, bắt đầu ở trang kết quả tìm kiếm đã mở. Bấm hai lần, đọc được OFF → ON → OFF, hệ thống cuộn kiểm tra nội dung thêm một lần trước khi chấp nhận báo cáo. Android xác nhận OFF. |

**L-232, máy ảo Grab_API34, Gemini 3.1 Flash Lite (21/12/2026).** Cài đặt → tìm "Dark theme" → bật rồi tắt. Trước: `5f3f6dc6` 11 lượt, bấm công tắc 6 lần, hỏi "stuck". Sau: `517241ce` 4 lượt xong; `229e515e` 6 lượt xong, 0 lần từ chối báo xong; `a5bf4568` thao tác đúng ở lượt 5 nhưng chết vì Gemini 503 kéo dài (180 giây).

**L-226, offline.** Trên SVG bước 80, 81, 82 của `37370bba`, thay một ký tự ngoài nút để mô phỏng OCR. Cả ba cặp đạt `sure`, chính sách thử với sự kiện suy đoán cho `pause_once → warn`. Không gọi AI, không đo độ trễ thao tác máy.

**L-225, offline (21/12/2026).** `37370bba` có 12/15 lựa chọn, 29 lần vuốt, 151,641 giây. Phát lại 41 mốc với bằng chứng tick và chỉ số màn đã tới cho khoảng chờ dài nhất 23,08 giây, cuối trace 4,64 giây. Đồng hồ mới cho tiếp tục. Chưa có dữ liệu cho ba lựa chọn sau đó. Không gọi thêm AI.
- 307 run lịch sử có 43 lần chặn vì lựa chọn form (24 báo xong, 19 thao tác), 8 lần sai nhóm, 19 lần chọn món. Trong 46 lần liên quan thao tác, ghép được 20 trường hợp với SVG và kết quả cũ để thử chính sách (17 tạm dừng lần đầu, 3 bảo vệ). 26 ca thiếu bản ghi khớp. Chưa đo được tác động lên tỉ lệ hoàn thành trong run mới.

**L-223, replay offline 21/12/2026** — 142 run, 1.285 thao tác, 39 vòng quay về, 1 lần chặn ở bước 9 của `22d349df`. Replay dừng tại lần chặn đầu vì các bước sau phụ thuộc vào cú bấm đó. `900accb5` có 21 thao tác, 0 nhắc, 0 chặn. Không gọi AI mới. Thời gian và phản ứng của model trên máy thật chưa đo.

### 1.1. Trace Grab — `0cdd2531-b4ff-4a81-b2f1-d485dccbd1c2` (trước tối ưu)

23 lượt, ~232s. Model ~172s (74%), chụp ~36s, thao tác ~14s. Token vào 23.8k → 122.2k, thời gian model 3s → 12s. 13/22 lượt "2 lần gọi · mở ảnh". Lượt thừa: 6, 13, 22 (chờ load), 19 (bấm lặp), 12/14 (tưởng màn hình không đổi). Chi tiết từng bước: xem bản 2 (git history).

### 1.2. Trace cờ vua — `2f9cba53-4a97-4984-a73e-a66c33eac724` (sau Trụ cột A, C, D, E1)

Chess.com trên Chrome, emulator 720×1280, profile `flash`. 22 lượt, ~312s.

| Thành phần | Thời gian | Tỷ lệ |
|:--|:-:|:-:|
| Model | 236.9s | 76% |
| Thao tác thiết bị (gồm `wait_for_delay`) | 55.1s | 18% |
| Chụp màn hình | 16.7s | 5% |

**Mỗi nước đi = 2 lượt AI:**

| Lượt | Việc | Thời gian |
|:--|:--|:-:|
| A | Nhìn bàn cờ → `click_sequence(quân, ô đích)` | ~9–12s |
| B | Nhìn lại → `wait_for_delay(5000)` chờ đối thủ | ~13–15s (model ~8–10s + chờ cứng 5s) |

**Nhận xét:**
- Lượt B là lượt thừa: lần nào AI cũng chỉ quyết định "chờ 5 giây". Chờ cứng 5s cũng thừa khi đối thủ đi sau 1s.
- **22/22 lượt "agy 2 calls"**: bàn cờ là canvas, XML không có quân cờ → lượt nào cũng phải `read_file` mở ảnh. Trụ cột B là bắt buộc cho loại app này.
- Context tăng ~6k token/lượt (danh sách phần tử của trang web rất dài, gần như vô dụng cho việc đánh cờ).
- **Trụ cột A hoạt động đúng:** token tụt 81k → 29k (bước 11) và 83k → 30k (bước 21); AI đánh tiếp bình thường. Đây cũng là bằng chứng transcript nén vẫn được tạo khi chạy agy.
- Bước 7 mất 37s model: một lần agy nghẽn đơn lẻ, không lặp lại.

---

### 1.3. Grab & Shopee trên máy thật — sau `after=my_action/external`, chờ ổn định, guard bấm lặp thuần (2026-11-19)
Cùng nhiệm vụ "đi tới màn hình đặt hàng, không bấm đặt", Flash, điện thoại thật:

| Trace | Thời gian | Bước | Lệnh chờ hết giờ | Ghi chú |
|---|---|---|---|---|
| Grab trước — `d912751d-3b47-4b81-82b4-da6e99a2927f` | ~292s | 37 | 9 (≈66s) | Bấm Confirm address 4 lần; không cuộn xem lựa chọn giao hàng |
| Grab sau — `3fddc4e1-1632-44a2-9d70-92f09bcd824b` | 181s | 21 | **0** | Lệnh chờ trả về ngay khi màn hình ổn định; Confirm không tác dụng → bỏ chờ, cuộn xem lựa chọn rồi chọn "Meet at lobby" |
| Shopee — `7a16cfb5-4da0-44bf-990b-5a63a145a885` | 115s | 14 | 1 (≈14s) | Lệnh chờ mở đầu lượt khi kết quả đã tải xong → đã sửa: chờ mở đầu lượt cũng so với ảnh model vừa thấy |

Cả hai dừng đúng ở màn hình đặt hàng, không bấm đặt.

**Pro, Grab, `verification_level=checkpoints` — `a8445e7d-5dcf-4155-aa2f-bb7b6018cee9`** (giỏ có sẵn "Phở Bò Tái lớn", yêu cầu "Phở Bò Tái vừa"): ~9 phút. Operator làm đúng: tự phát hiện và xoá món cũ, giỏ cuối đúng 1 Phở Bò Tái vừa, ghi đủ chi tiết vào note. Safety net chặn 1 cú bấm tọa độ cũ của "Review address" khi nút đó đã đổi thành "Place Order". **Checker hỏng hoàn toàn:** model trả verdict thiếu `status`/`kind` (hoặc dùng key `verdict`) → `CheckReport` validation lỗi, run bị pause, 2 checkpoint timeout 180s, kết quả `inconclusive=4` và run vẫn được đánh PASS (fail-open). Đã sửa: `CheckVerdict` chấp nhận `verdict`, thiếu `status` → `inconclusive`, thiếu `kind` → lấy theo check item được trích dẫn (4 test mới). Chưa chạy lại trên máy.

### 1.4. Bài so giá Grab (4 quán, rẻ nhất có điều kiện) — Flash vs Pro sau lớp thực thi chung (2026-11-19)
| | Flash `a693e54c-93b9-4b83-b725-b24abba6d874` | Pro `14f3ebb7-ca1c-4434-8dec-a1aaca50b7b6` |
|---|---|---|
| Giỏ lúc bắt đầu | Có 1 món cũ của quán khác (khó hơn) | Trống |
| Thời gian | ~268s, 43 bước | ~7 phút, 41 bước |
| 4 quán đã xem | O Thuỷ 57k, Phở Trang 75k, Phở 24 Sun Ave 66k, Phở 24 Lexington 66k+1k | O Thuỷ 57k, Phở Trang 75k, Phở 24 Sun Ave 66k, **Phở Gánh 4 48k+2k** |
| Chọn | O Thuỷ — tổng thật ở màn thanh toán **73.000₫** | Phở Gánh 4 — tổng thật **75.000₫** (phí giao 24k + phí đơn nhỏ 3k) |
| Ghi chú | Lệnh chờ trả về ngay sau mỗi tap (server) | Ghi chú so sánh có bảng; gõ nhầm "Meet at lobby" vào ô Block/floor; Checker checkpoint pass 2/2 nhưng review cuối rỗng → bị ghi đè thành inconclusive=3 (đã sửa) |

Bài học: phí giao hiển thị ở danh sách ("Free", "2.000đ") khác xa phí thật ở màn thanh toán (12–24k + phí đơn nhỏ). Cả hai đều chọn theo giá danh sách, nên "rẻ nhất" chưa chắc đúng; cần xác nhận tổng thật của 1–2 ứng viên đầu.

### 1.5. Shopee lọc nhiều điều kiện + "Mua ngay" — Flash vs Pro, chế độ Gemini CLI hoàn toàn (2026-11-19)
Cả hai bắt đầu từ Shopee đã force-stop, cùng đề, dừng ở trang Thanh toán (không đặt). 0 lỗi quota API.

| | Flash `c08ce0fa-456e-4b57-87cf-934a4f833360` | Pro `64c570f2-0342-46c9-9720-8f42397e006f` (checkpoints) |
|---|---|---|
| Thời gian | ~3 phút 35 giây, 33 bước | ~4 phút 45 giây, 24 bước |
| Sản phẩm chọn | Cáp Type-C 30cm QMP HOME (Mall) 11.900₫ | Giống Flash |
| Tổng thanh toán | 17.900₫ | 17.900₫ |
| Báo cáo | `output.md` Markdown, bảng 2 sản phẩm Mall | Ghi chú liệt kê 10 sản phẩm đầu (có dòng lặp) + lý do bật lọc Mall |
| Kiểm chứng | — | Checker 1/1 passed, có bằng chứng (lần đầu không lỗi định dạng / không treo) |
| Chi phí CLI | step summarizer qua CLI: 0 lỗi | pixel safety net qua CLI: 5 lần, 8–23 s/lần (~67 s) |

Ghi chú: sản phẩm rẻ nhất có tag Mall chỉ có phân loại 30cm, cả hai áp dụng quy tắc dự phòng "gần 1m nhất" và ghi rõ trong báo cáo. Pro chỉ sinh 1 mục kiểm chứng (thiếu mục phân loại/giá).

### 1.6. Thử OCR cục bộ bằng ONNX (RapidOCR) trên ảnh trong `traces/` — offline (2026-11-20)
30 ảnh màn hình (5 ảnh/phiên: Grab ×2, Shopee ×2, Lichess/Chrome, app cờ vua), so với XML accessibility lưu cùng ảnh. CPU i5-12450HX, onnxruntime 1.32 (CPU), cắt status bar trước khi OCR.

| Chỉ số | RapidOCR mặc định (`ch_PP-OCRv4`, Trung+Anh) | Latin chính thức (`latin_PP-OCRv5_mobile_rec_onnx`) |
|---|---|---|
| Thời gian/ảnh (trung vị / p90) | ~2.1 s / 2.5 s | ~1.9 s / 2.35 s |
| Chữ OCR khớp đúng nguyên văn XML | 28% | 39% |
| Lỗi dấu tiếng Việt | ~99% chữ có dấu bị mất dấu ("Mức độ cay" → "Murc do cay") | 37%; bỏ hẳn ký tự thiếu trong từ điển ("Trà Đen Sữa" → "Trà Đen Sa") |

- Từ điển Latin chính thức **thiếu 38 ký tự tiếng Việt** (dấu hỏi, nặng, dấu chồng: ả ạ ậ ể ộ ợ ự…) → chưa có model ONNX chính thức đọc đúng tiếng Việt. Các model tiếng Việt cộng đồng trên Hugging Face đều ở dạng Paddle (cần chuyển ONNX), ít lượt dùng, có model cấm thương mại (CC-BY-NC).
- Trên app native (Grab, Shopee) XML **đã có gần đủ text**; phần OCR "thêm" chủ yếu là bản đọc sai của text đã có. OCR chỉ thật sự thêm thông tin ở màn hình XML trống (1/30 ảnh).
- Thiếu hụt lớn hơn là **phần tử bấm được không có nhãn**: trung bình ~22–24/màn hình Shopee, ~6 ở app cờ — OCR không giải quyết được (→ ưu tiên O3).
- Thu nhỏ ảnh xuống rộng 576px trước khi OCR chỉ nhanh hơn ~15% nhưng mất ~50% chữ → OCR phải chạy trên ảnh gốc; chỉ ảnh gửi cho AI mới thu nhỏ.
- XML lưu trong trace có cả node `com.android.systemui` (đồng hồ, icon thông báo) → lọt vào danh sách UI như `[1] Text: '5:07'`, là nhiễu.

**Vòng 2 — tìm OCR đọc tốt tiếng Việt (cùng 30 ảnh, cùng bộ tìm vùng chữ RapidOCR, chỉ đổi bộ đọc chữ; đúng = chữ OCR nằm trong text của node XML chứa nó):**

| Bộ đọc chữ | Đúng (mọi chữ) | Đúng (chữ có dấu) | Thời gian đọc/màn hình | Định dạng / license |
|---|---|---|---|---|
| RapidOCR mặc định (Trung+Anh) | 40% | 3% | ~0.58 s | ONNX / Apache-2.0 |
| PaddleOCR Latin v5 chính thức | 48% | 19% | ~0.30 s | ONNX / Apache-2.0 |
| **VietOCR `vgg_seq2seq`** | **58%** | **56%** | ~0.94 s | PyTorch / Apache-2.0 |
| VietOCR `vgg_transformer` | 60% | 61% | ~2.2 s | PyTorch / Apache-2.0 |

- Tìm vùng chữ (det) ~0.37 s/màn hình sau khi chỉnh `use_cls=False`, `intra_op_num_threads=4` (mặc định -1 tranh luồng trên CPU P/E-core: 2.1 s → 0.9 s cho cả pipeline RapidOCR).
- Tỉ lệ "đúng" là cận dưới: phần lớn lỗi còn lại của VietOCR là chữ bị app cắt "..." trên màn hình hoặc chữ nằm trong ảnh (banner) mà XML không có — tức OCR đọc đúng cái hiển thị.
- **Vòng 3 — EasyOCR (`vi`+`en`, PyTorch, Apache-2.0)** và tách theo ngôn ngữ / app Grab (lần đo này máy tải khác nên thời gian lệch ±30% so với bảng trên):

| | Đúng: tiếng Anh | Đúng: tiếng Việt có dấu | Đúng: Grab, tiếng Anh | Thời gian/màn hình |
|---|---|---|---|---|
| RapidOCR mặc định | 59% | 3% | 73% | det 0.33 s + đọc 0.24 s |
| **RapidOCR + Latin v5 (ONNX)** | **63%** | 19% | **76%** | det 0.33 s + đọc 0.23 s |
| VietOCR seq2seq | 59% | 56% | 73% | det 0.33 s + đọc 0.72 s |
| EasyOCR (chỉ phần đọc) | 56% | 55% | 70% | det 0.33 s + đọc 0.44 s |
| EasyOCR trọn bộ (CRAFT riêng) | 71% | 67% | 70% | **~9.5 s** (quá chậm trên CPU) |

  Phần lớn chữ tiếng Anh bị chấm "sai" thực ra là chữ trong banner quảng cáo mà XML chỉ ghi nhãn kỹ thuật (`FEED_ADS_EXTERNAL`, `Ad`) → OCR đem lại thông tin mới; hoặc OCR gộp giá gạch + giá mới ("225.000250.000"). Lỗi đọc thật: dính chữ ("results inDelivery"), `₫` → `d`, icon → ký tự lạ.
- `Vphuc/PP-OCRv5-mobile-rec-vi` (Apache-2.0, có lớp ký tự tiếng Việt) bị gated trên Hugging Face → chưa thử; model card tự báo WER 32% trên đề thi.

Kết luận: chưa đưa OCR ONNX vào luồng chính. Cần (a) model nhận dạng có từ điển tiếng Việt đầy đủ (hỏi công ty có sẵn chưa), (b) chỉ chạy khi XML nghèo text, (c) cân nhắc `onnxruntime-gpu` vì ~2 s/ảnh trên CPU quá chậm cho mỗi lượt.

### 1.7. Thu nhỏ ảnh gửi AI — đo offline trên 60 ảnh `traces/` (2026-11-20)
Ảnh gốc trung bình 1280×2772 (JPEG q80 của helper). Token là **ước tính theo công thức công khai** (Claude ≈ w·h/750 sau khi tự resize về cạnh dài 1568; Gemini ≈ 258 token × số ô 768×768), chưa phải số đo — cần so `prompt_tokens` trên task thật.

| Mức | Kích thước | KB/ảnh | base64 KB | Thời gian nén | Token ước tính (Claude) | Token ước tính (Gemini, chia ô) |
|---|---|---|---|---|---|---|
| Gốc | 1280×2772 | 203 | 270 | — | ~1440 | ~1650 |
| 1600 q80 | 739×1600 | 106 | 142 | ~57 ms | ~1440 | ~705 |
| **1280 q75 (chọn)** | **591×1280** | **76 (−63%)** | **101** | ~54 ms | **~1070 (−26%)** | **~516 (−69%)** |
| 1066 q70 | 492×1066 | 54 | 72 | ~52 ms | ~740 | ~516 |

So sánh bằng mắt trên màn hình Shopee nhiều chữ: ở 1280 q75 chữ cỡ thường kể cả dấu tiếng Việt ("Đã sử dụng", "Khoảng Giá") vẫn sắc; 1066 bắt đầu nhoè viền chữ. Gemini 3 có thể tính token ảnh theo `media_resolution` cố định thay vì theo kích thước → khi đó lợi ích chính là dung lượng truyền/ghi file (agy), không phải token.

### 1.8. ADB qua Wi-Fi vs USB + chạy thật Flash trên Grab (máy `25069PTEBG`, Android 16, 1280×2772, 2026-11-20)
Code đã có OCR `auto` + ảnh 1280 q75; model `agy:gemini-3.8-flash-low`; tắt quay video; trước mỗi lần chạy `force-stop` Grab + về Home.

**Đường truyền (đo riêng, chỉ đọc, 10 lần):**

| | Wi-Fi (`192.168.1.132:38825`) | USB (`L7HAK7UCXCXCT8WK`) |
|---|---|---|
| `adb shell echo` (trung vị / max) | 37 / 70 ms | 23 / 31 ms |
| Helper `/snapshot` XML+JPEG (trung vị / p90 / max) | 514 / 548 / 658 ms | 438 / 450 / 464 ms |
| `adb screencap` PNG | 463 ms | 407 ms |

→ USB nhanh hơn ~15% và ổn định hơn rõ; phần lớn thời gian `/snapshot` là chụp + nén trên máy, không phải truyền.

**Chạy thật (2 đề khác nhau → không so tốc độ trực tiếp):**

| | Wi-Fi — xem 3 món đầu (`d57f7120`) | USB — tới màn thanh toán (`2d0c038b`) |
|---|---|---|
| Kết quả | ✅ đúng (Phở 24 - The Sun Avenue + 3 món) | ⚠️ dừng đúng ở màn thanh toán, không đặt; **nhưng dùng món có sẵn trong giỏ từ phiên cũ ("Phở Bò Tái vừa"), không thêm "món đầu tiên"** |
| Thời gian / lượt AI / bước | 146.6 s / 10 / 18 | 153.1 s / 12 / 24 |
| Model mỗi lượt | 3.7–8.4 s | 3.8–9.5 s |
| Chụp màn hình mỗi lượt | 1.0–2.6 s | 0.9–1.9 s |
| Lượt 1 | 44.3 s (`hopper` 7.2 s + `wait_for_screen_change` 28.8 s) | 20.8 s (`hopper` 8.8 s + wait 5.0 s) |
| Input token lượt 1 → cuối (cache) | 24.7k → 53.4k (0 cached) | 25.1k → 59.6k (0 cached) |
| OCR (`auto`) | 1 lần, 1.4 s (màn tải) | 0 lần |
| Ảnh có gửi AI? | Có, mọi lượt (agy chế độ ACP gửi ảnh inline; nhãn log "screenshot skipped" là hằng số sai ở `agy_model.py`, không phản ánh thực tế) | Có, mọi lượt |

Phát hiện: (1) **vi phạm quy tắc 2.8 (trạng thái có sẵn)** — AI thấy `Basket • 1 Item` nhưng không kiểm tra món có khớp đề; (2) AI tự đổi chỉ dẫn giao hàng ("Not applicable", "Meet at lobby") để qua form bắt buộc; (3) `hopper` tốn 7–9 s mỗi lần mở app chỉ để đổi tên app → package; (4) `wait_for_screen_change(after=my_action)` có lần mất 28.8 s mới "ổn định" (màn mở đầu có banner động); (5) token tăng ~3k/lượt và **không có cache**: agy giữ nguyên mọi tin nhắn và mọi ảnh đã nhận trong phiên, nên việc ARTEMIS tự xoá ảnh/list cũ không làm agy nhỏ lại; (6) `wait_for_screen_change` tổng ~44 s/153 s (USB): mỗi lần "nhìn" là một `/snapshot` đầy đủ ~0.44 s, judge 1–2 lần + settle tới 6 lần.

### 1.9. Cùng một màn hình, gửi kiểu nào nhanh + đúng? — Gemini API `gemini-3.5-flash-lite`, free tier (2026-11-20)

Màn Grab kết quả "phở bò" (`traces/images/7db633f8c6b3…`, 1280×2772), câu hỏi đọc 6 món + giá, 2 quán (sao, số đánh giá, phí ship cũ/mới, phút), "Min. spend" chữ nhỏ → 13 tiêu chí. Mỗi kiểu 2 lần. Script: scratchpad `bench_payload.py`.

| Kiểu gửi | Ảnh (KB) | Token ảnh | Token chữ | Thời gian | Đúng |
|---|---|---|---|---|---|
| Ảnh gốc + list XML | 363 | 1078 | 1597 | 2.3–3.3 s | 13/13 |
| Ảnh 1280 q75 + list XML (**hiện tại**) | 112 | 1078 | 1597 | 2.1–3.0 s | 13/13 |
| Ảnh 960 q60 + list XML | 59 | 1078 | 1597 | 2.0–2.5 s | 13/13 |
| Ảnh 768 q50 + list XML | 38 | 1078 | 1597 | 1.7–4.6 s | 13/13 |
| Ảnh 1280 q75 + `mediaResolution=LOW` | 112 | **264** | 1597 | 2.5 s | 13/13 |
| Ảnh 1280 q75 + list XML+OCR | 112 | 1078 | 2958 | 2.0–2.5 s | 13/13 |
| Không ảnh, list XML+OCR | 0 | 0 | 2958 | 2.1–2.2 s | 12/13, 13/13 |
| Chỉ ảnh, không list | 112 | 1078 | 85 | 2.0–2.1 s | 13/13 |

Kết luận: (1) **token ảnh cố định ~1078 bất kể kích thước/độ nét** — nén ảnh chỉ giảm byte upload, không giảm token; chỉ `mediaResolution` giảm token ảnh (LOW −75%, vẫn đọc đủ trên màn này); (2) **list phần tử tốn token hơn ảnh** (XML 1597, thêm OCR +1361) → rút gọn list là chỗ giảm token lớn nhất; (3) thời gian ~2 s/lần chủ yếu theo số token output, chênh lệch input ở mức này nằm trong nhiễu; (4) gọi API trực tiếp ~2 s/lần so với ~5.7 s/lượt qua agy. Giới hạn: bài đọc, chưa đo bài chọn đúng phần tử để bấm (grounding).

### 1.10. Cùng bài trên với Qwen công ty — `Qwen3.8-27B-UD-Q4_K_M.gguf:no_think` (llama.cpp, LAN, `cache_prompt=false`, 2026-11-20)

| Kiểu gửi | Token vào | Prefill | Sinh (≈400 token) | Tổng chờ | Đúng |
|---|---|---|---|---|---|
| Ảnh 1280 q75 + XML (**hiện tại**) | 2253 | 10.7–11.0 s | 11.4 s | 28–65 s | 13/13 |
| Ảnh 960 + XML | 1953 | 7.7 s | 11.1 s | 42–60 s | 12/13 |
| **Ảnh 768 + XML** | 1797 | **6.4 s** | 11.3 s | 36–40 s | **13/13** |
| Ảnh 640 + XML | 1713 | 5.8 s | 11.4 s | 49–53 s | 12/13 |
| Không ảnh, chỉ XML | 1531 | 4.3 s | 11.9 s | 61 s | **6/13** |
| Không ảnh, XML+OCR | 2904 | 7.3 s | 13.6 s | 68–70 s | 13/13 |
| Ảnh 960 + XML+OCR | 3326 | 11.1 s | 10.7 s | 71–75 s | 13/13 |
| Chỉ ảnh 960 | 514 | 4.6 s | 12.1 s | 48–68 s | 11/13 |

Kết luận: (1) khác Gemini, **token ảnh Qwen tỉ lệ với số pixel** (1280→~720 token, 768→~270, 640→~180) và ảnh to tốn thêm thời gian bộ mã hoá ảnh → giảm pixel có tác dụng thật; 768 là điểm cân bằng trên màn này (lỗi 12/13 ở 960/640 là chữ nhỏ gạch ngang màu cam, có nhiễu); (2) **sinh output ~35 token/s → 400 token = 11 s**, chiếm phần lớn thời gian tính toán → output ngắn là đòn bẩy số 1 với Qwen; (3) prefill ~350 token/s → mỗi 1000 token chữ ≈ 3 s, nên list gọn + cache tiền tố (`cache_prompt`, system prompt cố định) rất quan trọng: system prompt Flash ~5k token ≈ 14 s nếu không cache; (4) bỏ ảnh là sai nhiều (XML thiếu giá/sao) → luôn gửi ảnh; (5) **tổng chờ 28–75 s ≫ prefill+sinh 16–22 s** → server dùng chung đang xếp hàng, cần hỏi đội vận hành số slot song song.

### 1.11. Sau khi làm list gọn + control không nhãn (cùng màn, cùng câu hỏi, 3 lần/kiểu, 2026-11-20)

| Model | Kiểu gửi | Token vào | Thời gian tính | Đúng |
|---|---|---|---|---|
| Gemini 3.5 Flash-Lite | Cũ: ảnh 1280 + list đầy đủ | 2675 (ảnh 1078 + chữ 1597) | 2.1 s | 13/13 ×3 |
| Gemini 3.5 Flash-Lite | Mới: ảnh 1280 + list gọn | 2102 (chữ **1024**, −36%) | 1.7–2.4 s | 13/13 ×3 |
| Gemini 3.5 Flash-Lite | Mới + `media_resolution=low` | **1288 (−52%)** | 1.4–3.3 s | 13/13 ×3 |
| Qwen3.8-27B (server đang đông) | Cũ: ảnh 1280 + list đầy đủ | 2253 | prefill 13.6–14.9 s + sinh 14.7 s; 1 lần 503 "no capacity" | 13/13 ×2 |
| Qwen3.8-27B | Mới: ảnh 768 + list gọn | **1297 (−42%)** | prefill **6.9–7.1 s** + sinh 14.3 s | 13/13 ×3 |

**Task thật (2026-11-20, máy `25069PTEBG` qua ADB Wi-Fi, Gemini API `gemini-3.5-flash-lite` free tier, task chỉ đọc "mở Grab → Food → tìm pho → quán đầu → báo 3 món đầu", không bấm đặt hàng):**

| Lần | Cấu hình | Thời gian task | Lượt | Model (tổng) | Token vào/lượt | Cache | Ghi chú |
|---|---|---|---|---|---|---|---|
| agy (1.8) | list đầy đủ, ảnh 1280 | 146.6 s | 10 | — | 24.7k → 53.4k | 0% | trước khi chuyển API |
| Vòng 1 | Cũ: list đầy đủ | 73.4 s | 9 | — | 9.9k → 17.1k | 43% | `hopper` 1.5 s (agy 7–9 s) |
| Vòng 1 | Mới: list gọn | 79.7 s | 12 | — | 10.1k → 18.1k | 45% | cuộn thêm 2 lần |
| Vòng 2 (`turns.jsonl`) | Cũ: list đầy đủ | 96.1 s | 11 | 56.6 s (5.1 s/lượt) | 10.7k → 18.1k | 43% | — |
| Vòng 2 | **Mới: list gọn** | **77.2 s** | 11 | **40.3 s (3.7 s/lượt)** | 10.1k → 18.4k | 44% | đúng quán, 3 món |
| Vòng 2 | Mới + `media_resolution=low` (đã gửi thật theo từng ảnh) | 134.8 s | **16** | 90.5 s (5.7 s/lượt) | 9.3k → 14.4k | 58% | cuộn vùng nhỏ 8 lần, nhìn ảnh kém → **không dùng LOW** |

Kết luận: (1) API key nhanh ~2× agy; (2) token vào mỗi lượt ~10k là **system prompt + khai báo 16 tool**, list chỉ chiếm vài trăm–1k token → giảm list không đổi nhiều token nhưng vòng 2 model nhanh hơn 1.4 s/lượt (cần thêm lần chạy để loại nhiễu mạng); (3) `low` giảm token nhưng làm model nhìn kém, thêm lượt → chậm hơn; (4) điểm nghẽn còn lại theo `turns.jsonl`: model ~52–59%, chụp màn hình sau action ~20–26%, action ~13–19%.

List gọn có thêm 7 dòng control không nhãn (6 nút "+" thêm món + nút lọc) mà dạng cũ không có. Thời gian Gemini ở mức ~2 s do output (~400 token) quyết định; Qwen giảm nửa thời gian prefill. Chưa đo trên task thật (cần cắm máy).

### 1.12. Rút gọn system prompt / mô tả tool có làm AI nhanh hơn không? — Gemini API `gemini-3.5-flash-lite`, free tier (2026-11-20)
Phần cố định mỗi lượt: system prompt Flash ~18 100 ký tự + 16 tool ~16 400 ký tự ≈ 10k token (ảnh chỉ ~1078). Gọi REST thẳng với prompt + tool thật, ảnh 1280 q75 + list gọn, đo giây của một lần gọi.

| Kiểu | Token vào | 8 màn khác nhau: TB / trung vị | Quyết định |
|---|---|---|---|
| FULL (đang dùng) | ~10.2k | 5.66 / 7.27 s | chuẩn (dùng index) |
| Mô tả tool chỉ giữ câu đầu | ~9.4k | 6.15 / 6.58 s | 2/8 màn đổi sang toạ độ / thiếu target |
| + bỏ nửa sau system prompt (mục 4–6) | ~6.4k | 5.98 / 6.41 s | 5/8 màn bấm bằng toạ độ thay vì index |

- **Không nhanh hơn**: −4k token không đổi thời gian; độ trễ **2 cụm** ~1.5–2.5 s và ~5–9 s, không phụ thuộc độ dài.
- **Cùng một payload thì luôn cùng cụm**, thêm **1 dấu cách** cuối system prompt → FULL từ ~6 s xuống ~1.5 s (3/3 lần), dấu cách trong mô tả `click` → vẫn ~6 s. ⇒ phía Google định tuyến theo nội dung request, một số máy chủ chậm (free tier). Ngoài đời mỗi lượt ảnh khác nên rơi ngẫu nhiên.
- **Kết luận**: không rút gọn prompt/tool (không lợi tốc độ, AI chọn kém hơn). Đòn bẩy thật: gửi request dự phòng (hedge) khi quá ~2.5 s, hoặc tier trả phí.

### 1.13. Cắt chờ thừa phía thiết bị — Flash, Gemini API flash-lite, máy `25069PTEBG` qua Wi-Fi ADB (2026-11-20)
Đo bằng `turns.jsonl` (mới có `obs`: settle/capture/ocr/list/persist cho từng lần chụp). Thời gian AI không so được (free tier 503/504: 9–54 lỗi/lần chạy), chỉ so phần thiết bị:

| | Trước (`base`) | Sau (`fix1`–`fix4`) |
|---|---|---|
| Chụp sau thao tác (capture, trung vị) | 0.72 s | 0.41–0.61 s (bỏ settle 0.3 s lần hai trong driver) |
| `input_text` | 2.6–3.2 s | 1.8–2.5 s (focus đọc cây UI thay chụp ảnh; poll focus thay sleep 1.0 s; xoá 1 RPC helper thay 4 lệnh `input`; kiểm dán ngay thay sleep 0.35 s) |
| Lượt cuối sau `report_task_status` | 18.7–30.3 s (+30 s nữa sau "Session ended") | 3.4–4.1 s, không còn chờ sau "Session ended" |
| Task Grab (đọc quán phở nhiều đánh giá nhất) | 501.9 s / 24 lượt (API quá tải) | 84.9 s / 11 lượt (`fix4`) |

- Chụp đôi khi 2.9–3.6 s ngay sau khi bấm chuyển trang: helper chờ luồng UI của app rảnh (app đang tải) → thời gian chờ thật, giữ nguyên.
- Tóm tắt bước chạy nền cũng gọi Gemini → cạnh tranh quota free với AI chính (khi API quá tải có lúc trễ 5–8 bước).
- Model local `qwen2.5vl:3b` (Ollama, RTX 3050 6GB): Ban đầu 0/3 màn chọn đúng do Ollama thiếu template tool calling và `context_length` mặc định 4k/8k < prompt 10k cắt mất danh sách UI. Sau khi cấu hình Modelfile với `num_ctx: 16384` + template Tool Calling (`<tools>`/`<tool_call>`) và luật index số nguyên (2026-11-20): đạt **5/5 màn chọn đúng (100% PASS)** trên trace Grab thật (`manage_app`, `click(target=3)`, `input_text(target=1, text="phở bò")`, `click(target=2)`, `click(target=7)`), thời gian trung bình **1.86 s/lượt** (100% GPU, ~4.5 GB VRAM, 49°C), hoàn toàn đủ điều kiện làm AI chính chạy offline.

### 1.14. Gửi gì để chọn đúng phần tử nhanh nhất? — ảnh vs phác thảo vs 2 tầng vs list chữ (2026-11-21/22)
Bộ test tự chứa `benchmarks/payload_grounding/` (18 lần bấm thật từ trace: Clock, Shopee, Grab, YouTube, Play Store; đã che địa chỉ/thông báo). Mỗi bài: ảnh + cây UI + ý định của agent (bỏ index/toạ độ) → model trả `{"index": N}`; chấm theo nhãn, tính cả radio/checkbox không nhãn cùng hàng. List lấy từ `format_minimal_list_with_elements` (đúng hàm Flash).

| Cách gửi | Qwen3-VL 4B local (Ollama, 17 bài\*) đúng / thời gian / token | Gemini 3.5 Flash-Lite (18 bài) đúng / token |
|---|---|---|
| Ảnh 768 + list gọn (**Flash hiện tại**) | 15/17 · 1.80 s · 1943 | 16/18 · 1925 |
| Ảnh phác thảo (wireframe đánh số) + list | 13/17 · 1.81 s · 1943 | 15/18 · 1925 |
| 2 tầng: mô tả ảnh → quyết định bằng chữ | 14/17 · 3.04 s · 2050 | 17/18 · 2095 |
| List đầy đủ, không ảnh | 14/17 · 0.83 s · 1384 | 17/18 · 1408 |
| List gọn, không ảnh | 13/17 · 0.72 s · 884 | 16/18 · 847 |
| **Nhãn + tâm** `[9] "Add alarm" @281,340` | **15/17 · 0.53 s · 605** | 16/18 · 580 |
| Chỉ nhãn `[9] "Add alarm"` | 15/17 · 0.36 s · 378 | 17/18 · 377 |

\* Qwen local chấm theo cách cũ (chỉ khớp nhãn), file kết quả bị mất khi dọn thư mục tạm — chạy lại bằng `bench.py --backend ollama` để có số theo cách chấm mới. Thời gian Gemini (free tier) dao động 1–10 s theo hàng chờ/mạng, không dùng để so tốc độ.

- **Ollama tính mọi ảnh ~1058 token** bất kể 59×128 hay 591×1280, nén q20, trắng đen, làm mờ (Ollama tự đưa về kích thước cố định) → trên Ollama nén/thu nhỏ/phác thảo ảnh **không giảm token, không nhanh hơn**; chỉ bỏ ảnh mới giảm. (llama.cpp công ty tính theo pixel — §1.10.)
- Bỏ ảnh, gửi "nhãn + tâm": nhanh hơn ~3.4×, giảm ~69% token vào, đúng ngang ảnh trên cả 2 model. Phác thảo tốn như ảnh mà kém nhất; 2 tầng chậm nhất.
**Chạy lại trên Colab T4 — cùng model `qwen3-vl:4b-16k@53a23302b5c9`, 18 bài, cách chấm mới, thêm 3 chế độ OCR (2026-11-22).** `wall` gồm ~0.5 s tunnel SSH; `prefill`/`gen` phía server; OCR = `local_ocr` của Flash chạy CPU laptop:

| Cách gửi | Đúng | wall | prefill + gen | OCR | Token vào |
|---|---|---|---|---|---|
| Ảnh 768 + list gọn (Flash hiện tại) | 17/18 | 2.60 s | 1.80 + 0.13 | – | 1930 |
| Phác thảo + list | 16/18 | 2.58 s | 1.80 + 0.13 | – | 1929 |
| 2 tầng (cùng model mô tả → quyết định) | **18/18** | 4.46 s | 2 lần gọi | – | 2044 |
| List đầy đủ | 16/18 | 1.43 s | 0.77 + 0.14 | – | 1367 |
| List gọn | 16/18 | 1.20 s | 0.52 + 0.13 | – | 871 |
| **Nhãn + tâm** | **18/18** | **1.02 s** | 0.36 + 0.13 | – | **604** |
| Chỉ nhãn | 17/18 | 0.82 s | 0.22 + 0.12 | – | 376 |
| **Chỉ OCR, không cây UI** (giả lập desktop) | 11/18 | 0.94 s | 0.37 + 0.13 | 0.70 s | 621 |
| Chỉ OCR + ảnh 768 | 11/18 | 2.42 s | 1.63 + 0.14 | 0.70 s | 1670 |
| Cây UI + OCR gộp (Flash `ocr.mode=always`) | 17/18 | 1.41 s | 0.70 + 0.14 | 0.65 s | 1244 |

- "Nhãn + tâm" tiếp tục tốt nhất: đúng 18/18, nhanh hơn ảnh ~2.5×, token −69%.
- **Chỉ OCR không đủ** (11/18): 4/7 lỗi là đích là **icon không chữ** (nút "+" Add alarm ×2, kính lúp Search, Home) — OCR không tạo ra phần tử nào để chọn; thêm ảnh cũng không cứu được (11/18) vì AI thấy icon nhưng không có index để trả. Còn lại: 2 dòng "Bình Thường" trùng chữ (chọn sai hàng), chữ trong ảnh thumbnail. Model OCR Latin làm mất dấu tiếng Việt. → Cho desktop không có cây accessibility cần thêm **dò icon** (vd. OpenCV/model nhỏ) bên cạnh OCR; trước đó nên dùng cây accessibility của OS (Windows UIA, macOS AX, Linux AT-SPI) khi có.
- Gộp OCR vào cây UI: +1 bài đúng so với list gọn nhưng +373 token và +0.65 s OCR mỗi lần nhìn → giữ `ocr.mode="auto"` (chỉ khi cây nghèo).

- Giới hạn: chỉ có bài nhắm phần tử **có nhãn**; ý định do agent đã thấy ảnh viết ra → chưa đo icon không nhãn, màu/hình, và việc tự lập bước tiếp theo khi không có ảnh.
- ⚠️ Các bảng trên có lỗi: 8/18 màn emulator 720×1280 bị khai 1280×2772 → toạ độ list/tâm/wireframe lệch (kết quả cũ ở `results/archive_v1/`). Đã sửa; số mới ở bảng dưới.

**Bộ mở rộng 52 bài (18 gốc + 34 bài khó viết tay, đáp án là vùng pixel đã kiểm trên ảnh), Colab T4 `qwen3-vl:4b-16k@53a23302b5c9`, 2026-11-22.** Nhãn bài khó: icon 18, unlabeled (đích không có nhãn trong cây UI) 16, spatial ("tab thứ 4", "mục cuối") 19, relation ("nút + của món X", "công tắc của báo thức 9:00") 10, toggle 2, dup_label 2.

| Cách gửi | Tổng | Gốc /18 | Khó /34 | Không nhãn /16 | Quan hệ /10 | wall | Token |
|---|---|---|---|---|---|---|---|
| **Ảnh 768 + list gọn (Flash hiện tại)** | **48/52** | 17 | **31** | 13 | **10** | 2.72 s | 1872 |
| Nhãn + tâm + ảnh thật **vẽ khung + số** (set-of-marks) | 46/52 | 15 | **31** | **14** | **10** | 2.49 s | 1652 |
| Nhãn + tâm + ảnh thật | 44/52 | 16 | 28 | 10 | 9 | 2.52 s | 1636 |
| Cây UI + OCR gộp (list gọn) | 42/52 | 17 | 25 | 8 | 6 | 1.61 s + OCR 0.66 | 1582 |
| 2 tầng | 41/52 | 18 | 23 | 6 | 6 | 4.53 s | 1995 |
| Wireframe + list gọn / + nhãn + tâm | 40/52 | 15 / 16 | 25 / 24 | 8 / 6 | 5 | 2.3–2.6 s | 1650–1890 |
| List gọn, không ảnh | 38/52 | 16 | 22 | 5 | 5 | 1.15 s | 814 |
| Nhãn + tâm, không ảnh | 38/52 | **18** | 20 | 3 | 5 | **0.99 s** | 584 |
| Chỉ nhãn | 36/52 | 18 | 18 | 2 | 4 | 0.82 s | 374 |
| Không cây UI: OCR + icon OpenCV + ảnh đánh số | 29/52 | 12 | 17 | 6 | 4 | 2.63 s + 0.71 | 1874 |
| Không cây UI: OCR + icon OpenCV | 26/52 | 12 | 14 | 6 | 3 | 1.15 s + 0.71 | 822 |
| Không cây UI: chỉ OCR | 23/52 | 12 | 11 | 4 | 3 | 1.13 s + 0.71 | 662 |

- **Sửa kết luận cũ:** "nhãn + tâm không ảnh" chỉ tốt khi đích **có chữ** (18/18 bài gốc); với icon/không nhãn/quan hệ nó rơi xuống 20/34 (không nhãn chỉ 3/16) — không ảnh thì model không biết phần tử `""` nào là công tắc, nút +, mũi tên. **Ảnh thật là cần thiết cho mọi app**; cách Flash đang làm (ảnh 768 + list gọn) đúng nhất (48/52).
- **Vẽ khung + số lên ảnh thật** (gợi ý "vẽ cạnh" của anh lead) giúp đúng ở bài khó (31/34, không nhãn 14/16 — tốt nhất) nhưng che chữ nên tụt ở bài gốc (15/18). **Wireframe không giúp** (40/52, không nhãn 6–8/16): khung không có hình icon/ảnh, chỉ lặp lại toạ độ đã có trong list.
- Chiến lược lai mô phỏng trên số đã đo (không gọi thêm): "≥3 phần tử không nhãn → ảnh đánh số, ngược lại chỉ chữ" 44/52, trung bình 1.79 s; "≥5" 41/52, 1.49 s; "chỉ chữ, nếu model chọn phần tử không nhãn thì hỏi lại kèm ảnh" 40/52, 1.40 s → **không cách lai nào bằng gửi ảnh luôn** (48/52, 2.70 s).
- **Thêm 4 cách (cùng 52 bài, 2026-11-22):** list gọn + ảnh thật **chỉ vẽ khung & số lên phần tử không nhãn** (`compact_somU`) **49/52** (gốc 16/18, khó 33/34, không nhãn 15/16, vị trí 19/19), 2.47 s, 1896 token — cao nhất. "Nhãn + tâm" bản cũ thua vì chỉ lấy chữ: phần tử không nhãn thành `""`, mất `(toggle)`/`checked:false` mà list gọn có; bản sửa giữ loại/trạng thái (`center2_shot`) đạt 47/52 với 1674 token (−200) và 2.27 s (−0.45 s) so với ảnh + list gọn (48/52). Không ảnh, bản sửa (`center2`) 40/52. Chênh 47–49/52 là 1–2 bài, mỗi bài chạy 1 lần → cần thêm bài/lần chạy trước khi đổi Flash; hướng đáng làm: Flash đánh số phần tử không nhãn lên ảnh gửi AI.
- **Wireframe trắng đen có chữ** (`wire_text`: mỗi khung ghi nhãn hoặc loại/trạng thái, ImageView ghi `[image]`; + list gọn) 44/52 (gốc 17/18, khó 27/34, không nhãn 9/16, quan hệ 6/10, công tắc 0/2), 2.43 s, 1905 token: hơn wireframe rỗng (40/52) nhưng kém ảnh thật mà tốn token như ảnh. Cây UI ARTEMIS lưu thường **không có nút ảnh** (vd. Grab: ảnh món không có trong 53 nút) → không biết chỗ nào là ảnh để ghi chú. Chỉ đáng cân nhắc khi không được gửi ảnh thật ra ngoài (riêng tư).
- **Sửa đề + gợi ý "gần chữ nào" (2026-11-22):** 2 bài gốc có câu lệnh lỗi (`case_13` bị cắt "…Now", `case_03` cho phép nhiều đáp án) đã viết lại → mọi cách có ảnh đều đúng 2 bài này. Số trên 52 bài: `compact_somU` **51/52** (chỉ sai `hard_09`: icon chia sẻ trong suốt đè trên ảnh, model 4B nhầm sang mũi tên/"⋮"), ảnh + list gọn 49/52, nhãn + tâm có loại + ảnh 48/52. Thêm `near "<chữ>"` cho phần tử không nhãn (chữ cùng hàng, hoặc 1–2 dòng ngay dưới cùng cột): không ảnh 40→43/52, wireframe có chữ 44→**46/52** (quan hệ 6→10/10) — nhưng **với ảnh thật lại kém đi** (51→47/52; gợi ý sai như icon trên thanh trên "near 99+" làm lệch). Wireframe rỗng đã xoá.
- **OCR nhiễu**: 35% dòng OCR nằm ngoài mọi phần tử (giờ status bar, chữ in trên ảnh sản phẩm/banner; màn nhiều ảnh 45–64%). Lọc chung (status bar, độ tin cậy < 0.8, 1 ký tự) lại **tệ hơn** (24→17/52) vì bỏ cả chữ tiếng Việt độ tin cậy thấp → vấn đề chính của OCR là thiếu icon và loại phần tử, không phải nhiễu.
- **Gemini 3.5 Flash-Lite (free tier, 6 cách gửi × 52 bài, 2026-11-22)** so với Qwen3-VL 4B: list gọn + ảnh đánh số phần tử không nhãn 50/52 (Qwen 51); ảnh + list gọn 46/52 (49); nhãn + tâm có loại + ảnh 51/52 (48); wireframe có chữ + gần chữ **52/52** (46); **nhãn + tâm + gần chữ, KHÔNG ảnh 51/52** (43), 648 token; OCR + icon v2 + ảnh đánh số icon 42/52 (35). → Với model mạnh hơn, **list chữ có loại/trạng thái + gợi ý "gần chữ nào" gần như đủ, không cần ảnh** (nhanh, ít token); khoảng cách ở Qwen 4B chủ yếu do sức model. Cần đo trên Qwen công ty (27B) để chọn: nếu đúng như Gemini thì Flash có thể mặc định gửi list chữ, chỉ gửi ảnh khi cần.
- **Wireframe v2** (chữ vừa khung, vùng ảnh tìm trên ảnh chụp ghi `[image]`; đo trên GPU laptop): 44/52 — vẽ giống hơn nhưng không đúng hơn v1 (46/52).
- **OCR so với list XML** (18 màn): nhãn khớp 152/407 (37%); 131 trống (nhãn là mô tả icon, không có chữ trên màn), 104 sai/mất chữ tiếng Việt (model Latin bỏ ạ/ấ/ị/ở: "sạc"→"sc"), 13 gộp chữ; phần tử không nhãn: 46/76 có khung "(icon)" không tên, 30 bỏ sót; 0 loại/trạng thái; nhiễu 35% dòng OCR, 60% khung icon. Hướng sửa: đặt tên icon (model nhỏ), model OCR tiếng Việt, lọc khung icon nằm trong vùng ảnh.
- **Sửa đề + wireframe lai (2026-11-23):** viết lại 6 câu lệnh gốc mơ hồ/nhiều bước (`case_01,04,07,09,10,14`, câu gốc giữ ở `instruction_original`), đo lại mọi cách gửi trên Qwen local (cùng digest) và Gemini. Wireframe v2 thêm lớp che (phần tử sau menu/dialog vẽ mờ, theo cờ "overlaps" của list Flash), bỏ khung cha trùng chữ, chữ ngắn trong khung hẹp. **Wireframe lai** (`wire_hybrid`: chữ vẽ lại, phần phức tạp — phần tử không nhãn, vùng ảnh — dán pixel thật có số) **49/52** (không nhãn 15/16, quan hệ 10/10) = ngang ảnh + list gọn, hơn wireframe có chữ (47) và v2 (46); vẫn sau ảnh thật đánh số phần tử không nhãn (51/52). OCR lai (chữ OCR vẽ lại + icon dán pixel thật) 33/52 < OCR + icon + ảnh đánh số (37/52): vẽ lại chữ OCR làm mất thông tin hình.
- **Phần tử không có trong cây + gộp OCR (2026-11-23, Qwen local, ctx 16k, 56 bài = 52 + 4 bài `tree_*`: nút "Confirm address" của Grab và 3 icon thanh trên mà cây UI không khai):** list gọn + ảnh đánh số 51/56 nhưng **0/4** bài `tree_*`. Gộp toàn bộ OCR như Flash `ocr.mode=always` (+ ảnh đánh số) 45/56 (tree 1/4), thêm icon ngoài cây 46/56 (tree 2/4): bắt được vài phần tử nổi nhưng nhiễu OCR (chữ trong ảnh) làm tụt bài khác, +700 token, +1 s. **"Lấp chỗ trống"** (`gapfill_somU`: giữ nguyên list cây, chỉ thêm dòng OCR/icon nằm ngoài mọi phần tử và ngoài vùng ảnh; trung vị +5 phần tử/màn) **50/56**, tree 2/4, bài khó 34/38 (cao nhất), không nhãn 15/16; mất 2 bài gốc (thêm icon nhiễu); 2.99 s + OCR 0.72 s, 2237 token. → Nếu muốn bắt phần tử nổi, gộp OCR có chọn lọc tốt hơn gộp toàn bộ; cần bộ tìm vùng ảnh tốt hơn để bớt nhiễu ở màn nhiều ảnh (Shopee/YouTube vẫn thêm 46–68 phần tử).
- **Đánh số v2 (2026-11-23, Colab T4 `53a23302b5c9`, 56 bài):** 1 icon 1 số (khung chồng > 60% chỉ đánh 1 lần), số nhỏ hơn (~1.8% chiều rộng) đặt ngoài khung, không đè số khác. **XML + lấp chỗ trống + đánh số v2 51/56** (bài khó 35/38, icon 19/21, không có trong cây **3/4**, 2.31 s + OCR 0.72 s, 2259 token) — tốt nhất kể cả phần tử nổi; list gọn + đánh số v2 49/56 (bản cũ 51/56, số nhỏ hơn hơi bất lợi khi không có icon nhiễu). Trên Colab: wireframe lai 49/56 2.21 s, wireframe v2 47/56 2.23 s, ảnh + list gọn 49/56 2.65 s.
- **Gợi ý quan hệ thay "gần chữ nào" (2026-11-23, Colab T4, 56 bài):** `contains "X"` / `same row as "X", left|right of it` / `above|below "X"` / vùng `top bar, right`, không ghi số px. Không ảnh: 43/56 (gần chữ 44, không gợi ý 42) → không hơn. Có ảnh, chỉ gợi ý cho dòng OCR/icon thêm vào (dòng của cây bỏ gợi ý): 51/56 = bản gợi ý mọi dòng, **ít hơn ~95 token và nhanh hơn ~0.18 s** → giữ nguyên tắc "có ảnh thì không gợi ý dòng của cây".
- **Gửi chữ trước, model tự xin ảnh (`center2_ask`, 2026-11-23, 56 bài):** nhãn + tâm + gợi ý quan hệ, không ảnh, cho phép trả `{"need_image": true}` khi không chắc. **Qwen 4B (Colab):** chỉ xin ảnh 2/56, **tự tin trả lời sai 12/56** → bộ định tuyến 42/56, 1.35 s (gửi ảnh luôn: 51/56, 2.40 s) → **không dùng được với 4B**. **Gemini Flash-Lite:** xin ảnh 3/56 (đúng các bài `tree_*` mục tiêu không có trong cây), chỉ sai 1 bài (tự tin) → chữ trước + lùi về XML/lấp chỗ trống/ảnh v2 **55/56, trung bình 1.01 s** (luôn gửi ảnh: 56/56, 1.70 s). Trace thật (45 trace, 785 bước có cây): **50% bước cùng màn hình với bước trước** (Jaccard nhãn ≥ 0.8), 6% đổi nhỏ, 39% màn mới. → Chữ trước chỉ áp dụng cho model biết tự xin ảnh (Gemini / có thể Qwen 27B — cần đo); với Qwen 4B giữ ảnh mỗi bước.
- **Thử trên máy thật — Grab đặt món tới nút Place Order (không bấm), Flash + Gemini 3.5 Flash-Lite API, 1 key, máy `25069PTEBG` (2026-11-23):** (a) *Bỏ ảnh khi list không đổi* (`skip_unchanged`, thử rồi **gỡ bỏ**): mỗi lượt không nhanh hơn (2.94 s so với 2.83–3.03 s; ảnh ~1k / ~20k token mỗi lượt) và **gây báo xong sai** — viền đỏ "bắt buộc" chỉ đổi màu, list chữ y nguyên → bỏ ảnh đúng lúc cần, Explorer chọn nút "Place Order" của màn hình bị che. (b) Lỗi kẹt ở tấm "Address details": nút "Confirm address" không có trong cây, cây trộn màn checkout bên dưới, AI bấm nhầm control không nhãn dẹt (nút đổi thanh toán) 6 lần → 15–20 lượt kẹt. **Sửa** (list gọn biết tấm đè, xác minh bằng OCR + lấp chỗ trống OCR + ghi chú control bị cắt): bước này 8 lượt, cả task **29 lượt / 201 s** (trước 38–43 lượt / 272–293 s), tới đúng trang Place Order. (c) Máy tắt vị trí → Grab hỏi địa chỉ, model bịa "Orchard Road" (Singapore) → thêm luật prompt "không bịa dữ liệu cá nhân".
- **Desktop không cây UI**: OCR + dò icon OpenCV chỉ 26–29/52 (bộ dò bỏ sót nút "+" đè trên ảnh, icon mảnh "⋯") → chưa dùng được; ưu tiên cây accessibility của OS (UIA/AX/AT-SPI), OCR + dò icon chỉ là phương án cuối và cần bộ dò tốt hơn (model dò icon).

### 1.15. App workflow — emulator `Grab_API34` (720×1280, Android 14), app Đồng hồ, Qwen3-VL 4B (Colab T4, `qwen3-vl:4b-32k`), 2026-11-26
Tác vụ: "thêm thành phố X vào đồng hồ thế giới". Workflow ghi từ 1 phiên Madrid (4 bước: nút "+" nav → gõ X slot → phím tìm trên bàn phím nav → chọn kết quả slot).

| Lần | Chế độ | Lượt AI | Thời gian | Autopilot | Ghi chú |
|:--|:-:|:-:|:-:|:--|:--|
| Madrid | ghi | 7 | 84 s | — | AI tự mở app |
| Lagos | off, app mở sẵn | 9 | 98 s | — | đối chứng |
| Kathmandu | replay, app mở sẵn | 3 | 46 s | 2 bước (+, gõ), bàn giao khi màn kết quả chưa khớp | thành công |
| Lima | replay (trước sửa) | 4 | 58 s | 1 bước, dừng vì nhiều kết quả "Lima" | thành công |

Lỗi tìm ra khi chạy thật và đã sửa (mỗi lỗi có unit test): (1) nút nổi đè danh sách bị coi là mục danh sách; (2) màn tìm kiếm thưa (4 node) bị loại khỏi so khớp → chấp nhận ≥ 3 node nếu ≥ 2 resource-id; (3) vân tay bị bàn phím ảo (~40 phím) chi phối → chỉ node app foreground; (4) ô lưới / kích thước lệch khi bàn phím đổi cỡ cửa sổ, số dòng kết quả khác nhau → vân tay bố cục (id không kèm vị trí, có/không thay số lượng, dòng lặp gộp); (5) autopilot bấm mà không xác nhận được màn → trước đây không báo AI → nay luôn quan sát lại + báo; (6) **quay về màn đầu sau khi xong → autopilot làm lại từ đầu** → chỉ đi tiến trong 1 lần chạy; (7) **chọn nhầm "Reykjavik, MB, Canada"** (bản Iceland viết "Reykjavík") — kiểm màn đích không bắt được → so khớp bỏ dấu + danh sách ≥ 2 mục luôn giao AI. Chưa đạt cổng V5.9(a) "0 bấm sai không phát hiện" trước sửa (7); sau sửa chưa đủ số lần chạy để kết luận.
**Đợt test mở rộng (2026-11-26 chiều, sau chốt vòng lặp, chờ UI đứng yên, màn kết thúc; Qwen3-VL 4B, app mở sẵn):**

| App / tác vụ | Chế độ | Lượt AI | Thời gian | Ghi chú |
|:--|:-:|:-:|:-:|:--|
| Đồng hồ — Dublin | replay | 2 | 59 s | autopilot 3 bước, dừng ở danh sách nhiều mục → AI chọn |
| Đồng hồ — Prague | replay | 3 | 48 s | autopilot 3 bước |
| Đồng hồ — Athens | off | 6 | 71 s | đối chứng |
| Đồng hồ — Lagos | off | 9 | 98 s | đối chứng (lần trước) |
| Đồng hồ — hẹn giờ 5 phút | replay | 5 | 138 s | khác loại tác vụ: bộ chọn trả none, autopilot 0 thao tác (đúng) |
| Danh bạ — tạo liên hệ | replay/off | — | — | Qwen thất bại cả 5 lần (gõ nhầm, bấm mãi ô Tên); chốt vòng lặp dừng sau 1–3 phút; không có lần thành công để ghi |
| Chrome — tìm "weather in X" | replay ×4 | 4–5 (1 lần 15) | 59–71 s | không lợi: trang kết quả web khác nhau theo truy vấn (vân tay 0.70–0.77 < τ) và ô gợi ý là judgement → autopilot dừng an toàn; lần 15 lượt do lỗi "chỉ đi tiến theo thứ tự file" (đã sửa: chỉ chặn bước đã chạy) + Qwen xoá chữ vừa gõ |
| Chrome — tìm "weather in X" | off ×2 | 5 | 60–61 s | đối chứng |

Kết luận: autopilot giúp rõ ở luồng native lặp lại (Đồng hồ: 2–3 lượt / 48–59 s so với 6–9 lượt / 71–98 s); với web không có lợi nhưng không gây sai. 0 lần autopilot bấm sai không phát hiện sau các bản sửa. Lỗi LLM "invalid character" (Ollama không parse được tool call của Qwen) trước đây làm phiên treo ở trạng thái Paused → nay hỏi lại kèm lời nhắc, 3 lần liên tiếp → failed.

Giới hạn Qwen 4B quan sát được (không do autopilot): lặp gõ lại / bấm lại cùng điểm hàng chục lượt khi tắt hỏi người dùng; mở app qua ô tìm kiếm launcher thay vì `manage_app`.

### 1.16. Context `frozen` vs `scrub` — emulator `Grab_API34` (720×1280, Android 14, `-gpu swiftshader_indirect`), `qwen3-vl:8b-32k` (Colab T4), workflow off, 2026-11-29

| Trace | Chế độ | Tác vụ | Lượt | LLM/lượt | Cache (bộ dò S+H) | Kết quả |
|:--|:-:|:--|:-:|:--|:--|:--|
| `77a686fc` | frozen | Danh bạ: tạo "Lan Pham" + số | 17 (dừng tay) | 7,3–9,4 s (lượt 1: 50 s vì L-064) | 17/17 `appended_only` | thất bại: model tìm ô "Last name" không tồn tại (app chỉ có ô "Name"), không do context |
| `930b39a3` | frozen | Đồng hồ: thêm Helsinki | 11 | 9,3–11,8 s (lượt 1: 16 s) | 11/11 `appended_only` | ✅ |
| `0157f188` | scrub | Đồng hồ: thêm Lisbon | 2 | — | — | không so được (Lisbon có sẵn) |
| `a04f46b4` | scrub | Đồng hồ: thêm Nairobi | 6 | lượt 2–5: 7,4–9,7 s; **lượt 6: 22,5 s** | lượt 6 `prefix_broken` tại message 1 (1/13) | ✅ |

- Xác nhận giả thuyết KE_HOACH_CONTEXT_FLASH Mục 1: ở `scrub`, lượt 6 (ảnh ở độ sâu 6 bị xoá) làm trượt cache ngay sau system prompt → ~2,5× thời gian lượt. `frozen` không trượt lượt nào trên 28 lượt, thời gian lượt phẳng.
- Mỗi ô 1 lần chạy, tác vụ ngắn (≤ 17 lượt): chưa đủ để kết luận tỷ lệ hoàn thành; chưa chạy bài cuộn dài + chọn tuỳ chọn (Mục 4 kế hoạch).
- **Bài cuộn dài + bật tuỳ chọn (Settings → System → Date & time → "Use 24-hour format", frozen, 2026-11-30):**

| Trace | Lượt | Kết quả | Nguyên nhân / lỗi tìm ra |
|:--|:-:|:--|:--|
| `ad2d9dc8` | 23 | thất bại (chốt vòng lặp) | vuốt sai chiều; vuốt hỏng không vào "Already tried" (L-067) |
| `fdbc0605` | 14 | ✅ sau 1 câu hỏi (trả lời custom) | hàng 24h `enabled:false`, kết quả không nói (L-068) |
| `400d4495` | 15 (dừng tay) | — | Settings trả cây rỗng chữ (môi trường); chữ ký tính chữ OCR (L-069) |
| `9e2d28c3` | 13 | thất bại | cây accessibility trễ sau vuốt (L-070) |
| `aab8ace4` | 14 | ✅ sau 1 câu hỏi (trả lời auto) | L-068 giúp model tự tắt "Use locale default"; báo sai "(no visible change)" (L-071) |

Mọi lượt ở 5 phiên đều `appended_only`, LLM 7–10,5 s/lượt. Các lỗi L-067…L-071 đã sửa sau đó, chưa chạy lại toàn bộ sau bản sửa cuối.
- **Sau L-072…L-075 (2026-12-01), cùng code, workflow off, không còn workflow lưu trên máy:**

| Trace | Model | Bài | Lượt | Kết quả | Ghi chú |
|:--|:--|:--|:-:|:--|:--|
| `56f78a48` | Qwen3-VL 8B | 24h | 13 | ✅ không hỏi | lượt 10 chặn bấm hàng khoá (L-072) → lượt 11 tắt "Use locale default" → lượt 12 bật; LLM 8–14 s/lượt |
| `807a05a3` | Gemini 3.6 Flash | 24h | 12 | ✅ không hỏi | vuốt `up` đúng ngay từ đầu; 2–6 s/lượt |
| `d312b243` | Qwen3-VL 8B | Bold text | 22 (dừng tay) | ✗ | vuốt `down` ở đỉnh, bấm nhầm "Preview", hỏi rồi lặp hỏi 10 lượt (L-073, L-074); Colab chậm còn ~5 tok/s (17 s/lượt) |
| `adcbce03` | Qwen3-VL 8B | Bold text | 16 | ✗ Loop detected | tự đảo chiều vuốt hoạt động nhưng model dao động up/down; bấm dòng OCR dưới thanh điều hướng 3 lần (L-075) |
| `6817ca78` | Gemini 3.6 Flash | Bold text | 9 | ✅ không hỏi | lượt 1–4 chậm 18–35 s (thinking), sau đó 2–8 s |
| `18cd37b4` | Gemini 3.1 Flash Lite | Bold text | 11 | ✅ không hỏi | vuốt `up` đúng ngay; ~2 s/lượt |
| `d369e9dc` | Gemini 3.1 Flash Lite | 24h | 13 | ✅ không hỏi | 1 lần chặn bấm hàng khoá (L-072) rồi tự tắt "Use locale default"; ~2 s/lượt |
| `cada99e4` | Qwen3-VL 8B | Bold text | 10 | ✅ không hỏi | lần này vuốt `up` đúng; "Bold text" không có trong list → index 17 sai (list 1–15) → tự bấm toạ độ công tắc [840,950] thành công; 9–11 s/lượt |

| `f14864e2` | Qwen3-VL 8B | Bold text | 9 | ✅ | **quy ước cuộn (L-076)**: 3 lần `down` đều đúng; 7–13 s/lượt |
| `a50daf32` | Qwen3-VL 8B | 24h | 11 | ✅ | quy ước cuộn + chặn hàng khoá; trước đây 13 lượt |
| `964d5840` | Gemini 3.1 Flash Lite | Bold text | 9 | ✅ | quy ước cuộn; ~2 s/lượt |
| `48564f66` | Gemini 3.1 Flash Lite | 24h | 18 | ✅ | ở home gửi `up` theo thói quen → mở thanh thông báo nhiều lần |
| `faa3b21d` | Gemini 3.1 Flash Lite | 24h | 14 | ✅ | sau chặn cuộn trên màn cố định: lần đầu bị chặn → `manage_app` |
| `9d3867b1` | Qwen3-VL 8B | Tạo danh bạ | 12 | ✗ Loop | chặn nhầm `input_text` sau click; OCR đọc phím bàn phím; mở nhầm dialer (L-077) |
| `b7d37ee7` | Qwen3-VL 8B | Tạo danh bạ | 14 | ✗ | ô "+1" không được đánh dấu ô nhập; chặn cuộn chặn nhầm form Compose (L-077) |
| `7e7a8f39` | Qwen3-VL 8B | Tạo danh bạ | 9 | ✗ | cuộn vạch qua bàn phím → gõ trượt "Hi" vào Name (L-077) |
| `e60b1cec` | Qwen3-VL 8B | Tạo danh bạ | 12 | ◐ lưu được, thiếu họ | tên/phone/email: "Tuan" / đúng / đúng; báo xong sai (thiếu "Pham") |
| `9ac2d227` | Qwen3-VL 8B | Tạo danh bạ | 10 | ✅ | sau L-077/L-078: given=Tuan, family=Pham, phone, email đúng trong DB; không hỏi người dùng |
| `3e84ac50` | Qwen3-VL 8B | Shopee tìm "tai nghe bluetooth" (máy thật, chỉ xem) | 8 | ✗ | báo completed sai: từ khoá gõ lặp (L-079) và bấm thẻ quảng cáo vào trang shop thay vì sản phẩm; không chạm giỏ/mua |

Nhánh chặn L-075 chưa được kích hoạt trên thiết bị (ở `cada99e4` dòng "Bold text" không xuất hiện dưới dạng OCR sát mép). Model so sánh Gemini mặc định từ nay: `gemini-3.1-flash-lite` (3.6 Flash nhanh hết hạn mức).
- Probe token-level `scripts/probe_prefix_cache.py` chưa chạy: trace mới lưu step trong DB, thư mục `steps/` rỗng → script chưa đọc được.

## 2. TRẠNG THÁI TRIỂN KHAI (đến bản 3)

| Hạng mục | Trạng thái | Ghi chú |
|:--|:-:|:--|
| **Đo quãng cuộn form bằng ảnh** (L-297) | ✅ Xong, đã chạy máy thật | Ảnh quyết định vị trí màn, tên hàng kiểm chéo. 23 ca mới. |
| **Tick form nhiều nhóm trùng tên, giá, tiêu đề hai dòng, mục chọn sẵn** (L-299 đến L-302) | ✅ Xong, đã chạy máy thật | Combo 5 ly 3/6 → 6/6. 2305 test đạt. |
| **Danh sách món, quán, sản phẩm đúng tên, đủ mục, không trùng** (L-303) | ✅ Xong, đã đọc trên máy thật | Shopee 0/8 → 8/8 và 12/12, Grab 20 quán và 20 món qua 6 lượt đọc; 2324 test đạt. Test: `test_flash_list_cards.py`. |
| **Số tiền, trang đang tải, ghi chú có sẵn** (L-304 đến L-308) | ✅ Xong, ghi chú và số lượng đã chạy máy thật | 23/23 số tiền lệch được sửa đúng; 10/10 trang tải, 0 báo nhầm. |
| **Kiểm an toàn, tên món, thẻ địa chỉ** (L-309 đến L-311) | ✅ Xong, chưa chạy lại trên máy thật | Test từ ảnh của run `fdfbd945`; dấu *: 29/29 đúng trên 1.047 màn cũ. |
| **Phát lại lượt AI (P0) và 5 lỗi của run `e4b84fe7`, `b221a7f3`** (L-320 đến L-325) | ✅ Xong, chưa chạy lại trên máy thật | Test từ màn hình thật của hai run; 224 cú bấm cũ, chỉ cú lỗi đổi. |
| **Toạ độ pixel, combo chưa đủ, mục bắt buộc, note** (L-312 đến L-319) | ✅ Xong, chưa chạy lại trên máy thật | Test từ màn hình của run `409329d1`. |
| **Bản đồ form theo đoạn** (L-295, L-296) | ✅ Xong | 8 ca mới về OCR, tách đoạn, hàng ghim và quãng tự cuộn. |
| **Thẻ form khi cuộn đến cuối** (L-293, L-294) | ✅ Xong | Kiểm neo và từng hàng trước khi cuộn bù, bỏ mô tả trùng tên. 4 ca mới, đối chiếu điều kiện dừng trên 109 probe đã lưu. |
| **Chống lặp vô hạn Flash** (chốt vòng lặp theo nội dung màn + thao tác) | ✅ Xong | Bản 3.11; bắt 2/2 vòng lặp thật, chặn nhầm 1/57 phiên offline; chưa chạy lại trên máy (Colab hết giờ) |
| **Đổi key khi Gemini treo** (L-287) | ✅ Code + test, chờ chạy lại trên máy | 9 ca đỏ → xanh |
| **OCR đọc bịa: chữ Hán, dấu giá, ký hiệu, chữ lạ** (L-288 … L-292) | ✅ Code + test, chờ chạy lại trên máy | `test_flash_run_36ef56da.py`, `test_ocr_second_look.py`; so 138 ảnh trước/sau |
| **8 lỗi của run 758919ec** (L-276 … L-283) | ✅ Code + test, chờ chạy lại trên máy | Toàn bộ test nhanh: 2168 đạt, 0 đỏ. So hàng trên 293 cặp ảnh cũ: bắt 22/22 lần hàng dời, 0 báo nhầm trong 258 lần đứng yên |
| **Đưa bộ đọc ảnh → SVG vào gói** (L-275) | ✅ Xong | Cài từ wheel ngoài repo đọc được màn; so SVG, danh sách phần tử và điểm bấm trước/sau bằng `benchmarks/svg_snapshot.py`: 126 màn, 147 lần đọc, 0 khác |
| **Chờ UI đứng yên** (thay settle cố định, Flash) | ✅ Xong | Bản 3.11; 0.7–1.8 s/thao tác trên emulator |
| **Tối ưu Context & KV Prefix Cache cho Flash (`agent.flash.history`, P0–P5)** | ✅ Code + unit test offline xong (mặc định `"frozen"`), chờ probe Ollama/Colab | Bản 3.14 (`docs/KE_HOACH_CONTEXT_FLASH.md` v3): `history_context.py`, `probe_prefix_cache.py`, `frozen_history` trên `TranscriptLedger`, `ScreenMemoryTracker` + tín hiệu thị giác P2 v4, nén tất định 0-LLM & tách `[S]`; 13/13 unit test mới pass; hồi quy 997 pass / 2 fail có sẵn. |
| **App workflow** (ghi luồng + autopilot phát lại có kiểm màn đích, Flash, cờ `agent.flash.workflow.mode`) | ✅ Code + unit test W0–W4 xong (mặc định off), chờ `W5` emulator | Bản 3.10 + 3.12 (`docs/KE_HOACH_APP_WORKFLOW.md` v6): 82 unit test workflow; offline W0 `0` lỗi bấm sai không phát hiện trên 33 phiên; hồi quy 1028 pass, 2 fail có sẵn. |
| **A.** Làm mới session agy (≥ 80k **và** tăng ≥ 15k; trần cứng 120k) | ✅ Xong | Đã thấy chạy đúng trong trace cờ vua |
| **C.** Settle theo loại action (`manage_app` 1500ms, ENTER 1000ms, còn lại 400ms) | ✅ Xong | |
| **Không đưa trang đang tải cho AI + kiểm cú vuốt trên trang đã đổi** (L-215) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.35; `mcp/loading_wait.py` (poll ảnh nhẹ), `stale_field_guard.ensure_page_unmoved`; 16 test mới |
| **Bỏ guard "trang món sai" L-207** (L-215) | ✅ Xong | Bản 3.35; 3/3 lần chặn trên trace là chặn nhầm |
| **Form nhiều nhóm giống nhau: ghép màn, tiêu đề làm chuẩn, huỷ "đã tick" sai, hướng cuộn** (L-217) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.36; fixture ảnh thật `21687d99` + 4 test |
| **Thông báo nổi kính mờ trên trang có video tự chạy; câu chặn không chọn món thay thế** (L-218) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.37; ảnh thật `16f0c81f` + 5 test; A/B `grow_photos` 806 màn |
| **Chốt gợi ý tìm kiếm: tự dời cú bấm sang hàng đúng tên, không chặn khi không có hàng đúng** (L-219) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.38; 3 test |
| **Lỗi form: ô nhiều dòng, báo lỗi sau cú bấm, chốt nút đáy, thẻ có ô nhập** (L-220) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.39; 9 test, 2 ảnh thật; golden 134 |
| **Đo dấu `*` bắt buộc khi OCR làm rơi** | ⏸️ Để sau | Thử ở L-220, bắt nhầm mũi tên "⌄"/">" và icon sau toast |
| **"Đi tiếp" do hệ thống tự bấm, không hỏi lại; đếm từ chối báo xong theo màn** (L-221) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.40; 4 test |
| **Mở app sạch khi bắt đầu yêu cầu mới** (L-222) | ✅ Xong (chưa chạy lại máy thật) | Bản 3.41; `flash.fresh_start_app` |
| **Nhớ đường đi, nhắc/chặn ngõ cụt** (L-222) | 🟡 Đang ở `shadow` (chỉ ghi log) | Bản 3.41; offline 146 run: chặn 1 (đúng), nhắc 9 (8 đúng); chờ số liệu máy thật để bật `warn` → `block`. Sửa sau review: gợi ý theo bằng chứng, nút trùng nhãn theo hàng, chặn 1 lần so theo `match_level`, log `after_note` |
| **Cùng thao tác khi OCR và tâm nút dao động** (L-226) | ✅ Xong | 4 test của module và 4 ca tách bộ đếm theo ngữ cảnh. Hồi quy 1.624 pass, 1 skip do thiếu gói cũ jetski. |
| **Ghi đè theo lần đọc trước khi hỏi, chữ đã dùng hết hiệu lực** (L-244) | ✅ Xong (chưa chạy lại máy thật) | 14 test mới. |
| **Điểm dừng, đổi ý, bắt buộc hỏi món/topping/giỏ cũ** (L-245..L-247) | ✅ Xong (chưa chạy lại máy thật) | 27 test mới, 3 ảnh thật. |
| **Điểm dừng ba trạng thái, hệ thống tự hỏi, nhớ danh sách và cuộn lại** (L-248, L-249) | ✅ Xong (chưa chạy lại máy thật) | 27 ca mới, 1 ảnh thật. |
| **Quyền theo đúng nút, nút cuối là nút thật, "Xem thêm" tự cuộn, đổi ý ba lựa chọn** (L-250) | ✅ Xong (chưa chạy lại máy thật) | 19 ca mới. |
| **Danh sách món luôn hiện để chọn khi chưa ai chọn, nhận lớp mờ sau popup** (L-261) | ✅ Xong (chưa chạy lại máy thật) | `test_flash_run_d666eea5.py`, `test_svg_dimmed_page.py`; luật lớp mờ đo trên khoảng 2600 ảnh cũ. |
| **Nhận popup tối trên app nền tối** (L-262) | ✅ Xong (chưa chạy lại máy thật) | `popup_backdrop.py`, `test_dark_popup.py` (4 ca); đo trên 4200 cặp màn cũ: 24 popup thật, 0 nhận nhầm. |
| **Vuốt giữ neo cho mọi trang, né nút nổi** (L-263) | ✅ Xong (đo máy thật ở L-264) | `test_swipe_keeps_anchor.py`; số đo trước khi sửa: 63/289 cú vuốt cũ mất hết dòng neo. |
| **Kéo giữ tay chạy đủ quãng, không vuốt đúp** (L-264) | ✅ Xong | 3 ca đỏ → xanh; 2039 ca qua; đo trên Cài đặt, Shopee, Grab, YouTube. |
| **Thẻ chọn món theo màn hình, không theo thao tác AI** (L-265) | ✅ Xong (chưa chạy trọn trên máy thật) | `test_flash_ask_on_sight.py`; 2055 ca qua. |
| **Sửa 5 lỗi của run 8e3f3281** (L-266) | ✅ Xong (chưa chạy lại trên máy thật) | `test_flash_run_8e3f3281.py`, `test_stale_field_guard.py`. |
| **Xác nhận lựa chọn trước khi gửi form** (L-268) | ✅ Xong (chưa chạy lại trên máy thật) | `test_flash_unconfirmed_picks.py`, `test_stale_field_guard.py`; 2.078 ca pass. |
| **Xem lại màn sau khi chờ người dùng** (L-269) | ✅ Xong (chưa chạy trên máy thật) | `test_flash_after_wait.py`, `test_flash_unconfirmed_picks.py`; 2.099 ca pass. |
| **Form bị bàn phím che** (L-271) | ✅ Xong (chưa chạy trên máy thật) | `test_flash_form_under_keyboard.py`; 2.113 ca pass. |
| **Tự sửa cú bấm lệch, báo lần hệ thống can thiệp lên giao diện** (L-272) | ✅ Xong (chưa chạy trên máy thật) | `test_flash_block_notice.py`, `system-notice.util.spec.ts`; 2.120 ca pass. |
| **Ghi chú khuất màn, cho phép theo đúng màn** (L-270) | ✅ Xong (chưa chạy trên máy thật) | `test_flash_after_wait.py`, `test_flash_form_safety_and_extras.py`; 2.108 ca pass. |
| **Chụp nhanh qua Wi-Fi** (L-267) | ✅ Xong (đã đo trên máy, chưa chạy trọn yêu cầu) | `test_accessibility_client.py`. |
| **Chốt không gây lặp lẫn nhau, test chuỗi nhiều màn** (L-260) | ✅ Xong (chưa chạy lại máy thật) | 38 ca `test_flash_guard_chains.py`; 147 run cũ phát lại, không đổi quyết định nào. |
| **Không mở lại trang đang đứng, thẻ lỗi form gọn, dừng ở cuối trang** (L-259) | ✅ Xong (chưa chạy lại máy thật) | 19 ca mới `test_flash_run_2755d873.py`, 4 ảnh thật. |
| **Mở đúng mục mà yêu cầu chỉ ra** (L-258) | ✅ Xong (chưa chạy lại máy thật, chưa thử Qwen) | 18 ca mới `test_flash_goal_pick_l258.py`; Gemini 14/14 câu. |
| **Mục trùng tên nhận bằng cả thẻ** (L-257) | ✅ Xong (chưa chạy lại máy thật) | 21 ca mới `test_flash_twin_items_l257.py`; 61 ảnh mẫu không đổi. |
| **Chuỗi bấm an toàn, gõ đúng form, mục trùng nhãn** (L-256) | ✅ Xong (chưa chạy lại máy thật) | 21 ca mới; `test_checked_sequence.py`, `test_flash_list_rows_l256.py`, `test_flash_card_fields.py`. |
| **"Đi tiếp" an toàn, tên trong danh sách, ô nhập trên thẻ** (L-255) | ✅ Xong (chưa chạy lại máy thật) | 19 ca mới; `test_flash_run_5737f914.py`. |
| **Hệ thống tự hỏi khi có danh sách cần chọn** (L-254) | ✅ Xong | 21 ca mới; `test_flash_list_choice.py`. |
| **Gửi trống thẻ form theo một luật** (L-253) | ✅ Xong (chưa chạy lại máy thật) | 4 ca mới. |
| **Khoá Gemini khi gọi song song, nhóm bắt buộc trên thẻ, xác nhận ô đã gõ** (L-252) | ✅ Xong (chưa chạy lại máy thật) | 8 ca mới; đo vuốt trên máy ảo 9 lần. |
| **Ô nhập có con trỏ, ô/công tắc chọn một, bỏ "không điền", vuốt danh sách không trôi, không gõ lại** (L-251) | ✅ Xong (chưa chạy lại máy thật) | 1 ảnh thật, 1 JSON thật; 18/18 câu hỏi thử với Gemini. |
| **Vòng đời câu trả lời form, không gõ đè chữ người dùng** (L-243) | ✅ Xong (chưa chạy lại máy thật) | 23 test mới. |
| **Hỏi/gõ ô form an toàn hơn (review)** (L-242) | ✅ Xong (chưa chạy lại máy thật) | 6 test. |
| **Trace: mỗi ảnh giữ cây UI của chính nó** (L-241, R1) | ✅ Xong | 3 test; trace cũ vẫn lệch. |
| **Ứng viên chọn món/quán không lấy dòng điều hướng** (L-240, P1.2) | ✅ Xong | Nguyên nhân thật: nhãn QC đọc thành icon. 4 test, 1 ảnh thật. |
| **Neo cuộn không ghép tiêu đề với chip ghim** (L-238, P1.1a) | ✅ Xong | 4 test, ảnh thật turn 8 `f8fa4fee`; 886 cặp form probe cũ không đổi. |
| **Lời chặn gõ chữ nêu đúng ô** (L-237, P0.3) | ✅ Xong (chưa chạy lại máy thật) | 5 test; ô để trống khớp theo tên ô hoặc nhãn trên ô. |
| **Chữ bịa lặp vào một ô → hỏi người dùng** (L-236, P0.2) | ✅ Xong (chưa chạy lại máy thật) | 6 test; `guard_policy.decide_typing` không có nhánh `warn`. |
| **Lỗi form sau cú bấm → hỏi người dùng đúng ô** (L-235, P0.1a + P0.1b của `docs/KE_HOACH_SUA_LOI_F8FA4FEE.md`) | ✅ Xong (chưa chạy lại máy thật) | 26 test, JSON turn 18 `f8fa4fee`. P1 còn lại. |
| **Kiểm thứ tự thay đổi control** (L-234) | ✅ Xong | 17 test control. Chỉ ghi nhận chuyển trạng thái quan sát được, xử lý khung hình trễ và trống. |
| **Bằng chứng trạng thái control không che trạng thái cuối** (L-233) | ✅ Xong | Kiểm trên máy ảo bằng trace `5280e92c` cùng L-234. |
| **Báo trạng thái control sau cú bấm** (L-232) | ✅ Xong | Máy ảo, bài Dark theme: trước 11 lượt + kẹt; sau 4 và 6 lượt, xong. |
| **Mọi chốt bấm dùng chung `tap_targets`** (L-231) | ✅ Xong (trừ chốt gõ chữ, để sau) | 2 test mới. Tiếp: log quyết định, tách phát hiện khỏi tự thao tác, policy gom bằng chứng ở `shadow`. |
| **Toạ độ và index của cùng nút được xử lý như nhau** (L-230) | ✅ Xong | 3 test mới (fail khi bỏ sửa). Hồi quy 1.635 pass, 1 skip. |
| **Bộ phân giải mục tiêu bấm dùng chung** (L-229) | ✅ Xong | 4 test mới. Hồi quy 1.632 pass, 1 skip. Chờ chạy máy thật. |
| **Chuỗi bấm không che lựa chọn cần bảo vệ** (L-228) | ✅ Xong | 3 test mới (fail khi bỏ sửa). Hồi quy 1.628 pass, 1 skip. |
| **Một tầng quyết định cho ba chốt suy đoán** (L-227) | ✅ Xong | Bỏ `_comparable_pick_refused`, `_wrong_group_refused`, `_form_exit_refused`. 1 test mới, 8 test cũ chạy qua policy. Hồi quy 1.625 pass, 1 skip. Chờ đo trên máy thật. |
| **Chính sách chốt, ô ghi chú, vuốt bù và thời hạn áp form** (L-225) | ✅ Xong | Bản 3.42, 1.618 pass, 1 skip. Đã kiểm offline, chờ đo trên máy thật. |
| **Chặn oan ở form combo + báo xong sai** (L-224) | ✅ Xong (chưa chạy lại máy thật) | Ghi chú khớp gần đúng; thanh ghim đáy không phải món; không gõ vào nút; giám khảo "unsure" vẫn hỏi người dùng; không vuốt bù trên màn khác. 6 test |
| **Log phản ứng, giờ đã chọn và nút trùng nhãn** (L-223) | ✅ Xong | 15 test ngõ cụt, mặc định `shadow`. Hồi quy 1.603 pass, 5 skip. |
| **C.** Bấm mà màn hình không đổi → chờ 800ms chụp lại 1 lần (XML + dHash, ngưỡng từ config) | ✅ Xong | |
| **C.** Nhận diện skeleton (≤ 1 text trong vùng nội dung) | ⚠️ Chưa kiểm chứng | Cần XML thật của bước 5 trace Grab |
| **D.** Chặn bấm lặp (< 2%, màn hình không đổi), reset khi có action khác / màn hình đổi | ✅ Xong | |
| **D.** Gợi ý lỗi validation (diff XML / form feedback khi màn hình "đứng yên") | ✅ Xong | Đã thêm phát hiện lỗi validation form feedback khi màn hình không đổi |
| **E1.** Burst cùng màn hình, bỏ observe trung gian (`fast_burst: true`) | ✅ Xong | |
| **E1.** Chặn nút cam kết giữa chuỗi (kể cả bấm theo index), dừng chuỗi khi action lỗi | ✅ Xong | |
| **E1.** Cập nhật màn hình gốc khi runner tự chụp (`record_observation`) | ✅ Xong | |
| **F1.** Gợi ý cuộn 3 mức (scrollable / fixed / unknown) | ✅ Xong | |
| **G-1.** `wait_for_screen_change` (chờ ổn định, che nhiễu đồng hồ/status bar, so pixel 64x64 + XML) | ✅ Xong | Chờ đối thủ cờ vua / chat / animation, 1 lượt AI/nước |
| **G-2.** `wait_for_text`, `wait_until_gone` (kèm Visibility Guard, đa ngôn ngữ, không dấu) | ✅ Xong | Chờ chuyển trang, spinner biến mất |
| **G-3.** `target_text` xuyên màn hình + Anchor Guard + Ambiguity Guard + Commitment Guard | ✅ Xong | Tự neo text trên màn hình mới, an toàn 100% |
| **H.** Rút gọn danh sách phần tử & lọc phần tử ngoài màn hình | ✅ Xong | Giảm bloat token, tránh vượt context trên web/canvas |
| **Soft Handover thông minh.** Timeout không ngắt ngang, gửi ảnh chụp để AI nhìn thực tế chẩn đoán | ✅ Xong | AI tự đánh giá spinner/đối thủ trước khi quyết định |
| Prompt "bắt đầu từ màn hình hiện tại, không mở lại app" | ✅ Xong | |
| Prompt phân luồng công cụ chờ (G-1..G-3) & ví dụ mẫu | ✅ Xong | Đã cập nhật vào flash_runner.md và agy_model.py |
| Nhãn `Model: Pro` → đúng `Flash` | ✅ Code xong | Cần restart MCP server; trace cờ vua vẫn hiển thị `Pro` |
| **B.** Bỏ lượt mở ảnh `read_file` | ⚠️ Đang xử lý | Thử nghiệm cho thấy agy stream-json chỉ hỗ trợ text; đã bổ sung thuộc tính UI & gợi ý |
| **E2.** Chuỗi xuyên màn hình | ✅ Xong | Đã hoàn thành trong **Trụ cột G** |
| **F2.** `find_and_reveal`, `scroll_and_collect` | ❌ Chưa | |
| **O8. Thu nhỏ ảnh gửi AI ở Flash** (`agent.flash.model_image`, 1280 q75) | ✅ Code xong (2026-11-20) | −63% dung lượng ảnh; còn phải đo `prompt_tokens` và độ chính xác trên task thật (Mục 1.7) |
| **List gọn + O3 control không nhãn + output ngắn (Flash)** (`agent.flash.element_list`) | ✅ Code xong (2026-11-20) | Token list −36% (Gemini), Qwen prefill 14→7 s, 13/13 giữ nguyên (Mục 1.11); còn đo trên task thật |
| **Cắt chờ thừa phía thiết bị (Flash)** — settle đôi (O1), `input_text`, chờ tóm tắt khi xong (`agent.flash.final_summary_wait_s`) | ✅ Xong (2026-11-20) | Mục 1.13: chụp 0.72→0.41–0.61 s, `input_text` −0.7 s, lượt cuối 18–30 s→3–4 s; 871 test pass |
| **OCR cục bộ ONNX cho Flash** (RapidOCR + PaddleOCR Latin v5, `agent.flash.ocr`) | ✅ Xong (2026-11-20) | `auto` chỉ chạy khi XML nghèo; ghép `xml_first` + node OCR ảo; 19 unit test mới; tiếng Việt cần model riêng (Mục 1.6) |
| **OCR dải đáy (nút ghim đáy) + goal cuối prompt + sửa mâu thuẫn `wait_for_delay`** | ✅ Xong (2026-11-25) | Bản 3.8; 13/40 màn kích hoạt, 0.3–0.8 s; 5 test mới |
| **Gộp OCR "XML trước" mọi màn (Flash) + chốt chặn cam kết khi chạy thử** | ✅ Xong (2026-11-25), chưa chạy máy | Bản 3.8; 0.78 s/màn, +6.3 dòng/màn; 8 test mới; hồi quy 1066 pass, 2 fail có sẵn |
| **OCR tiếng Việt: VietOCR là bộ đọc duy nhất (RapidOCR chỉ tìm vùng chữ), chỉ đọc dòng cần** | ✅ Xong (2026-11-25), chưa chạy máy | Bản 3.8; 0.86 s/màn (Paddle 0.80); đúng dấu, số sai ~38% dòng có số → prompt báo AI; 7 test mới; hồi quy 1073 pass, 2 fail có sẵn |
| **Hỏi người dùng chọn & khi bí cho Flash (`ask_user_choice`, Admin Console + Angular UI + MCP)** | ✅ Code + unit test xong (2026-11-25), chưa benchmark trên máy | Bản 3.9 (`docs/KE_HOACH_DANH_SACH_LUA_CHON_SVG.md` v6); bật/tắt 2 công tắc độc lập, chờ vô hạn không mất lock, thử có kiểm soát `2N`, đo offline đầy đủ (Flash/Admin/MCP/UI) |
| **Ràng buộc người dùng gắn mọi lượt (L-082)** — tách PHẢI LÀM / KHÔNG ĐƯỢC LÀM / DỪNG KHI, người dùng xác nhận trên thẻ, lời ghi giữa chừng được ghim; `no_commitment` bật chặn cam kết | ✅ Code + unit test xong (2026-12-01), chưa chạy máy | 22 test mới; hồi quy 1038 pass, 2 fail có sẵn; bước tiếp: nhận diện nút ghim đáy thay danh sách từ, chặn bấm lệch mô tả |
| **Khai báo luật theo từng cú bấm (L-083)** — `rule_check{effect, violates}` trong lệnh bấm, `unsure` hỏi người dùng, không thêm lượt AI | ✅ Code + test xong, chạy máy ảo 1 lần (2026-12-01) | 13 test mới (35 trong file); Qwen 8B điền đủ khai báo; lỗi gõ nhầm ô Company còn mở |
| **Chặn bấm lệch đích + nhắc bàn phím/cuộn (L-084)** | ✅ Code + test xong, chạy máy ảo (2026-12-01) | 6 test mới; hồi quy 1058 pass; Qwen 8B vẫn cố ý gõ số vào ô Company — cần inputType từ helper |
| **Sửa phát hiện màn cuộn được (L-085)** — vùng cuộn không chữ bị bộ lọc xoá, mọi màn Compose bị báo "fixed layout" | ✅ Xong, chạy máy ảo (2026-12-01) | 2 test mới; hồi quy 1093 pass (3 fail có sẵn/không liên quan); bài Danh bạ tiếng Việt: model tự cuộn, điền đúng ô |
| **Chặn dùng phần tử khác thay đích không thấy + sửa crash từ chối cục bộ (L-084 bổ sung)** | ✅ Xong, máy ảo 4 lần (2026-12-01) | 2/4 thành công với Qwen 8B (2 lần hỏng do crash nay đã sửa, 1 do ENTER lặp); 1066 test pass |
| **Gợi ý hai nhánh khi `press_key` vô hiệu + cắt gọn `flash_runner.md` (L-086)** | ✅ Code + unit test xong (2026-12-01), chờ đo A/B máy ảo (`Mục 9`) | Template 27.2 KB → 11.8 KB (render 24.5 KB → 10.5 KB); thêm `_unchanged_feedback_suffix`, `action_had_no_effect` dùng chung (`runner` + `workflow_hook`); thêm `test_flash_render_matrix_and_size_budget`, `test_press_key_unchanged_with_open_keyboard_gives_two_way_hint`, `test_workflow_hook_marks_no_effect_for_press_key_hint` |
| **Đối chiếu giá trị/đơn vị `checks` khi `report_task_status(completed)` (L-088)** | ✅ Code + unit test xong (2026-12-02), chờ kiểm chứng máy ảo | `COMPLETION_CHECKS_PARAM`, `verify_completion_checks` (kiểm `on_screen` trên XML + OCR + `[Typed so far]`, cấm `not_on_screen` cho số/ngoặc kép, `match=='no'` lần 1 chặn / lần 2 chuyển `failed`); 3 test mới (`test_flash_user_rules.py`); cụm 255 test pass |
| **Sửa L-089 (`82c523b8`): tách XML/OCR ở L-088 + chặn chữ số thật lệch + Lớp B + `find_selectable_group` + overlay `click_sequence`** | ✅ Code + unit test + smoke test `emulator-5554` xong (2026-12-02) | `checks` thêm `index`, `_no_mismatched_ocr_digits` chặn chữ số thật lệch trên `SequenceMatcher.get_opcodes()`, Lớp B giữ `_completion_mismatch_seen` + `metadata["commitment_blocked"]` + đưa `verified` lên `mobile_manage_task`, ghi `normalized_sequence` cho `click_sequence`, `find_selectable_group` hết báo nhầm thẻ quán/nút `+`; `artemis.qwen.jsonc` & `artemis.jsonc` đổi 3.5→3.1 flash-lite; Đồng hồ `abcb8325` (`gemini-3.1-flash-lite`) pass 4 lượt (`verified: true`) |
| **Sửa L-090 (`cff3f998`): bỏ cắt 25 dòng OCR + `best` cho nút không nhãn + kiểm tra cấu trúc L-084 + vòng lặp `A ↔ B`** | ✅ Code + unit test xong (2026-12-02) | Bỏ `_MAX_OCR_MERGE_LINES = 25` (`visualization.py`); `_mis_aimed_tap` chạy `best` trước nhánh không nhãn; `_unseen_target_tap` miễn cấu trúc khi bàn phím mở (`focused`/0 ô XML `editable`, bỏ regex §2.7); `LoopGuard` cảnh báo & dừng chu kỳ `A ↔ B`; thêm test ở `test_overlay_gap_list.py`, `test_flash_mis_aim.py`, `test_flash_loop_guard.py` |
| **Sửa L-091 (`9420ce72`): radio cùng hàng + so chữ bỏ dấu cách + tự tách `[N]` ở `checks`** | ✅ Code + unit test xong (2026-12-02) | `_elements_share_row` miễn từ chối nút radio cùng hàng (giữ chặn lệch hàng `[14]` vs `[8]`), so bỏ dấu cách (`Reviewaddress`), `parse_completion_checks` tự tách đuôi `[N]` sang `index` + cập nhật câu nhắc prompt; test từ snapshot `9420ce72` ở `test_flash_mis_aim.py` & `test_flash_user_rules.py` |
| **Sửa L-092 (`9420ce72`, 3A): `form_options` theo nhóm + tự cuộn thăm dò form 0-LLM + nhắc soi ảnh kiểm tick** | ✅ Code + unit test + UI build xong (2026-12-02) | `extract_form_groups` thuần hình học (dọc + hàng ngang `S/M/L`, giữ hàng mép đáy + giá `+`), `infer_group_selection_mode` chỉ theo chữ số trên rule nguyên văn, `_collect_form_groups_across_scrolls` (≤4 vuốt), xác thực từng nhóm (cho phép bỏ trống), cập nhật `admin_console`, MCP `answer_choice`, và Angular `user-choice-card` |
| **Sửa sau review L-092: ô chọn chỉ tin `checked=="true"`, nhãn hàng theo vị trí, chip ngang chỉ trong form, thăm dò nối nhóm bị cắt + vuốt lên lại** | ✅ Code + 9 test trên cây XML thật (`tests/fixtures/flash_form_screens/`); quét 605 màn của 60 phiên: nhóm chỉ còn ở màn form thật (+2 màn chọn địa chỉ) | |
| **Sửa L-093 (`db7586c2`): `input_text` vào ô tìm kiếm giả → executor bấm mở rồi gõ, L-084 không so chữ cho phần tử không phải ô nhập** | ✅ Code + 3 test (cây XML thật trước/sau khi bấm) | Mỗi lần chạy có ô tìm kiếm giả đỡ 2 lượt model |
| **Sửa L-094 (`78c276ab`): vuốt tránh thanh ghim đáy + đọc chữ thanh ghim đè lên hàng cũ** | ✅ Code + 3 test (cây XML + OCR thật) | Hết vòng bấm `[28]`/vuốt không cuộn; thăm dò form gom được nhóm bắt buộc bên dưới |
| **Kế hoạch điều hướng form (2026-12-04) bước 1 — L-107: lựa chọn mờ (hết hàng) nhận bằng ảnh, khoá trên thẻ** | ✅ Code + 12 test + UI build xong (2026-12-04); bước 0 (chạy máy thật L-101..L-106) chờ cắm máy | `dimmed_options.py`: độ tương phản nét chữ so với trung vị nhóm; 84 màn probe đã lưu, 0 bắt nhầm |
| **Cuộn có neo cho thăm dò form + vuốt không quán tính (L-167), thanh kéo bảng trượt (L-168)** | ✅ Code + test xong (2026-12-16), chưa chạy lại máy thật | Bản 3.23; 11 test mới; hồi quy 1336 passed |
| **Thăm dò form vòng 2 trên trang thử `promo_form` (L-171): nhãn "Đã hết", ô chọn mờ, tiêu đề bị thanh ghim cắt, nhóm trùng tên món, OCR lệch dấu, vuốt đóng bảng bị đảo ngược** | ✅ Xong (2026-12-16) | Bản 3.23; phát lại 4 lượt thăm dò thật thành test; hồi quy 1350 passed; bài `promo_form` còn FAIL ở bước chọn sau thẻ |
| **Miễn chặn thừa icon SVG (L-169) + nén ảnh Wireless ADB & timeout Commitment Gate (L-170)** | ✅ Xong (2026-12-16) | Bản 3.24; 2 test mới; hồi quy `mcp/ agents/ llm/` **1337 passed, 5 skipped** |
| **Tự động áp dụng lựa chọn form `form_applier` (L-172) + sửa `_dimmed_boxes`** | ✅ Xong, `promo_form` PASS trên máy ảo (2026-12-16) | Bản 3.25; `e4a75bfa`: 112 s, 5 lượt model, 1 thẻ; applier 10/10 trong 34 s; hồi quy **1371 passed** |
| **Tăng tốc vuốt/quan sát form + gộp tiêu đề nhóm đọc sai (L-173)** | ✅ Xong, `promo_form` PASS trên máy ảo (2026-12-16) | Bản 3.26; `edb5cbab`: 116 s, applier 27,9 s / 8 vuốt (mốc 34,3 s / 10); nhịp thăm dò đo động và cache VietOCR đã thử, gỡ vì không có lợi; hồi quy **1626 passed** |
| **Grab `fc0fc166`: gom nhóm form theo vị trí, thanh ghim bỏ dấu câu, chốt ô tìm kiếm (L-174)** | ✅ Xong, chờ chạy lại trên máy thật (2026-12-16) | Bản 3.26; trần thăm dò 40 cú, thẻ 100 lựa chọn; hồi quy **1635 passed** |
| **Grab `4399a689`: huy hiệu trên ảnh ≠ chip, chặn bấm ảnh thẻ món chưa thấy tên, thông báo nổi không thành tiêu đề nhóm (L-178)** | ✅ Xong, chờ chạy lại trên máy thật (2026-12-17) | `svg_choice._badge_on_picture` / `without_overlay`, `flash/nameless_card_guard.py` (mới), `overlay_banner.banner_by_shape` kiểm lề trên khung thu gọn; thông báo nổi: kệ khi không ảnh hưởng, vuốt ẩn khi probe/tự tick hoặc khi cú bấm rơi vào nó (`banner_guard.py`); +22 test |
| **Grab `bb54c25d`: gõ vào trang tải dở, đồng hồ đếm ngược ≠ thông báo, danh sách quán đủ tên, câu dặn một lần không thành luật cấm (L-179)** | ✅ Xong, chờ chạy lại trên máy thật (2026-12-17) | `mcp/stale_field_guard.py`, `img_to_svg/photo_frame.py`, `svg_choice`, `overlay_banner.APPEARED`, `JUDGE_SYSTEM_PROMPT`, `only_readable_card`; hồi quy 1447 passed, 5 skipped |
| **Chốt an toàn theo hậu quả: bước còn hoàn tác được thì hỏi thẻ rồi chạy tiếp, bước cuối thì chặn và dừng (L-180)** | ✅ Xong, chờ chạy lại trên máy thật (2026-12-17) | `TapSafetyVerdict.irreversible`, `CommitmentBlockError.hard`, `_confirm_flagged_tap`; 7 test mới |
| **Kiểm vùng đích ngay trước mọi cú bấm / giữ / gõ, sau bước thẩm định; màn đổi thì trả màn mới, không tính là bước cấm (L-181)** | ✅ Xong, chờ chạy lại trên máy thật (2026-12-17) | `mcp/stale_field_guard.py`, `TargetMovedError`, `JudgedTarget`; 11 ca test |
| **Chốt món duy nhất đọc được tên: đếm đúng 1 tên, bỏ đầu trang, nhận toạ độ và chuỗi bấm (L-182)** | ✅ Xong (2026-12-17) | `flash/nameless_card_guard.py`; 3 test mới |
| **Grab `f40ea603`: các nhóm có danh sách món giống nhau giữ đúng tên; bộ đệm chữ không lấy nhầm dòng khác một con số (L-183)** | ✅ Xong, chờ chạy lại trên máy thật (2026-12-17) | `flash/{form_stitcher,form_applier}.py`, `img_to_svg/line_match.py`; 2 fixture thật + test mới |
| **Grab `f94b1dc0`: không đổi mất món đã chọn; hỏi trước khi báo xong sớm; thẻ có ghi chú và số lượng (L-184, L-185)** | ✅ Xong; máy ảo 18/12: `qty_note` đạt, chờ chạy Grab thật | `flash/{tap_guards,form_memory,form_applier,stop_point_guard,form_extras}.py`, thẻ chọn trong `apps/showcase_ui`; 14 test mới |
| **Grab `0f43110f`: AI tự bịa chữ vào form; thẻ có ô nhập + "bỏ qua" (L-186)** | ✅ Xong, máy ảo 18/12: `address_skip`, `address_fill` đạt | `flash/typed_source_guard.py` (mới), `form_extras.verify_text_fields`, `user_choice` (`text_fields`), thẻ chọn trong `apps/showcase_ui`; 12 test mới, 2 trang thử mới |
| **Máy ảo `cd13fd68`: thẻ thiếu nhóm "Ghi chú thêm"; nút "− / +" thành ảnh (L-187)** | ✅ Xong (2026-12-18) | `flash/form_stitcher.py` (ngưỡng chiều cao tiêu đề đậm), `vision/stepper.py` (bỏ viền nút); test gộp 26 → 12 |
| **Grab `06fb4b07`: tự tick dừng 1/10, AI không làm nốt, thẻ "Đi tiếp" hỏi lặp (L-188)** | ✅ Xong (2026-12-18) | `flash/form_applier.py` (đọc lại màn khi dịch, tự tick nốt trước khi chặn), `flash/stop_point_guard.py` (nhớ "Đi tiếp" theo màn); 3 test mới |
| **Nút gạt cạnh ô nhập: không đoán nghĩa, để là lựa chọn thường; ô trên thẻ được để trống (L-196)** | ✅ Xong (2026-12-18) | `flash/form_extras.py`, `flash/choice_handler.py`, `flash/user_choice.py`, thẻ UI; gộp nhánh Gemini L-189..L-195 (1500 passed, img_to_svg 164 passed) |
| **Để trống ô trên thẻ được ghim thành chỉ dẫn người dùng; nút gạt `on` tính là đã áp; chữ trên màn không là nguồn gõ sau thẻ form (L-198)** | ✅ Xong (2026-12-18) | `flash/choice_handler.py`, `flash/typed_source_guard.py`, `flash/form_memory.py`, `flash/form_extras.py`; 3 test; máy ảo 8/8 |
| **Chặn "hàng thiếu chữ đã gõ" không chặn nhầm tên viết tách (L-199)** | ✅ Xong (2026-12-18) | `flash/typed_field_guard.py`; 1 test |
| **Chặn tìm kiếm bỏ qua món người dùng đã chọn; chặn ảnh thẻ không khuyên cuộn khi trang không cuộn (L-200)** | ✅ Xong (2026-12-18) | `flash/tap_guards.py`, `mcp/action_executor.py`, `flash/nameless_card_guard.py`; 2 test |
| **Vuốt tránh nút nổi; thử lại cột khác ở chế độ ảnh (L-201)** | ✅ Xong (2026-12-18) | `vision/svg_swipe.py`, `mcp/action_executor.py`; 1 test |
| **Thẻ chọn món không hỏi lại khi người dùng đã trả lời; lời nhắc chỉ chỉ số món + nút của thẻ (L-204)** | ✅ Xong (2026-12-18) | `flash/pick_answer.py` (mới), `flash/tap_guards.py`, `flash/runner.py`; 1 test mới + 1 test cập nhật, hồi quy 1521 passed |
| **Lựa chọn món giữ qua các màn + vào PHẢI LÀM; chặn tick lựa chọn form người dùng không chọn; dừng trước điểm dừng báo `failed` (L-205)** | ✅ Xong (2026-12-18) | `flash/user_pick_guard.py` (mới), `flash/pick_answer.py`, `flash/tap_guards.py`, `flash/choice_handler.py`, `flash/stop_point_guard.py`, `flash/runner.py`; 7 test mới + 3 test cập nhật, hồi quy 1524 passed |
| **Bộ áp form đo tick ở chỗ hàng đã trôi tới, hết báo thiếu sai (L-206)** | ✅ Xong (2026-12-18) | `flash/form_applier.py`; 1 test trên ảnh thật, hồi quy 1525 passed |
| **Vá L-205: chặn ở trang chi tiết món thay vì danh sách; `click_sequence`; báo cáo sau khi chốt vẫn `failed`; ghi chú hệ thống tách khỏi lời người dùng (L-207)** | ✅ Xong (2026-12-18) | `flash/user_pick_guard.py`, `flash/pick_answer.py`, `flash/tap_guards.py`, `flash/choice_handler.py`, `flash/stop_point_guard.py`, `flash/runner.py`; 7 test mới, hồi quy 1530 passed |
| Gộp PR upstream đợt 1 (#216, #244, #181, #171) | ✅ Xong | Xem Mục 11; 2635 unit tests passed |
| Gộp PR upstream đợt 2 (#189, #217, #219, #221) | ❌ Chưa | Xung đột với code đã sửa, phải gộp tay |
| Test suite cho Trụ cột G & kiểm tra hồi quy | ✅ Xong | 757 unit tests passed (27/27 tests Trụ cột G & Turn Snapshot passed), khắc phục triệt để toàn bộ các lỗi phát hiện qua review (cho phép action không mục tiêu sau wait, lấy dữ liệu qua pipeline observe chuẩn cho target_text, flatten XML cây phân cấp lồng nhau, chuẩn hóa cờ timed_out có cấu trúc) |

---

## 3. NGUYÊN NHÂN GỐC CÒN LẠI

| # | Nguyên nhân | Bằng chứng | Trụ cột xử lý |
|:-:|:--|:--|:-:|
| N2 | Mở ảnh tốn thêm 1 lượt gọi | Grab 13/22, cờ vua 22/22 lượt | **B** |
| N5 | Một thao tác = một lượt AI | Grab: Food → ô tìm kiếm → gõ → Enter tách lượt | **G** |
| **N6** | **Lượt AI chỉ để chờ** | Cờ vua: 1 lượt `wait_for_delay` mỗi nước; Grab bước 6, 13, 22 | **G** |
| **N7** | **Lượt AI chỉ để kiểm tra "đã được chưa"** | Grab bước 12 → 13, 14 → 15 | **G** |
| N8 | Danh sách phần tử dài, vô ích trên màn hình canvas/web | Cờ vua +6k token/lượt | **H** |
| N4 | Lỗi validation không được báo | Grab bước 16–19 | **D** (phần còn lại) |

---

## 4. TRỤ CỘT G — AI GIAO VIỆC, THIẾT BỊ TỰ CHỜ VÀ KIỂM TRA (TRỌNG TÂM BẢN 3)

### 4.1. Ý tưởng

AI trả về một **danh sách tool phẳng** theo đúng format function calling (`{"name", "args"}`), trong đó các bước chờ/kiểm tra là **tool độc lập**, không lồng cú pháp `expect`. Executor chạy lần lượt, không chụp ảnh, không hỏi AI giữa chừng:

```json
[
  {"name": "click",         "args": {"target": 5}},
  {"name": "wait_for_text", "args": {"text": "Order summary", "timeout_s": 8}},
  {"name": "click",         "args": {"target_text": "Review address"}}
]
```

- Bước đúng như mong đợi → chạy bước tiếp.
- Bước sai mong đợi (timeout, không thấy text, text mơ hồ, app đổi, action lỗi) → **dừng chuỗi**, chụp 1 lần, hỏi AI kèm lý do cụ thể (vd. `wait_for_text "Order summary": not found after 8s`).
- Hết chuỗi → chụp 1 lần, hỏi AI quyết định tiếp.

**Lý do chọn danh sách phẳng:** tương thích 100% với function calling chuẩn và protocol agy hiện tại (`tool_calls`), không cần parser riêng; model nhỏ (`gemini-3.8-flash-low`) ít sinh sai cú pháp hơn.

### 4.2. Ba thành phần

#### G1. `wait_for_screen_change(timeout_s=25, region=None)`

Dùng cho: cờ vua / game (chờ đối thủ), chat (chờ trả lời), chờ animation / chuyển cảnh trên app canvas.

Thuật toán:
1. **Chờ màn hình ổn định trước khi lấy ảnh gốc:** chụp liên tiếp cho đến khi 2 khung liền nhau giống nhau (tối đa ~1.5s). Không dùng thời gian cố định, vì hiệu ứng mỗi app một khác. → Tránh bị **chính nước đi của mình** đánh thức.
2. **Che vùng nhiễu, không phụ thuộc app:**
   - Thanh trạng thái Android (đồng hồ hệ thống).
   - **Phần tử XML có text dạng đồng hồ** (`^\d{1,2}:\d{2}(\.\d)?$`) — tự che đồng hồ đếm ngược của đối thủ/của mình.
   - Con trỏ nhập liệu (phần tử đang `focused` là ô nhập).
3. **So sánh:** ảnh xám thu nhỏ (~64×64, hoặc chỉ trong `region` nếu AI chỉ định — AI nhìn ảnh nên biết bàn cờ ở đâu), đếm số ô thay đổi rõ rệt. **Không dùng dHash 64-bit toàn màn hình**: một quân cờ di chuyển chỉ đổi 0–3 bit, ngang với đồng hồ nhảy số.
4. **Kết hợp XML khi có:** chữ ký XML (bỏ text dạng đồng hồ) đổi cũng tính là "đã đổi" (vd. danh sách nước đi trên Chess.com web thêm "2. Nf3 Nc6").
5. **Trả về** ngay khi đổi: `changed after 3.4s` + diff XML ngắn nếu có. Hết giờ: `no change in 25s` — AI tự nhìn lại.

Giới hạn: timeout mặc định 25s, tối đa 120s. Tần suất quét thực tế ~1 lần/giây trên emulator này (mỗi lần chụp + dump ~0.8s).

#### G2. `wait_for_text(text, timeout_s=8)` và `wait_until_gone(text, timeout_s=15)`

Dùng cho: chờ chuyển trang, chờ kết quả tìm kiếm, chờ nút xuất hiện ("Place Order"), chờ spinner / "Đang tìm tài xế…" biến mất.

- `text` nhận một chuỗi **hoặc danh sách phương án** (`["Order summary", "Tóm tắt đơn hàng"]`) — vì AI có thể không chắc ngôn ngữ giao diện.
- So khớp: **chứa**, không phân biệt hoa thường, tìm trong `text`, `content-desc`, `hint`; tùy chọn bỏ dấu tiếng Việt.
- **Visibility Guard (Kiểm tra hiển thị):** Dump XML mất ~0.7–0.8s (ngang chụp ảnh). Phần tử tìm thấy bắt buộc phải có `bounds` nằm trong màn hình hiển thị `[0, 0, width, height]` và không bị ẩn (loại trừ các phần tử được RecyclerView/ListView tải trước ngoài khung nhìn hoặc tab ẩn).
- Trả về phần tử tìm thấy; **cây XML vừa dump được giữ lại** để G3 dùng ngay, không dump lần nữa.

#### G3. `target_text` cho `click`, `long_press`, `input_text` (có Anchor Guard)

Bắt buộc cho chuỗi xuyên màn hình: số thứ tự `[n]` thuộc màn hình cũ, còn phần tử ở màn hình mới AI chưa nhìn thấy.

- Tìm trên cây XML mới nhất (từ G2, hoặc dump mới). Thứ tự ưu tiên: khớp chính xác → bắt đầu bằng → chứa.
- **Anchor Guard:**
  - Không thấy → chờ ngầm tối đa ~3s → vẫn không thấy → dừng chuỗi.
  - Nhiều phần tử khớp ngang nhau, khác vị trí → **dừng chuỗi** (không đoán).
  - Phần tử bị che (overlap warning) hoặc nằm ngoài màn hình → dừng chuỗi.
- **Chặn nút cam kết:** Luật cấu trúc là rào chắn bất biến: nút cam kết **không được** nhắm bằng `target_text` trên màn hình AI chưa nhìn thấy, và chỉ được ở cuối chuỗi. Regex từ khóa chỉ là lớp phòng thủ chiều sâu (defense-in-depth), không coi là tuyệt đối.

### 4.3. Luật an toàn của chuỗi (code kiểm tra)

| Luật | Giá trị |
|:--|:--|
| Số action thiết bị tối đa mỗi lượt | 6 (không tính tool chờ) |
| Tổng thời gian chờ tối đa mỗi lượt | 120s |
| **Xử lý Timeout (Soft Handover thông minh)** | Hết giờ chờ **không bao giờ là lỗi chí mạng (Task Failure)** và **không được tự ý ngắt tác vụ**. Thiết bị tự động chụp ảnh màn hình và cập nhật UI mới nhất, gửi kết quả về cho AI: *"Đã chờ X giây, chưa thấy thay đổi/text. Màn hình hiện tại đính kèm."* AI nhìn ảnh để chẩn đoán: nếu đối thủ còn đang nghĩ / app còn đang quay spinner $\rightarrow$ AI quyết định chờ tiếp; nếu thấy popup lỗi / app văng $\rightarrow$ AI xử lý; nếu thấy màn hình hoàn toàn bất động qua nhiều lượt kiểm tra (đối thủ AFK, app đơ) $\rightarrow$ AI mới chủ động kết luận và báo người dùng. |
| Dừng chuỗi khi | action lỗi; tool chờ hết giờ; `target_text` không thấy / mơ hồ / bị che; nút cam kết giữa chuỗi; **app ở foreground đổi ngoài dự kiến** |
| Nút cam kết | **Luật cấu trúc cứng:** chỉ ở cuối chuỗi, không nhắm bằng `target_text` trên màn hình chưa thấy. Regex từ khóa là phòng thủ bổ trợ |
| Khi dừng | Chụp 1 lần, gửi AI: bước nào dừng, vì sao, những bước đã chạy. **Bắt buộc sinh đủ `ToolMessage` cho toàn bộ các `tool_call_id` trong turn** (các bước chưa chạy trả về `status="error"` hoặc `content="skipped: chain interrupted"`) để tương thích chuẩn OpenAI/Anthropic API |

### 4.4. Prompt

Thêm vào `flash_runner.md` (và protocol của `agy_model.py`):

> *Each reply should carry every action you are already sure of, executed SEQUENTIALLY, followed by how to wait for its result. Decision rule based on WHAT YOU ARE WAITING FOR:*
> 1. *If you know the specific text that will APPEAR (e.g. search results, page header): use `wait_for_text`.*
> 2. *If you know the specific text that will DISAPPEAR (e.g. loading spinner, progress bar): use `wait_until_gone`.*
> 3. *If waiting for an UNKNOWN change (opponent's move, incoming chat message, graphic scene transition): use `wait_for_screen_change`.*
> 4. *If the duration itself is the explicit goal (e.g. preview audio for 30s): use `wait_for_delay`.*
> 5. *Use `target_text` for elements on a screen you have not seen yet, and only when you know its text. Only stop when you genuinely need to see a new screen to decide.*
> 6. *Never use fixed `wait_for_delay` to wait for something you can name or see change.*

Kèm 3 ví dụ ngắn: cờ vua (đi + chờ đối thủ), tìm kiếm (bấm ô → gõ → Enter → chờ kết quả), form (chọn nhiều ô → Confirm).

### 4.5. Ví dụ áp dụng

| App | Một lượt AI trả về | Thay cho |
|:--|:--|:--|
| Cờ vua | `click_sequence(quân, ô đích)` → `wait_for_screen_change(region=bàn cờ, timeout_s=30)` | 2 lượt |
| Grab tìm món | `click(Food)` → `wait_for_text("What shall we deliver?")` → `click(target_text="What shall we deliver?")` → `input_text("phở")` → `press_key(ENTER)` → `wait_until_gone`/`wait_for_text(tên món)` | 4–5 lượt |
| Grab giỏ hàng | `click(Basket)` → `wait_for_text("Review address")` → `click(target_text="Review address")` → `wait_for_text("Address details")` | 3–4 lượt |
| Chat | `input_text(tin nhắn)` → `click(nút gửi)` → `wait_for_screen_change(timeout_s=60)` | 2 lượt + nhiều lượt chờ |

---

## 5. CÁC TRỤ CỘT CÒN LẠI

### B — Bỏ lượt gọi mở ảnh (ưu tiên cao)
1. Thử agy stream-json nhận ảnh trực tiếp → gửi ảnh thu nhỏ (~768px) ngay trong lượt.
2. Nếu không được: bổ sung vào danh sách phần tử các thông tin thường khiến model phải mở ảnh (`checked/selected/enabled`, `focused`, nhãn icon từ `content-desc`).
3. Phương án cuối: lượt cần ảnh gọi Gemini API trực tiếp (1 lần gọi, có cache).

### H — Rút gọn danh sách phần tử (mới, sửa N8)
- Khi màn hình chủ yếu là canvas/web dài: chỉ gửi phần tử nằm trong vùng hiển thị và có thể tương tác, giới hạn ~60 phần tử, gộp các phần tử text liền nhau.
- Mục tiêu: token tăng mỗi lượt ≤ 3k thay vì ~6k → model nhanh hơn, ít phải làm mới session.

### C — Phần còn lại
- Kiểm chứng tiêu chí skeleton bằng XML thật của bước 5 trace Grab; điều chỉnh nếu cần.

### D — Phần còn lại
- Màn hình "đứng yên" sau khi bấm nút nhưng XML có thay đổi nhỏ (text lỗi mới, `selected` đổi) → thêm dòng `Screen stayed; something changed: <diff ngắn>`.

### F2 — Cuộn theo mục đích
- `find_and_reveal(target_text, max_swipes=6)`: biết cần tìm gì → tự vuốt chậm (≥ 500ms) đến khi thấy.
- `scroll_and_collect(max_pages=5, focus=...)`: cần so sánh để chọn → gom text từng trang (lưu ngay lúc trang còn trên màn hình), khử trùng lặp, gắn số trang → AI chọn trong 1 lượt → `find_and_reveal` quay lại.

### I — Nhớ đường đi (về sau, rủi ro cao)
- Lưu chuỗi action đã thành công theo app + loại mục tiêu; lần sau chạy lại **với Anchor Guard ở mọi bước** (phải thấy đúng text mới bấm; lệch là dừng và hỏi AI).
- **Không bao giờ phát lại macro mù.** Popup, banner, vị trí thay đổi mỗi ngày.

---

## 6. LỘ TRÌNH

| Phase | Nội dung | File chính | Tiêu chí hoàn thành |
|:--|:--|:--|:--|
| **G-1** | `wait_for_screen_change` + cho phép tool chờ ở cuối chuỗi + prompt | `artemis/mcp/action_executor.py`, `artemis/mcp/action_manifest.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/flash_runner.md`, `artemis/llm/agy_model.py` | Cờ vua: 1 lượt AI mỗi nước; 0 lượt `wait_for_delay`; không bị đánh thức bởi nước đi của mình / đồng hồ; tỷ lệ chọn đúng tool chờ $\ge 90\%$; số lần timeout liên tiếp $\le 2$ |
| **G-2** | `wait_for_text`, `wait_until_gone` (kèm Visibility Guard) | như trên | Grab: 0 lượt AI chỉ để chờ chuyển trang; số lần dừng chuỗi vì `target_text` không thấy được ghi nhận và theo dõi |
| **G-3** | `target_text` + Anchor Guard + chặn cam kết cho `target_text` + dừng khi đổi app | như trên | Grab: ≤ 11 lượt; test: nút cam kết không bao giờ chạy qua `target_text` trên màn hình chưa thấy |
| **B** | Bỏ lượt `read_file` | `artemis/llm/agy_model.py`, `artemis/mcp/observation.py` | Tỷ lệ lượt "2 calls" < 20% |
| **H** | Rút gọn danh sách phần tử | `artemis/utils/visualization.py`, `artemis/mcp/observation.py` | Token tăng ≤ 3k/lượt trên Chess.com web |
| **C/D** | Kiểm chứng skeleton; diff validation | `artemis/mcp/action_executor.py` | Grab: 0 lượt chờ load; bước 16–19 không lặp lại |
| **F2** | `find_and_reveal`, `scroll_and_collect` | `artemis/controllers/device_controller.py`, `artemis/agents/flash/runner.py` | "Tìm món rẻ nhất trong 5 trang" ≤ 3 lượt AI |
| **I** | Nhớ đường đi có Anchor Guard | (thiết kế riêng) | Chạy lại tác vụ quen ≤ 30% số lượt AI ban đầu |

**Sau mỗi phase:** chạy lại Grab (dừng ở "Place Order") và cờ vua, cộng ít nhất 1 app khác loại (Cài đặt hoặc chat). Ghi lại: số lượt AI, action/lượt, số lần dừng chuỗi theo lý do, số lần tool chờ hết giờ, tổng thời gian.

---

## 7. KẾT QUẢ DỰ KIẾN

| Chỉ số | Hiện tại | Sau G-1..G-3 | Sau G + B + H |
|:--|:-:|:-:|:-:|
| Cờ vua, thời gian mỗi nước (không tính đối thủ nghĩ) | ~25s | ~11–13s | **~8–10s** |
| Cờ vua, lượt AI mỗi nước | 2 | 1 | 1 |
| Grab, số lượt AI | 23 | ~9–11 | ~9–11 |
| Grab, tổng thời gian | ~232s | ~85–100s | **~70–85s** |
| Action trên mỗi lượt AI | ~1.0 | ≥ 2.0 | ≥ 2.0 |

**Cách tính (Grab):** ~10 lượt × (model ~4–5s + chụp ~1s) ≈ 55s + chờ thật của app (tìm kiếm, chuyển trang) ~10–15s + mở app ~7s. Không tính được thời gian đối thủ suy nghĩ (cờ vua) hay người khác trả lời (chat).

---

## 8. RỦI RO & CÁCH GIẢM

| Rủi ro | Giảm thiểu |
|:--|:--|
| `wait_for_screen_change` bị đánh thức bởi animation của chính mình | Chờ 2 khung liền nhau giống nhau rồi mới lấy ảnh gốc |
| Đồng hồ / con trỏ / thanh trạng thái làm "đổi" giả | Tự che phần tử text dạng đồng hồ, ô nhập đang focus, thanh trạng thái; so ô ảnh thay vì dHash toàn màn hình |
| **Đối thủ (bot) đi nhanh hơn thời gian ổn định → ảnh gốc đã chứa nước của đối thủ → chờ đến hết giờ** | Timeout vừa phải (25–30s); khi hết giờ báo rõ để AI nhìn lại; ghi số lần xảy ra vào chỉ số |
| AI đoán sai text của màn hình chưa thấy (vd. giao diện tiếng Anh) → chờ hết giờ còn chậm hơn | Timeout ngắn (5–8s); `text` nhận danh sách phương án; prompt chỉ cho gộp xuyên màn hình khi biết chắc text |
| `target_text` khớp nhầm phần tử | Ưu tiên khớp chính xác; nhiều kết quả ngang nhau → dừng chuỗi |
| Nút cam kết bị bấm tự động | Chặn theo text cả với index và `target_text`; chỉ ở cuối chuỗi; không trên màn hình chưa thấy |
| Popup / quảng cáo bật giữa chuỗi | Anchor Guard (không thấy text → dừng); dừng khi app foreground đổi |
| Chuỗi dài làm AI mất dấu những gì đã xảy ra | Khi dừng/kết thúc, gửi AI danh sách bước đã chạy + kết quả từng bước |

---

## 9. PHẢN HỒI REVIEW & PHẢN BIỆN THIẾT KẾ

### 9.1. Đánh giá phản hồi thiết kế kỹ thuật (Round 1)

| Ý kiến review | Kết luận | Đưa vào bản 3 |
|:--|:-:|:--|
| `wait_for_screen_change` bị chính nước đi của mình đánh thức | ✅ Đúng | Chờ ổn định bằng 2 khung giống nhau (không dùng 800ms cố định); thêm rủi ro ngược khi đối thủ đi quá nhanh |
| Đồng hồ nhảy số → dùng ngưỡng dHash ≥ 4 hoặc `exclude_top_pct` | ⚠️ Vấn đề đúng, cách sửa sai | dHash 64-bit toàn màn hình không phân biệt được nước cờ với đồng hồ; `exclude_*_pct` là luật riêng từng app → thay bằng che phần tử dạng đồng hồ + so ô ảnh / `region` + so XML |
| Dùng tool phẳng thay cho `expect` lồng nhau | ✅ Đúng, tốt hơn đề xuất cũ | Toàn bộ G dùng tool độc lập |
| Không phát lại macro mù, cần Anchor Guard | ✅ Đúng | Nguyên tắc 0.3; Anchor Guard trong G3 và trụ cột I |
| "Chỉ cần 2 tool" | ❌ Thiếu | Chuỗi xuyên màn hình bắt buộc có `target_text` (G3); ví dụ Grab của review không chạy được nếu thiếu |
| Grab ~6–8 lượt (~50–70s) | ⚠️ Lạc quan | Ước tính 9–11 lượt (~70–85s): vẫn cần lượt chọn món, form địa chỉ, validation |
| Quét XML mỗi 400ms | ⚠️ Không đúng thực tế | Mỗi lần dump ~0.7–0.8s trên emulator → ~1 lần/giây |

### 9.2. Phản biện & Bổ sung về Tính Tổng quát (App-Agnostic) và Tương thích Đa Model (Model-Agnostic) (Round 2)

| Vấn đề / Băn khoăn cốt lõi | Phân tích & Phản biện kỹ thuật | Giải pháp chuẩn hóa trong kế hoạch |
|:--|:--|:--|
| **1. Có bị thiên lệch theo cờ vua làm hỏng các app khác (Grab, Shopee, Chat, Cài đặt)?** | **Tuyệt đối không.** Không phân luồng theo loại app (vì app cờ web có text, app chat native lại chờ tin chưa biết). Phân luồng theo **thứ đang chờ**: gọi tên được text thì dùng `wait_for_text`/`wait_until_gone`; không gọi tên được thì dùng `wait_for_screen_change` (so XML trước, so pixel sau). | - **Anchor & Visibility Guard:** Text phải nằm trong màn hình `[0, 0, width, height]` và không bị che. Thấy mơ hồ/lạ là dừng ngay.<br>- **Phân luồng Prompt chuẩn:** Theo trạng thái kỳ vọng, không cấm tool theo app.<br>- **Commitment Guard:** Kết hợp luật cấu trúc (không nhắm màn hình chưa thấy, chỉ ở cuối chuỗi) + từ khóa giảm rủi ro. |
| **2. Hiện tại chỉ có `agy`, tương lai đổi sang các model khác (OpenAI, Anthropic, DeepSeek, Qwen...) có đúng không?** | **Đúng hướng.** Bản 3 dùng **Danh sách Tool phẳng chạy tuần tự** theo chuẩn Function Calling toàn cầu.<br>- Phải ghi rõ thứ tự tuần tự trong prompt để tránh model hiểu nhầm là song song.<br>- **Quy tắc 1-1 Tool Result:** Mọi tool call (kể cả skipped khi chuỗi dừng) đều phải trả về ToolMessage để API không trả lỗi 400 Bad Request.<br>- Graceful Fallback: Model 1 call vẫn chạy an toàn, model multi-call sẽ bứt tốc. | - Không dùng bất kỳ cú pháp hay tính năng độc quyền nào của `agy`.<br>- Toàn bộ logic an toàn và thiết bị nằm ở tầng Python Executor, độc lập với model. |
| **3. Xử lý thế nào khi tool chờ bị timeout (hết giờ mà text chưa hiện hoặc ảnh chưa đổi)?** | Timeout không phải Task Failure: Tuyệt đối không tự ý ngắt tác vụ vì app có thể load lâu hoặc đối thủ đang suy nghĩ. Phải chụp ảnh gửi AI xem có phải lỗi không rồi AI mới quyết định. | - **Soft Handover thông minh:** Khi hết giờ chờ, thiết bị chụp ảnh + dump XML gửi AI kèm số lần/thời gian đã chờ.<br>- AI nhìn ảnh trực tiếp: nếu spinner còn quay / đồng hồ còn chạy $\rightarrow$ AI chờ tiếp; nếu có popup lỗi $\rightarrow$ xử lý lỗi; nếu đơ/AFK nhiều lượt $\rightarrow$ AI mới quyết định dừng và báo người dùng. |

### 9.3. Phản biện Round 2 (Claude)

**Kết luận chung:** Hướng Round 2 đúng (Soft Handover, tool phẳng, không phụ thuộc agy). Nhưng **luật phân luồng theo "loại app" mâu thuẫn với chính các ví dụ trong kế hoạch**, và vài khẳng định đang quá tuyệt đối. Cần sửa 6 điểm dưới đây trước khi code G-1.

#### Điểm 1 — Phân luồng theo *loại app* là sai trục; phải phân luồng theo *điều mình đang chờ* (❌ cần sửa)

- **Mâu thuẫn với trace cờ vua thật:** Chess.com chạy trong **Chrome (WebView)**, danh sách phần tử có rất nhiều text (tên người chơi, đồng hồ, danh sách nước đi). Theo luật 4.4.1 (*"If the app has text in the element list, ALWAYS use `wait_for_text`… DO NOT use `wait_for_screen_change`"*), AI **bị cấm** dùng `wait_for_screen_change` cho chính ván cờ này — nhưng `wait_for_text` không diễn tả được "chờ đối thủ đi" vì không biết trước nước đi sẽ là gì.
- **Mâu thuẫn với ví dụ Chat trong 4.5:** Zalo/Messenger là app native có XML, nhưng ví dụ lại dùng `wait_for_screen_change` để chờ tin trả lời — đúng về mặt nhu cầu, sai theo luật 4.4.1.
- **Màn hình lai rất phổ biến:** app native có bản đồ (Grab theo dõi tài xế), trình phát video, WebView trong app, game có menu native. Không chia được gọn thành "XML" hay "Canvas".
- **Sửa:** phân luồng theo **thứ mình chờ**, không theo loại app:

| Đang chờ | Tool | Ví dụ |
|:--|:--|:--|
| Một thứ **gọi tên được** sẽ xuất hiện | `wait_for_text` | "Order summary", "Place Order", tên món |
| Một thứ **gọi tên được** sẽ biến mất | `wait_until_gone` | "Đang tìm tài xế", "Loading" |
| **Một thay đổi chưa biết trước nội dung** | `wait_for_screen_change` | Đối thủ đi cờ, tin nhắn trả lời, cảnh game đổi |
| Một **khoảng thời gian** (chính nó là yêu cầu) | `wait_for_delay` | "Xem video 30 giây", quảng cáo đếm ngược không có text |

- **Hệ quả cho G1:** `wait_for_screen_change` phải **so XML trước** (rẻ, chính xác với app native/web), **so ảnh sau** (cho canvas) — như mục 4.2 G1 bước 4 đã ghi. Như vậy nó dùng tốt cho cả native lẫn canvas, không cần cấm.
- **Sửa prompt 4.4:** thay luật 1–2 bằng: *"Prefer `wait_for_text`/`wait_until_gone` whenever you can name what will appear or disappear. Use `wait_for_screen_change` when you are waiting for a change you cannot name in advance (an opponent's move, a reply, a scene change)."* Luật 4 sửa thành: *"Use `wait_for_delay` only when the duration itself is the requirement."*

#### Điểm 2 — "XML chính xác tuyệt đối, siêu nhẹ" là khẳng định quá mức (⚠️ cần sửa câu chữ + thêm kiểm tra)

- **Không nhẹ hơn chụp ảnh nhiều:** trên emulator này mỗi lần dump XML ~0.7–0.8s, ngang một lần chụp. "0 tốn GPU" không phải chỉ số liên quan; chỉ số đúng là **0 lượt gọi AI**.
- **Không chính xác tuyệt đối:** text có thể **có trong XML nhưng không nhìn thấy** — RecyclerView prefetch phần tử ngoài màn hình, WebView giữ DOM của tab ẩn, phần tử bị dialog che, text nằm trong `alpha=0` của hiệu ứng chuyển trang.
- **Sửa G2:** chỉ tính là "thấy" khi phần tử có bounds **nằm trong màn hình**, diện tích > 0, và **không bị che** (dùng overlap warning đã có trong danh sách phần tử). Sửa câu ở mục 0.1 thành "nhẹ hơn và chính xác hơn so ảnh trong đa số app native".

#### Điểm 3 — Tương thích đa model: đúng hướng nhưng "100%" là quá mức (⚠️ cần thêm 3 việc)

- **Thứ tự thực thi:** trong chuẩn OpenAI/Anthropic, nhiều tool call trong một lượt mang nghĩa *song song, độc lập*. Nhiều model được huấn luyện như vậy và **không quen sinh một chuỗi phụ thuộc thứ tự**; một số model local nhỏ chỉ sinh 1 call/lượt; một số API còn có cờ tắt multi-call. → Phải **ghi rõ trong mô tả tool và prompt** rằng danh sách được chạy *tuần tự theo thứ tự*, và đo "action/lượt" riêng cho từng model khi đổi model.
- **Mỗi tool call phải có tool result:** OpenAI và Anthropic **từ chối request** nếu có tool call không có kết quả tương ứng. Khi chuỗi bị dừng giữa chừng, **mọi call còn lại phải nhận kết quả `skipped`** (code hiện tại đã làm cho burst — phải giữ nguyên cho G1–G3 và viết test). Đây là điều kiện bắt buộc để "đổi model không phải sửa code".
- **Graceful Fallback đúng**, nhưng lợi ích của G **phụ thuộc vào việc model chịu gộp**. Model chỉ sinh 1 call/lượt sẽ không nhanh hơn — vẫn an toàn, nhưng không đạt mục tiêu ≥ 2 action/lượt.
- Bỏ tên model cụ thể (GPT-4o, Claude 3.5/3.7…) khỏi kế hoạch — sẽ lỗi thời nhanh; ghi chung "các provider có function calling".

#### Điểm 4 — Soft Handover đúng, nhưng thiếu giới hạn lặp (⚠️ cần bổ sung)

- Timeout không phải lỗi — **đồng ý**. Nhưng nếu đối thủ bỏ ván, người kia không trả lời, hay app treo, AI sẽ gọi lại tool chờ **vô hạn**, mỗi lần tốn một lượt AI.
- **Sửa:** đếm số lần **chờ hết giờ liên tiếp cho cùng một mục tiêu**; từ lần thứ 3, kết quả tool ghi rõ *"đã chờ X lần, tổng Y giây, không có thay đổi"* để AI tự quyết định dừng hoặc báo người dùng. Tổng thời gian chờ của cả tác vụ cũng nên có trần (cấu hình được).
- Kết quả timeout phải kèm **danh sách bước đã chạy** trong chuỗi (đã ghi ở 4.3) — giữ nguyên.

#### Điểm 5 — "Commitment Guard khóa cứng, không thể bị bấm ngầm" là khẳng định sai (❌ cần sửa câu chữ)

- Guard hiện dựa vào **danh sách từ khóa** (place order, đặt hàng, thanh toán…). Nó **không bắt được**: nút chỉ có icon, ngôn ngữ khác ("Bestellen", "下单", "Commander"), cách diễn đạt khác ("Continue to payment", "Xác nhận & trả tiền", "Swipe to pay").
- **Phần chắc chắn thật sự** là các luật *cấu trúc*: nút cam kết chỉ được ở cuối chuỗi, và `target_text` không được nhắm vào màn hình AI chưa nhìn thấy khi text khớp từ khóa. Phần từ khóa chỉ là *lớp giảm rủi ro*.
- **Sửa câu chữ:** "Commitment Guard giảm mạnh rủi ro bấm nhầm nút cam kết; không thay thế được việc AI tự nhận diện". Bổ sung từ khóa đa ngôn ngữ và nhãn icon (`content-desc`) dần theo log thực tế.

#### Điểm 6 — Thiếu tiêu chí đo cho Round 2 (⚠️ cần bổ sung vào mục 6)

- Thêm vào tiêu chí G-1/G-2: **tỷ lệ chọn đúng tool chờ** (đếm số lần AI dùng `wait_for_delay` khi lẽ ra có thể dùng tool chờ theo sự kiện), **số lần timeout liên tiếp**, và **số lần chuỗi bị dừng vì `target_text` không thấy** — để biết luật phân luồng ở Điểm 1 có được model tuân theo không.

#### Tóm tắt việc cần sửa trong kế hoạch

| # | Vị trí | Sửa |
|:-:|:--|:--|
| 1 | Mục 0.1, 4.4 (luật 1, 2, 4), 9.2 dòng 1 | Phân luồng theo *thứ đang chờ*, bỏ lệnh cấm `wait_for_screen_change` trên app có XML |
| 2 | Mục 0.1, 4.2 G2 | Bỏ "chính xác tuyệt đối / siêu nhẹ"; thêm kiểm tra *nhìn thấy được* (bounds, không bị che) |
| 3 | Mục 0.5, 4.1, 9.2 dòng 2 | Ghi rõ thứ tự tuần tự trong mô tả tool; mọi call bị bỏ qua phải có kết quả `skipped`; bỏ "100%" và tên model cụ thể |
| 4 | Mục 4.3 | Giới hạn số lần chờ hết giờ liên tiếp + trần tổng thời gian chờ |
| 5 | Mục 9.2 dòng 1 | Sửa "khóa cứng, không thể bị bấm ngầm" thành "giảm mạnh rủi ro" |
| 6 | Mục 6 | Thêm chỉ số: chọn đúng tool chờ, timeout liên tiếp, dừng chuỗi vì `target_text` |

---

## 10. THAY ĐỔI SO VỚI BẢN 2

| Bản 2 | Bản 3 | Lý do |
|:--|:--|:--|
| E2 là một phần của burst | Tách thành **Trụ cột G** (G1–G3) và làm trọng tâm | Lượt chờ / lượt kiểm tra là nguồn lượt thừa lớn nhất (cờ vua: 50% số lượt) |
| Chưa có tool chờ theo sự kiện | `wait_for_screen_change`, `wait_for_text`, `wait_until_gone` | Thay `wait_for_delay` cố định và lượt AI chỉ để chờ |
| `expect` (ý tưởng) | Tool phẳng | Tương thích function calling, ít lỗi cú pháp |
| Không có dữ liệu cờ vua | Thêm mục 1.2 | Kiểm chứng trên app canvas, không chỉ Grab |
| Phase 0 "kiểm chứng nén khi không có key" | Đã có bằng chứng (token tụt sau khi làm mới) | Trace cờ vua |
| Không có trạng thái triển khai | Thêm mục 2 | Theo dõi phần đã xong / còn lại |
| — | Thêm **Trụ cột H** (rút gọn danh sách phần tử) | Trang web dài làm context tăng ~6k token/lượt |
| Trụ cột F2, I nằm rải rác | Gom vào mục 5, I ghi rõ "không macro mù" | Theo review |

---

## 11. PR UPSTREAM (`google/artemis`) ĐÃ GỘP — KHÔNG GỘP LẠI

> Trước khi gộp một PR của `google/artemis`, tra bảng này. Khi upstream merge chính các PR này, lúc `git merge upstream/main` sẽ đụng đúng các đoạn code đó: giữ bản đã có ở đây (riêng #171 giữ bản có sửa `clear_existing`).

| PR | Tiêu đề | Gộp ngày | Nhánh | File chính | Ghi chú |
|:-:|:--|:-:|:--|:--|:--|
| [#216](https://github.com/google/artemis/pull/216) | fix(adb): launch apps with monkey --pct-syskeys 0 | 2026-11-19 | `adopt/upstream-prs-1` | `artemis/drivers/android/adb_driver.py` | Nguyên bản |
| [#244](https://github.com/google/artemis/pull/244) | fix(coordinates): honor an explicit zero swipe/scroll duration | 2026-11-19 | `adopt/upstream-prs-1` | `artemis/utils/coordinates.py` | Nguyên bản |
| [#181](https://github.com/google/artemis/pull/181) | fix(perception): keep system dialogs clickable, only filter true status/nav bars | 2026-11-19 | `adopt/upstream-prs-1` | `artemis/utils/ui_filter.py`, `artemis/utils/ocr_xml_fusion.py` | Nguyên bản |
| [#171](https://github.com/google/artemis/pull/171) | fix(android): use clipboard paste and verify text entry in input_text | 2026-11-19 | `adopt/upstream-prs-1` | `artemis/drivers/android/adb_driver.py` | **Có sửa:** chỉ gọi helper `clear_text` khi `clear_existing=True` |
| [#193](https://github.com/google/artemis/pull/193) (thay #189) | fix: render checked/enabled state for labeled controls in compact observation | 2026-11-19 | `main` | `artemis/utils/visualization.py` | Gộp tay, giữ occlusion check |
| [#217](https://github.com/google/artemis/pull/217) | fix(flash): stop after consecutive tool-less turns instead of looping | 2026-11-19 | `main` | `artemis/agents/flash/runner.py`, `artemis/config/agent.py` | Gộp tay, giữ fast_burst |
| [#219](https://github.com/google/artemis/pull/219) | fix(prompts): ask for a progress note, not for written-out reasoning | 2026-11-19 | `main` | `flash_runner.md`, `prompts.py` | Gộp tay |
| [#221](https://github.com/google/artemis/pull/221) | fix(checker): stop final-check retries from copying the previous final verdict | 2026-11-19 | `main` | `checker.py`, `checker.json` | Gộp tay, giữ goal_requirements |

### Đã xem, chưa gộp
| PR | Lý do |
|:-:|:--|
| #226, #148, #130 | Có thể gộp (vòng lặp Operator không ra action; Checker dùng tool calling cho endpoint OpenAI; gõ Unicode khi clipboard bị chặn) |
| #163, #176, #175, #112, #161 | Không gộp lúc này — tính năng lớn hoặc dựa trên lịch sử repo cũ |
