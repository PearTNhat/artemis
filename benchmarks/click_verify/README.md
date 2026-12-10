# Click verify benchmark

Câu hỏi: **một VLM nhỏ có xác nhận được "điểm sắp bấm đúng là phần tử AI muốn bấm" không?**
Dùng làm chốt chặn trước khi bấm, nhất là khi màn hình đổi giữa lúc AI quyết định và lúc bấm thật.

## Tổng hợp những gì đã test (cập nhật 2026-12-08, sau khi sửa cách chấm)

`report.html` (sinh bằng `make_report.py`) **chỉ hiển thị các cách được giữ lại**. Các cách còn lại chỉ ghi ở đây.
Số liệu trên 352 mẫu: `pos` 118 (phải cho qua), `wrong` 116 (nhắm nhầm phần tử bên cạnh, phải chặn), `changed` 118 (màn đã đổi, phải chặn).

| Cách | Đúng | Để lọt cú bấm sai | Chặn nhầm cú bấm đúng | Trung vị | Kết luận |
|---|---|---|---|---|---|
| **UI-Venus-1.5-2B full → từ chối thì hỏi lại crop + instruction** | **93.2%** | 8/234 | **16/118** | 0.94s (1.36 lượt) | **Giữ** — cách tốt nhất |
| **UI-Venus-1.5-2B full + nhãn** (`ground_venus --view full`) | 90.9% | **5/234** | 27/118 | 0.91s | **Giữ** |
| **UI-Venus-1.5-2B crop + nhãn** (`ground_venus`) | 89.2% | 9/234 | 29/118 | 0.87s | **Giữ** |
| **OpenCV tìm mảnh ghép `context`, ngưỡng 0.9** (`bench_template.py`) | same 118/118, cuộn 15% đúng chỗ mới 110/118, changed chặn 118/118 | 0 ca nguy hiểm / 944 lần cuộn | — | ~23ms | **Giữ** — cho màn đổi / cuộn, không phát hiện nhắm nhầm |
| UI-Venus crop / full + `--desc instruction` (1 lượt) | 89.2% / 90.9% | 9 / 8 | 29 / 24 | ~0.9s | Bỏ khi đứng một mình: sửa được nhãn ẩn nhưng hỏng câu có vị trí; chỉ dùng làm lượt hỏi lại |
| GUI-Owl-1.5-2B (`ground_owl`, 344 mẫu) | 84.0% | 28/226 | 27/118 | 1.16s | Bỏ — thua UI-Venus mọi nhóm, chậm hơn; đã gỡ khỏi Ollama |
| Qwen3-VL-2B `ground` (không vòng đỏ) | 82.7% | 56/234 | **5/118** | 1.10s | Bỏ — luôn trả một điểm nên lọt nhiều ca màn đổi (`changed` chặn 78/118) |
| Qwen3-VL-2B `ground --jitter 0.3` | 81.8% | 57/234 | 7/118 | 1.11s | Bỏ — chỉ là kiểm tra thiên lệch "giữa ảnh": không có |
| Qwen3-VL-2B `ground_null` (được trả `null`) | 83.2% | 53/234 | 6/118 | 1.08s | Bỏ — model không trả `null` lần nào |
| Qwen3-VL-2B `ground_ref` (ảnh mẫu + crop) | 61.4% | 122/234 | 14/118 | 1.13s | Bỏ — chỉ vào giữa ảnh, không so khớp thật |
| Qwen3-VL-2B `yesno` crop (vòng đỏ, hỏi YES/NO) | 87.5% | 13/234 | 31/118 | 0.89s | Bỏ — chặn nhầm nhiều, phán đoán yếu |
| Qwen3-VL-2B `yesno` both (full + crop) | 86.4% | 32/234 | 16/118 | 1.83s | Bỏ — chậm gấp đôi, lọt nhiều |
| Qwen3-VL-2B `seen` (mô tả rồi kết luận) | 82.4%* | 44/235* | 18/118* | 1.17s | Bỏ — đọc đúng chữ nhưng kết luận sai |
| OpenCV mảnh `bounds` / `square` | — | 1 / 3 ca nguy hiểm khi cuộn | — | ~20ms | Bỏ — có ca bấm sai chỗ khi nút giống nhau trượt vào chỗ cũ |
| MapGuard (OCR cả màn, không XML, `--dup --merge`) | bộ chính: `pos` 71/76, `wrong` chặn 46/75; holdout: `pos` 98/108, `wrong` 96/108 | — | — | — | Bỏ khỏi giao diện — chặn nhắm nhầm kém trên bộ chính |
| Qwen3-VL-4B / 8B | — | — | — | — | Chưa test: 4B quá nặng cho laptop, 8B chỉ chạy trên Colab |

\* số từ lần chạy đầu (bộ mẫu v1, trước khi sửa cách chấm); không chạy lại.

**Đã cân nhắc nhưng chưa test** (2026-12-07): MAI-UI-2B, Holo-3.1-0.8B, Sico-GUI-0.8B/2B (Microsoft, 12/2026). Chỉ thử nếu UI-Venus
vẫn chặn nhầm quá nhiều hoặc cần nhanh hơn (Holo-3.1-0.8B đầu tiên).

**Hạn chế đã biết của bộ test:** nhóm `changed` lấy màn của app khác nên dễ hơn thực tế; 50/118 bài là máy ảo
(Settings, Clock); cách "hỏi lại khi từ chối" được chọn trên chính bộ này → cần kiểm lại trên holdout với mô tả đích thật của AI.

Chi tiết từng thử nghiệm theo thứ tự thời gian ở các mục dưới (số trong các mục cũ là **trước** khi sửa cách chấm ngày 2026-12-08).

## Dữ liệu

Dựng từ `benchmarks/payload_grounding/` (118 cú bấm thật từ trace ARTEMIS: Clock, Shopee, Grab, YouTube,
Play Store, Settings…). Không cần `traces/`. Mỗi bài sinh 3 mẫu:

| Biến thể | Cách tạo | Đáp án đúng |
|---|---|---|
| `pos` | vùng cắt quanh tâm phần tử đích (khớp `accept`, hoặc tâm `accept_box` với đích không nhãn) | YES |
| `wrong` | vùng cắt quanh phần tử khác **gần nhất** trên cùng màn (có nhãn hoặc clickable, cách đích ≥ 6% bề ngang, không nằm trong/không chứa đích) | NO |
| `changed` | cùng toạ độ tương đối nhưng trên màn hình của **trace khác** (giả lập màn đã đổi), loại trừ nếu ở đó có phần tử trùng nhãn | NO |

Tổng **353 mẫu**: `pos` 118 (76 có chữ + 42 icon/không nhãn), `wrong` 117, `changed` 118.

- Mô tả đích gửi cho model: có nhãn → `the element labeled "<nhãn>"`; không nhãn → câu `instruction` của bài
  (vd. *"Open the overflow menu (three vertical dots) at the top right of the screen."*).
- Ảnh: cắt vuông cạnh **40% bề ngang màn hình** quanh điểm bấm (dịch vào trong nếu sát mép), resize **448×448**,
  vẽ **vòng tròn đỏ rỗng** tại điểm bấm (không che chữ). Xem mẫu trong `crops/`.
- Hạn chế đã biết: vài mẫu `changed` thật ra hợp lệ (màn kia cũng có nút back ở đúng chỗ), nên tỉ lệ "để lọt" ở
  nhóm này hơi bị tính oan cho model.

## Cách hỏi (`--prompt`)

- `yesno`: *"…A red circle marks the exact point an automation agent is about to tap. The agent wants to tap: {desc}.
  Is the red circle on that element? Answer with exactly one word: YES or NO."* (tối đa 8 token ra)
- `seen`: như trên nhưng bắt model mô tả trước rồi kết luận:
  `{"under_circle": "...", "match": true|false}` (tối đa 60 token ra)

Chấm: `ok = (pred == expect)`. Câu trả lời không đọc được tính là **cho qua** ở mẫu NO và **chặn** ở mẫu YES
(phía bất lợi cho model).

## Model đã test

| Model | Lượng tử hoá | Chạy ở đâu | Ghi chú |
|---|---|---|---|
| `qwen3-vl:2b-instruct` (1.7B) | Q4_K_M, 2.0GB VRAM | Ollama 0.40.16, laptop RTX 3050 6GB, RAM 15GB | `think: false`, `temperature 0`, `num_ctx 4096` |

