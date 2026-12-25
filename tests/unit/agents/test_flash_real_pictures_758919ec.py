"""Run 758919ec from the picture to the decision: the dish name (L-280), a form group read on two screens (L-281), and
which system dialog is open (L-278)."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from artemis.agents.flash.dialog_consent import DialogConsent, question_areas
from artemis.agents.flash.form_stitcher import stitch_and_group
from artemis.agents.flash.svg_choice import _box, _right_title, _text
from artemis.vision.svg_observation import build_svg_observation

_FIX = Path(__file__).resolve().parents[2] / "fixtures" / "svg_regression"
W, H = 1280, 2772


def _read(name):
    raw = (_FIX / name).read_bytes()
    return raw, build_svg_observation(raw)["elements"]


def _jpg(im, quality=80):
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality)
    return out.getvalue()


def test_the_dish_is_named_by_its_title():
    _, els = _read("shop_dish_with_description_a3862189.jpg")
    texts = [(e, _box(e)) for e in els if e["data_kind"] == "text" and _text(e)]
    assert _right_title((89, 1764, 402, 2080), texts, W, H) == "Trà sữa hạnh nhân"


def test_the_choices_of_two_screens_are_one_group():
    pages = [_read(n)[1] for n in ("delivery_form_middle_4e6d5f0b.jpg", "delivery_form_end_2720eec9.jpg")]
    groups = stitch_and_group(pages, width=W, height=H)["groups"]
    assert [(g["title"], [o["label"] for o in g["options"]]) for g in groups] == [
        ("Hướng dẫn giao đơn", ["Gặp mặt ở sảnh", "Khác"])]


def test_one_word_of_the_question_makes_another_dialog():
    raw, els = _read("gms_location_accuracy_dialog_ea1d0137.jpg")
    dialog = DialogConsent("p", els, raw, [])
    shown = Image.open(io.BytesIO(raw)).convert("RGB")
    assert dialog.shown_by(_jpg(shown))

    pressed = shown.copy()
    pressed.paste((60, 90, 100), (800, 2280, 1070, 2390))  # the button and the clock
    pressed.paste((69, 69, 69), (80, 60, 380, 120))
    assert dialog.shown_by(_jpg(pressed))

    other = shown.copy()
    word = shown.crop((320, 850, 440, 910))  # a word of the list, over the last two of the title ("vị trí")
    other.paste(shown.getpixel((300, 720)), (405, 610, 525, 675))
    other.paste(word, (405, 612))
    assert not dialog.shown_by(_jpg(other))


def test_the_question_ends_above_the_buttons():
    _, els = _read("gms_location_accuracy_dialog_ea1d0137.jpg")
    areas = question_areas(els, H)
    assert min(a[1] for a in areas) > 400 and max(a[3] for a in areas) < 2270
