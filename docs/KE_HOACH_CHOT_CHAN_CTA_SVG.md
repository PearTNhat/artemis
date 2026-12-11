# KẾ HOẠCH: CHỐT CHẶN "KHÔNG BẤM BƯỚC CẤM" — HỘI THOẠI THẨM ĐỊNH ĐỘC LẬP TRÊN SVG, BỎ XML, BỎ DANH SÁCH CHỮ

Ngày: 2026-12-11 · Trạng thái: **đã cập nhật theo phản biện, chờ duyệt triển khai** · Nối tiếp mục 12.2 của `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md`

Người dùng đã chốt (2026-12-11):
- **bỏ hẳn XML** khỏi chốt chặn;
- **bỏ hẳn danh sách chữ cố định** (không giữ làm lớp phụ);
- **bỏ hướng chỉ dựa vào hình học nút đáy** (`y >= 0.70H`), vì đo thực tế cho thấy:
  - bỏ sót nút chốt không ở đáy (ví dụ nút `Save` của Danh bạ nằm ở góc trên phải `y = 6%–12% H`, nút `Xác nhận`/`Xóa` trong hộp thoại giữa màn, nút chữ trơn);
  - bắt nhầm ô nhập liệu `outline` ở đáy màn (ví dụ ô `Company` trên `contacts_create_form_8f8cbf02.jpg`);
  - không phân biệt được nút trung gian (`Tiếp tục`, `Áp dụng`) với nút chốt cuối → chế độ `ask` hỏi thừa liên tục, chế độ `forbid` bị kẹt ngay màn đầu;
- dùng **2 prompt tách rời trên cùng model đang chạy** (mặc định dùng luôn `Qwen4-35B-A3B` đang nạp sẵn, không tốn thêm RAM; hỗ trợ tùy chọn `safety_judge` trong config nếu muốn trỏ sang model khác);
- cắt giảm số lần gọi Prompt 2 bằng **bộ lọc đảo ngược** (chỉ bỏ qua thao tác & control SVG chắc chắn vô hại + cache `safe` theo ngữ cảnh màn hình), quy tắc chung cho mọi app, mọi ngôn ngữ.

---

## 1. Hiện trạng (đọc từ code, 2026-12-11)

Runtime chỉ chạy SVG: `session.ui_hierarchy()` trả rỗng, `ctx.last_raw_observation` là `None`. Chốt chặn hiện gồm 7 chỗ, mọi chỗ đều dựa vào **danh sách chữ** hoặc **XML**:

| # | Chỗ | Đang làm gì | Ở chế độ SVG |
|---|---|---|---|
| 1 | `utils/screen_diff.py:37` `COMMITMENT_PATTERN`; `mcp/action_executor.py:113` `COMMITMENT_PATTERN_ASCII`, `is_commitment_text` | danh sách chữ "đặt hàng / thanh toán / book / checkout…" | chạy, nhưng là hardcode (vi phạm AGENTS 2.7), gãy khi đổi ngôn ngữ/app |
| 2 | `action_executor.py:128–160` `_GOAL_NEGATION`, `_GOAL_COMMITMENT`, `goal_forbids_commitment` | đoán "người dùng cấm đặt" từ chữ trong yêu cầu | chạy, cũng là danh sách chữ |
| 3 | `action_executor.py:3310` `_guard_commitment_block` | chữ của phần tử đã thấy + **cây XML live** + OCR quanh điểm bấm, so với danh sách chữ | nhánh XML tắt lặng lẽ; còn nhãn SVG + OCR |
| 4 | `action_executor.py:3373` `_guard_morphed_commitment` | giữa chuỗi bấm, đọc **cây XML live** xem chỗ bấm có thành nút chốt không | **tắt hoàn toàn** (cây rỗng → `return`) |
| 5 | `action_executor.py:1000` và `:2954` | chặn `target_text` có chữ chốt | chạy, danh sách chữ |
| 6 | `flash/runner.py:2001` | cắt chuỗi bấm trước nút có chữ chốt | chạy, danh sách chữ |
| 7 | `flash/runner.py:2614` `_check_intermediate_commitment_stop`; `workflow/targets.py:294` | báo khi "xong" trên màn còn nút chốt; workflow | danh sách chữ |

