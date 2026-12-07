# Click verify benchmark

Câu hỏi: **một VLM nhỏ có xác nhận được "điểm sắp bấm đúng là phần tử AI muốn bấm" không?**
Dùng làm chốt chặn trước khi bấm, nhất là khi màn hình đổi giữa lúc AI quyết định và lúc bấm thật.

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
# model trên Colab
uv run python benchmarks/click_verify/bench_verify.py --model qwen3-vl:8b-32k --url http://127.0.0.1:11435 --min-ram 0
# tổng hợp
uv run python benchmarks/click_verify/bench_verify.py --summary
```

Tham số: `--frac` (cạnh vùng cắt / bề ngang màn, mặc định 0.4), `--px` (cạnh ảnh gửi, 448), `--limit`,
`--pause` (giây nghỉ giữa các lần gọi, 0.3).

Kết quả: `results/<model>__<prompt>__f<frac>.jsonl`, mỗi dòng một lần gọi (`reply`, `pred`, `ok`, `wall`,
`in_tok`, `prefill`, `gen`, `load`).
