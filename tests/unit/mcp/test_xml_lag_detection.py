"""The accessibility tree can trail the pixels right after a scroll (run 9e2d28c3:
every node kept its pre-scroll position, the row to tap was missing, and OCR read the
same texts elsewhere). ``_xml_lags_pixels`` spots that so observe() re-captures."""

from artemis.mcp.observation import _xml_lags_pixels

H = 1280


def _xml(text, cy):
    return {"text": text, "center": [100, cy], "bounds": [48, cy - 20, 400, cy + 20]}


def _ocr(text, cy):
    return {"text": text, "center": [100, cy], "is_ocr": True, "ocr_virtual": True}


def test_same_texts_read_far_from_their_nodes_mean_a_lagging_tree():
    elements = [
        _xml("12:35 AM", 785), _xml("Time zone", 900), _xml("Use location", 1110),
        _ocr("12:35 AM", 300), _ocr("Time zone", 418), _ocr("Use locale default", 1040),
    ]
    assert _xml_lags_pixels(elements, H) == 2


def test_fresh_tree_or_single_coincidence_does_not_trigger():
    fresh = [_xml("Time zone", 418), _xml("12:35 AM", 300), _ocr("Canvas label", 700)]
    assert _xml_lags_pixels(fresh, H) == 0
    # A repeated heading legitimately appearing twice is one text, below the threshold of 2.
    one = [_xml("Time zone", 418), _ocr("Time zone", 900)]
    assert _xml_lags_pixels(one, H) == 1
    # OCR labels of icons and near-identical heights never count.
    near = [_xml("Save", 100), {"text": "Save", "center": [600, 110], "is_ocr": True, "ocr_virtual": True}]
    assert _xml_lags_pixels(near, H) == 0
    assert _xml_lags_pixels([], H) == 0
    assert _xml_lags_pixels(fresh, None) == 0
