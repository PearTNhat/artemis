# HƯỚNG DẪN DÀNH CHO AI AGENT PHÁT TRIỂN & TỐI ƯU ARTEMIS

## 1. Triết lý & Mục tiêu tối cao: APP-AGNOSTIC TRÊN MỌI ỨNG DỤNG

Dự án tập trung tối ưu hệ thống ARTEMIS (Mobile Automation Agent) để điều khiển thiết bị di động **thông minh hơn, nhanh hơn, chính xác và tin cậy trên MỌI ỨNG DỤNG ANDROID**.

> [!IMPORTANT]
> **NGUYÊN TẮC BẤT BIẾN: KHÔNG ĐƯỢC TẬP TRUNG HAY THIÊN VỊ RIÊNG BẤT KỲ APP NÀO**
> - Tuyệt đối không hardcode, không viết luật riêng hay điều kiện đặc thù cho bất kỳ ứng dụng đơn lẻ nào (Grab, Cờ vua, Shopee, TikTok, Canvas, Game, v.v.).
> - Các app cụ thể chỉ đóng vai trò là **dữ liệu đo đạc thực nghiệm (benchmark/trace)** để kiểm chứng tính tổng quát.
> - Mọi tối ưu hóa bắt buộc phải là giải pháp tổng quát theo trạng thái hệ điều hành/giao diện Android. Bất kỳ thay đổi nào làm lợi cho một app mà gây hại, làm chậm hoặc tạo ngoại lệ cho các app khác đều bị nghiêm cấm.

Mục tiêu cốt lõi: Chuyển đổi từ cơ chế *"AI cầm tay chỉ việc từng bước nhỏ"* sang mô hình *"AI giao việc theo trạng thái kỳ vọng, thiết bị tự chờ và tự kiểm tra"* để giảm tối đa số lượt gọi AI thừa và độ trễ trên mọi loại ứng dụng.

> [!IMPORTANT]
> **Nguồn dữ liệu màn hình lúc chạy: ảnh chụp → SVG, không đọc cây XML/Accessibility** (`artemis/vision/svg_observation.py`, `svg_mode()` luôn đúng). Không viết code mới dựa vào `resource-id`, `clickable`, `scrollable` hay thuộc tính Accessibility khác. XML chỉ dùng để chấm điểm offline.

> [!IMPORTANT]
> **Chỉ phát triển Flash.** Pro (`artemis/graph/`, `artemis/agents/operator/`, `artemis/agents/validator/`...) đã đóng băng: không thêm tính năng, không tối ưu, không lấy làm mẫu. Khi sửa phần dùng chung, chỉ cần giữ cho test của Pro không vỡ.

---

## 2. Các nguyên tắc kiến trúc cốt lõi (Bắt buộc tuân thủ)

### 2.1. Phân định theo trạng thái kỳ vọng (Universal State Expectation)
Không suy đoán theo loại app, chỉ phân loại theo điều kiện mà tác vụ đang chờ đợi:
- **Biết rõ text sẽ xuất hiện:** Dùng `wait_for_text` (chờ màn hình mới tải xong, thông báo, kết quả tìm kiếm).
- **Biết rõ text sẽ biến mất:** Dùng `wait_until_gone` (chờ loading spinner kết thúc, dialog/popup đóng).
- **Chờ giao diện biến chuyển chưa biết trước nội dung:** Dùng `wait_for_screen_change` (tin nhắn mới, cập nhật danh sách, animation kết thúc, đối thủ đi lượt mới — so khớp pixel diff 64x64, che nhiễu đồng hồ/status bar).
- **Bản thân thời gian là mục tiêu:** Dùng `wait_for_delay` (nghe âm thanh trong 30s).

### 2.2. Không chạy mù (Anchor Guard & Visibility Guard)
- Khi tương tác xuyên màn hình mà AI chưa nhìn thấy, bắt buộc dùng `target_text`.
- Dữ liệu màn hình mới phải đi qua đầy đủ pipeline `session.observe()` để tự động kích hoạt:
  - **Ambiguity Guard:** Chặn thao tác khi phát hiện nhiều phần tử trùng text ở các vị trí khác nhau để tránh bấm nhầm.
  - **Occlusion Guard:** Chặn thao tác khi phần tử bị che khuất bởi dialog, floating button hoặc banner đè lên.
  - **Commitment Guard:** Ngăn chặn tuyệt đối việc tự động bấm vào các nút cam kết nhạy cảm (thanh toán, xác nhận đơn hàng, chuyển tiền, xóa tài khoản) trên màn hình chưa thấy.

### 2.3. Soft Handover thông minh (Không tự ngắt ngang khi timeout)
- Không đặt trần cứng tự ý dừng tác vụ khi hết giờ chờ (trừ khi người dùng cấu hình rõ).
- Khi hết thời gian chờ: Chụp ảnh màn hình gửi AI kèm thông tin đếm (ví dụ: *"Lần chờ thứ 3, tổng 90s, màn hình vẫn như cũ"*). AI sẽ nhìn thực tế (spinner còn quay hay màn hình bị đơ) để quyết định chờ tiếp hay xử lý sự cố.