Chưa test: `qwen3-vl:4b` (máy người dùng không chịu nổi khi chạy liên tục), `qwen3-vl:8b` (chạy trên Colab,
dùng `--url` để trỏ sang khi có tunnel).

## Kết quả (2026-12-07)

| Model / prompt | Đúng | Để lọt cú bấm sai | Chặn nhầm cú bấm đúng | Trung vị | p90 | Token vào |
|---|---|---|---|---|---|---|
| 2B / `yesno` | 82.2% | 20/235 (8.5%) | **43/118 (36.4%)** | 0.91s | 0.94s | ~1090 |
| 2B / `seen` | 82.4% | **44/235 (18.7%)** | 18/118 (15.3%) | 1.17s | 1.30s | ~1115 |

Chi tiết theo nhóm:

| Nhóm | `yesno` có chữ | `yesno` icon | `seen` có chữ | `seen` icon |
|---|---|---|---|---|
| `pos` (phải YES) | 48/76 | 27/42 | 62/76 | 38/42 |
| `wrong` (phải NO) | 68/75 | 34/42 | 56/75 | 30/42 |
| `changed` (phải NO) | 75/76 | 38/42 | 70/76 | 35/42 |

Thử thêm (tính lại offline từ kết quả `seen`, không gọi model): lấy chữ `under_circle` model đọc được rồi
**so nhãn bằng code** (chứa nhau hoặc giống ≥ 0.75) thay cho `match` của model, chỉ nhóm có chữ:
`pos` 51/76, `wrong` 59/75, `changed` 75/76 → bắt cú bấm nhầm khá hơn một chút nhưng chặn nhầm cú bấm đúng
nhiều hơn; không cứu được.

## Nhận xét

1. 2B **chưa đủ tin cậy làm chốt chặn tự quyết**: đổi cách hỏi chỉ chuyển lỗi từ "chặn nhầm" sang "để lọt",
   tổng sai vẫn ~18%.
2. Nhóm `changed` (màn đã đổi) là nhóm nó làm tốt nhất (113/118 với `yesno`) — nhưng đây cũng là nhóm so sánh
   XML / pixel bằng code làm được trong vài ms mà không cần model.
3. Lỗi điển hình ở `seen`: model **đọc đúng** chữ dưới vòng đỏ ("Timer", "Shorts", "5 Star Eats") nhưng vẫn
   kết luận `match: true` → khâu phán đoán yếu, không phải khâu nhìn.
4. Icon không nhãn đúng (`pos` icon) chỉ 27/42 với `yesno` → hay chặn nhầm nút icon.

## Thử cách hỏi "chỉ vị trí" (`--prompt ground`, 2026-12-07)

Không vẽ vòng đỏ. Model chỉ được hỏi *"Find this UI element: {desc}. Reply only JSON: {"point_2d": [x, y]}"*
(Qwen3-VL trả toạ độ tương đối 0..1000). **Code** quyết định: cho bấm nếu điểm model chỉ nằm trong phần tử nhỏ
nhất chứa điểm bấm (lề 1% bề ngang) hoặc cách điểm bấm ≤ `--tol` (mặc định 5% bề ngang). `--jitter 0.3` dịch
khung cắt ngẫu nhiên tới 30% cạnh để điểm bấm không luôn nằm giữa ảnh (kiểm tra thiên lệch "chỉ vào giữa").
Bộ dữ liệu bản `v2` có 352 mẫu (sau khi bỏ cú bấm nhầm rơi vào phần tử bị menu/sheet che).

| 2B, ảnh cắt 448px | `pos` (phải cho qua) | `wrong` (phải chặn) | `changed` (phải chặn) | Trung vị |
|---|---|---|---|---|
| `yesno` (v2) | 87/118 | 107/116 | **111/118** | 0.88s |
| `ground` | **110/118** | 102/116 | 80/118 | 1.10s |
| `ground --jitter 0.3` | 108/118 | 102/116 | 83/118 | 1.11s |
| `ground` VÀ `yesno` cùng đồng ý (tính offline) | 83/118 | **116/116** | 111/118 | ~2s |

- `ground` cho qua cú bấm đúng tốt hơn hẳn (93% so với 74%), kể cả icon (39/42).
- Điểm yếu của `ground`: khi đích **không có** trên ảnh (`changed`), model vẫn chỉ ra một điểm — thường là phần tử
  nằm đúng chỗ điểm bấm — nên lọt 38/118. Jitter không cải thiện → không phải do thiên lệch "giữa ảnh", mà do model
  luôn trả một điểm. Một phần mẫu lọt là nút back ở cùng vị trí trên màn khác (hợp lệ).
- Nhóm `changed` nên để code lo (so XML/bounds + pixel). Khi đó chỉ còn `pos` + `wrong`: `ground` cho qua 93% cú
  bấm đúng, chặn 88% cú bấm nhầm phần tử bên cạnh.

## Tìm mảnh ghép không dùng model + 2B `ground_null` / `ground_ref` (2026-12-07)

Chi tiết và bảng đầy đủ: mục 4 của `report.html` (sinh bằng `make_report.py`).

- `bench_template.py`: cắt ảnh nút từ màn lúc AI quyết định, tìm lại trên màn lúc bấm bằng `cv2.matchTemplate`
  (ALLOW / RETARGET / BLOCK). Màn lúc bấm được giả lập: nén lại JPEG, cuộn 3–30% chiều cao, màn khác.
  Mảnh `context` (khung + 5%), ngưỡng 0.9: giữ nguyên 118/118 cho bấm, cuộn 15% bấm đúng chỗ mới 110/118 (còn lại chặn),
  màn khác chặn 118/118, **0 ca nguy hiểm** trên 944 lần thử cuộn, ~23ms. `bounds` / `square` có 1–3 ca nguy hiểm
  (nút radio giống hệt nhau trượt vào chỗ cũ). Không phát hiện được AI nhắm nhầm phần tử bên cạnh.
- `--prompt ground_null` (cho phép trả `null`): model 2B **không trả `null` lần nào** → kết quả gần như `ground`.
- `--prompt ground_ref` (ảnh mẫu của nút + crop hiện tại): tệ hơn hẳn (wrong bị chặn 62/116) — model chỉ vào giữa ảnh 2.

## Model chuyên GUI cỡ 2B: UI-Venus-1.5-2B, GUI-Owl-1.5-2B (2026-12-07)

GGUF Q4_K_M của mradermacher, kéo bằng `ollama pull hf.co/mradermacher/<repo>:Q4_K_M` (~1.7GB kèm mmproj).
Dùng **prompt chấm điểm chính thức** của từng model; cả hai trả toạ độ 0..1000 và **được phép từ chối**:
- `--prompt ground_venus`: prompt từ `inclusionAI/UI-Venus` (`models/grounding/ui_venus1_5_gd.py`), từ chối → `[-1,-1]`.
- `--prompt ground_owl`: system prompt `computer_use` từ `X-PLUG/MobileAgent` (`Mobile-Agent-v3.5/grounding_and_kb/eval_grounding_benchmarks.py`),
  user = câu mô tả trần, từ chối → `terminate`.

Từ chối = chặn; còn lại chấm như `ground` (điểm trong phần tử dưới điểm bấm hoặc cách ≤ 5% bề ngang). Ảnh cắt 448px, 352 mẫu.

| Model / prompt | Đúng | Để lọt cú bấm sai | Chặn nhầm cú bấm đúng | `pos` | `wrong` | `changed` | Trung vị |
|---|---|---|---|---|---|---|---|
| qwen3-vl 2B `ground` | 83.0% | 52/234 | **8/118** | **110/118** | 102/116 | 80/118 | 1.10s |
| qwen3-vl 2B `yesno` | 86.6% | 16/234 | 31/118 | 87/118 | 107/116 | 111/118 | 0.88s |
| **UI-Venus-1.5-2B** `ground_venus` | **88.1%** | **9/234** | 33/118 | 85/118 | **110/116** | **115/118** | **0.87s** |
| GUI-Owl-1.5-2B `ground_owl` | 82.7% | 26/234 | 35/118 | 83/118 | 102/116 | 106/118 | 1.16s |

