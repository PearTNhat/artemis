# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A second look at a line VietOCR is unsure of: Chinese characters (L-288), the sign of amounts (L-289), symbols and
other scripts (L-292).

VietOCR knows Latin letters only, so it invents text for Chinese ("爆爆珠" -> "1914"), another one on every screen: the
same row then looks like two. The Chinese model that ships with RapidOCR tells where such characters are. A line keeps
them while it is read and cached; ``latin_only`` then leaves them out of a page written in another language.
"""

from __future__ import annotations

from collections.abc import Callable
from difflib import SequenceMatcher
from itertools import groupby
from pathlib import Path
import re
import threading
import unicodedata
from typing import Any, NamedTuple

from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

__all__ = ["UNREAD", "Reading", "has_han", "is_han_only", "is_odd_amount", "same_word", "is_han_page", "latin_only", "lone_han", "read_again"]

_HAN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LETTER = re.compile(r"[^\W_]")
_AMOUNT = re.compile(r"([+\-−]?\d{1,3}(?:[.,]\d{3})+)([gdđ₫]?)")  # it reads "đ" as "g"
_NO_AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d{3})*[.,]\d{4}")  # "10.0000": the last digit is a "đ"
_SURE_HAN = 0.85
_SURE_HAN_LINE = 0.75  # three or more and nothing else on the line: no Vietnamese line of 70 screens (L-344)
_SURE_AMOUNT = 0.9
_SURE_SYMBOL = 0.9
_SURE_LINE = 0.85
_ALIKE = 0.35  # below it the two models did not read the same letters (138 screens: no Vietnamese line, L-292)
_SYMBOLS = "$@★"
UNREAD = "\ufffd"

_lock = threading.Lock()
_recognizer: Any = None
_failed = False


class Reading(str):
    """The text as read, with ``settled``: what is left once the invented words are out. The steps that look for shapes
    need the first one: a letter invented for an icon is how they find that icon (L-292)."""

    settled: str

    def __new__(cls, read: str, settled: str) -> Reading:
        text = super().__new__(cls, read)
        text.settled = settled
        return text


class _Char(NamedTuple):
    text: str
    x: float  # centre, as a fraction of the line's width
    score: float


def has_han(text: str) -> bool:
    return bool(_HAN.search(text or ""))


def is_han_only(text: str) -> bool:
    return has_han(text) and not _LETTER.search(_HAN.sub("", text))


def _load() -> Any:
    global _recognizer, _failed
    with _lock:
        if _recognizer is None and not _failed:
            try:
                import rapidocr_onnxruntime
                from rapidocr_onnxruntime.ch_ppocr_rec import TextRecognizer

                model = Path(rapidocr_onnxruntime.__file__).parent / "models" / "ch_PP-OCRv4_rec_infer.onnx"
                _recognizer = TextRecognizer({
                    "model_path": str(model), "use_cuda": False, "use_dml": False, "intra_op_num_threads": 1,
                    "inter_op_num_threads": 1, "rec_batch_num": 1, "rec_img_shape": [3, 48, 320]})
            except Exception as e:  # pylint: disable=broad-exception-caught
                _failed = True
                logger.warning(f"Chinese characters cannot be told apart from Vietnamese text: {e!r}")
        return _recognizer


def _look(img: Any) -> list[_Char]:
    """The characters of a line picture (PIL), spaces left out. Empty when the model is missing."""
    model = _load()
    if model is None:
        return []
    import numpy as np

    text, _, info = model(np.asarray(img.convert("RGB"))[:, :, ::-1], return_word_box=True)[0][0]
    columns, _, places, _, scores = info
    at = [x for place in places for x in place]
    if not columns or not len(text) == len(at) == len(scores):
        return []
    return [_Char(c, (x + 0.5) / columns, s) for c, x, s in zip(text, at, scores) if c != " "]


def _han_score(chars: list[_Char]) -> float:
    han = [c.score for c in chars if has_han(c.text)]
    return sum(han) / len(han) if han else 0.0


def _plain(char: str) -> str:
    """The letter without its accent, as the second model reads it; "" for anything but letters and digits."""
    if char in "đĐ₫":
        return "d"
    bare = unicodedata.normalize("NFKD", char).lower()[:1]
    return bare if bare.isalnum() else ""


def _joined(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _settle(read: str, chars: list[_Char]) -> str:
    """``read`` with what the second model shows to be no letters: symbols put right, words invented for a picture
    beside the text left out, ``UNREAD`` when the two have nothing in common."""
    mine = [(p, n) for n, c in enumerate(read) if (p := _plain(c))]
    other = [(_plain(c.text) or c.text, c) for c in chars if _plain(c.text) or c.text in _SYMBOLS]
    if not mine:
        return read
    match = SequenceMatcher(None, [p for p, _ in mine], [p for p, _ in other], autojunk=False)
    symbols_only = bool(other) and all(c.text in _SYMBOLS for _, c in other)
    if len(mine) >= 4 and not symbols_only and match.ratio() < _ALIKE:
        return Reading(read, UNREAD)
    sure = bool(chars) and sum(c.score for c in chars) / len(chars) >= _SURE_LINE
    starred = bool(chars) and chars[-1].text == "*"  # required_mark.py reads that one on the pixels
    out, steps, invented = list(read) + [""], match.get_opcodes(), []
    for n, (step, a, b, c, d) in enumerate(steps):
        if step == "equal":
            continue
        first, last = n == 0, n == len(steps) - 1
        start, end = (mine[a][1], mine[b - 1][1] + 1) if b > a else (mine[a][1] if a < len(mine) else len(read),) * 2
        new = [char for _, char in other[c:d]]
        if new and all(char.text in _SYMBOLS and char.score >= _SURE_SYMBOL for char in new):
            text = "".join(char.text for char in new)
            if "@" in text:
                if first or last or b == a:  # a picture beside the words looks like one
                    continue
                start, end = len(read[:start].rstrip()), len(read) - len(read[end:].lstrip())
            elif b == a and text != "★":
                continue
            if b > a:
                out[start:end] = [text] + [""] * (end - start - 1)
            else:
                out[start] = f"{text} {out[start]}" if first else f"{out[start]} {text}"
        elif step == "delete" and sure and b - a <= 5 and not (last and starred):
            if (first and read[end:end + 1] == " ") or (last and start and read[start - 1] == " "):
                invented += range(start, end)
    text = _joined(out)
    return Reading(text, _joined(["" if n in invented else c for n, c in enumerate(out)])) if invented else text


def is_odd_amount(read: str) -> bool:
    return bool(_NO_AMOUNT.fullmatch(read))


def _amount(read: str, digits: str, unit: str, chars: list[_Char]) -> str:
    """An amount VietOCR is unsure of, as the second model reads it: VietOCR takes "+9.000" for "49.000", the last "đ"
    for a digit, and an icon in front changes the digits themselves ("39.000đ" -> "30.000", L-304)."""
    if re.search(r"[^\W\d_]", read.rstrip("gdđ₫ ")) or min(c.score for c in chars if c.text.isdigit()) < _SURE_AMOUNT:
        return read
    return digits + ("g" if unit and read.endswith("g") else "đ" if unit else "")


def same_word(img: Any, read: str) -> bool:
    """Both models read the same letters: an icon is read as other letters by each, or as none (L-307)."""
    return [_plain(c) for c in read] == [_plain(c.text) for c in _look(img)]


def read_again(img: Any, read: str, vietnamese: Callable[[Any], str]) -> str:
    """The text of a line first read as ``read``; ``vietnamese`` reads a picture. One Chinese character alone may as
    well be an icon, so that line stays as read (see ``lone_han``)."""
    if _load() is None:
        return read
    chars = _look(img)
    other = "".join(c.text for c in chars)
    if amount := _AMOUNT.fullmatch(other.rstrip("·•.")):  # the "·" before the next fact on the line
        return _amount(read, *amount.groups(), chars)
    han_line = len(chars) >= 3 and all(has_han(c.text) for c in chars)
    if not any(has_han(c.text) for c in chars) or _han_score(chars) < (_SURE_HAN_LINE if han_line else _SURE_HAN):
        return _settle(read, [c for c in chars if not has_han(c.text)])
    if len(chars) < 2:
        return _settle(read, [])
    runs = [list(g) for _, g in groupby(chars, key=lambda c: has_han(c.text))]
    parts = []
    for n, run in enumerate(runs):
        text = "".join(c.text for c in run)
        if not has_han(text) and _LETTER.search(text):
            left = (runs[n - 1][-1].x + run[0].x) / 2 if n else 0.0
            right = (run[-1].x + runs[n + 1][0].x) / 2 if n + 1 < len(runs) else 1.0
            text = vietnamese(img.crop((int(left * img.width), 0, max(int(left * img.width) + 2, int(right * img.width)), img.height)))
        parts.append(text)
    return " ".join(p for p in parts if p)


def lone_han(img: Any) -> str | None:
    """The one Chinese character of a line picture, for a line known to go on from a Chinese one."""
    chars = _look(img)
    return chars[0].text if len(chars) == 1 and _han_score(chars) >= _SURE_HAN else None


def is_han_page(texts: list[str]) -> bool:
    """More Chinese than other text: Chinese is the language of the page, not an addition to its names."""
    letters = "".join(texts)
    han = len(_HAN.findall(letters))
    return han > len(_LETTER.findall(letters)) - han


def latin_only(texts: list[str]) -> list[str]:
    """The lines of one page without the Chinese part of a mixed line, unless two lines would then read the same."""
    bare = [re.sub(r"\s+", " ", _HAN.sub(" ", t)).strip(" -–—·.,。") if has_han(t) and not is_han_only(t) else t
            for t in texts]
    differ = {b for b in bare if len({t for t, o in zip(texts, bare) if o == b}) > 1}
    return [t if b in differ else b for t, b in zip(texts, bare)]
