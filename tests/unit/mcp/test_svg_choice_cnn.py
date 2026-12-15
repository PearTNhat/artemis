"""L-166: the small choice-control classifier (benchmarks/img_to_svg/choice_cnn) on plainly drawn controls."""
import sys
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
CNN = Path(__file__).resolve().parents[3] / "benchmarks" / "img_to_svg" / "choice_cnn"
if not (CNN / "model" / "choice_cnn.onnx").exists():
    pytest.skip("choice_cnn model not built", allow_module_level=True)
sys.path.insert(0, str(CNN))
from choice_cnn import predict  # noqa: E402


def _canvas(bg=255):
    return np.full((200, 400, 3), bg, np.uint8)


def test_radio_off_and_on():
    img = _canvas()
    cv2.circle(img, (60, 60), 20, (110, 110, 110), 3, cv2.LINE_AA)
    cv2.circle(img, (200, 60), 20, (230, 120, 20), 3, cv2.LINE_AA)
    cv2.circle(img, (200, 60), 10, (230, 120, 20), -1, cv2.LINE_AA)
    got = predict(img, [[38, 38, 82, 82], [178, 38, 222, 82]])
    assert [c for c, _ in got] == ["radio_off", "radio_on"]


def test_checkbox_off_and_on():
    img = _canvas()
    cv2.rectangle(img, (40, 40), (80, 80), (110, 110, 110), 3, cv2.LINE_AA)
    cv2.rectangle(img, (180, 40), (220, 80), (60, 160, 0), -1, cv2.LINE_AA)
    cv2.polylines(img, [np.array([[188, 60], [198, 71], [213, 49]])], False, (255, 255, 255), 4, cv2.LINE_AA)
    got = predict(img, [[38, 38, 82, 82], [178, 38, 222, 82]])
    assert [c for c, _ in got] == ["check_off", "check_on"]


def test_switch_off_and_on_on_dark():
    img = _canvas(25)
    cv2.rectangle(img, (40, 50), (100, 80), (90, 90, 90), -1, cv2.LINE_AA)
    cv2.circle(img, (55, 65), 13, (200, 200, 200), -1, cv2.LINE_AA)
    cv2.rectangle(img, (180, 50), (240, 80), (200, 150, 30), -1, cv2.LINE_AA)
    cv2.circle(img, (225, 65), 13, (255, 255, 255), -1, cv2.LINE_AA)
    got = predict(img, [[38, 48, 102, 82], [178, 48, 242, 82]])
    assert [c for c, _ in got] == ["switch_off", "switch_on"]


def test_letter_is_not_a_control():
    img = _canvas()
    cv2.putText(img, "A", (45, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (40, 40, 40), 3, cv2.LINE_AA)
    assert predict(img, [[40, 40, 84, 84]])[0][0] == "other"
