# KẾ HOẠCH CẮT GIẢM `artemis/agents/flash/flash_runner.md`

> Ngày lập: 2026-12-01 · Tài liệu để phản biện trước khi sửa code
> Phạm vi chính: `artemis/agents/flash/flash_runner.md` (và các điểm liên quan trong `artemis/agents/flash/runner.py`, `artemis/config/agent.py`, `config/artemis.jsonc`).

---

## 1. Bối cảnh & Bằng chứng thực nghiệm

Khi chạy bài **Danh bạ tiếng Việt** trên máy ảo với **Qwen 8B** (`qwen3-vl:8b-32k`), cả 4 lần (`12da36ea`, `25b915a4`, `55eaa8ea`, `789ab125`) đều có header `[Scroll: scrollable container detected]` và dòng `_KEYBOARD_OPEN_NOTICE` ở cuối observation, nhưng hành vi ở **Turn 4** (khi ô Phone bị bàn phím che) vẫn dao động:

| Trace | Kết quả | Hành vi tại Turn 4 (`ai_io.log`) | Prompt tokens ở Turn 4 |
|---|---|---|---:|
| `12da36ea` | ✅ (lòng vòng) | Tự viết *"I will tap the 'Phone' field"* rồi bấm `[10]` (`Company`) | 6,937 |
| `25b915a4` | ❌ (lặp `ENTER`) | Tự viết *"close the keyboard first by pressing the 'Done' key, then scroll down"* rồi gọi `press_key("ENTER")` 4 lần liên tiếp | 6,959 |
| `55eaa8ea` | ❌ (lặp nút ảnh) | Cùng hệt câu yêu cầu/màn hình với `789ab125`, bấm `[9]` (nút không nhãn = ảnh thẻ gọi) với mô tả `"Phone field"` | 6,954 |
| `789ab125` | ✅ (tự cuộn) | Cùng hệt đầu vào với `55eaa8ea`, tự gọi `swipe(direction="down")` tìm ra ô Phone | 6,940 |

### Rút ra từ `ai_io.log`
1. **Không phải do trộn tiếng Việt – tiếng Anh hay `USER RULES`**: `55eaa8ea` (❌) và `789ab125` (✅) giống hệt nhau từ câu lệnh tiếng Việt, `user_rules.json` đến ảnh/UI list ở Turn 4. Ở cả 4 lần, model đều hiểu đúng yêu cầu tiếng Việt và suy luận bằng tiếng Anh.
2. **System prompt quá dài làm loãng attention của model 8B**: `flash_runner.md` hiện dài **27,216 ký tự (4,321 từ)** — chiếm phần lớn trong ~6,950 tokens mỗi lượt. Nhiều quy tắc bị lặp giữa **system prompt**, **tool schema/description**, và **tail notice động**.
3. **Một số quy tắc tự cạnh tranh nhau**: ngay ở dòng 54 của `flash_runner.md` dạy song song *"press the keyboard's next/enter key (`press_key("ENTER")`), or press BACK once ... and then scroll down"*, dẫn tới model 8B dịch nút `"Done"` thành `press_key("ENTER")` ở `25b915a4`.

---

## 2. Đo kích thước từng mục hiện tại (`flash_runner.md`)

| # | Mục | Ký tự | Từ | Đánh giá trùng lặp / dư thừa |
|---|---|---:|---:|---|
| 0 | `# ROLE & OBJECTIVE` | 220 | 37 | Gọn, giữ nguyên. |
| 1 | `# 1. COGNITIVE PROTOCOL` | 1,152 | 196 | Lặp giải thích lý do ("Every word you write is generated slowly..."). |
| 2 | `# 2. DYNAMIC ENVIRONMENT & TIME AWARENESS` | 2,330 | 356 | Diễn giải dài về 3–7s turn latency và *Mental Model* / *Chained Execution* cho `click_sequence` (đã có trong mô tả tool). |
| 3 | `# 3. READING YOUR HISTORY & THE SESSION CLOCK` | 4,774 | 741 | Nhắc lại các tail marker tự giải thích (`○`, `Previous Screenshot Crop`, `Already tried on this screen`) + lặp mô tả của `search_history`, `replay_steps`, `get_step_screenshot`, `video_analyzer`. |
| 4 | `# 4. STAGNATION & LOOP PREVENTION` | 2,687 | 463 | Đoạn **In-Feed Ads & Fake Close Buttons** dài ~1,200 ký tự; 2 gạch đầu dòng về repeat tap trùng với tail `Marked ○` + `LoopGuard`. |
| 5 | `# 5. ACTION RULES` | 12,267 | 1,907 | **Chiếm 45% toàn file**. Gồm: Rule 1 rất dài; Rule 4 có câu `press_key("ENTER")` gây lỗi `25b915a4`; Rule 5 Chat dài (dù đã có `situational_hints_in_tail`); Rule 6 Forms lặp ý; Rule 7 Wait + 4 *Common patterns* lặp lại hoàn toàn. |
| 5b | `# 5b. ASKING THE USER` | 1,583 | 269 | Lặp chi tiết đã có trong schema `ASK_USER_CHOICE_TOOL` và 2 tail hints động (`comparable_items_notice`, `selectable_group_notice`). |
| 6 | `# 6. TERMINATION PROTOCOL` | 1,384 | 211 | Mục định dạng `output.md` dài hơn mức cần thiết cho bước suy luận từng lượt. |
| 7 | `# 7. OBJECTIVE` | 795 | 133 | Gọn, giữ nguyên để giữ prefix caching và khối `USER RULES` / `rule_check`. |
| | **Tổng (raw template)** | **27,216** | **4,321** | **Mục tiêu sau cắt: ~11,000–12,500 ký tự (~1,750–1,950 từ)** |

---

