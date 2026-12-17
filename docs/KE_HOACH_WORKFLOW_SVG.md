``` Phần cập nhật thêm 
Edited KE_HOACH_WORKFLOW_SVG.md

Đã cập nhật [KE_HOACH_WORKFLOW_SVG.md](file:///home/nhat/Workspace/control-android/artemis/docs/KE_HOACH_WORKFLOW_SVG.md) lên **v4.2** với các bổ sung sau:

1. **Mục 2.5 ([KE_HOACH_WORKFLOW_SVG.md:51](file:///home/nhat/Workspace/control-android/artemis/docs/KE_HOACH_WORKFLOW_SVG.md#L51)):** thêm module thuần `artemis/workflow/app_notes.py`.
2. **Mục 3.5 ([KE_HOACH_WORKFLOW_SVG.md:120-147](file:///home/nhat/Workspace/control-android/artemis/docs/KE_HOACH_WORKFLOW_SVG.md#L120-L147)):**
   - Nới điều kiện `element_notes.py` để chú thích thêm ô tìm kiếm / nút điều hướng ở màn chính đã quan sát thấy mở sang dịch vụ/màn khác với mong đợi.
   - Bổ sung tầng **`app_notes.py`** (lưu chung tại `workflows/<app_key>/app_notes.json`), gắn `(app_key, node_id?, text, source, app_version, status, stats)` và đầy đủ 4 chốt chống lỗi thời: đổi `node_id`/`versionName` tự hạ `stale`/ngừng nạp (`max_miss = 10`), bị phủ định bởi 2 lần `completed` ngược lại thì tự xoá, tự rút từ đoạn `BACK`/nhắc giữa chừng (2 lần mới lên `active`), và luôn chỉ là gợi ý mềm nằm dưới `USER RULES`.
3. **Bước 3 ([KE_HOACH_WORKFLOW_SVG.md:191-194](file:///home/nhat/Workspace/control-android/artemis/docs/KE_HOACH_WORKFLOW_SVG.md#L191-L194)) & Mục 5 Bảng Rủi ro ([KE_HOACH_WORKFLOW_SVG.md:247](file:///home/nhat/Workspace/control-android/artemis/docs/KE_HOACH_WORKFLOW_SVG.md#L247)):** cập nhật tiêu chí hoàn thành unit test và phương án xử lý rủi ro `app_notes` bị outdated.
```


# KẾ HOẠCH: APP WORKFLOW TRÊN SVG — PHÁT LẠI AN TOÀN, VÁ NHẸ & SUB-FLOW (BỎ XML)

Ngày: 2026-12-17 (v4.2 — làm đủ Bước 0→6; thêm **tác dụng của nút** + **lưu ý cấp app/màn `app_notes` tự làm mới theo vòng đời app** (Mục 3.5), **luật một chủ điều khiển** chống rối luồng (Mục 2.6), và **luật bất biến `data-i` / bỏ `focused` / lùi `data_pos` / khoá fuzzy OCR**; model mục tiêu `Qwen4-35B-A3B`) · Trạng thái: **đã chốt, sẵn sàng triển khai từ Bước 0** · Phạm vi: **Android (Flash)** — thay thế hoàn toàn `KE_HOACH_APP_WORKFLOW.md` thời XML (đã xoá 2026-12-11).

> Mục tiêu cốt lõi: **màn cũ + đường chắc chắn thì máy tự đi (0 lượt AI), lệch nhẹ thì hỏi AI 1 lượt ngắn để vá, lệch nhiều hoặc tới bước cần phán đoán / cam kết thì giao lại cho Flash AI** — và có thể đóng gói đoạn dùng chung thành **công cụ `run_subflow`** tái sử dụng xuyên nhiều kiểu prompt.
>
> Cách máy "tự biết": mỗi nút đã bấm được ghi lại **ở màn nào, là nút nào, bấm xong có tác dụng gì** (sang màn nào / đổi trạng thái gì / ô nhận giá trị gì). Lần sau gặp đúng màn đó, máy tự bấm, **tự kiểm tác dụng đã xảy ra = bước đã xong**, rồi đi tiếp bước kế ngay — không hỏi AI. Tác dụng đã có sẵn từ trước (tab đã chọn, ô đã tick, đã đứng ở màn đích) thì **bỏ qua, không bấm lại**.

---

## 1. Hiện trạng (đọc từ code, 2026-12-11)

Runtime đang chạy hoàn toàn bằng **SVG từ ảnh chụp** (`svg_mode()` luôn bật ở `artemis/vision/svg_observation.py:82`, không đọc cây XML). Toàn bộ `artemis/workflow/` cũ được viết cho cây XML:

| Chỗ trong code | Hiện trạng | Vấn đề ở chế độ SVG |
|---|---|---|
| `mcp/observation.py:426-460` | Nhánh `svg_mode()` không gọi `_publish_raw_observation`; chỉ gán `ctx.last_svg_observation = svg_obs` (entry LRU cache dùng chung, không được mutate) | `workflow_hook.snapshot()` luôn trả `None` → ghi/chạy lại đang tắt ngầm |
| `workflow/fingerprint.py` | Băm `package`, `resource-id`, `class`, `clickable`, `scrollable`, `in_scrollable` | Không có các trường XML này ở SVG |
| `workflow/targets.py` | Định vị target bằng `resource-id`, `class`, `hint`, `editable`, `password`, z-order theo `package` | Không chạy được trên phần tử SVG (`data_kind`, `data_icon`, `data_pos`, `data_state`, `data_card`) |
| `agents/flash/workflow_hook.py:156-164` | Khi autopilot gọi `_execute_and_record_action`, chế `index_elements` chỉ gồm **1 phần tử** | `CompletionEvidenceMixin` (L-109) và `form_memory` mất ngữ cảnh phần tử còn lại trên màn |
| `workflow/store.py` & `selector.py` | 1 workflow = 1 câu `goal` nguyên khối + `slot1/slot2`; mỗi cạnh chỉ giữ 1 descriptor (dễ bị A/B test ghi đè qua lại) | Đổi cách hỏi hoặc đổi mục đích cuối là khó tái sử dụng đoạn chung |
| `workflow/autopilot.py` | Hễ lệch nhẹ 1 nút (đổi tên nhẹ / dời ô grid / popup nhỏ) là dừng hẳn | Chưa có cơ chế hỏi AI vá bước nhẹ trên SVG |

