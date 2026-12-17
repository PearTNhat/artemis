# LUỒNG ĐIỀU KHIỂN THIẾT BỊ: ĐIỆN THOẠI → AI → ĐIỆN THOẠI

> **Mục đích:** Mô tả chi tiết vòng lặp *Quan sát → Đóng gói prompt → AI quyết định → Dịch lệnh → Thực thi → Quan sát lại* của ARTEMIS, để theo dõi và tối ưu.
>
> **Quy tắc bảo trì:** Mỗi khi thay đổi bất kỳ file nào trong mục [Bản đồ file](#9-bản-đồ-file-cần-cập-nhật-docs-khi-sửa) thì **bắt buộc** cập nhật tài liệu này và ghi vào [Nhật ký thay đổi](#10-nhật-ký-thay-đổi-luồng) ở cuối.
>
> Cập nhật lần cuối: 2026-11-19 (commit gốc `9f6866c`).
>
> Tham chiếu `file:line` có thể lệch vài dòng sau khi sửa code — tìm theo tên hàm.

---

## 0. Tổng quan một màn hình

```
┌──────────────┐  /snapshot (HTTP qua adb forward)   ┌─────────────────────────┐
│  ĐIỆN THOẠI  │ ──────────────────────────────────▶ │ AccessibilityClient     │
│  Accessibility│   XML + screenshot cùng 1 thời điểm│ (fallback: UIAutomator2)│
│  Helper APK  │                                     └───────────┬─────────────┘
└──────▲───────┘                                                 │ ScreenData
       │                                                         ▼
       │ adb shell input tap/swipe            ┌───────────────────────────────────┐
       │ (hoặc RPC helper: type/clear/global) │ Perception / observe()            │
       │                                      │  • (OCR tuỳ chọn) + fuse vào XML   │
┌──────┴───────┐                              │  • lưu ảnh vào DataEngine          │
│ AdbActuator  │◀── MCP in-process ──┐        └───────────────┬───────────────────┘
│ (FastMCP)    │   ActionSession     │                        ▼
└──────────────┘                     │        ┌───────────────────────────────────┐
                                     │        │ format_minimal_list_with_elements │
                       ┌─────────────┴─────┐  │  → "[1] Text: 'OK' | Bounds:..."   │
                       │ Validator (Pro) / │  └───────────────┬───────────────────┘
                       │ McpActionExecutor │                  ▼
                       │ (Flash)           │  ┌───────────────────────────────────┐
                       │  • Safety Net     │  │ Prompt = System(S) + History(F+A) │
                       │  • Guards         │  │   + Tail: ảnh JPEG b64 + list UI   │
                       └─────────▲─────────┘  │   + plan + incident + notices      │
                                 │            └───────────────┬───────────────────┘
                                 │ action dict                ▼
                       ┌─────────┴─────────┐  ┌───────────────────────────────────┐
                       │ Dịch tool_call →  │◀─│ LLM (bind_tools) → tool_calls      │
                       │ index→pixel,      │  │ click(target=3) / click([500,820]) │
                       │ 0-1000 → pixel    │  └───────────────────────────────────┘
                       └───────────────────┘
```

Có **2 chế độ chạy** dùng chung tầng thiết bị (Mục 1, 2, 6) nhưng khác tầng điều phối:

| | **Flash** | **Pro** |
|---|---|---|
| Điểm vào | `third_party/mobile_use/sdk/agent.py:562` → `FlashRunner.run()` | `agent.py:~620` → `get_graph(ctx).astream()` |
| Điều phối | Vòng lặp while đơn, 1 LLM | LangGraph: Planner → Perception → Operator → Validator → Summarizer → Convergence |
| Quan sát | Sau **mỗi action** (`observe()` trong executor) | Đầu **mỗi turn** (`perception_node`) |
| Thực thi | `McpActionExecutor` (`artemis/mcp/action_executor.py`) | `ValidatorNode` (`artemis/agents/validator/`) |
| Kiểm tra trước khi bấm | Guards (Anchor/Commitment/Ineffective-tap) | Safety Net XML → Pixel(LLM) + Guards ở actuator |
| Kết thúc | AI gọi `report_task_status` | `convergence_gate` đọc `task_plan` (tất cả `[x]`) → Checker |

---

## 1. Tầng 1 — Lấy dữ liệu từ điện thoại (Capture)

### 1.1. Chuỗi gọi

```
UnifiedMobileController.get_screen_data(skip_settling)   third_party/mobile_use/controllers/unified_controller.py:163
  └─ AdbDriver.get_screen_data(skip_settling)        artemis/drivers/android/adb_driver.py:127
       ├─ sleep 0.3s chỉ khi skip_settling=False (observe() của MCP đã tự settle → truyền True, observation.py `_capture`)
       └─ _ui_adb_client.get_screen_data()          = FallbackScreenClient
            └─ _call("get_screen_data")             artemis/clients/screen_client_factory.py:242
                 ├─ helper khả dụng? → AccessibilityClient.get_screen_data()   accessibility_client.py:346
                 │     └─ HTTP GET /snapshot?fields=xml (timeout 8s, header X-Artemis-Token)
                 │          • Android 11+: XML + screenshot_base64 chụp CÙNG thời điểm
                 │          • Android ≤10: chỉ XML, rồi bổ sung `adb exec-out screencap -p`
                 └─ lỗi → _degrade(): chuyển sang UIAutomator2 trong 30s rồi thử lại helper
```

### 1.2. Dữ liệu trả về (`UIAutomatorScreenData` → `ScreenDataResponse`)

| Trường | Nội dung |
|---|---|
| `base64` | Screenshot JPEG (helper) hoặc PNG (fallback `device.screenshot`) |
| `elements` | List dict phẳng do `parse_hierarchy_xml_to_elements` sinh: `text`, `content-desc`, `resource-id`, `class`, `bounds="[l,t][r,b]"`, `clickable`, `checked`, `enabled`, `focused`, `hint`, `error`, `package`... |
| `width`, `height` | Kích thước bitmap thật → ghi vào `ctx.device.device_width/height` |

Backend chọn bằng `ARTEMIS_HIERARCHY_BACKEND` = `auto` (helper → UIAutomator2) | `helper` | `uiautomator`.
Nếu điện thoại offline thì **không** fallback mà ném `DeviceOfflineError` ngay.

---

## 2. Tầng 2 — Xử lý quan sát (Perception / Observe)

### 2.1. Pro: `perception_node` — `artemis/graph/perception.py:118`

1. Cấp `step_id` mới nếu chưa có.
2. Đọc file `injected_instruction.json` (lệnh người dùng chèn giữa chừng) → nếu có, mở khoá các dòng check của plan.
3. **Settle:** nếu action trước là `wait_for_delay` hoặc là turn đầu → chụp ngay; ngược lại `sleep 0.4s` rồi chụp.
4. **OCR (tuỳ chọn, chỉ khi cấu hình key):** cắt status bar → `perform_ocr()` → map toạ độ về.
5. `fuse_ocr_with_xml(xml, ocr)` → gắn `ocr_elements` vào node XML (không có OCR thì giữ nguyên).
6. Lưu ảnh + XML + OCR vào DataEngine **ở background thread** (tên file = sha256 ảnh).
7. Trả về state: `latest_screenshot` (path), `latest_ui_hierarchy` (fused), `operator_raw_data` {screenshot_b64, xml, ocr, w, h}.

### 2.2. Flash: `observe()` — `artemis/mcp/observation.py:84`

Gọi qua MCP tool nội bộ `observe_screen` (`ActionSession.observe`). Giống trên nhưng:
- `settle_ms` do executor quyết định (`action_executor.py:199`): `manage_app` 1500ms, `press_key ENTER/SEARCH` 1000ms, còn lại 400ms.
- Tính thêm `scrollable` (`has_large_scrollable`: có container cuộn ≥25% màn hình) → hiển thị `[Scroll: ...]` cho AI.
- **OCR cục bộ ONNX** (`_local_ocr` → `artemis/utils/local_ocr.py`), cấu hình `agent.flash.ocr` trong `config/artemis.jsonc`:
  - `mode`: `off` (mặc định trong code) | `auto` (chỉ khi số node app có nhãn < `min_xml_labels`=5: game, canvas, WebView, XML trống) | `always` (mọi lần quan sát, đọc cả chữ trong banner/ảnh). Config dự án đang bật `auto`.
  - Pipeline: cắt status bar (node `com.android.systemui` gần đỉnh) → RapidOCR (detector PP-OCRv4) + recognizer **PaddleOCR `latin_PP-OCRv5_mobile_rec`** (Apache-2.0, ghim commit `89d3a50`, kiểm SHA-256, tải 1 lần vào `<app_dir>/models/ocr/`) → `use_cls=False`, 4 luồng → chạy trong `asyncio.to_thread`.
  - ~0.7–1 s/màn hình trên CPU laptop; cache 4 frame theo hash ảnh → guard look `persist=False` cùng frame tốn ~0 ms.
  - Ghép bằng `fuse_ocr_with_xml(..., xml_first=True)` trên **bản sao** XML (XML gốc lưu trace không đổi): node đã có `text` thì **XML thắng** (OCR không ghi đè); node chỉ có `content-desc` (vd banner `FEED_ADS_EXTERNAL`) nhận chữ OCR; dòng OCR **không nằm trong node nào** thành **node ảo** `ocr_virtual` (trước đây bị bỏ) → hiện `[n] OCR Text: '...'`.
  - Lỗi thiếu thư viện/model/ONNX crash → bỏ qua OCR, quan sát vẫn thành công.
  - Tiếng Việt: model Latin thiếu dấu hỏi/nặng/dấu chồng (xem `KE_HOACH_TOI_UU_ARTEMIS.md` 1.6); đổi `rec_model_path`/`rec_keys_path` để dùng model tiếng Việt.
- **Tấm đè (bottom sheet / dialog), chỉ list gọn, khi chưa chạy OCR ở trên** (`observation.py`, `find_overlay_hidden` → `verified_overlay_hidden` → `gap_fill_ocr` trong `visualization.py`): node bấm được phủ ≥30% màn hình, xuất hiện sau ≥2 node có nhãn **cùng package** nằm trong nó (bỏ node bao trùm = cha) → ứng viên. Chạy OCR (trừ khi `ocr.mode=off`); chỉ ẩn khi OCR **không đọc thấy** nhãn của ≥70% ứng viên tại đúng chỗ (cây UI không phải lúc nào cũng đúng thứ tự vẽ) — khi đó ẩn cả ứng viên không kiểm được (icon, nhãn 1 ký tự), list ghi 1 dòng `(a layer on top covers the screen below: N elements under it are not listed)`, rồi **lấp chỗ trống**: dòng OCR nằm ngoài mọi phần tử đã liệt kê → `[n] ocr "..."` (nút ghim đáy không có trong cây, vd "Confirm address"). Quét 1064 màn trace: 125 ứng viên, 94 xác nhận; ~0.7 s OCR chỉ trên các màn này.
- **Flash (list gọn) — gộp OCR kiểu "XML trước"** (`observation.py` `_flash_ocr_list` → `visualization.py` `merge_ocr_into_list`), từ 2026-11-25 thay cho `fuse_ocr_with_xml` ở Flash (Pro giữ đường cũ): list dựng từ cây XML; OCR toàn màn khi `ocr.mode=always` (mặc định Flash) hoặc `auto` + cây nghèo, bỏ qua với lượt nhìn tạm (`persist=False`). Mỗi dòng OCR (các từ cùng dòng được ghép trước): (1) chồng lên phần tử có nhãn (không phải panel > 25% màn) → bỏ, giữ chữ XML; (2) cùng chữ với phần tử có nhãn ở gần (≤ 3% chiều cao) → bỏ; (3) tâm nằm trong control không nhãn → thành nhãn của nó `[n] (button) ocr "..."` (gắn `text`, `ocr_label`); (4) còn lại → `[n] ocr "..."` (tối đa 25). Bỏ dòng < 2 ký tự chữ/số (sao đánh giá), score < 0.5, status bar. Kiểm tra tấm đè dùng lại cùng kết quả OCR. Đo offline 40 màn Grab: OCR ~0.78 s/màn; thêm ~6.3 dòng/màn (trước: 17, 42% trùng), gắn nhãn 9 control, list +25% ký tự; bắt được tiêu đề quán, "Order summary", tên món, "Place Order" vốn không có trong cây. Log: `stdout.log` dòng `OCR merge (...)`, `turns.jsonl` `obs[].ocr_added/ocr_labeled/ocr_dropped_dup/ocr_band_*`. Khi `ocr.recognizer="vietocr"` (mặc định trong config): `local_ocr.recognize_screenshot` chỉ tìm vùng chữ (dòng `unread`), VietOCR (`utils/viet_ocr.py`, ONNX) đọc dòng không bị loại ở bước (1) qua hook `refine` của `merge_ocr_into_list` (chạy trong `asyncio.to_thread`), dòng trên node bị nghi che (`local_ocr.read_unread(within=...)` trước `verified_overlay_hidden`) và dòng tại điểm bấm của chốt chặn cam kết; ~0.86 s/màn; prompt báo chữ `ocr` có thể sai chính tả/số nhưng toạ độ đúng; log `VietOCR: read N lines`, `obs[].ocr_read_s/ocr_read_lines`.
- **Dải đáy không có node, chỉ list gọn, khi không có tấm đè** (`observation.py:224`, `find_unlisted_bottom_band` → `gap_fill_ocr` trong `visualization.py:625`): từ đáy phần tử thấp nhất đã liệt kê đến 97% chiều cao (chừa thanh điều hướng), cao ≥ 4% màn hình và không phải nền trơn (độ lệch chuẩn xám ≥ 6) → OCR **chỉ dải đó** (`recognize_screenshot(region=...)`), thêm `[n] ocr "..."` (nút ghim đáy như "Place Order"/"Confirm address"). `gap_fill_ocr` gộp các từ cùng dòng bị detector tách ("Place"+"Order"). 40 màn trace Grab: kích hoạt 13, 0.3–0.8 s/màn.
- Gọi luôn `format_minimal_list_with_elements` và lưu ảnh **đồng bộ** vào DataEngine.
- **Cây UI gốc cho app workflow** (`_publish_raw_observation`, `observation.py`): mỗi lần chụp, cây gốc chưa định dạng (container, resource-id, cờ) được gắn lên `ctx.last_raw_observation = {elements, width, height, seq, ts}`; `seq` tăng mỗi lần → recorder / autopilot biết cây nào mới (2026-11-26).

### 2.3. Biến XML thành danh sách AI đọc được — `artemis/utils/visualization.py:368`

`format_minimal_list_with_elements(fused_xml, w, h)` trả `(text_list, elements, labels)`:

```
[1] Text: 'Wi-Fi' | Bounds: [42,180][958,230] | checked:true enabled:true
[2] Hint: 'Search settings' | Bounds: [60,90][940,130]
[3] OCR Text: 'Play' | Bounds: [400,800][600,850]
[4] Text: 'Password' | Bounds: [...] | Error: 'Too short'
```

Quy tắc lọc (quan trọng khi tối ưu):
- Chỉ đưa vào node **có text / content-desc / hint** và bounds hợp lệ trong màn hình. **Icon không có nhãn bị loại** → AI phải dùng toạ độ `[x,y]` nhìn từ ảnh.
- Bounds được **chuẩn hoá 0–1000** (độc lập độ phân giải).
- Bỏ trùng: cùng text và tâm cách nhau < 8px.
- Sau phần tử thứ 80 chỉ giữ phần tử tương tác; sau 100 bỏ hẳn phần tử không tương tác.
- Hiện trạng thái `checked/enabled` cho control checkable; `error` của accessibility.
- `_inject_mutual_occlusion_warnings` chèn cảnh báo khi các phần tử đè lên nhau (và đặt `occluded=True` trên element). **Bỏ qua cặp có node OCR ảo** (`ocr_virtual`): chữ đọc từ pixel luôn nằm trên phần tử vẽ ra nó, đó không phải bị che.
- `elements[i]["center"]` (pixel thật) được lưu vào `state.indexed_elements` để dịch `target=index` sau này.

**Dạng gọn (`compact=True`) — Flash khi `agent.flash.element_list = "compact"` (mặc định trong config dự án, 2026-11-20).** `FlashRunner.__init__` đặt `ctx.flash_compact_list = True`; `observe()` truyền `compact` vào formatter (Pro không đặt cờ → giữ dạng cũ). Cùng phần tử/chỉ số, khác:

```
[1] "Search" 100,100,600,130
[2] hint "Type a message" 100,900,700,940
[3] "Wi-Fi" 40,350,300,380 checked:true
[4] ocr "Play" 400,400,600,425
[5] "Ad" 372,395,406,410 (overlaps [4], may be occluded)
[6] (icon) 10,95,90,135          ← control không nhãn, chọn bằng index
```
- Bỏ node `com.android.systemui` nằm trọn trong dải status bar (đáy ≤ 6% chiều cao).
- Chỉ ghi `checked:` cho control checkable (hoặc đang checked) và `enabled:false`; bỏ `checked:false enabled:true` mặc định.
- **Control không nhãn** (`clickable`/`long-clickable`/`EditText`, không text/desc/hint) thêm cuối list dạng `(icon|button|input|toggle)`; bỏ container (> 5% màn hình — `EditText` > 15% —, hoặc chứa tâm phần tử đã liệt kê), mẩu < 12px, wrapper trùng tâm; control bọc control không nhãn khác → chỉ giữ control con; tối đa 40. Thêm **sau** bước cảnh báo che khuất của phần tử có nhãn (không tạo cờ mới cho chúng); riêng icon bị node vẽ sau trong cây (clickable hoặc có chữ, không phải con của nó) che ≥ 50% → ` (may be occluded)` + `occluded=True` (`_covered_by_later_layer`). Element có `is_icon=True`, `text=""`.
- Đo trên 3 màn `traces/`: 3201→1174, 5490→2033, 3481→1267 ký tự (~−63%, đã gồm dòng icon). Prompt `flash_runner.md` mô tả dạng tương ứng (biến `compact_list`).

---

## 3. Tầng 3 — Đóng gói thông điệp gửi AI (Prompt)

### 3.1. Cấu trúc prompt (transcript ledger, cả Flash và Pro)

Prompt = **S + F + A + tail** (`artemis/memory/transcript.py`, `OperatorNode._build_prompt_transcript` `operator.py:348`):

| Vùng | Nội dung | Tính chất |
|---|---|---|
| **S** (static) | System prompt: vai trò, luật, mô tả tool, grammar plan | Render **1 lần/phiên**, byte-stable → hưởng prompt cache |
| **F** (frozen) | Lịch sử khôi phục khi process restart; các "era" lịch sử đã nén (chunking L2/L3) | Bất biến |
| **A** (active) | Các turn gần đây (append-only): tail cũ + tool_calls + ToolMessage + kết quả Validator | Ảnh cũ bị **scrub** sau `image_scrub_depth` (mặc định 3) turn, list XML sau `xml_scrub_depth` (1) turn |
| **tail** | Quan sát hiện tại | Mới mỗi turn |

Nếu transcript tắt (`agent.memory.transcript.enabled=false`) → Pro dùng cách cũ 2-message (System chứa plan+history, Human chứa quan sát).

### 3.2. Nội dung tail mỗi turn (Pro) — thứ tự component

```
# CURRENT OBSERVATION [T+03:12]
--- Task plan ---              ← PlanRecitationPromptComponent (đọc notes/task_plan.md)
--- Execution Incident (OPEN) ← ExecutionIncidentPromptComponent (nếu action trước lỗi)
--- Current Screenshot ---     ← ObservationPromptComponent  (prompts.py:378)
<image_url data:image/jpeg;base64,...>
--- Visible UI Elements ---
[1] Text: ... (danh sách mục 2.3)
(ScreenshotSimilarity)         ← cảnh báo nếu màn hình gần như không đổi so với turn trước
(HistoricalStateHint)          ← "bạn đã từng ở trạng thái này ở step N"
(InjectedInstruction)          ← lệnh người dùng chèn giữa chừng
(BackgroundTasks)              ← tác vụ adb nền đang chạy/vừa xong
(Verification Findings)        ← phán quyết Checker/Planner
(ReasoningReminder)            ← nhắc khi turn trước không viết suy luận
(ToolLimitWarning)
```

Các block per-turn được đánh dấu **ephemeral** → bị xoá khỏi lịch sử khi rời cửa sổ gần đây.

Flash (`FlashRunner._build_tail`, `flash/runner.py:748`) có tail tương tự nhưng gọn hơn: header + `[Scroll: ...]` + ảnh + list UI + notices + guidance + cảnh báo turn cuối.

**Khối `--- USER RULES ---` (Flash, L-082).** Trước turn đầu, `FlashRunner._prepare_user_rules` cho model đọc riêng yêu cầu và viết lại thành PHẢI LÀM / KHÔNG ĐƯỢC LÀM / DỪNG KHI / `no_commitment` (`artemis/agents/flash/user_rules.py`); người dùng xác nhận hoặc sửa trên thẻ `kind="confirm_rules"`. Khối này (cộng các lời người dùng ghi trong lúc chạy: trả lời thẻ bằng lời, nhắn giữa chừng) được gắn **sau list UI ở mọi tail**, đánh dấu ephemeral nên không chồng trong lịch sử và không bị nén. `no_commitment` đặt `executor.forbid_commitment` → `McpActionExecutor._commitment_block_armed` (True: bật chặn cam kết; False đã xác nhận: tắt; None: đọc goal theo L-080). System prompt chỉ thêm 1 câu giải thích khối khi có rules (`has_user_rules`). Khi rules có MUST NOT và chặn cứng BẬT, tool bấm mang `rule_check` bắt buộc (L-083, `has_rule_check`); `FlashRunner._rule_check_tap` xử lý trước executor.

**Ảnh gửi AI ở Flash được thu nhỏ** (`shrink_for_model`, `artemis/utils/model_image.py`), cấu hình `agent.flash.model_image` (`max_side`, `jpeg_quality`; mặc định code `max_side=0` = giữ nguyên, config dự án `1280` / q75): cạnh dài ≤ `max_side`, resize Lanczos (không làm mờ), JPEG lại; ảnh đã nhỏ hơn giới hạn thì giữ nguyên byte. **Chỉ bản gửi AI** bị thu nhỏ — OCR, guard, so sánh màn hình, trace vẫn dùng ảnh gốc. Toạ độ 0–1000 nên không đổi gì phía dịch lệnh. Ảnh này cũng là ảnh nằm lại trong vùng A của transcript (tới khi bị scrub).

### 3.3. Tool khai báo cho AI

- **Pro Operator** (`operator.py:859`): device actions theo `OPERATOR_SHELL_ORDER` (`artemis/mcp/action_specs.py:815`) = `click, input_text, swipe, press_key, manage_app, wait_for_delay, long_press` (chỉ những action actuator hỗ trợ) + note tools (`save_note`, `update_note`, ...) + `ask_explorer`, `ask_diagnoser`, `run_adb_command`, `manage_task`, history tools, `analyze_task_output`, (`video_analyzer`).
- **Flash**: toàn bộ action trong manifest (`artemis/mcp/action_manifest.py:68`, gồm cả `click_sequence`, `wait_for_text`, `wait_for_screen_change`, `wait_until_gone`, ...) + `ask_explorer`, history tools, (`video_analyzer`), `report_task_status` — không có note tools. Danh sách ở `FlashRunner._get_tools` (`flash/runner.py:539`).
- Mô tả tool lấy từ 1 nguồn duy nhất: `artemis/mcp/action_specs.py` (manifest) → server MCP và prompt không lệch nhau.

### 3.4. Hình dạng tham số target mà AI trả về

- `target: 3` → index trong danh sách UI (an toàn nhất, có metadata để Safety Net kiểm tra).
- `target: [500, 820]` → toạ độ **chuẩn hoá 0–1000**, **bắt buộc** kèm `target_description`.
- `target_text: "..."` (Flash) → tìm phần tử theo text trên màn hình live (Anchor Guard).

---

## 4. Tầng 4 — Gọi AI và nhận lệnh

### 4.1. Pro: `OperatorNode._invoke_llm_loop` — `operator.py:474`

Vòng lặp tối đa `OPERATOR_MAX_TOOL_ITERATIONS` lần trong **một turn**:

1. `llm.bind_tools(tools)` → `acomplete()` (`artemis/services/llm.py:802`, có retry/pause/circuit-breaker).
2. Ghi token usage vào ledger (để ngưỡng nén context hoạt động).
3. Tách `tool_calls` thành:
   - **other_calls** (note, explorer, adb, history...) → chạy ngay, trả `ToolMessage`, **LLM được gọi lại** trong cùng turn.
   - **action_calls** (device action) → *turn-ending*.
4. Luật trộn:
   - Tool phụ lỗi → toàn bộ action bị huỷ, AI sửa lại.
   - Có tool "deferring" (cần đọc kết quả trước khi quyết) + action → action bị hoãn.
   - **Plan ledger gate:** action đơn lẻ mà plan không được cập nhật quá lâu → bị bật lại 1 lần.
   - Số action > `burst_cap` → từ chối cả loạt.
5. Mỗi action → `_translate_and_validate_tool` (Mục 5). OK → `ToolMessage("Action Recorded")`, lỗi → `ToolMessage(error)` và lặp lại.
6. Bất biến: **mỗi tool_call có đúng 1 ToolMessage** (AGENTS.md 2.6).

Kết quả: `state.structured_decisions` = JSON list action đã dịch.

### 4.2. Flash: `FlashRunner.run` — `flash/runner.py:3593`

Mỗi turn: commit turn trước vào ledger → đọc injected instruction → `_build_tail` (ảnh bắt buộc ở turn đầu và turn ngay sau khi người dùng trả lời `_force_image`) → `ledger.render([tail])` → `_invoke_model` → `_process_tool_calls` (thực thi ngay từng tool_call, quan sát sau mỗi action, ảnh mới thành tail turn sau). Khi `ask_user_choice` được gọi, runner ghi `pending_choice.json`, cập nhật `awaiting_user=True` (giữ `status="running"`), gửi SSE + thông báo MCP `needs_input` và chờ không giới hạn thời gian `choice_answer.json` trước khi ghi `ToolMessage` + `injected_instruction` và bước vào turn mới (lượt hỏi không tiêu tốn `max_turns` khi trả lời, `turns.jsonl` ghi riêng `user_wait_s`). Không gọi tool 5 turn liên tiếp → dừng `failed`. Kết thúc khi AI gọi `report_task_status`.

**App workflow (2026-11-26, cờ `agent.flash.workflow.mode` = off | record | replay, env `ARTEMIS_WORKFLOW_MODE`; mặc định off)** — `agents/flash/workflow_hook.py`:
- record: `_execute_and_record_action` lưu mỗi thao tác máy kèm cây gốc trước/sau (`ctx.last_raw_observation`; thao tác trong burst không có cây trước → bỏ). `run()` xong với `status="completed"` → `workflow/recorder.record_run` phân loại tất định (nav / slot / judgement / commitment_stop) và ghi `<app_dir>/workflows/<package>/*.json` (`workflow/store.py`, ghi nguyên tử + `.bak`).
- replay: đầu mỗi turn, **trước** `_build_tail`/`_invoke_model`, `maybe_autopilot` khớp màn hiện tại (vân tay bố cục `fingerprint.app_fingerprint`: chỉ node của app foreground, có/không thay vì số lượng, id không kèm vị trí) → chọn bước duy nhất chạy được → giải target trên cây sống (duy nhất, không bị che kể cả bởi cửa sổ khác như bàn phím, không chữ cam kết, mục danh sách chỉ khi danh sách có đúng 1 mục) → thực thi qua `_execute_and_record_action` (cùng executor + guard) → kiểm màn đích (node đích là khớp tốt nhất ≥ τ + neo resource-id/nhãn, gõ chữ kiểm bằng giá trị trong ô) poll 5 lần qua `observe(persist=False)`. Dừng → quan sát lại, `_force_image=True`, khối `[Autopilot] … Stopped: <lý do>` vào notices của tail (không tạo AIMessage/ToolMessage giả). Chỉ đi tiến trong 1 lần chạy (không làm lại bước đã chạy); quay về màn đã qua → nhắc 1 lần "đã làm rồi, màn cuộn được thì cuộn kiểm tra".
- Chọn workflow: `workflow/selector.py`, 1 lần gọi LLM chỉ-chữ / package; giá trị slot phải có nguyên văn trong goal.

---

## 5. Tầng 5 — Dịch lệnh AI thành lệnh thiết bị

### 5.1. Pro: `_translate_and_validate_tool_inner` — `operator.py:1087`

| Tool AI | Action nội bộ | Ghi chú |
|---|---|---|
| `click(target, times, delay_ms)` | `tap` | `coordinates` (pixel) + `normalized_coordinates` (0–1000) + metadata `target_text/bounds/resource_id/class` |
| `long_press` | `long_press_on` | `duration` |
| `input_text(text, target, clear_exist)` | `focus_and_input_text` | |
| `swipe`, `press_key`, `manage_app`, `wait_for_delay` | tương ứng | |

Index → `indexed_elements[i-1].center`; toạ độ chuẩn hoá → `x = nx * width / 1000`.

### 5.2. Validator → MCP — `artemis/agents/validator/action_execution.py:67`

`to_canonical_call(action_item)` (`artemis/mcp/action_names.py:74`) đổi verb nội bộ sang tên tool chuẩn (`tap` → `click`, ...) với toạ độ chuẩn hoá → `ActionSession.call(name, args)`.

### 5.3. Flash: `McpActionExecutor._execute_device_action` — `action_executor.py:269`

Dịch trực tiếp tool_call của AI (`_translate`, `_resolve_target`, `_resolve_index`, `_resolve_target_text`) → `session.call()`.

---

## 6. Tầng 6 — Thực thi trên điện thoại

```
ActionSession.call(name, args)              artemis/mcp/action_session.py:168
  └─ hàng đợi → 1 owner task duy nhất (tuần tự hoá mọi lệnh thiết bị, không bao giờ cancel giữa chừng)
       └─ FastMCP in-memory server          artemis/mcp/action_server.py:120
            ├─ ScreenEffectTracker ghi nhận "đã có action" (cho wait_for_screen_change after=my_action)
            └─ AdbActuator.<action>()        artemis/mcp/actuators/adb.py
                 ├─ _to_px: 0–1000 → pixel theo ctx.device
                 └─ controller.tap_at → AdbDriver.tap → `adb shell input tap x y`   adb_driver.py:239
                    swipe → `input swipe x1 y1 x2 y2 dur`; long press = swipe tại chỗ ≥500ms
                    swipe có `hold_ms` (thăm dò form) → `_drag_without_fling`: `input motionevent` DOWN/MOVE/dừng/UP, không quán tính (L-167)
                    nhập text → focus: đọc cây UI (không chụp ảnh) rồi chờ ô nhập được focus (poll 0.15s, tối đa 1.0s, adb.py `_wait_for_focused_input`);
                    driver xoá bằng helper `clear_text` (key event chỉ khi helper hỏng) + dán qua clipboard, kiểm tra ngay rồi tối đa 0.35s (adb_driver.py `input_text`)
                    back/home/recents → RPC helper `global`
                    phím khác → `adb shell input keyevent KEYCODE_*`
```

Kết quả: `ActionResult{ok, message, ...}` có cấu trúc — **không** parse chuỗi.

---

## 7. Tầng 7 — Kiểm soát an toàn & phản hồi

### 7.1. Pro: Validator — `artemis/agents/validator/execution_loop.py:362`

Với mỗi action trong `structured_decisions`:

1. **1 action (vetted)** → **Safety Net** `_run_precondition_gate` (`execution_loop.py:76`):
   - Có metadata index → **XML check** (`precondition_xml.py`): lấy hierarchy **live** (`session.ui_hierarchy`) → chấm điểm text/bounds/id → phần tử dịch chuyển thì sửa toạ độ; bị che/biến mất thì chặn.
   - Không có metadata (toạ độ thuần, OCR, Explorer) hoặc XML bypass → **Pixel check** (`precondition_pixel.py`) = **1 lần gọi LLM vision** so ảnh lúc quyết định vs ảnh live.
2. **Nhiều action (burst)** → bỏ Safety Net, bắn liên tục, mỗi action 1 lần (cho UI thoáng qua).
3. Thực thi, retry tối đa 2 lần (vetted; `launch_app` 1 lần). "Dispatched" chỉ nghĩa là thiết bị nhận lệnh — **không** kiểm hiệu ứng.
4. Lỗi → chụp ảnh lỗi → mở **Execution Incident** (lưu trong state, hiện ở tail turn sau tới khi có action thành công) → bỏ qua các action còn lại.
5. Ghi report vào DataEngine (`update_step_execution_result`).

Sau Validator → **Summarizer** (tóm tắt ảnh step chạy nền) → **Convergence gate** → lại **Perception** (Mục 2.1).

### 7.2. Flash: Guards trong executor — `action_executor.py:269+`

- **Commitment Guard:** chặn `target_text` trỏ vào nút cam kết (thanh toán, xác nhận...) trên màn hình chưa thấy.
- **Anchor Guard:** `target_text` → `observe(settle_ms=0, persist=False)` → không thấy / thấy nhiều (Ambiguity) / bị che (Occlusion) thì chặn.
- **Ineffective-tap memory** (`_ineffective_taps`): bấm cùng vùng trên cùng signature màn hình mà không đổi gì → chặn lặp.
- **Morphed-commitment guard** trong burst.
- Sau action OK → `observe(settle_ms)`; nếu màn hình chưa đổi thì thử lại với 800–1000ms → báo `(no visible change)` hoặc `(no visible change; element error: '...')`.
- Burst safety (AGENTS.md 2.4): sau bước chờ hoặc `target_text`, các action dùng index/toạ độ cũ bị dừng (`_has_stale_screen_target`, `runner.py:161`).
- **Hỏi người dùng chọn (`artemis/agents/flash/user_choice.py`):** công tắc `ask_on_choice` / `ask_when_stuck` đọc nóng từ `user_choice_mode.json`; khi `stuck + auto` bật chế độ thử có kiểm soát (`_try_budget = 2 × len(options)`); `_no_progress_turns` đếm cả thao tác quay lại (`back`) bất kể màn hình đổi hay không và nhắc AI gọi `ask_user_choice(kind="stuck")` sau 2 lượt không tiến triển (bỏ qua lượt wait/helper).

### 7.3. Pro: điều kiện kết thúc — `convergence_gate` (`graph.py:898`)

- `assert_halt` → settlement.
- Plan rỗng hoặc mọi milestone `[x]` (trừ `[Loop:continuous]` chưa có lệnh dừng) → `exit_settlement` (Checker review) hoặc `END`.
- Ngược lại → `continue` → Perception.

---

## 8. Ngân sách thời gian 1 turn & điểm tối ưu

### 8.1. Phân rã thời gian (Pro, 1 action đơn)

| Bước | Chi phí ước lượng | Nguồn |
|---|---|---|
| Perception settle | 0.4s (cố định) | `perception.py` |
| Driver settle | 0.3s — **đã bỏ ở đường observe của MCP (Flash)** (O1); Pro `perception.py` vẫn cộng dồn | `adb_driver.py:129` |
| `/snapshot` helper | ~100–500ms; fallback UIAutomator2 chậm hơn nhiều | `accessibility_client.py:302` |
| OCR (nếu bật) | 1 HTTP call ngoài | `perception.py` |
| **LLM Operator** | phần lớn thời gian (vài s – chục s); có thể lặp nhiều lần nếu gọi tool phụ | `operator.py:474` |
| Safety Net XML | +1 lần dump hierarchy live | `precondition_xml.py:114` |
| Safety Net Pixel | **+1 lần gọi LLM vision** (khi target là toạ độ/OCR hoặc XML fail) | `precondition_pixel.py` |
| `adb shell input tap` | ~100–300ms (spawn shell) | `adb_driver.py:239` |
| Checker/Planner | chỉ khi có checkpoint / sửa milestone | `graph.py` |

Đo thực tế: `self._turn_timing` (Flash: `prep_s`, `llm_s`, `observe_s`, `action_s`) và `artemis/utils/timing_report.py`.

### 8.2. Cơ hội tối ưu đã quan sát được trong code (chưa sửa)

> [!IMPORTANT]
> **Hướng đi (2026-11-19): chỉ tối ưu Flash, sau đó gộp Pro vào Flash** — xem `KE_HOACH_TOI_UU_ARTEMIS.md` Mục 0.1.
> - **Làm (Flash + tầng thiết bị dùng chung):** O1, O2, O3, O5, O6, O8.
> - **Không làm (chỉ thuộc Pro):** O4, O7 — Pro chỉ sửa lỗi, không tối ưu thêm.

| # | Vấn đề | Vị trí | Hướng tối ưu |
|---|---|---|---|
| O1 | ✅ Xong (đường observe MCP/Flash, 2026-11-20; Pro `perception.py` chưa đổi). **Settle cộng dồn:** perception/observe sleep 0.4s rồi `AdbDriver.get_screen_data()` sleep thêm 0.3s (controller không truyền `skip_settling`). Ngay cả nhánh "skip settling" vẫn mất 0.3s. | `unified_controller.py:165`, `adb_driver.py:129` | Truyền `skip_settling=True` từ controller vì tầng trên đã tự settle → tiết kiệm 0.3s/lần chụp. |
| O2 | **Gọi đồng bộ trong async:** `self._ui_adb_client.get_screen_data()` (HTTP timeout 8s) chạy trực tiếp trong coroutine → chặn event loop (ảnh hưởng video recording, background task, MCP owner loop). | `adb_driver.py:141` | Bọc `asyncio.to_thread(...)`. |
| ~~O3~~ | ✅ **Flash xong 2026-11-20** (dạng gọn, mục 2.3: `[n] (icon) l,t,r,b`). Pro không làm. Cũ: **Icon không nhãn bị loại khỏi list** → AI phải dùng toạ độ → Pro luôn đi Pixel Safety Net (thêm 1 LLM call). | `visualization.py:363` | Đưa thêm phần tử `clickable=true` không text với nhãn tổng quát (`[n] Icon: <class/resource-id> | Bounds`) để AI chọn bằng index. |
| O4 | **Safety Net XML dump hierarchy lần nữa** ngay sau perception (thường chỉ cách vài giây). | `precondition_xml.py:114` | Có thể dùng hash nhanh/hoặc bỏ qua khi thời gian từ perception < ngưỡng và action không có hiệu ứng ngoài. Cần đo trước. |
| O5 | **Tap qua `adb shell input`** (spawn process mỗi lần) trong khi helper đã có RPC `tap`/`swipe`. | `adb_driver.py:239`, `accessibility_client.py:413` | Ưu tiên RPC helper (đã có kết nối HTTP), fallback adb shell. |
| O6 | **Flash lưu ảnh đồng bộ** (`get_or_create_image`: sha256 + ghi đĩa) trong `observe()`, Pro thì chạy nền. | `observation.py:135` | Offload `asyncio.to_thread` như Pro. |
| O7 | **Pro Operator không có `wait_for_text/screen_change/until_gone`** trong `OPERATOR_SHELL_ORDER`, trái với nguyên tắc 2.1 của AGENTS.md → Pro phải dùng `wait_for_delay` cố định. | `action_specs.py:815` | Cân nhắc thêm các tool chờ có điều kiện vào shell Operator (cần cập nhật `_translate_and_validate_tool_inner` + `to_canonical_call`). |
| ~~O8~~ | ✅ **Flash xong 2026-11-20** (`agent.flash.model_image`, mục 3.2). Còn lại: đo `prompt_tokens` trước/sau trên task thật; scrub ảnh cũ sớm hơn. Pro không làm. | Flash: `FlashRunner._build_tail` (`flash/runner.py:748`) | — |

> Khi xử lý một mục ở trên: chuyển nó sang Nhật ký (Mục 10), ghi số liệu trước/sau vào `KE_HOACH_TOI_UU_ARTEMIS.md`.

---

## 9. Bản đồ file (cần cập nhật docs khi sửa)

| Tầng | File chính |
|---|---|
| Điểm vào | `third_party/mobile_use/sdk/agent.py` |
| Capture | `artemis/clients/accessibility_client.py`, `artemis/clients/screen_client_factory.py`, `artemis/drivers/android/adb_driver.py`, `third_party/mobile_use/controllers/unified_controller.py`, `artemis/runtime/helper_manager.py` |
| Perception | `artemis/vision/svg_observation.py` (ảnh → SVG, đường duy nhất ở runtime), `artemis/vision/transient_message.py` (thông báo nổi: chờ tự tắt rồi chụp lại), `artemis/vision/overlay_banner.py` (thông báo trượt từ trên xuống: đánh dấu + vuốt ẩn), `artemis/vision/drag_handle.py` (thanh kéo bảng trượt → `data-kind="drag-handle"`, L-168), `artemis/graph/perception.py`, `artemis/mcp/observation.py`, `artemis/utils/ocr_xml_fusion.py`, `artemis/utils/local_ocr.py`, `artemis/utils/visualization.py` (`format_minimal_list_with_elements`) |
| Prompt | `artemis/agents/operator/prompts.py`, `artemis/agents/operator/operator.json`, `artemis/memory/transcript.py`, `artemis/memory/chunking.py`, `artemis/agents/flash/runner.py` (`_build_tail`), `artemis/agents/flash/form_memory.py` (`_form_choice_reminder`), `artemis/agents/flash/history_context.py` (Flash `frozen` history & `ScreenMemoryTracker`), `artemis/agents/flash/flash_runner.md` |
| Vòng lặp Flash | `artemis/agents/flash/runner.py` (`FlashRunner.run`, `_run_reactive_loop`, `_process_tool_calls`, `_execute_and_record_action`) |
| Chốt vòng lặp (Flash) | `artemis/agents/flash/loop_guard.py` |
| App workflow (Flash) | `artemis/workflow/{fingerprint,matcher,targets,store,recorder,autopilot,selector,playbook}.py`, `artemis/agents/flash/workflow_hook.py`, `artemis/mcp/observation.py` (`_publish_raw_observation`) |
| Hỏi người dùng (Flash) | `artemis/agents/flash/{choice_handler,completion_evidence,dimmed_options,form_memory,form_probe,form_stitcher,scroll_anchor,tick_pixels,user_choice,user_rules}.py`, `apps/admin_console/routers/tasks.py`, `mcp_server/tools/task_manager.py`, `apps/showcase_ui/src/app/components/{user-choice-card,agent-stream}/*`, `apps/showcase_ui/src/app/utils/stream-aggregator.util.ts` |
| LLM | `artemis/services/llm.py`, `artemis/config/model_routing.py`, `artemis/llm/router.py` (`media_resolution`, `max_tokens`) |
| Đo đạc | `artemis/utils/turn_log.py` (`turns.jsonl`, tự động bật theo `ARTEMIS_DEBUG_AI_IO`), `artemis/utils/ai_io_logger.py`, `scripts/probe_prefix_cache.py` |
| Dịch lệnh | `artemis/agents/operator/operator.py`, `artemis/mcp/action_names.py`, `artemis/mcp/action_specs.py`, `artemis/mcp/action_manifest.py`, `artemis/mcp/action_executor.py`, `artemis/utils/coordinates.py`, `artemis/vision/svg_swipe.py` (vuốt né bàn phím/thanh ghim ở SVG), `artemis/vision/caret.py` (ô có con trỏ → `data-state="focused"`), `artemis/vision/typing_check.py` (chữ đã vào ô: so ảnh trước/sau) |
| Thực thi | `artemis/mcp/action_session.py`, `artemis/mcp/action_server.py`, `artemis/mcp/actuators/adb.py`, `artemis/mcp/screen_effect.py` |
| An toàn | `artemis/agents/validator/*`, `artemis/mcp/{tap_safety_judge,commitment_gate}.py`, `artemis/agents/flash/{commitment_gate,tap_guards,form_memory}.py`, guards trong `artemis/mcp/action_executor.py` |
| Đồ thị Pro | `artemis/graph/graph.py`, `artemis/graph/checkpoints.py` |

---

## 10. Nhật ký thay đổi luồng

| Ngày | Thay đổi | File | Ảnh hưởng tới luồng |
|---|---|---|---|
| 2026-11-19 | Tạo tài liệu từ code tại commit `9f6866c` | — | Baseline |
| 2026-11-19 | Áp dụng PR upstream #193, #217, #219, #221 | `visualization.py`, `runner.py`, `flash_runner.md`, `prompts.py`, `checker.py`, `agent.py` | Bổ sung trạng thái `[checkable]`/`[checked]`/`[disabled]` vào UI list; ngắt vòng lặp silent turns ở Flash runner; chuyển prompt reasoning sang progress notes tránh từ chối trên Claude 5.x; cách ly final reviews trước đó trong Checker. |
| 2026-11-20 | Thêm cơ chế toggle debug AI I/O (`ARTEMIS_DEBUG_AI_IO`) | `ai_io_logger.py`, `runner.py`, `operator.py`, `constants.py`, `.env` | Cho phép bật/tắt in log trực quan 3 chặng: (1) Output Android (UI list, screen size) -> (2) Input AI (Prompt/messages đã rút gọn base64) -> (3) Output AI (Thinking & Tool calls). |
| 2026-11-20 | Thu nhỏ ảnh gửi AI ở Flash (O8): `agent.flash.model_image` (`max_side` 1280, q75 trong config dự án) | `model_image.py` (mới), `flash/runner.py`, `config/agent.py`, `config/artemis.jsonc` | Tầng 3 (Flash): ảnh trong tail ~76 KB thay ~203 KB (−63%); OCR/guard/trace vẫn dùng ảnh gốc; toạ độ không đổi. |
| 2026-11-20 | OCR cục bộ ONNX cho Flash (RapidOCR + PaddleOCR Latin v5), `agent.flash.ocr.mode` = off/auto/always; ghép `xml_first`; node OCR ảo; bỏ cảnh báo che khuất cho OCR ảo. Sửa thiếu `import time` trong `operator.py` (Pro crash từ commit `0f7693b`). | `local_ocr.py` (mới), `observation.py`, `ocr_xml_fusion.py`, `visualization.py`, `config/agent.py`, `config/artemis.jsonc`, `pyproject.toml`, `operator.py` | Tầng 2 (Flash): màn hình XML nghèo nay có `[n] OCR Text` kèm toạ độ → AI chọn bằng index thay vì đoán toạ độ; `target_text` tìm được chữ OCR. Pro không đổi hành vi (vẫn Google Vision khi có key). |
| 2026-11-20 | Thêm cơ chế toggle quay video màn hình (`ARTEMIS_VIDEO_RECORDING_ENABLED`) trên UI | `system.py`, `system.service.ts`, `home.component.html`, `.env` | Thêm nút Record ON/OFF trên UI cho phép bật/tắt quay video qua scrcpy, giúp giảm tải CPU/mạng và tăng tốc phản hồi khi không cần video. |
| 2026-11-20 | List phần tử dạng gọn cho Flash (`agent.flash.element_list="compact"`) + liệt kê control không nhãn (O3); prompt Flash: ghi chú 1–2 câu (~40 từ), milestone 1 dòng; `media_resolution`/`max_tokens` cấu hình được theo node (Gemini); preset Qwen ảnh 768 | `visualization.py`, `observation.py`, `flash/runner.py`, `flash_runner.md`, `config/agent.py`, `llm/router.py`, `services/llm.py`, `third_party/mobile_use/config/llm.py`, `config/artemis*.jsonc` | Tầng 2–3 (Flash): token list −36% (Gemini 1597→1024), nút "+"/back/icon có index thay vì đoán toạ độ; Qwen: prompt 2253→1297 token, prefill 14→7 s, vẫn 13/13. Pro không đổi (không đặt cờ). |
| 2026-11-20 | `media_resolution` của Gemini gửi **theo từng ảnh** (block `{"type":"image","base64",…,"media_resolution"}`) vì langchain-google-genai 4.3.4 bỏ qua tham số cấp model với Gemini 3; Flash đọc từ node `operator` (chỉ provider `google`). Thêm `turns.jsonl` (1 dòng JSON/turn: `llm_s`, token vào/cache/ra, cỡ list, từng tool call với điểm bấm 0–1000, `no_effect`, `action_s`, `observe_s`), tự động bật khi bật `ARTEMIS_DEBUG_AI_IO`; executor thêm `no_effect` vào metadata | `flash/runner.py` (`_image_block`, `_start_turn_record`, `_write_turn_record`), `utils/turn_log.py` (mới), `utils/ai_io_logger.py`, `mcp/action_executor.py` | Tầng 3 (Flash, Gemini): token ảnh 1081→267 khi `low`; provider khác giữ `image_url`. Đo đạc: phân tích điểm nghẽn từ `traces/<session>/turns.jsonl` thay vì lọc log. |
| 2026-11-20 | Sửa O3: ngưỡng icon 15%→5% (`EditText` 15%), wrapper → giữ control con, icon bị lớp vẽ sau che → `(may be occluded)`; bỏ gợi ý `media_resolution: low` khỏi preset Gemini | `utils/visualization.py` (`_unlabeled_controls`, `_covered_by_later_layer`), `config/artemis.gemini.jsonc` | Tầng 2 (Flash compact): banner/thẻ lớn không còn hiện là `(icon)`; không còn 2 index cho cùng một nút; AI thấy icon nằm dưới dialog. 36 màn hình thật: 0 cờ sai. |
| 2026-11-20 | Cắt chờ thừa phía thiết bị: (1) observe MCP không còn settle 0.3s lần hai trong driver (O1); (2) `input_text` kiểm focus bằng cây UI (không chụp ảnh), chờ focus bằng poll thay sleep 1.0s, để driver xoá bằng helper `clear_text` (1 RPC) thay chuỗi 4 lệnh `input keyevent`, kiểm chữ đã dán ngay thay sleep 0.35s; (3) Flash xả tóm tắt bước + capsule chunk tối đa `agent.flash.final_summary_wait_s` (3s) khi task xong thay 30s + 30s; (4) `ObserveResult.timings` + `observe_detail` → `turns.jsonl` (`obs`: settle/capture/ocr/list/persist) | `mcp/observation.py`, `mcp/action_executor.py`, `mcp/action_types.py`, `mcp/actuators/adb.py`, `drivers/android/adb_driver.py`, `third_party/.../unified_controller.py`, `agents/flash/runner.py`, `config/agent.py`, fixture `action_server_manifest.json` | Tầng 4–6: chụp sau thao tác trung vị 0.72→0.41–0.61s; `input_text` 2.6–3.2→1.8–2.5s; lượt cuối 18.7–30.3s→3.4–4.1s, không còn chờ 30s sau "Session ended". Không đổi prompt/AI. |
| 2026-11-20 | Phân chia log AI I/O theo từng session/đoạn chat: ghi riêng vào `traces/<session_id>/ai_io.log`, thêm banner phân cách phiên vào file tổng `logs/ai_io.log`, hỗ trợ API `/ai-io-log?session_id=...` | `ai_io_logger.py`, `runner.py`, `operator.py`, `system.py`, `test_ai_io_logger.py` | Dễ dàng debug riêng từng lượt chat/task độc lập; không bị lẫn lộn giữa các phiên. |
| 2026-11-23 | List gọn biết tấm đè + lấp chỗ trống OCR; control không nhãn dẹt (< 2.5% chiều cao, rộng ≥ 2× cao) ghi `(cut off: … scroll to see it whole)`; prompt Flash: không bịa dữ liệu cá nhân (vị trí → GPS / địa chỉ đã lưu, cho phép quyền vị trí) | `visualization.py` (`find_overlay_hidden`, `verified_overlay_hidden`, `gap_fill_ocr`, `_is_cut_off_strip`, tham số `hidden`), `observation.py` (`_gap_ocr`), `flash_runner.md` | Tầng 2 (Flash): phần tử bị tấm đè che không còn trong list (AI/Explorer không chọn được nút "Place Order" bên dưới), nút ghim đáy thiếu trong cây có index OCR. Grab đặt món (Gemini 3.5 Flash-Lite): bước Confirm address 15–20 → 8 lượt, cả task 38/43 → 29 lượt, 272/293 → 201 s; không còn bấm nhầm nút đổi thanh toán. |
| 2026-11-25 | OCR dải đáy chưa có node (nút ghim đáy) vào list gọn; gộp từ OCR cùng dòng; OCR theo vùng; bật `agent.flash.ocr.mode=auto` trong `config/artemis.jsonc` + `artemis.qwen.jsonc`; prompt Flash: `{{ goal }}` chuyển xuống cuối (mục 7. OBJECTIVE) để prefix cache dùng chung giữa các tác vụ, bỏ gợi ý `wait_for_delay` cho spinner (mâu thuẫn Rule 7) | `mcp/observation.py`, `utils/visualization.py` (`find_unlisted_bottom_band`, `_merge_ocr_words`), `utils/local_ocr.py` (`region`), `agents/flash/flash_runner.md`, `config/artemis*.jsonc` | Tầng 2 (Flash): nút đáy không có trong cây có index thay vì AI đoán toạ độ; +0.3–0.8 s chỉ trên màn có dải đáy trống. Tầng 3: prompt hệ thống giống nhau đến hết mục 6 giữa các tác vụ. |
| 2026-11-25 | Flash gộp OCR "XML trước" cho mọi màn (`merge_ocr_into_list`, `ocr.mode=always` trong config): chữ XML luôn thắng, OCR đặt nhãn cho control không nhãn và thêm chữ không phần tử nào phủ; lượt nhìn tạm bỏ OCR. Chốt chặn cam kết cho chạy thử (`ARTEMIS_BLOCK_COMMITMENT_TAPS`): từ chối mọi cú bấm (index / toạ độ / `click_sequence`) rơi vào nút đặt hàng / thanh toán, kiểm cây đã thấy + cây sống + OCR quanh điểm bấm, lỗi đọc màn → từ chối | `mcp/observation.py` (`_flash_ocr_list`), `utils/visualization.py` (`merge_ocr_into_list`), `mcp/action_executor.py` (`_guard_commitment_block`, `is_commitment_text`), `config/artemis*.jsonc`, `tests/conftest.py` | Tầng 2 (Flash): +~0.8 s/lần chụp, list +25%, ít phải đoán toạ độ. Tầng 7: bấm nút cam kết bị chặn bằng code khi bật cờ (chỉ dùng khi test trên tài khoản thật). |
| 2026-11-25 | OCR tiếng Việt cho Flash: VietOCR là bộ đọc chữ duy nhất (`ocr.recognizer="vietocr"` trong `config/artemis*.jsonc`); RapidOCR chỉ tìm vùng chữ, VietOCR chỉ đọc dòng XML không phủ / dòng dưới tấm đè nghi ngờ / dòng tại điểm bấm của chốt chặn; thiếu model → recognizer Paddle; prompt Flash báo chữ `ocr` có thể sai chính tả/số, toạ độ đúng, chữ XML chuẩn; model xuất bằng `scripts/export_vietocr_onnx.py` | `utils/viet_ocr.py` (mới), `utils/local_ocr.py` (`read_unread`, chế độ chỉ tìm vùng), `utils/visualization.py` (`merge_ocr_into_list(refine=)`, `_merge_ocr_words` giữ cờ `unread`), `mcp/observation.py`, `mcp/action_executor.py` (`_guard_commitment_block`), `config/agent.py` (`FlashOcrConfig.recognizer/vi_model_dir`), `agents/flash/flash_runner.md`, `scripts/export_vietocr_onnx.py` | Tầng 2 (Flash): chữ OCR bổ sung đúng dấu; 0.86 s/lần chụp (Paddle 0.80); số trong dòng `ocr` kém tin cậy hơn. Tầng 3: thêm 1 câu trong mô tả list. |
| 2026-11-25 | Hỏi người dùng chọn khi gặp phân vân hoặc bí đường cho Flash (`ask_user_choice`, `pick_item`/`stuck`): IPC file nguyên tử (`pending_choice.json`, `choice_answer.json`, `user_choice_mode.json`), SSE + endpoint `/api/tasks/choice*`, MCP `mobile_run_task`/`mobile_manage_task` (`answer_choice`, `set_choice_mode`, `needs_input`), Angular `UserChoiceCardComponent`, chế độ thử có kiểm soát `2N` cho `stuck + auto`, đếm `back` vào `_no_progress_turns` | `agents/flash/user_choice.py` (mới), `agents/flash/runner.py`, `agents/flash/flash_runner.md`, `config/agent.py`, `mcp/action_manifest.py`, `data_engine/engine.py`, `apps/admin_console/*`, `apps/showcase_ui/*`, `mcp_server/*`, `runtime/daemon_client.py` | Tầng 3–4 & tầng điều phối (Flash): dừng chờ không giới hạn trên tool `ask_user_choice`, giữ `status="running"` và lock PID, buộc gửi ảnh turn sau trả lời, lưu `injected_instruction` + `user_choice` vào transcript bền vững, hỗ trợ bật/tắt nóng qua UI/API/MCP/CLI. |
| 2026-11-26 | App workflow cho Flash: ghi luồng từ phiên `completed`, autopilot phát lại bước đã ghi có kiểm màn đích trước khi gọi AI (cờ `agent.flash.workflow.mode`, mặc định off); observe công bố cây UI gốc lên `ctx.last_raw_observation` | `workflow/*` (mới: targets, store, recorder, autopilot, selector; `fingerprint.app_fingerprint`, `matcher.is_matchable`), `agents/flash/workflow_hook.py` (mới), `agents/flash/runner.py`, `mcp/observation.py`, `config/agent.py` (`FlashWorkflowConfig`) | Tầng 4 (Flash): khi bật replay, đầu turn có thể chạy 0–15 thao tác không gọi LLM rồi bàn giao kèm notice + ảnh; tắt → không đổi luồng. Emulator Đồng hồ (Qwen3-VL 4B): thêm thành phố 9 lượt/98 s (off) → 3 lượt/46 s (replay). |
| 2026-11-26 | (1) Flash chờ UI đứng yên thay chờ cố định 400 ms: sau thao tác chụp nhanh liên tục (dHash), pha 1 chờ màn bắt đầu đổi so với trước thao tác (≤ 1 s, chỉ thao tác hay chuyển màn), pha 2 chờ 2 khung liền nhau lệch ≤ 2 bit (≤ 3 s), rồi observe(settle_ms=0); bỏ lần chụp lại 800 ms khi đã chờ đổi mà không đổi. (2) Chốt vòng lặp Flash: chữ ký = nội dung + trạng thái màn, thao tác, thao tác trước; lặp lần 2 → cảnh báo, lần 3 → dừng `failed`. (3) Workflow nhớ màn kết thúc (`end_nodes`); autopilot tới đó → báo AI việc đã xong, gọi `report_task_status`, không làm lại. (4) Prompt Flash: không thấy mục tiêu + màn cuộn được → cuộn tối đa 3 lần, màn không đổi = hết danh sách; autopilot tự cuộn tìm target tối đa 3 lần | `mcp/action_executor.py` (`_wait_screen_settled`), `agents/flash/loop_guard.py` (mới), `agents/flash/runner.py`, `agents/flash/flash_runner.md`, `workflow/{autopilot,recorder,store}.py`, `agents/flash/workflow_hook.py` | Tầng 6 (Flash): ảnh sau thao tác không còn chụp giữa chuyển cảnh; ~0.7–1.8 s/thao tác trên emulator (helper chụp ~0.4 s/khung). Tầng 4: phiên không còn lặp vô hạn — chạy lại offline trên 72 phiên trong DB: bắt 2/2 vòng lặp thật (dừng ở bước 13–14), 1/57 phiên thành công bị dừng (Lichess, bấm cùng nút đầu hàng 5 lần). Pro không đổi. |
| 2026-11-26 | LLM: lỗi server không parse được tool call của model (Ollama 500 "invalid character …") → `FailureCategory.MALFORMED_OUTPUT`, không thử lại / không Pause; Flash hỏi lại với notice `[System] Your previous reply could not be parsed…`, 3 lần liên tiếp → `failed`. Workflow: chặn chạy lại theo tập bước đã chạy (không theo thứ tự file) | `llm/reliability.py`, `agents/flash/runner.py`, `workflow/autopilot.py` | Tầng 4 (Flash): không còn treo ở "Paused" khi model 4B sinh JSON hỏng; prompt hỏi lại khác prompt cũ. |
| 2026-11-27 | App workflow v6 (W0–W4) + sửa L-021..L-026: đo offline giả lập `gt.post` khi bấm lệch (`scripts/workflow_replay_eval.py`); `nav` cần ≥ 2 lần chạy độc lập trong workflow có cam kết/lựa chọn (`provisional` → `active`, `stats.seen`); playbook từ Turn 1 (`W1`); chọn workflow khung tĩnh + `index.json` (`W2`); lọc tên app từ `manage_app`/icon Launcher/`package_cache` + `RecyclerView` kể cả `scrollable=False` (`W3`); hỏi HOME launcher qua `cmd package resolve-activity` cache mỗi thiết bị (`W4`); `safe_swipe_in_norm` tránh FAB/bàn phím cho cả Flash `swipe` lẫn autopilot; gắn nhãn UI Web cho phiên & từng bước autopilot không gọi AI | `workflow/*`, `agents/flash/{workflow_hook,loop_guard,runner}.py`, `utils/{coordinates,timing_report}.py`, `mcp/action_executor.py`, `scripts/workflow_replay_eval.py`, `apps/showcase_ui/*` | Tầng 4, Tầng 6 & UI (Flash): chặn bấm nhầm bước phụ thuộc trạng thái 1 lần (`Make another`); `swipe` hướng tránh nút nổi/bàn phím; 0 LLM calls chọn workflow & launch từ Launcher; W0 trên 35 phiên `Undet=0`; UI đánh dấu rõ bước/phiên chạy workflow không gọi AI; mặc định vẫn `off`. |
| 2026-11-27 | Độ bền & chính xác workflow (L-043..L-047): (1) L-043 tự ẩn bàn phím bằng `BACK` 1 lần + tìm lại `EditText` theo `resource_id` duy nhất / `hint`, đặt `has_waited=True` cho chuỗi burst và ghi `wf_pre` sau `BACK`; (2) L-044 bỏ qua `EditText` khi tự kiểm L-039 và không kết thúc L-042 khi form chưa lưu; (3) L-045 so khớp đúng giá trị sau chuẩn hoá (`- ( ) .` + khoảng trắng) trong Autopilot và cảnh báo lệch trong Executor (`field now holds ...`); (4) L-046 lưu `app_version` (`dumpsys package`) hạ `nav` về `provisional` khi đổi phiên bản và dọn `Node` khi `miss_count > 10` (tính cả bước `autopilot`, giữ `start_nodes`/`end_nodes`); (5) L-047 hỗ trợ slot ghép `slot1+slot2` theo thứ tự yêu cầu ở cả recorder, autopilot và playbook | `utils/visualization.py`, `mcp/action_executor.py`, `agents/flash/{runner,workflow_hook}.py`, `workflow/{targets,store,recorder,autopilot,playbook}.py`, `tests/unit/workflow/test_l1_l4_fixes.py` | Tầng 4 & Tầng 6–7 (Flash): tránh sót ô dưới bàn phím và ghi đè tiền tố cũ (`+1...`); tự làm mới cạnh `nav` khi app cập nhật mà vẫn giữ bước `slot` và dọn đồ thị cũ; ô gộp họ tên không còn tụt về `judgement`. |
| 2026-11-27 | Can thiệp workflow theo prompt & ghi đè theo từng task (L-048) và siết L-049: khi prompt mới khác khung tĩnh sau khi che slot (`goal_deviation_summary`), `maybe_autopilot` dừng gửi danh sách bước + yêu cầu mới cho AI chọn `workflow_autopilot('proceed'|'manual')` hoặc tự bấm trực tiếp; hỗ trợ tham số `workflow` (`off|record|replay`) trên `mobile_run_task`, `--workflow` CLI và `/api/run`; L-049 giữ nguyên dấu tiếng Việt (NFC) khi so giá trị ô nhập và kiểm ô `password=true` theo độ dài chuỗi che | `workflow/{selector,fingerprint,targets,autopilot}.py`, `agents/flash/{workflow_hook,runner}.py`, `mcp/action_executor.py`, `mcp_server/*/task_runner.py`, `runtime/daemon_client.py`, `interfaces/cli/commands/run.py`, `apps/admin_console/*` | Tầng 4 & 7 (Flash): chặn autopilot chạy theo khuôn mẫu cũ khi prompt có lưu ý mới; tắt/đổi workflow riêng từng task; không báo lỗi giả ở ô mật khẩu và bắt được lỗi gõ rơi dấu tiếng Việt. |
| 2026-11-27 | Chống gõ nhầm vào nút & chặn bỏ qua giá trị lệch (L-050, L-051): `visualization.py` giữ `EditText` không nhãn dù chứa chữ nhãn tĩnh và hiển thị `(input field: "<nhãn gần nhất>")` từ XML/OCR; `action_executor.py` từ chối `input_text(target=i)` vào nút không phải ô nhập và chuyển kết quả gõ bị lệch giá trị thành `failed` (`status="error"`, vẫn kèm ảnh mới); `flash/runner.py` nhắc lại đúng 1 lần khi AI gọi `report_task_status(completed)` mà chưa sửa ô lệch | `utils/visualization.py`, `mcp/action_executor.py`, `agents/flash/{runner.py,flash_runner.md}`, `tests/unit/mcp/test_compact_element_list.py`, `tests/unit/workflow/test_l1_l4_fixes.py` | Tầng 2 & 7 (Flash): AI phân biệt được ô nhập không nhãn với nút bấm và không còn vô tình bấm nhầm hay lưu số dính tiền tố cũ (`+1...`) dù đã bị cảnh báo. |
| 2026-11-27 | Siết đúng phạm vi lỗi L-051 (L-055), gộp phím IME (L-053) & Set-of-Mark có chọn lọc (L-054): `targets.normalize_field_value` bỏ `,` phân cách nghìn với số thuần; `action_executor.py` chỉ trả `status="error"` khi dính nội dung có sẵn không do lần chạy gõ / rơi dấu / mật khẩu, chấp nhận gõ nối có chủ ý (`clear_exist=False`) và hạ xuống ghi chú mềm nếu `clear_exist=True` vẫn ra định dạng app (`+84...`, `100.000 đ`); `visualization.py` & `observation.py` in phần tử app trước, gộp phím IME chỉ giữ phím hành động có index và bỏ qua vùng phím khi gộp OCR; `draw_som_marks` (`som_image_v2`) vẽ `[index]` chỉ lên control không nhãn, ô nhập và dòng `ocr` (trừ bàn phím và nhãn XML) qua `flash.model_image.marks="unlabeled"` | `utils/visualization.py`, `workflow/targets.py`, `mcp/{observation,action_executor}.py`, `agents/flash/{runner.py,flash_runner.md}`, `config/{agent.py,artemis.jsonc}`, `tests/unit/workflow/test_l1_l4_fixes.py` | Tầng 2, 3 & 7 (Flash): tránh vòng lặp thất bại giả ở ô tiền/số điện thoại/nối chữ; danh sách UI gọn gàng ưu tiên phần tử app; ảnh gửi AI đánh số chính xác control mập mờ dưới `50 ms/màn`. |
| 2026-11-27 | Chặn ghi workflow sai (L-057), chặn báo xong khi thiếu dữ liệu (L-058) & bảng theo dõi giá trị đã gõ (L-059): `targets.extract_requested_literals` rút số ≥3 chữ số, chuỗi ngoặc kép, email; `recorder._unverified_run_outcome` bỏ qua ghi workflow khi thiếu giá trị yêu cầu hoặc gõ vào sai nhãn đối chiếu theo prompt; `FlashRunner._consume_missing_requested_literals` nhắc 1 lần trước `report_task_status(completed)` nếu literal yêu cầu chưa gõ và chưa thấy trên màn cuối; `_typed_progress_line` kèm trạng thái `Typed so far` / `Requested values` vào observation header khi có dữ liệu nhập | `workflow/{targets,recorder}.py`, `agents/flash/runner.py`, `tests/unit/workflow/test_l1_l4_fixes.py` | Tầng 4 & 7 (Flash): không cho workflow học lại quy trình sai (`Toan / Company=Le`, thiếu số); buộc model nhẹ hoàn tất hoặc giải trình phần thiếu; theo dõi trực tiếp chữ đã vào ô nào. |
| 2026-11-27 | Diff trước/sau khi vuốt & gợi ý mép cuộn (L-060): `action_executor.py` (`_apply_swipe_outcome_feedback`, `scroll_edge_state`) giải nghĩa chiều ngón tay ↔ chiều trôi trang kèm danh sách phần tử `New:` / `Hidden:` sau `swipe`; khi `swipe(direction=...)` không làm đổi màn thì ghi nhận mép `'top'`/`'bottom'` và báo đổi chiều ở cả kết quả lệnh lẫn dòng `[Scroll: ...]`. | `mcp/action_executor.py`, `agents/flash/runner.py`, `tests/unit/workflow/test_l1_l4_fixes.py` | Tầng 2 & 7 (Flash): model nhẹ không bị lộn chiều `up`/`down` và nhận biết ngay vừa chạm mép trên/dưới. |
| 2026-11-29 | Tối ưu Context & KV Prefix Cache cho Flash (P0–P3, P5): `history_context.py` (`PrefixStabilityTracker`, `ScreenMemoryTracker`, `draw_missed_tap_ring`, `compute_pixel_change_bbox`, `crop_changed_region_bytes`, `build_frozen_history_observation`, `enrich_tool_outcome`, `compact_frozen_history_if_needed`, `measure_system_and_tools_tokens`, `detect_situational_tail_hints`); `TranscriptLedger` thêm `frozen_history` + `stage_turn(..., history_observation=...)`; `FlashRunner` cấu hình `agent.flash.history` (mặc định `mode="frozen"`), đo prefix `messages[:turn_base]`, ghi `prefix_stable` + `prompt_tokens`/`completion_tokens` vào `ai_io.log` & `turns.jsonl`, công tắc tĩnh `include_recall_tools` & `situational_hints_in_tail` (chỉ thuộc tính UI); đầu dò `scripts/probe_prefix_cache.py` | `agents/flash/{history_context,runner}.py`, `agents/flash/flash_runner.md`, `memory/transcript.py`, `utils/ai_io_logger.py`, `config/{agent,__init__}.py`, `config/artemis*.jsonc`, `scripts/probe_prefix_cache.py`, `tests/unit/agents/flash/test_flash_frozen_history.py` | Tầng 3–4 (Flash): ở chế độ mặc định `"frozen"`, không gửi lại ảnh cũ, `S + H` nối đuôi ổn định tái sử dụng KV cache; bù tín hiệu thị giác v4 ở Tail (vòng rỗng bấm toạ độ hụt, vùng pixel đổi + crop ảnh trước khi XML giữ nguyên); nén tất định 0 LLM calls khi vượt budget; `"scrub"` giữ làm đối chứng và Pro giữ nguyên. |
| 2026-11-29 | Mở app chỉ chọn gói có activity LAUNCHER (L-064) & tên màn trong lịch sử `frozen` theo app tiền cảnh, bỏ nhãn nút (L-065): `third_party/mobile_use/controllers/platform_specific_commands_controller.py` (`list_launchable_packages`), `third_party/mobile_use/tools/mobile/launch_app.py` (`find_package`), `artemis/agents/flash/history_context.py` (`extract_screen_identity`) | `manage_app` không còn thử mở gói provider và ít gọi LLM phụ Hopper (không đè cache Ollama); dòng `# STEP n … screen:` trong lịch sử đúng tên/gói app khi bàn phím mở |
| 2026-11-30 | Kết quả thao tác & so màn (L-067…L-071): `runner._action_had_no_effect` (mọi cách viết "no visible change"); `action_executor._disabled_element_at` (báo phần tử `enabled:false` dưới điểm bấm); `_elements_signature` bỏ chữ OCR, thêm `enabled`; `observation._xml_lags_pixels` + chụp lại 1 lần khi cây trễ sau vuốt | Vuốt hỏng được đếm cho chống lặp/kẹt; model biết vì sao bấm không ăn; màn chỉ-OCR không còn "đổi" giả; bật/tắt điều kiện mở khoá không còn bị báo "không tác dụng"; list sau cuộn khớp ảnh |
| 2026-12-01 | Chặn trước khi bấm (L-072, L-075): `action_executor._check_disabled_target` (lần bấm đầu vào phần tử `enabled:false` không gửi, kèm gợi ý điều kiện theo cấu trúc `_unlock_condition_hints`), `_check_edge_peek_target` (dòng chỉ OCR ở mép đáy → yêu cầu cuộn); `execute` tự vuốt `up` khi `down` không chạy vì đang ở mép trên (L-073); `runner` giới hạn hỏi lặp cùng câu (L-074) | `artemis/mcp/action_executor.py`, `artemis/agents/flash/runner.py` | Thực thi: thêm 2 nhánh từ chối trước khi gửi action (ToolMessage lỗi, không chạm máy) và 1 vuốt bù; hỏi người dùng: lần hỏi lặp thứ 3 hiện lại thẻ cho người dùng |
| 2026-12-01 | Quy ước `swipe(direction)` đổi sang CUỘN (L-076): `direction` = phần trang muốn xem, quy đổi sang hướng ngón tay một chỗ `utils/coordinates.finger_direction_for_scroll` (Flash executor + Pro operator); câu kết quả "Scrolled …"; chặn lần cuộn đầu trên màn không cuộn được (`_check_scroll_on_fixed_screen`); `observation._xml_lags_pixels` coi một chữ lệch ≥10% là đủ để chụp lại (L-070) | `artemis/utils/coordinates.py`, `artemis/mcp/action_executor.py`, `artemis/agents/operator/operator.py`, `artemis/mcp/action_specs.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/flash_runner.md`, `artemis/utils/task_tree.py`, `artemis/mcp/observation.py` | Dịch lệnh: hướng model gửi bị đảo trước khi tính vector vuốt; mô tả tool đổi (fixture tái tạo); workflow ghi trước ngày này phát lại ngược chiều |
| 2026-12-01 | Điền form (L-077): chặn bấm lặp chỉ so cùng loại action; settle 900 ms khi bấm `EditText`; list compact đánh dấu `(input field)` cho ô đã có chữ; vuốt dọc dời lên trên bàn phím (`_keep_vertical_swipe_above_keyboard`); chặn cuộn trên màn cố định chỉ áp dụng cho launcher (intent HOME); L-058 bỏ phần trùng nằm trong giá trị yêu cầu khác | `artemis/mcp/action_executor.py`, `artemis/utils/visualization.py`, `artemis/agents/flash/runner.py` | Perception: dòng ô nhập có thêm nhãn; thực thi: toạ độ vuốt khi có bàn phím, thời gian chờ sau khi focus ô |
| 2026-12-01 | Báo hoàn thành (L-078): thêm nhắc một lần khi chuỗi trong ngoặc kép của yêu cầu không có trên màn hình và chưa gõ | `artemis/agents/flash/runner.py` | Kết thúc task: có thể thêm 1 lượt kiểm tra trước khi nhận `completed` |
| 2026-12-01 | Gõ chữ (L-079): `AndroidAdbDriver.input_text` xoá ô (`_clear_focused_field`) trước khi chuyển tầng gõ khi tầng trước đã gửi mà chưa xác nhận; chế độ nối thêm không gõ lại; `_clipboard_paste` trả True/False/None; thông báo lỗi gõ trung tính | `artemis/drivers/android/adb_driver.py`, `artemis/mcp/actuators/adb.py` | Ô ẩn chữ khỏi accessibility (React Native) không còn bị gõ lặp |
| 2026-12-01 | Ràng buộc người dùng (L-082): tách yêu cầu thành PHẢI LÀM / KHÔNG ĐƯỢC LÀM / DỪNG KHI trước turn đầu, người dùng xác nhận trên thẻ `confirm_rules`; khối `--- USER RULES ---` gắn vào mọi tail kèm lời người dùng ghi giữa chừng; `no_commitment` bật chặn cam kết (`_commitment_block_armed`), danh sách từ phủ định chỉ còn là dự phòng | `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/user_choice.py`, `artemis/agents/flash/flash_runner.md`, `artemis/mcp/action_executor.py`, `artemis/config/agent.py`, `apps/showcase_ui/.../user-choice-card.component.ts` | Đầu task: +1 lượt gọi model + 1 thẻ chờ người dùng; mỗi turn: tail thêm vài dòng rules |
| 2026-12-01 | Khai báo luật theo từng cú bấm (L-083): khi ràng buộc có MUST NOT và chặn cứng BẬT, tool bấm có `rule_check` bắt buộc; `_rule_check_tap` chặn `yes`, hỏi người dùng khi `unsure` (thẻ `confirm_tap`), ghi `rule_checks.jsonl`; rules được tách trước `_get_tools` | `artemis/agents/flash/runner.py`, `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/user_choice.py`, `artemis/agents/flash/flash_runner.md`, UI thẻ | Dịch lệnh: `rule_check` bị tách khỏi args trước executor; không thêm lượt gọi model |
| 2026-12-01 | Bấm lệch đích (L-084): `_mis_aimed_tap` chặn một lần cú bấm có mô tả nêu nhãn phần tử khác; tail thêm nhắc bàn phím đang mở và nhắc sau ≥3 lần cuộn liên tiếp; rules: `no_commitment` không có `must_not` → thêm luật chung | `artemis/agents/flash/runner.py`, `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/flash_runner.md` | Dịch lệnh: thêm 1 kiểm tra cục bộ trước executor; tail: tối đa 2 dòng nhắc mới |
| 2026-12-01 | Lọc UI (L-085): `_is_semantic_empty` giữ node `scrollable`, vùng cuộn không chữ (Compose) không còn bị xoá trước `has_large_scrollable` | `artemis/utils/ui_filter.py` | Perception: header `[Scroll: …]` báo đúng màn cuộn được; danh sách node lọc giữ thêm container cuộn |
| 2026-12-01 | Header cuộn (L-085 bổ sung): không còn khẳng định "fixed layout" từ cây UI; trung tính khi không thấy container, chỉ báo "không cuộn" sau một lần vuốt không đổi trên cùng màn; `_scroll_edge_hint` giữ cả khi `scrollable=False` | `artemis/agents/flash/runner.py`, `artemis/mcp/action_executor.py` | Prompt tail: dòng `[Scroll: …]` mới; model có thể thử vuốt 1 lần trên màn không khai báo container |
| 2026-12-01 | Từ chối cục bộ trả `ToolExecutionResult` (sửa crash `screenshot_bytes`); `_unseen_target_tap` chặn một lần cú bấm vào phần tử khác khi đích được mô tả không có trên màn (màn cuộn được/bàn phím mở) | `artemis/agents/flash/runner.py` | Dịch lệnh: lời từ chối giờ tới model nguyên văn |
| 2026-12-01 | Cắt gọn `flash_runner.md` (27.2 KB → 11.8 KB thô; bản render `frozen`/`compact` 24.5 KB → 10.5 KB, bỏ `press_key("ENTER")` ở Forms, In-Feed Ads viết theo hình thái UI); thêm `_unchanged_feedback_suffix` cho `press_key` (`ENTER`/`TAB`/`DPAD_DOWN` + mã số) khi `screen_unchanged` + `is_keyboard` (L-086); rút `action_had_no_effect` dùng chung (không phân biệt hoa thường) | `artemis/agents/flash/flash_runner.md`, `artemis/mcp/action_executor.py`, `artemis/mcp/screen_effect.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/workflow_hook.py` | Tầng 3–4 (Flash): giảm ~58% kích thước system prompt, sửa vòng lặp `ENTER` ngay lần đầu mà không gợi ý `BACK` khi bàn phím đóng; `FlashWorkflowHook` ghi nhận đúng bước `press_key` vô hiệu |
| 2026-12-02 | Thêm đối chiếu giá trị/đơn vị `checks: [{wanted, on_screen, match}]` khi gọi `report_task_status(completed)` với `MUST DO` (L-088): `verify_completion_checks` kiểm chữ `on_screen` có thật trên màn (XML + OCR + `[Typed so far]`), cấm `not_on_screen` với số/ngoặc kép, `match=='no'` chặn lần 1 và chuyển `failed` ở lần 2 | `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/flash_runner.md`, `tests/unit/agents/test_flash_user_rules.py` | Tầng 3–4 (Flash): chặn báo `completed` giả khi lệch giá trị/đơn vị (vd `3 phút` vs `00h 00m 03s`), 0 thêm lượt với task đúng |
| 2026-12-02 | Sửa L-089 (`82c523b8` + review): tách XML strict khỏi từng dòng `is_ocr` trong `verify_completion_checks` (`index` tùy chọn + confusable/fuzzy hẹp nhưng khóa số `≥ 3` chữ số, ranh giới số, và `_no_mismatched_ocr_digits` chặn chữ số thật lệch trên `SequenceMatcher.get_opcodes()`); Lớp B giữ cờ `_completion_mismatch_seen` suốt lần chạy + đọc `metadata["commitment_blocked"]` từ `_CommitmentBlockError` + đưa `verified` ra `final_report` / `mobile_manage_task`; ghi `normalized_sequence` cho `click_sequence`; siết `find_selectable_group` (`custom`) hết báo nhầm thẻ quán/nút `+` | `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/flash_runner.md`, `artemis/agents/flash/user_choice.py`, `artemis/mcp/action_executor.py`, `mcp_server/tools/task_manager.py` | Kiểm tra kết thúc: không ép `failed` oan khi OCR méo chữ (`o`/`l`), nhưng chặn chặt chữ số thật lệch (`1` vs `2`/`3`, `27.000` vs `27.0000`) & nói dối sau mismatch; Web UI nhận đủ toạ độ `click_sequence` để vẽ overlay; Perception: hết hint `form_options` giả |
| 2026-12-02 | Sửa L-090 (`cff3f998`): bỏ `_MAX_OCR_MERGE_LINES = 25` trong `merge_ocr_into_list` giữ đủ nút ghim đáy; `_mis_aimed_tap` tìm `best` trước cho cả phần tử không nhãn để chặn `[18]` mượn tên `"Review address"`; `_unseen_target_tap` dùng điều kiện cấu trúc thuần tuý (`keyboard_open` + `focused`/không có ô XML `editable`) thay cho regex (§2.7); `LoopGuard` phát hiện chu kỳ `A ↔ B` kể cả khi một màn có đồng hồ nhảy giây (`s2 == s0 or s3 == s1`); `flash_runner.md` mục 3 cho phép bấm `[x, y]` khi thấy nút ngoài list thay vì mượn index | `artemis/utils/visualization.py`, `artemis/agents/flash/runner.py`, `artemis/agents/flash/loop_guard.py`, `artemis/agents/flash/flash_runner.md`, `tests/unit/utils/test_overlay_gap_list.py`, `tests/unit/agents/test_flash_mis_aim.py`, `tests/unit/agents/test_flash_loop_guard.py` | Perception: đủ index OCR xuống tới đáy; prompt & dịch lệnh: cho bấm `[x, y]` khi thiếu index nhưng cấm mượn index khác; vòng lặp: bắt gọn `A ↔ B` dù có đồng hồ đếm ngược |
| 2026-12-02 | Sửa L-091 (`9420ce72`): `_mis_aimed_tap` thêm `_elements_share_row` (cho qua nút radio/checkbox cùng hàng với nhãn chữ, vẫn giữ chặn lệch hàng như `[14]` vs `[8]`) và so chữ bỏ khoảng trắng (`len >= 4`, như `Reviewaddress`); `parse_completion_checks` tự tách đuôi `[N]` ở `on_screen` sang `index` + cập nhật câu nhắc ở `flash_runner.md` & `user_rules.py` | `artemis/agents/flash/runner.py`, `artemis/agents/flash/user_rules.py`, `artemis/agents/flash/flash_runner.md`, `tests/unit/agents/test_flash_mis_aim.py`, `tests/unit/agents/test_flash_user_rules.py` | Giảm từ chối oan ~4–5 lượt trên màn option radio, OCR dính chữ và `checks` kết thúc |
| 2026-12-02 | Sửa L-092 (`9420ce72`, 3A): nâng cấp `ask_user_choice(kind='form_options')` theo nhóm (`group`, `group_rule`, `groups`), `extract_form_groups` thuần hình học (dọc + hàng chip ngang `S/M/L`, tách theo tiêu đề, giữ hàng cắt mép đáy & `+giá`), `infer_group_selection_mode` chỉ theo chữ số trong rule, `runner._collect_form_groups_across_scrolls` (tối đa 4 vuốt, 0-LLM), cho phép để trống nhóm không chọn, nhắc soi ảnh kiểm dấu tick (`checked=false` giả ở custom `View`), cập nhật `admin_console`, MCP `task_manager`, và Angular `user-choice-card` | `artemis/agents/flash/user_choice.py`, `artemis/agents/flash/runner.py`, `artemis/config/agent.py`, `apps/admin_console/routers/tasks.py`, `mcp_server/tools/task_manager.py`, `apps/showcase_ui/src/app/.../user-choice-card.component.ts` | Thẻ hỏi tách rõ từng nhóm + rule nguyên văn (kèm các nhóm ẩn dưới cuộn), trả lời theo nhóm và tránh bấm bỏ chọn nhầm nút custom |
| 2026-12-02 | Sửa sau review L-092: `_checkable_control_kind` chỉ tin `checked=="true"`/`checkable=="true"` (cây thật gắn `checked="false"` mọi node → mọi dòng chữ thành ô chọn); nhãn hàng ưu tiên chữ chứa đường giữa nút; chip ngang chỉ tính trong form; nhóm 1 lựa chọn có tiêu đề + luật giữ khi màn có nhóm khác; thăm dò nối hàng mất tiêu đề vào nhóm cuối, vuốt lên lại và báo model | `artemis/agents/flash/user_choice.py`, `artemis/agents/flash/runner.py`, `tests/unit/agents/test_flash_form_groups_real.py`, `tests/fixtures/flash_form_screens/` | Perception (Flash): hết nhóm rác và gợi ý `form_options` nhầm trên giỏ hàng/tìm kiếm; thẻ hỏi có đủ nhóm; màn hình về gần đầu form sau khi thăm dò |
| 2026-12-02 | Sửa L-093: `input_text` vào phần tử không phải ô nhập trên màn không có ô nhập nào → executor bấm nó một lần (qua chốt chặn cam kết), quan sát lại rồi gõ vào ô đang focus, hoặc gõ không target nếu chỉ thấy bàn phím; L-084 không so chữ cho `input_text` vào phần tử không phải ô nhập | `artemis/mcp/action_executor.py` (`_open_input_from_entry`), `artemis/agents/flash/runner.py` (`_unseen_target_tap`), `tests/unit/mcp/test_input_entry_tap.py` | Executor: "ô tìm kiếm giả" (TextView mở trang tìm kiếm) không còn tốn 2 lượt từ chối |
| 2026-12-02 | Sửa L-094 (đầy đủ): dòng OCR vẽ đè ở 22% đáy được đọc và gắn `ocr_overlaid=True` (không bị `icons` nuốt); `safe_swipe_in_norm` lấy ranh giới thanh ghim từ `ocr_overlaid` trừ đệm `max(40, 1.5*line_h)` (fallback 800); vuốt `scrollable=True` không đổi màn tự thử lại ở giữa container với `x` khác, vẫn không đổi thì báo trung tính + không gán `_scroll_edge_hint`; thu hẹp L-073 chỉ đảo chiều trên màn mới mở; thăm dò form so `_sig` và báo nếu `scrolled==0` | `artemis/workflow/targets.py` (`safe_swipe_in_norm`), `artemis/utils/visualization.py` (`merge_ocr_into_list`), `artemis/mcp/action_executor.py`, `artemis/agents/flash/runner.py`, `tests/unit/utils/test_pinned_bar_over_stale_rows.py` | Executor (swipe) + Perception: né được thanh ghim dày, thử lại ở giữa, hết khẳng định sai "at BOTTOM/TOP edge"; thăm dò `form_options` gom đủ nhóm |
| 2026-12-03 | Sửa L-095 (`149c1bbd`, `22cd5415`): hạ ngưỡng nút custom top-bar xuống `9%` + lọc chrome ghim đứng yên khi cuộn; thêm `max_span_norm` + `_form_probe_swipe_override` (`360/380`‰, tối đa 6 vuốt); gộp nhóm trùng tiêu đề khuyết rule & cụm đầu màn mất tiêu đề chỉ so với `accum[-1]` (giữ phần đuôi nhóm trùng tùy chọn, tránh tạo nhóm `""`); tách khoá gợi ý theo `(title_key, options)`; nhận diện thẻ món ghép nút `is_icon`/`is_hint` (kể cả `ocr_label`) + chữ OCR với lọc toolbar nhiều icon; chặn 1 lần bấm món chưa hỏi (`pick_item`) & dừng sớm khi thiếu nút cam kết thật (loại bottom nav `>= 3` tab, rộng `>= 28%`); Rule 6 ưu tiên `ask_user_choice`; UI hiển thị `Step N` & giữ nhóm trên thẻ lịch sử | `artemis/agents/flash/{user_choice.py,user_rules.py,runner.py,flash_runner.md}`, `artemis/utils/coordinates.py`, `artemis/mcp/action_executor.py`, `apps/showcase_ui/src/app/{utils/stream-aggregator.util.ts,components/agent-stream/*}`, `artemis/resources/showcase_ui/*` | Perception/Choice/Guard (Flash): bắt trúng thực đơn dùng chữ OCR trên dữ liệu thật, không nuốt/lẻ nhóm hay tự chọn, không bắt nhầm bottom nav/feed icon, gợi ý rõ tap lệch cột/overlay; UI giữ tiêu đề nhóm và luôn hiện `Step N` |
| 2026-12-03 | Bổ sung log chẩn đoán cho tự cuộn `form_probe`, chọn điểm vuốt & lớp chặn cục bộ; vá 7 nhóm lỗi từ phiên `b95ea0d0` (trùng `id` + kế thừa `required` cha-con + lọc option trùng tiêu đề; `click_sequence` trong `_ineffective_taps`; hậu kiểm lớp phủ OCR→XML; bộ nhớ `pick_item`/`form_options`; lọc ô nhập & bao khung thẻ ở `_mis_aimed_tap`; bỏ suy luận hàng cho nút có nhãn ở `_unasked_comparable_item_tap`) | `artemis/agents/flash/{runner.py,user_choice.py}`, `artemis/mcp/action_executor.py`, `artemis/utils/{ai_io_logger.py,coordinates.py,turn_log.py,visualization.py}`, `artemis/workflow/targets.py` | Perception/Choice/Executor/Debug (Flash): hết trùng `id` và mất nhóm bắt buộc con, không bị lách `_ineffective_taps` bằng `click_sequence`, nhớ món & lựa chọn form đã chọn, phân biệt ô tìm kiếm/nút `Basket`, và lưu trọn `probe.json`/`choice_merge.json`/`swipe_debug`/`guard` để debug |
| 2026-12-03 | Sửa L-097: bằng chứng tick `form_options` chỉ sau tap với nhãn đứng yên; chặn CTA/`completed` 1 lần cho mọi lựa chọn chưa xác nhận; xoá `_pending_form_selections` khi rời form (`_tap_in_bottom_band`/BACK + màn bị thay); hậu kiểm lớp phủ dùng bàn phím/ô nhập; `_match_custom_pick` chính xác/duy nhất; `_offered_pick_options` chỉ cộng dồn qua cuộn | `artemis/agents/flash/runner.py`, `tests/unit/agents/test_flash_user_choice.py` | Choice/Guard (Flash): hết tick giả khi cuộn, bắt được lựa chọn bị bỏ qua, không chặn oan ở màn sau form, không hiểu nhầm câu gõ tay |
| 2026-12-03 | Sửa L-098: ○ tap trượt vẽ cả cho tap index; nhớ hàng tap không tác dụng ở dải đáy màn cuộn và từ chối 1 lần tap lại cùng hàng (mọi index/x) kèm yêu cầu cuộn | `artemis/agents/flash/runner.py` (`_track_clipped_bottom_tap`, `_clipped_bottom_retap`) | Guard/Visual hint (Flash): hết vòng tap 5–6 lần vào hàng bị tấm đáy che |
| 2026-12-03 | Sửa L-099: `find_pinned_bar_cover` nhận thanh ghim đáy là node rỗng vẽ sau cây con của vùng cuộn (hình học + thứ tự pre-order), gắn `under_bar` cho hàng bên dưới; guard từ chối 1 lần tap vào phần tử `under_bar` ngay từ đầu | `artemis/utils/visualization.py` (`find_pinned_bar_cover`, `format_minimal_list_with_elements`, `_unlabeled_controls`), `artemis/agents/flash/runner.py` (`_under_bar_target`, `_clipped_bottom_retap`) | Perception + Guard: AI biết hàng bị tấm đáy che trước khi bấm, không cần OCR |
| 2026-12-03 | Helper 1.2.1: node `isVisibleToUser()=false` không còn cắt cả nhánh — con hiện vẫn được giữ (node ẩn thành khung trung gian không nhãn/không clickable); sửa mất nút/chữ trong thanh đáy Compose interop | `packages/artemis-accessibility-helper/app/src/main/java/com/artemis/helper/HierarchyDumper.java`, `app/build.gradle.kts`, `helper_manifest.json`, `ArtemisAccessibilityHelper.apk` | Capture: thanh "Add to Basket" có text XML thật thay vì OCR |
| 2026-12-03 | L-100: bộ nhớ form `_form_memory`; luật rời form theo tiêu đề nhóm / option chưa chọn (`_screen_shows_form`); dòng nhắc per-turn `_form_choice_reminder`; trả lời lại câu `form_options` từ bộ nhớ (`_form_reask_decision`); chặn CTA lựa chọn chưa thấy tới khi màn đổi (trần 4); `_clipped_bottom_retap` kiểm `click_sequence`; gửi lại tap món chưa hỏi mở thẻ `pick_item` hệ thống (`_open_pick_escape_card`) | `agents/flash/runner.py` (`_update_form_selection_evidence` ~3506, `_check_pending_form_selections_guard` ~3647, helpers ~3756–3960, `_open_pick_escape_card` ~4706, tail ~898, `_handle_ask_user_choice` ~5691) | Tầng 3 (Flash): thêm 1 dòng ephemeral trong tail khi form còn lựa chọn chưa áp dụng; một số `ask_user_choice` được trả lời không cần người dùng; guard tap có thể chờ người dùng trả lời thẻ `pick_item` |
| 2026-12-03 | Tách `agents/flash/runner.py` (6604 → 3998 dòng) thành 4 mixin không đổi logic: `form_probe.py` (`FormProbeMixin`), `form_memory.py` (`FormMemoryMixin`), `tap_guards.py` (`TapGuardsMixin`), `choice_handler.py` (`ChoiceHandlerMixin`); cập nhật mục 9 Bản đồ file | `artemis/agents/flash/{runner,form_probe,form_memory,tap_guards,choice_handler}.py`, `docs/FLOW_DIEU_KHIEN_THIET_BI.md` | Không đổi hành vi runtime; giữ nguyên API `FlashRunner` và hồi quy 1282 passed, 5 skipped |
| 2026-12-03 | L-101: thanh đáy chỉ hiện qua node con được nhận bằng `_pinned_bar_content_cluster` (dải nội dung vẽ sau các hàng, mép = đỉnh − 2.5%); chặn tap vào hàng bị che thì `_lift_covered_row` tự vuốt `down` ≤ 250‰ và trả index mới; vuốt chỉ làm chữ số đổi (`_only_digits_ticked`) = không đổi | `utils/visualization.py` (`find_pinned_bar_cover` ~1146, `_pinned_bar_content_cluster` ~1215), `agents/flash/tap_guards.py` (`_tap_target_element` ~178, `_lift_covered_row` ~201), `agents/flash/runner.py` (~1481), `mcp/action_executor.py` (`_only_digits_ticked` ~746, `_calc_unchanged` ~1388) | Tầng 2 (perception): thêm `under_bar` khi thanh không có node rộng; Tầng 4/5: guard hàng bị che giờ thực thi thêm 1 cú vuốt hệ thống trước khi trả lời model; kết quả vuốt không còn báo "đã cuộn" khi chỉ đồng hồ trong app nhảy |
| 2026-12-03 | L-102: `_row_label_mismatch` — control không nhãn được đối chiếu với nhãn cùng hàng; mô tả là tên lựa chọn khác thì chặn 1 lần | `agents/flash/tap_guards.py` (~504, gọi ~423) | Tầng 5 (guard trước thực thi): thêm một lý do `mis_aimed_tap` (`row_label_differs`) |
| 2026-12-03 | L-103: theo dõi lựa chọn form theo nhóm (`_owning_form_group`) và cờ `tapped`; guard `_wrong_group_pick_tap`; trả lời tự gõ không giải phóng danh sách | `agents/flash/form_memory.py` (~409), `agents/flash/tap_guards.py` (~504, ~999), `agents/flash/runner.py` (~1485) | Tầng 5 (guard trước thực thi): thêm guard nhầm nhóm; guard CTA chặn lựa chọn chưa bấm tới khi màn đổi |
| 2026-12-03 | L-104: `_pinned_bar_inset_button` (thanh = 1 nút inset trong hàng cuối); `_lifted_sequence_note`; guard form nhả chỉ ở trần; dừng sớm từ chối 2 lần | `utils/visualization.py` (~1217), `agents/flash/tap_guards.py` (~306), `agents/flash/form_memory.py` (~278), `agents/flash/runner.py` (~2582) | Tầng 2: thêm cách nhận `under_bar`; Tầng 5: guard CTA form và guard báo xong chặt hơn |
| 2026-12-03 | Dọn prompt: chat context khử trùng yêu cầu, "Last steps" có mô tả thật; nhắc progress note tối đa 2 turn im lặng liên tiếp (`_SILENT_REMINDER_MAX`) | `apps/admin_console/services/conversation_context.py` (~89), `agents/flash/runner.py` (~3715) | Tầng 3 (prompt): goal ngắn hơn khi chạy lại; tail bớt 1 khối lặp mỗi turn |
| 2026-12-03 | L-105: vuốt của model trong form có neo (`_form_swipe_override` → `ctx._form_probe_swipe_override`), kiểm neo sau vuốt (`_form_swipe_overshoot_note`) | `agents/flash/form_memory.py` (~446), `agents/flash/runner.py` (~1533) | Tầng 4/5: swipe hướng của model bị kẹp quãng khi form còn lựa chọn chưa áp dụng; kết quả vuốt có thêm cảnh báo lố |
| 2026-12-04 | L-106: `loop_guard.note` bỏ qua hành động bị guard cục bộ từ chối | `agents/flash/runner.py` (~1596) | Tầng 5: LoopGuard chỉ đếm hành động đã tới executor |
| 2026-12-04 | L-107: lựa chọn vẽ mờ (hết hàng) nhận bằng độ đậm nét chữ trên ảnh, gắn `unavailable` khi quét form (cả màn không cuộn), khoá trên thẻ và từ chối khi trả lời | `agents/flash/dimmed_options.py` (~132), `agents/flash/form_probe.py` (~72, ~295, ~403), `agents/flash/user_choice.py` (~853, ~918, ~1889), `apps/showcase_ui/.../user-choice-card.component.ts` | Hỏi người dùng: thẻ `form_options` không còn cho chọn món không bấm được; đợt quét form đọc thêm ảnh mỗi màn (không tốn lượt AI) |
| 2026-12-04 | L-108: helper xoá cache trợ năng trước mỗi lần đọc cây (v1.2.2); thẻ form so nhãn bỏ đuôi giá (`choice_label_core`) | `packages/artemis-accessibility-helper/.../HierarchyDumper.java` (~408), `agents/flash/user_choice.py` (~205, ~1929) | Tầng 1 (capture): cây UI luôn là cây hiện tại kể cả khi app cuộn không phát sự kiện; Hỏi người dùng: thẻ không trùng lựa chọn |
| 2026-12-04 | L-109/L-110/L-111: bằng chứng hệ thống tự ghi cho mục PHẢI LÀM nêu bước đã qua; nhớ nhóm form khi tiêu đề cuộn khuất; tick radio đo bằng độ lấp ô chọn trên ảnh trước/sau cú bấm | `agents/flash/completion_evidence.py`, `agents/flash/user_rules.py` (~619, ~645), `agents/flash/runner.py` (~1734, ~3442), `agents/flash/form_memory.py` (~160, ~566), `agents/flash/tick_pixels.py` | Thực thi/guard: sau mỗi tap ghi bằng chứng + đo ảnh ô chọn (không tốn lượt AI); báo xong không còn bị từ chối vì tên bước trung gian; guard CTA bớt chặn oan |
| 2026-12-04 | L-112: báo ngay khi cú bấm trúng hàng cùng tên ở nhóm khác; hướng tới nhóm chỉ tính lựa chọn riêng của nhóm; giao diện vẽ cú vuốt chỉ có hướng theo đường ngón tay thật | `agents/flash/form_memory.py` (`_other_group_tap_note`, `_form_group_direction`), `apps/showcase_ui/src/app/utils/image-overlay.util.ts` | Thực thi/guard: model biết ngay lựa chọn còn thiếu nằm ở nhóm nào, hướng nào |
| 2026-12-10 | Chế độ quan sát chỉ từ ảnh: `flash.element_list = "svg"` (đặt trong `config/artemis*.jsonc`). Driver chỉ chụp ảnh (không lấy cây XML); `observe()` chuyển ảnh → SVG bản 12 (`benchmarks/img_to_svg`, 107/110 so với ảnh + XML 105/110); 35B nhận SVG + chú giải thay cho danh sách phần tử, không nhận ảnh; `index` = `data-i`, bấm theo `tap_boxes`. SVG lưu cạnh ảnh (`.svg`, `.full.svg`). Các chốt đọc XML nhận cây rỗng (tạm tắt); chốt cam kết còn nhánh OCR. | `vision/svg_observation.py` (mới), `mcp/observation.py`, `drivers/android/adb_driver.py`, `flash/runner.py`, `config/agent.py`, `tests/conftest.py`, `tests/unit/mcp/test_svg_observation.py` | Tầng 1–3: không còn cây XML; +~1,3–2,7 s/màn để chuyển SVG (có cache theo ảnh); bỏ ảnh khỏi tail. Kế hoạch đổi các chốt sang ảnh: `KE_HOACH_USER_CHOICE_SVG_KHONG_XML.md` mục 9–11. |
| 2026-12-10 | SVG là đường duy nhất: `svg_mode()` luôn bật, driver không đọc cây (`get_ui_elements`, kiểm chữ đã gõ), tool `get_ui_hierarchy` tắt. `data-i` đánh lại 1..n; nhãn nổi của ô bấm vào giữa ô; `input_text` không từ chối theo class, chờ bàn phím bằng `dumpsys input_method`; vuốt né bàn phím (`dumpsys window InputMethod`, đo lúc observe → `ctx.last_svg_keyboard_top`), thanh ghim đáy, nút nhỏ; bounds swipe quá nhỏ bị bỏ; prompt chỉ còn phần SVG (~7.3k ký tự). L-114..L-120. | `vision/svg_observation.py` (`_renumber_data_i`, ánh xạ nhãn nổi), `vision/svg_swipe.py` (mới), `mcp/observation.py` (svg branch), `mcp/action_executor.py` (`_svg_safe_swipe`, `_non_input_target_error`), `mcp/actuators/adb.py` (`ensure_focus_at_coords`), `drivers/android/adb_driver.py`, `utils/coordinates.py`, `tools/mobile/read_hierarchy.py`, `agents/flash/flash_runner.md`, `benchmarks/img_to_svg/img_to_svg.py` (`_notched_label`) | Tầng 1–6: không còn đọc cây ở bất kỳ tầng nào; bấm theo index đúng phần tử; vuốt không đi qua bàn phím; +2 lệnh `dumpsys` (~50 ms) mỗi lần observe |
| 2026-12-10 | Bàn phím ảo gộp thành một hộp `data-kind="keyboard"` (cạnh trên đo bằng `dumpsys` trước khi dựng SVG, `build_svg_observation(img, kb_top)`), phím không còn là phần tử; ô có con trỏ gắn `data-state="focused"`; chữ 2 ký tự thật giữ là chữ; công tắc đọc theo đoạn núm. L-121..L-124. | `vision/svg_observation.py` (`_fold_keyboard`, `_mark_focused`), `vision/caret.py` (mới), `mcp/observation.py` (đo bàn phím trước khi dựng SVG), `benchmarks/img_to_svg/img_to_svg.py` (`_short_word`, `_knob_side_from_row`) | Tầng 2–3: SVG ngắn hơn 3–4 lần khi có bàn phím; model gõ/xoá bằng `input_text`/`press_key` thay vì bấm phím |
| 2026-12-10 | Kiểm chữ đã vào ô bằng ảnh trước/sau ở chế độ SVG (tầng gõ dự phòng chạy lại khi dán bị nuốt); `swipe(target, to_percent)` cho thanh trượt; bộ chuyển: viền ô không là rãnh thanh trượt, icon đọc thành chữ ngắn bị bỏ. L-126..L-129. | `vision/typing_check.py` (mới), `drivers/android/adb_driver.py` (`_svg_frame`, `_svg_landed`), `vision/svg_swipe.py` (`slider_drag`), `mcp/action_executor.py` (`_slider_swipe`), `mcp/action_specs.py` (`to_percent`), `agents/flash/user_choice.py`, `benchmarks/img_to_svg/img_to_svg.py` | Tầng 5 (thực thi): `input_text` +2 lần chụp (~0.2 s) ở SVG; tầng 4: thêm tham số swipe |
| 2026-12-11 | Thông báo nổi (toast/snackbar) ở chế độ SVG: nhận từ ảnh, chờ tự tắt rồi chụp lại, chữ thông báo gửi AI riêng một dòng (L-130) | `vision/transient_message.py` (mới), `mcp/observation.py` (`_wait_out_transient_message`) | Tầng 1 (capture/observe): +0 s khi không có thông báo; +2–4 s khi có |
| 2026-12-11 | Banner/thông báo trượt từ trên xuống ở chế độ SVG: nhận từ ảnh (so ảnh lượt trước / thẻ đặc bo góc), dòng báo AI + cờ `overlay`, `swipe` vào nó = vuốt ẩn (L-131) | `vision/overlay_banner.py` (mới), `mcp/observation.py` (`_mark_overlay_banner`, `ctx.last_svg_screenshot`, `ctx.last_svg_banner`), `mcp/action_executor.py` (`_banner_swipe`) | Tầng 1: +~30 ms/màn (so 2 ảnh); tầng 5: thêm cử chỉ ẩn banner |
| 2026-12-11 | Chốt chặn "không bấm bước cấm" thuần SVG, bỏ XML và bỏ toàn bộ danh sách chữ (`COMMITMENT_PATTERN`, `is_commitment_text`, `goal_forbids_commitment`): Prompt 2 thẩm định độc lập (stateless, dùng lại model đang chạy hoặc `safety_judge`), bộ lọc đảo ngược chỉ bật cho `no_commitment` thuần (không bỏ qua `image`), cache `safe` theo chữ ký màn, kiểm pixel live trong `bounds` đích (dung sai + retry 1 lần), thẻ hỏi 2 nút chỉ cho `unsure` / lần lặp 2 sau `forbid` (L-132) | `mcp/tap_safety_judge.py` (mới), `mcp/commitment_gate.py` (mới), `agents/flash/commitment_gate.py` (mới), `mcp/action_executor.py`, `agents/flash/runner.py`, `vision/svg_observation.py`, `benchmarks/img_to_svg/test_wire_llm.py`, `utils/screen_diff.py`, `workflow/targets.py`, `config/agent.py` | Tầng 5 & An toàn: 0 lượt gọi thêm khi không có luật cấm; khi có luật cấm, mọi vị trí nút và mọi ngôn ngữ đều được thẩm định độc lập (fail-closed), không còn phụ thuộc XML hay từ khóa cứng |
| 2026-12-11 | Bộ chuyển ảnh → SVG: vùng "ảnh" ghép từ nhiều vật rời nhau màu phẳng (icon viền mảnh + mép nút bên cạnh, hai nút AM/PM) không còn thành `image`; icon được nhận riêng có tên (ngôi sao cạnh Save → `(star icon)`), người chấm chốt chặn đọc được nhãn (L-133) | `benchmarks/img_to_svg/img_to_svg.py` (`_loose_cluster`, `detect_images`) | Tầng perception: ít `image` không nhãn giả hơn; 67/74 màn mẫu không đổi |
| 2026-12-11 | SVG gửi AI: bỏ bước gộp icon vào chữ khỏi `artemis/vision/svg_observation.py` (hàm `attach_icons_to_text` chỉ còn trong bộ đo `benchmarks/img_to_svg`): icon tab / icon dòng menu / sao đánh giá là phần tử riêng; radio/checkbox/công tắc vẫn một phần tử có nhãn, nút có khung vẫn một phần tử. A/B 110 ca × 2 lần trên 35B: gộp 106/107, tách 106/107 (+~70 token/màn). Kèm sửa bộ chuyển: radio viền mảnh (L-137), nút X của bảng trượt (L-138) | `artemis/vision/svg_observation.py`, `benchmarks/img_to_svg/img_to_svg.py`, `glyph_icons.py` | Danh sách phần tử SVG đổi ở các màn có tab / dòng menu có icon (thêm phần tử icon riêng); index của các màn đó đổi |
| 2026-12-11 | Chốt vòng lặp Flash dùng phần tử SVG khi không có cây XML (`loop_guard.guard_screen`, L-140); bộ chuyển SVG nhận radio/checkbox viền mảnh của Chrome (L-139); `svg_choice` nhận thẻ sản phẩm dạng khung, bỏ dấu `*` đọc sai sau tiêu đề nhóm; câu trả lời gõ tay cho `pick_item` là món đã chọn (L-141) | `artemis/agents/flash/loop_guard.py`, `runner.py`, `svg_choice.py`, `form_probe.py`, `choice_handler.py`, `tap_guards.py`, `user_rules.py`, `flash_runner.md`, `benchmarks/img_to_svg/img_to_svg.py` | Chốt lặp chạy lại ở SVG; thẻ form đủ nhóm; danh sách món hiện được, món gõ tay được tự tìm và mở |
| 2026-12-14 | Gom thẻ sản phẩm trong SVG (`card_group.py`): nhóm thẻ ghi sau các khối nền (hình vẽ không còn che tên/giá), dòng dưới ảnh phải liền nhau nên chữ thanh tab / thanh khuyến mãi không bị gom vào thẻ (L-142) | `benchmarks/img_to_svg/card_group.py` (dùng lúc chạy qua `svg_observation`) | SVG gửi AI: thẻ chỉ còn ảnh + tên + giá; giao diện hiện đủ chữ |
| 2026-12-14 | Ô đang gõ (bàn phím mở) ghi `data-kind="input"` + `data-value`, khối bao quanh mang chữ đã gõ bị bỏ tên; `input_text` báo điểm gõ cho `caret.sticky.note_typed` để vẫn nhận ô khi con trỏ tắt (L-143) | `artemis/vision/svg_observation.py`, `artemis/vision/caret.py`, `artemis/mcp/action_executor.py` (`_note_typed_point`) | SVG gửi AI phân biệt ô nhập với kết quả/nút; chú giải mới cho `data-kind="input"` |
| 2026-12-14 | Dò ảnh SVG bỏ khối "ảnh" thực ra là một nút tô phẳng + bóng đổ (`_flat_button`, L-144) | `benchmarks/img_to_svg/img_to_svg.py` (dùng lúc chạy qua `svg_observation`) | Nút nổi tròn trên nền trơn không còn bị ô IMG phủ lên |
| 2026-12-14 | Nhận ô nhập chưa gõ từ SVG + ảnh (`input_fields.find_input_fields`): ghi `data-kind="input"`, phần tử `editable=True` (L-145) | `artemis/vision/input_fields.py` (mới), `artemis/vision/svg_observation.py` | AI biết ô nào là ô nhập trước khi gõ; chú giải `data-kind="input"` mở rộng cho ô chưa gõ |
| 2026-12-14 | Ô nhập không chữ: khung trống / đường gạch chân dưới nhãn form được đánh số và ghi `data-kind="input"`; ô nền tối nhận khi có nhãn trên (L-146) | `artemis/vision/input_fields.py`, `artemis/vision/svg_observation.py` (`_add_textless_fields`) | Thêm phần tử bấm được cho ô trống; danh sách phần tử dài thêm ở form |
| 2026-12-14 | Explorer bỏ qua `ui_tree` không phải list (bản text SVG) (L-147); mép bàn phím lấy theo mảnh rộng nhất của vùng chạm (L-148); ô đang gõ ghi chữ đã gõ khi OCR đọc gần giống (L-149) | `artemis/agents/explorer/run_setup.py`, `artemis/vision/svg_swipe.py`, `artemis/vision/caret.py`, `artemis/mcp/action_executor.py` | `ask_explorer` chạy lại được ở SVG; kiểm "chữ đã vào" và gập bàn phím trong SVG đúng vùng; AI không gõ lại vì OCR đọc sai |
| 2026-12-14 | Xoá chữ trước khi gõ chỉ dùng Ctrl+A khi bàn phím đang mở (L-150); `ask_explorer` ở chế độ SVG hỏi model bằng SVG chữ, trả `data-i` (L-151); ô trống vẽ dạng `shape` cũng được nhận là ô nhập | `artemis/drivers/android/adb_driver.py`, `artemis/agents/explorer/svg_locate.py` (mới), `artemis/mcp/action_executor.py` (`_ask_explorer`, `_explorer_llm`), `artemis/vision/input_fields.py`, `artemis/vision/svg_observation.py` | Không còn ảnh nào gửi cho model qua Explorer; không bôi đen trang khi bấm trượt ô |
| 2026-12-14 | Vùng vuốt an toàn dừng trên thanh phụ của app bám sát mép bàn phím (L-152) | `artemis/vision/svg_swipe.py` (`scroll_band`, `KB_STRIP`) | Vuốt khi bàn phím mở không còn trúng thanh tự điền |
| 2026-12-14 | Xoá hẳn đường XML ở runtime (L-153): quan sát chỉ dựng SVG từ ảnh; driver không đọc cây UI; runner không gửi ảnh; `ask_explorer` không còn dự phòng gửi ảnh; `set_svg_mode` bị bỏ | `artemis/mcp/observation.py`, `artemis/drivers/android/adb_driver.py`, `artemis/mcp/actuators/adb.py`, `artemis/agents/flash/runner.py`, `artemis/mcp/action_executor.py`, `artemis/tools/mobile/read_hierarchy.py`, `artemis/vision/svg_observation.py` | Chỉ còn một đường quan sát (SVG); unit test chạy đúng đường đó |
| 2026-12-14 | Bộ chạy tự động trang thử: trang báo trạng thái về `server.py`, `run_tests.py` nộp task, tự trả lời thẻ, chấm | `benchmarks/device_pages/` | Kiểm lại form / danh sách / ô nhập bằng một lệnh |
| 2026-12-14 | Điểm đã gõ không còn bám vào thanh tự điền nằm trên bàn phím; vùng vuốt tránh thanh hết bề ngang gần mép bàn phím (L-154) | `artemis/vision/caret.py`, `artemis/vision/svg_observation.py`, `artemis/vision/svg_swipe.py` | Không gõ nhầm vào thanh tự điền, không vuốt trúng nó |
| 2026-12-14 | `input_text` vào dòng nhãn được chuyển sang ô nhập ngay dưới nhãn (L-155) | `artemis/mcp/action_executor.py` (`_label_to_field`), `artemis/vision/input_fields.py` | Không gõ vào chỗ không phải ô |
| 2026-12-14 | SVG: ô mật khẩu ghi số chấm (L-156), ô số lượng "− số +" (L-157), dấu `*` bắt buộc (L-158) — đều nhận bằng hình học | `artemis/vision/input_fields.py`, `artemis/vision/stepper.py`, `artemis/vision/required_mark.py`, `artemis/vision/svg_observation.py` | AI đọc đúng ô mật khẩu đã gõ, nút tăng/giảm số lượng, nhóm bắt buộc |
| 2026-12-14 | Bộ chuyển nhận lại radio/checkbox rỗng ruột sát thanh ghim / viền tròn 0.69 (L-159); bước thăm dò form cuộn lên bù số lần AI tự cuộn xuống trước khi gom nhóm (L-160) | `benchmarks/img_to_svg/img_to_svg.py`, `artemis/agents/flash/form_probe.py`, `artemis/agents/flash/runner.py` | Thẻ hỏi đủ nhóm từ đầu form; AI tick đúng ô thay vì gõ chữ |
| 2026-12-14 | `input_text` vào nhãn có ô bị bàn phím che bị từ chối kèm hướng dẫn (L-161) | `artemis/mcp/action_executor.py` | Không còn gõ "vào hư không" hoặc đè ô trước |
| 2026-12-14 | Kiểm hoàn thành tách đuôi "(in element N)" trong on_screen thành index (L-162) | `artemis/agents/flash/user_rules.py` | Không còn từ chối hoàn thành sai khi model ghi số ô vào chữ |
| 2026-12-15 | Radio/checkbox: nhãn theo dòng bên phải + dòng nối tiếp, `disabled` cho ô mờ (đo lõi nét chữ), cứu ô theo cột, loại glyph icon trong đĩa (L-163) | `benchmarks/img_to_svg/choice_controls.py`, `img_to_svg.py`, `artemis/vision/svg_observation.py` | SVG gửi AI có `data-state="... disabled"` + legend; AI không bấm món hết hàng |
| 2026-12-15 | Ô nhập đọc theo cột form: ô đã điền, ô không vẽ khung; bỏ `low-contrast` của chữ gợi ý trong ô (ô khoá không đánh dấu); gạch chân có nhãn sát trên; legend `low-contrast` thành gợi ý "có thể bị khoá, nút chính mờ → kiểm ô bắt buộc" (L-164) | `artemis/vision/form_fields.py` (mới), `input_fields.py`, `svg_observation.py` | SVG gửi AI ghi đúng `data-kind="input"` cho ô đã có chữ; AI không coi chữ gợi ý nhạt là ô bị khoá |
| 2026-12-15 | Phần tử bị thanh ghim (tiêu đề / nút đáy) che quá 25% mất `data-i`, ghi `data-state="cut-off"` + legend "cuộn rồi mới bấm" (L-165) | `artemis/vision/cut_off.py` (mới), `artemis/vision/svg_observation.py` | Danh sách phần tử ngắn đi ở mép thanh; AI cuộn thay vì bấm trúng thanh |
| 2026-12-15 | Ô chọn vòng 2 (L-166): tìm ô viền nhạt cạnh cột chữ (`choice_candidates.py`, mới), tách nhãn OCR gộp 2 dòng, thống nhất loại theo nhóm; model v3c (dữ liệu theo quy ước hình dáng) | `benchmarks/img_to_svg/choice_candidates.py`, `choice_controls.py`, `img_to_svg.py`, `choice_cnn/model/choice_cnn.onnx` | App thật giữ 342/342 (ảnh gốc + 540 px); CSS lạ 142 → 148/172; `ARTEMIS_CHOICE_CNN_MODEL` chọn file model khi so A/B |
| 2026-12-15 | Model CNN nhỏ đọc lại radio/checkbox/công tắc sau luật (đổi khi ≥0.9, cứu icon có chữ bên cạnh khi ≥0.6) (L-166) | `benchmarks/img_to_svg/choice_cnn/` (mới), `choice_controls.py`, `img_to_svg.py` | Thêm ~2–3 ms mỗi ứng viên (15 ứng viên ~36 ms, đo lúc máy bận); ô chọn kiểu lạ và màn độ phân giải thấp được nhận đúng hơn |
| 2026-12-16 | Ô chọn vòng 3 (L-166): model đọc lại trạng thái công tắc, công tắc sau chữ cùng danh sách, ô nhạt có mốc là ô đã tìm, đo lại khung ô bị chữ OCR nuốt; bộ đo dùng cache OCR trên đĩa | `benchmarks/img_to_svg/choice_controls.py`, `choice_candidates.py`, `img_to_svg.py`, `ocr_disk_cache.py` (mới, chỉ khi đo) | CSS lạ 158 → 172/172, app thật giữ 342/342 và hết nhận thừa ở 540 px; luồng chạy thật không đổi (cache chỉ trong script đo) |
| 2026-12-16 | Thăm dò form: neo cuộn (đo quãng trôi thật, phát hiện khoảng trống → lùi nửa nhịp), chrome ghim theo neo (chịu rung vài px, áp cả màn đầu tiên nó hiện), gộp nhóm sau khi gom đủ màn; vuốt thăm dò không quán tính `hold_ms` (L-167). Thanh kéo bảng trượt thành `drag-handle` có số, `swipe(target=thanh)` kéo xuống đáy (L-168) | `artemis/agents/flash/{form_probe,scroll_anchor}.py`, `artemis/mcp/{action_specs,action_executor}.py`, `artemis/mcp/actuators/{adb,base}.py`, `third_party/mobile_use/controllers/unified_controller.py`, `artemis/drivers/{base,android/adb_driver,mock/mock_driver,cloud/cloud_driver}.py`, `artemis/vision/{drag_handle,svg_observation}.py` | Thăm dò form thêm 0–3 cú vuốt lùi khi mất neo, mỗi cú vuốt ~1–2 s (nhiều lệnh `input`); thẻ đúng thứ tự nhóm; bảng quảng cáo không nút X đóng được bằng 1 lệnh |
| 2026-12-16 | Bỏ chặn thừa `unseen_target_tap` trên icon nhỏ có nhãn SVG `"(... icon)"` (L-169). Chụp màn hình qua Wireless ADB ưu tiên `exec:screencap -p` (PNG nén trên điện thoại ~1 MB thay vì 14 MB raw); Commitment Gate nâng timeout live screenshot 5 s → 8 s (L-170) | `artemis/agents/flash/tap_guards.py`, `artemis/clients/accessibility_client.py`, `artemis/mcp/commitment_gate.py` | Giảm chặn nhầm icon tiếng Việt; rút ngắn thời gian capture qua Wi-Fi ADB từ 3–5 s xuống ~1–1.5 s (USB giữ nguyên raw ~0.4 s) và tránh fail-closed oan |
| 2026-12-16 | Tự động áp dụng lựa chọn form sau thẻ `form_options` (`FormApplierMixin`, L-172): probe giữ màn ở đáy + lưu bản đồ màn đã gán nhóm, applier duyệt ngược `bottom-up` định vị lại bằng `scroll_anchor`, bấm từng `control_box` với `skip_observe=True`, kiểm `tick_pixels` + dịch dọc 1D row-profile, mở rộng chốt nhắc 1 lần `✕`/Back | `artemis/agents/flash/{form_applier,form_probe,choice_handler,form_memory,runner}.py`, `artemis/mcp/commitment_gate.py` | Giảm duyệt form từ 3× xuống 2×, áp dụng toàn bộ radio/checkbox/switch/chip không tốn lượt LLM trung gian và bàn giao tóm tắt `applied`/`remaining` gọn cho model |
| 2026-12-16 | Thăm dò form vòng 2 (L-171): chỉ cú vuốt theo hướng mới tính là tự cuộn (kéo thanh kéo bảng không còn kích vuốt ngược → Chrome kéo-để-tải-lại); vuốt về đầu form không quán tính, dừng khi khớp màn đầu; tiêu đề nhóm bỏ chữ trên hàng có ô chọn/giá; ô chọn mờ (icon vuông/tròn cỡ ô chọn) thành lựa chọn `unavailable`; tiêu đề không luật trên hàng chồng gộp vào nhóm trước; đếm món mới theo (tên bỏ dấu, vị trí trang); gộp tên chỉ khác dấu; nhịp thăm dò 520‰, trần 14 cú | `artemis/agents/flash/{runner,scroll_anchor,form_probe,svg_choice,user_choice}.py` | Thẻ `form_options` của form 6 nhóm/57 món đủ nhóm, đúng thứ tự; vuốt đóng bảng không bị đảo ngược |
| 2026-12-16 | Applier chạy thật (L-172 bổ sung): ảnh live qua `executor._session_or_start()`; món applier tick thành bằng chứng hoàn thành; bộ kiểm nhận mục kiểm là món đã tick (kể cả khi cuộn khỏi màn), MUST DO có placeholder `...` và viết ngắn hơn tên nhóm; nhắc nhở L-078 so bỏ dấu với chữ các màn thăm dò; chốt hỏi lại chặn câu hỏi đổi tên trên nhóm đã tick xong; hàng bị thanh ghim cắt không thành tiêu đề | `artemis/agents/flash/{form_applier,completion_evidence,choice_handler,form_memory,form_probe,svg_choice,user_rules,runner}.py` | `promo_form` PASS 112 s / 5 lượt model / 1 thẻ (trước: 0/9) |
| 2026-12-16 | Tăng tốc (L-173): `_drag_without_fling` 2 bước MOVE; `observe(reuse_recent_frame)` lấy khung cuối của `_wait_screen_settled` (driver giữ ≤ 0,25 s, xoá khi nhập); applier vuốt dài `stride_span_norm` + `safe_swipe(travel=0.85)`; `form_probe._misread_twin` gộp nhóm có tiêu đề OCR đọc sai | `adb_driver.py`, `observation.py`, `action_session.py`, `action_server.py`, `action_executor.py`, `unified_controller.py`, `svg_swipe.py`, `form_applier.py`, `form_probe.py` | Quan sát sau vuốt bỏ 1 lần chụp; applier ít cú vuốt hơn khi món nằm thưa |
| 2026-12-16 | Chờ ổn định sau kéo không quán tính: khung kiểm chụp `skip_settling` (bỏ 0,3 s ngủ của driver mỗi khung); `_misread_twin` đòi đúng vị trí tiêu đề sau khi cuộn | `action_executor.py` (`_wait_screen_settled`), `action_session.py`, `action_server.py`, `actuators/adb.py`, `actuators/base.py`, `unified_controller.py`, `form_probe.py` | Mỗi cú vuốt thăm dò/applier nhanh hơn ~0,5 s |
| 2026-12-16 | L-174 (Grab `fc0fc166`): khoá thanh ghim chỉ chữ+số; hàng chồng đầu màn giữ nhóm của màn trước theo vị trí (`overlap_group`); thăm dò form tối đa 40 cú; thẻ form tối đa 100 lựa chọn; chốt bấm ô nhập đang chứa chữ đã gõ (`typed_field_guard.py`) | `scroll_anchor.py`, `form_probe.py`, `config/agent.py`, `user_choice.py`, `tap_guards.py`, `typed_field_guard.py` (mới), `runner.py` | Gom nhóm form dài đúng hơn; không lặp tìm kiếm qua ô tìm kiếm |
| 2026-12-16 | L-175 (Đợt A gom nhóm form): `svg_observation.py` truyền `bold=True`; thêm `form_stitcher.py` (lọc ghim hình học `pinned_boxes`, đo dịch chuyển cặp màn có kiểm xung đột, khử trùng Union-Find theo cặp, gom nhóm 1 lần theo tín hiệu thị giác); thêm cờ `form_grouping` (`"stitch"` mặc định / `"legacy"`) và truyền `pinned_boxes` sang `form_applier.py` | `svg_observation.py`, `form_stitcher.py` (mới), `form_probe.py`, `form_applier.py`, `runner.py`, `config/agent.py` | Thay gom nhóm vá từng màn bằng ghép cặp + gom nhóm 1 lần theo tín hiệu thị giác; nút đáy đổi giá bị lọc theo hình học; giữ nhánh `legacy` qua cờ cấu hình |
| 2026-12-16 | L-175 rà lại: `form_stitcher.py` giữ tên ô chọn (`data-label`) thay vì chữ gần nhất (nhãn "Đã hết"), ghép nhãn OCR tách đôi (`_label_tail`, `_join_split_line`), `_same_line_reading` cho kiểm xung đột + khử trùng, xếp bản đọc bị cắt cuối khi chọn tên; `form_probe.py` quay về gom cũ khi ghép trang lỗi/không ra nhóm | `form_stitcher.py`, `form_probe.py` | Thẻ không còn món rác/lặp; trang lạ không ra thẻ rỗng |
| 2026-12-17 | L-175 máy ảo: `form_memory._form_reask_decision` nhận tên nhóm kèm luật / tên món kèm giá (hết hỏi lại sau 10/10); `form_applier.stride_span_norm` kéo đúng quãng đo được (không vượt màn cuối), `probe_screen_segments` không để một lần mất neo xoá quãng cuộn các màn sau | `form_memory.py`, `form_applier.py` | Không hiện thẻ lần 2; không sót lựa chọn ở cuối trang |
| 2026-12-17 | Gemini Key Pool: tắt retry ngầm của `google-genai` SDK (`no_retry_http_options`, `attempts=1`), lỗi 1 lần khóa key đó trong session hiện tại và đổi ngay sang key kế tiếp (không backoff/retry trên key cũ; hết key → fail fast), gọi `reset_session()` khi bắt đầu session mới để mở lại toàn bộ key | `llm/google/key_pool.py`, `services/llm.py`, `agents/explorer/{explorer,native_runner}.py`, `agents/video_analyzer/video_analyzer.py`, `sdk/agent.py` | Lớp gọi LLM Gemini: không chờ retry 30–60s khi key lỗi/limit; mỗi session độc lập mở lại toàn bộ key |
| 2026-12-17 | L-176 (Grab `acd1d347`): `permission_guard.py` chặn bấm hộp thoại quyền hệ thống tới khi người dùng trả lời; `query_drift_tap` chặn 1 lần hàng gợi ý thiếu chữ đã gõ; `icon_caption_pair` cho icon + chú thích; applier đưa khung hiện tại cho chốt cam kết; applier không vuốt lên quá màn đầu; định vị lại theo cú kéo | `flash/permission_guard.py`, `flash/typed_field_guard.py`, `flash/tap_guards.py`, `flash/form_applier.py`, `flash/runner.py` | Thêm 2 chốt trước khi bấm; applier tick được dưới luật tuỳ chỉnh |
