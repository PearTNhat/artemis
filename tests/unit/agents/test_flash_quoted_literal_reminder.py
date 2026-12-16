"""L-078 quoted-literal reminder: placeholders and headings seen earlier (run b78cbd10, L-172)."""

from artemis.agents.flash.runner import FlashRunner
from artemis.workflow.targets import normalize_field_value

GOAL = "Mở trang 'MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER', chọn món, dừng khi thấy 'Đã chọn: ...'"
FINAL_SCREEN = ["MUA 1 MÓN MỚI - TẶNG 1 BE.", "Đã chọn: Triple Luck Matcha M, Sợi Pha Lê"]


def _runner(seen_titles):
    r = object.__new__(FlashRunner)
    r.goal = GOAL
    r._acted_screen_titles = seen_titles
    r._screen_text_blob = lambda state, xml, editable_ok=True: "|".join(normalize_field_value(t) for t in FINAL_SCREEN)
    return r


def test_ellipsis_is_a_placeholder_and_a_heading_seen_earlier_counts():
    """The final screen shows the title cut short by the app and "Đã chọn: <the picks>": nothing is missing,
    so the model is not sent back (it re-asked the user after 10/10 picks were applied)."""
    r = _runner(["MUA 1 MÓN MỚI - TẶNG 1 BESTSELLER TUỲ CHỌN KHI MUA COMBO"])
    assert r._consume_missing_requested_literals(None, None, quoted=True) == []


def test_a_heading_never_seen_is_still_reported():
    r = _runner([])
    assert r._consume_missing_requested_literals(None, None, quoted=True) == ["MUA 1 MÓN MỚI - TẶNG 1 BEST SELLER"]


def test_texts_the_probe_saw_count_even_read_without_marks():
    """Run 5b0776c4: the full heading was only on the probe's first screen (mid-screen, not a title band) and
    "Đã chọn" was read "Đã chon"; the model, sent back, asked the user again."""
    r = _runner([])
    r._screen_text_blob = lambda state, xml, editable_ok=True: normalize_field_value("MUA 1 MÓN MỚI TẶNG 1 BE..")
    r._remember_seen_texts([
        {"text": "MUA 1 MÓN MỚI - TẶNG 1 BESTSELLER TUỲ CHỌN KHI MUACOMBO", "bounds": [29, 649, 679, 797]},
        {"text": "Đã chon: (chưa có)", "bounds": [33, 850, 689, 933]},
    ])
    assert r._consume_missing_requested_literals(None, None, quoted=True) == []