Dữ liệu SVG và cơ chế sẵn có cần tận dụng / kế thừa:
- `artemis/vision/svg_observation.py`: phần tử có `bounds`, `text`, `data_kind`, `data_icon`, `data_pos`, `data_state` (`selected`, `checked`, `focused`, `covered`, `low-contrast`, `under-nav-bar`); có sẵn LRU cache `(sha1(img_bytes), kb_top)`.
- `artemis/vision/svg_scrollable.py`, `svg_swipe.py`, `overlay_banner.py`, `typing_check.py`: cuộn được hay không, vuốt né bàn phím/thanh đáy/nút nhỏ, cờ `overlay=True`, kiểm tra gõ chữ.
- `KE_HOACH_DANH_SACH_LUA_CHON_SVG.md` (Bước 1): gắn `data_card` cho mọi phần tử nằm trong `<g data-kind="card">`.
- `agents/flash/workflow_hook.py:552` `maybe_autopilot` được gọi ở **đầu mỗi turn Flash** (`flash/runner.py:3634`) — đây đã là điểm chuyển quyền AI → autopilot duy nhất; có sẵn `note_ai_manual_override` / `_deviation_decision="manual"` để tắt autopilot khi AI chủ động đi khác. Hiện **bắt buộc có `package`** (`if not package: return None`) → chế độ không-ADB sẽ không bao giờ chạy autopilot, phải nới ở Bước 3.
- **Model mục tiêu:** `Qwen4-35B-A3B-Uncensored-Q4_K_M` (MoE ~3B active, llama.cpp) thay cho 8B. Hệ quả: (a) Micro-repair và `run_subflow` đáng tin hơn hẳn 8B; (b) bản *Uncensored* **không tự từ chối** thao tác rủi ro → mọi chốt chặn cam kết bắt buộc nằm trong code, không dựa vào model; (c) 1 lượt AI khá nhanh → phải đo thời gian 1 lượt AI so với 1 bước autopilot (dựng SVG + kiểm tác dụng) ở cổng đo.
- `workflow/store.py` & `autopilot.py`: **giữ nguyên** các cơ chế vòng đời đã chứng minh hiệu quả — `DISABLE_AFTER_CONSEC_FAIL = 2`, dọn node cũ `record_node_matches_and_prune`, và hạ `active → provisional` khi đổi `versionName` (`apply_app_version`, L-046).

---

## 2. Nguyên tắc kiến trúc & Bất biến an toàn

1. **Bỏ hẳn XML, thuần SVG là chính:** mọi vân tay màn hình, định danh nút, kiểm tra che khuất đều dùng dữ liệu từ SVG. **Tuyệt đối không mutate `ctx.last_svg_observation`** (vì là entry dùng chung trong LRU cache `svg_observation._cache`); snapshot riêng phải lấy `elements` **sau `_mark_overlay_banner`** (đã có cờ `overlay`), và `seq` chỉ tăng ở `observation.py`.
   - **Không lưu `data-i` và không dùng `focused` làm nhận diện:** `data-i` đánh số lại `1..N` ở mỗi ảnh (dễ dịch ngay trong cùng phiên); `focused` lấy từ trạng thái `caret.sticky` dùng chung theo khung trước (`vision/caret.py:139`) nên không bền. Mọi bước autopilot phải resolve nút, kiểm `seq` mới nhất và truyền `data-i` từ **chính snapshot đó** vào executor (không dùng `data-i` của snapshot trước).
2. **Sẵn đường mở cho Android không cần USB Debugging (và Desktop sau này):**
   - `package` và `versionName` lấy qua ADB `dumpsys` chỉ là **tín hiệu phụ tùy chọn (optional)** — có thì lọc nhanh theo app & phát hiện cập nhật app, không có (khi chạy không-ADB sau này) hệ thống vẫn khớp màn bằng cấu trúc SVG + chữ tĩnh.
3. **App-agnostic tuyệt đối (AGENTS 2.7):**
   - Không hardcode tên app, không hardcode danh sách chức năng cố định, không hardcode danh sách từ cam kết (dùng chốt chặn `user_rules` / `safety_judge` Prompt-2 từ `KE_HOACH_CHOT_CHAN_CTA_SVG.md`, L-132).
4. **An toàn cam kết & bất biến từ `docs/LOI_DA_GAP.md`:**
   - **Không lưu/bấm toạ độ cố định:** mọi bước autopilot phải resolve lại đúng **1** phần tử duy nhất trên SVG hiện tại, không bị che (`covered` / `overlay` / dưới `kb_top`), rồi **kiểm màn đích hoặc kiểm giá trị vừa gõ**.
   - **An toàn cam kết lúc replay:** cache kết quả thẩm định cam kết theo chữ ký descriptor `(data_kind, data_icon, data_pos, text_norm)`. Lúc phát lại, hễ nhãn hoặc icon trên nút đã đổi so với lúc ghi thì **bắt buộc chạy lại `safety_judge`** trước khi bấm. Autopilot **không tự đoán** nút nào đảo ngược được (tránh hardcode chữ, vi phạm AGENTS 2.7) — tiêu chí luôn lấy từ phán quyết của chốt chặn (lúc ghi: `commitment_stop`; lúc phát lại: `safety_judge`).
   - **Phân biệt bước đi tới màn có nút cam kết với bước bấm nút cam kết:** màn đích có chứa nút cam kết (vd màn giỏ hàng / tóm tắt đơn có nút chốt đơn) **không phải** lý do để gắn `commitment_stop` cho cạnh đi tới màn đó — autopilot vẫn được đi tới màn đó, chỉ dừng và tuyệt đối không bấm nút thực thi cam kết không đảo ngược trên màn đó.
   - **Không tự bấm bước phán đoán:** tap trong `data_card` (danh sách ≥ 2 mục), tap sau `ask_user_choice` luôn là `judgement` — giao AI.
   - **Không học từ lần chạy lỗi/thiếu dữ liệu** (L-029, L-057); cắt vòng đi nhầm (W1b); không ghi đè ô nhập đã có sẵn dữ liệu lạ (L-034, L-045); không lặp lại từ đầu khi đã xong (L-009, L-039).
   - **Nối đủ bộ nhớ Flash:** mỗi bước autopilot truyền **nguyên danh sách `elements` SVG đầy đủ** (không dùng list 1 phần tử tự chế) vào `_execute_and_record_action` để `CompletionEvidenceMixin` (L-109) và `form_memory` ghi đủ bằng chứng, tránh việc AI bị yêu cầu làm lại khi tiếp quản.
   - **Bất biến 1-to-1 ToolMessage (AGENTS 2.6):** không chèn AI/Tool message giả.