- UI-Venus **biết nói "không có"**: `changed` chặn 115/118 (2B thường chỉ 80/118), `wrong` icon 42/42.
  Chỉ để lọt 9/234 cú bấm sai — tốt nhất từ trước tới giờ.
- Điểm yếu chung: chặn nhầm ~28% cú bấm đúng. Với UI-Venus, 23/33 là **từ chối** (`[-1,-1]`) chứ không phải chỉ lệch —
  nhiều ở bài `hard_*` có mô tả dạng câu lệnh dài; có thể do vùng cắt 40% thiếu ngữ cảnh (chưa thử `--view full`).
- GUI-Owl kém hơn UI-Venus ở mọi nhóm, và chậm hơn (system prompt dài, ~1480 token vào).
- `--view full` (ảnh cả màn 540px, ~1120 token vào, 0.90s): đúng 88.6%, để lọt **6/234**, chặn nhầm 34/118
  (`pos` chữ 57/76 tốt hơn, icon 27/42 kém hơn) → **không giảm chặn nhầm**. 19 cú bấm đúng bị chặn ở cả hai cách nhìn,
  14 trong đó thuộc bộ `emu_*` (không có lệch toạ độ hệ thống: trung vị dx/dy ≈ 0, chỉ là model từ chối hoặc chỉ sang phần tử khác).
- Kết hợp (tính offline): crop **hoặc** full cho qua → `pos` 99/118, `wrong` chặn 108/116, `changed` 112/118;
  crop **và** full → chặn 116/116 + 118/118 nhưng chỉ cho qua 70/118; UI-Venus **hoặc** qwen 2B `ground` → `pos` 112/118
  nhưng `changed` tụt về 78/118 (qwen luôn trả một điểm).
- `--desc instruction` (gửi câu `instruction` của bài thay cho `the element labeled "X"`, 2026-12-08): tổng gần như
  không đổi (crop `pos` 86/118, full 84/118). Sửa được các nhãn content-desc không hiện trên màn ("Navigate up",
  "Show roots", "Layers", "Creation menu") nhưng làm hỏng ca khác: câu có vị trí tuyệt đối ("at the top right",
  "bottom center", "in the status bar") gây lạc hướng trên ảnh cắt, và câu dài kiểu "Enable Battery percentage…" bị từ chối.
  → Mô tả tốt nhất là **hình dạng/chữ của phần tử, không kèm vị trí trên màn**.
- Hỏi lại khi bị từ chối (tính offline, "lượt/cú bấm" = số lần gọi trung bình):

  | Cách | `pos` | `wrong` chặn | `changed` chặn | lượt/cú bấm |
  |---|---|---|---|---|
  | crop + nhãn (1 lượt) | 85/118 | 110/116 | 115/118 | 1.00 |
  | crop + nhãn; từ chối → full + nhãn | 95/118 | 110/116 | 112/118 | 1.55 |
  | **full + nhãn; từ chối → crop + instruction** | **95/118** | **114/116** | 112/118 | **1.36** |
  | crop + nhãn; từ chối → crop instr → full instr | 100/118 | 109/116 | 110/118 | 2.05 |

- Nếu chỉ dùng lời từ chối để chặn (bỏ qua so toạ độ), UI-Venus: `pos` 95/118, `changed` 114/118 nhưng `wrong` chỉ 55/116
  → vẫn cần so toạ độ để bắt cú bấm nhầm phần tử bên cạnh.

### Sửa cách chấm & bộ mẫu (2026-12-08) — các số ở trên là TRƯỚC khi sửa

- Chấm `ground*`: ngoài "điểm model nằm trên phần tử nhỏ nhất dưới điểm bấm" hoặc "cách ≤ 5%", nay cho qua khi điểm model
  và điểm bấm **trúng cùng phần tử clickable trên cùng** (`clickable_at`: clickable cuối cùng theo thứ tự cây chứa điểm,
  bỏ khung ≥ 25% màn). Trước đây model chỉ vào icon của một tab (ngay trên dòng chữ của chính tab đó) bị tính sai.
- Dựng mẫu `wrong`: loại phần tử cùng hành động với đích (dòng phụ trong cùng hàng Settings như "AndroidWifi", "83%").
  8 mẫu đổi điểm bấm (`emu_01/03/06/07/12/13/17`, `hard_08`) → chỉ 8 mẫu này được chạy lại cho mỗi cấu hình.
- `--rescore`: bỏ các dòng có điểm bấm không còn khớp bộ mẫu hiện tại và chấm lại `ground*` từ `pred_pt` đã lưu (không gọi model).

Số sau khi sửa (UI-Venus-1.5-2B): crop + nhãn `pos` 89/118, `wrong` chặn 110/116, `changed` 115/118, đúng 89.2%;
full + nhãn `pos` 91/118, `wrong` 115/116, `changed` 114/118, đúng 90.9%;
**full + nhãn, từ chối → crop + instruction: `pos` 102/118, `wrong` 115/116, `changed` 111/118, ~1.36 lượt**.
Qwen 2B `ground`: `pos` 113/118, `wrong` 100/116, `changed` 78/118. Bảng đầy đủ: mục 5 của `report.html`.

## Bộ nhớ khi chạy Ollama

Tiến trình `llama-server` của Ollama phình tới **~8GB RAM** dù model chỉ 2GB trong VRAM. Nguyên nhân: bộ đệm
prompt của llama.cpp, `--cache-ram` mặc định **8192 MiB**; mỗi request có ảnh mới nên bộ đệm không bao giờ
dùng lại mà chỉ tốn RAM. Script có `--min-ram` (mặc định 2.5GB): khi RAM trống thấp hơn ngưỡng thì gọi
`keep_alive: 0` để giải phóng model rồi mới gọi tiếp. Có thể tắt hẳn bằng biến môi trường
`LLAMA_ARG_CACHE_RAM=0` cho service Ollama (chưa thử).

## Chạy

```bash
# xem số mẫu + ảnh preview vào crops/
uv run python benchmarks/click_verify/bench_verify.py --build-only
# chạy (resume được theo id mẫu)
uv run python benchmarks/click_verify/bench_verify.py --model qwen3-vl:2b-instruct --prompt yesno
uv run python benchmarks/click_verify/bench_verify.py --model qwen3-vl:2b-instruct --prompt seen
uv run python benchmarks/click_verify/bench_verify.py --prompt ground [--jitter 0.3] [--tol 0.05]
# model trên Colab
uv run python benchmarks/click_verify/bench_verify.py --model qwen3-vl:8b-32k --url http://127.0.0.1:11435 --min-ram 0
# tổng hợp
uv run python benchmarks/click_verify/bench_verify.py --summary
```

Tham số: `--frac` (cạnh vùng cắt / bề ngang màn, mặc định 0.4), `--px` (cạnh ảnh gửi, 448), `--limit`,
`--pause` (giây nghỉ giữa các lần gọi, 0.3).

Kết quả: `results/<model>__<prompt>__f<frac>.jsonl`, mỗi dòng một lần gọi (`reply`, `pred`, `ok`, `wall`,
`in_tok`, `prefill`, `gen`, `load`).

## Gửi SVG thay cho ảnh (`--input svg`, 2026-12-08)

AI không nhận ảnh, chỉ nhận `screen_wire.svg` (bản rút gọn `wire_trim`) do `benchmarks/img_to_svg` tạo từ ảnh chụp
(OCR + OpenCV, không XML). 38/42 màn lấy từ `img_to_svg/report/output/`; 4 màn chưa có ở đó (`emu_s19`, `grab_s01/03/04`)
được tạo bằng đúng lời gọi `convert()` của `img_to_svg/make_report.py` và lưu ở `click_verify/svg/`.
Model chỉ trả `{"index": N}` (data-i) hoặc `{"index": null}`; **code** quyết định: cho bấm nếu điểm bấm nằm trong phần tử
được chọn, khung đó chồng ≥ 50% lên phần tử dưới điểm bấm (khung SVG do OpenCV cắt, không trùng khung XML), hoặc tâm của
nó qua `judge_q`. Code ở `svg_input.py`; báo cáo riêng `report_svg.html` (`make_report_svg.py`).

