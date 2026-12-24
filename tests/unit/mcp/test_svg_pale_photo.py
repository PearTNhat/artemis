"""L-179: a pale picture with rounded corners is an image, not an outlined box (run bb54c25d)."""

from pathlib import Path

import cv2
import numpy as np

from artemis.vision import svg_observation as so

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _textured_frame():
    from artemis.vision.svg_convert.photo_frame import textured_frame

    return textured_frame


def test_pale_shop_picture_is_numbered_as_an_image():
    raw = (FIX / "shop_row_pale_photo.jpg").read_bytes()
    els = so.build_svg_observation(raw)["elements"]
    pics = [e for e in els if e["data_kind"] == "image" and e["bounds"][0] < 80 and e["bounds"][2] > 380]
    assert len(pics) == 1 and not pics[0]["text"]


def test_flat_button_and_digit_box_are_not_pictures():
    img = np.full((1280, 720, 3), 255, np.uint8)
    cv2.rectangle(img, (100, 300), (300, 500), (70, 60, 90), -1)
    cv2.putText(img, "09", (130, 430), cv2.FONT_HERSHEY_SIMPLEX, 3, (240, 220, 220), 6)
    assert not _textured_frame()(img, (100, 300, 300, 500))