5. **Tổ chức module gọn (AGENTS 5):**
   - Không thêm logic vào `flash/runner.py`. Tách module thuần mới trong `artemis/workflow/` (`svg_fingerprint.py`, `svg_targets.py`, `effects.py`, `element_notes.py`, `app_notes.py`, `svg_repair.py`, `subflow.py`) để test đơn vị trực tiếp.
6. **Một chủ điều khiển tại một thời điểm (chống rối luồng):**
   - Thiết bị luôn ở **đúng 1** trong 2 chế độ: `AI` (turn Flash) hoặc `AUTOPILOT` (đang chạy chuỗi cạnh). Không bao giờ chạy song song; Micro-repair chạy **bên trong** autopilot, không phải chủ thứ ba.
   - **Chỉ 2 cửa vào `AUTOPILOT`:** (1) đầu turn Flash qua `maybe_autopilot` khi màn hiện tại khớp node của **kế hoạch đang hoạt động**; (2) AI gọi tường minh `run_subflow` (Bước 5). Không có cửa nào khác (không tự kích hoạt giữa lúc AI đang thực thi burst).
   - **Đúng 1 kế hoạch đang hoạt động (`active_plan`)**: workflow chọn ở fast-path, hoặc sub-flow AI vừa gọi. Không lồng nhau: trong lúc autopilot chạy không gọi được `run_subflow`; autopilot không tự đổi sang sub-flow khác giữa chừng. AI gọi `run_subflow` khác → kế hoạch cũ đóng lại (ghi trace), kế hoạch mới thay thế.
   - **Tự chạy tiếp sau khi AI xử lý xong bước phán đoán:** chỉ khi màn hiện tại khớp node của `active_plan` và cạnh kế tiếp là `nav`/`slot` đang `active`. Màn khớp một sub-flow **khác** → chỉ gợi ý cho AI (Mục 3.4), không tự chạy.
   - **AI đi khác đường kế hoạch** (trên màn đã biết, AI bấm nút khác cạnh kế hoạch) → `note_ai_manual_override`: tắt tự chạy tiếp cho tới khi AI gọi `run_subflow` tường minh. Tránh giằng co AI ↔ autopilot.
   - **Chống ping-pong:** cùng 1 cạnh đã `handover` 2 lần trong 1 phiên → không autopilot cạnh đó nữa trong phiên.
   - **Bàn giao luôn cùng 1 khuôn notice:** *đã làm* (các bước + tác dụng đã xác nhận) · *đang ở màn* (anchors) · *dừng vì* (lý do) · *bước kế gợi ý* (playbook). Turn AI tiếp tục trên quan sát mới (`_reobserve_after_resume`).

---

## 3. Thiết kế 5 trụ cột

### 3.1. Vân tay màn hình thuần SVG (`workflow/svg_fingerprint.py`)
Thay thế `fingerprint.py` thời XML, giữ chung bộ so khớp weighted-Jaccard (`matcher.py`):

- **Chuẩn hoá `0..1000`:** scale toàn bộ `bounds` theo `(w, h)` của ảnh chụp.
- **Lọc nhiễu trước khi băm:** bỏ `keyboard`, `nav-bar`, `scrim`, phần tử `overlay=True` hoặc `data_state` chứa `covered`.
- **Tách khung cố định và nội dung động:**
  - Phần tử bên trong `<g data-kind="card">` gộp thành token cấu trúc đại diện theo bố cục (`card_list` / `card_grid` + số cột + cỡ thẻ) để dữ liệu động thay đổi không làm trượt vân tay.
  - Phần tử khung ngoài card: băm theo `(data_kind, data_icon, data_pos, state_role, grid_cell, size_bucket)`, trong đó `state_role` chỉ giữ `selected`/`checked` để phân biệt tab đang chọn (W3) — **không đưa `focused` vào vân tay**.
- **Mỏ neo chữ tĩnh (`anchors`):** lưu 2–5 nhãn chữ cố định nằm ngoài `data_card` (tiêu đề trang, thanh trên/dưới, tab đang chọn) để không khớp nhầm 2 app có wireframe SVG giống nhau (đặc biệt khi không có `package`).

### 3.2. Định danh Target, Đa biến thể & Vòng đời tự quên (`workflow/svg_targets.py`, `store.py`)
- **Thứ tự ưu tiên resolve trên SVG** (không dùng `resource-id`, không lưu `data-i`, không đưa `focused` vào đặc trưng nút):
  1. `data_pos` + `data_kind`: ưu tiên khớp đủ `k/n`; nếu `n` đổi (thanh bar thêm/bớt nút, vd `2/4` → `2/5` hoặc `3/5`) chỉ lùi về khớp theo **`data_icon` hoặc `text` trên cùng thanh bar** (ưu tiên vị trí gần `k` nhất; không bao giờ khớp theo mỗi `k` trần);
  2. `data_icon` + ô `grid` (chuẩn hoá `0..1000`, cho lệch ±1 ô; không lưu toạ độ pixel) (+ `text` nếu có);
  3. Nhãn tĩnh `text` chuẩn hoá (bỏ dấu, không phân biệt hoa-thường, gộp khoảng trắng/xuống dòng để chịu OCR tách/gộp dòng) + `data_kind` + ô `grid`. Nếu cho sai nhẹ ký tự OCR thì **chỉ áp dụng cho nhãn dài ≥ 6 ký tự (lệch tối đa 1 ký tự)** và **tuyệt đối không fuzzy với nhãn ngắn hoặc nhãn có chữ số** (tránh nhầm `"Size M"`/`"Size L"`, `"10k"`/`"20k"`);
  4. Ô nhập liệu (`slot` input): `data_kind="outline"` (hoặc thanh tìm `block` có icon `search`) + nhãn/placeholder + ô `grid` + cờ `empty_on_record` (L-034); sau gõ kiểm bằng **giá trị hiển thị trong ô** qua SVG / `typing_check.py` (không kiểm bằng `focused`).