| Model | Đầu vào | Đúng | Để lọt cú bấm sai | Chặn nhầm cú bấm đúng | `pos` icon | Token vào |
|---|---|---|---|---|---|---|
| Qwen3-VL-2B | SVG `wire_trim` | 78.1% | 15/234 | **62/118** | 14/42 | ~2420 |
| Qwen3-VL-2B | ảnh crop (`ground`) | 82.7% | 56/234 | 5/118 | 39/42 | ~1080 |
| UI-Venus-1.5-2B | ảnh, full → hỏi lại | 93.2% | 8/234 | 16/118 | 36/42 | ~1110 |

- 2B đọc SVG chặn nhầm hơn nửa cú bấm đúng: 59/62 ca là **chọn nhầm data-i** (không phải từ chối), nặng nhất ở icon (14/42) —
  trong SVG icon chỉ còn là `<path>`, model 2B không biết đó là icon gì.
- Nhưng khi đích không có trên màn, nó trả `null` tốt (`changed` chặn 110/118), khác hẳn khi nhìn ảnh (78/118).
- Chưa chạy model chữ lớn hơn (8B / 35B) vì cần Colab: `--url http://127.0.0.1:11435` (Ollama) hoặc `.../v1` (llama-server).

## Làm giàu SVG chỉ từ ảnh (`--svg-enrich`, `--svg-ask`, `--ocr-clean`, 2026-12-08)

Ràng buộc: chỉ có ảnh, không có XML. Các bước chạy trên chính `screen_wire.svg`, code ở `img_to_svg/svg_enrich.py`:
- `group`: khối nút có `data-i` bọc icon/chữ nằm gọn bên trong → `<g data-i data-kind="button">`; icon ngay trên nhãn chữ → `<g data-kind="tab">`.
- `shape`: `data-shape` đặt bằng luật hình học trên đường vẽ (plus, close, arrow-left/right, search, more-vert/horiz, menu, play, chevron-*).
  Kiểm bằng nhãn XML (chỉ để đo): 82/294 icon được đặt tên, chưa thấy tên sai. Còn thiếu: micro, nhà, chuông, ảnh đại diện, icon riêng của app.
- `role`: `data-role` = top-bar / bottom-nav / floating-button theo vị trí.
- `--svg-ask yesno`: code tìm phần tử SVG dưới điểm bấm (không trúng gì thì lấy phần tử gần nhất cùng hàng), model chỉ trả `{"match": true/false}`.
- `--ocr-clean`: bỏ 4 ca có chữ của đích bị OCR đọc sai/bỏ sót (`svg_ocr_excluded.json`: case_02, case_09, emu_26, grab_07). Sửa OCR làm sau.

`qwen3-vl:2b-instruct`, cùng 341 mẫu:

| Cách | Đúng | pos cho qua | pos có chữ | pos icon | wrong chặn | changed chặn |
|---|---|---|---|---|---|---|
| SVG gốc, chọn data-i | 79.5% | 56/114 | 41/72 | 15/42 | 108/113 | 107/114 |
| + gộp nhóm | 79.2% | 56/114 | 44/72 | 12/42 | 108/113 | 106/114 |
| + tên hình icon | **81.2%** | 66/114 | 48/72 | 18/42 | **109/113** | 102/114 |
| + vai trò bố cục | 80.4% | 64/114 | 46/72 | 18/42 | 108/113 | 102/114 |
| SVG gốc, hỏi có/không | 75.4% | 57/114 | 45/72 | 12/42 | 93/113 | 107/114 |
| đủ 3 bước, hỏi có/không | 80.1% | **83/114** | **59/72** | **24/42** | 89/113 | 101/114 |

Đọc kết quả:
- Tên hình icon là bước có ích nhất khi hỏi chọn data-i; vai trò bố cục không giúp thêm.
- Hỏi có/không + làm giàu cho qua nhiều cú bấm đúng nhất (56 → 83), nhưng để lọt nhiều cú bấm sai hơn (5 → 24). Model 2B hay trả "match: true"
  cho icon không tên hoặc dòng chữ cạnh đích. Tổng độ đúng gần như không đổi (~80%).
- So với ảnh: UI-Venus-1.5-2B cho qua 104/118 và chặn 117/117. SVG cho model 2B vẫn kém xa; chỗ nghẽn là icon chưa có tên (24/42).
- Bước tiếp nếu tiếp tục hướng SVG: phủ thêm tên icon (so mẫu với bộ Material Icons), rồi chạy model lớn (35B-A3B) trên SVG đã làm giàu để biết trần.

`Qwen4-35B-A3B-Uncensored-Q4_K_M` (llama-server OpenAI, `enable_thinking: false`), cùng 341 mẫu đã bỏ ca OCR sai:

| Cách | Đúng | pos cho qua | pos có chữ | pos icon | wrong chặn | changed chặn | Thời gian (trung vị) |
|---|---|---|---|---|---|---|---|
| SVG gốc, chọn data-i | 89.4% | 94/114 | 60/72 | 34/42 | 106/113 | 105/114 | 2.6s |
| SVG gốc, hỏi có/không | 88.6% | **107/114** | 68/72 | **39/42** | 94/113 | 101/114 | 2.3s |
| + gộp nhóm + tên hình, chọn data-i | 91.8% | 95/114 | 60/72 | 35/42 | **110/113** | **108/114** | 3.3s |
| đủ 3 bước, hỏi có/không | **92.4%** | **107/114** | **69/72** | 38/42 | 105/113 | 103/114 | 3.2s |

Đọc kết quả 35B:
- 35B hơn 2B khoảng 10–12 điểm ở mọi cấu hình; khác biệt lớn nhất là nút icon (34–39/42 so với 12–24/42).
- Làm giàu SVG giúp 35B ít hơn 2B (+2–4 điểm), chủ yếu ở việc chặn cú bấm sai khi hỏi có/không (94 → 105/113).
- Cấu hình tốt nhất (đủ 3 bước, có/không, 92.4%) gần ngang UI-Venus-1.5-2B với ảnh (93.2%), nhưng UI-Venus vẫn chặn cú bấm sai tốt hơn
  (117/117 so với 105/113) và nhanh hơn (~1.2s trên laptop so với ~3s trên server).
- Kết luận: SVG đủ thông tin cho model lớn; chỗ nghẽn của 2B là model, không chỉ là SVG.
- Server: không có lỗi HTTP hay câu trả lời rỗng (4×341 lần gọi). Một số lần phải chờ hàng đợi (lâu nhất 58s ở `grab_03:changed`), không ảnh hưởng kết quả.

### Model 2B: hỏi bằng thẻ mô tả ngắn thay vì gửi cả SVG (`--svg-ask card`)

Code tìm phần tử SVG dưới điểm bấm, đổi nó thành một dòng chữ (loại, chữ trên phần tử, tên hình icon bằng lời, vai trò, vị trí
trên màn), rồi hỏi: `Wanted element: … / Tapped element: … / Is the tapped element the wanted element? Answer yes or no.`
Không gửi SVG, không prompt hệ thống, không bắt trả JSON (bản đầu có prompt hệ thống + JSON: model 2B trả "false" cho gần hết, 5/114).

`qwen3-vl:2b-instruct`, cùng 341 mẫu:

| Cách | Đúng | pos cho qua | pos có chữ | pos icon | wrong chặn | changed chặn | Token vào | Thời gian |
|---|---|---|---|---|---|---|---|---|
| Cả SVG đủ 3 bước, hỏi có/không (tốt nhất trước đó) | 80.1% | 83/114 | 59/72 | 24/42 | 89/113 | 101/114 | ~2.760 | 0.35s |
| Thẻ ngắn, SVG gốc | 79.8% | 79/114 | 47/72 | 32/42 | 93/113 | 100/114 | ~55 | 0.04s |
| **Thẻ ngắn, SVG đủ 3 bước làm giàu** | **83.3%** | **92/114** | 58/72 | **34/42** | **92/113** | 100/114 | **~60** | **0.05s** |

- Nút icon tăng từ 24 lên 34/42, ngang 35B đọc SVG gốc; prompt ngắn 45 lần, nhanh gấp 7 lần.
- Lỗi còn lại: icon chưa có tên hình (`icon shape unknown`), và model 2B vẫn trả "yes" cho vài cặp rõ ràng khác nhau
  ("Close" ↔ ba chấm dọc, "Start 5 minutes timer" ↔ cả thẻ timer).

### So chữ bằng code trước khi hỏi (`--precheck`) và thử model chữ khác

