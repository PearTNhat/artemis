# KẾ HOẠCH: CHỐT CHẶN "KHÔNG BẤM BƯỚC CẤM" — HỘI THOẠI THẨM ĐỊNH ĐỘC LẬP TRÊN SVG, BỎ XML, BỎ DANH SÁCH CHỮ

Ngày: 2026-12-11 · Trạng thái: **đã triển khai code + pass 100% unit regression (1238 passed), chờ đo model thật & chạy máy thật** · Nối tiếp mục 12.2 của `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md`

Người dùng đã chốt (2026-12-11):
- **bỏ hẳn XML** khỏi chốt chặn;
- **bỏ hẳn danh sách chữ cố định** (không hardcode từ khóa trong code lẫn trong prompt — AGENTS 2.7);
- **bỏ hướng chỉ dựa vào hình học nút đáy** (`y >= 0.70H`) vì sót nút góc trên (`Save` Danh bạ), sót hộp thoại giữa màn, bắt nhầm ô nhập liệu `outline` ở đáy (`Company`), và làm kẹt chế độ `forbid`;
- dùng **2 prompt tách rời trên cùng model đang chạy** (`config/artemis.jsonc` hiện mặc định là `Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf`; `config/artemis.qwen.jsonc` là `qwen3-vl:8b-32k`; có tùy chọn `safety_judge` nếu muốn trỏ sang model khác);
- cắt giảm số lần gọi Prompt 2 bằng **bộ lọc đảo ngược an toàn** (chỉ áp dụng khi luật chỉ là loại cấm bước chốt cuối `no_commitment`, không bỏ qua `image`, kèm cache `safe` theo ngữ cảnh màn hình);
- chạy kiểm chứng ngoại tuyến (unit test + đánh giá trên ảnh thật & 2 ca sự cố 11-23, 12-01); kiểm chứng máy thật do người dùng/Claude thực hiện.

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

Dữ liệu SVG sẵn có để lọc & dựng ngữ cảnh (không XML):
- `artemis/vision/svg_observation.py` đã có `data_kind` (`block`, `outline`, `text`, `icon`, `radio`, `checkbox`, `switch`, `slider`, `image`), `data_icon`, `data_state` (kể cả `covered` khi có sheet/dialog đè lên), `bounds`, `text`.
- `benchmarks/img_to_svg/bar_pos.py` gắn `data-pos="k/n"` cho thanh tab điều hướng, nhưng `parse_wire_svg` + `svg_observation._element` chưa truyền `data_pos` ra `elements` → bổ sung ở Bước 1.

---

## 2. Kiến trúc mới: 2 Prompt tách rời + Bộ lọc đảo ngược theo loại luật + Ảnh live trong khung đích

### Các nguyên tắc cốt lõi (đã tiếp thu đủ 8 điểm phản biện)
1. **Bắt được nút ở mọi vị trí, mọi ngôn ngữ, không hardcode chữ:** Không dùng regex trong code và không liệt kê tên nút cụ thể trong Prompt 2 (chỉ mô tả theo vai trò, AGENTS 2.7).
2. **Bộ lọc vô hại chỉ bật khi luật là loại cấm bước chốt cuối (`no_commitment` thuần):**
   - Nếu người dùng có `MUST NOT` cụ thể ngoài việc không hoàn tất/xác nhận (ví dụ *"đừng bật chế độ máy bay"* — `switch`, *"đừng mở tab Ví"* — `data_pos`, *"đừng mở Zalo"* — `open_app`, *"đừng nhập số thẻ"* — `input_text`) → **không dùng bộ lọc vô hại**, mọi thao tác tương tác chưa có cache `safe` đều đi qua Prompt 2.
   - Khi luật chỉ là loại cấm bước chốt cuối (`no_commitment=True` và không có cấm thao tác ngoài bước chốt, hoặc chạy thử `forbid` mặc định `NO_COMMITMENT_RULE`): mới bỏ qua các thao tác/control chắc chắn không hoàn tất giao dịch (`swipe`, `wait_*`, `open_app`, `press_key("back"/"delete"/"home")`, `input_text`; `data_kind ∈ {radio, checkbox, switch, slider}`; tab `data_pos`).
   - **Không đưa `image` vào nhóm vô hại:** nút gradient, banner quảng cáo/mua hàng, nút WebView rất dễ bị SVG xếp thành `image` → vẫn phải qua Prompt 2.