- **Ràng buộc resolve:** đúng **1** phần tử, không `covered`, không `overlay`, không `unavailable`, không dưới `kb_top` (bị bàn phím che → ẩn bàn phím rồi kiểm lại; ngoài khung nhìn và `scrollable=True` → cuộn tìm bằng `svg_swipe.safe_swipe`).
- **Đa biến thể descriptor (không ghi đè lẫn nhau):** mỗi cạnh lưu danh sách tối đa **4 biến thể descriptor** (mỗi biến thể có thống kê `ok`/`fail`/`state`, giống cách `Node` đang giữ `MAX_FPS_PER_NODE = 6`) để hỗ trợ app A/B test, dark/light mode hoặc đổi ngôn ngữ mà các biến thể không đá nhau.
- **Vòng đời tự quên (kế thừa & mở rộng):**
  - Biến thể mới từ lần vá/ghi nhận đầu tiên mang trạng thái `provisional`; xác nhận thành công độc lập 2 lần mới lên `active`.
  - Cạnh/biến thể `active` thất bại **2 lần liên tiếp** (`DISABLE_AFTER_CONSEC_FAIL = 2`) → hạ về `provisional` (hoặc `disabled`); quá ngưỡng lỗi (`N = 5` tổng lỗi liên tiếp hoặc không khớp qua `max_miss = 10` lần chạy) → tự xoá khỏi cạnh/đồ thị (`record_node_matches_and_prune`).
  - Khi `versionName` của app thay đổi (nếu đọc được qua ADB `dumpsys`, không bắt buộc) → gọi `apply_app_version` hạ các cạnh `nav` về `provisional` để xác nhận lại.
- **Cache thẩm định cam kết:** lưu `safety_sig = (data_kind, data_icon, data_pos, text_norm)` đã kiểm an toàn lúc ghi; lúc replay nếu nút resolve được có `safety_sig` khác → chạy lại `safety_judge` trước khi bấm.

### 3.3. Autopilot tối ưu tốc độ SVG + Micro-repair chọn ứng viên (`workflow/autopilot.py`, `svg_repair.py`)
- **Tránh tốn `build_svg_observation` thừa:**
  - Chờ màn ổn định bằng pixel diff (`wait_for_screen_change` / khung hình đứng yên) **trước** khi dựng SVG kiểm màn đích, tránh chụp đúng lúc animation/loading làm sai vân tay và phải dựng SVG lại.
  - Tái sử dụng SVG hậu-thao-tác của bước N làm SVG đầu vào cho bước N+1 (tận dụng sẵn LRU cache theo `(sha1(img_bytes), kb_top)` trong `svg_observation.py`, không gọi dư `driver.refresh()` khi khung hình chưa đổi).
- **Luồng quyết định mỗi màn:**
  0. **Tác dụng của cạnh đã có sẵn** (Mục 3.5) → bỏ qua cạnh, không bấm, đi tiếp cạnh kế.
  1. **Khớp màn + kiểm `seq` mới nhất + resolve duy nhất (`nav`/`slot`) + qua kiểm cam kết** → **Autopilot tự chạy (0 lượt AI)** → kiểm **tác dụng** của cạnh (Mục 3.5) → đạt là xong bước, đi tiếp ngay. (Nếu giữa chừng đã có quan sát mới có `seq` lớn hơn, bắt buộc dựng lại vân tay thay vì bấm theo snapshot cũ.)
  2. **Màn khớp (hoặc vùng xám `0.45..tau`) nhưng target trượt, hoặc có popup nhỏ (`scrim`/`covered`) chen ngang** → **Micro-repair (Bước 4):**
     - **Lọc sẵn 3–6 ứng viên** trên SVG hiện tại (cùng `data_kind`/`data_icon`, gần ô `grid` cũ, kèm các nút đóng/chọn trên popup nếu có `scrim`). Lọc để gọn và nhanh; với 35B, nếu bộ lọc ra 0 ứng viên thì được gửi SVG đã cắt nội dung card thay cho danh sách.
     - Gửi **1 lượt LLM text-only ngắn**: mô tả bước cũ + **ngữ cảnh chữ tóm tắt giới hạn ~200–300 ký tự** (tiêu đề màn / nội dung hộp thoại, không để phình thành gửi nguyên SVG) + danh sách ứng viên `A / B / C / ... / handover`.
     - **Chốt chặn an toàn:** chỉ dùng cho `nav`/`slot`; **cả thao tác `dismiss` lẫn `tap` đều bắt buộc qua `safety_judge` / `user_rules`** trước khi bấm (tránh bấm nhầm "OK" trên hộp thoại xác nhận nguy hiểm); với popup chưa từng xuất hiện lúc ghi mà chốt chặn **không kết luận chắc chắn là vô hại → mặc định `handover`**, không để model tự đoán (model *Uncensored* không tự từ chối, nên chốt chặn phải ở code). Tối đa **1 lần vá / bước**; bấm xong phải kiểm màn đích — đạt mới thêm descriptor biến thể mới ở trạng thái `provisional`, trượt hoặc `handover` thì giao ngay Flash AI + playbook.
  3. **Bước `judgement`, `commitment_stop`, hoặc màn lạ** → dừng ngay, giao Flash AI kèm notice + playbook.
- **Quan sát & gỡ lỗi:** mỗi bước ghi rõ vào metadata trace loại thực thi (`autopilot` / `repair` / `handover`) + lý do dừng + `svg_total` của bước đó.

### 3.4. Sub-flow tái sử dụng dạng công cụ `run_subflow` (`workflow/subflow.py`, Bước 5)
Thay vì dùng một Router LLM đoán trước chuỗi sub-flow khi chưa nhìn màn hình (đoán khi chưa thấy màn thì model nào cũng dễ sai), đưa sub-flow vào **bộ công cụ của Flash AI**:

- **Cấu trúc Sub-flow (`workflows/<app_key>/<flow_id>.json`, Schema v3):**
  - `flow_id`, `app_key` (`package` nếu có, hoặc khóa nhận diện app từ màn mở đầu), `intent` (1 câu mô tả chức năng tổng quát), `slots` có tên ngữ nghĩa (`{"query": "..."}`), `entry_fps`, `exit_fps`, `nodes`, `edges`, `source_goals`, `stats`.
