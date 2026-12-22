"""L-256: list rows are told apart by their card, not by the one line that was read as their name."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tests.unit.agents.test_flash_run_5737f914 import _list_runner


def _screen(*cards, bold=False):
    """Cards of a list: a picture and the lines beside it, the first one read as the name."""
    els = []
    for n, lines in enumerate(cards):
        y = 300 + 500 * n
        els.append({"data_kind": "image", "text": "", "bounds": [50, y, 410, y + 360]})
        for k, line in enumerate(lines):
            els.append({"data_kind": "text", "text": line, "bold": bold and k == 0,
                        "bounds": [460, y + 10 + 70 * k, 1100, y + 58 - 8 * bool(k) + 70 * k]})
    return [{**e, "index": i} for i, e in enumerate(els)]


def _names(r):
    """The model that answers well: the first line that ends in "shop"."""
    async def ask(prompt):
        r.asked.append(prompt)
        out = {}
        for n, row in enumerate(prompt.split("ROWS:")[1].split("For each row")[0].split("Row ")[1:], 1):
            lines = [x.split(". ", 1)[1] for x in row.splitlines()[1:] if ". " in x]
            out[str(n)] = next((k for k, x in enumerate(lines, 1) if x.endswith("shop")), 0)
        return {"names": out}
    return ask


def _runner(els):
    r = _list_runner(els, None)
    r.asked = []
    r._ask_pick_model = _names(r)
    return r


def _settle(r):
    asyncio.run(r._settle_doubtful_rows())
    return r._list_labels()


def _card(r, labels):
    shown = []

    async def show(options, question, screenshot):
        shown.append([o["label"] for o in options][:-1])  # the last one is "show more"
        return {"type": "option", "option_id": "1"}, 0.0

    args = {"question": "?", "options": [{"id": str(n), "label": lb} for n, lb in enumerate(labels, 1)]}
    asyncio.run(r._ask_from_list(show, args, SimpleNamespace(indexed_elements=[], latest_screenshot=None), "t", None))
    return shown[0]


def test_two_rows_read_by_the_same_badge_are_two_items():
    r = _runner(_screen(["Best seller", "Alpha shop"], ["Best seller", "Beta shop"], ["Gamma shop"]))
    assert _settle(r) == ["Alpha shop", "Beta shop", "Gamma shop"]


def test_a_badge_settled_on_one_screen_says_nothing_about_the_next():
    r = _runner(_screen(["Best seller", "Alpha shop"], ["Beta shop"]))
    assert _settle(r) == ["Alpha shop", "Beta shop"]
    r._see_list(_screen(["Beta shop"], ["Best seller", "Delta shop"], ["Gamma shop"]), 1)
    assert _settle(r) == ["Alpha shop", "Beta shop", "Delta shop", "Gamma shop"]


def test_a_line_without_a_name_hides_only_its_own_row():
    r = _runner(_screen(["Free delivery"], ["Beta shop"]))
    assert _settle(r) == ["Beta shop"]
    r._see_list(_screen(["Beta shop"], ["Free delivery", "Delta shop"]), 1)
    assert _settle(r) == ["Beta shop", "Delta shop"]


def test_the_same_screen_read_again_asks_nothing():
    screen = _screen(["Best seller", "Alpha shop"], ["Free delivery"], ["Beta shop"])
    r = _runner(screen)
    first = _settle(r)
    r._see_list(screen)
    assert _settle(r) == first == ["Alpha shop", "Beta shop"] and len(r.asked) == 1


def test_the_card_is_built_anew_when_every_name_was_wrong():
    r = _runner(_screen(["Best seller", "Alpha shop"], ["Top rated", "Beta shop"]))
    assert _card(r, ["Best seller", "Top rated"]) == ["Alpha shop", "Beta shop"]


TWINS = (["Same shop", "Open now", "1.2 km"], ["Same shop", "Open now", "3.4 km"], ["Beta shop", "2 km"])


def test_twins_on_one_screen_are_shown_with_what_tells_them_apart():
    r = _runner(_screen(*TWINS, bold=True))
    want = ["Same shop · 1.2 km", "Same shop · 3.4 km", "Beta shop"]
    assert r._list_labels() == want and _card(r, ["Same shop", "Beta shop"]) == want


def test_a_picked_twin_is_found_again_by_its_own_line():
    r = _runner(_screen(*TWINS, bold=True))
    later = _screen(["Beta shop", "2 km"], ["Same shop", "Open now", "3.4 km"], ["Same shop", "Open now", "1.2 km"], bold=True)
    r._see_list(later)
    assert len(r._list_labels()) == 3
    title = lambda n: [e["index"] for e in later if e["text"] == "Same shop"][n]
    assert r._pick_index_on_screen("Same shop · 1.2 km", later) == title(1)
    assert r._pick_index_on_screen("Same shop · 3.4 km", later) == title(0)
    alone = _screen(["Beta shop", "2 km"], ["Same shop", "Open now", "3.4 km"], bold=True)
    assert r._pick_index_on_screen("Same shop · 1.2 km", alone) is None


def test_twins_found_after_one_of_them_was_known():
    r = _runner(_screen(TWINS[0], TWINS[2], bold=True))
    assert r._list_labels() == ["Same shop", "Beta shop"]
    r._see_list(_screen(TWINS[1], TWINS[0], ["Gamma shop"], bold=True), 1)
    assert sorted(r._list_labels()) == ["Beta shop", "Gamma shop", "Same shop · 1.2 km", "Same shop · 3.4 km"]


def test_two_rows_nothing_tells_apart_stay_one():
    r = _runner(_screen(["Same shop", "Open now"], ["Same shop", "Open now"], ["Beta shop"], bold=True))
    assert r._list_labels() == ["Same shop", "Beta shop"]


def test_twins_behind_a_badge_are_two_items():
    r = _runner(_screen(["Best seller", "Same shop", "1.2 km"], ["Best seller", "Same shop", "3.4 km"], ["Beta shop"]))
    assert _settle(r) == ["Same shop · 1.2 km", "Same shop · 3.4 km", "Beta shop"]


def test_a_picked_twin_is_the_one_that_is_opened():
    screen = _screen(["Pho", "Open now", "Tran Hung Dao street"], ["Pho", "Open now", "Le Loi street"], ["Beta shop"], bold=True)
    r = _runner(screen)
    taps = []

    async def execute(name, args, *_a, **_k):
        taps.append(args["target"])
        return SimpleNamespace(status="success", metadata={}, text_summary="")

    r.executor = SimpleNamespace(execute=execute)
    r._raise_if_device_offline = lambda **_: None
    r._diagnostic_log_target = lambda: (None, None)
    res = asyncio.run(r._apply_pick_selection("Pho · Le Loi street", SimpleNamespace(indexed_elements=screen, latest_screenshot=None), "t"))
    assert res["applied"] and taps == [[e["index"] for e in screen if e["text"] == "Pho"][1]]