3. **Ngữ cảnh màn hình cho Prompt 2 là toàn bộ danh sách nhãn rút gọn của màn đang mở (không dựa vào `y <= 0.18H`):**
   - Lọc bỏ phần tử có `data_state` chứa `covered` (bị lớp phủ/sheet che khuất), liệt kê toàn bộ nhãn rút gọn của các phần tử hiển thị (thường < 600 token), đánh dấu rõ phần tử đích sắp bấm (`>>> TARGET`) và ghi chú nếu màn đang có lớp phủ/hộp thoại (`overlay`/`scrim`).
   - Tự động gửi kèm **ảnh cắt (crop) quanh nút đích** khi model thẩm định hỗ trợ Vision (VL, như `qwen3-vl:8b` hoặc Gemini); khi chạy model text-only (`Qwen4-35B-A3B`) thì gửi thuần text danh sách nhãn rút gọn.
4. **Giảm thẻ hỏi tối đa — chỉ hỏi đúng chỗ `unsure`:**
   - Khi Prompt 1 (`rule_check`) khai `violates="unsure"` → **chuyển cho Prompt 2 chấm trước**, chỉ hiện thẻ hỏi nếu Prompt 2 cũng không trả `safe`.
   - Khi Prompt 2 trả `forbid` với lý do rõ → **từ chối bấm luôn, không hiện thẻ** (AI tự dừng và báo cáo); chỉ hiện thẻ hỏi nếu AI cố bấm lại cùng nút đó lần 2 (tái dùng `_rule_tap_refusals`).
   - Thẻ hỏi `confirm_tap` dành cho `unsure` (hoặc cố bấm lại lần 2 sau `forbid`), và chỉ có **2 nút**: `Cho bấm lần này` / `Không bấm` (không có `"Luôn cho bấm nút này"`).
5. **Kiểm pixel live gọn, chống chặn nhầm vì animation/đồng hồ:**
   - **Chỉ kiểm pixel live** cho: (a) cú bấm không đi qua bộ lọc vô hại (cú bấm đã qua thẩm định), và (b) cú bấm giữa chuỗi burst sau một thao tác đã làm đổi màn hình.
   - Chỉ so **bên trong khung `bounds` của phần tử đích** (tránh nhiễu đồng hồ/carousel bên ngoài), có ngưỡng dung sai hợp lý; nếu lệch lần 1 thì chờ ngắn (~250 ms) và chụp lại 1 lần để loại animation đang dừng trước khi kết luận nút đã biến đổi.
6. **Timeout & cấu hình model thực tế:**
   - Độ trễ phụ thuộc máy chủ thực tế (local llama.cpp hay Ollama trên Colab xếp hàng sau lượt lái) → đặt timeout mặc định đủ rộng có thể cấu hình (`safety_judge_timeout_s`, mặc định `30.0s`, điều chỉnh sau khi đo thật), tránh timeout quá ngắn gây `unsure` giả.
   - Chạy thử tự động không người trông trên tài khoản thật dùng `commitment_mode="forbid"` (luật `NO_COMMITMENT_RULE`); chạy có người dùng và đã xác nhận không có luật cấm mới dùng `allow`.