- **Sinh & gộp tự động lúc ghi (sau phiên `completed`):**
  1. Làm sạch lần ghi (bỏ `no_effect`, bước bị `BACK` hoàn tác, vòng đi nhầm W1b).
  2. Tách chuỗi bước tại các ranh giới `judgement` / `ask_user_choice` / `commitment_stop` thành các đoạn chắc chắn liên tiếp (≥ 2 bước có ý nghĩa).
  3. Gọi **1 lượt LLM text-only duy nhất cuối phiên** để đặt `intent` ngắn và tên `slot` ngữ nghĩa; trùng `entry_fps` + `exit_fps` + chuỗi cạnh với sub-flow có sẵn → **gộp** thay vì tạo mới.
- **Cách kích hoạt lúc chạy (2 đường phối hợp):**
  1. **Fast-path 0 lượt AI (giữ nguyên):** nếu prompt khớp chính xác khung `source_goals` + `slots` (không có điều kiện lệch L-048) và màn hiện tại khớp `entry_fps` → autopilot tự chạy luôn không gọi AI.
  2. **Công cụ macro `run_subflow(flow_id, slots)` (khi đổi cách hỏi / tái sử dụng xuyên tác vụ):**
     - Đầu mỗi turn của Flash AI, hệ thống so `live_fp` với `entry_fps` của các sub-flow đang hoạt động. Nếu có 1–3 sub-flow khớp màn hiện tại, đính kèm danh sách cực gọn vào ngữ cảnh turn (vd: `search_keyword(query): Mở ô tìm kiếm và tìm theo từ khóa`) và mở công cụ `run_subflow(flow_id, slots)`.
     - AI đang nhìn **SVG thật của màn hiện tại** nên quyết định chính xác có gọi hay không và điền đúng `slots` từ đề bài — **không tốn thêm lượt LLM router**, giữ trọn bất biến **1-to-1 `ToolMessage`** (1 lần gọi trả về 1 kết quả tóm tắt: *"đã chạy 4 bước, dừng ở màn kết quả tìm kiếm"*).
     - Chốt kiểm đầu vào: giá trị slot phải hợp lệ (không rỗng; ưu tiên khớp nguyên văn trong prompt), trong lúc chạy vẫn đi qua toàn bộ chốt kiểm màn đích & cam kết ở Mục 3.2–3.3.
     - Tuân thủ luật một chủ (Mục 2.6): gọi `run_subflow` = đổi `active_plan`; không lồng; kết quả trả về theo khuôn notice bàn giao chung.

### 3.5. Tác dụng của nút, Sổ nút & Lưu ý cấp app/màn (`workflow/effects.py`, `element_notes.py`, `app_notes.py`)
Đây là phần trả lời câu hỏi *"ở màn này, nút này bấm vào có tác dụng gì, và làm sao biết nó đã xong để đi tiếp"*.

- **Mỗi cạnh lưu `effect` — tác dụng quan sát được lúc ghi**, thuộc 1 trong 4 kiểu (suy ra tự động từ SVG trước/sau cú bấm, không hardcode chữ):
  | Kiểu | Khi nào | "Đã xong" nghĩa là |
  |---|---|---|
  | `navigate` | Vân tay màn đổi sang node khác | Màn hiện tại khớp node đích (vân tay + `anchors`) |
  | `state` | Màn giữ nguyên, `data_state` của chính nút (hoặc nhóm cùng hàng/tab) đổi: `checked`, `selected` *(không dùng `focused`)* | Nút resolve lại mang đúng trạng thái đích |
  | `input` | Gõ vào ô (`slot`) | Ô hiển thị đúng giá trị slot (SVG / `typing_check`, không kiểm bằng `focused`) |
  | `reveal` | Mở lớp phủ: bàn phím (`kb_top` xuất hiện), menu/popup (`scrim`), bottom sheet | Lớp phủ đó đang hiện |
- **Kiểm "đã xong" trước khi bấm (idempotent):** nếu tác dụng của cạnh đã có sẵn (tab đã `selected`, ô đã `checked`, đã ở màn đích, ô đã có đúng giá trị) → **bỏ qua cạnh, không bấm**. Bắt buộc với kiểu `state` để không bấm toggle lần hai làm huỷ lựa chọn.
- **Kiểm "đã xong" sau khi bấm:** chờ màn ổn định (pixel diff) rồi kiểm tác dụng theo đúng kiểu. Đạt → đi cạnh kế ngay. Chưa đạt → chờ thêm theo Soft Handover (AGENTS 2.3): vẫn chưa đạt thì `handover` kèm notice (*"bấm X, chờ 2 lần/6s, tác dụng `navigate` chưa xảy ra"*). Không bấm lại mù.
- **Sổ nút đã học (`element_notes`) — dùng chung xuyên tác vụ, kể cả khi không có workflow:**
  - Khoá: `(app_key, node_id, descriptor)` → giá trị: `effect` tóm tắt (vd *"mở màn có tiêu đề 'Bộ lọc'"*, *"bật/tắt ô chọn"*, *"mở menu 4 mục"*).
  - Lúc AI chạy, đầu turn hệ thống **ánh xạ lại từ đặc trưng nút sang `data-i` của turn hiện tại** rồi mới đính kèm chú thích ngắn cạnh nút trong SVG (vd `data-i="7"` icon không nhãn — *đã học: mở "Bộ lọc"*). Không bao giờ lưu `data-i`. AI không phải bấm thử rồi `Back`.
  - **Chỉ ghi khi chắc:** cùng tác dụng quan sát được **2 lần**, lúc đó không có `overlay`/popup lạ; không ghi cho nút trong `data_card`; ghi được từ mọi phiên (chú thích chỉ là tác dụng quan sát, không phải đường đi).
  - **Chỉ chú thích nút không có chữ, nhãn mơ hồ (icon trần, nhãn 1–2 ký tự), hoặc ô tìm kiếm / nút điều hướng ở màn chính đã quan sát thấy mở sang dịch vụ/màn khác với mong đợi**, tối đa ~5 chú thích/màn để SVG không phình.
  - **Chú thích chỉ nói tác dụng, không bao giờ nói "an toàn"**; nút dính cam kết vẫn qua chốt chặn như thường. Ghi chú bị trái ngược 2 lần (bấm ra tác dụng khác) → xoá.