### 2.4. Bảo vệ chuỗi thao tác (Burst Safety)
- Sau một bước chờ trong chuỗi, **CHỈ cho phép** chạy tiếp các thao tác dùng `target_text` hoặc các thao tác **không có mục tiêu màn hình cũ** (`press_key`, `input_text` vào ô đang focus, `swipe` theo hướng, `manage_app`, `back`).
- Nếu thao tác phía sau chứa index hoặc tọa độ `[x, y]` của màn hình cũ: Bắt buộc dừng chuỗi ngay lập tức để AI quan sát lại màn hình mới, tránh bấm nhầm phần tử khác.
- Sau bất kỳ thao tác `target_text` nào, phải đánh dấu trạng thái màn hình đã có thể thay đổi (`has_waited = True`) để bảo vệ các thao tác index tiếp theo.

### 2.5. Phòng thủ cấu trúc phẳng (`flatten_hierarchy`)
- Mọi hàm xử lý và so khớp UI (`compare_xml_hierarchy`, `find_matching_text_elements`, `clean_ui_elements`) đều phải bọc qua `flatten_hierarchy`.
- Đảm bảo hệ thống hoạt động ổn định 100% trên mọi dòng máy, ROM và phiên bản Android dù danh sách phần tử là danh sách phẳng hay cây lồng nhau (`children`).

### 2.6. Bất biến 1-to-1 ToolMessage
- Mỗi `tool_call` gửi lên mô hình LLM bắt buộc phải có đúng một `ToolMessage` tương ứng (trả về kết quả thực thi hoặc trạng thái lỗi/bị chặn an toàn) nhằm đảm bảo tính tương thích Function Calling chuẩn toàn cầu và không bao giờ gây lỗi HTTP 400 Bad Request.

### 2.7. Quy tắc CẤM Hardcode chuỗi & Tư duy theo UI Pattern tổng quát
- **Tuyệt đối KHÔNG hardcode danh sách text cụ thể vào code hoặc prompt:**
  - Không liệt kê các tên nút riêng của một app (ví dụ: KHÔNG viết `"Add to Basket"`, `"Place Order"`, `"Confirm address"`, `"Vui lòng nhập"`, `"Bắt buộc"`, v.v.).
  - Sang các app khác hoặc ngôn ngữ khác (tiếng Việt, tài chính, đặt vé, dịch vụ công), các chuỗi này sẽ hoàn toàn khác và làm hệ thống phán đoán sai lệch.
- **Luôn quy về UI Pattern và trạng thái phần tử do bộ đọc SVG gắn:**
  - Thay vì gọi tên nút bấm, hãy gọi đúng bản chất UI: **"Sticky Bottom CTA / Primary Action Bar"** (nút hành động chính ghim cố định ở đáy màn hình).
  - Thay vì tìm chuỗi text báo lỗi tiếng Việt/Anh, hãy đọc trạng thái của phần tử SVG (`svg_observation._element`): `data_kind`, các từ trong `data_state` (có `error`), `checked`, `selected`, `focused`, `unavailable` (mờ/khoá). Phần tử SVG **không có** khoá `error` và `enabled`.
  - Khi màn hình đứng yên, chỉ trả về thông báo trung tính: `(no visible change)` hoặc `(no visible change; element error: '{err}')`.

### 2.8. Quy tắc Form có nút ghim đáy & Trạng thái có sẵn (Pre-existing State)
- **Nút ghim đáy không có nghĩa là đã xem hết trang:**
  - Khi màn hình có thanh hành động chính ghim ở đáy nhưng nội dung form ở giữa còn cuộn được (`screen_scrollable` hoặc phần tử bị che khuất ở mép dưới), AI bắt buộc phải cuộn kiểm tra các trường bắt buộc ẩn bên dưới trước khi bấm xác nhận.
- **Thận trọng với dữ liệu có sẵn (Giỏ hàng cũ, form điền sẵn):**
  - Khi app mở ra đã có sẵn giỏ hàng (ví dụ: `1 Item`) hoặc form điền sẵn từ phiên trước, AI tuyệt đối không được "nhận vơ" là tác vụ đã xong.
  - Phải coi đó là trạng thái lạ, bắt buộc phải vào kiểm tra chi tiết nội dung (tên món, số lượng, thông số) có trùng khớp chính xác với yêu cầu của người dùng hay không rồi mới được tiến hành tiếp.

### 2.9. Tối ưu thời gian chờ & Bộ nhớ chặn lặp bền vững
- **Cắt chờ ngay khi màn hình đã đổi xong (`wait_for_screen_change`):**
  - Hỗ trợ tham số `after="my_action"` (mặc định) và `after="external"`.
  - Nếu sau cú bấm của chính mình mà màn hình đã đổi và ổn định xong (`after="my_action"`), lệnh chờ phải trả về ngay (`"Screen already changed..."`), tuyệt đối không được ngồi chờ đến hết giờ timeout.
  - Chỉ khi chờ bên ngoài (`after="external"`, như cờ vua/chat) mới giữ lệnh chờ sau khi thao tác của mình đã hoàn tất.
