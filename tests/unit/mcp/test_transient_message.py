"""Toast / snackbar over the page: found as a neutral pill, trusted only once it closes (run ce21fd03)."""

import asyncio

import cv2
import numpy as np

from artemis.vision import transient_message as tm

W, H = 720, 1280


def _page(pill_color=(72, 68, 70), radius=None):
    img = np.full((H, W, 3), (26, 20, 18), np.uint8)
    cv2.rectangle(img, (33, 562), (689, 776), (128, 70, 50), -1)  # a card above the message
    x1, y1, x2, y2 = 17, 776, 704, 873
    r = radius if radius is not None else (y2 - y1) // 2
    cv2.rectangle(img, (x1 + r, y1), (x2 - r, y2), pill_color, -1)
    cv2.rectangle(img, (x1, y1 + r), (x2, y2 - r), pill_color, -1)
    for cx, cy in ((x1 + r, y1 + r), (x2 - r, y1 + r), (x1 + r, y2 - r), (x2 - r, y2 - r)):
        cv2.circle(img, (cx, cy), r, pill_color, -1)
    cv2.putText(img, "Alarm set for 3 hours", (60, 835), cv2.FONT_HERSHEY_SIMPLEX, 1, (230, 230, 230), 2)
    return img


ELS = [{"index": 1, "data_kind": "block", "text": "Sun Sat", "bounds": [33, 562, 689, 776]},
       {"index": 2, "data_kind": "block", "text": "Alarm set for 3 hours", "bounds": [17, 776, 704, 873]}]


def setup_function():
    tm._permanent.clear()


def test_neutral_pill_low_on_the_screen_is_a_message_candidate():
    assert tm.find_message_pill(ELS, W, H, _page())["index"] == 2


def test_square_cornered_or_accent_coloured_bars_are_not():
    assert tm.find_message_pill(ELS, W, H, _page(radius=12)) is None  # card corners are filled
    assert tm.find_message_pill(ELS, W, H, _page(pill_color=(40, 160, 30))) is None  # primary-colour button
    assert tm.find_message_pill(ELS, W, H, None) is None


def test_wait_returns_when_the_message_closes_and_remembers_a_pill_that_stays(monkeypatch):
    monkeypatch.setattr(tm, "POLL_S", 0.01)
    monkeypatch.setattr(tm, "FADE_S", 0.0)
    monkeypatch.setattr(tm, "MAX_WAIT_S", 0.1)
    shown, closed = _page(), np.full((H, W, 3), (26, 20, 18), np.uint8)
    box = (17, 776, 704, 873)

    async def grab_closed():
        return closed

    async def grab_shown():
        return shown

    assert asyncio.run(tm.wait_message_gone(grab_closed, shown, box, "Alarm set for 3 hours")) is True
    assert asyncio.run(tm.wait_message_gone(grab_shown, shown, box, "Alarm set for 3 hours")) is False
    assert tm.find_message_pill(ELS, W, H, shown) is None  # a pill that stayed is a real control


def test_a_message_leaving_over_a_card_of_the_same_brightness_counts_as_gone():
    """Emulator: grey pill over a blue card, grey level moved by 14 only; the colour of every pixel moved."""
    box = (17, 776, 704, 873)
    shown = np.full((H, W, 3), (72, 70, 70), np.uint8)  # RGB grey ~ 70
    under = np.full((H, W, 3), (50, 62, 128), np.uint8)  # RGB blue card, grey ~ 66
    assert tm.gone(tm._region(shown, box), tm._region(under, box)) is True
    assert tm.gone(tm._region(shown, box), tm._region(shown.copy(), box)) is False
