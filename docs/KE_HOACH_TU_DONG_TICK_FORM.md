# KẾ HOẠCH: TỰ ĐỘNG ÁP DỤNG LỰA CHỌN FORM SAU THẺ `ask_user_choice` (`form_applier`)

Ngày: 2026-12-16 · Trạng thái: **Đã triển khai code + 1356/1356 unit regression pass; chờ khởi động máy ảo `Grab_API34` để chạy nghiệm thu `promo_form`** · Nối tiếp L-167, L-168, L-171

---

## 1. Bối cảnh & Bài toán

Sau L-167 và L-171, bước thăm dò form (`form_probe.py`) trên `promo_form` (máy ảo, `gemini-3.1-flash-lite`) đã dựng được thẻ `form_options` đủ **6 nhóm / 57 món**, đúng thứ tự và nhận về câu trả lời có cấu trúc đúng **10 lựa chọn**.

Tuy nhiên, khâu **áp dụng câu trả lời lên form dài** hiện vẫn giao hoàn toàn cho model lái từng bước và đang hỏng:
- Sau thẻ, `gemini-3.1-flash-lite` chỉ cuộn 1 lần rồi báo "không thấy món" và hỏi lại → chưa tick được món nào.
- Ở lượt 8, model còn bấm nhiều lần vào nút `✕` trên thanh tiêu đề ghim (nhầm với nút đóng quảng cáo) rồi bấm `Back` thoát khỏi trang form.

**Mục tiêu:** Khi người dùng trả lời thẻ `form_options` bằng lựa chọn có cấu trúc (`option` / `options` / `group_selections`), **hệ thống tự cuộn có neo và tick từng lựa chọn theo đúng nhóm**, kiểm chứng bằng pixel rồi trả quyền cho model kiểm tra / đi bước tiếp theo (Soft Handover).

**Phạm vi & nguyên tắc bất biến (AGENTS.md):**
- **Phạm vi v1:** chỉ áp dụng cho các ô chọn **`radio`, `checkbox`, `switch`, `chip`** (bỏ `stepper` vì thẻ hiện chưa có câu trả lời dạng số lượng).
- **100% App-Agnostic:** không hardcode tên app, tên nhóm, tên món hay chuỗi ngôn ngữ. Chạy đúng trên nhiều loại form khác nhau (thực đơn nhiều nhóm lặp tên, form cài đặt có `switch`, form địa chỉ hỗn hợp có `radio` nằm bên phải trong card như `Address details`, form động có `input_text`).
- **Tổ chức module:** logic mới đặt trong module riêng `artemis/agents/flash/form_applier.py` (`FormApplierMixin`), hàm thuần đặt ngoài class; không dồn logic mới vào `runner.py`.
- **An toàn tuyệt đối:** applier **tuyệt đối không tự bấm nút hành động chính (CTA)** ở đáy và **không tự gõ `input_text`**.

---

## 2. Các quyết định thiết kế đã chốt (đã đối chiếu code & tiếp thu 2 vòng review)