- **Chặn bấm lặp bền vững (`_ineffective_taps`):**
  - Bộ nhớ ghi nhận các cú bấm không tác dụng phải lưu theo vùng và hash/signature màn hình, **không được bị reset** bởi các thao tác xen giữa (như lệnh chờ `wait`, hoặc thao tác thử nghiệm khác). Chặn ngay việc bấm lặp lại cùng một nút trên cùng trạng thái màn hình.

---

## 3. Quy trình làm việc bắt buộc cho AI Agent

> [!IMPORTANT]
> **Trước khi sửa** phần điều khiển thiết bị (capture, observe, executor, swipe/settle), Flash (`artemis/agents/flash/`) hoặc app workflow (`artemis/workflow/`): tra [`docs/LOI_DA_GAP.md`](docs/LOI_DA_GAP.md) theo 3 lớp, **không đọc cả file**:
> 1. Đọc **mục 1 "Bài học chung"**.
> 2. Grep **tên file, tên hàm sắp sửa** và các mã `L-NNN` có trong đoạn code đó.
> 3. Grep 2–3 **từ khoá triệu chứng** trên các dòng tiêu đề (`grep -nE '^#+ .*L-[0-9]{3}' docs/LOI_DA_GAP.md | grep -iE 'vuốt|cuộn'`).
>
> Đọc trọn các mục khớp. Mục cũ có thể mô tả code thời XML đã bỏ: đối chiếu với code hiện tại trước khi làm theo. Chỉ đọc cả file khi dọn chính file đó hoặc thiết kế lại một phần lớn.
>
> **Sau khi sửa một lỗi** thuộc phạm vi đó: thêm một mục `[L-NNN]` (triệu chứng, nguyên nhân gốc, cách sửa, tên file/hàm đã sửa, tên test hồi quy). Grep mã mới trước khi dùng để không trùng số; tiêu đề nêu triệu chứng bằng từ dễ tìm.

### 3.1. Sửa lỗi: viết test tái hiện TRƯỚC khi sửa code

1. **Tìm nguyên nhân gốc** từ trace/log, không sửa theo phỏng đoán.
2. **Viết test tái hiện** từ dữ liệu thật của trace (loại fixture theo mục 3.2). Test kiểm hành vi người dùng cần, không kiểm chi tiết cài đặt bên trong.
3. **Chạy test trên code chưa sửa: bắt buộc phải đỏ, đúng vì lỗi đang xét.** Đỏ do sai import, thiếu fixture hoặc mock sai thì không tính.
4. **Sửa code đến khi test xanh.** Không nới điều kiện của test để cho qua. Nếu test viết sai thì sửa test, rồi chứng minh lại là nó đỏ trên code cũ.
5. **Thêm ca đối chứng:** trường hợp gần giống nhưng hành vi không được đổi (ca này có thể xanh ngay từ đầu).
6. **Chạy hồi quy ở mục 3.2** và ghi kết quả đỏ → xanh vào mục `[L-NNN]`.

**Khi unit test không tái hiện được** (AI trả lời khác nhau giữa các lượt, thời gian chờ, độ trôi khi vuốt): test phần logic tất định của hệ thống nếu có, phần còn lại đo trước/sau trên thiết bị cùng điều kiện. Không tái hiện được bằng cách nào thì ghi rõ "chưa tái hiện", không kết luận đã sửa xong.

### 3.2. Sau khi hoàn thành thay đổi

Mỗi khi AI Agent hoàn thành bất kỳ thay đổi mã nguồn, tính năng mới hoặc vá lỗi nào:

1. **Kiểm tra hồi quy toàn diện (Regression Test) & Lưu ảnh mẫu (Fixture):**
   - **Lỗi liên quan đọc ảnh / OCR / SVG / bố cục / nhận diện control / đo tick / vuốt:** lưu **1 ảnh chụp thật đại diện** từ trace vào `tests/fixtures/svg_regression/` (kiểm không chứa thông tin cá nhân/nhạy cảm) kèm test hồi quy chạy xuyên suốt trên ảnh đó để tránh sau này sửa bộ đọc ảnh làm hỏng lại ca cũ; nếu cần test logic nhanh thì lưu thêm JSON phần tử vào `tests/fixtures/svg_choice/`.
   - **Lỗi thuần logic (guard, state, prompt, API):** dùng dữ liệu dựng gọn / JSON nhỏ, không thêm ảnh thừa.
   - Chạy lệnh kiểm thử sau trong thư mục `artemis`:
   ```bash
   uv run python scripts/test_fast.py
   ```
   Đổi prompt hoặc lời nhắc cho AI: chạy `uv run python scripts/ai_cases.py -n 20` (gọi Gemini, không cần điện thoại), không ca đối chứng nào được `WORSE`.
   Script chạy đủ mọi ca của `tests/unit/{mcp,agents,llm}` trên nhiều tiến trình (~1 phút), tự giảm số tiến trình khi thiếu RAM. Chạy tuần tự khi cần đối chiếu: `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`.
   Chỉ được kết luận hoàn thành khi **toàn bộ test cases đều pass 100%**.

