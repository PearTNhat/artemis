# Model phân loại ô chọn (radio / checkbox / công tắc) — L-166

Luật hình học vẫn **tìm** ứng viên; model nhỏ (CNN 3 tầng, ~360k tham số, ONNX 1,4 MB, OpenCV DNN, không cần torch
lúc chạy) **đọc lại** từng ứng viên: `radio_off/on`, `check_off/on`, `switch_off/on`, `other`.
Ghép trong `choice_controls.classify_controls` (gọi trong `img_to_svg._shapes`, sau các luật, trước gắn nhãn):
- ô luật đã nhận: giữ kết quả luật, chỉ đổi khi model chắc ≥ 0.9 (`CNN_OVERRULE`);
- icon cỡ ô chọn **có dòng chữ ngay bên cạnh cùng hàng**: thành ô chọn khi model nói vậy ≥ 0.6 (`CNN_RESCUE`).
Không có file model → không đổi gì.

## Dữ liệu
- **Train** (không dùng ảnh app thật nào): `gen_data.py` vẽ trang HTML với ô chọn ngẫu nhiên (cỡ, màu, viền, bo góc,
  kiểu tick, nền sáng/tối, mờ, 3 kiểu công tắc) + icon Material / chữ cái / avatar làm lớp `other`, chụp bằng Chrome
  headless ở DPR 1.5–3.5; nhãn lấy từ chính trang. `real_negatives.py`: icon do bộ chuyển tìm trên 250 ảnh cũ trong
  `traces/images` (bỏ mọi ảnh thuộc bộ đo) làm thêm lớp `other`.
- **Đo** (không train): `eval_sets.py` — 343 ô app thật đã kiểm bằng mắt (`controls_bench/truth.json`), 196 ô của
  5 bộ CSS thật + 5 kiểu tự vẽ (`controls_bench/styles`), 781 icon không phải ô chọn trên 121 màn bộ đo.

## Chạy lại
```bash
uv venv /tmp/tenv -p 3.12 && VIRTUAL_ENV=/tmp/tenv uv pip install torch --index-url https://download.pytorch.org/whl/cpu
VIRTUAL_ENV=/tmp/tenv uv pip install numpy opencv-python-headless onnx pillow
/tmp/tenv/bin/python gen_data.py --pages 300 --seed 3 --out data/synth                       # ~12 phút
CHOICE_SMALL=0.35 /tmp/tenv/bin/python gen_data.py --pages 120 --seed 4 --out data/synth_small  # ô rất nhỏ
/tmp/tenv/bin/python audit_data.py && /tmp/tenv/bin/python show_data.py   # kiểm + trang duyệt — NGƯỜI DÙNG DUYỆT TRƯỚC KHI TRAIN
uv run python real_negatives.py --n 250                                 # ARTEMIS env, ~10 phút
/tmp/tenv/bin/python eval_sets.py && uv run python eval_sets.py --neg
/tmp/tenv/bin/python train.py --epochs 25 --synth synth,synth_small --neg real_neg3.npz --out <dir>  # epoch theo 10% ảnh vẽ để riêng
ARTEMIS_CHOICE_CNN_MODEL=<dir>/choice_cnn.onnx uv run python ../controls_bench/run_bench.py   # so với model đang dùng
uv run python simulate.py --thr 0.6 --override 0.9 [--width 540]        # luật vs luật + model trên toàn màn
```
Gặp kiểu ô chọn mới: thêm kiểu vẽ vào `gen_data.py` (hoặc ảnh cắt có nhãn) rồi train lại.

## Kết quả v2 (15/12/2026) — báo cáo `../report/bao_cao_model_va_bi_che.html` (`make_report.py`)
Quy ước nhãn theo **hình dáng nhìn thấy**: radio = tròn (đã chọn: có chấm); checkbox = vuông / bo nhẹ (đã chọn: có tick);
tròn có tick = checkbox đã chọn. Xem dữ liệu trước khi train: `show_data.py` → `../report/du_lieu_train_o_chon.html`.
Train: `train.py --synth synth --neg real_neg3.npz` (epoch cuối, không chọn theo bộ đo).

| Bộ đo | Chỉ luật | Luật + model v2 |
|---|---|---|
| App thật 343 ô, ảnh gốc — đúng / thừa | 342 / 0 | 342 / 0 |
| App thật 540 px — đúng / ô mờ / thừa | 323 / 7 trên 18 / 4 | **340 / 18 trên 18 / 2** |
| App thật 1080 / 1440 px — thừa | 2 / 3 | **1 / 2** |
| Ảnh cắt đúng chỗ (chỉ model): app thật / CSS lạ / icon thật không phải ô chọn | — | 343/343 · 156/196 · 772/781 |

Thời gian phần ô chọn: ~92 ms trung vị mỗi màn (model ~5 ms) trên ~2 s cả lượt.
Chỗ yếu: bước tìm ứng viên sót ô viền rất nhạt; checkbox tròn chưa chọn đọc là radio (quy ước); "chọn = chỉ viền dày".

## Kết quả v3c (15/12/2026) — model đang dùng
Quy ước hình dáng (người dùng chốt): **hình tròn luôn là radio** (đã chọn = có chấm; không tick; không tô kín trơn);
**checkbox luôn vuông / bo ≤ 30%** (đã chọn = tick nằm trong khung). Bộ đo CSS chấm theo cùng quy ước
(`../controls_bench/styles/convention.py`: 172 ô + 24 ô "ngoài quy ước" tính riêng). Kèm 3 sửa luật: tách nhãn OCR gộp,
tìm ô viền nhạt cạnh cột chữ (`../choice_candidates.py`), thống nhất loại theo nhóm.

| Bộ đo | v2 | v3c |
|---|---|---|
| App thật 342 ô — ảnh gốc: đúng / thừa | 342 / 0 | 342 / 0 |
| App thật — 540 px: đúng / ô mờ / thừa | 342 / 18 / 2 | 342 / 18 / 2 |
| CSS theo quy ước, toàn pipeline (chấm chặt) | 142 / 172 | **148 / 172** (158 sau khi thêm nhãn công tắc đặt trước chữ) |
| Ảnh cắt đúng chỗ: app thật / CSS / icon thật | 342 · 170 · 772 | 342 · 170 · **776** |

Vòng 3 (16/12, cùng model v3c, chỉ sửa luật — xem L-166): công tắc được model đọc lại trạng thái, công tắc sau chữ
cùng danh sách, ô nhạt lấy ô đã tìm làm mốc cột, đo lại khung ô bị chữ OCR nuốt; bộ chấm CSS ghép theo toạ độ.
Kết quả: **CSS 172 / 172**, app thật 342 / 342 ở ảnh gốc và 540 px, ô mờ 18 / 18, **thừa 0 / 0**.

Bị loại khi đo: v3 (bo góc checkbox ≤ 20%: checkbox mờ GrabFood ở 540 px thành radio), v3b (radio khoá tô xám:
chấm dấu ":" thành radio). Còn yếu: checkbox Chrome đã chọn có viền đen ngoài (khung kép).