| Chủ đề | Quyết định chốt | Lý do kỹ thuật |
|---|---|---|
| **Chiều duyệt form (3× → 2×)** | **Giữ màn hình ở đáy form** sau `form_probe` (`keep_at_bottom=True`), rồi áp câu trả lời **từ dưới lên (`bottom-up`)** bằng kéo không quán tính (`hold_ms=150`). Ảnh đính kèm thẻ vẫn là ảnh đầu form đã chụp trước probe (`choice_handler.py:513`). | Vuốt nhanh có quán tính gây trôi lố (~1.7×) và kéo thừa ở đỉnh gây Chrome pull-to-refresh (`5567b4ab`). Đi `bottom-up` bỏ hẳn 1 lượt duyệt form mà vẫn an toàn. |
| **Ngoại lệ của `bottom-up`** | (1) User trả lời `custom` / hủy thẻ / không có lựa chọn cấu trúc → gọi `_scroll_form_probe_back` đưa về đầu form.<br>(2) Nếu màn hiện tại **không khớp màn đã lưu nào** hoặc **bố cục dịch dọc sau cú bấm** (form động) → dừng applier ngay, chạy `observe()` đầy đủ và bàn giao AI. | Không bỏ mặc màn ở đáy khi user đổi ý; không bấm mù trên form động. |
| **Định vị nhóm: "Bản đồ màn đã lưu" (thay `group_spans` cộng dồn)** | Pass 2 của `form_probe` lưu trực tiếp danh sách màn đã gán nhóm: mỗi màn `i` chứa `els` + danh sách hàng `[(label, label_fold, y, group_idx)]`. Khi áp câu trả lời, dùng `scroll_shift` so màn hiện tại với các màn đã lưu để **định vị lại trực tiếp (không sai số cộng dồn)**.<br>**Chống nhầm 2 màn giống tên món (`Topping ly 1` vs `Topping ly 2`):** ưu tiên tìm màn khớp trong **cửa sổ lân cận quanh `curr_screen_idx`** (ví dụ `[curr_idx - 2 .. curr_idx + 1]` khi đi ngược từ `N-1 → 0`), chỉ mở rộng ra toàn bộ danh sách màn nếu cửa sổ lân cận không khớp. | Cộng dồn `page_offset` qua 14 cú vuốt bị trôi sai số hàng trăm px khi có cú mất neo hoặc vuốt lùi. Định vị lại trực tiếp theo màn đã lưu cho `shift` chính xác từng màn, gán đúng `group_idx` cho cả phần đầu màn không tiêu đề lẫn 2 nhóm cùng nhãn (`Mức đá` / `Mức đường`), **bỏ hẳn `build_group_spans` và bỏ phần sửa `_carry_form_scroll_group`**. |
| **Bấm từng ô + không chạy OCR/SVG giữa các cú bấm** | Trong 1 màn, bấm **từng ô chọn một** bằng `executor.execute("click", {"target": idx}, ..., skip_observe=True)` (hàm `execute` tại `action_executor.py:805` đã có sẵn `skip_observe=True`), sau đó chụp 1 ảnh live (`session.screenshot_b64()`) để kiểm pixel trước khi bấm ô tiếp theo. Hiệu năng sẽ đo thực tế sau khi cài đặt rồi mới quyết có cần gộp batch `checkbox` hay không. | Không gộp mù bằng `click_sequence` (tránh lệch tọa độ khi radio/switch mở rộng bố cục). Chi phí 1 ảnh live chỉ ~0.3–0.5 s qua USB và ~1–1.5 s qua Wi-Fi ADB (L-170), chấp nhận được. |
| **Commitment Gate khi auto-tick (đã đối chiếu code)** | Đã kiểm [`tap_safety_judge.py:158-195`](file:///home/nhat/Workspace/control-android/artemis/artemis/mcp/tap_safety_judge.py#L158-L195):<br>- Khi `pure_no_commitment=True` và bấm bằng `target=<index>` của `radio`/`checkbox`/`switch`, `is_harmless_action` **đã tự động trả `True`** (0 lượt Prompt-2).<br>- **Các trường hợp vẫn bị gọi Prompt-2:** (a) ô chọn dạng `chip` (`block`/`outline`) hoặc `(square/circle icon)` được `_dimmed_boxes` khôi phục (mang `data_kind="icon"`), (b) khi `pure_no_commitment=False` (có `MUST NOT` khác).<br>- **Cách xử lý:** chỉ cho phép miễn Prompt-2 (qua cờ nội bộ của applier, không mở cho AI) cho **đúng ô chọn đã được thăm dò nhận ra và nằm trong câu trả lời user vừa xác nhận trên thẻ** (với `pure_no_commitment=True` cho `radio`/`checkbox`/`switch`/`chip`/icon đã khôi phục); nếu `pure_no_commitment=False` (có luật cấm tùy chỉnh), **vẫn đi qua Commitment Gate** để không bao giờ vượt qua `MUST NOT` riêng của user. Mọi nút khác (CTA, `✕`, v.v.) luôn kiểm như cũ. | Tránh tốn 1 lượt Prompt-2 cho mỗi cú bấm `chip` / ô khôi phục trong chế độ cấm đặt hàng chuẩn, đồng thời vẫn tôn trọng tuyệt đối `MUST NOT` tùy chỉnh. |
| **Kiểm chứng tick (ô trái lẫn ô phải) & tránh bấm ngược** | - Bấm vào **tâm `control_box`** (hoặc `target=<control_index>`), không bấm vào chữ.<br>- Truyền **trực tiếp `[control_box]`** từ `svg_choice` vào `tick_pixels.tick_change(pre, post, [control_box], screen_w)` (không dùng `tick_pixels.control_boxes()` vì hàm đó chỉ tìm bên trái nhãn, hỏng với `Address details`).<br>- Với `checkbox`/`switch`: nếu `tick_change` trả `"cleared"` (trước đó đã tick sẵn) → **bấm lại 1 lần** để khôi phục. Với `radio`: bấm lại không sao.<br>- Món `unavailable`: **không bấm**, ghi vào danh sách `remaining`. | Chính xác cả khi ô chọn nằm bên phải nhãn; an toàn khi trạng thái chọn đọc từ ảnh bị nhầm; không bấm mù món hết hàng. |
| **Phát hiện bố cục nhảy (form động) bằng 1D Row-Profile** | Không dùng so pixel thô (dễ báo nhầm bởi đồng hồ đếm ngược trên `promo_form`, banner chạy, toast, hiệu ứng ripple). Thay bằng **tương quan profile theo hàng 1D** (chiếu vùng thân ảnh bên dưới `control_box` xuống trung bình/gradient theo từng dòng `y`) giữa ảnh trước và ảnh sau cú bấm:<br>- dịch dọc ≈ 0 (`|dy| <= 6 px`) → bố cục đứng yên, tiếp tục bấm ô kế tiếp trên màn.<br>- dịch dọc rõ (`|dy| > 6 px`) → có nội dung chèn/xổ thêm (form động) → chạy `observe()` đầy đủ và bàn giao AI.<br>*(Ghi chú: thay đổi tại chỗ không dịch dọc như mở khóa ô input có sẵn không làm lệch tọa độ các ô khác và sẽ được AI nhìn thấy ở bước `observe()` cuối.)* | Miễn nhiễm hoàn toàn với vùng nhỏ động (đồng hồ, badge, ripple); chạy < 3 ms bằng numpy. |
| **Giới hạn an toàn & dừng khẩn cấp** | - Dừng ngay nếu task bị hủy (`asyncio.CancelledError`) hoặc thiết bị mất kết nối (`DeviceOfflineError`).<br>- Đặt **trần tổng thời gian applier = 90 s** (cấu hình được); hết giờ thì dừng sạch, chạy 1 lần `observe()` cuối và bàn giao phần `remaining` cho model (Soft Handover). | Không bao giờ treo phiên chạy nếu mạng/thiết bị chậm hoặc form cực dài. |
| **Chặn bấm nhầm `✕` / `Back`** | Mở rộng `_check_pending_form_selections_guard` (`form_memory.py:329`) thêm kiểm tra hình học thuần (`data_kind="icon"` ở góc trên `y <= 0.15H`, không dùng chuỗi chữ) và `press_key("back")` khi còn lựa chọn chưa áp xong. **Chỉ nhắc 1 lần** rồi cho qua. | Đúng luật app-agnostic; tránh lặp bấm `✕`/Back như lượt 8 `promo_form`, vẫn cho phép đóng hợp lệ nếu AI lặp lại. |

---

## 3. Kiến trúc & Hợp đồng dữ liệu giữa các module

### 3.1. Các file liên quan

| File | Vai trò | Thay đổi |
|---|---|---|
| `artemis/agents/flash/form_applier.py` *(mới)* | `FormApplierMixin` + các hàm thuần: định vị màn theo bản đồ đã lưu (`locate_on_probe_map`), gán hàng trên màn hiện tại vào `group_idx` (`match_screen_rows`), đo dịch dọc 1D row-profile (`vertical_layout_shift`), dựng báo cáo `applied`/`remaining`. | Module mới (~250–320 dòng, tách toàn bộ hàm thuần ra ngoài class để test trực tiếp). |
| `artemis/agents/flash/form_probe.py` | Bước thăm dò form trước khi hiện thẻ. | (1) Trong pass 2 (đã có sẵn `probe_els`, `batch`, và `target` từng nhóm sau `_merge_batch`), ghi lại danh sách màn đã gán nhóm `probe_screens` vào `self._form_probe_map`.<br>(2) Thêm tham số `keep_at_bottom: bool = False`: khi `True`, bỏ qua `_scroll_form_probe_back` ở cuối probe và lưu `start_els`, `scrolled`, `span` trong `self._form_probe_map`. |
| `artemis/agents/flash/choice_handler.py` | Điều phối `ask_user_choice`. | (1) Truyền `keep_at_bottom=True` cho `_collect_form_groups_across_scrolls` khi `kind == "form_options"`.<br>(2) Sau `_remember_form_answer`: nếu có lựa chọn cấu trúc (`tracked` không rỗng) → gọi `await self._apply_form_selections(state, tc_id)` trước khi dựng `ToolMessage`; nếu user trả lời `custom` / hủy / rỗng và màn đang ở đáy → gọi `_scroll_form_probe_back(...)` đưa về đầu trang. |
| `artemis/agents/flash/form_memory.py` | Lưu trạng thái lựa chọn đã/chưa tick và guard CTA. | (1) Đồng bộ `verified`/`seen`/`tapped` từ applier vào `self._pending_form_selections`.<br>(2) Mở rộng `_check_pending_form_selections_guard` chặn nhắc 1 lần cho nút góc trên (`y <= 0.15H`) và `press_key("back")`. *(Không cần sửa `_carry_form_scroll_group` vì applier dùng bản đồ màn đã lưu.)* |
| `artemis/mcp/action_executor.py` | Thực thi tool & Commitment Gate. | Cho phép cờ nội bộ miễn Prompt-2 **chỉ** cho cú tap của `form_applier` vào đúng ô chọn (`radio`/`checkbox`/`switch`/`chip`/icon đã khôi phục) nằm trong lựa chọn user vừa xác nhận khi `pure_no_commitment=True` (mọi nút khác và mọi case `pure_no_commitment=False` giữ nguyên Commitment Gate). |
| `artemis/agents/flash/runner.py` | Gắn `FormApplierMixin` vào `class FlashRunner(...)`. | Chỉ thêm mixin vào danh sách kế thừa (~2 dòng). |

### 3.2. Cấu trúc `self._form_probe_map` (do pass 2 của `form_probe.py` xuất ra)

```python
{
    "start_els": list[dict],          # init_els tại đỉnh probe (để kiểm same_scroll_position)
    "pinned_keys": set[str],          # final_pinned đã lọc thanh ghim
    "scrolled": int,                  # số cú vuốt xuống ròng
    "span": int,                      # span chuẩn đã hội tụ của probe
    "at_bottom": bool,                # True nếu màn đang giữ ở đáy sau probe
    "group_titles": list[str],        # tiêu đề các nhóm theo thứ tự 0..G-1
    "screens": [                      # theo đúng thứ tự thăm dò từ trên xuống (0..M-1)
        {
            "screen_idx": int,
            "els": list[dict],        # probe_els (đã drop_pinned) dùng cho scroll_shift
            "rows": [                 # các hàng đã được pass 2 gán nhóm chính xác
                {
                    "label": str,
                    "label_fold": str,
                    "y": float,       # tâm dọc của hàng trên màn thăm dò đó (px)
                    "group_idx": int, # chỉ số nhóm 0..G-1 (phân biệt Topping 1 vs 2, Mức đá vs Mức đường)
                },
                ...
            ],
        },
        ...
    ],
}
```

---

## 4. Luồng thực thi chi tiết của `FormApplierMixin`

```
Người dùng trả lời thẻ ask_user_choice(kind="form_options")
        │
        ▼
Có lựa chọn cấu trúc (tracked = [(group_idx, group_title, label), ...])?
   ├── KHÔNG (custom text / hủy / rỗng)
   │      └── Nếu at_bottom=True ──► _scroll_form_probe_back() về vị trí đầu ──► trả ToolMessage cho AI
   └── CÓ
          │
          ▼
   Khởi tạo:
   - deadline = monotonic() + timeout_s (mặc định 90.0 s)
   - curr_screen_idx = len(probe_map["screens"]) - 1  (nếu at_bottom) else 0
   - Gắn mỗi mục tiêu (group_idx, label_fold) với các screen_idx đã lưu chứa nó
          │
          ▼
   Vòng lặp (dừng sớm nếu xong hết mục tiêu, hết deadline 90 s, CancelledError / DeviceOfflineError):
   1. Định vị lại trên bản đồ màn đã lưu (locate_on_probe_map):
      - Lọc chrome ghim: curr_els = drop_pinned(state.indexed_elements, pinned_keys, height)
      - Tìm màn gần nhất bằng scroll_shift(saved["els"], curr_els, height):
        • Bước A: tìm trong cửa sổ lân cận [curr_screen_idx - 2 .. curr_screen_idx + 1]
          (chọn màn có nhiều neo khớp nhất; trường hợp cùng vị trí shift≈0 thì kiểm số neo đứng yên)
        • Bước B: nếu cửa sổ lân cận không khớp, mở rộng tìm trên toàn bộ probe_map["screens"]
      - Nếu KHÔNG khớp màn nào ──► tín hiệu form động / rời form ──► dừng, bàn giao AI!
      - Cập nhật curr_screen_idx = matched_idx, lấy độ lệch dọc shift_px
   2. Gán hàng hiện tại vào đúng group_idx (match_screen_rows):
      - Trích control trên curr_els bằng svg_choice._controls (lấy control_box, index, kind, unavailable)
      - Với mỗi control trên curr_els (loại bỏ hàng bị cut-off / nằm dưới thanh ghim đáy):
        so khớp (label_fold, y_curr + shift_px) với các hàng của màn đã lưu matched_idx
        (và màn kề nếu hàng nằm gần mép cắt) → lấy ra đúng group_idx!
   3. Áp dụng các mục tiêu CHƯA tick nằm trên màn hiện tại
      (thứ tự y giảm dần nếu bottom-up, tăng dần nếu top-down):
      - Kiểm tra deadline trước mỗi cú bấm
      - Nếu control mang unavailable=True ──► đánh dấu failed("unavailable"), KHÔNG bấm
      - Chụp/lấy pre_shot → gọi executor.execute("click", {"target": ctrl_idx}, ..., skip_observe=True)
        (fallback tọa độ tâm control_box nếu không có index)
      - Chụp 1 ảnh live: post_shot = session.screenshot_b64() (không chạy OCR/SVG)
      - Kiểm 2 tín hiệu trên (pre_shot, post_shot):
        a. vertical_layout_shift(pre_shot, post_shot, below_y=control_box[3], screen_w, screen_h):
           • Nếu |dy| > 6 px (bố cục bị đẩy dịch dọc → form động):
             dừng vòng bấm trên màn này → chạy observe() đầy đủ → bàn giao AI!
        b. tick_pixels.tick_change(pre_shot, post_shot, [control_box], screen_w):
           • "filled" ──► verified=True
           • "cleared" (với checkbox/switch) ──► bấm lại đúng 1 lần để khôi phục, chụp lại → verified=True
           • None ──► đánh dấu tapped=True (radio đã chọn sẵn hoặc theme đổi màu nhẹ)
      - Cập nhật pre_shot = post_shot cho ô kế tiếp trên cùng màn
   4. Nếu tất cả mục tiêu đã xong ──► DỪNG SỚM!
   5. Chọn bước vuốt tiếp theo theo danh sách màn đã lưu:
      - Tìm target_screen_idx của mục tiêu còn thiếu gần curr_screen_idx nhất
        (ưu tiên hướng đi hiện tại: giảm dần khi bottom-up)
      - Nếu target_screen_idx < curr_screen_idx ──► direction = "up"
        Ngược lại nếu > curr_screen_idx ──► direction = "down"
      - Nếu direction == "up" và same_scroll_position(start_els, state.indexed_elements, height):
        đã chạm đỉnh trang → DỪNG (tuyệt đối không kéo thêm gây pull-to-refresh)
      - Vuốt không quán tính (hold_ms=150, span từ probe), chạy observe() lấy màn mới
      - Dừng nếu màn không đổi 2 lần liên tiếp
          │
          ▼
   Chạy 1 lần observe() cuối (nếu bước cuối chỉ mới chụp live mà chưa chạy SVG)
   để state.indexed_elements & SVG gửi lên AI khớp 100% với màn hình thật.
          │
          ▼
   Đồng bộ self._pending_form_selections + lưu trace form_apply/*.json + trả ToolMessage:
   - Xong hết: "Applied all N/N user form selections (...). Verify on screen and proceed."
   - Còn thiếu / hết giờ / form động: "Applied K/N selections. Remaining: [Group -> Item (reason)].
     Handle remaining items before proceeding."
```

---

## 5. Ma trận trường hợp biên (App-Agnostic)

| Trường hợp biên | Cách xử lý |
|---|---|
| **2 nhóm cùng nhãn hiện cùng lúc trên 1 màn** (`Mức đá` / `Mức đường`, cuối `Topping ly 1` / đầu `Topping ly 2`) | Hàng trên màn hiện tại khớp theo cặp `(label_fold, y_curr + shift_px)` với hàng đã gán `group_idx` ở màn thăm dò đã lưu → `"Ít"` ở `y=420` thuộc `Mức đá`, `"Ít"` ở `y=780` thuộc `Mức đường`, không bao giờ nhầm. |
| **2 màn dài có danh sách topping y hệt nhau** (`Topping ly 1` ở màn `s3` và `Topping ly 2` ở màn `s9`, cả hai đều không có tiêu đề trên màn) | `locate_on_probe_map` tìm trong **cửa sổ lân cận** quanh `curr_screen_idx` trước: khi đi ngược từ đáy (`s11 → s10 → s9`), nó khớp ngay `s9` (`Topping ly 2`) chứ không nhảy lên `s3` (`Topping ly 1`). |
| **Radio / checkbox / switch nằm bên phải nhãn** (như màn `Address details`) | Truyền trực tiếp `[control_box]` từ `svg_choice` vào `tick_pixels.tick_change`, không gọi `tick_pixels.control_boxes()`. |
| **Đồng hồ đếm ngược (`promo_form`), banner chạy, toast, ripple** | Đo dịch dọc bằng **tương quan 1D row-profile** trên vùng thân bên dưới `control_box` → một vùng nhỏ đổi màu không tạo ra dịch chuyển dọc toàn khối, không báo nhầm form động. |
| **Form động mở thêm nhóm / đẩy nội dung xuống sau khi bấm radio** | `vertical_layout_shift` phát hiện `|dy| > 6 px` (hoặc `locate_on_probe_map` không khớp màn đã lưu nào) → dừng ngay, chạy `observe()` đầy đủ và bàn giao AI kèm danh sách đã tick / còn lại. |
| **Checkbox đã chọn sẵn nhưng ảnh nhận sai trạng thái** | Bấm → `tick_change` trả `"cleared"` → tự bấm lại 1 lần để khôi phục. |
| **Món hết hàng (`unavailable`)** | Không bấm; ghi vào `remaining` kèm lý do `unavailable`. |
| **Kéo chạm đỉnh trang (Chrome pull-to-refresh)** | Kiểm `same_scroll_position(start_els, curr_els, height)` trước khi vuốt `"up"` → dừng đúng đỉnh. |
| **Task bị hủy / mất kết nối ADB / quá 90 s** | Dừng ngay lập tức trên `CancelledError` / `DeviceOfflineError`; hết trần `90 s` thì dừng sạch, `observe()` cuối và bàn giao phần còn lại cho AI. |
| **Model bấm nhầm `✕` góc trên (`y <= 0.15H`) hoặc `Back` khi còn món thiếu** | `_check_pending_form_selections_guard` chặn nhắc 1 lần bằng điều kiện hình học thuần (không dùng chuỗi chữ), lần 2 cho qua. |

---

## 6. Kế hoạch triển khai theo từng bước

Mỗi bước độc lập, có unit test và chạy hồi quy `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` sau từng bước.

1. **Bước 1 — Lưu bản đồ màn đã gán nhóm & `keep_at_bottom` trong `form_probe.py`:**
   - Trong pass 2 của `form_probe.py`, sau `_merge_batch`, ghi `probe_screens` (danh sách `els` + `rows = [(label, label_fold, y, group_idx)]`) và `group_titles` vào `self._form_probe_map`.
   - Thêm tham số `keep_at_bottom: bool = False` (mặc định `False` để không làm đổi hành vi mọi test cũ của `form_probe`).
2. **Bước 2 — Hàm thuần của `form_applier.py`:**
   - `locate_on_probe_map(curr_els, probe_screens, curr_idx, height)`: định vị bằng `scroll_shift` (kèm nhận diện trường hợp `shift ≈ 0` với neo đứng yên), ưu tiên cửa sổ lân cận `[curr_idx - 2 .. curr_idx + 1]`.
   - `match_screen_rows(curr_els, saved_screen, shift_px, width, height, neighbor_screens=...)`: trích controls từ `svg_choice`, khớp `(label_fold, y + shift_px)` để gán `group_idx` chính xác.
   - `vertical_layout_shift(pre_shot, post_shot, below_y, screen_w, screen_h)`: tương quan 1D row-profile theo hàng để phát hiện dịch dọc (form động) mà miễn nhiễm đồng hồ/banner/ripple.
   - `plan_screen_taps(...)`: lọc hàng an toàn (bỏ `cut-off`) và sắp xếp thứ tự bấm.
3. **Bước 3 — `FormApplierMixin`, cờ Commitment Gate nội bộ & nối vào `choice_handler.py` + `runner.py`:**
   - Viết `FormApplierMixin._apply_form_selections` với vòng lặp `bottom-up`, `skip_observe=True`, `tick_pixels.tick_change(..., [control_box], ...)`, khôi phục `"cleared"`, kiểm `vertical_layout_shift`, trần 90 s, bắt `CancelledError` / `DeviceOfflineError`, ghi `form_apply/*.json`.
   - Nối cờ miễn Prompt-2 nội bộ trong `action_executor.py` chỉ cho ô chọn của applier khi `pure_no_commitment=True`.
   - Nối vào `choice_handler.py` (kèm nhánh `custom`/hủy → gọi `_scroll_form_probe_back`) và gắn mixin vào `runner.py`.
4. **Bước 4 — Mở rộng chốt `✕` / `Back` trong `form_memory.py`:**
   - Mở rộng `_check_pending_form_selections_guard` chặn nhắc 1 lần cho nút icon dải trên (`y <= 0.15H`) và `press_key("back")`.

---

## 7. Kế hoạch kiểm chứng & Tiêu chí nghiệm thu

### 7.1. Unit test tự động (`tests/unit/agents/test_flash_form_applier.py`)
1. **Phát lại 4 bộ màn thăm dò thật của `promo_form`** (`promo_form_probe{,_2,_3,_4}.json`): kiểm chứng `locate_on_probe_map` + `match_screen_rows` đi ngược từ đáy lên chọn đúng tọa độ của đủ **10/10** lựa chọn đúng nhóm và dừng ở đỉnh. *(Lưu ý: màn đã lưu tĩnh không đổi khi bấm, nên unit test giả lập kết quả `tick_change` / live screenshot; kiểm chứng bấm thật thực hiện trên máy ảo.)*
2. **2 nhóm cùng nhãn trên 1 màn & 2 màn topping trùng tên:** xác minh `"Ít"` của `Mức đá` vs `Mức đường`, và `Topping ly 1` vs `Topping ly 2` (cửa sổ lân cận) không bị gán nhầm.
3. **Control bên phải nhãn (mô phỏng `Address details`):** xác minh bấm tâm `control_box` bên phải và truyền `[control_box]` thẳng vào `tick_change`.
4. **1D Row-Profile (`vertical_layout_shift`):**
   - Ảnh có đồng hồ đếm ngược / vùng nhỏ đổi màu → trả `|dy| ≈ 0` (không báo nhầm form động).
   - Ảnh bị chèn thêm khối 120 px đẩy nội dung bên dưới xuống → phát hiện đúng `dy ≈ 120 px` → dừng và bàn giao AI.
5. **Checkbox bị `"cleared"`:** tự bấm lại 1 lần để khôi phục; `radio` không bấm lại.
6. **Món `unavailable`:** không bấm, xuất hiện trong `remaining`.
7. **Giới hạn dừng:** hết timeout (vd mock `timeout_s=0`), `DeviceOfflineError`, `CancelledError`, và user trả lời `custom` (gọi `_scroll_form_probe_back`).
8. **Commitment Gate:** `radio`/`checkbox`/`switch`/`chip` của applier với `pure_no_commitment=True` tốn 0 lượt Prompt-2; khi `pure_no_commitment=False` vẫn qua Commitment Gate; nút CTA đáy không bao giờ được miễn.
9. **Chốt `✕` (`y <= 0.15H`) & `Back`:** nhắc 1 lần khi còn mục chưa tick, lần 2 cho qua.
10. **Bộ hồi quy toàn hệ thống:** `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/` pass 100%.

### 7.2. Kiểm chứng máy ảo / máy thật & Tiêu chí hoàn thành
- Chạy bài `promo_form` trên máy ảo với `gemini-3.1-flash-lite`:
  - **Đạt khi:** đủ **10/10 lựa chọn** được tick đúng nhóm trên trang thật, **không bấm "Thêm vào giỏ"**, không bấm nhầm `✕`/Back thoát form, không kích hoạt reload trang.
  - **Đo thực tế:** ghi nhận số lượt AI và tổng thời gian thực (cả thời gian probe + apply + LLM) vào `KE_HOACH_TOI_UU_ARTEMIS.md`.
- Chạy thêm trên ít nhất 1 form hỗn hợp có `switch` / `radio` bên phải / ô nhập chữ để xác nhận tính tổng quát.