2. **Cập nhật Roadmap & Nhật ký tối ưu:**
   Mở file [`KE_HOACH_TOI_UU_ARTEMIS.md`](KE_HOACH_TOI_UU_ARTEMIS.md):
   - Cập nhật trạng thái `✅ Xong` tại bảng **Mục 2 ("TRẠNG THÁI TRIỂN KHAI")**.
   - Cập nhật mục **"LỊCH SỬ PHIÊN BẢN (VERSION CHANGELOG)"** nếu có thay đổi hoặc nâng cấp phiên bản kiến trúc.
   - Ghi chú tóm tắt giải pháp kỹ thuật và số lượng test case kiểm chứng.
   - Nếu có thực hiện benchmark/trace mới, bổ sung số liệu (lượt AI, thời gian) vào **Mục 1 ("DỮ LIỆU THỰC NGHIỆM")**.

3. **Cập nhật tài liệu luồng khi luồng đổi thật:**
   Chỉ sửa [`docs/FLOW_DIEU_KHIEN_THIET_BI.md`](docs/FLOW_DIEU_KHIEN_THIET_BI.md) khi thêm/bỏ một tầng, đổi nguồn dữ liệu, đổi thứ tự chốt chặn, hoặc đổi đầu vào/đầu ra của một tầng. Sửa lỗi bên trong một tầng thì không cần.
   - Sửa **thẳng phần mô tả**, không ghi nhật ký, không ghi số dòng, giữ file khoảng 150 dòng.
   - `tests/unit/agents/test_flow_doc_names.py` đỏ nghĩa là file/hàm nêu trong tài liệu đã đổi tên hoặc bị xoá: đọc lại đoạn mô tả đó, không chỉ thay tên cho test xanh.


---

## 4. Quy tắc chọn Model Gemini (Hạn chế Rate Limit)

- Khi cấu hình hoặc chọn model Google Gemini cho các tác vụ mặc định / fallback (trong `config/artemis*.jsonc` hoặc script), **bắt buộc ưu tiên dùng `gemini-3.1-flash-lite`** để giảm thiểu tối đa lỗi giới hạn tần suất (`HTTP 429` Rate Limit) so với các bản `gemini-3.6-flash` / `gemini-3.5-flash`.
- Ví dụ cấu hình ưu tiên:
  ```json
  "default": {
    "provider": "google",
    "model": "gemini-3.1-flash-lite",
    "fallback": {
      "provider": "google",
      "model": "gemini-3.5-flash-lite"
    }
  }
  ```
- Nếu chạy kèm local Qwen (`config/artemis.qwen35.jsonc`), phần Google / fallback vẫn ưu tiên `gemini-3.1-flash-lite` để tránh nghẽn quota.

---

## 5. Tổ chức file: không dồn code vào một file lớn

AI đọc code theo đoạn. Một tính năng rải ở nhiều chỗ trong file nghìn dòng sẽ buộc phải grep và đọc nhiều đoạn, tốn token và dễ sót chỗ. Khi viết code mới:

- **Mỗi tính năng một module.** Một tính năng mới của Flash (guard mới, bộ nhớ mới, loại câu hỏi mới) được viết thành module riêng trong `artemis/agents/flash/`, không viết thêm vào `runner.py`.
- **Cần `self` thì dùng mixin.** Nếu code cần trạng thái của `FlashRunner`, viết thành mixin (mẫu: `form_memory.py` → `FormMemoryMixin`, `form_probe.py` → `FormProbeMixin`) rồi thêm vào `class FlashRunner(...)`. Lời gọi `self._xxx` giữ nguyên, test cũ chạy được ngay.
- **Hàm thuần đặt ngoài class.** Logic không cần `self` (so khớp nhãn, tính hình học, lọc phần tử) là hàm module-level, để test gọi thẳng mà không phải dựng runner bằng `object.__new__`.
- **`runner.py` chỉ giữ:** vòng lặp turn, dựng observation/tail, điều phối thực thi tool và gọi các guard. Không thêm logic nghiệp vụ mới vào đây.
- **Ngưỡng:** file > ~1500 dòng thì không thêm tính năng mới vào, mà tách ra. Hàm > ~150 dòng thì chia thành hàm con.
- **Chốt tự thao tác** (tự mở mục, tự bấm nút): ghi cú bấm vào `NavigationMemory` qua `_note_system_tap` kèm nguồn; không tự bấm lại đường đã quay về cùng màn, trừ khi người dùng chọn; không nhớ sự đồng ý hay lần chặn chỉ theo index hoặc tên nút (L-260).
- **Test chuỗi:** thêm hoặc sửa chốt tự thao tác phải có ca nhiều màn trong `tests/unit/agents/test_flash_guard_chains.py` (điện thoại giả `flash_phone.py`, chốt thật), gồm đường quay lại, câu trả lời của người dùng và ca đối chứng; đường chạy bình thường không tăng lượt AI, lần đọc màn, số cú bấm hay số lần hỏi.
- **Tách code cũ:** commit riêng, chỉ di chuyển code, không đổi logic (`refactor(flash): extract ... into ...`), mỗi module một commit, chạy hồi quy ở mục 3 sau từng bước. Không trộn refactor với sửa lỗi trong cùng commit.
- **Sau khi tách:** cập nhật bảng module bên dưới; sửa [`docs/FLOW_DIEU_KHIEN_THIET_BI.md`](docs/FLOW_DIEU_KHIEN_THIET_BI.md) nếu file hoặc hàm nêu trong đó đổi chỗ.