- **Lưu ý cấp app / màn (`app_notes.py`, lưu chung `workflows/<app_key>/app_notes.json`):**
  - Bổ sung cho `element_notes` (mức từng nút) và `subflow` (đường chạy tự động) để xử lý các bẫy điều hướng ở super-app nhiều dịch vụ (vd trên màn chủ có ô tìm kiếm chung nhưng đặt dịch vụ khác phải vào mục riêng trước — như trace `10ffc5dd`).
  - **Cấu trúc mục lưu:** `(app_key, node_id?, text, source: "auto"|"user", app_version, status: "provisional"|"active"|"stale", stats: {seen, miss, contradicted})`. Tối đa **3–5 lưu ý ngắn/màn** để không phình prompt.
  - **Cách nạp:** đầu turn AI, chỉ nạp lưu ý có `status="active"` khớp `app_key` (và `node_id` nếu lưu ý gắn theo màn). Luôn gắn thành khối gợi ý mềm **nằm dưới `USER RULES`**: ghi rõ là kinh nghiệm từ các phiên trước — nếu màn hình hiện tại cho thấy khác thì ưu tiên màn hình thật, và **không bao giờ vượt `user_rules` hay `safety_judge`**.
  - **Vòng đời chống lỗi thời (tự quên & tự học lại khi app cập nhật):**
    1. **Đổi bố cục màn (`node_id`) hoặc `versionName`:** màn cũ đổi bố cục → `node_id` không còn khớp nên lưu ý tự không được nạp và bị dọn sau `max_miss = 10` phiên; khi `versionName` đổi → lưu ý `source="auto"` tự hạ sang `stale` để kiểm chứng lại (lưu ý `source="user"` giữ lại nhưng đánh dấu phiên bản cũ).
    2. **Phủ định bởi thực tế (`contradicted`):** nếu AI hoặc người dùng đi ngược lại lưu ý (vd dùng thẳng ô tìm kiếm trang chủ) mà vẫn hoàn thành tác vụ (`completed`) **2 lần** → tự vô hiệu hoá / xoá lưu ý cũ.
    3. **Tự học bẫy mới:** sau phiên có đoạn đi nhầm rồi phải `BACK` (hoặc người dùng gõ sửa giữa chừng) mới hoàn thành, cuối phiên rút 1 dòng lưu ý ở trạng thái `provisional`; lặp lại **2 lần** (hoặc người dùng chủ động lưu) mới lên `active`.
    4. **App-agnostic tuyệt đối:** lưu hoàn toàn trong kho dữ liệu runtime `workflows/<app_key>/`, không hardcode tên app hay mẹo của bất kỳ app nào vào code/prompt.

---

## 4. Lộ trình triển khai (có cổng đo thực nghiệm sau Bước 3)

### Giai đoạn 1 — Nền tảng chạy được & đo thực tế (Bước 0 → Bước 3)

#### Bước 0 — Nối nguồn quan sát SVG an toàn cho Workflow
- **File:** `mcp/observation.py`, `agents/flash/workflow_hook.py`, `vision/svg_observation.py` (đồng bộ `data_card` với `KE_HOACH_DANH_SACH_LUA_CHON_SVG.md` Bước 1).
- **Làm gì:**
  - Trong nhánh `svg_mode()` của `observation.py`, tạo **dict wrapper riêng** `ctx.last_svg_workflow_obs` (**không** mutate `ctx.last_svg_observation` vì là entry cache dùng chung): lấy danh sách `elements` **sau `_mark_overlay_banner`** (đã có cờ `overlay`, tuyệt đối không lấy `svg_obs["elements"]`), kèm `{svg, w, h, scrollable, kb_top, package, seq}`.
  - `seq` chỉ tăng tập trung tại `observation.py` (+1 mỗi lần quan sát); autopilot kiểm `seq` trước khi bấm để chặn hành động trên dữ liệu cũ.
  - `package` lấy optional qua 1 lệnh ADB nhẹ (~30–50 ms, timeout 2s, có cờ tắt để giả lập không-ADB); lỗi trả `""`.
  - Cập nhật `workflow_hook.snapshot()` đọc từ `last_svg_workflow_obs`.
  - Trong `maybe_autopilot` (`workflow_hook.py:565`), bỏ điều kiện bắt buộc `package`: không có `package` thì chọn workflow theo vân tay + `anchors`.
- **Xong khi:** unit test xác nhận `svg_obs` trong cache không bị mutate, snapshot mang `elements` sau `_mark_overlay_banner`, `seq` tăng đơn điệu kể cả khi hit cache, và snapshot chạy sạch cả khi `package=""`.

#### Bước 1 — Vân tay & So khớp thuần SVG + Đo độ dao động chụp lặp
- **File mới:** `workflow/svg_fingerprint.py`; cập nhật nhẹ `workflow/matcher.py`.
- **Làm gì:**
  - Cài `normalize_svg`, `tokenize_svg`, trích `anchors` chữ tĩnh ngoài `data_card`.
  - **Đo offline 2 lớp** (script lưu trong `benchmarks/`):
    1. Trên **74 màn ảnh thật** (`benchmarks/img_to_svg/data/`): khác màn cùng app & khác app (test cả **có `package`** và **tắt `package`**).
    2. **Chụp lặp cùng 1 màn 3–5 lần trên máy** (tối thiểu 5 màn thật khác loại: Home, tìm kiếm, danh sách sản phẩm, form, cài đặt) để đo độ dao động thực tế của OCR và nhận `data_icon` → tinh chỉnh trọng số token & `anchors`.
- **Tiêu chí đạt:** precision ≥ 98%, false-match giữa 2 màn khác nhau = 0 (cả khi có lẫn không có `package`), tỉ lệ khớp lại cùng màn chụp lặp ≥ 95%.

#### Bước 2 — Định danh Target, Đa biến thể & Recorder thuần SVG (Schema v3)
- **File mới:** `workflow/svg_targets.py`; cập nhật `workflow/recorder.py`, `workflow/store.py`.
- **Làm gì:**
  - Cài `SvgTargetDescriptor` + danh sách đa biến thể tối đa 4 bản/cạnh + `resolve_svg_target`.
  - Cài `workflow/effects.py`: suy `effect` (`navigate`/`state`/`input`/`reveal`) từ cặp SVG trước/sau mỗi bước khi ghi; hàm thuần `effect_done(effect, snapshot)` dùng chung cho kiểm trước và sau khi bấm.
  - Schema v3 có sẵn chỗ cho Bước 4–5 ngay từ đầu (không phải chuyển đổi kho sau này): `status` + đếm lỗi theo biến thể, ranh giới đoạn (`judgement`/`commitment_stop`), `entry_fps`/`exit_fps` ở mức node, `effect` trên mỗi cạnh.
  - Cache `safety_sig` để phát hiện nút đổi nhãn/icon lúc replay; nối phân loại `commitment_stop` với phán quyết của chốt chặn cam kết (L-132), bỏ danh sách chữ cũ — không gắn `commitment_stop` cho cạnh chỉ vì màn đích có nút cam kết.
  - Kế thừa đủ vòng đời tự quên (`DISABLE_AFTER_CONSEC_FAIL = 2`, `record_node_matches_and_prune`, `apply_app_version`, xoá cạnh quá ngưỡng lỗi) và chốt sạch lần ghi (W1b, L-029, L-034, L-057).