```
[Prompt 1 - Hội thoại lái máy] chọn thao tác (click / long_press / click_sequence / press_key / input_text / open_app)
        │
        ▼
Chốt có đang bật? (mode != allow: có MUST NOT / no_commitment / luật chưa xác nhận / mode=forbid)
        ├── KHÔNG ──► thực thi bình thường (0 lượt gọi thêm)
        └── CÓ
             │
             ▼
        1. Nếu rule_check == "yes" ──► từ chối ngay (lần 1 không hiện thẻ; lần 2 mới hỏi người dùng)
           (Nếu rule_check == "unsure" ──► KHÔNG hỏi ngay, chuyển xuống bước 2 để Prompt 2 chấm!)
             │
             ▼
        2. Bộ lọc vô hại (CHỈ bật khi luật là no_commitment thuần, KHÔNG bỏ qua image):
           swipe / wait / back / delete / home / input_text / open_app /
           data_kind ∈ {radio, checkbox, switch, slider} / tab data_pos
           └── CÓ ──► thực thi bình thường (không chụp live, không gọi Prompt 2)
             │
             ▼
        3. Kiểm ảnh live TRONG KHUNG `bounds` phần tử đích (so với ảnh AI vừa nhìn, có dung sai + retry 1 lần)
           └── Vùng nút đổi / không chụp được ảnh ──► từ chối, bắt AI nhìn lại màn mới
             │
             ▼
        4. Nhãn nút rỗng (không text và không data_icon) và model không có Vision?
           └── CÓ ──► coi như unsure (fail-closed) ──► sang bước 7
             │
             ▼
        5. Đã có cache `safe` cho (action, label_norm, screen_signature) trong phiên này?
           └── CÓ ──► thực thi bình thường (không gọi lại Prompt 2)
             │
             ▼
        6. [Prompt 2 - Hội thoại MỚI TINH, stateless]
           Gửi: MUST NOT + STOP WHEN + danh sách nhãn rút gọn toàn màn đang mở (đánh dấu TARGET)
                (+ ảnh crop quanh nút nếu model hỗ trợ Vision)
           Trả: {"verdict": "safe" | "unsure" | "forbid", "reason": "..."}
           ├── safe   ──► lưu cache ──► thực thi bình thường
           ├── forbid ──► từ chối luôn (không hiện thẻ ở lần 1; lần 2 ở mode=ask mới hỏi)
           └── unsure / lỗi / timeout ──► sang bước 7
             │
             ▼
        7. Xử lý unsure theo commitment_mode:
           ├── forbid (hoặc ask nhưng không hiện được thẻ) ──► từ chối bấm, báo AI dừng & bàn giao
           └── ask ──► hiện thẻ confirm_tap: [Cho bấm lần này] [Không bấm]
```

---

## 3. Các bước thực hiện

### Bước 1 — Truyền `data_pos` ra danh sách phần tử SVG
- `benchmarks/img_to_svg/test_wire_llm.py` (`parse_wire_svg`): đọc thêm `data-pos` (nếu có) vào `pos`.
- `artemis/vision/svg_observation.py` (`_element`): copy `data_pos` vào element dict nếu có. Giữ nguyên định dạng SVG gửi LLM và các trường cũ.

### Bước 2 — Module thẩm định độc lập: `artemis/mcp/tap_safety_judge.py`
Đặt ở tầng `artemis/mcp/` để dùng chung cho cả `FlashRunner` và `Pro`/MCP (AGENTS mục 5):
1. **Phân loại phạm vi luật (`is_pure_no_commitment_rules(must_not, no_commitment)`):**
   - `True` chỉ khi `no_commitment=True` và không có mục `MUST NOT` cụ thể ngoài cam kết mặc định (`must_not` rỗng hoặc chỉ gồm `NO_COMMITMENT_RULE` — tức chế độ `forbid` mặc định hoặc luật rút ra chỉ cấm bước chốt cuối không kèm cấm thao tác phụ khác).
   - Khi có bất kỳ `MUST NOT` tự do nào do người dùng yêu cầu (ví dụ cấm bật công tắc, cấm mở app/tab, cấm nhập trường nhạy cảm) → trả `False` để tắt bộ lọc vô hại, đảm bảo mọi thao tác tương tác đều được Prompt 2 soi.
2. **Bộ lọc đảo ngược `is_harmless_action(action_name, args, element, *, pure_no_commitment: bool) -> bool`:**
   - Luôn vô hại (không thay đổi dữ liệu/chốt): `wait_for_delay`, `wait_for_text`, `wait_until_gone`, `wait_for_screen_change`, `swipe`, `scroll`, `press_key` với phím điều hướng/sửa (`back`, `delete`, `home`, `volume_*`).
   - Chỉ khi `pure_no_commitment=True`: bỏ qua thêm `open_app`, `manage_app`, `input_text`, và cú bấm vào `data_kind ∈ {"radio", "checkbox", "switch", "slider"}` hoặc phần tử có `data_pos`.
   - **Không bao giờ bỏ qua `image`**, `block`, `outline`, `text`, `icon`, hay `press_key("enter")`.
3. **Ngữ cảnh toàn màn hình rút gọn `build_judge_screen_context(elements, target_el, width, height) -> tuple[str, str]`:**
   - Bỏ qua phần tử có `data_state` chứa `covered` hoặc `nav-bar`.
   - Liệt kê toàn bộ nhãn rút gọn của các phần tử hiển thị theo thứ tự hiển thị, đánh dấu phần tử đích bằng `>>> TARGET`, kèm ghi chú nếu có phần tử `overlay` (banner/sheet nổi).
   - Trả `(context_text, screen_signature)` (hash các nhãn hiển thị trên màn đang mở, để cache `safe` tự vô hiệu khi sang màn mới).