## 3. Cơ chế đã có sẵn bên ngoài `flash_runner.md` (cơ sở để cắt không mất năng lực)

Trước khi cắt, đối chiếu những gì **đã được bảo đảm bằng code / tail / tool schema**:

1. **Tool declarations** (`ASK_USER_CHOICE_TOOL`, `click_sequence`, `wait_for_text`, `wait_until_gone`, `wait_for_screen_change`, `wait_for_delay`, `search_history`, `replay_steps`, `get_step_screenshot`, `video_analyzer`): đã mang đầy đủ tham số và điều kiện dùng.
2. **Per-turn tail notices** (`artemis/agents/flash/runner.py::_build_tail`):
   - `[Scroll: scrollable container detected]` / `[Scroll: at TOP/BOTTOM edge ...]` / `[Scroll: no scroll container reported ...]`
   - `_KEYBOARD_OPEN_NOTICE` (dòng 241–245): *"[Keyboard open: it hides the lower part of the screen. A target that is not in the list may be under it: close the keyboard (its Done/next key or press_key BACK) and scroll. Never tap another element in its place.]"*
   - `_scroll_streak_notice` (sau ≥ 3 `swipe` liên tiếp): nhắc tự đánh giá infinite scroll & hỏi `ask_user_choice(kind='stuck')`.
   - `Marked ○ at [x, y] = where your last tap landed (no effect)` + `[Already tried on this screen (no effect): ...]`.
   - `comparable_items_notice` & `selectable_group_notice` (`user_choice.py`): tự phát khi màn hình có danh sách đồng dạng hoặc nhóm checkbox/radio.
   - `detect_situational_tail_hints` (`history_context.py:979`): phát hiện thanh soạn tin nhắn ở đáy màn hình (`situational_hints_in_tail`).
3. **Code guards trong `runner.py` / `executor`**:
   - `_mis_aimed_tap` (L-084) & `_unseen_target_tap`: chặn bấm lệch tên hoặc thay bằng phần tử khác khi màn cuộn được / bàn phím mở.
   - `_check_rule_tap` (L-083) & `forbid_commitment`: chặn bấm nút cam kết hoặc nút vi phạm `USER RULES`.
   - `LoopGuard` & `_declined_option_tap`.

---

## 4. Đề xuất cắt giảm chi tiết từng mục

### Mục 1 — `# 1. COGNITIVE PROTOCOL` (1,152 → ~420 ký tự)
- **Giữ**:
  - Yêu cầu viết **1–2 sentences** (~40 từ) trước mỗi hành động/`report_task_status`: nêu ngắn màn hình hiện tại, quyết định sắp làm, và giá trị cần nhớ (mã, giá, tên). Không tả lại toàn bộ ảnh chụp.
  - **Turn 1 Only**: viết 1 dòng `Milestones: ...`; không lặp lại ở lượt sau.
- **Bỏ**: các câu giải thích lý do nội bộ (*"Every word you write is generated slowly..."*, *"Do not restate what earlier turns already worked out..."*).

### Mục 2 — `# 2. DYNAMIC ENVIRONMENT & TIME AWARENESS` (2,330 → ~650 ký tự)
- **Giữ**:
  - `**State Drift & Progression Tolerance**`: 1 câu (màn hình tự nhảy sang bước tiếp theo thì thích ứng tiếp, không coi là lỗi).
  - `{% if "wait_for_delay" in available_tools %}**Loading & Transitions**`: 2 câu ngắn (spinner/đang tải thì dùng `wait_until_gone` / `wait_for_text` / `wait_for_screen_change`; chỉ dùng `wait_for_delay` cho thời lượng cố định như đếm ngược/nghe audio).
  - **Time-Sensitive UI**: gộp *Mental Model* + *Chained Execution* thành 2 câu (thanh/menu tự ẩn nhanh thì gộp bước mở và bước bấm vào một `click_sequence(sequence=[[x1,y1],[x2,y2]])`).
- **Bỏ**: đoạn giảng về *"3–7 second delay"*, *"one of the most common reasons..."*.

### Mục 3 — `# 3. READING YOUR HISTORY & THE SESSION CLOCK` (4,774 → ~1,250 ký tự)
- **Giữ**:
  - 2 câu ngắn cho nhánh `frozen` / `scrub` giải thích `T+mm:ss`, lịch sử cũ bị lược ảnh/UI list nên giá trị cần nhớ phải ghi ra ở progress note.
  - 1 câu ngắn/tool (12–18 từ) cho `search_history`, `replay_steps`, `get_step_screenshot`, `video_analyzer` (chỉ nêu *khi nào gọi*).
- **Bỏ**: đoạn liệt kê `○`, `Previous Screenshot Crop`, `Already tried on this screen` (chỉ xuất hiện ở tail khi kích hoạt và đã có giải thích đi kèm).

### Mục 4 — `# 4. STAGNATION & LOOP PREVENTION` (2,687 → ~900 ký tự)
- **Giữ**:
  - Không lặp lại cùng tọa độ `[x, y]` hoặc cùng hành động khi màn hình không đổi; kiểm tra `enabled=false`/overlap/sai đích, dùng index hoặc `ask_explorer`, hoặc đổi hướng{% if "ask_user_choice" in available_tools %}, hoặc hỏi `ask_user_choice(kind='stuck')` (giữ cụm `"elements whose purpose you are unsure of"`){% endif %}.
  - **In-Feed Ads**: rút từ ~1,200 ký tự xuống ~350 ký tự (quảng cáo trong feed có nhãn `"Sponsored"/"Ad"/"Quảng cáo"/"Tài trợ"` không phải popup chặn → cuộn qua bằng `swipe(direction='down')`, không bấm X giả trên ảnh; chỉ xử lý khi là popup che toàn màn hình bằng nút đóng thật hoặc Back).

