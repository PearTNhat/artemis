"""Ticking a form whose page jumps after a tap (L-276). Pictures of run 758919ec, 1280x2772 at half size."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image, ImageDraw
import pytest

from artemis.agents.flash.form_applier import _all_controls, extract_probe_screen_rows
from artemis.agents.flash.row_hold import RowNames
from artemis.agents.flash.runner import FlashRunner
from artemis.mcp.actuators import adb
from tests.unit.agents.flash_phone import H as DH, W as DW, picture_of, text

FX = Path(__file__).resolve().parents[2] / "fixtures" / "page_jump"
SCREENS = json.loads((FX / "screens.json").read_text(encoding="utf-8"))
W, H = 1280, 2772


def _picture(name):
    return Image.open(FX / f"{name}.jpg").convert("RGB")


def _png(im):
    out = io.BytesIO()
    im.save(out, "PNG", compress_level=1)
    return out.getvalue()


def _frame(name, tick=None, on="checked"):
    """The screen, with ``tick`` drawn as selected the way the app draws it."""
    im, els = _picture(name), [dict(e) for e in SCREENS[name]]
    for e in els:
        if tick and e["text"] == tick and e["data_kind"] in ("checkbox", "radio", "switch"):
            e.update(checked=True, data_state=on)
            ImageDraw.Draw(im).rounded_rectangle([v / 2 for v in e["bounds"]], 6, fill=(80, 175, 90))
    return _png(im), els


class Device:
    """``moves``: (frame, name of the control under the finger | "swipe up" | "back") -> next frame."""

    def __init__(self, frames, moves, start, keyboard=(), size=(W, H)):
        self.frames, self.moves, self.at, self.keyboard = frames, moves, start, keyboard
        self.size, self.sent, self.looks = size, [], 0

    def see(self, state):
        state.latest_screenshot, state.indexed_elements = self.frames[self.at]
        return True

    async def refresh(self, state):
        self.looks += 1
        return self.see(state)

    async def photo(self, _state):
        return self.frames[self.at][0]

    async def execute(self, name, args, _tc, state, **_):
        what = "back" if name == "press_key" else f"swipe {args.get('direction')}"
        if name == "click":
            aimed = next(e for e in state.indexed_elements if e["index"] == args["target"])["bounds"]
            x, y = (aimed[0] + aimed[2]) / 2, (aimed[1] + aimed[3]) / 2
            what = next((c.get("hit") or c["label"] for c in _named(self.frames[self.at][1], self.size)
                         if c["box"][0] <= x <= c["box"][2] and c["box"][1] <= y <= c["box"][3]), "nothing")
        self.sent.append(what)
        after = self.moves.get((self.at, what), self.at)
        moved, self.at = after != self.at, after
        if name != "click":
            self.see(state)
        return SimpleNamespace(status="success", text_summary="Done." if moved else "(no visible change)", metadata={})


def _named(els, size):
    out = _all_controls(els, *size)
    for c in out:
        c["hit"] = c["el"].get("hit")
    return out


def _runner(monkeypatch, device, groups, picks, probe=None):
    r = object.__new__(FlashRunner)
    r.ctx = SimpleNamespace(device=SimpleNamespace(device_width=device.size[0], device_height=device.size[1], device_id="t"))
    r.executor, r.controller = device, MagicMock()
    r._capture_live_shot_bytes, r._refresh_live_state = device.photo, device.refresh

    async def shown(_controller):
        return device.at in device.keyboard

    monkeypatch.setattr(adb, "_keyboard_shown", shown)
    listed = [{"title": t, "options": [{"label": n} for n in ns]} for t, ns in groups.items()]
    pages = probe or [device.at]
    r._form_probe_map = {
        "start_els": None, "pinned_keys": set(), "scrolled": 0, "span": 520, "at_bottom": True,
        "group_titles": list(groups),
        "screens": [{"screen_idx": i, "els": device.frames[p][1], "rows": extract_probe_screen_rows(
            device.frames[p][1], listed, list(range(len(listed))), *device.size)} for i, p in enumerate(pages)]}
    r._pending_form_selections = [{"group": g, "label": lb, "verified": False, "seen": False} for g, lb in picks]
    state = SimpleNamespace(screen_scrollable=True)
    device.see(state)
    return r, state


def _verified(r):
    return [p["label"] for p in r._pending_form_selections if p.get("verified")]


TOPPINGS = [e["text"] for n in ("toppings", "toppings_jumped") for e in SCREENS[n] if e["data_kind"] == "checkbox"]


@pytest.mark.asyncio
async def test_the_next_pick_is_found_again_after_the_page_jumped_by_whole_rows(monkeypatch):
    """Steps 31-33: the tick boxes line up after the jump, so 'Pudding phô mai' was ticked for 'Trân châu khoai môn'."""
    first, second = "Phô mai dăm", "Trân châu khoai môn"
    jumped, els = _frame("toppings_jumped")
    d = Device(
        {"start": _frame("toppings"), "jumped": (jumped, els), "right": _frame("toppings_jumped", second),
         "wrong": _frame("toppings_jumped", "Pudding phô mai")},
        {("start", first): "jumped", ("jumped", second): "right", ("jumped", "Pudding phô mai"): "wrong"}, "start")
    r, state = _runner(monkeypatch, d, {"Topping": list(dict.fromkeys(TOPPINGS))}, [("Topping", first), ("Topping", second)])
    out = await r._apply_form_selections(state, "t")
    assert d.sent == [first, second]
    assert _verified(r) == [first, second] and not out["unconfirmed"]


@pytest.mark.asyncio
async def test_a_switch_the_page_carried_away_is_not_tapped_at_its_old_place(monkeypatch):
    """Steps 57-58: the radio opened the keyboard, the tap for the switch hit nothing and was reported as done."""
    radio, switch = "Khác", "Không áp dụng cho địa chỉ này"
    d = Device(
        {"start": _frame("address"), "keyboard": _frame("address_keyboard"), "end": _frame("address_end"),
         "up": _frame("address", radio), "done": _frame("address", switch, "on")},
        {("start", radio): "keyboard", ("keyboard", "back"): "end", ("keyboard", "nothing"): "end",
         ("end", "swipe up"): "up", ("up", switch): "done"}, "start", keyboard=("keyboard",))
    groups = {"Thông tin khác": [switch], "Hướng dẫn giao đơn": ["Gặp mặt ở sảnh", radio]}
    d.frames["probe_end"] = _frame("address_end")
    for e in d.frames["probe_end"][1]:
        if e["data_kind"] == "radio":
            e.pop("checked", None)
            e["data_state"] = "unchecked"
    r, state = _runner(monkeypatch, d, groups, [("Thông tin khác", switch), ("Hướng dẫn giao đơn", radio)],
                       probe=["start", "probe_end"])
    await r._apply_form_selections(state, "t")
    assert d.sent == [radio, "back", "swipe up", switch]
    assert _verified(r) == [switch, radio]


def _page(groups, ticked=(), *, shift=0, gone=(), price="Add 10.000"):
    els, y = [], 700 + shift
    for title, names in groups.items():
        els.append(text(len(els), title, y, bold=True))
        for n in names:
            y += 150
            key = f"{title}/{n}"
            els.append(text(len(els), n, y))
            state = "" if key in gone else "checked" if key in ticked else "unchecked"
            els.append({"index": len(els), "text": "", "hit": key, "data_kind": "checkbox", "checked": key in ticked,
                        "bounds": [1100, y, 1160, y + 60], "data_state": state})
        y += 150
    els.append(text(len(els), price, 2450, kind="block"))
    return picture_of(els), els


TWINS = {"Ice": ["None", "Less", "Full"], "Sugar": ["None", "Less", "Full"]}


@pytest.mark.asyncio
async def test_a_page_that_stands_still_costs_one_look_at_the_end(monkeypatch):
    """The price in the button changes with every tick: that is no jump."""
    d = Device(
        {"a": _page(TWINS), "b": _page(TWINS, ["Sugar/Less"], price="Add 15.000"),
         "c": _page(TWINS, ["Sugar/Less", "Ice/Less"], price="Add 20.000")},
        {("a", "Sugar/Less"): "b", ("b", "Ice/Less"): "c"}, "a", size=(DW, DH))
    r, state = _runner(monkeypatch, d, TWINS, [("Ice", "Less"), ("Sugar", "Less")])
    out = await r._apply_form_selections(state, "t")
    assert d.sent == ["Sugar/Less", "Ice/Less"] and d.looks == 1
    assert out["applied_count"] == 2


@pytest.mark.asyncio
async def test_a_tick_in_a_group_does_not_confirm_the_same_name_in_another(monkeypatch):
    d = Device({"a": _page(TWINS), "b": _page(TWINS, ["Ice/Less"])}, {("a", "Ice/Less"): "b"}, "a", size=(DW, DH))
    r, state = _runner(monkeypatch, d, TWINS, [("Ice", "Less"), ("Sugar", "Less")])
    out = await r._apply_form_selections(state, "t")  # the tap in Sugar does nothing
    assert [p["group"] for p in r._pending_form_selections if p.get("verified")] == ["Ice"]
    assert out["unconfirmed"] == ["Sugar: 'Less'"]


@pytest.mark.asyncio
async def test_a_box_that_was_cleared_is_looked_at_and_ticked_again(monkeypatch):
    """The box was on, but could not be read: the tap cleared it."""
    one = {"Ice": ["None", "Less"]}
    d = Device({"a": _page(one, ["Ice/Less"], gone=["Ice/Less"]), "b": _page(one), "c": _page(one, ["Ice/Less"])},
               {("a", "Ice/Less"): "b", ("b", "Ice/Less"): "c"}, "a", size=(DW, DH))
    d.frames["a"][1][4]["checked"] = False
    r, state = _runner(monkeypatch, d, one, [("Ice", "Less")])
    im, els = _page(one, ["Ice/Less"])
    d.frames["a"] = (im, d.frames["a"][1])
    d.see(state)
    await r._apply_form_selections(state, "t")
    assert d.sent == ["Ice/Less", "Ice/Less"] and _verified(r) == ["Less"]


@pytest.mark.asyncio
async def test_without_a_picture_after_the_tap_nothing_is_confirmed_by_it(monkeypatch):
    one = {"Ice": ["None", "Less"]}
    d = Device({"a": _page(one)}, {}, "a", size=(DW, DH))
    for e in d.frames["a"][1]:
        if e["data_kind"] == "checkbox":
            e["data_kind"] = "radio"
    r, state = _runner(monkeypatch, d, one, [("Ice", "Less")])

    async def no_photo(_state):
        return None

    r._capture_live_shot_bytes = no_photo
    out = await r._apply_form_selections(state, "t", skip_final_observe=True)
    assert _verified(r) == [] and out["unconfirmed"] == ["Ice: 'Less'"]


@pytest.mark.asyncio
async def test_without_a_picture_the_page_is_read_again_before_the_next_tap(monkeypatch):
    """The page jumped and the phone gave no picture: the next tap used the old place."""
    first, second = "Phô mai dăm", "Trân châu khoai môn"
    d = Device(
        {"start": _frame("toppings"), "jumped": _frame("toppings_jumped"), "right": _frame("toppings_jumped", second)},
        {("start", first): "jumped", ("jumped", second): "right"}, "start")
    r, state = _runner(monkeypatch, d, {"Topping": list(dict.fromkeys(TOPPINGS))}, [("Topping", first), ("Topping", second)])

    async def no_photo(_state):
        return None

    r._capture_live_shot_bytes = no_photo
    await r._apply_form_selections(state, "t")
    assert d.sent == [first, second]


@pytest.mark.asyncio
async def test_a_page_that_jumps_after_the_check_leaves_no_silent_extra_tick(monkeypatch):
    """The picture after the first tap still shows the old place; the page moves before the second tap."""
    first, second, wrong = "Phô mai dăm", "Trân châu khoai môn", "Pudding phô mai"
    both, els = _frame("toppings_jumped", wrong)
    more = _frame("toppings_jumped", second)
    im = Image.open(io.BytesIO(both)).convert("RGB")
    box = next(e["bounds"] for e in els if e["text"] == second and e["data_kind"] == "checkbox")
    im.paste(Image.open(io.BytesIO(more[0])).crop([v // 2 for v in box]), (box[0] // 2, box[1] // 2))
    done = [{**e, **({"checked": True, "data_state": "checked"} if e["text"] == second and e["data_kind"] == "checkbox"
                     else {})} for e in els]
    d = Device(
        {"start": _frame("toppings"), "ticked": _frame("toppings", first), "jumped": _frame("toppings_jumped"),
         "wrong": (both, els), "both": (_png(im), done)},
        {("start", first): "ticked", ("jumped", wrong): "wrong", ("wrong", second): "both"}, "start")
    r, state = _runner(monkeypatch, d, {"Topping": list(dict.fromkeys(TOPPINGS))}, [("Topping", first), ("Topping", second)])
    send = d.execute

    async def late(name, args, tc, st, **k):
        if d.at == "ticked":
            d.at = "jumped"
        return await send(name, args, tc, st, **k)

    d.execute = late
    out = await r._apply_form_selections(state, "t")
    assert d.sent == [first, wrong, second]
    assert out["extra"] == [f"Topping: '{wrong}'"]


@pytest.mark.asyncio
async def test_a_box_that_was_ticked_before_is_no_extra(monkeypatch):
    d = Device({"a": _page(TWINS, ["Ice/Full"]), "b": _page(TWINS, ["Ice/Full", "Sugar/Less"])},
               {("a", "Sugar/Less"): "b"}, "a", size=(DW, DH))
    r, state = _runner(monkeypatch, d, TWINS, [("Sugar", "Less")])
    assert (await r._apply_form_selections(state, "t"))["extra"] == []


@pytest.mark.parametrize("before, after, label, here", [
    ("toppings", "toppings_jumped", "Phô mai dăm", False),
    ("address", "address_keyboard", "Khác", False),
    ("address_keyboard", "address_end", "Khác", False),
    ("toppings", "toppings", "Phô mai dăm", True),
])
def test_rows_are_known_by_their_names(before, after, label, here):
    els = SCREENS[before]
    rows = [c for c in _all_controls(els, W, H) if c["type"] != "chip"]
    names = RowNames(_picture(before), [c["box"] for c in rows], rows, els, W)
    box = next(c["box"] for c in rows if c["label"] == label)
    assert names.compare(_picture(after), box) == (here, here)