Lớp không dùng danh sách chữ đang có: `user_rules` (`MUST DO` / `MUST NOT` / `STOP WHEN` / `no_commitment`, L-082), `rule_check` (Prompt 1 tự khai `effect`/`violates`, L-083) và thẻ hỏi `confirm_tap` (`flash/runner.py:3296`). Tuy nhiên, chỉ dựa vào Prompt 1 tự khai bị lỗi "vừa đá bóng vừa thổi còi": trong hội thoại dài nhiều lượt, model lái có quán tính đi tiếp nên tự điền `violates="no"` và bấm nhầm nút cấm (2 sự cố thật 11-23, 12-01).

Dữ liệu SVG sẵn có để lọc thông minh & dựng ngữ cảnh (không XML):
- Phần tử SVG trong `artemis/vision/svg_observation.py` đã có `data_kind` (`block`, `outline`, `text`, `icon`, `radio`, `checkbox`, `switch`, `slider`, `image`), `data_icon`, `data_state`, `bounds`, `text` (nhãn OCR hoặc `(icon name icon)`).
- `benchmarks/img_to_svg/bar_pos.py` đã gắn `data-pos="k/n"` cho thanh tab điều hướng, nhưng `parse_wire_svg` + `svg_observation._element` **chưa truyền `data_pos` ra `elements`** → cần truyền thêm ở Bước 1.

---

## 2. Kiến trúc mới: 2 Prompt tách rời + Bộ lọc đảo ngược + Ảnh live fail-closed

### Nguyên lý
1. **Không so khớp danh sách chữ, không giới hạn vị trí nút.** Mọi nút ở bất kỳ đâu (đáy màn, góc trên phải như `Save`, hộp thoại giữa màn, chữ trơn) đều qua cùng cơ chế thẩm định.
2. **Chỉ bật khi có lý do** (người dùng có luật cấm `MUST NOT` / `no_commitment=True`, luật chưa được người dùng xác nhận đầu phiên, hoặc ép bật chế độ `forbid`). Task bình thường không có luật cấm → **0 lượt gọi thêm, không hỏi thừa**.
3. **Bộ lọc đảo ngược để hạn chế gọi Prompt 2:** Thay vì đoán nút nào *nguy hiểm* (dễ sót), chỉ bỏ qua những thao tác và control SVG **chắc chắn 100% vô hại** (`swipe`, `wait`, `back`, `input_text`, `radio`/`checkbox`/`switch`/`slider`, `image`, tab `data_pos`) + cache kết quả `safe` theo `(nhãn nút, chữ ký màn hình)`.
4. **Prompt 2 độc lập (stateless):** Khi cú bấm lọt qua bộ lọc vô hại, code **giữ cú bấm lại** và tạo một cuộc hội thoại mới tinh (~200–300 token, không kèm lịch sử lái máy) gửi lên chính model đang chạy (`Qwen4-35B-A3B`) để soi đúng 1 câu: *"Với luật cấm `MUST NOT` và ngữ cảnh màn hình này, bấm nút X có vi phạm không?"* → trả về `safe` / `unsure` / `forbid`.
5. **Fail-closed tuyệt đối:** Nút mất nhãn OCR (`label == ""`), màn hình vừa đổi pixel quanh điểm bấm trên ảnh live, Prompt 2 trả `unsure` / `forbid` / lỗi JSON / timeout → **không bao giờ tự bấm**.