### Mục 5 — `# 5. ACTION RULES` (12,267 → ~4,600 ký tự)
1. **Rule 1 (`Prefer the element index`)**:
   - Giữ chính xác ví dụ format nhánh `compact_list` (`[3] "Wi-Fi" 40,120,344,143`, `(icon)`, `(button)`, `(input field)`, `(toggle)`) và nhánh `full` (`[3] Text: 'Wi-Fi' | Bounds: ...`).
   - Rút gọn văn phong mô tả `ocr`, `selected`/`checked`, `folded keyboard`, `stale index` xuống ~45% số từ, bỏ giải thích dài dòng.
2. **Rule 2 & Rule 3**: giữ mỗi mục 2 câu gọn; **giữ nguyên tiêu đề `**Do not determine element coordinates based on guesswork.**`**.
3. **Rule 4 (`App Launching` / `Live screen` / `Target not on screen` / `Forms & keyboard`)**:
   - Giữ `{% if "manage_app" in available_tools %}4. **App Launching**: ...{% endif %}`.
   - Rút `Start from the live screen` còn 1 câu.
   - Rút `Target not on screen` còn ~4 câu: ưu tiên search bar chưa dùng; danh sách hữu hạn cuộn tối đa 10 lần (`cap 10 swipes`, tuyệt đối không viết `"at most 3 swipes"`); feed vô tận cuộn 4–5 lần thấy lặp/spinners thì dừng và pivot/hỏi `stuck`; **không bao giờ bấm phần tử khác thay cho đích không thấy**.
   - **SỬA CỐT LÕI ở `Forms and the on-screen keyboard`**:
     - **Bỏ** chỉ dẫn `press_key("ENTER")` để chuyển ô khi bàn phím che (gây vòng lặp `ENTER` ở `25b915a4`).
     - Chỉ giữ: gọi `input_text` trực tiếp vào index của ô (không tap lấy focus trước); nếu ô đích bị bàn phím che thì đóng bàn phím bằng phím `Done`/action key trên bàn phím hoặc `press_key("BACK")` rồi `swipe(direction='down')`.
4. **Rule 5 (`Chat & messaging`)**:
   - Rút ngắn bản trong template xuống 2–3 câu (vẫn giữ `{% if not situational_hints_in_tail %}`), và cân nhắc bật `situational_hints_in_tail = true` cho profile Flash / local model 8B để chỉ chèn khi màn hình thực sự là chat composer.
5. **Rule 6 (`Read the whole page on forms`)**:
   - Rút từ ~2,000 ký tự xuống ~700 ký tự: giữ đủ 4 luật (nút ở đáy chưa phải hết trang → có `[Scroll: scrollable container detected]` phải cuộn xem hết; hoàn thành mục `(required)` / radio group chưa chọn; không tự chọn tùy chọn có phí/checkbox không bắt buộc; không tự bịa thông tin cá nhân).
6. **Rule 7 (`AI Delegation & Intelligent Chaining`)**:
   - Rút từ ~3,800 ký tự xuống ~1,200 ký tự: giữ 4 dòng phân biệt `wait_for_text` / `wait_until_gone` / `wait_for_screen_change` (`my_action` vs `external`) / `wait_for_delay`, 1 câu `target_text` sau bước `wait_*`, 1 câu soft handover khi timeout, 1 câu commitment safety.
   - **Cắt bỏ toàn bộ khối `*Common patterns:*`** (4 ví dụ lặp lại y nguyên các mục trên).

### Mục 5b — `# 5b. ASKING THE USER` (1,583 → ~700 ký tự)
- Giữ tiêu đề `**Asking the user.**` và cụm `"elements whose purpose you are unsure of"` (unit test assert trực tiếp).
- Rút thành 4 dòng ngắn gọn:
  - `pick_item`: nhiều mục cùng loại mà goal chưa quyết định (cuộn nếu danh sách rõ ràng chưa đủ).
  - `stuck`: không thấy đường đi rõ / màn hình lạ / vừa back từ màn sai / không chắc phần tử nào (`"elements whose purpose you are unsure of"`).
  - `form_options`: nhóm radio/checkbox chưa có lựa chọn trong goal (`multi_select=true` cho checkbox).
  - Không dùng cho hành động cam kết; nếu tắt hỏi thì làm theo thông báo từ tool.

### Mục 6 & 7 — `# 6. TERMINATION PROTOCOL` & `# 7. OBJECTIVE` (2,179 → ~1,150 ký tự)
- `# 6`: rút còn 4 gạch đầu dòng (~500 ký tự): `completed` chỉ sau khi kiểm tra màn cuối; `failed` khi bế tắc thật; báo cáo `output.md` đúng ngôn ngữ user, mở đầu 1 dòng kết luận + bảng Markdown khi so sánh nhiều mục, giữ nguyên số liệu trên màn hình, không kể từng cú bấm.
- `# 7`: giữ nguyên hoàn toàn (prefix sharing + `USER RULES` + `rule_check`).

---

## 5. Ràng buộc test cần bảo toàn khi sửa `flash_runner.md`

