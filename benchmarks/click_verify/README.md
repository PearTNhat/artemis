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