`--precheck` (chỉ với `--svg-ask card`, code ở `svg_input.precheck`) tự quyết, không gọi model, khi:
- phần tử bị bấm có chữ trùng chữ đích → đúng;
- phần tử bị bấm có chữ khác, và chữ đích nằm trên phần tử khác (không nằm trong ô bị bấm) → sai;
- icon bị bấm có tên hình mà nghĩa trái với mọi từ chỉ icon trong mô tả (ví dụ mô tả "close/clear/delete" mà hình là ba chấm) → sai.
Tự quyết 85/341 mẫu, 0 ca sai; mất dưới 1ms. Các mẫu còn lại vẫn hỏi model.

Cùng 341 mẫu, thẻ ngắn từ SVG đủ 3 bước làm giàu:

| Model | So chữ trước | Đúng | pos cho qua | pos icon | wrong chặn | changed chặn | Lần gọi model | Thời gian/lần |
|---|---|---|---|---|---|---|---|---|
| **UI-Venus-1.5-2B** | có | **87.7%** | 84/114 | 30/42 | **108/113** | **107/114** | 256 | 0.04s |
| UI-Venus-1.5-2B | không | 85.3% | 78/114 | 29/42 | 107/113 | 106/114 | 341 | 0.04s |
| qwen3-vl:2b-instruct | có | 85.3% | **95/114** | **34/42** | 95/113 | 101/114 | 256 | 0.05s |
| qwen3-vl:2b-instruct | không | 83.3% | 92/114 | 34/42 | 92/113 | 100/114 | 341 | 0.05s |
| qwen3:1.7b | có | 84.2% | 88/114 | 33/42 | 94/113 | **105/114** | 256 | 0.06s |
| qwen3:1.7b | không | 79.2% | 77/114 | 32/42 | 90/113 | 103/114 | 341 | 0.13s |
| llama3.2:1b | có | 78.0% | 50/114 | 10/42 | 108/113 | 108/114 | 256 | 0.04s |
| gemma3:1b | có | 63.6% | 99/114 | 33/42 | 61/113 | 57/114 | 256 | 0.05s |

- So chữ trước giúp mọi model (+2 đến +13 điểm), lợi nhất với model yếu.
- `llama3.2:1b` gần như luôn trả "No" (318/341), `gemma3:1b` gần như luôn trả "Yes": cả hai không dùng được.
- `qwen3:1.7b` (model chữ thuần) ngang `qwen3-vl:2b` khi có so chữ trước; `qwen3-vl:2b` vẫn nhỉnh hơn ở cú bấm đúng được cho qua.
- UI-Venus-1.5-2B (cũng là model đang tốt nhất khi gửi ảnh) đúng nhiều nhất với thẻ ngắn: chặn cú bấm sai tốt hơn hẳn (108 so với 95/113)
  nhưng cho qua ít cú bấm đúng hơn (84 so với 95/114), vì hay trả "no" (249/341). Chọn UI-Venus nếu ưu tiên không bấm nhầm;
  chọn qwen3-vl:2b nếu ưu tiên ít chặn oan.
- Dùng chung một model UI-Venus cho cả hai đường (ảnh và SVG) thì máy chỉ phải nạp một model.

`report_svg.html` chỉ hiện 6 lượt: UI-Venus-1.5-2B thẻ ngắn có so chữ trước, qwen3-vl:2b thẻ ngắn (có/không so chữ trước), qwen3:1.7b thẻ ngắn có so chữ trước, và 2 lượt 35B
làm mốc. Các lượt khác chỉ ghi trong README (danh sách giữ lại: `KEEP_RUNS` trong `make_report_svg.py`).
`gemma3:1b` và `llama3.2:1b` đã gỡ khỏi Ollama; file kết quả vẫn còn trong `results/`.

### Bộ test bổ sung (`--extra`, `extra_items.py`) và 4 model mới (2026-12-08)

Bộ cũ dễ hơn thực tế: cú bấm đúng luôn ở tâm, cú bấm sai cách đích ≥ 0.13 bề ngang, màn đổi luôn là app khác, và cách hỏi/luật
so chữ được chỉnh trên chính bộ đó. Bộ bổ sung sinh tự động từ cùng ảnh/XML (XML chỉ dùng để gán nhãn):
- `pos_off` (114): cú bấm đúng lệch tâm, 70% đường từ tâm ra một cạnh, vẫn trong cùng control.
- `wrong_near` (78): cú bấm sai trên control ngay cạnh đích (khe giữa hai khung ≤ 6% bề ngang; khoảng cách trung vị 0.11 bề ngang).
- `changed_same` (69): màn đổi trong cùng app (theo package/trace), bỏ ca mà chỗ bấm vẫn là đích hoặc cùng nhãn.
Đã soát bằng mắt 12 mẫu ngẫu nhiên.

Thẻ ngắn + so chữ trước, SVG đủ 3 bước làm giàu:

| Model | Tải | Bộ cũ (341) | Bộ bổ sung (261) | pos_off | wrong_near | changed_same | Gộp (602) |
|---|---|---|---|---|---|---|---|
| **gemma4:e2b** | 4.6GB | **89.1%** | **79.7%** | 72/114 | 75/78 | 61/69 | **85.0%** |
| UI-Venus-1.5-2B | 1.7GB | 87.7% | 78.9% | 70/114 | 75/78 | 61/69 | 83.9% |
| qwen3-vl:2b-instruct | 1.9GB | 85.3% | 78.5% | **77/114** | 69/78 | 59/69 | 82.4% |
| qwen3:1.7b | 1.4GB | 84.2% | 75.1% | 70/114 | 66/78 | 60/69 | 80.2% |
| granite4:1b | 3.3GB | 81.8% | 73.9% | 52/114 | 74/78 | **67/69** | 78.4% |
| qwen3.5:2b | 2.7GB | 82.4% | 72.8% | 72/114 | 63/78 | 55/69 | 78.2% |
| qwen3.5:0.8b | 1.3GB | 79.5% | 69.7% | 38/114 | **78/78** | 66/69 | 75.2% |

- Mọi model tụt 7–10 điểm trên bộ bổ sung: con số trên bộ cũ là lạc quan.
- Phần tụt chủ yếu ở `pos_off`. Với UI-Venus: 17/114 cú bấm lệch tâm rơi vào phần tử SVG khác với khi bấm đúng tâm (khoảng trống
  trong nút, dòng chữ phụ trong thẻ), nên thẻ mô tả sai phần tử. Lỗi nằm ở bước tìm phần tử dưới điểm bấm, không phải ở model.
- Luật so chữ trên bộ bổ sung: đúng 51/52 (sai `case_07:pos_off`: bấm vào thân thẻ món, chữ đích nằm ở tiêu đề cùng thẻ).
- gemma4:e2b hơn UI-Venus không có ý nghĩa thống kê (19 so với 12 mẫu, p = 0.28); hơn qwen3-vl:2b có ý nghĩa (p = 0.02).
  gemma4:e2b nặng hơn nhiều (4.6GB, ~2B tham số hiệu dụng). UI-Venus vẫn là lựa chọn hợp lý vì dùng chung được cho đường ảnh.
- qwen3.5:0.8b và granite4:1b gần như luôn trả "No"; qwen3.5:2b kém qwen3-vl:2b.

### Sửa bước tìm phần tử dưới điểm bấm và đặt tên icon theo Material Icons (UI-Venus-1.5-2B, thẻ ngắn + so chữ trước)

- Vùng chạm 48dp (`hit_element`, tag `__h3`): khung icon trong SVG chỉ bọc nét vẽ, nên icon được nới thành ô 48dp quanh tâm,
  chỉ khi icon là phần tử gần điểm bấm nhất (vùng chạm Android không đè lên control bên cạnh). Bản đầu (`__h2`) nới cả chữ nhỏ
  và không xét phần tử bên cạnh: lọt thêm cú bấm sai, luật so chữ quyết sai 6 lần.
- Tên icon (`--svg-enrich ...,icon`, `img_to_svg/icon_match.py`): cắt icon từ ảnh, so với 3.849 glyph của font Material Icons
  (filled + outlined, `img_to_svg/assets/material`), ~3.5ms/icon, chỉ nhận khi điểm ≥ 0.95.