- **Xong khi:** unit test đầy đủ cả ca khớp và ca **từ chối** (2 nút trùng nhãn, nút bị `covered`/`overlay`, nút trong `data_card`, ô có sẵn chữ, đổi nhãn buộc kiểm lại `safety_judge`, đa biến thể A/B không ghi đè nhau) + test suy đúng 4 kiểu `effect` và `effect_done` trước/sau bấm.

#### Bước 3 — Autopilot trên SVG, Nối bộ nhớ Flash, Trace & CLI gỡ lỗi
- **File:** `workflow/autopilot.py`, `workflow/playbook.py`, `agents/flash/workflow_hook.py`, lệnh CLI quản lý workflow.
- **Làm gì:**
  - Autopilot dùng `svg_fingerprint` + `svg_targets` + `svg_swipe.safe_swipe` (L-119) + kiểm chữ gõ qua SVG/`typing_check`; trước mỗi cú bấm xác nhận snapshot vẫn mang `seq` mới nhất (nếu đã có quan sát mới thì dựng lại vân tay).
  - Chờ màn ổn định bằng pixel diff trước khi dựng SVG kiểm màn đích; tái sử dụng SVG hậu-thao-tác bước N cho bước N+1 (tránh gọi dư `refresh()`).
  - Truyền **nguyên danh sách `elements` SVG đầy đủ** vào `_execute_and_record_action` để `CompletionEvidenceMixin` (L-109) và `form_memory` ghi nhận đủ bằng chứng bước autopilot.
  - Mỗi cạnh: kiểm `effect_done` **trước** (đã có thì bỏ qua) và **sau** (đạt mới đi tiếp; chưa đạt thì Soft Handover).
  - Cài luật một chủ điều khiển (Mục 2.6): `active_plan` duy nhất, 2 cửa vào, `note_ai_manual_override` khi AI đi khác đường, chống ping-pong 2 lần/cạnh, khuôn notice bàn giao chung.
  - Cài `workflow/element_notes.py` (ghi chú tác dụng nút, 2 lần trùng mới ghi, gồm cả ô tìm kiếm/điều hướng màn chính dễ nhầm) và `workflow/app_notes.py` (lưu ý cấp app/màn trong `workflows/<app_key>/app_notes.json` kèm vòng đời `provisional`/`active`/`stale`, tự xoá khi `contradicted >= 2` hoặc `miss > 10`).
  - Ghi metadata trace rõ ràng (`workflow_step_kind`: `autopilot` / `skip_done` / `handover`, `reason`, `svg_total`).
  - Thêm lệnh CLI gọn (`artemis workflow list | show <id> | delete <id>`) để xem, kiểm tra biến thể/lỗi và xoá flow/note nhanh khi gỡ lỗi.
- **Xong khi:** unit test (gồm test xác nhận `CompletionEvidenceMixin` ghi đủ bằng chứng sau bước autopilot; toggle đã bật thì không bấm lại; AI đi khác đường thì autopilot không giành lại quyền; cạnh `handover` 2 lần thì không chạy lại trong phiên; chú thích nút chỉ xuất hiện sau 2 lần trùng tác dụng; `app_notes` tự hạ `stale` khi đổi `versionName`, tự xoá khi `contradicted >= 2`, và chỉ nạp khi khớp `node_id`) + hồi quy 100%.

---

### CỔNG KIỂM CHỨNG GIỮA CHỪNG (bắt buộc sau Bước 3 — để sửa nền & chỉnh ngưỡng, **không** để quyết bỏ Bước 4–5)
Chạy đối chứng trên máy ảo/máy thật cùng 1 model (`workflow=off` vs `workflow=replay`) trên 2–3 app, đo:
- Số lượt AI tiết kiệm được, tổng thời gian, **`svg_total` trung bình mỗi bước autopilot**, và **thời gian 1 lượt AI `Qwen4-35B-A3B`** để so trực tiếp.
- Số lần chuyển quyền AI ↔ autopilot mỗi phiên và **0 lần ping-pong** trên cùng 1 cạnh.
- Tỉ lệ hoàn thành và **0 lần autopilot bấm sai không phát hiện**.
- **Bảng phân loại lý do dừng `handover` thực tế** → dùng để chọn ứng viên & ngưỡng cho Bước 4 và chọn đoạn đáng tách cho Bước 5.
- **Điều kiện qua cổng:** 0 bấm sai không phát hiện, 0 ping-pong, khớp lại màn chụp lặp ≥ 95%. Chưa đạt thì sửa nền Bước 0–3 trước, **không** chồng Bước 4–5 lên nền chưa ổn.

---

### Giai đoạn 2 — Vá nhẹ & Tái sử dụng (Bước 4 → Bước 6, làm chắc chắn sau khi qua cổng)

#### Bước 4 — Micro-repair chọn ứng viên A/B/C kèm ngữ cảnh ngắn
- **File mới:** `workflow/svg_repair.py`; nối vào `workflow/autopilot.py` & `workflow_hook.py`.
- **Làm gì:**
  - Lọc 3–6 ứng viên trên SVG hiện tại + trích ngữ cảnh chữ ngắn **giới hạn ~200–300 ký tự** (tiêu đề màn / nội dung hộp thoại nếu có `scrim`).
  - Hỏi 1 lượt LLM text-only chọn `A/B/C/...` hoặc `handover`; **cả `dismiss` lẫn `tap`** đều đi qua `safety_judge` / `user_rules` (popup lạ chưa từng thấy lúc ghi mà chốt chặn không kết luận chắc chắn vô hại → mặc định `handover`) → bấm → kiểm màn đích → đạt thì thêm biến thể descriptor `provisional` (đủ 2 lần xác nhận lên `active`), trượt thì `handover` ngay (tối đa 1 lần vá/bước).
  - Ghi trace `workflow_step_kind="repair"` + lý do. Vá chạy bên trong autopilot (không đổi chủ), sau vá vẫn kiểm `effect_done` như bước thường.