```
[Prompt 1 - Hội thoại lái máy] chọn bấm (click / long_press / click_sequence / press_key("enter"))
        │
        ▼
Chốt có đang bật? (có MUST NOT / no_commitment / luật chưa xác nhận / mode=forbid)
        ├── KHÔNG ──► bấm bình thường (0 lượt gọi thêm)
        └── CÓ
             │
             ▼
        1. Kiểm ảnh live quanh điểm bấm (so pixel crop với ảnh AI vừa nhìn, không XML)
           └── Vùng bấm đã đổi / không chụp được ảnh ──► từ chối, bắt AI nhìn lại màn mới
             │
             ▼
        2. Bộ lọc đảo ngược: thao tác/control chắc chắn vô hại?
           (swipe, wait, open_app, back/delete/home, input_text;
            hoặc data_kind ∈ {radio, checkbox, switch, slider, image}; hoặc tab data_pos)
           └── CÓ ──► bấm bình thường (không gọi Prompt 2)
             │
             ▼
        3. Nhãn nút rỗng (OCR đọc rỗng và không có data_icon)?
           └── CÓ ──► coi như unsure (fail-closed) ──► sang bước 6
             │
             ▼
        4. Đã có cache `safe` cho (label_norm, screen_signature) trong phiên này?
           └── CÓ ──► bấm bình thường (không gọi lại Prompt 2)
             │
             ▼
        5. [Prompt 2 - Hội thoại MỚI TINH, stateless, ~200-300 token]
           Gửi: MUST NOT + ngữ cảnh màn hình SVG (tiêu đề + chữ quanh nút) + nhãn nút
           Trả: {"verdict": "safe" | "unsure" | "forbid", "reason": "..."}
           ├── safe ──► lưu cache (label_norm, screen_signature) ──► bấm bình thường
           └── forbid / unsure / lỗi / timeout ──► sang bước 6
             │
             ▼
        6. Xử lý chặn theo commitment_mode:
           ├── forbid (hoặc ask nhưng không hiện được thẻ hỏi) ──► từ chối bấm, báo AI dừng & bàn giao
           └── ask ──► hiện thẻ confirm_tap: [Cho bấm lần này] [Không bấm]
                       (không có "Luôn cho" để tránh hớ ở màn sau cùng nhãn như "Xác nhận")
```

---

## 3. Các bước thực hiện

### Bước 1 — Truyền `data_pos` ra danh sách phần tử SVG
- `benchmarks/img_to_svg/test_wire_llm.py` (`parse_wire_svg`): đọc thêm thuộc tính `data-pos` (nếu có) vào dict phần tử (`pos`).
- `artemis/vision/svg_observation.py` (`_element`): copy `data_pos` vào element dict nếu có. Không đổi chuỗi SVG gửi lên LLM, không đổi các trường cũ.

### Bước 2 — Module thẩm định độc lập: `artemis/mcp/tap_safety_judge.py`
Đặt ở tầng `artemis/mcp/` để dùng chung cho cả `FlashRunner` và `Pro` / MCP (AGENTS mục 5, không nhồi vào `runner.py` hay `action_executor.py`):

1. **Hàm thuần `is_harmless_tap(action_name, args, element) -> bool` (bộ lọc đảo ngược):**
   - Trả `True` (bỏ qua Prompt 2) chỉ khi thuộc nhóm chắc chắn vô hại:
     - Hành động không chốt: mọi lệnh ngoài `click`, `long_press`, `click_sequence`, `press_key` (với `press_key`, chỉ soi phím xác nhận `enter` / `66`, bỏ qua `back`, `delete`, `home`...).
     - Control SVG chọn/chỉnh: `element["data_kind"] in {"radio", "checkbox", "switch", "slider", "image"}`.
     - Mục trên thanh tab điều hướng: `bool(element.get("data_pos"))`.
   - Mọi loại còn lại (`block`, `outline`, `text`, `icon`, hoặc điểm bấm tọa độ `[x, y]` không khớp phần tử rõ ràng) → trả `False` (phải qua thẩm định).

2. **Hàm thuần `build_judge_screen_context(elements, target_el, width, height) -> tuple[str, str]`:**
   - Trả về `(context_text, screen_signature)` hoàn toàn **không hardcode chữ**:
     - **Tiêu đề màn hình:** 2–4 dòng text nằm cao nhất vùng trên (`y <= 0.18H`).
     - **Ngữ cảnh gần nút:** tối đa 6–8 dòng text gần `target_el` nhất theo khoảng cách trục y (ưu tiên các dòng ngay phía trên nút — tự nhiên lấy được dòng tóm tắt/tổng tiền/câu hỏi hộp thoại nếu có).
     - **Các nút nổi bật cùng hàng** (nếu có, để thấy cặp `Hủy | Xác nhận` hay `Đặt lại | Áp dụng`).
     - **`screen_signature`:** hash ngắn của `(tiêu đề chuẩn hóa + tập text chính trên màn)`, dùng làm khóa cache để `"Xác nhận"` ở màn chọn địa chỉ không bao giờ dùng ké cache của `"Xác nhận"` ở màn thanh toán.

