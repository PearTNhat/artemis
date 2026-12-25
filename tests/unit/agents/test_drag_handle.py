"""Bottom-sheet grab bar (L-168): run a3447c12, promo sheet over Grab Food, 1280x2772."""

from types import SimpleNamespace

from artemis.vision.drag_handle import HANDLE_LABEL, is_drag_handle, mark_drag_handles

W, H = 1280, 2772
BAR = '<rect data-kind="block" x="576" y="196" width="132" height="14" fill="#fff" stroke="#9e9e9e"/>'


def test_grab_bar_of_the_promo_sheet_is_numbered():
    svg = f'<svg>{BAR}<text data-i="1" x="155" y="329">Deal</text></svg>'
    els = [{"index": 1, "kind": "text", "label": "Deal", "bounds": [155, 280, 1120, 340]}]
    t, f = mark_drag_handles((svg, svg), els, W, H)
    assert f'<rect data-kind="drag-handle" data-i="2" data-label="{HANDLE_LABEL}" x="576" y="196"' in t and t == f
    assert els[-1] == {"index": 2, "kind": "drag-handle", "label": HANDLE_LABEL, "bounds": [576, 196, 708, 210],
                       "state": ""}


def test_not_a_grab_bar():
    assert not is_drag_handle((40, 196, 172, 210), W, H)  # not centred
    assert not is_drag_handle((576, 196, 708, 260), W, H)  # too thick
    assert not is_drag_handle((500, 2600, 780, 2612), W, H)  # system gesture pill at the bottom
    # a centred tab's underline with its label right above
    svg = f"<svg>{BAR}</svg>"
    els = [{"index": 1, "kind": "text", "label": "Tab", "bounds": [590, 140, 690, 190]}]
    t, _ = mark_drag_handles((svg, svg), els, W, H)
    assert "drag-handle" not in t and len(els) == 1


def test_swipe_on_grab_bar_drags_it_to_the_bottom():
    from artemis.mcp.action_executor import McpActionExecutor as ActionExecutor

    ex = object.__new__(ActionExecutor)
    ex._screen_size = lambda: (W, H)
    els = [{"index": 1, "data_kind": "drag-handle", "bounds": [576, 196, 708, 210]}]
    ex._index_elements = lambda state, idx=None: els
    name, wire, _, resolved = ex._sheet_handle_swipe({"direction": "up", "target": 1}, SimpleNamespace(), els)
    assert name == "swipe" and wire["start"] == [502, 73] and wire["end"] == [502, 960]
    assert ex._sheet_handle_swipe({"direction": "up", "target": 2}, SimpleNamespace(), els) is None
    els[0]["data_kind"] = "block"
    assert ex._sheet_handle_swipe({"direction": "up", "target": 1}, SimpleNamespace(), els) is None


def test_a_sheet_dragged_shut_is_not_read_as_a_held_page_scroll():
    """Run 48bcaeb0: the first swipe of the run closed a sheet, and the note after it broke the whole swipe (L-298).
    After a page scroll, the sheet drag must not inherit that scroll's manner either."""
    from artemis.mcp.action_executor import McpActionExecutor

    ex = McpActionExecutor(SimpleNamespace(actuator=SimpleNamespace(controller=None)))
    ex._screen_size = lambda: (W, H)
    sheet = [{"index": 1, "data_kind": "drag-handle", "bounds": [576, 196, 708, 210]}]
    before = [{"text": t, "data_kind": "text", "bounds": [50, y, 400, y + 50]} for t, y in (("Deal", 900), ("Gift", 1300))]
    for held in (None, True):
        if held:
            ex._held_drag = True
        ex._translate_swipe({"direction": "up", "target": 1}, SimpleNamespace(), index_elements=sheet)
        assert ex._lost_rows_note(before, [], "up", H, retried=False) == ""
