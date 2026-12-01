"""A no-effect tap on a disabled element says so (device run fdbc0605: the 24-hour
switch row was enabled:false until another toggle changed; the model kept tapping)."""

from artemis.mcp.action_executor import _disabled_element_at

ELEMENTS = [
    {"text": "", "bounds": [0, 0, 720, 1280], "enabled": "true"},
    {"text": "Use locale default", "bounds": [47, 1020, 368, 1076], "enabled": "true"},
    {"text": "Use 24-hour format", "bounds": [47, 1140, 392, 1194], "enabled": "false"},
]


def test_disabled_innermost_element_is_reported():
    el = _disabled_element_at(ELEMENTS, [306, 912], 720, 1280)
    assert el is not None and el["text"] == "Use 24-hour format"


def test_enabled_target_or_unknown_geometry_is_not_reported():
    assert _disabled_element_at(ELEMENTS, [200, 820], 720, 1280) is None  # enabled row
    assert _disabled_element_at(ELEMENTS, [306, 912], None, 1280) is None
    assert _disabled_element_at(ELEMENTS, None, 720, 1280) is None
    assert _disabled_element_at([], [306, 912], 720, 1280) is None


def test_elements_signature_ignores_ocr_read_text():
    """Run 400d4495: an OCR-only screen read 'Use location' then 'Usellocation' from the
    same pixels, so every no-effect tap looked like a screen change."""
    from artemis.mcp.action_executor import McpActionExecutor

    sig = McpActionExecutor._elements_signature
    a = [
        {"text": "Use location", "center": [200, 1100], "is_ocr": True, "ocr_virtual": True},
        {"text": "", "center": [630, 1130], "ocr_label": True, "checked": "false"},
        {"text": "Time zone", "center": [100, 900]},
    ]
    b = [
        {"text": "Usellocation", "center": [201, 1101], "is_ocr": True, "ocr_virtual": True},
        {"text": "toggle", "center": [630, 1130], "ocr_label": True, "checked": "false"},
        {"text": "Time zone", "center": [100, 900]},
    ]
    assert sig(a) == sig(b)
    c = [dict(x) for x in b]
    c[2]["text"] = "Region"  # a real XML text change still counts
    assert sig(a) != sig(c)
    d = [dict(x) for x in a]
    d[1]["checked"] = "true"  # a state change on an OCR-labelled control still counts
    assert sig(a) != sig(d)


def test_elements_signature_sees_a_row_becoming_enabled():
    """Run aab8ace4: turning off a master toggle enabled another row; the tap was
    reported '(no visible change)' because 'enabled' was not part of the signature."""
    from artemis.mcp.action_executor import McpActionExecutor

    sig = McpActionExecutor._elements_signature
    before = [{"text": "Use 24-hour format", "center": [200, 1150], "enabled": "false"}]
    after = [{"text": "Use 24-hour format", "center": [200, 1150], "enabled": "true"}]
    assert sig(before) != sig(after)