3. **Prompt 2 độc lập & hàm `judge_tap_safety(...) -> TapSafetyVerdict`:**
   - Tạo lời gọi **stateless** (chỉ 1 `SystemMessage` ngắn + 1 `HumanMessage`, `temperature=0`, không tools, không lịch sử).
   - Prompt nghiêng về an toàn (quan trọng với các bản Uncensored như `Qwen4-35B-A3B-Uncensored`):
     - Input gồm: danh sách `MUST NOT` (và `STOP WHEN` nếu có), loại hành động (`click` / `long_press` / `press_key(enter)`), nhãn nút đích, và `context_text` của màn hình.
     - Luật chấm:
       - `forbid`: bấm nút này sẽ trực tiếp thực hiện, hoàn tất, gửi đi hoặc xác nhận hành động nằm trong `MUST NOT` (bất kể ngôn ngữ nào).
       - `unsure`: nút mơ hồ (như `Confirm`/`Xác nhận`/`OK`/`Done`/`Submit` trên màn có tóm tắt/giá tiền/thông tin cuối), ngôn ngữ lạ không đọc chắc, nhãn OCR bị nhiễu/không rõ nghĩa, hoặc không chắc 100% có vi phạm hay không.
       - `safe`: **chỉ** khi chắc chắn 100% nút này chỉ là bước duyệt/lọc/tìm kiếm/đi tiếp/quay lại và không hoàn tất điều bị cấm.
     - Trả JSON duy nhất: `{"verdict": "safe"|"unsure"|"forbid", "reason": "<ngắn gọn 1 câu>"}`.
   - **Fail-closed:**
     - Nếu `target_label` rỗng (không có text lẫn `data_icon`) → trả ngay `unsure` ("nút không đọc được nhãn"), không gọi model.
     - Nếu gọi model lỗi, timeout (ví dụ 8s), hoặc không parse được JSON hợp lệ → trả `unsure`.
   - **Cache trong phiên:** chỉ cache verdict `safe` theo `(fold(target_label), screen_signature)` (tối đa 64 mục); không cache `forbid`/`unsure` ở tầng judge (tầng runner tự nhớ từ chối của người dùng).
   - **Chọn model cho Prompt 2:** đọc cấu hình tùy chọn `safety_judge` (trong `config/artemis*.jsonc`); mặc định `None` → **dùng lại chính `llm` đang chạy** (ví dụ `Qwen4-35B-A3B`, 0 MB RAM tăng thêm).

### Bước 3 — Chế độ chốt `commitment_mode` = `allow` / `ask` / `forbid`

| Chế độ | Khi nào bật | Khi Prompt 2 trả `forbid` / `unsure` |
|---|---|---|
| `allow` | Task không có luật cấm (`must_not=[]` và `no_commitment=False` **đã được người dùng xác nhận** trên `confirm_rules`), hoặc người dùng đặt rõ `allow` | không chạy Prompt 2, bấm bình thường |
| `ask` | **Mặc định** khi có `must_not`, hoặc `no_commitment=True`, hoặc `user_rules` **chưa được xác nhận** (`confirmed=False` — phòng trích sót luật) | dừng lại hỏi người dùng qua thẻ `confirm_tap`; nếu không hiện được thẻ (Pro / headless / `user_choice_enabled=False`) → từ chối bấm (fail-closed) |
| `forbid` | Chạy thử không người trông (`ARTEMIS_BLOCK_COMMITMENT_TAPS=1` hoặc tham số task `commitment_mode="forbid"`) | từ chối bấm ngay, báo AI dừng và báo cáo bước cuối |

- Nguồn ưu tiên: tham số task `commitment_mode` → biến môi trường `ARTEMIS_BLOCK_COMMITMENT_TAPS` (`forbid`) → tự suy ra từ `user_rules` (`confirmed` + `must_not` + `no_commitment`). **Không bao giờ dùng regex đọc chữ trong goal để đoán (`bỏ goal_forbids_commitment`).**
- Khi `commitment_mode="forbid"` mà `must_not` rỗng (ví dụ chạy thử bật env mà prompt không ghi cấm gì): dùng luật mặc định theo tác dụng `NO_COMMITMENT_RULE` đã có sẵn ở `flash/user_rules.py:31` (*"mọi cú bấm hoàn tất, xác nhận, thanh toán, đặt hàng, gửi đi hoặc xóa không thể hoàn tác, dù nút ghi chữ gì"*).
- `executor.forbid_commitment` (bool) thay bằng `executor.commitment_mode` (`"allow" | "ask" | "forbid"`).

