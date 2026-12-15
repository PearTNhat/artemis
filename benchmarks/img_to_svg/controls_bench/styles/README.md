# Bộ test kiểu ô chọn chưa gặp (radio / checkbox / công tắc)

Trang HTML dùng CSS thật của các bộ giao diện phổ biến (Bootstrap 5, Pico 2, Materialize 1, Spectre, Bulma — giấy phép MIT)
và 5 kiểu tự vẽ hay gặp (chỉ đổi màu viền, radio tô kín, ô tròn kiểu iOS bên phải, nền tối, ô bo góc xanh).
Đáp án lấy từ mã HTML (`truth_pages.json`), không cần gắn tay.

```bash
cd benchmarks/img_to_svg/controls_bench/styles
./fetch_css.sh                      # tải CSS về css/
python3 gen.py                      # pages/*.html + truth_pages.json
for f in pages/*.html; do n=$(basename $f .html); for dpr in 1.75 2.625; do
  google-chrome --headless=new --disable-gpu --hide-scrollbars --window-size=412,960 \
    --force-device-scale-factor=$dpr --screenshot=shots/${n}_$dpr.png file://$PWD/$f; done; done
cd ../../../.. && uv run python benchmarks/img_to_svg/controls_bench/styles/score.py
```
DPR 1.75 = màn 720 px, 2.625 = màn 1080 px.

Kết quả 15/12/2026 (luật hình học L-163): **84/196 ô đúng (43%)**; chỉ kiểu "nền tối" và "tô kín" đúng hết.
