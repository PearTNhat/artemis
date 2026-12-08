# DANH SÁCH OCR MỚI CẦN TEST & MẪU BÁO CÁO SAU TEST (ARTEMIS)

> **File dữ liệu đã lọc:** [`ocr_can_test_da_loc.csv`](./ocr_can_test_da_loc.csv)  
> **Nguồn gốc:** Lọc từ [`100 repo OCR hỗ trợ tiếng Việt và tiếng Anh (2024–2026) - OCR repos.csv`](./100%20repo%20OCR%20h%E1%BB%97%20tr%E1%BB%A3%20ti%E1%BA%BFng%20Vi%E1%BB%87t%20v%C3%A0%20ti%E1%BA%BFng%20Anh%20(2024%E2%80%932026)%20-%20OCR%20repos.csv), loại bỏ các mục đã test trong [`KE_HOACH_TOI_UU_ARTEMIS.md`](./KE_HOACH_TOI_UU_ARTEMIS.md), các repo 0★/ít sao, link 404/401, model thiếu dấu tiếng Việt (kể cả `PP-OCRv6_medium_rec` thiếu 44/68 chữ có dấu), app GUI desktop và pipeline PDF không phù hợp UI mobile.

---

## 1. Mốc đối chứng đã đo sẵn (Baseline hiện tại trong `KE_HOACH_TOI_UU_ARTEMIS.md` Mục 1.6 & Bản 3.8)

| Bộ OCR đã test | Thời gian / màn (CPU) | Tiếng Anh đúng | Tiếng Việt có dấu đúng | Ghi chú |
|---|---|:-:|:-:|---|
| RapidOCR mặc định (`ch_PP-OCRv4`) | ~0.57 s (det 0.33 + rec 0.24) | 59% | 3% | Mất 99% dấu tiếng Việt |
| RapidOCR + `latin_PP-OCRv5_mobile_rec` (ONNX) | ~0.56 s (det 0.33 + rec 0.23) | **63%** | 19% | Đang làm fallback; thiếu 38 ký tự tiếng Việt |
| **RapidOCR + VietOCR `vgg_seq2seq` (ONNX)** | **~0.86 s** (det 0.42 + đọc ~9 dòng 0.26) | 59% | **56%** | **Đang dùng chính**; sai số/giá ở ~38% dòng có số |
| RapidOCR + VietOCR `vgg_transformer` | ~2.2 s (PyTorch) | — | 61% | Quá chậm |
| EasyOCR (`vi` + `en`, rec với RapidOCR det) | ~0.77 s (det 0.33 + rec 0.44) | 56% | 55% | Trọn bộ CRAFT ~9.5 s/màn (67% VI, 71% EN — quá chậm) |

---

## 2. Danh sách OCR mới cần chạy test (Ưu tiên 1 → 8)