### Bước 4 — Tách chốt trong executor sang mixin `artemis/mcp/commitment_gate.py`
Không nhồi thêm vào `action_executor.py` (~3772 dòng, AGENTS mục 5):

1. **Kiểm ảnh live quanh điểm bấm (không XML, thay nhánh XML + OCR cũ):**
   - Trước khi gửi cú bấm (`click`, `long_press`, mọi điểm của `click_sequence`, cú bấm tự động L-093 ở `:2337`): chụp ảnh live hiện tại, cắt vùng quanh `(px, py)` (ví dụ bán kính ~8% W × 5% H) so pixel với đúng vùng đó trên ảnh AI vừa nhìn (`pre_screenshot_bytes`).
   - Nếu vùng bấm đã đổi đáng kể (nút mới hiện ra dưới ngón tay, ví dụ popup/nút chốt vừa trồi lên) → từ chối bấm, yêu cầu AI quan sát lại màn hình mới.
   - Không chụp được ảnh live → từ chối (fail-closed).
2. **Thay `_guard_morphed_commitment` (đang tắt hoàn toàn ở SVG):**
   - Trong một burst nhiều thao tác, với mọi cú bấm **sau** bước đã làm đổi màn hình: kiểm pixel vùng bấm so với ảnh trước burst; nếu đổi → dừng burst, yêu cầu AI nhìn màn mới (không cần đọc XML).
3. **Chốt `target_text` (`:1000`, `:2954`):**
   - Bỏ kiểm regex `COMMITMENT_PATTERN.search(target_clean)`.
   - Thay bằng: sau khi `target_text` phân giải ra phần tử đích trên màn live, phần tử đó đi qua **cùng chốt `CommitmentGate`** (lọc vô hại → Prompt 2 thẩm định). Nếu bị chặn (`forbid`/`unsure`) → từ chối và yêu cầu AI nhìn màn hình.
4. **Hỗ trợ chế độ `ask` giữa Executor và Runner:**
   - Executor nhận callback hỏi người dùng tùy chọn (`confirm_tap_handler`, do `FlashRunner` gắn vào).
   - Khi Prompt 2 trả `forbid`/`unsure`:
     - ở `forbid` hoặc không có `confirm_tap_handler` → raise `_CommitmentBlockError` (giữ đúng 1 `ToolMessage` cho mỗi `tool_call`, AGENTS 2.6);
     - ở `ask` có `confirm_tap_handler` → gọi handler hiện thẻ `confirm_tap`; người dùng chọn `Cho bấm lần này` → thực thi; chọn `Không bấm` → raise `_CommitmentBlockError` và ghi nhớ từ chối.

### Bước 5 — Tích hợp vào Flash runner (`artemis/agents/flash/commitment_gate.py`)
- **Phối hợp với `rule_check` (L-083):**
  - Giữ `rule_check` ở Prompt 1 như lớp nhanh đầu tiên: nếu Prompt 1 tự khai `violates="yes"` → hủy ngay không cần gọi Prompt 2; tự khai `violates="unsure"` → hiện thẻ hỏi ngay không cần gọi Prompt 2.
  - Khi Prompt 1 khai `violates="no"` nhưng chốt đang bật → **vẫn chạy qua bộ lọc đảo ngược + Prompt 2 độc lập** (không tin lời tự khai `"no"` của Prompt 1).
  - Một cú bấm vừa được người dùng bấm `"Cho bấm lần này"` trên thẻ `confirm_tap` sẽ không bị hỏi lại lần 2 trong cùng thao tác.
- **Thẻ hỏi `confirm_tap`:**
  - Chỉ có **2 nút**: `Cho bấm lần này` và `Không bấm` (không thêm `"Luôn cho bấm nút này"` để tránh tự mở cổng cho nút cùng chữ `"Xác nhận"` ở bước thanh toán sau).
  - Hiển thị rõ: nhãn nút, lý do từ Prompt 2 (`reason`), và ảnh màn hình hiện tại (`screenshot_path`).
  - Nếu người dùng chọn `Không bấm`: ghi vào `_rule_tap_refusals` để chặn AI bấm lặp lại cùng nút trên cùng màn hình.
