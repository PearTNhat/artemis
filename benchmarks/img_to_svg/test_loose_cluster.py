"""L-133 _loose_cluster: separate flat shapes merged into one "image" are not an image; real images stay."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from artemis.vision.svg_convert.img_to_svg import El, _loose_cluster  # noqa: E402

BG = (239, 231, 232)  # BGR page background
UNIT = 2.0
BOX = (100, 100, 212, 196)


def _page():
    return np.full((400, 400, 3), BG, np.uint8)


def test_outline_icon_beside_button_edge_is_not_an_image():
    img = _page()
    pts = np.array([[125, 130], [132, 145], [148, 147], [136, 157], [140, 172], [125, 163], [110, 172],
                    [114, 157], [102, 147], [118, 145]], np.int32)
    cv2.polylines(img, [pts], True, (79, 70, 69), 3, cv2.LINE_AA)  # outline star
    cv2.rectangle(img, (190, 110), (330, 186), (146, 93, 73), -1)  # button running past the box edge
    cv2.circle(img, (190, 148), 38, (146, 93, 73), -1, cv2.LINE_AA)  # its rounded left end
    assert _loose_cluster(img, BOX, [], UNIT) is True


def test_two_outlined_buttons_with_text_are_not_an_image():
    img = _page()
    cv2.rectangle(img, (110, 105), (200, 140), (120, 120, 120), 2, cv2.LINE_AA)
    cv2.rectangle(img, (110, 155), (200, 190), (90, 60, 90), -1, cv2.LINE_AA)
    texts = [El("text", (140, 112, 170, 134)), El("text", (140, 162, 170, 184))]
    assert _loose_cluster(img, BOX, texts, UNIT) is True


def test_two_objects_photo_on_plain_background_stays_an_image():
    """Product photo: two shoes on a light background (many colours) is still one image."""
    rng = np.random.default_rng(0)
    img = _page()
    for x0 in (105, 160):
        patch = rng.integers(40, 200, size=(70, 45, 3), dtype=np.uint8)
        img[115:185, x0:x0 + 45] = patch
    assert _loose_cluster(img, BOX, [], UNIT) is False


def test_flat_app_icon_is_one_object():
    img = np.full((400, 400, 3), (30, 30, 30), np.uint8)
    cv2.rectangle(img, (104, 104), (208, 192), (60, 76, 231), -1)  # red tile
    cv2.circle(img, (156, 146), 22, (255, 255, 255), -1)  # white glyph inside it
    assert _loose_cluster(img, BOX, [], UNIT) is False


# --- nút nổi tròn tô phẳng + bóng đổ không phải ảnh (run 79d5fb64) ---------------------------------------------

def _fab(shadow=True, photo=False):
    img = np.full((300, 300, 3), 245, np.uint8)
    if shadow:
        for r in range(70, 56, -1):  # bóng mờ quanh nút
            cv2.circle(img, (150, 154), r, (245 - (70 - r) * 2,) * 3, -1)
    cv2.circle(img, (150, 150), 54, (230, 115, 26), -1)  # nút xanh
    if photo:  # ảnh thật: nhiều màu trong vật
        rng = np.random.default_rng(0)
        noise = rng.integers(0, 255, (300, 300, 3), dtype=np.uint8)
        mask = np.zeros((300, 300), np.uint8)
        cv2.circle(mask, (150, 150), 54, 1, -1)
        img[mask > 0] = noise[mask > 0]
    else:
        cv2.rectangle(img, (128, 136), (172, 164), (255, 255, 255), 2)  # nét icon trắng
    return img


def test_flat_round_button_with_shadow_is_not_an_image():
    from artemis.vision.svg_convert.img_to_svg import _flat_button
    assert _flat_button(_fab(), (80, 80, 224, 228), 2.0)


def test_round_photo_is_still_an_image():
    from artemis.vision.svg_convert.img_to_svg import _flat_button
    assert not _flat_button(_fab(photo=True), (80, 80, 224, 228), 2.0)
