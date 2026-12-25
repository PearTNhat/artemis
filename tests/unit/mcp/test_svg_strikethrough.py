"""An old price is crossed out; the bar of a Han character is not a stroke through the text (L-326)."""

from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from artemis.vision.svg_convert.img_to_svg import _strikethrough

FIXTURES = Path(__file__).parents[2] / "fixtures/svg_regression"


@pytest.mark.parametrize("picture, box, struck", [
    ("grab_menu_old_cart_ea1d0137.jpg", (619, 1800, 749, 1842), True),  # 62.000: the feet of its zeros are wide
    ("shop_dish_with_description_a3862189.jpg", (626, 1979, 755, 2021), True),
    ("grab_menu_old_cart_ea1d0137.jpg", (457, 1798, 607, 1844), False),  # the price beside it
    ("form_end_36ef56da.jpg", (580, 1412, 682, 1475), False),  # two Han characters
])
def test_only_a_line_through_the_whole_text_is_a_strikethrough(picture, box, struck):
    image = np.array(Image.open(FIXTURES / picture).convert("RGB"))
    assert bool(_strikethrough(image, box)) == struck