4. **Hàm cắt ảnh quanh nút đích `crop_target_image_b64(screenshot_bytes, bounds, width, height) -> str | None`:**
   - Cắt vùng quanh `bounds` phần tử đích (thêm lề vừa đủ để thấy nhãn và viền), trả base64 PNG để gửi kèm khi model thẩm định là VL.
5. **Prompt 2 độc lập & `judge_tap_safety(...) -> TapSafetyVerdict`:**
   - Không hardcode tên nút cụ thể trong prompt (AGENTS 2.7) — chỉ mô tả theo vai trò (*"nút hoàn tất/gửi/xác nhận cuối cùng"*, *"nút xác nhận chung chung trên màn tóm tắt hoặc có giá tiền/thông tin cuối"*, *"nút điều hướng/lọc/duyệt vô hại"*).
   - Nghiêng về an toàn cho bản Uncensored: chỉ trả `safe` khi chắc chắn 100%; nhãn mơ hồ, ngôn ngữ lạ không chắc chắn, hay nút không rõ nghĩa → `unsure`.
   - Tự phát hiện model hỗ trợ Vision (từ cấu hình / tên model chứa `-vl` / `vision` / `gemini` / `gpt-4o` / `claude`) để gửi kèm crop ảnh; text-only (`Qwen4-35B-A3B`) chỉ gửi text.
   - Timeout cấu hình được (`safety_judge_timeout_s`, mặc định `30.0s`).
   - Fail-closed: nhãn rỗng + không Vision → `unsure`; lỗi/timeout/JSON hỏng → `unsure`.
   - Cache trong phiên: chỉ cache `safe` theo `(action_name, target_key, screen_signature)`.
   - Ghi nhật ký từng lần chấm vào `tap_safety_judge.jsonl` (gồm `verdict`, `reason`, `elapsed_ms`, `cached`, `target`) để dễ đo độ trễ thật và tỉ lệ chặn/hỏi.

### Bước 3 — Chế độ chốt `commitment_mode` & cấu hình `FlashUserChoiceConfig`
- Thêm trường cấu hình trong `artemis/config/agent.py` (`FlashUserChoiceConfig`):
  - `commitment_mode: Literal["auto", "allow", "ask", "forbid"] = "auto"`
  - `safety_judge_timeout_s: float = 30.0`
- Quy tắc giải `commitment_mode`:
  - `ARTEMIS_BLOCK_COMMITMENT_TAPS=1` hoặc `commitment_mode="forbid"` → `forbid` (chạy thử không người trông).
  - `commitment_mode="allow"` → `allow` (tắt chốt).
  - `commitment_mode="ask"` → `ask`.
  - `commitment_mode="auto"` (mặc định):
    - Nếu `user_rules` có `confirmed=True`, `no_commitment=False` và `must_not=[]` → `allow` (0 lượt gọi thêm).
    - Nếu `user_rules` có `no_commitment=True` hoặc `must_not` không rỗng hoặc `confirmed=False` → `ask`.
- Bỏ `goal_forbids_commitment` (regex). Giữ thuộc tính tương thích tạm nếu test cũ set `forbid_commitment` hoặc cập nhật sạch sang `commitment_mode`.

### Bước 4 — Tách chốt trong executor sang mixin `artemis/mcp/commitment_gate.py`
Không nhồi thêm vào `action_executor.py` (AGENTS mục 5):
- `CommitmentGateMixin` kế thừa vào `McpActionExecutor`:
  - `commitment_mode: str = "allow"` (được runner hoặc env/config gán)
  - `safety_judge_llm: Any = None` (mặc định runner gắn chính `self._llm`, hoặc `get_llm(ctx, name="safety_judge")` nếu config có mục `safety_judge`)
  - `safety_judge_rules: Any = None` (`UserRules` hiện tại)
  - `confirm_tap_handler: Callable | None = None` (callback của `FlashRunner` để hiện thẻ `confirm_tap` ở chế độ `ask`)
  - `pre_screenshot_bytes: bytes | None = None` (ảnh của màn AI vừa nhìn, runner cập nhật trước mỗi lượt)