**Bản đồ module Flash hiện có:**

| File | Nội dung |
|---|---|
| `flash/runner.py` | `FlashRunner`: vòng lặp turn, dựng tail, thực thi/burst, gọi guard |
| `flash/form_memory.py` | `FormMemoryMixin`: bộ nhớ form đã trả lời, bằng chứng tick, guard CTA, nhắc per-turn, hỏi lại (L-097, L-100) |
| `flash/control_goals.py` | Đối chiếu yêu cầu trạng thái với chuỗi thay đổi đã quan sát và trạng thái cuối (L-234) |
| `flash/control_states.py` | Hàm thuần: trạng thái switch/checkbox/radio trước → sau cú bấm cho ToolMessage, "trang trống, có thể đang tải", bằng chứng báo xong theo trạng thái control (L-232) |
| `flash/tap_targets.py` | Hàm thuần: mọi điểm của click/long_press/click_sequence (index hoặc toạ độ 0-1000) thành danh sách mục tiêu kèm phần tử, dùng chung cho các chốt (L-229); đổi điểm pixel sang 0-1000 (L-312), tên ngay cạnh ảnh, tên của món khác (L-317) |
| `flash/tap_context.py` | Hàm thuần: tên của phần tử ngoài chữ của chính nó: thẻ cạnh cùng ảnh, tiêu đề trên ô, icon trong ô; phần tử khác mới khớp lời mô tả (L-331) |
| `flash/guard_policy.py` | Chính sách chung cho hai chốt suy đoán, giới hạn tạm dừng theo màn và thao tác (L-225); là tầng quyết định duy nhất của hai chốt đó, chốt không giữ bộ nhớ chặn riêng (L-227); bộ nhớ gõ chữ bịa theo ô: `protect` → `ask_user` → `protect`, không bao giờ `warn` (L-236) |
| `flash/form_progress.py` | Tiến triển theo bản đồ form, mục tiêu và thời gian bàn giao (L-225) |
| `flash/tap_guards.py` | `TapGuardsMixin`: chặn tap nhắm sai, hàng bị thanh đáy che, option người dùng đã từ chối, món chưa hỏi + thẻ `pick_item` hệ thống |
| `flash/pick_answer.py` | Hàm thuần: câu trả lời `pick_item` giữ cho cả danh sách, chặn bấm món khác kèm chỉ số món + nút của thẻ, hỏi lại sau 3 lần bấm ngược (L-204); lời nhắc theo tên, dòng PHẢI LÀM của lựa chọn (L-205) |
| `flash/user_pick_guard.py` | `UserPickGuardMixin`: lựa chọn món mới nhất vào PHẢI LÀM; chặn mô tả một lựa chọn form mà bấm lựa chọn khác, chặn tick lựa chọn người dùng không chọn (L-205); guard "trang món sai" L-207 đã bỏ (L-215) |
| `flash/choice_handler.py` | `ChoiceHandlerMixin`: xử lý `ask_user_choice`, định dạng câu trả lời, ghi bước user choice |
| `flash/form_probe.py` | `FormProbeMixin`: cuộn thăm dò gom nhóm `form_options` trước khi hiện thẻ, lưu bản đồ màn `_form_probe_map` |
| `flash/form_stitcher.py` | Ghép cặp màn hình theo toạ độ cuộn + khử trùng Union-Find + gom nhóm 1 lần trên toàn trang theo tín hiệu thị giác (`bold`, `box`, lề trái, chip luật) (L-175) |
| `flash/form_applier.py` | `FormApplierMixin` + hàm thuần: tự áp dụng lựa chọn `form_options` ngược từ đáy theo bản đồ màn đã lưu, kiểm `tick_pixels` + dịch dọc 1D row-profile (L-172); đo tick ở chỗ hàng đã trôi tới (L-206) |
| `flash/row_hold.py` | `RowNames`: tên của hàng sắp bấm và các hàng quanh nó còn ở chỗ lúc đọc màn không, so trên ảnh (L-276) |
| `flash/scroll_anchor.py` | Hàm thuần: neo cuộn (quãng cuộn thật giữa 2 màn), chrome ghim chịu rung px, tiêu đề là nhãn món (L-167); `shared_anchors` bỏ cặp neo đổi vai trò chữ ↔ khung (L-238) |
| `flash/preselected.py` | Hàm thuần: mục app đã chọn sẵn mà người dùng bỏ tick trên thẻ, việc bỏ tick cho applier (L-302) |
| `flash/scroll_picture.py` | Đo trang cuộn bao nhiêu trên ảnh, giới hạn theo hướng vuốt (`page_move`); `PageTrack`: vị trí từng màn trên trang; `page_order`: xếp màn theo trang (L-297) |
| `flash/unavailable_options.py` | Hàm thuần: chép cờ `unavailable` (do bộ đọc SVG `choice_controls.mark_disabled` đo trên chữ thật) lên lựa chọn của thẻ hỏi (L-107, L-214; bộ quét ảnh `dimmed_options` thời XML đã xoá) |
| `flash/probe_shots.py` | Hàm thuần: `load_screenshot`, `screenshot_of` dùng chung cho form probe / applier / tick_pixels |
| `flash/completion_evidence.py` | `CompletionEvidenceMixin`: bằng chứng hệ thống tự ghi (nhãn đã bấm, màn đã thao tác, lựa chọn form đã áp) cho kiểm PHẢI LÀM (L-109) |
| `flash/tick_pixels.py` | Hàm thuần: tick của ô chọn không có `checked`, đo độ lấp trên ảnh trước/sau cú bấm (L-111) |
| `flash/user_choice.py` | Kiểm tra/chuẩn hoá `ask_user_choice`, thẻ chờ người dùng, trích nhóm form, tìm danh sách món |
| `flash/typed_field_guard.py` | Hàm thuần: chặn 1 lần cú bấm vào ô nhập đang chứa chữ agent đã gõ (L-174) và hàng gợi ý/kết quả thiếu chữ đã gõ (L-176); có đúng 1 hàng đọc đúng câu đã gõ thì tự dời cú bấm sang đó, không có hàng đúng thì không chặn (L-219); gợi ý thêm hãng người dùng không nói (L-320); chặn `input_text` vào ô chọn/icon/nút ghim đáy (L-224) |
| `flash/permission_guard.py` | `PermissionGuardMixin`: hộp thoại quyền hệ thống (theo gói cửa sổ focus) phải hỏi người dùng trước khi bấm (L-176); thẻ hiện ngay khi thấy hộp thoại, hệ thống tự bấm nút người dùng chọn (L-278) |
| `flash/dialog_consent.py` | `DialogConsent` + hàm thuần: câu trả lời của người dùng cho đúng một hộp thoại quyền, nhận ra hộp thoại bằng ảnh phần câu hỏi (L-284) |
| `flash/nameless_card_guard.py` | `NamelessCardGuardMixin` + hàm thuần: chặn bấm ảnh thẻ món (danh sách thẻ cùng cỡ) khi tên thẻ chưa hiện trên màn (L-178), và bấm món duy nhất đọc được tên khi các thẻ khác chưa hiện tên (L-179) |
| `flash/banner_guard.py` | `BannerGuardMixin` + hàm thuần: cú bấm/gõ rơi vào thông báo nổi đè lên app → vuốt ẩn 1 lần rồi để AI ngắm lại (L-178) |
| `flash/stop_point_guard.py` | `StopPointGuardMixin`: báo xong khi nút của bước cuối chưa hiện → thẻ "Đi tiếp / Dừng ở đây" (L-184); chọn "Đi tiếp" thì hệ thống tự bấm nút kế tiếp (L-221); AI kiểm không trả lời sau 2 lần thì hỏi người dùng (L-245) |
| `flash/form_extras.py` | `FormExtrasMixin` + hàm thuần: nhận ô ghi chú và bộ "− số +" theo hình, hiện trên thẻ, tự điền (L-185) |
| `flash/typed_source_guard.py` | `TypedSourceGuardMixin` + hàm thuần: chữ AI gõ vào ô phải có nguồn từ người dùng (không tính gợi ý trong ô), ca lửng lơ hỏi AI 1 câu (L-186) |
| `flash/pick_applier.py` | `PickApplierMixin` + hàm thuần `resolve_pick_tap_target`: tự mở món người dùng chọn trên thẻ `pick_item` (bấm tên/ảnh, không bấm `+`) (L-211) |
| `flash/form_errors.py` | Hàm thuần: lỗi form sau cú bấm (dòng `error` mới, hoặc câu mới ngay dưới ô/nhóm sau khi bấm nút) và danh sách mục bắt buộc còn thiếu trên màn (L-220) |
| `flash/form_error_ask.py` | `FormErrorAskMixin` + hàm thuần: app báo lỗi mới dưới đúng một ô nhập trống (ghi chú của thẻ hoặc ô thường) → hỏi người dùng đúng ô đó, tự gõ vào ô tìm lại theo tên rồi đọc lại (L-235); chữ chỉ dùng trên đúng form, chữ bị app từ chối hỏi lại để sửa (L-242); giữ chữ người dùng vừa sửa trên máy; app đang báo lỗi thì không có lựa chọn bỏ trống (L-243, L-251) |
| `flash/card_fields.py` | `CardFieldsMixin`: chữ người dùng ghi cho ô nhập trên thẻ, hệ thống cuộn tới ô theo bản đồ form và gõ trước khi AI đi tiếp (L-255), chỉ khi vẫn ở đúng form (L-256) |
| `flash/form_answer_scope.py` | `FormAnswerScopeMixin` + hàm thuần: câu trả lời của thẻ thuộc form nào (`same_form`, `same_page`), bị xoá khi rời form (L-243); chữ nào đã dùng, chữ nào còn hợp lệ cho trang sau (L-244) |
| `flash/form_box_text.py` | Hàm thuần: tìm ô theo tên, đọc chữ trong ô, so chịu lỗi OCR (`value_in_box`) và so chặt để cho phép ghi đè (`same_text`) (L-244); `TypedBox`: nhớ ô lúc gõ để đọc lại đúng ô đó (L-277) |
| `flash/pick_change.py` | `PickChangeMixin` + hàm thuần: câu trả lời trên thẻ nào cũng có thể đổi lựa chọn, "xem thêm" không phải tên món, dòng yêu cầu gốc bị thay thế (L-246) |
| `flash/item_choice_guard.py` | `ItemChoiceGuardMixin` + hàm thuần: nút cộng của thẻ món chưa chọn, nút đáy của form chưa hỏi, giỏ có từ trước run, thẻ form gửi trống = không chọn gì (L-247, L-251) |
| `flash/system_ask.py` | `SystemAskMixin` + hàm thuần: hệ thống tự hiện thẻ khi màn đã có sẵn câu hỏi (form chưa hỏi, hộp thoại quyền); `system_card` cho mọi thẻ có câu trả lời cố định (L-248) |
| `flash/block_notice.py` | Hàm thuần: ghi cho giao diện biết hệ thống đã chặn, sửa đích hay làm thay lệnh của AI, kể cả lời báo xong bị từ chối (L-272); màn không đổi (L-319); AI định làm gì và hệ thống đã làm gì (L-282) |
| `flash/after_wait.py` | `AfterWaitMixin` + hàm thuần: xem lại màn sau khi chờ người dùng, còn đúng form không, cú bấm dự định trước thẻ còn đúng chỗ không (L-269) |
| `flash/unconfirmed_picks.py` | `UnconfirmedPicksMixin` + hàm thuần: lựa chọn đã bấm mà chưa thấy tick: tự kiểm lại, tick ô trống, hỏi mục không rõ, giới hạn bấm lại (L-268, L-269) |
| `flash/list_choice.py` | `ListChoiceMixin`: danh sách nào người dùng phải chọn (một câu hỏi riêng cho AI), tự mở thẻ, "+" chưa rõ tên món, bù thẻ một lựa chọn (L-254); báo xong ở danh sách chưa ai chọn thì hiện thẻ chọn món (L-261); nhìn màn giữa hai lượt AI: thấy danh sách món chưa ai chọn thì hiện thẻ ngay, câu chung chung không được coi là chọn theo thứ tự (L-265) |
| `flash/list_cards.py` | Hàm thuần: tìm thẻ của danh sách theo kiểu chữ của tên lặp lại và giá/điểm đi kèm (`text_cards`), dùng màu và cỡ chữ do `vision/text_look.py` đo (L-303); `cut_names`: món ở mép dưới mới đọc được một phần (L-346) |
| `flash/list_memory.py` | `ListMemoryMixin` + hàm thuần: nhớ mọi mục của danh sách đã cuộn qua (theo thẻ, không theo một dòng chữ, L-256), bù vào thẻ chọn món, cuộn lại tới mục được chọn (L-249); tự cuộn mà mất hết mục cũ thì lùi nửa quãng đọc phần bị nhảy qua (L-265) |
| `flash/twin_items.py` | `TwinItemsMixin` + hàm thuần: phân biệt các mục cùng tên bằng cả thẻ, tên ngắn nhất đủ để không trùng, hỏi khi không rõ, chặn AI bấm sang mục cùng tên khác (L-257) |
| `flash/goal_pick.py` | `GoalPickMixin` + hàm thuần: mục mà chính yêu cầu chỉ ra (theo tên hoặc quy tắc), kiểm bằng chứng trên thẻ, bấm mục khác thì hệ thống mở mục đúng (L-258) |
| `flash/form_card_trim.py` | Hàm thuần: thẻ form chỉ còn phần người dùng chưa trả lời, ô nhập không lặp lại thành lựa chọn (L-259); nhóm đã trả lời nhận theo tiêu đề và dấu tick của chính nó (L-260); `groups_from_memory` trả tên và lựa chọn đã biết cho form đọc từ giữa trang (L-342) |
| `flash/go_on_consent.py` | `GoOnConsent` + hàm thuần: quyền "Đi tiếp" thuộc đúng bước người dùng đồng ý, khi nào hệ thống được tự bấm lại (L-260) |
| `flash/form_either_or.py` | `FormEitherOrMixin` + hàm thuần: ô nhập và công tắc thay cho ô đó là một lựa chọn trên thẻ, AI đọc nghĩa công tắc một lần (L-251) |
| `flash/offer_panel.py` | `OfferPanelMixin` + hàm thuần: danh sách nằm trong bảng quảng cáo app tự trượt lên thì hệ thống tự kéo xuống một lần, không đóng được mới trả lại cho AI (L-322, L-345); popup và tấm trượt trên trang bị làm tối (`vision/popup_panel.py`) được xét ngay giữa hai lượt AI (L-346); tìm X theo hình, không có X thì bấm chỗ trống bên cạnh (L-348); tắt không được thì vẽ khung bảng vào SVG cho AI (L-349) |
| `flash/app_consent.py` | `AppConsentMixin` + hàm thuần: hộp thoại của app xin người dùng đồng ý → hiện thẻ, bấm nút người dùng chọn (L-350) |
| `flash/step_note.py` | Hàm thuần: tham số `note` bắt buộc của thao tác, giữ trong lịch sử, bỏ trước khi chạy; lượt nào thật sự thiếu note (L-316) |
| `flash/guard_replay.py` | Hàm thuần: chạy lại quyết định của các chốt chỉ cần một màn (`decide`), danh sách chốt chưa chạy lại được kèm lý do; dùng bởi `scripts/replay_guards.py` và `test_flash_guard_cases.py` (L-327). Thêm chốt mới thì ghi tên vào `SUPPORTED` hoặc `UNSUPPORTED` |
| `flash/required_answers.py` | Hàm thuần: mỗi mục bắt buộc của thẻ được đáp ứng bằng lựa chọn hoặc ô nào, giao diện và máy chủ cùng đọc (L-315) |
| `flash/required_field_guard.py` | `RequiredFieldGuardMixin` + hàm thuần: chặn 1 lần nút đáy khi form còn ô/nhóm bắt buộc trống hoặc bị báo lỗi (L-220); `still_lacking`: form còn thiếu gì, dùng chung với "Đi tiếp" (L-335) |
| `flash/fresh_start.py` | `FreshStartMixin` + hàm thuần: lần `manage_app(launch)` đầu của run thành `restart` (force-stop + launch) (L-222) |
| `flash/navigation_memory.py` | Hàm thuần + `NavigationMemory`: chữ ký màn từ SVG (`exact`/`sure`/`near`), đường đi theo màn xuất phát + thao tác đầu tiên quay về màn không đổi (L-222); nguồn của cú bấm, đường vào của mỗi trang để không đổ lỗi cho thao tác quay về (L-260) |
| `flash/dead_end_guard.py` | `DeadEndGuardMixin`: ghi log / nhắc / chặn 1 lần đường ngõ cụt theo `flash.dead_end_guard` (L-222); ghi cú bấm của hệ thống ở mọi chế độ, hệ thống không tự bấm lại đường đã quay về (L-260) |
| `flash/svg_choice.py` | Hàm thuần: nhóm lựa chọn của form và danh sách món so sánh được, đọc từ phần tử SVG |
| `flash/commitment_gate.py` | Mixin nối chốt cam kết độc lập (Prompt 2) vào Flash: chế độ `allow` / `ask` / `forbid`, thẻ `confirm_tap` (L-132) |
| `flash/report.py` | Ghi báo cáo cuối của Flash vào `notes/output.md` |
| `flash/user_rules.py` | Luật người dùng (L-082), chặn cam kết |
| `flash/loop_guard.py` | Chốt chặn vòng lặp |
| `flash/workflow_hook.py` | Nối app workflow vào Flash |
| `flash/history_context.py`, `context_compressor.py`, `summarizer.py` | Lịch sử, nén context, tóm tắt bước |