### Nhóm A — Ưu tiên test trực tiếp (Chuyên Việt / Đa ngôn ngữ nhẹ / Baseline CPU)
1. **[#5] SenOCR-Vi** (`VietAlphaLabs/SenOCR-Vi`) — *679 downloads, Apache-2.0, 0.96B*
   - Link: https://huggingface.co/VietAlphaLabs/SenOCR-Vi
   - Cách test: Thử trên GPU (hoặc crop dòng khó: giá tiền, chữ trên nền ảnh) để so trực tiếp với `PaddleOCR-VL-1.6` và `VietOCR`.
2. **[#56] PaddleOCR-VL-1.6** (`PaddlePaddle/PaddleOCR-VL-1.6`) — *110,926 downloads / 594 likes, Apache-2.0, ~0.9B*
   - Link: https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6
   - Cách test: Đối chiếu song song với `SenOCR-Vi` trên màn hình app trộn tiếng Anh + tiếng Việt (Grab, Shopee).
3. **[#2] Vintern-1B-v3.5** (`5CD-AI/Vintern-1B-v3_5`) — *2,561 downloads / 123 likes, 1B, ⚠️ `CC-BY-NC-4.0` (phi thương mại)*
   - Link: https://huggingface.co/5CD-AI/Vintern-1B-v3_5
   - Cách test: Chạy GGUF qua **[#90] llama.cpp** (tham khảo **[#4] vintern-realtime-demo**) trên các dòng khó (số, giá tiền, dấu tiếng Việt).
4. **[#64] HunyuanOCR** (`Tencent-Hunyuan/HunyuanOCR`) — *2,102 ★, 1B, Tencent Community License*
   - Link: https://github.com/Tencent-Hunyuan/HunyuanOCR
   - Cách test: Kiểm tra khả năng text spotting (vừa ra toạ độ vừa đọc chữ) và độ chính xác dấu tiếng Việt qua vLLM hoặc `llama.cpp`.
5. **[#27 + #28 + #29] Tesseract + `tessdata_best` + `tesserocr`** — *77,828 ★ / 1,617 ★ / 2,182 ★, Apache-2.0 / MIT*
   - Link: https://github.com/tesseract-ocr/tesseract | https://github.com/tesseract-ocr/tessdata_best | https://github.com/sirfz/tesserocr
   - Cách test: Chạy trên CPU với model `vie+eng` từ `tessdata_best` trên cùng các crop dòng của RapidOCR det để chốt số liệu baseline (tách riêng nền sáng vs nền màu).

### Nhóm B — VLM tài liệu đa ngôn ngữ trên GPU (Lấy mốc so sánh & kiểm tra độ hợp với UI)
6. **[#59] dots.ocr** (`rednote-hilab/dots.ocr`) — *9,265 ★, MIT, 1.7B (có bản `dots.mocr` 03/2026)*
   - Link: https://github.com/rednote-hilab/dots.ocr
7. **[#58] MonkeyOCR** (`Yuliang-Liu/MonkeyOCR`) — *6,659 ★, Apache-2.0, 0.7B–3B*
   - Link: https://github.com/Yuliang-Liu/MonkeyOCR
8. **[#57] Chandra OCR 2** (`datalab-to/chandra`) — *12,821 ★, 5B, OpenRAIL-M (self-host thương mại cần license)*
   - Link: https://github.com/datalab-to/chandra
   - Mục đích: Đo mốc trần chất lượng tiếng Việt (82.6% trong benchmark của Chandra 2) trên ảnh screenshot ARTEMIS.

### Nhóm phụ trợ (Dùng kèm hoặc đối chiếu khi cần)
- **[#90] llama.cpp**: Runtime GGUF cho `#2 Vintern-1B-v3.5` và `#64 HunyuanOCR` — https://github.com/ggml-org/llama.cpp
- **[#4] vintern-realtime-demo**: Mẫu chạy `Vintern-1B` trên CPU — https://github.com/ngxson/vintern-realtime-demo
- **[#29] tesserocr**: Binding Cython cho `#27 Tesseract` — https://github.com/sirfz/tesserocr
- **[#91] OmniParser**: Chỉ test cho **dò icon không nhãn (O3)**, không phải OCR tiếng Việt — https://github.com/microsoft/OmniParser
- **[#83] InternVL** & **[#84] MiniCPM-V**: VLM đa năng (chỉ test nếu muốn so sánh thay thế `Qwen3-VL`).

---

## 3. Kết quả đo thực tế (2026-12-08 — RTX 3050 6GB + i5-12450HX)

> Bộ đo chuẩn: **14 màn hình thật (`screens_clean.json`, 228 dòng XML)** + **124 dòng chữ crop khớp 1-1 với XML (`tight_crops.json`: 60 VI có dấu, 36 có số/giá, 40 EN thuần)**. Phần trăm trong ngoặc là sau chuẩn hoá ký hiệu tiền `₫ == đ`.

| STT | Tên OCR | Phần cứng | Tốc độ | Đọc dòng (Tổng) | Đọc dòng VI | Đọc dòng Số/Giá | Đọc dòng EN | Toàn màn Recall | Kết luận |
|:-:|:--|:--|:--|:-:|:-:|:-:|:-:|:-:|---|
| 5 | **SenOCR-Vi** | RTX 3050 (2.06 GB) | **82.9 ms/dòng** / 32.66 s/màn | **85.5%** (87.9%) | **88.3%** (91.7%) | **69.4%** (77.8%) | 90.0% | 38.6% (39.5%) | ✅ **Giữ (Số 1 đọc dòng khó)** — ghép RapidOCR det |
| 64 | **HunyuanOCR** | RTX 3050 (2.64 GB) | 211.4 ms/dòng / **6.23 s/màn** | 81.5% (83.1%) | 83.3% (86.7%) | **69.4%** (75.0%) | 82.5% | **79.8%** (82.5%) | ✅ **Giữ (Số 1 toàn màn)** — recall cao nhất, lưu ý license |
| 27–29 | **Tesseract 5.5 (`tessdata_best` + `tesserocr`)** | CPU | **31.6 ms/dòng** / 1.47 s/màn (với RapidOCR det) | 79.8% (83.1%) | 80.0% (85.0%) | 61.1% (72.2%) | 90.0% | 69.3% (73.2%) | ⚠️ **Xoá môi trường tạm** — dòng tốt nhưng toàn màn kém `VietOCR` (số 49.4% vs 64.2%) |
| 2 | **Vintern-1B-v3.5** | RTX 3050 (2.14 GB) | 241.9 ms/dòng / 2.93 s/màn | 83.9% (86.3%) | **91.7%** (95.0%) | 58.3% (66.7%) | 92.5% | 53.5% (54.4%) | ❌ **Đã xoá** — chậm 3× `SenOCR-Vi`, số kém, CC-BY-NC-4.0 |
| 56 | **PaddleOCR-VL-1.6** | RTX 3050 (2.06 GB) | 177.4 ms/dòng / 18.92 s/màn | 79.8% (81.5%) | 71.7% (73.3%) | 63.9% (69.4%) | **95.0%** | 57.0% (57.5%) | ❌ **Đã xoá** — thua toàn diện `SenOCR-Vi` ở tiếng Việt |
| 58 | **MonkeyOCR-pro-1.2B** | RTX 3050 (4.80 GB) | 164.7 ms/dòng / 9.22 s/màn | 46.0% | **3.3%** | 50.0% | 92.5% | 13.2% | ❌ **Đã xoá** — hỏng hoàn toàn tiếng Việt |
| 59 | **dots.mocr (`dots.ocr`)** | — | — | — | — | — | — | — | ❌ **Đã xoá** — kẹt phụ thuộc cứng `flash_attn` |
| 57 | **Chandra OCR 2 (5B)** | — | — | — | — | — | — | — | ⏭️ **Bỏ qua** — 5B (~10 GB) vượt RTX 3050 6 GB, hạn chế thương mại |
| — | *Đối chứng: VietOCR vgg_seq2seq (ONNX)* | CPU | **28.2 ms/dòng** / **1.18 s/màn** | 77.4% (79.0%) | 75.0% (78.3%) | 61.1% (66.7%) | 87.5% | 71.9% (75.4%) | 🔵 **Đang dùng mặc định CPU** |
| — | *Đối chứng: latin_PP-OCRv5_mobile_rec* | CPU | **11.5 ms/dòng** / **0.90 s/màn** | 60.5% (61.3%) | 30.0% | 55.6% (58.3%) | **95.0%** | 54.4% (56.1%) | 🔵 **Fallback nhanh EN/số** |

