"""Waiting for one's own action on a page that stands still ends early (L-279, run 758919ec step 60: 27 s)."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from PIL import Image, ImageDraw
import pytest

from artemis.mcp.actuators import adb

FORM = Path(__file__).resolve().parents[2] / "fixtures" / "page_jump" / "address_end.jpg"


def _spin(im, n):
    x, y = (320, 690) if n % 2 else (350, 720)
    ImageDraw.Draw(im).ellipse((x, y, x + 24, y + 24), fill=(20, 20, 20))
    return im


def _caret(im, n):
    if n % 2:
        ImageDraw.Draw(im).rectangle((100, 625, 102, 655), fill=(0, 0, 0))
    return im


async def _wait(monkeypatch, page, *, after="my_action", draw=None, timeout_ms=25000):
    clock, looks = [0.0], [0]

    async def sleep(s):
        clock[0] += s

    async def look():
        looks[0] += 1
        im = page.copy()
        out = io.BytesIO()
        (draw(im, looks[0]) if draw else im).save(out, "PNG", compress_level=1)
        return Mock(base64=base64.b64encode(out.getvalue()).decode(), width=640, height=1386, elements=[])

    monkeypatch.setattr(adb.asyncio, "sleep", sleep)
    monkeypatch.setattr(adb.time, "monotonic", lambda: clock[0])
    ctx = Mock()
    ctx.device.device_width, ctx.device.device_height = 640, 1386
    actuator = adb.AdbActuator(ctx)
    actuator.controller.get_screen_data = AsyncMock(side_effect=look)
    res = await actuator.wait_for_screen_change(timeout_ms=timeout_ms, after=after)
    return clock[0], res.message


@pytest.mark.asyncio
async def test_a_filled_form_that_stands_still_is_not_waited_for(monkeypatch):
    waited, message = await _wait(monkeypatch, Image.open(FORM).convert("RGB"))
    assert 8 <= waited < 10 and "external" in message
    assert "không có gì đang tải" not in message  # a request to a server need not show


@pytest.mark.asyncio
async def test_a_blinking_caret_is_no_loading(monkeypatch):
    waited, _ = await _wait(monkeypatch, Image.open(FORM).convert("RGB"), draw=_caret)
    assert waited < 10


@pytest.mark.asyncio
@pytest.mark.parametrize("page, more", [
    (Image.open(FORM).convert("RGB"), {"after": "external"}),
    (Image.open(FORM).convert("RGB"), {"draw": _spin}),
    (Image.new("RGB", (640, 1386), "white"), {}),
    (Image.new("RGB", (640, 1386), "white"), {"draw": _spin}),
])
async def test_what_may_still_come_is_waited_for(monkeypatch, page, more):
    waited, message = await _wait(monkeypatch, page, **more)
    assert waited >= 25 and "external" not in message