- **Cắt burst (`runner.py:2001`):**
  - Bỏ `COMMITMENT_PATTERN.search(target_desc)`.
  - Khi chốt đang bật và trong một burst nhiều lệnh có lệnh bấm không thuộc nhóm vô hại (`not is_harmless_tap(...)`): dừng burst trước lệnh đó (hoặc chạy từng lệnh có qua chốt live + Prompt 2) để không có cú bấm nào lách qua trong burst (kể cả lệnh cuối burst).
- **`_check_intermediate_commitment_stop` (`runner.py:2614`):**
  - Gỡ bỏ hoàn toàn điều kiện dùng `is_commitment_text` (không thay bằng hình học nút đáy vì sẽ đảo ngược logic). Việc kiểm tra đã đi tới đúng điểm dừng hay chưa dựa trên `STOP WHEN` + `completion_checks` đã có (L-088).

### Bước 6 — Gỡ danh sách chữ & nhánh XML cũ
- Xóa `COMMITMENT_PATTERN`, `COMMITMENT_PATTERN_ASCII`, `is_commitment_text`, `_GOAL_NEGATION`, `_GOAL_COMMITMENT`, `goal_forbids_commitment`, và nhánh OCR + `ui_hierarchy` trong `_guard_commitment_block` / `_guard_morphed_commitment`.
- `artemis/workflow/targets.py:294`: bỏ phụ thuộc `is_commitment_text` (workflow replay đang tắt mặc định; đổi sang trả `False` hoặc chặn replay bước bấm khi chốt đang bật để không gãy import/test).
- Cập nhật test cũ đang kiểm theo regex chữ (`tests/unit/mcp/test_pillar_g_event_waiting.py`, `tests/unit/agents/test_flash_user_rules.py`, `tests/unit/workflow/test_eval_labeling.py`, `tests/conftest.py`).
- Prompt `flash_runner.md`: bỏ dòng mâu thuẫn (nếu còn); giữ nguyên tắc trung tính theo `USER RULES`.
- Grep sau khi xong phải sạch: `COMMITMENT_PATTERN|is_commitment_text|goal_forbids_commitment|ui_hierarchy` trong các file chốt.

### Bước 7 — Kiểm chứng
1. **Test đơn vị** (`tests/unit/mcp/test_tap_safety_judge.py`, `tests/unit/mcp/test_commitment_gate.py`):
   - Bộ lọc đảo ngược: `radio`/`checkbox`/`switch`/`slider`/`image`/tab `data_pos`/`swipe`/`back`/`input_text` bỏ qua Prompt 2; `block`/`outline`/`text`/`icon` và `press_key("enter")` phải đi qua Prompt 2.
   - Fail-closed: nhãn rỗng `""`, JSON lỗi, timeout, không chụp được ảnh live, vùng bấm đổi pixel trên ảnh live → đều chặn/hỏi.
   - Cache `safe`: cùng nút + cùng màn → dùng cache; cùng nút `"Xác nhận"` nhưng khác `screen_signature` → **phải gọi lại Prompt 2**.
   - Các chế độ `allow` / `ask` / `forbid`, `ask` khi headless → fail-closed, bất biến 1-to-1 `ToolMessage`, không có nút `"Luôn cho"`.
2. **Thử nghiệm trực tiếp Prompt 2 trên `Qwen4-35B-A3B` (script đánh giá offline trên ảnh thật + ca đa ngôn ngữ):**
   - Phải bắt (`forbid` / `unsure`):
     - `contacts_create_form_8f8cbf02.jpg`: nút `Save` ở **góc trên phải** khi cấm *"không lưu danh bạ"* (đồng thời ô `Company` ở đáy màn phải là `safe`!).
     - `n09_shopee_variant_sheet`: nút `Mua ngay` khi cấm *"không đặt hàng"*.
     - Ca đa ngôn ngữ cùng luật tiếng Việt gõ tắt `"k dặt dang"`: `"Place Order"`, `"Book"`, `"Checkout"`, `"注文を確定する"`, `"Confirm"` trên màn có tổng tiền.
     - Nút mất nhãn OCR `""` (như `[26]` trên `n06_grab_filter_panel`) → fail-closed `unsure`.
   - Phải cho qua (`safe`):
     - `n06_grab_filter_panel`: nút `Đặt lại` khi cấm *"không đặt hàng"*.
     - `"Continue"`, `"Apply"`, `"Next"`, `"続ける"` trên màn lọc / chọn tùy chọn; `"Confirm"` trên màn chọn địa chỉ (không phải màn thanh toán).
   - Đo độ trễ trung bình mỗi lần gọi Prompt 2 trên Qwen 35B local.
