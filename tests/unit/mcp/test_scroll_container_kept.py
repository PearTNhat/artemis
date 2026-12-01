"""L-085: an untitled scroll container survives filtering, so scrollability is detected."""

from artemis.mcp.observation import has_large_scrollable
from artemis.utils.ui_filter import filter_ui_hierarchy


def _form():
    # A Compose-style page: an untitled scrollable View holding the fields.
    return [
        {
            "class": "android.widget.FrameLayout",
            "bounds": "[0,0][720,1280]",
            "children": [
                {
                    "class": "android.view.View",
                    "scrollable": "true",
                    "bounds": "[0,176][720,1232]",
                    "children": [
                        {"class": "android.widget.EditText", "text": "", "focusable": "true",
                         "clickable": "true", "bounds": "[96,554][624,682]"},
                        {"class": "android.widget.TextView", "text": "Company",
                         "bounds": "[96,700][300,740]"},
                    ],
                }
            ],
        }
    ]


def test_untitled_scroll_container_is_kept_and_detected():
    filtered = filter_ui_hierarchy(_form(), screen_width=720, screen_height=1280)
    assert has_large_scrollable(filtered, 720, 1280)


def test_page_without_scroll_container_stays_fixed():
    page = _form()
    page[0]["children"][0]["scrollable"] = "false"
    filtered = filter_ui_hierarchy(page, screen_width=720, screen_height=1280)
    assert not has_large_scrollable(filtered, 720, 1280)


def test_no_change_swipe_on_screen_without_container_is_kept_as_evidence():
    from artemis.mcp.action_executor import McpActionExecutor

    ex = McpActionExecutor.__new__(McpActionExecutor)
    ex._last_elements_signature = "sig-1"
    msg = ex._apply_swipe_outcome_feedback(
        base_message="Scrolled down",
        pre_elements=[],
        post_elements=[],
        direction="down",
        screen_unchanged=True,
        scrollable=False,
        curr_sig="sig-1",
    )
    assert msg.startswith("No visible change after scrolling down")
    assert ex.scroll_edge_state() == "bottom"