| Cách | Bộ cũ | Bộ bổ sung | pos_off | wrong_near | Gộp (602) |
|---|---|---|---|---|---|
| Trước khi sửa | 87.7% | 78.9% | 70/114 | 75/78 | 83.9% |
| Vùng chạm 48dp v1 (`__h2`) | 86.5% | 79.7% | 76/114 | 72/78 | 83.6% |
| **Vùng chạm 48dp v2 (`__h3`)** | 87.4% | **80.1%** | **77/114** | 72/78 | **84.2%** |
| 48dp v2 + tên icon | 87.1% | 80.1% | 77/114 | 72/78 | 84.1% |

- Vùng chạm 48dp v2 lấy lại 7 cú bấm lệch tâm nhưng để lọt thêm 3 cú bấm sát bên: lợi ròng nhỏ (+0.3 điểm, trong sai số).
- Tên icon không giúp: icon khớp chắc (điểm 1.0: back, ba chấm, search, voicemail…) phần lớn đã có tên từ luật hình học;
  các icon đang gây lỗi (chuông, home, layers, avatar) khớp kém (chuông → "egg") nên bị ngưỡng loại.

### Trạng thái hiện tại

- Cấu hình đề xuất (model nhỏ, gửi SVG): UI-Venus-1.5-2B · `--svg-enrich group,shape,role --svg-ask card --precheck` (vùng chạm 48dp, tag `__h3`).
  Bộ cũ 87.4%, bộ bổ sung 80.1%, gộp 84.2%.
- `report_svg.html` chỉ hiện cấu hình này và mốc 35B (`KEEP_RUNS`), kèm bảng kết quả bộ bổ sung. Mọi lượt khác chỉ ghi trong README này;
  file kết quả vẫn ở `results/`.
- Model còn trong Ollama: `UI-Venus-1.5-2B`, `qwen3-vl:2b-instruct`. Đã gỡ: gemma3:1b, llama3.2:1b, qwen3:1.7b, qwen3.5:0.8b, qwen3.5:2b,
  granite4:1b, gemma4:e2b (gemma4:e2b đúng nhất, 85.0% gộp, nhưng là 4.6B tham số, ~3GB VRAM + ~2.9GB RAM, vượt yêu cầu ~2B).

### Gửi SVG thật thay cho câu mô tả (UI-Venus-1.5-2B, cả hai bộ test)

- `--svg-ask snippet`: gửi đoạn SVG cắt quanh điểm bấm (ô vuông 40% bề ngang, ~550–630 token) + toạ độ AI định bấm; model tự xem
  toạ độ rơi vào phần tử nào rồi trả yes/no.
- `--svg-ask element`: code tìm phần tử dưới điểm bấm (vùng chạm 48dp như `card`), gửi nguyên văn dòng SVG của phần tử đó (~120 token).

| Cách gửi | Bộ cũ | Bộ bổ sung | pos / pos_off cho qua | wrong / wrong_near chặn | Gộp (602) | Token |
|---|---|---|---|---|---|---|
| Đoạn SVG cắt + toạ độ, SVG gốc | 65.7% | 63.6% | 89/114, 89/114 | 40/113, 23/78 | 64.8% | ~557 |
| Đoạn SVG cắt + toạ độ, SVG làm giàu | 66.9% | 64.4% | 92/114, 90/114 | 42/113, 24/78 | 65.8% | ~625 |
| Đoạn SVG cắt + toạ độ, làm giàu + so chữ | 78.6% | 69.3% | 95/114, 91/114 | 78/113, 36/78 | 74.6% | ~629 |
| **Dòng SVG của phần tử bị bấm**, làm giàu + so chữ | 86.5% | 79.3% | 74/114, 70/114 | **111/113, 76/78** | 83.4% | ~120 |
| Câu mô tả (`card`), làm giàu + so chữ | 87.4% | 80.1% | 84/114, 77/114 | 107/113, 72/78 | **84.2%** | ~60 |

- Model 2B không tự so được toạ độ điểm bấm với khung `x/y/width/height` của từng phần tử: với đoạn SVG cắt nó trả "yes" cho ~một nửa
  mẫu, chặn được chỉ 40/113 cú bấm sai.
- Để code tìm phần tử dưới điểm bấm (việc hình học), model chỉ so nghĩa: gửi dòng SVG hay câu mô tả cho kết quả ngang nhau
  (83.4% so với 84.2%, trong sai số). Gửi dòng SVG chặn cú bấm sai tốt hơn, chặn oan cú bấm đúng nhiều hơn.

### Làm model 2B trả lời chuẩn hơn mà không train (UI-Venus-1.5-2B, thẻ ngắn + so chữ trước)

Xem từng ca sai: câu mô tả phần lớn đúng, nhưng model lệch về "no" (VD "Navigate up" ↔ "left arrow: back" vẫn trả no).
Thử 3 cách; Ollama 0.40 trả `logprobs`, nên mỗi lần gọi lưu thêm `p_yes` = P(yes)/(P(yes)+P(no)) ở chữ đầu tiên.

| Cách | Bộ cũ | Bộ bổ sung | Gộp (602) |
|---|---|---|---|
| Trả lời yes/no như cũ | 87.4% | 80.5% | 84.4% |
| **Quyết theo P(yes) ≥ 0.3** (ngưỡng chọn trên bộ cũ) | **88.0%** | **83.1%** | **85.9%** |
| + 5 ví dụ mẫu trong prompt (`--fewshot`), ngưỡng tốt nhất | 86.2% | 81.6% | 84.2% |
| + ngữ cảnh: chữ trong cùng thẻ / cùng hàng, vị trí tab (`--context`), ngưỡng tốt nhất | 86.8% | 82.0% | 84.7% |

- Ngưỡng 0.3 cho qua thêm 8 + 10 cú bấm đúng, để lọt thêm 3 + 3 cú bấm sai. Ngưỡng chọn trên bộ cũ vẫn tốt trên bộ bổ sung.
- Ví dụ mẫu làm model chặt tay hơn; ngữ cảnh không giúp (SVG thường không đánh số khung thẻ nên ít khi lấy được chữ trong thẻ).
- Phần còn lại chủ yếu là icon chưa có tên hình: cần bộ nhận dạng icon (train), xem đề xuất CNN nhận dạng icon.

### CNN nhận dạng icon (2.6M tham số, chỉ train trên font Material Icons)

Thử trước các model có sẵn trên 239 icon của 42 màn (không train): TinyCLIP-8M (thực tế 23M) gần như đoán bừa;
OmniParser v2 icon caption (Florence-2, 231M) sai hầu hết với icon vẽ từ SVG, đúng khoảng 1/3 với ảnh chụp, 2.1 s/icon trên CPU.
Cả hai đã xoá.

Tự train: `img_to_svg/train_icon_cnn.py` (cần torch, chạy ở env riêng), suy luận `img_to_svg/icon_cnn.py` (OpenCV DNN, không cần torch),
model ở `img_to_svg/assets/icon_cnn/` (`icon_cnn.onnx` 10MB, `classes.json`).
- Dữ liệu: 4 bộ font Material Icons (filled/outlined/round/sharp) → 2.050 lớp (tên trùng hình gộp chung), 6.315 hình gốc.
  Mỗi mẫu train làm hỏng hình như thật: vẽ nhỏ 12–56px, nhoè, nhiễu, ngưỡng dày/mảnh, vẽ lại từ đường viền giản lược
  (như `_icon_path`), thêm vòng tròn/khung nút. Không dùng ảnh chụp hay XML để train.
- Train 40 epoch trên RTX 3050: 20 phút, độ đúng trên mẫu kiểm tra sinh từ font 80.9%. Chạy: ~1ms/icon trên CPU.
- Chỉ đặt tên cho icon mà luật hình học chưa đặt (169/239 icon), ngưỡng xác suất 0.5: đặt tên được 50 (từ ảnh) / 42 (từ path SVG).
  Đúng nhiều: mic, search, voicemail, image, music note, movie, view list, backspace, lock, hotel (Bedtime), language (World Clock), dialpad, timer (Stopwatch).
  Sai: avatar → "run circle", vài icon riêng của app.

Kết quả cả chuỗi, UI-Venus-1.5-2B, thẻ ngắn + so chữ trước, P(yes) ≥ 0.3:

| Tên icon | Bộ cũ | Bộ bổ sung | Gộp (602) |
|---|---|---|---|
| Chỉ luật hình học | 88.0% | 83.1% | 85.9% |
| + CNN, mask từ ảnh chụp lúc chuyển đổi (`iconcnn`) | 88.9% | 83.5% | 86.5% |
| + CNN, mask từ path SVG (`iconcnnsvg`) | 88.9% | 83.5% | 86.5% |

- Sửa đúng 5 ca, làm sai 1 ca (McNemar p = 0.22): có lợi nhưng chưa có ý nghĩa thống kê.
- Mức tăng nhỏ vì phần lớn ca icon còn sai không phải do thiếu tên icon: mô tả kiểu câu lệnh theo vị trí
  ("fourth tab", "second variant thumbnail", "first alarm in the list"), nút gạt mô tả theo hàng, và điểm bấm rơi vào
  vùng SVG không có phần tử (ảnh món ăn, nút gạt bị thiếu) → thẻ ghi "nothing".

### Mô tả đích rõ ràng + CNN train lại + gửi SVG cắt theo khung

- **Mô tả rõ** (`--desc clear`, `desc_clear.json`): viết lại 118 ca theo chữ / hình nhìn thấy + chữ của hàng/thẻ,
  bỏ thứ tự ("tab thứ 4") và vị trí đơn thuần. VD "Open the fourth tab…" → `the "Stopwatch" tab (stopwatch icon)`.
- **CNN train lại**: thêm lớp `letter_avatar`, tên đọc được hơn (`control point` → `add circle outline`). Ảnh đại diện chữ
  cái vẫn chưa nhận đúng (CNN nghiêng về `run circle`), nhưng xác suất < 0.5 nên không còn ghi tên sai vào SVG.
  Tên icon giờ ghi thẳng vào SVG: `data-icon="mic"`. Các lượt `iconcnn` cũ ở trên dùng CNN bản trước.
- **SVG cắt theo khung** (`--svg-ask box`): gửi SVG thật của thẻ / hàng chứa điểm bấm (~300 token), phần tử bị bấm có
  `data-tapped="yes"`. Kém hơn thẻ ngắn: model 2B bị các dòng xung quanh kéo theo (VD bấm vào khung quảng cáo cạnh thẻ
  nhà hàng: thẻ ngắn P(yes)=0.03, SVG cắt P(yes)=0.56).

UI-Venus-1.5-2B, P(yes) ≥ 0.3, 602 ca:

| Cách | Bộ cũ | Bộ bổ sung | Gộp |
|---|---|---|---|
| Thẻ ngắn, mô tả cũ (tốt nhất trước đây) | 88.0% | 83.1% | 85.9% |
| Thẻ ngắn, mô tả rõ | 88.6% | 84.7% | 86.9% |
| SVG cắt theo khung, mô tả rõ (ngưỡng tốt nhất 0.5) | 84.5% | 78.9% | 82.1% |
| **Thẻ ngắn, mô tả rõ + tên icon CNN (path SVG)** | **89.7%** | **85.8%** | **88.0%** |

Cấu hình cuối so với tốt nhất trước: sửa đúng 30 ca, làm sai 17 ca (McNemar p = 0.08). Cú bấm đúng được cho qua 99/114
và 93/114 (lệch tâm); chặn cú bấm sai 104/113, sát bên 71/78; màn đổi 103/114, cùng app 60/69.

### Hỏi thẳng model 2B "icon này là gì?" từ SVG của riêng icon (`icon_ask.py`)

122 icon không chữ có nhãn XML (chỉ để chấm), mỗi icon gửi riêng `<path>` của nó: bản toạ độ màn hình (`raw`, ~170 token)
và bản chuẩn hoá về khung 24×24 như file icon trên mạng (`n24`, ~245 token). Kết quả `results/icon_ask*.jsonl`.

- Câu hỏi có kèm ví dụ ("back arrow, bell, plus, magnifier, three dots"): cả hai model gần như luôn trả "three dots"
  hoặc "plus" (UI-Venus `n24`: 112/122 là "three dots"; Qwen3-VL-2B: 122/122 "three dots"), tức là chép lại ví dụ.
- Câu hỏi không ví dụ: UI-Venus trả "a person walking", "a hand pointing", "a person icon", "battery icon";
  Qwen3-VL-2B trả "battery icon" (78–99/122) hoặc "settings". Không đúng icon nào một cách có chủ đích
  (dấu X, mũi tên back, kính lúp, micro đều thành "battery icon" / "a person icon").
- Kết luận: model 2B không đọc được hình từ đường path SVG, kể cả khi chỉ có một icon và toạ độ đã chuẩn hoá.
  Việc nhận hình phải do code (luật hình học) hoặc model nhìn ảnh (CNN vẽ path ra ảnh) làm.

### Dekho UI Classify Small: model nhận dạng icon có sẵn (không phải train)

[Dekho UI Classify Small](https://huggingface.co/shikhar-cs-eng/dekho-ui-classify-small) (MobileNetV4-Small, Apache-2.0,
14.502 nhãn, train cho icon máy tính). Chạy bằng ONNX + onnxruntime trên CPU (`img_to_svg/icon_dekho.py`,
model ở `img_to_svg/assets/dekho/`, 81MB), ~9ms/icon; khớp 40/40 với bản torch gốc.

Đặt tên 100 icon không chữ có nhãn XML (chấm bằng từ khoá theo nhãn XML):

| Cách đặt tên | Đúng | Có đặt tên | Đúng / đặt tên |
|---|---|---|---|
| Luật hình học | 41 | 42 | 98% |
| CNN tự train (path SVG) | 18 | 25 | 72% |
| Luật → CNN | 59 | 67 | 88% |
| Dekho trên ảnh chụp | 64 | 100 | 64% |
| Dekho trên hình vẽ từ path SVG | 50 | 100 | 50% |
| **Luật → Dekho ảnh chụp (≥ 0.95) → CNN** | **76** | 84 | **90%** |

Dekho nhận tốt: ba chấm, chuông, kính lúp, nhà, khoá, mũi tên back, micro, cast, X, hộp thư thoại, ảnh, nốt nhạc,
danh sách, %, đồng hồ cát. Sai: ảnh đại diện chữ cái ("t symbol"), bàn phím số, xoá lùi, icon riêng của app.

Cả chuỗi (UI-Venus-1.5-2B, thẻ ngắn + so chữ trước, mô tả rõ, P(yes) ≥ 0.3), enrich `icondekho`:

| Tên icon | Bộ cũ | Bộ bổ sung | Gộp (602) |
|---|---|---|---|
| Luật → CNN | 89.7% | 85.8% | 88.0% |
| **Luật → Dekho (ảnh chụp) → CNN** | **90.6%** | **86.2%** | **88.7%** |

So với cấu hình tốt nhất trước mọi thay đổi icon/mô tả (85.9%): sửa đúng 34, làm sai 17 (McNemar p = 0.024).
So với luật → CNN: sửa đúng 4, làm sai 0.

## Luồng chốt: 35B chọn phần tử trên SVG, code kiểm tra lại trước khi bấm (không model 2B, không XML)

1. **Nhận icon ngay lúc chuyển ảnh -> SVG** (`img_to_svg.convert(..., icon_names=True)`, mặc định bật,
   `img_to_svg/icon_names.py`): icon không chữ được cắt từ **ảnh thật**, Dekho (>= 0.95) -> CNN (>= 0.5),
   ghi `data-icon="..."` vào SVG. Thêm ~40ms/màn (trung vị; tối đa 0.19s). Chạy lại cả chuỗi kiểm cú bấm trên
   SVG mới (`--svg-enrich group,shape,role,named`, SVG ở `svg_named/`): **88.5%** (base 90.3%, extra 86.2%),
   ngang 88.7% của cách đặt tên sau khi tạo SVG.
2. **Kiểm tra "phần tử còn ở đúng chỗ"** (`img_to_svg/svg_recheck.py`, đo bằng `recheck_bench.py`): so SVG màn
   35B đã chọn (A) với SVG chụp lại ngay trước khi bấm (B), chỉ bằng code:
   - phần tử dưới điểm bấm: cùng loại, khung gần trùng (lệch <= 4% chiều ngang), cùng chữ (gần đúng, chịu lỗi OCR)
     hoặc cùng tên icon / hình;
   - ngữ cảnh: chữ cùng hàng và chữ thanh tiêu đề còn >= 60% (bỏ qua số: đồng hồ, bộ đếm, giá);
   - điểm bấm vào chỗ trống trên A: chặn nếu trên B có phần tử mới hiện ra, hoặc chữ cùng hàng đổi.
   Nhãn đúng/sai lấy từ XML (chỉ để chấm). Kiểm tra mất ~0.03ms; phần tốn là chuyển ảnh B sang SVG (~1.3s, OCR ~0.9s).

