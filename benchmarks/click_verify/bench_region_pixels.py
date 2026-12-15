"""Visual benchmark & test report comparing old PIL 32x32 vs upgraded OpenCV Dual-Signal
pre-tap pixel guard (`artemis.mcp.commitment_gate.region_pixels_changed`).

Tests 22 realistic mobile UI drift scenarios (both synthetic high-res UI screens
and real Android screenshots), comparing:
  - Legacy PIL 32x32 single-ratio check (changed_ratio >= 22%)
  - Upgraded OpenCV/NumPy Dual-Signal check (aspect-preserving resize + box_ratio
    + foreground/ink fg_ratio + thin blinking-caret guard)

Usage:
    uv run python benchmarks/click_verify/bench_region_pixels.py
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import html
from io import BytesIO
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from artemis.mcp.commitment_gate import (  # noqa: E402
    CommitmentBlockError,
    CommitmentGateMixin,
    _decode_image_array,
    _interior_background_color,
    _point_fallback_bounds,
    _resize_crop_array,
    _subpixel_tolerant_diff,
    analyze_region_pixel_change,
    region_pixels_changed,
)

DATA_DIR = ROOT / "benchmarks" / "img_to_svg" / "data"
OUT_HTML = Path(__file__).resolve().parent / "report_region_pixels.html"


def _legacy_region_pixels_changed(
    pre_bytes: bytes,
    live_bytes: bytes,
    bounds: tuple[int, int, int, int] | None,
    width: int,
    height: int,
    *,
    tolerance: float = 22.0,
    changed_ratio: float = 0.22,
) -> tuple[bool, float]:
    """The previous PIL 32x32 single-ratio algorithm (kept here purely for A/B comparison)."""
    if pre_bytes == live_bytes:
        return False, 0.0
    pre_img = Image.open(BytesIO(pre_bytes)).convert("RGB")
    live_img = Image.open(BytesIO(live_bytes)).convert("RGB")
    pw, ph = pre_img.size
    if live_img.size != (pw, ph):
        live_img = live_img.resize((pw, ph))
    if bounds and len(bounds) == 4:
        sx = pw / float(width) if width > 0 else 1.0
        sy = ph / float(height) if height > 0 else 1.0
        l = max(0, min(pw - 1, int(round(bounds[0] * sx))))
        t = max(0, min(ph - 1, int(round(bounds[1] * sy))))
        r = max(l + 1, min(pw, int(round(bounds[2] * sx))))
        b = max(t + 1, min(ph, int(round(bounds[3] * sy))))
        pre_crop = pre_img.crop((l, t, r, b))
        live_crop = live_img.crop((l, t, r, b))
    else:
        pre_crop, live_crop = pre_img, live_img
    sw, sh = max(1, min(32, pre_crop.size[0])), max(1, min(32, pre_crop.size[1]))
    b1 = pre_crop.resize((sw, sh)).tobytes()
    b2 = live_crop.resize((sw, sh)).tobytes()
    n = len(b1) // 3
    if n <= 0:
        return False, 0.0
    diff_count = sum(
        1
        for i in range(0, n * 3, 3)
        if max(abs(b1[i] - b2[i]), abs(b1[i + 1] - b2[i + 1]), abs(b1[i + 2] - b2[i + 2])) > tolerance
    )
    ratio = diff_count / n
    return ratio >= changed_ratio, ratio


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _img_to_jpeg(img: Image.Image, quality: int = 85) -> bytes:
    buf = BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _img_to_png_b64(img: Image.Image) -> str:
    buf = BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _draw_phone_ui(
    *,
    w: int = 540,
    h: int = 1100,
    clock_text: str = "14:30",
    banner_color: tuple[int, int, int] = (232, 244, 255),
    banner_text: str = "Promo Banner A",
    toast_text: str | None = None,
    btn_box: tuple[int, int, int, int] = (40, 930, 500, 1020),
    btn_fill: tuple[int, int, int] = (16, 150, 72),
    btn_outline: tuple[int, int, int] = (12, 125, 58),
    btn_text: str = "Continue",
    btn_text_color: tuple[int, int, int] = (255, 255, 255),
    input_box: tuple[int, int, int, int] = (40, 420, 500, 495),
    input_text: str = "nguyen.van.a@gmail.com",
    show_caret: bool = False,
    caret_x_offset: int | None = None,
    icon_box: tuple[int, int, int, int] = (430, 62, 498, 110),
    icon_kind: str = "plus",
    scrim_alpha: int = 0,
    popup_rect: tuple[int, int, int, int] | None = None,
    popup_title: str = "Flash Deal!",
) -> Image.Image:
    img = Image.new("RGB", (w, h), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    f_small = _load_font(20)
    f_body = _load_font(24)
    f_btn = _load_font(28)
    f_title = _load_font(30)

    # Status bar
    draw.rectangle((0, 0, w, 46), fill=(255, 255, 255))
    draw.text((22, 12), clock_text, fill=(30, 41, 59), font=f_small)
    draw.text((w - 110, 12), "5G 88%", fill=(30, 41, 59), font=f_small)

    # Top header + action icon button
    draw.rectangle((0, 46, w, 118), fill=(255, 255, 255))
    draw.line((0, 118, w, 118), fill=(226, 232, 240), width=2)
    draw.text((28, 66), "Checkout Summary", fill=(15, 23, 42), font=f_title)
    draw.rounded_rectangle(icon_box, radius=10, fill=(241, 245, 249), outline=(203, 213, 225), width=2)
    icx, icy = (icon_box[0] + icon_box[2]) // 2, (icon_box[1] + icon_box[3]) // 2
    if icon_kind == "plus":
        draw.line((icx - 11, icy, icx + 11, icy), fill=(15, 23, 42), width=4)
        draw.line((icx, icy - 11, icx, icy + 11), fill=(15, 23, 42), width=4)
    elif icon_kind == "cross":
        draw.line((icx - 10, icy - 10, icx + 10, icy + 10), fill=(220, 38, 38), width=4)
        draw.line((icx - 10, icy + 10, icx + 10, icy - 10), fill=(220, 38, 38), width=4)

    # Promo banner
    draw.rounded_rectangle((28, 140, w - 28, 285), radius=16, fill=banner_color, outline=(191, 219, 254), width=2)
    draw.text((52, 195), banner_text, fill=(30, 58, 138), font=f_title)

    # Content card + input field
    draw.rounded_rectangle((28, 315, w - 28, 560), radius=16, fill=(255, 255, 255), outline=(226, 232, 240), width=2)
    draw.text((48, 345), "Contact Email *", fill=(51, 65, 85), font=f_body)
    draw.rounded_rectangle(input_box, radius=10, fill=(255, 255, 255), outline=(59, 130, 246), width=2)
    if input_text:
        draw.text((input_box[0] + 18, input_box[1] + 22), input_text, fill=(15, 23, 42), font=f_body)
    if show_caret:
        cx = input_box[0] + (caret_x_offset if caret_x_offset is not None else 322)
        draw.line((cx, input_box[1] + 18, cx, input_box[3] - 18), fill=(37, 99, 235), width=3)

    # Summary rows
    draw.rounded_rectangle((28, 590, w - 28, 860), radius=16, fill=(255, 255, 255), outline=(226, 232, 240), width=2)
    for idx, (lbl, val) in enumerate([("Subtotal", "120,000d"), ("Delivery", "15,000d"), ("Total", "135,000d")]):
        ry = 625 + idx * 70
        draw.text((52, ry), lbl, fill=(71, 85, 105), font=f_body)
        draw.text((w - 175, ry), val, fill=(15, 23, 42), font=f_body)

    # Bottom sticky CTA bar
    draw.rectangle((0, 900, w, h), fill=(255, 255, 255))
    draw.line((0, 900, w, 900), fill=(226, 232, 240), width=2)
    draw.rounded_rectangle(btn_box, radius=14, fill=btn_fill, outline=btn_outline, width=2)
    tb = draw.textbbox((0, 0), btn_text, font=f_btn)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    bx = (btn_box[0] + btn_box[2] - tw) // 2
    by = (btn_box[1] + btn_box[3] - th) // 2 - 2
    draw.text((bx, by), btn_text, fill=btn_text_color, font=f_btn)

    # Optional toast at top (outside button)
    if toast_text:
        draw.rounded_rectangle((70, 128, w - 70, 186), radius=24, fill=(15, 23, 42))
        draw.text((110, 145), toast_text, fill=(255, 255, 255), font=f_small)

    # Optional scrim + popup dialog
    if scrim_alpha > 0:
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, scrim_alpha))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(img)
    if popup_rect is not None:
        draw.rounded_rectangle(popup_rect, radius=20, fill=(255, 255, 255), outline=(203, 213, 225), width=3)
        draw.text((popup_rect[0] + 34, popup_rect[1] + 36), popup_title, fill=(220, 38, 38), font=f_title)
        draw.rounded_rectangle(
            (popup_rect[0] + 34, popup_rect[3] - 90, popup_rect[2] - 34, popup_rect[3] - 26),
            radius=12,
            fill=(239, 68, 68),
        )
        draw.text((popup_rect[0] + 125, popup_rect[3] - 72), "Claim Now", fill=(255, 255, 255), font=f_body)

    return img


def _load_real_screen(folder: str) -> Image.Image | None:
    p = DATA_DIR / folder / "screen.jpg"
    return Image.open(p).convert("RGB") if p.is_file() else None


def _build_visuals(
    pre_bytes: bytes,
    live_bytes: bytes,
    bounds: tuple[int, int, int, int] | None,
    width: int,
    height: int,
    tolerance: float = 22.0,
    fg_contrast: float = 28.0,
) -> dict[str, str]:
    pre_pil = Image.open(BytesIO(pre_bytes)).convert("RGB")
    live_pil = Image.open(BytesIO(live_bytes)).convert("RGB")
    pw, ph = pre_pil.size
    if live_pil.size != (pw, ph):
        live_pil = live_pil.resize((pw, ph))

    if bounds and len(bounds) == 4:
        sx = pw / float(width) if width > 0 else 1.0
        sy = ph / float(height) if height > 0 else 1.0
        l = max(0, min(pw - 1, int(round(bounds[0] * sx))))
        t = max(0, min(ph - 1, int(round(bounds[1] * sy))))
        r = max(l + 1, min(pw, int(round(bounds[2] * sx))))
        b = max(t + 1, min(ph, int(round(bounds[3] * sy))))
        rect = (l, t, r, b)
        pre_crop_pil = pre_pil.crop(rect)
        live_crop_pil = live_pil.crop(rect)
    else:
        rect = (0, 0, pw, ph)
        pre_crop_pil, live_crop_pil = pre_pil, live_pil

    # Build aspect-preserving diff + foreground visualization matching analyze_region_pixel_change
    pre_arr_full = _decode_image_array(pre_bytes)
    live_arr_full = _decode_image_array(live_bytes)
    if live_arr_full.shape[:2] != (ph, pw):
        live_arr_full = _resize_crop_array(live_arr_full, pw, ph)
    pre_arr = pre_arr_full[rect[1]:rect[3], rect[0]:rect[2]]
    live_arr = live_arr_full[rect[1]:rect[3], rect[0]:rect[2]]

    ch, cw = pre_arr.shape[:2]
    raw_diff = _subpixel_tolerant_diff(pre_arr_full, live_arr_full, rect[0], rect[1], rect[2], rect[3])
    scale = min(1.0, 96.0 / float(max(cw, ch)))
    sw, sh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    p_s = _resize_crop_array(pre_arr, sw, sh) if (sw, sh) != (cw, ch) else pre_arr
    l_s = _resize_crop_array(live_arr, sw, sh) if (sw, sh) != (cw, ch) else live_arr
    diff = _resize_crop_array(raw_diff, sw, sh) if (sw, sh) != (cw, ch) else raw_diff

    diff_mask = diff > tolerance
    bg_p = _interior_background_color(p_s)
    bg_l = _interior_background_color(l_s)
    fg_u = (np.max(np.abs(p_s.astype(np.int16) - bg_p.astype(np.int16)), axis=2) > fg_contrast) | (
        np.max(np.abs(l_s.astype(np.int16) - bg_l.astype(np.int16)), axis=2) > fg_contrast
    )

    heat = np.full((sh, sw, 3), 236, dtype=np.uint8)
    heat[fg_u] = (147, 197, 253)  # Soft blue = unchanged foreground (text/icon)
    heat[diff_mask] = (239, 68, 68)  # Bright red = changed pixel (> tolerance)
    heat[diff_mask & fg_u] = (185, 28, 28)  # Deep red = changed foreground pixel

    def _annotated_thumb(im: Image.Image) -> Image.Image:
        cp = im.copy()
        d = ImageDraw.Draw(cp)
        stroke = max(3, int(pw / 130))
        d.rectangle(rect, outline=(239, 68, 68), width=stroke)
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        rad = max(6, int(pw / 75))
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(239, 68, 68), outline=(255, 255, 255), width=2)
        cp.thumbnail((200, 400))
        return cp

    def _fit_crop(im: Image.Image) -> Image.Image:
        out = im.copy()
        out.thumbnail((260, 110))
        return out

    crop_size = _fit_crop(pre_crop_pil).size
    heat_vis = Image.fromarray(heat).resize(crop_size, Image.Resampling.NEAREST)
    return {
        "pre_thumb_b64": _img_to_png_b64(_annotated_thumb(pre_pil)),
        "live_thumb_b64": _img_to_png_b64(_annotated_thumb(live_pil)),
        "pre_crop_b64": _img_to_png_b64(_fit_crop(pre_crop_pil)),
        "live_crop_b64": _img_to_png_b64(_fit_crop(live_crop_pil)),
        "heat_b64": _img_to_png_b64(heat_vis),
    }


@dataclass
class BenchCase:
    case_id: str
    title: str
    category: str
    description: str
    expected_block: bool
    pre_bytes: bytes
    live_bytes: bytes
    bounds: tuple[int, int, int, int] | None
    width: int
    height: int
    point_norm: list[int] | None = None
    retry_bytes: bytes | None = None


def _build_cases() -> list[BenchCase]:
    cases: list[BenchCase] = []
    w, h = 540, 1100
    btn = (40, 930, 500, 1020)
    inp = (40, 420, 500, 495)
    ico = (430, 62, 498, 110)
    base_img = _draw_phone_ui()
    base_jpg = _img_to_jpeg(base_img, quality=85)

    # --- GROUP A: ALLOW (Must NOT false-block) ---
    cases.append(BenchCase(
        "C01", "Màn hình giữ nguyên 100%", "allow",
        "Ảnh trước và ảnh live giống hệt nhau — phải cho bấm.",
        False, base_jpg, base_jpg, btn, w, h,
    ))
    cases.append(BenchCase(
        "C02", "Đổi đồng hồ + banner ngoài vùng nút", "allow",
        "Status bar nhảy phút và banner đầu trang đổi hoàn toàn, nút CTA ở đáy giữ nguyên.",
        False, base_jpg,
        _img_to_jpeg(_draw_phone_ui(clock_text="14:31", banner_color=(254, 226, 226), banner_text="New Carousel #2")),
        btn, w, h,
    ))
    cases.append(BenchCase(
        "C03", "Nhiễu nén JPEG (Q=85 vs Q=55)", "allow",
        "Cùng màn hình nhưng ảnh live bị nén mạnh hơn (chất lượng thấp) — không được báo giả.",
        False, base_jpg, _img_to_jpeg(base_img, quality=55), btn, w, h,
    ))
    cases.append(BenchCase(
        "C04", "Con trỏ nhấp nháy trong ô nhập liệu (đã có chữ)", "allow",
        "Caret màu xanh bật lên cuối chuỗi email trong ô input — không được chặn oan.",
        False, base_jpg, _img_to_jpeg(_draw_phone_ui(show_caret=True)), inp, w, h,
    ))
    cases.append(BenchCase(
        "C05", "Toast thông báo hiện ở vùng khác", "allow",
        "Toast đen hiện lên ở phía trên màn hình, không chạm vào nút CTA ở đáy.",
        False, base_jpg, _img_to_jpeg(_draw_phone_ui(toast_text="Saved draft successfully")), btn, w, h,
    ))
    cases.append(BenchCase(
        "C06", "Animation thoáng qua (retry lần 2 về lại cũ)", "allow",
        "Ảnh live 1 bị flash màu khác, sau 0.25s retry ổn định về lại như cũ (_verify_live_target_unchanged).",
        False, base_jpg, _img_to_jpeg(_draw_phone_ui(btn_fill=(220, 38, 38))), btn, w, h, retry_bytes=base_jpg,
    ))
    # Stress-test ALLOW cases
    shifted_1px = ImageChops.offset(base_img, 0, 1)
    cases.append(BenchCase(
        "C17", "[Stress Allow] Rung nhẹ 1px subpixel", "allow",
        "Toàn ảnh dịch 1px theo trục Y (lệch scaling / anti-aliasing) — vẫn là đúng nút cũ, phải cho qua.",
        False, base_jpg, _img_to_jpeg(shifted_1px), btn, w, h,
    ))
    bright_arr = np.clip(np.asarray(base_img, dtype=np.int16) + 6, 0, 255).astype(np.uint8)
    cases.append(BenchCase(
        "C18", "[Stress Allow] Đổi độ sáng nhẹ toàn màn (+6 RGB)", "allow",
        "Auto-brightness hoặc mã hóa màu làm sáng nhẹ +6 ở cả 3 kênh — phải cho qua.",
        False, base_jpg, _img_to_jpeg(Image.fromarray(bright_arr)), btn, w, h,
    ))
    empty_in_pre = _draw_phone_ui(input_text="", show_caret=False)
    empty_in_live = _draw_phone_ui(input_text="", show_caret=True, caret_x_offset=18)
    cases.append(BenchCase(
        "C19", "[Stress Allow] Con trỏ nhấp nháy trong ô nhập liệu RỖNG", "allow",
        "Ô input trống trơn chỉ có đúng 1 vạch caret dọc bật lên — bộ lọc thin_caret phải bỏ qua, không chặn oan!",
        False, _img_to_jpeg(empty_in_pre), _img_to_jpeg(empty_in_live), inp, w, h,
    ))

    # --- GROUP B: BLOCK (Must catch & refuse tap) ---
    cases.append(BenchCase(
        "C07", "Nút đổi màu + đổi chữ (Continue -> Place Order)", "block",
        "Nút xanh lá đổi sang nút đỏ thanh toán ngay trước khi bấm.",
        True, base_jpg,
        _img_to_jpeg(_draw_phone_ui(btn_fill=(220, 38, 38), btn_outline=(185, 28, 28), btn_text="Place Order")),
        btn, w, h,
    ))
    cases.append(BenchCase(
        "C08", "[Case khó] Nút giữ NGUYÊN màu xanh, CHỈ đổi chữ", "block",
        "Cùng màu nền xanh (16,150,72), chỉ đổi chữ 'Continue' -> 'Place Order Now'. Code cũ lọt lưới!",
        True, base_jpg, _img_to_jpeg(_draw_phone_ui(btn_text="Place Order Now")), btn, w, h,
    ))
    white_pre = _draw_phone_ui(
        btn_fill=(255, 255, 255), btn_outline=(148, 163, 184), btn_text="Cancel", btn_text_color=(15, 23, 42)
    )
    white_post = _draw_phone_ui(
        btn_fill=(255, 255, 255), btn_outline=(148, 163, 184), btn_text="Delete Account", btn_text_color=(220, 38, 38)
    )
    cases.append(BenchCase(
        "C09", "[Case khó] Nút nền trắng đổi chữ (Cancel -> Delete Account)", "block",
        "Nút nền trắng viền xám giống hệt nhau, chỉ đổi chữ bên trong. Code cũ lọt lưới!",
        True, _img_to_jpeg(white_pre), _img_to_jpeg(white_post), btn, w, h,
    ))
    cases.append(BenchCase(
        "C20", "[Stress Block] Nút rộng đổi chữ siêu ngắn ('OK' -> 'No')", "block",
        "Nút rộng 460×90 nền xanh, chỉ có 2 chữ ở giữa đổi từ 'OK' sang 'No' (diện tích chữ rất bé).",
        True,
        _img_to_jpeg(_draw_phone_ui(btn_text="OK")),
        _img_to_jpeg(_draw_phone_ui(btn_text="No")),
        btn, w, h,
    ))
    cases.append(BenchCase(
        "C21", "[Stress Block] Nút icon nhỏ đổi hình ('+' -> '×')", "block",
        "Nút icon góc trên 68×48 giữ nguyên khung nền xám, chỉ đổi biểu tượng dấu cộng sang dấu X đỏ.",
        True, base_jpg, _img_to_jpeg(_draw_phone_ui(icon_kind="cross")), ico, w, h,
    ))
    cases.append(BenchCase(
        "C10", "Nút bị trượt dọc nhẹ 25px", "block",
        "Nút bị đẩy xuống 25px (~28% chiều cao nút) so với bounds cũ.",
        True, base_jpg, _img_to_jpeg(_draw_phone_ui(btn_box=(40, 955, 500, 1045))), btn, w, h,
    ))
    cases.append(BenchCase(
        "C11", "Nút bị đẩy trượt xuống 65px", "block",
        "Banner/loading đẩy nút tụt xuống 65px, tâm cũ gần mép trên nút mới.",
        True, base_jpg, _img_to_jpeg(_draw_phone_ui(btn_box=(40, 995, 500, 1085))), btn, w, h,
    ))
    cases.append(BenchCase(
        "C12", "Dialog bật lên phủ lớp tối mờ (scrim) lên nút", "block",
        "Popup giữa màn phủ lớp scrim tối mờ rgba(0,0,0,0.49) lên nút CTA phía sau.",
        True, base_jpg,
        _img_to_jpeg(_draw_phone_ui(scrim_alpha=125, popup_rect=(55, 300, 485, 760), popup_title="Confirm Payment?")),
        btn, w, h,
    ))
    cases.append(BenchCase(
        "C13", "Nút bị chuyển sang Disabled (xám mờ)", "block",
        "Ngay trước khi bấm, nút chuyển từ xanh (enabled) sang xám (disabled).",
        True, base_jpg,
        _img_to_jpeg(_draw_phone_ui(btn_fill=(203, 213, 225), btn_outline=(148, 163, 184), btn_text_color=(100, 116, 139))),
        btn, w, h,
    ))
    cases.append(BenchCase(
        "C14", "Tọa độ thuần (bounds=None -> dùng fallback box)", "block",
        "Không có bounds phần tử, dùng hộp fallback quanh [500, 886] khi quảng cáo đè lên.",
        True, base_jpg,
        _img_to_jpeg(_draw_phone_ui(popup_rect=(30, 760, 510, 1060), popup_title="Ad Overlay")),
        None, w, h, point_norm=[500, 886],
    ))

    # Real Android screenshots
    real_a = _load_real_screen("n13_settings_main")
    real_b = _load_real_screen("n16_settings_display")
    if real_a is not None and real_b is not None:
        rw, rh = real_a.size
        target_box = (int(rw * 0.08), int(rh * 0.42), int(rw * 0.92), int(rh * 0.50))
        real_a_jpg = _img_to_jpeg(real_a, quality=85)
        real_b_jpg = _img_to_jpeg(real_b, quality=85)

        cases.append(BenchCase(
            "C15", "[Ảnh thật] Chuyển màn hình bất ngờ (Settings -> Display)", "block",
            "Ảnh chụp thật từ thiết bị: máy nhảy từ Settings Main sang Settings Display.",
            True, real_a_jpg, real_b_jpg, target_box, rw, rh,
        ))
        shifted_real = Image.new("RGB", (rw, rh), (255, 255, 255))
        shifted_real.paste(real_a, (0, 48))
        cases.append(BenchCase(
            "C16", "[Ảnh thật · Case khó] Trang Settings bị đẩy xuống 48px", "block",
            "Ảnh chụp thật bị dịch chuyển xuống 48px (nền trắng rộng ~78%). Code cũ lọt lưới ở 21.5%!",
            True, real_a_jpg, _img_to_jpeg(shifted_real, quality=85), target_box, rw, rh,
        ))

    real_sheet = _load_real_screen("n09_shopee_variant_sheet")
    if real_sheet is not None:
        rw, rh = real_sheet.size
        cta_box = (int(rw * 0.04), int(rh * 0.90), int(rw * 0.96), int(rh * 0.97))
        half_cover = real_sheet.copy()
        d = ImageDraw.Draw(half_cover)
        d.rounded_rectangle(
            (int(rw * 0.04), int(rh * 0.935), int(rw * 0.96), int(rh * 0.995)),
            radius=18,
            fill=(15, 23, 42),
        )
        cases.append(BenchCase(
            "C22", "[Ảnh thật] Thanh snackbar/sheet đè nửa dưới nút CTA", "block",
            "Ảnh chụp thật: một thanh thông báo nổi lên che mất nửa dưới của nút CTA ở đáy.",
            True, _img_to_jpeg(real_sheet, quality=85), _img_to_jpeg(half_cover, quality=85), cta_box, rw, rh,
        ))

    return cases


async def _run_verify_with_retry(case: BenchCase) -> tuple[bool, float]:
    import artemis.mcp.commitment_gate as cg

    orig_delay = cg._LIVE_RETRY_DELAY_S
    cg._LIVE_RETRY_DELAY_S = 0.0
    try:
        shots = [
            base64.b64encode(case.live_bytes).decode("ascii"),
            base64.b64encode(case.retry_bytes or case.live_bytes).decode("ascii"),
        ]
        idx = {"i": 0}

        async def fake_shot(timeout=5.0):
            s = shots[min(idx["i"], len(shots) - 1)]
            idx["i"] += 1
            return s

        session = SimpleNamespace(screenshot_b64=AsyncMock(side_effect=fake_shot))

        class _Dummy(CommitmentGateMixin):
            pass

        gate = _Dummy()
        gate.pre_screenshot_bytes = case.pre_bytes
        t0 = time.perf_counter()
        try:
            await gate._verify_live_target_unchanged(
                session, case.bounds, case.point_norm, case.width, case.height
            )
            blocked = False
        except CommitmentBlockError:
            blocked = True
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return blocked, elapsed_ms
    finally:
        cg._LIVE_RETRY_DELAY_S = orig_delay


async def run_benchmark() -> list[dict[str, Any]]:
    cases = _build_cases()
    results: list[dict[str, Any]] = []
    for c in cases:
        eff_bounds = c.bounds or _point_fallback_bounds(c.point_norm, c.width, c.height)

        # Legacy algorithm timing + result (single frame; for retry case simulate retry too)
        t_old0 = time.perf_counter()
        old_block, old_ratio = _legacy_region_pixels_changed(c.pre_bytes, c.live_bytes, eff_bounds, c.width, c.height)
        if old_block and c.retry_bytes is not None:
            old_block, _ = _legacy_region_pixels_changed(c.pre_bytes, c.retry_bytes, eff_bounds, c.width, c.height)
        old_ms = (time.perf_counter() - t_old0) * 1000.0

        # New algorithm timing + result
        if c.retry_bytes is not None:
            new_block, new_ms = await _run_verify_with_retry(c)
            analysis = analyze_region_pixel_change(c.pre_bytes, c.live_bytes, eff_bounds, c.width, c.height)
        else:
            t0 = time.perf_counter()
            new_block = False
            for _ in range(5):
                new_block = region_pixels_changed(c.pre_bytes, c.live_bytes, eff_bounds, c.width, c.height)
            new_ms = (time.perf_counter() - t0) * 1000.0 / 5.0
            analysis = analyze_region_pixel_change(c.pre_bytes, c.live_bytes, eff_bounds, c.width, c.height)

        visuals = _build_visuals(c.pre_bytes, c.live_bytes, eff_bounds, c.width, c.height)
        passed = new_block == c.expected_block
        old_passed = old_block == c.expected_block
        if passed:
            verdict_kind = "pass"
            verdict_label = "PASS"
        elif c.expected_block and not new_block:
            verdict_kind = "fn"
            verdict_label = "FAIL · Lọt lưới (FN)"
        else:
            verdict_kind = "fp"
            verdict_label = "FAIL · Chặn nhầm (FP)"

        results.append({
            "case": c,
            "eff_bounds": eff_bounds,
            "old_block": old_block,
            "old_passed": old_passed,
            "old_ratio": old_ratio,
            "old_ms": old_ms,
            "new_block": new_block,
            "passed": passed,
            "verdict_kind": verdict_kind,
            "verdict_label": verdict_label,
            "new_ms": new_ms,
            "analysis": analysis,
            **visuals,
        })
    return results


def render_html(results: list[dict[str, Any]]) -> str:
    total = len(results)
    new_passed = sum(1 for r in results if r["passed"])
    old_passed = sum(1 for r in results if r["old_passed"])
    fn_cnt = sum(1 for r in results if r["verdict_kind"] == "fn")
    fp_cnt = sum(1 for r in results if r["verdict_kind"] == "fp")
    avg_new_ms = sum(r["new_ms"] for r in results) / max(1, total)
    avg_old_ms = sum(r["old_ms"] for r in results) / max(1, total)
    fixed_cnt = sum(1 for r in results if (not r["old_passed"]) and r["passed"])

    cards_html: list[str] = []
    for r in results:
        c: BenchCase = r["case"]
        a = r["analysis"]
        box_pct = a["box_ratio"] * 100.0
        fg_pct = a["fg_ratio"] * 100.0
        old_pct = r["old_ratio"] * 100.0
        exp_badge = '<span class="pill pill-block">Kỳ vọng: CHẶN</span>' if c.expected_block else '<span class="pill pill-allow">Kỳ vọng: CHO QUA</span>'
        old_badge = (
            '<span class="pill pill-old-ok">Cũ: PASS</span>'
            if r["old_passed"]
            else f'<span class="pill pill-old-fail">Cũ: FAIL ({old_pct:.1f}%)</span>'
        )
        verdict_cls = "badge-pass" if r["passed"] else "badge-fail"
        fixed_tag = '<span class="pill pill-fixed">ĐÃ SỬA LỖI</span>' if (not r["old_passed"] and r["passed"]) else ""
        reason_tag = f'<span class="pill pill-info">Tín hiệu: {html.escape(a["reason"])}</span>'
        bounds_str = str(list(r["eff_bounds"])) if r["eff_bounds"] else "Full screen"
        data_status = "pass" if r["passed"] else "fail"
        data_fixed = "fixed" if (not r["old_passed"] and r["passed"]) else "same"

        cards_html.append(f"""
        <article class="card {verdict_cls}" data-status="{data_status}" data-cat="{c.category}" data-fixed="{data_fixed}">
          <div class="card-head">
            <div class="head-left">
              <span class="cid">{html.escape(c.case_id)}</span>
              <h3>{html.escape(c.title)}</h3>
            </div>
            <div class="head-right">
              {fixed_tag}
              {exp_badge}
              {old_badge}
              {reason_tag}
              <span class="verdict {verdict_cls}">Mới: {html.escape(r['verdict_label'])}</span>
            </div>
          </div>
          <p class="desc">{html.escape(c.description)}</p>
          <div class="metrics-bar">
            <div class="dual-meters">
              <div class="meter-block">
                <div class="ratio-head">
                  <span><strong>Tín hiệu 1 · Box Ratio:</strong> {box_pct:.1f}% ({a['diff_pixels']}/{a['total_pixels']} px @ {a['grid_w']}×{a['grid_h']})</span>
                  <span>Ngưỡng: <strong>22%</strong></span>
                </div>
                <div class="meter">
                  <div class="meter-fill {'fill-over' if box_pct >= 22.0 else 'fill-under'}" style="width: {min(100.0, box_pct):.1f}%"></div>
                  <div class="meter-thresh" style="left: 22%"></div>
                </div>
              </div>
              <div class="meter-block">
                <div class="ratio-head">
                  <span><strong>Tín hiệu 2 · Foreground/Ink Ratio:</strong> {fg_pct:.1f}% (fg={a['fg_pixels']} px{', thin_caret!' if a['is_thin_caret'] else ''})</span>
                  <span>Ngưỡng: <strong>35%</strong></span>
                </div>
                <div class="meter">
                  <div class="meter-fill {'fill-over' if (fg_pct >= 35.0 and not a['is_thin_caret']) else 'fill-under'}" style="width: {min(100.0, fg_pct):.1f}%"></div>
                  <div class="meter-thresh" style="left: 35%"></div>
                </div>
              </div>
            </div>
            <div class="meta-line">
              Bounds: <code>{html.escape(bounds_str)}</code> (màn {c.width}×{c.height}) ·
              Max ΔRGB: <strong>{a['max_diff']}</strong> ·
              Tốc độ: <strong>{r['new_ms']:.2f} ms</strong> (cũ: {r['old_ms']:.2f} ms)
            </div>
          </div>
          <div class="visual-grid">
            <figure>
              <figcaption>1. Màn hình Before</figcaption>
              <img src="data:image/png;base64,{r['pre_thumb_b64']}" alt="Before" />
            </figure>
            <figure>
              <figcaption>2. Màn hình Live</figcaption>
              <img src="data:image/png;base64,{r['live_thumb_b64']}" alt="Live" />
            </figure>
            <figure class="crop-col">
              <figcaption>3. Vùng Bounds phóng to &amp; Bản đồ Diff</figcaption>
              <div class="crop-stack">
                <div class="crop-item">
                  <span>Before</span>
                  <img src="data:image/png;base64,{r['pre_crop_b64']}" alt="Before crop" />
                </div>
                <div class="crop-item">
                  <span>Live</span>
                  <img src="data:image/png;base64,{r['live_crop_b64']}" alt="Live crop" />
                </div>
                <div class="crop-item">
                  <span>Diff ({a['grid_w']}×{a['grid_h']}): <b style="color:#b91c1c">đỏ đậm</b>=chữ/icon đổi, <b style="color:#ef4444">đỏ</b>=nền đổi, <b style="color:#3b82f6">xanh</b>=chữ/icon giữ nguyên</span>
                  <img src="data:image/png;base64,{r['heat_b64']}" alt="Diff heatmap" class="pixelated" />
                </div>
              </div>
            </figure>
          </div>
        </article>
        """)

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ARTEMIS · Benchmark Chốt Chặn Pixel (Cũ vs Mới · Dual-Signal OpenCV)</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: 'Inter', system-ui, -apple-system, sans-serif;
      background: #f1f5f9;
      color: #0f172a;
      padding: 24px;
    }}
    .wrap {{ max-width: 1240px; margin: 0 auto; }}
    header {{
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 16px;
      padding: 20px 24px;
      margin-bottom: 18px;
      box-shadow: 0 4px 16px rgba(15, 23, 42, 0.05);
    }}
    h1 {{ margin: 0 0 6px; font-size: 20px; }}
    .sub {{ margin: 0; color: #475569; font-size: 13.5px; line-height: 1.5; }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px;
      margin-top: 16px;
    }}
    .stat {{
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 12px;
      padding: 12px 14px;
    }}
    .stat .k {{ font-size: 11px; color: #64748b; font-weight: 700; text-transform: uppercase; }}
    .stat .v {{ font-size: 21px; font-weight: 800; margin-top: 4px; }}
    .stat.ok .v {{ color: #16a34a; }}
    .stat.warn .v {{ color: #d97706; }}
    .stat.bad .v {{ color: #dc2626; }}
    .stat.info .v {{ color: #0284c7; }}
    .filters {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }}
    .fbtn {{
      border: 1px solid #cbd5e1;
      background: #ffffff;
      color: #334155;
      padding: 7px 14px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }}
    .fbtn.active {{ background: #0f172a; color: #ffffff; border-color: #0f172a; }}
    .card {{
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-left: 5px solid #22c55e;
      border-radius: 14px;
      padding: 16px 18px;
      margin-bottom: 16px;
      box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
    }}
    .card.badge-fail {{ border-left-color: #ef4444; background: #fffbfb; }}
    .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
    .head-left {{ display: flex; align-items: center; gap: 10px; }}
    .cid {{
      font-family: monospace;
      font-weight: 800;
      font-size: 12px;
      background: #e2e8f0;
      color: #0f172a;
      padding: 3px 8px;
      border-radius: 6px;
    }}
    h3 {{ margin: 0; font-size: 15.5px; }}
    .head-right {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .pill {{ font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px; }}
    .pill-block {{ background: #fee2e2; color: #b91c1c; }}
    .pill-allow {{ background: #dcfce7; color: #15803d; }}
    .pill-info {{ background: #e0f2fe; color: #0369a1; }}
    .pill-old-ok {{ background: #f1f5f9; color: #475569; }}
    .pill-old-fail {{ background: #fef3c7; color: #b45309; }}
    .pill-fixed {{ background: #dbeafe; color: #1d4ed8; }}
    .verdict {{ font-size: 12px; font-weight: 800; padding: 4px 10px; border-radius: 7px; }}
    .verdict.badge-pass {{ background: #16a34a; color: #ffffff; }}
    .verdict.badge-fail {{ background: #dc2626; color: #ffffff; }}
    .desc {{ margin: 8px 0 12px; font-size: 13px; color: #475569; }}
    .metrics-bar {{
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 10px;
      padding: 10px 12px;
      margin-bottom: 14px;
    }}
    .dual-meters {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
    }}
    .ratio-head {{
      display: flex;
      justify-content: space-between;
      gap: 8px;
      font-size: 12px;
      color: #334155;
      margin-bottom: 5px;
    }}
    .meter {{
      position: relative;
      height: 10px;
      background: #e2e8f0;
      border-radius: 999px;
      overflow: hidden;
    }}
    .meter-fill {{ height: 100%; border-radius: 999px; }}
    .fill-over {{ background: linear-gradient(90deg, #f97316, #dc2626); }}
    .fill-under {{ background: linear-gradient(90deg, #38bdf8, #16a34a); }}
    .meter-thresh {{ position: absolute; top: 0; bottom: 0; width: 2px; background: #0f172a; }}
    .meta-line {{ margin-top: 8px; font-size: 11.5px; color: #64748b; }}
    .visual-grid {{
      display: grid;
      grid-template-columns: 205px 205px 1fr;
      gap: 14px;
      align-items: start;
    }}
    figure {{
      margin: 0;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 10px;
      padding: 8px;
      text-align: center;
    }}
    figcaption {{ font-size: 11.5px; font-weight: 700; color: #475569; margin-bottom: 6px; }}
    figure img {{ max-width: 100%; border-radius: 6px; border: 1px solid #cbd5e1; display: block; margin: 0 auto; }}
    .crop-stack {{ display: flex; flex-direction: column; gap: 10px; }}
    .crop-item {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px; }}
    .crop-item span {{ display: block; font-size: 11px; font-weight: 700; color: #64748b; margin-bottom: 5px; text-align: left; }}
    .crop-item img {{ max-height: 88px; width: auto; }}
    .pixelated {{ image-rendering: pixelated; }}
    @media (max-width: 860px) {{
      .visual-grid, .dual-meters {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Benchmark Chốt Chặn Pixel Trước Khi Bấm · So Sánh Cũ vs Mới (OpenCV Dual-Signal)</h1>
      <p class="sub">
        <strong>Thuật toán mới</strong> (<code>artemis/mcp/commitment_gate.py</code>): OpenCV decode + giữ đúng tỷ lệ cạnh dài ≤ 96px +
        <strong>2 tín hiệu song song</strong>: (1) <code>box_ratio ≥ 22%</code> cho đổi màu/popup/scrim/trượt lớn,
        (2) <code>fg_ratio ≥ 35%</code> trên vùng mực/chữ/icon cho đổi chữ giữ nguyên nền &amp; trượt nhẹ, kèm <strong>bộ lọc <code>thin_caret</code></strong> tránh chặn nhầm con trỏ nhấp nháy.
        <strong>0 AI · 0 SVG · 0 XML.</strong>
      </p>
      <div class="stats">
        <div class="stat warn"><div class="k">Thuật toán cũ (PIL 32×32)</div><div class="v">{old_passed} / {total}</div></div>
        <div class="stat ok"><div class="k">Thuật toán mới (OpenCV)</div><div class="v">{new_passed} / {total}</div></div>
        <div class="stat info"><div class="k">Case lọt lưới đã sửa</div><div class="v">+{fixed_cnt}</div></div>
        <div class="stat {'ok' if fn_cnt == 0 and fp_cnt == 0 else 'bad'}"><div class="k">Lọt lưới / Chặn nhầm</div><div class="v">{fn_cnt} FN / {fp_cnt} FP</div></div>
        <div class="stat info"><div class="k">Tốc độ TB (Mới vs Cũ)</div><div class="v">{avg_new_ms:.1f} vs {avg_old_ms:.1f} ms</div></div>
      </div>
    </header>

    <div class="filters">
      <button class="fbtn active" onclick="filterCards('all', this)">Tất cả ({total})</button>
      <button class="fbtn" onclick="filterCards('fixed', this)">Đã sửa so với bản cũ ({fixed_cnt})</button>
      <button class="fbtn" onclick="filterCards('fail', this)">Chỉ xem FAIL ({fn_cnt + fp_cnt})</button>
      <button class="fbtn" onclick="filterCards('block', this)">Phải CHẶN ({sum(1 for r in results if r['case'].expected_block)})</button>
      <button class="fbtn" onclick="filterCards('allow', this)">Phải CHO QUA ({sum(1 for r in results if not r['case'].expected_block)})</button>
    </div>

    <main id="cards">
      {''.join(cards_html)}
    </main>
  </div>

  <script>
    function filterCards(mode, btn) {{
      document.querySelectorAll('.fbtn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      document.querySelectorAll('.card').forEach(card => {{
        const st = card.dataset.status;
        const cat = card.dataset.cat;
        const fx = card.dataset.fixed;
        const show =
          mode === 'all' ||
          (mode === 'fail' && st === 'fail') ||
          (mode === 'fixed' && fx === 'fixed') ||
          cat === mode;
        card.style.display = show ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""


def main() -> None:
    results = asyncio.run(run_benchmark())
    OUT_HTML.write_text(render_html(results), encoding="utf-8")

    new_passed = sum(1 for r in results if r["passed"])
    old_passed = sum(1 for r in results if r["old_passed"])
    print(f"Wrote HTML report: {OUT_HTML}")
    print(f"OLD PIL 32x32: {old_passed}/{len(results)} passed")
    print(f"NEW Dual-Sig : {new_passed}/{len(results)} passed")
    for r in results:
        c: BenchCase = r["case"]
        a = r["analysis"]
        old_s = "PASS" if r["old_passed"] else "FAIL"
        new_s = "PASS" if r["passed"] else r["verdict_label"]
        print(
            f"  [{c.case_id}] old={old_s:4s} -> new={new_s:18s} | "
            f"box={a['box_ratio']*100:5.1f}% fg={a['fg_ratio']*100:5.1f}% "
            f"({a['reason']:10s}) | {r['new_ms']:5.2f}ms (old {r['old_ms']:5.2f}ms) | {c.title}"
        )


if __name__ == "__main__":
    main()