| File test | Điều kiện kiểm tra bắt buộc |
|---|---|
| `tests/unit/mcp/test_action_manifest.py` | Mọi tên tool nằm trong backtick ở `flash_runner.md` phải thuộc `ALL_KNOWN_TOOLS`. |
| `tests/unit/agents/test_prompt_assembly.py` | - Giữ `**App Launching**` (gate bởi `manage_app`).<br>- Giữ `**Loading & Transitions**` (gate bởi `wait_for_delay`) và `**State Drift & Progression Tolerance**`.<br>- Giữ `**Do not determine element coordinates based on guesswork.**`.<br>- Giữ `**Asking the user.**` và `"elements whose purpose you are unsure of"` (gate bởi `ask_user_choice`).<br>- `goal` nằm cuối cùng (`out.rstrip().endswith("**test goal**")`, `count == 1`).<br>- Cấm hardcode `Shopee`, `Grab`, `TikTok`, `Add to cart`, `Place Order`. |
| `tests/unit/mcp/test_compact_element_list.py` | - `compact_list=True`: giữ `` `[3] "Wi-Fi" 40,120,344,143` `` và `"(icon)"`.<br>- `compact_list=False`: giữ `` `[3] Text: 'Wi-Fi' | Bounds: ...` ``.<br>- Giữ cụm `"1-2 sentences"`. |
| `tests/unit/workflow/test_l1_l4_fixes.py` | Không được chứa `"at most 3 swipes"`. |

---

## 6. Điểm cần người phản biện soi kỹ (Câu hỏi mở)

1. **Dùng chung 1 bản rút gọn cho mọi model hay tách bản cho model nhỏ?**
   - Dùng chung 1 `flash_runner.md` rút gọn (~11.5–12.5 KB) giúp cả Gemini Flash (nhanh hơn, rẻ hơn) lẫn Qwen 8B, hay nên giữ thêm cờ/profile riêng nếu model lớn cần ví dụ `Common patterns` / `In-Feed Ads` dài?
2. **Độ dài tối thiểu của mục `In-Feed Ads` và `Read the whole page on forms`**:
   - Nếu rút `In-Feed Ads` từ ~1,200 ký tự xuống ~350 ký tự, có làm tăng nguy cơ bấm nhầm nút X giả trên quảng cáo ở các bài shop/news feed không?
   - Ở `Read the whole page on forms`, giữ ~700 ký tự đã đủ ngăn model bỏ sót lựa chọn bắt buộc bên dưới màn hình chưa?
3. **Bỏ `press_key("ENTER")` trong `Forms` + bật `situational_hints_in_tail`**:
   - Có app form nào cần `ENTER` thay vì `BACK + scroll` không? (Nếu chỉ bỏ trong prompt + thêm phản hồi từ code khi `press_key("ENTER")` không đổi màn hình ở lần 1 như L-084 đề xuất, các app tự nhảy ô khi bấm nút action key trên bàn phím vẫn hoạt động qua nút `Next`/`Done` được đánh số index).
   - Có nên bật `situational_hints_in_tail = true` mặc định trong `artemis/config/agent.py` (hoặc riêng trong `config/artemis.jsonc`) hay chỉ rút gọn Rule 5 trong `flash_runner.md`?
4. **Ngưỡng độ dài mục tiêu**:
   - ~11.5–12.5 KB (~2,700–3,000 tokens static) đã đủ gọn cho Qwen 8B (32k context) chưa, hay nên ép mạnh hơn nữa xuống ~6–8 KB bằng cách đẩy thêm phần `wait_*` chi tiết vào tool description và tail?


---

## 7. Phản biện bổ sung (Claude, 2026-12-01)

> Kết luận chung: **nên làm**, hướng đúng. Cần sửa 3 điểm trong kế hoạch và thêm bước đo trước/sau trước khi coi là xong.

### 7.1. Lập luận ở Mục 1 chưa chứng minh được "prompt dài làm loãng attention"
- `55eaa8ea` (❌) và `789ab125` (✅) có **đầu vào giống hệt** ở Turn 4 mà ra hành động khác nhau. Điều này cho thấy model **không tất định**
  (temperature 0 nhưng suy luận trên GPU/Ollama vẫn có thể lệch), chứ chưa chứng minh độ dài prompt là nguyên nhân. Cắt prompt *có thể*
  đẩy xác suất về phía hành động đúng, nhưng phải đo mới biết.
- `55eaa8ea` còn hỏng một phần vì **lỗi crash ở lời từ chối cục bộ** (`'ActionResult' object has no attribute 'screenshot_bytes'`, đã sửa
  ngay sau đó — xem L-084 bổ sung): chốt chặn đã bắt đúng cú bấm `[8]` nhưng model chỉ nhận thông báo lỗi chung. Không nên tính lần chạy này
  làm bằng chứng cho giả thuyết về độ dài prompt.
- Đề xuất sửa câu ở Mục 1 thành: "đầu vào giống hệt vẫn cho kết quả khác → model dao động; mục tiêu cắt giảm là giảm token/độ trễ chắc chắn
  và *kỳ vọng* tăng tỉ lệ đúng, sẽ kiểm chứng ở Mục 8".

### 7.2. Đoạn In-Feed Ads trong kế hoạch vẫn hardcode chữ (trái AGENTS.md 2.7)
- Mục 4 đề xuất giữ `"Sponsored"/"Ad"/"Quảng cáo"/"Tài trợ"`. Đây chính là kiểu danh sách chữ cứng đã bị loại ở phần ràng buộc người dùng.
- Viết lại theo hình thái UI: *"một thẻ trong danh sách trông khác các thẻ cùng loại và mang nhãn quảng cáo nhỏ; nút X vẽ trên ảnh của thẻ
  đó không phải nút đóng — cuộn qua; chỉ đóng khi là lớp phủ che màn hình, bằng nút đóng thật hoặc BACK"*.
- Lưu ý: `situational_hints_in_tail` (config `artemis/config/agent.py:974`, mặc định `False`) **mô tả** là dời cả quảng cáo lẫn chat ra tail,
  nhưng `detect_situational_tail_hints` (`history_context.py:979`) **hiện chỉ phát hiện ô soạn tin ở đáy**, không phát hiện quảng cáo. Nếu
  bật cờ này thì phần quảng cáo vẫn phải nằm trong system prompt (bản rút gọn), hoặc phải viết thêm bộ phát hiện quảng cáo theo cấu trúc.