| Ca | Kỳ vọng | Cho qua nút điều hướng khi ngữ cảnh đổi | Chặn mọi ngữ cảnh đổi (`--no-nav`) |
|---|---|---|---|
| bench `changed` (màn app khác) | chặn | 116/118 | **117/118** |
| bench `changed_same` (màn khác cùng app) | chặn | 69/73 | **70/73** |
| traces: trước/sau cú bấm, phần tử XML đã đổi | chặn | 183/203 | **189/203** |
| traces: trước/sau cú bấm, phần tử XML vẫn còn | cho qua | 63/105 | 59/105 |
| traces: chụp lại cùng màn (24 ảnh khác nhau + 259 ảnh y hệt) | cho qua | 282/283 | 282/283 |

- Lọt còn lại chủ yếu: nút back / ba chấm giống hệt ở cùng chỗ và tiêu đề gần giống; phím bàn phím ("B", "F");
  một số do nhãn XML đổi mà màn nhìn không đổi.
- Chặn oan (phần tử còn nhưng tiêu đề / hàng đổi, OCR lệch khung) chỉ tốn một lượt 35B nhìn lại.
- Chưa đo: cùng màn có animation / video đang chạy (traces gần như chỉ có ảnh y hệt nhau cho ca chụp lại).

**So bằng ảnh thuần, không OCR/SVG** (`recheck_image_bench.py`, cùng bộ ca; traces giờ nhiều hơn: 1.135 ca):
qua nếu (a) ảnh cả màn 64×64 (che status bar) lệch trung bình < 2, hoặc (b) dải ngang cả chiều rộng quanh điểm bấm
**và** dải tiêu đề khớp `matchTemplate` > 0.95 (cho trượt ±8px) **và** cả màn không đổi lớn (lệch < 30, để bắt dialog
mở mà không làm tối nền). Còn lại: chặn. ~4ms/ca.

| Ca (775 ca có cả kết quả SVG) | Kỳ vọng | SVG (`--no-nav`) | Ảnh thuần |
|---|---|---|---|
| Màn app khác | chặn | 112/113 | **113/113** |
| Màn khác cùng app | chặn | 66/69 | **69/69** |
| Sau cú bấm, phần tử đã đổi | chặn | 189/203 | **200/203** |
| Chụp lại cùng màn | qua | **282/283** | 278/283 |
| Sau cú bấm, phần tử còn | qua | 59/105 | 61/105 |
| Thời gian | | ~1,3s (chuyển ảnh → SVG) | ~4ms |

Trên cả 1.135 ca: chặn 118/118, 73/73, 326/329; cho qua 447/454 (chụp lại), 94/158. Lọt còn lại: phím số trên bàn phím
(ảnh y hệt, nhãn XML đổi) và nút đếm tab. Ngưỡng chọn trên chính bộ này, cần bộ riêng để xác nhận; chưa có ca animation.

### Thử model nhận icon khác (ảnh thật): Dekho Medium, SigLIP 2 base

100 icon không chữ có nhãn XML (chấm theo từ khoá), ảnh cắt từ ảnh chụp:

| Model | Cỡ | Thời gian | Top-1 đúng (một mình) |
|---|---|---|---|
| Dekho Small (đang dùng) | 81MB | ~4–9ms CPU | 64 |
| Dekho Medium | 104MB | ~5ms CPU | 66 |
| SigLIP 2 base, chọn tên trong 9.367 tên icon | ~375MB | ~7ms GPU | 60 |
| SigLIP 2 base, so với kho 19.410 icon (Material, tabler, lucide, ionicons) | ~375MB + kho | ~7ms GPU | 60 |

Chuỗi (luật hình học trước):

| Chuỗi | Đúng | Đặt tên | Sai |
|---|---|---|---|
| **Luật → Dekho S ≥ 0.95 → CNN (đang dùng)** | 76 | 84 | 8 |

Ghi chú: bảng trên dùng CNN chạy trên path SVG. Với CNN chạy trên ảnh thật (như `icon_names.py`): luật → Dekho S → CNN 71 đúng / 7 sai; + Dekho M 72 / 8; + Dekho M + SigLIP 2 73 / 8.
| Luật → Dekho S → Dekho M ≥ 0.95 → CNN | 77 | 85 | 8 |
| Luật → Dekho S → SigLIP 2 kho ≥ 0.928 → CNN | 77 | 86 | 9 |
| Luật → Dekho M → Dekho S → SigLIP 2 kho → CNN | 78 | 87 | 9 |

Không model nào hơn rõ (+1–2 icon, trong sai số). 16 icon không model nào nhận đúng: ảnh đại diện chữ cái
(~7), logo riêng của app (YouTube Shorts ×3), 3 ca nhãn XML sai ("Close sheet" gán cho micro / cast / ba chấm).
Giữ Dekho Small + CNN. Hướng tiếp: luật "hình tròn có một chữ cái" -> ảnh đại diện; logo riêng của app chỉ có
XML (`content-desc`) mới đặt tên chắc được (xem `img_to_svg/KE_HOACH_GHEP_XML_VAO_SVG.md`).

### Chấm lại nhận icon theo HÌNH nhìn thấy (`make_report_icons.py` -> `report_100_icons_eval.html`)

Chấm theo nhãn XML là sai cách: XML ghi chức năng trong app ("You" cho ảnh đại diện chữ T, "Close sheet" của khung
cha cho micro / cast / ba chấm, "Update available" cho mũi tên lên trong vòng tròn, "Bedtime" cho giường mà Material
gọi là `hotel`). Gán bằng tay hình nhìn thấy cho 100 icon (`icon_visual_gt.json`); 4 logo / biểu tượng riêng của app
(Shorts ×3, ghim Google Maps) tách sang "cần XML". 96 icon được chấm; mọi model nhận trên ảnh cắt thật.

| Cách | Đúng /96 | Đặt tên | Sai |
|---|---|---|---|
| Luật → Dekho S ≥ 0.95 → CNN (đang dùng trong img_to_svg) | 76 | 78 | 2 |
| **Luật → Dekho S ≥ 0.95 → SigLIP 2 chọn tên** | **89** | 96 | 7 |
| Luật → SigLIP 2 chọn tên | 86 | 96 | 10 |
| SigLIP 2 chọn tên (một mình) | 78 | 96 | 18 |
| Dekho M / Dekho S / SigLIP 2 kho icon (một mình) | 68 / 67 / 66 | 96 | 28–30 |
| CNN (một mình) | 58 | 62 | 4 |
| SmolVLM-256M / moondream (Ollama) / OmniParser / TinyCLIP | 43 / 27 / 27 / 5 | | |

SigLIP 2 base: ~7ms GPU hoặc ~120ms CPU mỗi icon, ~1.6GB RAM (tên icon tính sẵn một lần). Lưu ý: đáp án hình do
người gán sau khi đã thấy dự đoán; chấm theo từ khoá nên khá rộng ("hourglass off" vẫn tính là đồng hồ cát).
moondream bản Ollama trả rỗng với câu hỏi "1 to 3 words", phải hỏi "Describe this icon in a few words".

Tăng tốc SigLIP 2 (CPU 4 luồng, ảnh icon lẻ / gộp 5):

| Bản | Một mình đúng /96 | Luật → Dekho S → SigLIP (đúng / sai) | CPU ms/icon | GPU ms/icon |
|---|---|---|---|---|
| base-patch16-224 fp32 | 78 | 89 / 7 | 116 / 109 | ~7 |
| **base-patch32-256 fp32** | 74 | **92 / 4** | **50 / 37** | ~4.5 |
| patch16 / patch32 int8 (quantize_dynamic) | 20 / 22 | hỏng | 72 / 28 | |

Nén int8 kiểu đơn giản làm hỏng hẳn (vector ảnh lệch vector chữ); không dùng.