Các file lớn khác cũng theo quy tắc này: `mcp/action_executor.py`, `utils/visualization.py`.

---

## 6. Quy tắc Comment trong code

- **Mặc định KHÔNG viết comment mô tả code làm gì (WHAT/HOW):** ưu tiên đặt tên hàm/biến rõ nghĩa, type hint, exception/error message rõ ràng và unit test hồi quy.
- **Chỉ giữ/viết comment 1 dòng khi nêu lý do (WHY):** workaround cho bug Android/ROM/API, bất biến không thể thấy từ code, hoặc mã tham chiếu ngắn (vd `# L-225` trỏ tới `docs/LOI_DA_GAP.md`).
- **Chạm file nào thì dọn file đó:** xóa comment thừa, comment đã lệch code và code bị comment-out (không quét xóa hàng loạt toàn repo).

---

## 7. Chống code thừa

1. **Tìm trước khi viết:** trước khi viết hàm hoặc chốt mới, grep xem đã có cái tương tự chưa. Có thì dùng lại hoặc mở rộng.
2. **Sửa tại nơi gây lỗi:** không chồng thêm một chốt để che lỗi của chốt khác. Chỉ tạo module mới cho tính năng thật sự mới (mục 5).
3. **Không viết cho tương lai:** không thêm tham số, nhánh dự phòng hay lớp trung gian mà chưa có chỗ dùng.
4. **Thay thì xoá:** thay cách cũ thì xoá luôn code, test và cấu hình chỉ phục vụ cách cũ trong cùng thay đổi. Grep xác nhận không còn nơi dùng trước khi xoá.
5. **Trước khi báo xong:** xem lại `git diff`, bỏ phần do mình thêm mà không phục vụ yêu cầu (không hoàn tác thay đổi có sẵn của người khác), rồi chạy trên các file đã sửa:
   ```bash
   uv run ruff check --select F401,F841,F811 <file đã sửa>
   ```
   Chỉ dọn cảnh báo do thay đổi của mình gây ra. Import trông như thừa nhưng được nơi khác dùng lại (re-export) thì giữ.