### 7.3. Mỗi câu bị cắt phải đối chiếu với `docs/LOI_DA_GAP.md`
- Nhiều câu trong `flash_runner.md` được thêm sau một lỗi thật (L-0xx). Cắt câu mà lỗi đó chưa có code chặn/tail nhắc thì lỗi cũ có thể quay lại.
- Thêm vào kế hoạch một bảng trước khi sửa:

  | Câu/đoạn bị cắt | L-xxx liên quan | Thứ thay thế (code guard / tail notice / tool description) | Giữ bản rút gọn? |
  |---|---|---|---|
  | `press_key("ENTER")` để sang ô (Forms) | L-077, run 25b915a4 | — (chưa có) → cần phản hồi code ở 7.4 | Bỏ, thay bằng "đóng bàn phím rồi cuộn" |
  | Target not on screen / không thay phần tử khác | L-084 | `_mis_aimed_tap`, `_unseen_target_tap`, `_KEYBOARD_OPEN_NOTICE` | Giữ 1 câu |
  | Scroll edge / fixed layout | L-060, L-076, L-085 | header `[Scroll: …]`, `_check_scroll_on_fixed_screen` (launcher) | Bỏ phần giải thích |
  | Repeat tap không tác dụng | L-0xx (`_ineffective_taps`) | `Marked ○`, `[Already tried on this screen]`, `LoopGuard` | Giữ 1 câu |
  | Xem hết form trước khi xác nhận | AGENTS 2.8 | `_probe_unseen_content` (`runner.py:2302`, tự cuộn 1 lần trước khi nhận `completed`) | Giữ ~3 câu |
  | … (điền tiếp cho mọi đoạn bị cắt) | | | |

### 7.4. Bỏ ENTER khỏi prompt là chưa đủ — cần phản hồi từ code
- Prompt chỉ là lời khuyên; Qwen 8B có thể tự nghĩ ra `ENTER` khi muốn "bấm Done". Thêm vào executor (tổng quát, không theo app):
  `press_key` mà màn hình không đổi (XML + pixel) → lần đầu trả *"Key had no visible effect here. To reach a field hidden by the
  keyboard: close the keyboard (press_key BACK) and scroll."* thay vì để `LoopGuard` dừng cả task sau 3 lần.
- App nào thật sự dùng phím action của bàn phím để nhảy ô vẫn chạy: phím đó có trong danh sách phần tử (Next/Done giữ index khi bàn phím mở).

### 7.5. Trả lời các câu hỏi mở ở Mục 6
1. **Một bản chung cho mọi model.** Hai bản thì phải bảo trì song song và dễ lệch. Chỉ tách nếu Mục 8 cho thấy Gemini tụt.
2. **In-Feed Ads ~350 ký tự và Forms ~700 ký tự là đủ** nếu giữ đúng ý chính; phần "xem hết form" đã có `_probe_unseen_content` đỡ.
3. **Bỏ ENTER + thêm phản hồi code (7.4).** Bật `situational_hints_in_tail` cho Flash *sau khi* đo, vì hiện nó chỉ phủ phần chat (7.2).
4. **~12 KB là bước 1.** Ép xuống 6–8 KB chỉ sau khi bước 1 đo xong; cắt mạnh một lần thì khi tụt sẽ không biết do đoạn nào.

### 7.6. Rủi ro khác cần để ý
- **Prefix cache:** system prompt là phần tĩnh đầu cuộc hội thoại; đổi nội dung làm mất cache một lần (không sao), nhưng *không* được đưa
  chi tiết thay đổi theo lượt vào system prompt.
- **Tool description phình ra:** đẩy chi tiết từ prompt sang tool description không giảm token (tool schema cũng gửi mỗi lượt). Chỉ có lợi
  khi chi tiết đó gắn với tool có thể bị tắt (vd. `ask_user_choice`, `video_analyzer`), vì tool tắt thì description biến mất theo.
- **Test chỉ kiểm tra chuỗi:** `test_prompt_assembly.py` giữ tiêu đề, không kiểm tra hành vi. Pass test ≠ model vẫn làm đúng → bắt buộc Mục 8.

---

## 8. Phản biện lại & Điều chỉnh kế hoạch thực thi

> Ghi chú đối chiếu trực tiếp với `runner.py` và số đo bản render thực tế (`frozen` + `compact_list` + 17 tools = **24,513 ký tự / 3,918 từ**).

### 8.1. Sửa nhận định ở 7.3 về `_probe_unseen_content` (`runner.py:2302`)
- Kiểm tra `runner.py:2325`: `_probe_unseen_content` **chỉ kích hoạt khi model gọi `report_task_status(status="completed")`**, hoàn toàn **không** chạy trước khi model bấm nút Confirm / Submit / Save trên một form hay trang chọn tùy chọn.
- Vì vậy, `_probe_unseen_content` **không** thay thế được cảnh báo *"nút chính ở đáy chưa phải hết trang — phải cuộn xem hết các mục bắt buộc trước khi bấm xác nhận"* trong Rule 6. Ý này bắt buộc phải giữ rõ trong bản rút gọn của Rule 6.
- Bổ sung thêm vào bảng đối chiếu ở 7.3 các đoạn **chưa có code guard thay thế** nên không được cắt quá tay:

  | Đoạn trong `flash_runner.md` | Có code guard / tail thay thế? | Quyết định |
  |---|---|---|
  | **Time-Sensitive UI (`click_sequence`)** (Mục 2) | Chưa có tail tự phát hiện thanh/menu tự ẩn | Giữ gọn 2 câu kèm cú pháp `sequence=[[x1,y1],[x2,y2]]` |
  | **Rule 6 — Cuộn hết form trước khi bấm confirm** | `_probe_unseen_content` chỉ chặn lúc `completed`, không chặn lúc bấm Submit/Save | Giữ rõ ý "bottom CTA != end of page; scroll before confirm" |
  | **Rule 7 — Phân biệt `wait_*` (`my_action` vs `external`)** | Không có code guard sửa nếu model chọn nhầm `after="external"` hay `wait_for_delay` | Giữ bảng phân biệt 4 dòng ngắn gọn, cắt phần `*Common patterns:*` |