- **Xong khi:** unit test đủ 6 ca: đổi nhãn nhẹ (vá + thêm biến thể `provisional`), popup quảng cáo được chốt chặn xác nhận vô hại (đóng + chạy tiếp), popup lạ không kết luận được vô hại (mặc định `handover`), hộp thoại xác nhận nguy hiểm ("OK" bị `safety_judge` chặn ở nhánh `dismiss` → `handover`), AI chỉ vào nút cam kết (`tap` bị chặn), bấm sai đích (không lưu biến thể + `handover`).

#### Bước 5 — Tách Sub-flow & Công cụ `run_subflow(flow_id, slots)`
- **File mới:** `workflow/subflow.py`; cập nhật `workflow/selector.py`, `workflow/store.py`, `agents/flash/workflow_hook.py`.
- **Làm gì:**
  - Tự tách đoạn chắc chắn sau phiên `completed` tại ranh giới `judgement`/`ask_user_choice`/`commitment_stop`, đặt `intent` + `slots` ngữ nghĩa bằng 1 lượt LLM text-only cuối phiên, gộp đoạn trùng.
  - Khi màn hiện tại khớp `entry_fps` của 1–3 sub-flow, cung cấp công cụ `run_subflow(flow_id, slots)` cho Flash AI (giữ song song fast-path 0-LLM cho `source_goals`).
  - Giữ bất biến 1-to-1 `ToolMessage` và kiểm hợp lệ slot đầu vào.
- **Xong khi:** unit test chứng minh 1 sub-flow ghi từ tác vụ đặt hàng được AI gọi lại bằng `run_subflow` cho tác vụ tra cứu/so sánh; không lộ quá 3 sub-flow/turn; không vi phạm 1-to-1 `ToolMessage`; không lồng `run_subflow` trong autopilot; màn khớp sub-flow khác `active_plan` chỉ gợi ý chứ không tự chạy.

#### Bước 6 — Benchmark tổng kết & Cập nhật tài liệu
- Đo đối chứng cùng 1 model trên các kịch bản: (1) lặp tác vụ đổi slot, (2) tái sử dụng sub-flow khác mục đích cuối, (3) màn thay đổi nhẹ / popup.
- Báo cáo đầy đủ: số lượt AI, tổng thời gian, **`svg_total` mỗi bước**, tỉ lệ thành công, tỉ lệ vá thành công, **0 bấm sai không phát hiện**, **0 vượt chốt cam kết**.
- Chạy hồi quy toàn bộ `uv run pytest tests/unit/mcp/ tests/unit/agents/ tests/unit/llm/ tests/unit/workflow/` đạt 100%.
- Cập nhật `docs/FLOW_DIEU_KHIEN_THIET_BI.md`, `docs/LOI_DA_GAP.md`, `KE_HOACH_TOI_UU_ARTEMIS.md`.

---

## 5. Rủi ro & Cách xử lý

| Rủi ro | Cách xử lý |
|---|---|
| OCR / nhận `data_icon` dao động nhẹ giữa 2 lần chụp cùng 1 màn | Đo trực tiếp bằng bộ chụp lặp 3–5 lần ở Bước 1; chuẩn hoá chữ không dấu/hoa-thường, ưu tiên `data_pos` & `data_icon`, cho phép đa biến thể descriptor |
| Mutate nhầm `ctx.last_svg_observation` làm hỏng LRU cache `svg_observation` | Tạo wrapper riêng `ctx.last_svg_workflow_obs` ở Bước 0, viết unit test kiểm bất biến đối tượng trong cache |
| Dựng SVG nhiều lần giữa lúc chuyển cảnh làm autopilot chậm hơn kỳ vọng | Chờ ổn định bằng pixel diff trước khi dựng SVG, tái sử dụng SVG hậu-thao-tác bước N cho bước N+1, theo dõi `svg_total`/bước |
| Hai app khác nhau có wireframe SVG giống nhau (nhất là khi tắt `package`) | Khớp kèm `anchors` chữ tĩnh ngoài card + `app_label`; nghi ngờ thì `handover` thay vì đoán |
| App cập nhật biến nút cũ thành nút cam kết (rủi ro đặt đơn thật) | Cache `safety_sig` theo `(data_kind, data_icon, data_pos, text_norm)`, đổi nhãn/icon bắt buộc chạy lại `safety_judge`; đổi `versionName` hạ `nav` về `provisional` |
| Micro-repair bấm nhầm nút trong hộp thoại xác nhận nguy hiểm | Luôn kèm ngữ cảnh chữ ngắn của hộp thoại cùng danh sách ứng viên A/B/C, kiểm `safety_judge`, tối đa 1 lần vá/bước |
| Rối luồng: AI và autopilot giành quyền, chạy lặp cùng 1 cạnh | Luật một chủ (Mục 2.6): 1 `active_plan`, 2 cửa vào, `note_ai_manual_override`, chống ping-pong 2 lần/cạnh, khuôn notice chung |
| Bấm lại nút bật/tắt làm huỷ lựa chọn đã có | Kiểm `effect_done` trước khi bấm: tác dụng `state` đã có thì bỏ qua cạnh |
| Sổ nút ghi sai tác dụng (lần ghi bị popup chen) làm AI tự tin bấm nhầm | Chỉ ghi khi trùng 2 lần và không có `overlay`; chỉ nói tác dụng, không nói an toàn; trái ngược 2 lần thì xoá |
| Lưu ý `app_notes` bị lỗi thời khi app cập nhật giao diện | Gắn `node_id` + `app_version`; đổi `versionName` tự hạ `auto` sang `stale`, lệch bố cục tự không nạp và dọn sau `max_miss = 10`; bị thực tế phủ định (`completed` ngược lại) 2 lần thì tự xoá; luôn chỉ là gợi ý mềm dưới `USER RULES` |
| Model *Uncensored* không tự từ chối thao tác cam kết | Mọi chốt chặn ở code (`commitment_stop`, `safety_judge`, `user_rules`); kiểm thử lại `safety_judge` với các ca cam kết đã gặp trên chính model này |
| Chưa có `data_card` trên `elements` ở thời điểm làm Bước 1 | Triển khai đồng bộ Bước 1 của `docs/KE_HOACH_DANH_SACH_LUA_CHON_SVG.md` trước khi chốt ngưỡng vân tay |