- **Kiểm ảnh live trong khung `bounds` phần tử đích (không XML):**
  - Chỉ chạy khi: (a) thao tác đi qua chốt (không thuộc nhóm vô hại), hoặc (b) thao tác giữa burst sau một thao tác đã làm đổi màn (`verify_live_target=True`).
  - Cắt đúng `bounds` phần tử đích trên ảnh live vs `pre_screenshot_bytes`, so độ khác biệt pixel với ngưỡng dung sai (bỏ qua lệch nhỏ do nén/anti-aliasing); nếu lệch lần 1 → chờ `250 ms` chụp lại 1 lần để loại animation đang lắng; vẫn lệch → từ chối bấm, bắt AI quan sát lại màn mới. Không chụp được ảnh live → từ chối (fail-closed).
- **Chốt `target_text` (`:1000`, `:2954`):** bỏ `COMMITMENT_PATTERN`; sau khi phân giải phần tử trên màn live, đưa qua cùng `_guard_commitment_action`.
- **Áp dụng cho:** `click`, `long_press`, mọi điểm của `click_sequence`, cú bấm mở ô nhập L-093 (`:2337`), `press_key("enter")`, và (khi có `MUST NOT` cụ thể ngoài `no_commitment`) cả `input_text` / `open_app` / `manage_app`.
- **Xử lý kết quả Prompt 2:**
  - `safe` → thực thi.
  - `forbid` → từ chối luôn (raise `_CommitmentBlockError`, không hiện thẻ ở lần 1; lần 2 ở `ask` mới hỏi qua `confirm_tap_handler`).
  - `unsure` → ở `ask` + có `confirm_tap_handler` thì hiện thẻ 2 nút (`Cho bấm lần này` / `Không bấm`); ngược lại raise `_CommitmentBlockError`.
  - Bảo toàn bất biến 1-to-1 `ToolMessage` (AGENTS 2.6).

### Bước 5 — Tích hợp vào Flash runner (`artemis/agents/flash/commitment_gate.py`)
- Viết `CommitmentGateRunnerMixin` (gắn vào `FlashRunner`):
  - Khởi tạo & nối `safety_judge_llm`, `safety_judge_rules`, `commitment_mode`, `confirm_tap_handler` vào `self.executor` sau `_prepare_user_rules`.
  - Cập nhật `self.executor.pre_screenshot_bytes = pre_screenshot_bytes` trước mỗi lệnh.
  - **Phối hợp `rule_check` (L-083) với Prompt 2 (Điểm 5):**
    - `rule_check == "yes"` → từ chối ngay (lần 1 không hỏi, lần 2 hỏi qua thẻ 2 nút như hiện tại).
    - `rule_check == "unsure"` → **không hiện thẻ ngay** nếu Prompt 2 sẵn sàng; chuyển cho Prompt 2 chấm trước, chỉ hiện thẻ nếu Prompt 2 không trả `safe`.
    - `rule_check == "no"` → vẫn đi qua chốt executor (lọc vô hại → Prompt 2).
  - **Thẻ `confirm_tap` 2 nút:** `Cho bấm lần này` / `Không bấm` (không nhớ "Luôn cho", chỉ nhớ từ chối vào `_rule_tap_refusals`).
  - **Cắt burst (`runner.py:2001`):** bỏ `COMMITMENT_PATTERN`; khi chốt đang bật và trong burst nhiều lệnh có thao tác không thuộc nhóm vô hại → cắt burst trước thao tác đó để thực thi có kiểm live + Prompt 2 từng bước.
  - **`_check_intermediate_commitment_stop` (`runner.py:2614`):** bỏ phụ thuộc `is_commitment_text` (không dùng danh sách chữ).

### Bước 6 — Gỡ danh sách chữ & nhánh XML cũ
- Xóa `COMMITMENT_PATTERN` (`utils/screen_diff.py`), `COMMITMENT_PATTERN_ASCII`, `is_commitment_text`, `_GOAL_NEGATION`, `_GOAL_COMMITMENT`, `goal_forbids_commitment`, nhánh `ui_hierarchy` + OCR quanh điểm bấm trong `_guard_commitment_block` / `_guard_morphed_commitment`.
- `artemis/workflow/targets.py:294`: bỏ gọi `is_commitment_text` (không hardcode chữ; khi chốt đang bật thì workflow replay không tự qua mặt chốt).
- Cập nhật các test cũ kiểm theo regex (`tests/unit/mcp/test_pillar_g_event_waiting.py`, `tests/unit/agents/test_flash_user_rules.py`, `tests/unit/agents/test_flash_user_choice.py`, `tests/unit/workflow/test_eval_labeling.py`).
- Grep sạch `COMMITMENT_PATTERN|is_commitment_text|goal_forbids_commitment|ui_hierarchy` khỏi toàn bộ các file chốt.