### 8.2. Siết điều kiện ở 7.4 cho phản hồi `press_key` không đổi màn hình
- Nếu **mọi** `press_key` không đổi màn hình đều trả về *"close the keyboard (`press_key BACK`) and scroll"* sẽ gây tác dụng ngược khi **bàn phím không mở** (ví dụ bấm `ENTER` ở ô tìm kiếm đã gửi xong hoặc bấm `BACK` ở màn chính — model sẽ bấm `BACK` thoát app).
- **Chốt điều kiện kích hoạt chính xác**: chỉ gắn gợi ý đóng bàn phím + cuộn khi **đồng thời** thỏa:
  1. `key in ("ENTER", "66", "TAB", "61")`, **và**
  2. Bàn phím đang thực sự mở (`any(el.get("is_keyboard") for el in elements)`).
- Ngoài trường hợp đó (ví dụ `ENTER` khi bàn phím đã đóng), chỉ trả thông báo trung tính *"Key had no visible effect here."*

### 8.3. Tận dụng chỗ trùng lặp để giảm token ròng (bổ sung cho 7.6)
- Đồng ý không chuyển text từ `flash_runner.md` sang tool schema luôn bind.
- Tuy nhiên, nhiều đoạn trong `flash_runner.md` (`click_sequence`, `search_history`, `replay_steps`, `get_step_screenshot`, `video_analyzer`, `ask_user_choice`) hiện **đang lặp lại lần thứ 2** những gì đã có sẵn trong tool declaration. Xóa bớt ở `flash_runner.md` (không phình tool schema) vẫn giảm token thực ngay lập tức.

### 8.4. Điều chỉnh tiêu chí đo ở Mục 9 (tránh fail oan ở các lượt dài)
- Tổng `prompt_tokens` ở Turn 4 (`~6,940`) bao gồm: **system prompt + tool schemas + screenshot + UI list + lịch sử các turn trước**.
- Nếu cắt `flash_runner.md` ~50% (giảm cố định ~2,500–2,700 tokens/lượt): ở Turn 1–4 tổng `prompt_tokens` giảm ~35–40%, nhưng ở các bài dài (Turn 10+, khi lịch sử tăng lên) tỉ lệ giảm trên *tổng* `prompt_tokens` chỉ còn ~20–30%.
- Vì vậy tiêu chí token nên đo trên **`prompt_tokens` ở Turn 1 (hoặc riêng `system_prompt_tokens`) giảm ≥ 40%** (hoặc mức giảm tuyệt đối **≥ 2,300 tokens/lượt**).

### 8.5. Thứ tự triển khai đề xuất (2 PR nhỏ, dễ cô lập)
1. **Bước A (Code guard `press_key` khi bàn phím mở)** — làm trước, có unit test riêng, xử lý dứt điểm lỗi `25b915a4` mà chưa động vào prompt.
2. **Bước B (Cắt giảm `flash_runner.md` xuống ~11.5–12.5 KB theo bảng 7.3 & 8.1)** — giữ toàn bộ test contract ở Mục 5, bỏ hẳn `press_key("ENTER")` ở Rule 4, viết lại đoạn quảng cáo theo hình thái UI (7.2), và đo A/B theo Mục 9.

---

## 9. Kiểm chứng trước/sau (đề xuất bắt buộc trước khi merge)

- **Bộ bài nhẹ, không dính app trả tiền** (3–4 bài): form Danh bạ (ô bị bàn phím che), bật/tắt một mục trong Cài đặt (danh sách dài cần cuộn),
  tìm kiếm trong một app, chọn một mục trong danh sách/lựa chọn.
- **Mỗi bài × 3 lần × 2 bản prompt** (cũ / rút gọn), cùng Qwen 8B; ghi: thành công/thất bại, số lượt, `prompt_tokens` (riêng Turn 1 và trung bình các lượt), thời gian mỗi lượt.
- **Chia đợt nhỏ, nghỉ giữa đợt** (máy dễ hết RAM khi chạy Ollama dài).
- **Ổn định máy ảo trước khi đo:** trong buổi 01/12 máy ảo crash GPU 5 lần (`gfxstream … error null ctx` với `-gpu host`). Thử
  `-gpu swiftshader_indirect` cho các đợt đo.
- **Tiêu chí merge:** tỉ lệ thành công bản rút gọn ≥ bản cũ trên tổng số lần chạy; `system_prompt_tokens` / Turn-1 `prompt_tokens` giảm ≥ 40% (tương đương giảm ≥ 2,300 tokens/lượt). Nếu một bài tụt rõ → xem lại bảng 7.3 & 8.1 cho đoạn liên quan trước khi cắt tiếp.

---

## 10. Phản biện vòng 2 (Claude, 2026-12-01)

> Đồng ý với 8.1 (tôi đã nói quá ở 7.3: `_probe_unseen_content` chỉ chạy lúc `completed`, không chạy trước Submit/Save — Rule 6 phải giữ ý
> "nút đáy chưa phải hết trang"), 8.3 và thứ tự A → B ở 8.5. Bổ sung 5 điểm:

### 10.1. Số liệu token thật: phần tĩnh chiếm gần hết mỗi lượt, kể cả lượt dài (sửa 8.4)
- Trace `789ab125` (Qwen 8B, `frozen`, `compact_list`): `prompt_tokens` theo lượt = 6,744 · 6,827 · 6,807 · 6,940 · 7,081 · 7,245 · 7,394 · 7,589.
  Lịch sử chỉ tăng ~120 token/lượt; ảnh 768 px ~400 token; UI list ~150–250 token. → **system prompt + tool schema ≈ 6,000 token ở mọi lượt.**
- Hệ quả: cắt ~2,600 token tĩnh vẫn giảm ~33% tổng `prompt_tokens` ở lượt 10 (~7,800 token), không tụt xuống 20% như 8.4 lo. Giữ tiêu chí
  8.4 (đo Turn 1 / giảm tuyệt đối ≥ 2,300 token) nhưng **đo luôn tách riêng tool schema**: render prompt + `tools_declaration` và đếm
  token bằng tokenizer của Qwen (hoặc một lần gọi chỉ có system + tools). Nếu tool schema tự nó đã ~2,000 token thì mục tiêu "−40%" khó đạt
  chỉ bằng cắt `flash_runner.md` → cần biết trước để đặt kỳ vọng đúng.
- Đo thêm **`llm_s` mỗi lượt** (đang 10–16 s với Qwen/Colab): lợi ích thật với người dùng là thời gian, không phải số token.

### 10.2. Điều kiện ở 8.2 cần thêm 2 chỗ chặt
1. **ENTER thật sự có tác dụng nhưng chậm** (ô tìm kiếm gửi truy vấn, kết quả tải sau khi đã chụp xong) → bị coi là "không đổi" và model bị
   khuyên đóng bàn phím + cuộn sai. Chỉ đưa gợi ý "đóng bàn phím rồi cuộn" từ **lần không tác dụng thứ 2 trên cùng chữ ký màn hình**; lần 1
   trả câu trung tính *"Key had no visible effect here."* — vẫn trước ngưỡng 3 lần của `LoopGuard`.
2. Tính "không đổi" bằng cùng bộ so sánh mà executor đang dùng cho tap (XML + pixel, bỏ nhiễu status bar), sau settle — không so ảnh thô.
- Lưu ý BACK: không đưa `BACK` vào danh sách phím được gợi ý khi bàn phím đã đóng (8.2 đã nêu) — và cũng **không** gợi ý `BACK` khi
  `is_keyboard` không có trong danh sách hiện tại.