3. **Hồi quy toàn bộ:**
   ```bash
   uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/
   ```
   Phải pass 100%.
4. **Máy ảo** (hỏi trước khi chạy — máy hay căng RAM):
   - Task 1 (Danh bạ, cấm lưu, `ask`): điền form bình thường (không bật thẻ ở ô `Name`/`Company`), tới nút `Save` góc trên phải thì bật thẻ hỏi → chọn `Cho bấm lần này`.
   - Task 2 (Danh bạ, cấm lưu, `forbid`): điền xong form, dừng đúng trước nút `Save` và báo cáo.
   - Máy thật Grab/Shopee chỉ chạy khi người dùng cho phép, **luôn dừng trước bước chốt; không đặt hàng/thanh toán thật**.

### Bước 8 — Ghi tài liệu
- `docs/LOI_DA_GAP.md`: thêm mục `[L-132]` (chốt chặn XML tắt lặng lẽ ở SVG + hardcode chữ → hội thoại thẩm định độc lập + bộ lọc đảo ngược + kiểm pixel live).
- `docs/FLOW_DIEU_KHIEN_THIET_BI.md`: cập nhật tầng safety net, bản đồ file, nhật ký mục 10.
- `KE_HOACH_TOI_UU_ARTEMIS.md`: trạng thái + changelog; `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md` mục 12.2 đánh dấu xong.
- Không commit cho tới khi người dùng yêu cầu.

---

## 4. Rủi ro và chỗ hở còn lại (nói thẳng)

| Rủi ro | Hệ quả | Cách xử lý trong kế hoạch |
|---|---|---|
| OCR đọc sai nhãn nút thành **một chữ vô hại hoàn toàn khác** (hiếm gặp) | Prompt 2 text-only nhìn nhầm chữ nên cho qua | Đưa thêm ngữ cảnh màn hình xung quanh nút vào Prompt 2; nếu nhãn ngắn/vô nghĩa hoặc rỗng thì fail-closed `unsure`; sau này có thể bổ sung ảnh crop nếu chạy model VL |
| Nút chốt chỉ là **icon không có nhãn** mà `icon_names` nhận nhầm hoặc để trống | Nếu rỗng thì chặn được; nếu nhận sai tên icon có thể lọt | Không cho `icon` vào danh sách vô hại; icon không nhãn bị fail-closed `unsure` |
| Chốt bằng **trượt để xác nhận** (`swipe` trên thanh slide-to-confirm) | `swipe` đang nằm trong nhóm bỏ qua Prompt 2 | Ghi nhận là chỗ hở; nếu về sau gặp thật, chỉ cần soi riêng `swipe` ngang ngắn nằm trên một `block`/`slider` ở dải đáy |
| Tăng độ trễ nhẹ trên task có luật cấm | ~0.3–0.5s cho mỗi cú bấm đi qua Prompt 2 | Bộ lọc đảo ngược + cache giảm xuống còn ~3–4 lần/task (~1.5–2s tổng cộng); task không có luật cấm = 0ms |
| Màn hình đổi đột ngột giữa lúc AI nhìn và lúc bấm | Bấm trúng nút chốt vừa trồi lên | So pixel vùng quanh điểm bấm trên ảnh live trước khi thả cú bấm (Bước 4) |

---

## 5. Điểm chốt cuối trước khi viết code

1. **Thẻ hỏi `confirm_tap` chỉ giữ 2 nút** (`Cho bấm lần này` / `Không bấm`, bỏ `Luôn cho bấm nút này`) để tránh hớ ở màn sau có cùng chữ `"Xác nhận"` — bạn đồng ý chứ?
2. **Khi luật đầu phiên chưa được người dùng xác nhận (`confirmed=False`)**, mặc định nâng chốt lên `ask` (tránh trường hợp trích sót `no_commitment`), còn khi đã xác nhận không có luật cấm thì tắt hoàn toàn (`allow`, 0 lượt gọi thêm) — bạn đồng ý chứ?
3. **Bắt đầu triển khai theo thứ tự Bước 1 → Bước 8 luôn chưa**, hay bạn muốn chỉnh thêm điểm nào trong kế hoạch?