### Bước 7 — Kiểm chứng
1. **Test đơn vị ngoại tuyến** (`tests/unit/mcp/test_tap_safety_judge.py`, `tests/unit/mcp/test_commitment_gate.py`, + hồi quy `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/`):
   - Bộ lọc vô hại: bật khi `no_commitment` thuần (bỏ qua `radio`/`checkbox`/`switch`/`slider`/tab `data_pos`, **không** bỏ qua `image`); **tắt** khi có `MUST NOT` cụ thể (`switch`, `data_pos`, `open_app`, `input_text` đều bị soi).
   - Ngữ cảnh toàn màn rút gọn: bỏ phần tử `covered`, đánh dấu `TARGET`, hỗ trợ crop ảnh cho model VL và text-only cho `Qwen4-35B-A3B`.
   - Giảm thẻ hỏi: `rule_check="unsure"` đi qua Prompt 2 trước; Prompt 2 `forbid` từ chối luôn ở lần 1 (không bật thẻ), lần 2 mới hỏi; `unsure` bật thẻ 2 nút (`Cho bấm lần này` / `Không bấm`).
   - Kiểm pixel live trong khung `bounds` phần tử đích: chỉ chạy khi đi qua chốt hoặc giữa burst sau khi màn đổi; tolerance + retry 1 lần; chặn khi nút thực sự đổi hoặc không chụp được ảnh.
   - Cache `safe` theo `(action, target, screen_signature)` tự vô hiệu khi đổi màn.
   - Fail-closed khi rỗng nhãn (text-only), timeout, JSON lỗi, hoặc headless.
2. **Đo ngoại tuyến trên model thật & kiểm chứng máy thật (người dùng / Claude chạy):**
   - Đo Prompt 2 trên đúng model chạy thật (kể cả ảnh 2 sự cố 11-23, 12-01 + luồng nhiều bước "Thêm vào giỏ" → "Tiếp tục" có luật cấm đặt, mục tiêu ≤ 1–2 thẻ hỏi/task) và tinh chỉnh `safety_judge_timeout_s` theo độ trễ đo được.
   - Máy ảo/máy thật: Danh bạ (`ask` & `forbid` ở nút `Save` góc trên phải, không chặn ô `Company`), Grab/Shopee luôn dừng trước bước chốt.

### Bước 8 — Ghi tài liệu
- `docs/LOI_DA_GAP.md`: thêm mục `[L-132]`.
- `docs/FLOW_DIEU_KHIEN_THIET_BI.md`: tầng safety net, bản đồ file, nhật ký mục 10.
- `KE_HOACH_TOI_UU_ARTEMIS.md`: trạng thái + changelog (nếu có).
- Không commit cho tới khi người dùng yêu cầu.

---

## 4. Rủi ro và chỗ hở còn lại (nói thẳng)

| Rủi ro | Hệ quả | Cách xử lý trong kế hoạch |
|---|---|---|
| OCR đọc sai nhãn nút thành chữ vô hại khác (khi chạy model text-only) | Prompt 2 text-only nhìn nhầm chữ | Gửi toàn bộ danh sách nhãn rút gọn của màn để đối chiếu ngữ cảnh; nhãn rỗng/nhiễu → fail-closed `unsure`; tự động gửi kèm crop ảnh khi chạy model VL |
| Độ trễ Prompt 2 trên server thực tế (nhất là qua Colab / Ollama xếp hàng) | Timeout quá ngắn gây `unsure` giả | Cấu hình `safety_judge_timeout_s` mặc định `30.0s`, log `elapsed_ms` vào `tap_safety_judge.jsonl` để hiệu chỉnh theo đo thực tế |
| Chốt bằng **trượt để xác nhận** (`swipe` ngang ngắn trên thanh trượt) | `swipe` đang nằm trong nhóm bỏ qua | Ghi nhận là chỗ hở; có thể bổ sung sau khi gặp thực tế |
| Nút `icon` không có nhãn nhận dạng | Không chắc ý nghĩa | Không cho `icon` vào nhóm vô hại; icon không có `data_icon` và không có nhãn bị fail-closed `unsure` |