### 10.3. `LoopGuard` đang dừng cứng cả task — cân nhắc 1 lượt cảnh báo trước khi dừng
- Cả 3 lần thất bại trong buổi (`25b915a4`, `55eaa8ea`, `561ca3db`) đều kết thúc bằng `Loop detected … the run was stopped`. Model không
  được báo trước. Theo tinh thần soft handover (AGENTS 2.3), lần lặp thứ 2 nên trả cảnh báo kèm số lần (*"lần 2 cùng hành động trên cùng màn
  hình, không tác dụng; lần nữa sẽ dừng task"*), lần 3 mới dừng. Việc này nằm ngoài phạm vi cắt prompt → để thành **Bước C** riêng, đo cùng Mục 9.

### 10.4. Mục 9: 3 lần × 4 bài chỉ phát hiện được chênh lệch lớn
- 12 lần mỗi bản prompt: khác biệt 1–2 lần thành công là nhiễu (đã thấy cùng đầu vào cho kết quả khác). Ghi rõ trong kế hoạch: **chỉ kết
  luận "tốt hơn/tệ hơn" khi chênh ≥ 3/12**; còn lại coi là "không phân biệt được" — khi đó quyết định dựa trên token/thời gian (10.1).
- Cố định đầu vào: cùng ảnh máy ảo (snapshot AVD hoặc xoá dữ liệu Danh bạ test trước mỗi lần), cùng thứ tự bài, xen kẽ bản cũ/mới
  (cũ-mới-cũ-mới) để Colab nóng/nguội không lệch về một bên.
- Lưu bản prompt đã render của mỗi bên (`prompt_old.txt`, `prompt_new.txt`) và bảng kết quả vào Mục 1 của `KE_HOACH_TOI_UU_ARTEMIS.md`.

### 10.5. Kiểm tra render ở cả hai chế độ lịch sử
- Mục 8 đo bản `frozen`; template có nhánh `history_mode` (`scrub`/`frozen`) và `compact_list`. Sau khi cắt, thêm 1 test nhỏ render đủ
  4 tổ hợp (`frozen|scrub` × `compact_list True|False`) với bộ tool đầy đủ và bộ tool tối thiểu, kiểm tra: render không lỗi, không còn
  chuỗi cấm (`press_key("ENTER")` trong mục Forms, các tên app/nút ở test hardcode), và độ dài ≤ ngưỡng mục tiêu — để lần sửa sau không
  âm thầm phình lại.

### 10.6. Thứ tự đề xuất cập nhật
1. **A** — phản hồi `press_key` không tác dụng khi bàn phím mở (8.2 + 10.2), có unit test.
2. **B** — cắt `flash_runner.md` theo 7.3/8.1, thêm test render 10.5, đo Mục 9 với cách đếm 10.1 và ngưỡng 10.4.
3. **C** — cảnh báo trước khi `LoopGuard` dừng (10.3), đo riêng.

---

## 11. Chốt phương án cuối sau phản biện vòng 2–3 (2026-12-01)

> Hai bên đã đối chiếu lại `loop_guard.py`, `action_executor.py`, `runner.py`, và trace `25b915a4`/`55eaa8ea`/`561ca3db`/`789ab125`. Tất cả điểm dưới đây đã thống nhất:

### 11.1. Các điểm đã kiểm chứng & bỏ khỏi phạm vi
- **Bỏ Bước C (`LoopGuard` cảnh báo trước khi dừng):** `artemis/agents/flash/loop_guard.py` đã có sẵn `WARN_AT = 2` (`[Loop warning] ... One more identical repetition stops the run.`) và `STOP_AT = 3`. Cả 3 trace `25b915a4` (`ai_io.log:1527`), `55eaa8ea` (`ai_io.log:3704, 4060`), `561ca3db` (`ai_io.log:3051`) đều đã nhận cảnh báo này trước khi dừng.
- **Giữ nguyên khóa `after:{self.prev}` (`loop_guard.py:89`):** đây là chủ đích để không chặn nhầm các ca sửa form xong rồi bấm lại nút Confirm; thực tế trace `25b915a4` chạy 4 lượt `ENTER` (`T4`–`T7` trong `turns.jsonl`, không phải 6 lượt).
- **Không đụng vào `LoopGuard` ở Bước A:** `loop_guard.note(...)` chỉ nhận cây thô (chưa gắn cờ `is_keyboard`), trong khi executor đã có `obs.elements` (có `is_keyboard`) và `screen_unchanged` ngay sau lệnh đầu tiên. Chỉ xem xét sửa `[Loop warning]` nếu đo sau Bước A vẫn thấy model lặp sau khi nhận gợi ý.

### 11.2. Chốt đặc tả Bước A — Phản hồi `press_key` vô hiệu trong `ActionExecutor`
- **Điều kiện kích hoạt (tái sử dụng dữ liệu sẵn có sau settle ở `action_executor.py`):**
  1. Lệnh là `press_key` và màn hình không đổi (`screen_unchanged == True`, kết hợp XML signature + image dHash có sẵn).
  2. Chuẩn hóa phím (`str(args.get("key") or args.get("keycode") or "").strip().upper().removeprefix("KEYCODE_")`) nằm trong nhóm phím chuyển ô / xác nhận: `{"ENTER", "66", "TAB", "61", "DPAD_DOWN", "20"}`.
     - **Không** áp dụng cho `BACK` / `HOME` / phím điều hướng thoát.
     - **Không** đưa `NEXT` vào danh sách (Next/Done trên bàn phím là nút IME có số thứ tự trong danh sách phần tử, không phải keycode Android qua `press_key`).
  3. Danh sách phần tử mới (`obs.elements`) có phần tử mang `is_keyboard` (tức bàn phím đang mở). Nếu không có `is_keyboard`, giữ nguyên câu trung tính và tuyệt đối **không** gợi ý `BACK`.
- **Hành vi ngay từ lần đầu (không chờ lần 2):** thay hậu tố trung tính `" (no visible change)"` bằng gợi ý hai nhánh để bao phủ cả Search chậm lẫn Form dài:
  - Nếu đang chờ kết quả tìm kiếm → chờ thêm một nhịp (`wait_*`).
  - Nếu muốn chuyển sang ô khác trên form → đóng bàn phím rồi cuộn, không bấm lặp lại phím này.
- Các trường hợp `press_key` khác giữ nguyên `" (no visible change)"`.
- Kèm unit test xác nhận cả 4 trường hợp: nhóm phím trên + `screen_unchanged` + `is_keyboard` → ra gợi ý 2 nhánh; cùng điều kiện nhưng `BACK` → giữ trung tính; `KEYCODE_ENTER` / `"66"` / `DPAD_DOWN` / `"20"` / `TAB` / `"61"` → chuẩn hóa khớp; không có `is_keyboard` → giữ trung tính.

### 11.3. Chốt đặc tả Bước B — Cắt `flash_runner.md`, test render & chuẩn đo Mục 9
- **Cắt prompt** theo bảng `7.3` + điều chỉnh `8.1` (giữ Rule 6 "nút đáy chưa phải hết trang", giữ nguyên toàn bộ chuỗi contract ở Mục 5, bỏ gợi ý `press_key("ENTER")` ở mục Forms, viết lại mục quảng cáo theo hình thái UI ở `7.2`).
- **Thêm test render (theo `10.5`):** render đủ 4 tổ hợp (`frozen|scrub` × `compact_list True|False`) với bộ tool đầy đủ và tối thiểu; xác nhận render không lỗi, không còn chuỗi cấm (`press_key("ENTER")` ở mục Forms), và tổng độ dài ký tự `≤` ngưỡng mục tiêu.
- **Chuẩn đo Mục 9 (gộp `10.1` + `10.4`):**
  1. Đếm tách riêng token của `system_prompt` và `tools_declaration` (13 tool lõi hiện đã ~15.6 KB JSON) để đặt kỳ vọng tỷ lệ giảm sát thực tế thay vì chỉ nhìn tổng `prompt_tokens`.
  2. Ghi `prompt_tokens` (Turn 1 và trung bình) + `llm_s` mỗi lượt (**tách Turn 1 với Turn ≥ 2** để phân biệt chi phí prefill với thời gian decode).
  3. Chạy 3 lần × 4 bài × 2 bản xen kẽ **cũ–mới–cũ–mới**, xóa dữ liệu test / khôi phục snapshot AVD trước mỗi lần; **chỉ kết luận bản mới tốt/tệ hơn về tỷ lệ pass khi chênh `≥ 3/12`**, nếu ngang nhau thì quyết định theo token và `llm_s`.
  4. Lưu prompt đã render (`prompt_old.txt`, `prompt_new.txt`) và bảng kết quả để đối chiếu.

### 11.4. Thứ tự thực thi cuối
1. **Bước A:** Phản hồi `press_key` vô hiệu trong `ActionExecutor` + unit test (làm trước, kiểm tra dứt điểm lỗi kiểu `25b915a4`).
2. **Bước B:** Cắt `flash_runner.md` + test render 4 tổ hợp + chạy benchmark Mục 9.
