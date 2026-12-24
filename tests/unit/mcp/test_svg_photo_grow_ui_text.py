"""L-218: growing a photo over "busy" cells must not swallow UI text (run 16f0c81f).

A translucent heads-up over the green header of a home screen was taken for a photo; ``grow_photos`` grew it to the
top quarter of the screen and dropped every label of the service row under it ("Đồ ăn", "Ô tô"...)."""

from pathlib import Path

import numpy as np

from artemis.vision import svg_observation as so

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"


def _texts(name: str) -> list[str]:
    els = so.build_svg_observation((FIX / name).read_bytes())["elements"]
    return [e.get("text") or "" for e in els]


def test_labels_under_a_translucent_notification_are_kept():
    texts = " | ".join(_texts("grab_home_translucent_heads_up.jpg"))
    for label in ("Đồ ăn", "Ô tô", "Đi chợ", "Quan tâm"):
        assert label in texts, texts


def test_search_field_text_on_a_header_next_to_a_photo_like_button_is_kept():
    assert any("Tìm địa điểm" in t for t in _texts("grab_home_header_search.jpg"))


def _ring_flat():
    from artemis.vision.svg_convert.photo_grow import _ring_flat

    return _ring_flat


def test_ring_of_text_on_a_fill_is_flat_and_on_a_photo_is_not():
    rng = np.random.default_rng(3)
    img = np.full((400, 400, 3), 245, np.uint8)
    img[200:400] = rng.integers(0, 255, (200, 400, 3), dtype=np.uint8)  # a textured photo
    assert _ring_flat()(img, (100, 80, 300, 120), 2.0) >= 0.9
    assert _ring_flat()(img, (100, 280, 300, 320), 2.0) < 0.5
