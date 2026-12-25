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

"""Note box and quantity stepper of an options form, shown on the choice card and filled in (L-185).

Both usually sit at the end of the form. They are found by shape on the screenshot, never by their words:

- stepper: "−  number  +" in one row, the signs at equal distance from the number, both signs read from pixels;
- note box: a wide outlined box whose inside is the page colour and whose only text is a pale, left-aligned hint
  (a disabled button is filled, its text is centred).

A form with several steppers on one screen (one per option) has no single quantity: none is offered.
"""

from __future__ import annotations

import re
from typing import Any

import cv2
import numpy as np

from artemis.agents.flash.list_memory import MOVED
from artemis.agents.flash.svg_choice import _box, _kind, _text, without_overlay
from artemis.clients.screen_client_factory import DeviceOfflineError
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)

NOTE_MAX_CHARS = 200
_UNREAD_VALUE = "chữ chưa đọc được"
QUANTITY_MAX = 99
_MAX_EXTRA_REFUSALS = 2
_MAX_SWIPES_TO_EXTRAS = 12


# --------------------------------------------------------------------------- pixels


def decode_shot(shot: Any) -> np.ndarray | None:
    """BGR image of a screenshot kept as bytes or as a file path."""
    try:
        if isinstance(shot, (bytes, bytearray)):
            return cv2.imdecode(np.frombuffer(bytes(shot), np.uint8), cv2.IMREAD_COLOR)
        return cv2.imread(str(shot), cv2.IMREAD_COLOR) if shot else None
    except cv2.error:
        return None


def _drop_edge_strokes(ink: np.ndarray) -> np.ndarray:
    """Ink without the strokes that touch the crop's edge: the ring of a round button whose detected box is
    larger than the drawn circle (device test qty_note, 18/12: box 96 px, circle 78 px)."""
    n, labels = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    if n <= 1:
        return ink
    edge = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
    return ink & ~np.isin(labels, list(edge)) if edge else ink


def sign_in_box(img: np.ndarray, box: tuple[int, int, int, int]) -> str:
    """'+', '-' or '' for the glyph centred in ``box`` (a round button, or the bare glyph)."""
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    side = max(box[2] - box[0], box[3] - box[1])
    for scale in (0.62, 1.3):  # inside a button; around a bare glyph
        half = side * scale / 2.0
        x1, y1, x2, y2 = (int(round(v)) for v in (cx - half, cy - half, cx + half, cy + half))
        if x1 < 0 or y1 < 0 or y2 > img.shape[0] or x2 > img.shape[1] or x2 - x1 < 12:
            continue
        crop = img[y1:y2, x1:x2].astype(np.int16)
        ink = _drop_edge_strokes(np.abs(crop - np.median(crop.reshape(-1, 3), axis=0)).sum(axis=2) > 90)
        ys, xs = np.nonzero(ink)
        if len(xs) < 12:
            continue
        gx1, gx2, gy1, gy2 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        w, h = gx2 - gx1, gy2 - gy1
        n = y2 - y1
        if abs((gx1 + gx2) / 2 - n / 2) > 0.15 * n or abs((gy1 + gy2) / 2 - n / 2) > 0.15 * n or w > 0.97 * n:
            continue
        glyph = ink[gy1:gy2, gx1:gx2]
        if w >= 3 * h and glyph.mean() > 0.75:
            return "-"
        if 0.8 <= w / h <= 1.25:
            row, col = glyph[h // 2, :].mean(), glyph[:, w // 2].mean()
            q = max(1, int(round(0.28 * min(w, h))))
            corners = (glyph[:q, :q], glyph[:q, -q:], glyph[-q:, :q], glyph[-q:, -q:])
            if row > 0.9 and col > 0.9 and max(c.mean() for c in corners) < 0.15:
                return "+"
    return ""


def _read_number(img: np.ndarray, el: dict[str, Any], box: tuple[int, int, int, int]) -> int | None:
    """The stepper's number: the element's own text, else the box read again by OCR (a lone digit is often
    missed by the line detector and named as an icon)."""
    text = _text(el)
    if not re.fullmatch(r"\d{1,2}", text):
        try:
            from artemis.utils import viet_ocr
            from artemis.utils.local_ocr import local_ocr_settings

            ok, png = cv2.imencode(".png", img)
            pad = max(6, (box[3] - box[1]) // 2)
            wide = (box[0] - pad, box[1], box[2] + pad, box[3])
            lines = viet_ocr.read_lines(png.tobytes(), [wide], local_ocr_settings()) if ok else None
            text = (lines or [""])[0].strip()
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.debug(f"Stepper number not read: {exc}")
            return None
    return int(text) if re.fullmatch(r"\d{1,2}", text) else None


# --------------------------------------------------------------------------- detection


def find_stepper(elements: Any, img: np.ndarray | None) -> dict[str, Any] | None:
    """``{"minus", "plus", "value", "box"}`` of the only stepper on the screen, else ``None``."""
    if img is None:
        return None
    width = img.shape[1]
    small = []
    for e in without_overlay(elements):
        b = _box(e)
        if b and max(b[2] - b[0], b[3] - b[1]) <= 0.14 * width and _kind(e) not in ("radio", "checkbox", "switch"):
            small.append((e, b))
    found = []
    for minus, mb in small:
        for plus, pb in small:
            gap = pb[0] - mb[2]
            mh, ph = max(mb[2] - mb[0], mb[3] - mb[1]), max(pb[2] - pb[0], pb[3] - pb[1])
            if not 0.03 * width <= gap <= 0.6 * width or max(mh, ph) > 1.6 * min(mh, ph):
                continue
            mid_y, mid_x = (mb[1] + mb[3]) / 2, (mb[0] + mb[2] + pb[0] + pb[2]) / 4
            if abs((pb[1] + pb[3]) / 2 - mid_y) > 0.25 * max(mh, ph):
                continue
            between = [
                (e, b) for e, b in small
                if b[0] >= mb[2] and b[2] <= pb[0] and abs((b[1] + b[3]) / 2 - mid_y) <= 0.4 * max(mh, ph)
            ]
            if len(between) != 1 or abs((between[0][1][0] + between[0][1][2]) / 2 - mid_x) > 0.15 * gap + 4:
                continue
            if sign_in_box(img, mb) == "-" and sign_in_box(img, pb) == "+":
                found.append((minus, plus, between[0], (mb[0], min(mb[1], pb[1]), pb[2], max(mb[3], pb[3]))))
    if len(found) != 1:
        return None
    minus, plus, (num, nb), box = found[0]
    value = _read_number(img, num, nb)
    if value is None or not 1 <= value <= QUANTITY_MAX:
        return None
    return {"minus": minus, "plus": plus, "value": value, "box": box}


def _holds_picture(b: tuple[int, int, int, int], els: list[tuple]) -> bool:
    """An icon / image inside the box at least a third of its height: a card's picture, not a field's glyph."""
    bh = b[3] - b[1]
    return any(
        _kind(o) in ("icon", "image") and b[0] <= (ob[0] + ob[2]) / 2 <= b[2] and b[1] <= (ob[1] + ob[3]) / 2 <= b[3]
        and ob[3] - ob[1] >= 0.33 * bh
        for o, ob in els
    )


def find_note_box(elements: Any, img: np.ndarray | None) -> dict[str, Any] | None:
    """``{"el", "title", "hint", "value", "box"}`` of the lowest text box on the screen, else ``None``; ``value`` is the
    text it holds already."""
    if img is None:
        return None
    h, w = img.shape[:2]
    els = [(e, b) for e in without_overlay(elements) if (b := _box(e))]
    best = None
    for e, b in els:
        hint = _text(e) or (_UNREAD_VALUE if e.get("text") == "(unread text)" else "")
        if _kind(e) not in ("block", "outline", "input") or not hint:
            continue
        if _holds_picture(b, els):
            continue  # a dimmed card ("Giao gián tiếp" + its picture, run 4a244be7) looks empty too (L-220)
        bw, bh = b[2] - b[0], b[3] - b[1]
        if bw < 0.6 * w or not 0.035 * h <= bh <= 0.3 * h or b[1] < 0.1 * h:
            continue
        if b[0] < 4 or b[1] < 12 or b[2] > w - 4 or b[3] > h - 12:
            continue
        inner = img[b[1] + bh // 8:b[3] - bh // 8, b[0] + bw // 20:b[2] - bw // 20].astype(np.int16)
        fill = np.median(inner.reshape(-1, 3), axis=0)
        outside = np.median(img[b[1] - 12:b[1] - 5, b[0] + bw // 4:b[2] - bw // 4].reshape(-1, 3), axis=0)
        if np.abs(fill - outside).max() > 10:
            continue  # filled: a button or a card
        diff = np.abs(inner - fill).sum(axis=2)
        ys, xs = np.nonzero(diff > 60)
        if len(xs) < 30:
            continue  # no text
        filled = diff.max() > 520
        if filled and (bh < 0.08 * h or np.nonzero(diff > 520)[0].max() > 0.5 * inner.shape[0]):
            continue  # dark text in the middle of its height: a card or a button; a tall text box starts at its top
        left, right = xs.min(), inner.shape[1] - xs.max()
        if left > 0.12 * inner.shape[1] or right < left:
            continue  # centred text: a button
        titles = [
            (tb, _text(t), bool(t.get("bold"))) for t, tb in els
            if _kind(t) == "text" and _text(t) and tb[3] <= b[1] + 4 and b[1] - tb[3] <= 0.08 * h
            and tb[0] < (b[0] + b[2]) / 2
        ]
        # the bold heading over the box wins over a grey rule line under it ("Lưu ý cho quán" / "Không bắt buộc")
        title = max(titles, key=lambda t: (t[2], t[0][3], -t[0][0]))[1] if titles else ""
        # the pale line inside the box is its hint; the box's own name may be its label above (L-220)
        inner_hint = " ".join(
            _text(t) for t, tb in sorted(els, key=lambda x: x[1][1])
            if _kind(t) == "text" and _text(t) and b[0] <= (tb[0] + tb[2]) / 2 <= b[2]
            and b[1] <= (tb[1] + tb[3]) / 2 <= b[3] and "low-contrast" in str(t.get("data_state") or "").split()
        )
        if best is None or b[1] > best["box"][1]:
            value = re.sub(r"\s*\d+\s?/\s?\d+$", "", hint) if filled else ""  # "3/255": how much may be typed
            best = {"el": e, "title": title, "hint": "" if filled else inner_hint or hint, "value": value, "box": b}
    return best


def find_text_boxes(elements: Any, height: int) -> list[dict[str, Any]]:
    """Empty text boxes of the form on one screen (L-220): ``data_kind='input'`` with no text of its own inside
    (or a hint only), below the header band. ``{"label", "required", "box"}``; the label is the box's name (its
    label above or its hint), ``required`` when that name or the line above ends with '*'."""
    from artemis.agents.flash.form_errors import _empty_box, _required_label

    els = [(e, b) for e in without_overlay(elements) if (b := _box(e))]
    plain = [e for e, _ in els]
    width = max((b[2] for _, b in els), default=1080) or 1080
    unit = max(1.0, width / 360.0)
    out = []
    for e, b in els:
        if not is_text_box(e) or b[1] < 0.15 * height or not _empty_box(e, plain):
            continue
        label = _text(e).rstrip(" *").strip()
        if label:
            out.append({"label": label, "required": _required_label(e, plain, unit), "box": b})
    return out


def merge_text_fields(found: list[dict[str, Any]], given: list[dict[str, Any]] | None,
                      note: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The model's ``text_fields`` plus the boxes found on the page, once each, without the note box."""
    out = [dict(f) for f in given or []]
    taken = [_fold_text(f.get("label") or "") for f in out]
    note_names = [_fold_text(str((note or {}).get(k) or "")) for k in ("title", "hint")]
    for f in found:
        key = _fold_text(f["label"])
        known = next((n for n, t in enumerate(taken) if t and key and (key in t or t in key)), None)
        if known is not None:
            out[known]["required"] = bool(out[known].get("required") or f.get("required"))
        if not key or known is not None:
            continue
        if any(n and (key == n or key in n or n in key) for n in note_names):
            continue
        taken.append(key)
        out.append({"label": f["label"][:80], "required": bool(f.get("required"))})
    for i, f in enumerate(out[:8], start=1):
        f["id"] = f"f{i}"
    return out[:8]


def detect_form_extras(screens: list[tuple[Any, Any]]) -> dict[str, Any]:
    """Card extras from the probed screens ``(elements, screenshot)`` in page order, searched from the end."""
    out: dict[str, Any] = {}
    for els, shot in reversed(screens[-4:]):
        if "note" in out and "quantity" in out:
            break
        img = decode_shot(shot)
        if img is None:
            continue
        if "quantity" not in out and (st := find_stepper(els, img)):
            out["quantity"] = {"value": st["value"]}
        if "note" not in out and (nb := find_note_box(els, img)):
            out["note"] = {"title": nb["title"], "hint": nb["hint"], **({"value": nb["value"]} if nb["value"] else {})}
    found: list[dict[str, Any]] = []
    for els, shot in screens:
        img = decode_shot(shot)
        if img is not None:
            found.extend(find_text_boxes(els, img.shape[0]))
    fields = merge_text_fields(found, [], out.get("note"))
    if fields:
        out["fields"] = fields
    return out


def _matches(label: str, text: str) -> bool:
    a, b = _fold_text(label), _fold_text(text)
    return bool(a and b) and (a == b or (len(b) >= 4 and b in a) or (len(a) >= 4 and a in b))


def _fold_text(text: str) -> str:
    from artemis.mcp.action_executor import _fold

    return " ".join(re.sub(r"[^\w]+", " ", _fold(str(text or ""))).split())


def is_text_box(el: dict) -> bool:
    """A text box in the element list: ``data_kind='input'`` in the SVG, ``editable`` in the indexed list."""
    return (
        _kind(el) == "input"
        or bool(el.get("editable"))
        or "edittext" in str(el.get("class") or "").lower()
    )


def box_label_spots(label: str, els: list[tuple]) -> list[tuple]:
    """Where ``label`` names a real text box: the box's own hint, or a heading just above the box. A heading of
    an option group with no box under it is not a text box (device run 7f6fc0f6: 'Mức đá (ví dụ: ít đá)')."""
    boxes = [b for e, b in els if is_text_box(e)]
    spots = []
    for e, b in els:
        if not _matches(label, _text(e)):
            continue
        if is_text_box(e) or any(
            -4 <= bx[1] - b[3] <= 2.5 * (bx[3] - bx[1]) + 40 and b[0] < bx[2] and bx[0] < b[2] for bx in boxes
        ):
            spots.append(b)
    return spots


def verify_text_fields(
    fields: list[dict[str, Any]], screens_els: list[Any], extras: dict[str, Any]
) -> list[dict[str, Any]]:
    """The model's ``text_fields`` that exist on the probed screens (L-186): a box named from the goal's wording
    but not on the page ("Số lượng" for a "− 1 +" stepper) is dropped, so is the box the system already offers as
    the note. A switch next to a box ("not applicable", "save this address") stays an ordinary option of the card:
    the system does not guess what it means (L-189)."""
    els = [(e, b) for page in screens_els for e in page or [] if isinstance(e, dict) and (b := _box(e))]
    note = extras.get("note") or {}
    kept = []
    for f in fields:
        label = str(f.get("label") or "")
        if note and any(_matches(label, str(note.get(k) or "")) for k in ("title", "hint")):
            continue
        if box_label_spots(label, els):
            kept.append(dict(f))
    return kept


def clean_extras_answer(answer: dict[str, Any], pending: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """The validated ``note`` / ``quantity`` of an answer, only for what the card offered."""
    offered = pending.get("extras") or {}
    out: dict[str, Any] = {}
    note = " ".join(str(answer.get("note") or "").split())
    if note and "note" in offered:
        if len(note) > NOTE_MAX_CHARS:
            return {}, f"Ghi chú dài quá {NOTE_MAX_CHARS} ký tự."
        out["note"] = note
    fields = offered.get("fields") or []
    if fields:
        from artemis.agents.flash.form_either_or import both_given

        chosen = {str(i) for i in answer.get("option_ids") or [answer.get("option_id")]}
        given = {str(v.get("id")): v for v in answer.get("field_values") or [] if isinstance(v, dict)}
        filled = []
        for f in fields:
            v = given.get(f["id"], {})
            text = " ".join(str(v.get("text") or "").split())
            if len(text) > NOTE_MAX_CHARS:
                return {}, f"'{f['label']}' dài quá {NOTE_MAX_CHARS} ký tự."
            clash = both_given(f, text, chosen, pending.get("options") or [])
            if clash:
                return {}, clash
            # a box may stay empty, even a required one: the form may offer a switch to leave it out (an
            # option of the card), and if not, the app marks it on submit and the user is asked again (L-189)
            if text:
                filled.append({"id": f["id"], "label": f["label"], "text": text})
        if filled:
            out["fields"] = filled
    qty = answer.get("quantity")
    if qty is not None and "quantity" in offered:
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= QUANTITY_MAX:
            return {}, f"Số lượng phải từ 1 đến {QUANTITY_MAX}."
        if qty != offered["quantity"].get("value"):
            out["quantity"] = qty
    return out, None


def extras_summary(answer: dict[str, Any]) -> str:
    """The extras in plain words for the history; empty when there are none."""
    parts = []
    if answer.get("quantity"):
        parts.append(f"Số lượng -> {answer['quantity']}")
    if answer.get("note"):
        parts.append(f"Ghi chú -> \"{answer['note']}\"")
    for f in answer.get("fields") or []:
        parts.append(f"{f['label']} -> \"{f['text']}\"")
    return "; ".join(parts)


def fields_instruction(fields: list[dict[str, Any]], offered: list[dict[str, Any]], typed: Any = ()) -> str:
    """What the model must do with the text boxes the user answered on the card."""
    done = {f["id"] for f in fields}
    parts = [
        f"'{f['label']}' -> the system already typed '{f['text']}', do not type it again" if f["id"] in typed
        else f"'{f['label']}' -> type exactly '{f['text']}'" for f in fields
    ] + [
        f"'{f['label']}' -> leave it empty" for f in offered if f["id"] not in done
    ]
    return " Text boxes the user answered: " + "; ".join(parts) + ". Type nothing else into this form." if parts else ""



def note_seen(note: str, texts: Any) -> bool:
    """The typed note is on screen, allowing what reading a text box from a picture loses: the caret drawn right
    after the last letter (run 37370bba read "Dừng lại đi hết hàng r|" as "... hết hàng"), a line wrap, a cut
    end. Compared without accents, spaces or punctuation; only the last one or two letters may be missing."""
    import unicodedata

    def flat(t: str) -> str:
        t = unicodedata.normalize("NFKD", str(t or "").replace("đ", "d").replace("Đ", "d").casefold())
        return re.sub(r"\W+", "", "".join(c for c in t if not unicodedata.combining(c)))

    want = flat(note)
    if not want:
        return False
    parts = [flat(t) for t in texts or ()]
    # A digit may be a separate OCR fragment. Compare it even when a shorter fragment matches.
    if re.findall(r"\d", "".join(parts)) != re.findall(r"\d", want):
        return False
    for seen in [*parts, "".join(parts)]:
        if seen == want:
            return True
        if len(seen) >= 5 and want.startswith(seen):
            missing = want[len(seen):]
            if len(missing) <= 2 and missing.isalpha():
                return True
    return False


def reads_note(box: Any) -> str:
    """For the model: the text is in, but a digit of it looks different on the screen."""
    reads = getattr(box, "reads", "")
    return f" (the screen reads '{reads}': compare the digits; type again only if they are wrong there)" if reads else ""


def note_in_box(note: str, elements: Any, box: tuple[int, int, int, int] | None) -> bool:
    """Read the saved note rectangle after dismissing the keyboard."""
    if not box:
        return False
    from artemis.agents.flash.form_box_text import _COUNTER, written

    texts = []
    for el in without_overlay(elements):
        bounds = _box(el)
        words = written(el) if _kind(el) == "icon" else _text(el)
        if not bounds or not words or _COUNTER.fullmatch(words.strip()) or "empty" in str(el.get("data_state") or "").split():
            continue
        x, y = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
        if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            texts.append(words)
    return note_seen(note, texts)


# --------------------------------------------------------------------------- mixin


class FormExtrasMixin:
    """Fills the note and the quantity the user gave on the card; what is left goes to the model."""

    async def _apply_form_extras(self, answer: dict[str, Any], state: Any, tc_id: str) -> str:
        """Apply ``note`` / ``quantity`` on the current screen (the probe leaves it at the end of the form) and
        return the text for the model. What could not be confirmed stays in ``_pending_form_extras``."""
        todo = {k: answer[k] for k in ("quantity", "note") if answer.get(k)}
        self._note_box_bounds = self._note_box = None
        self._pending_form_extras = dict(todo)
        self._form_extras_refusals = 0
        if not todo:
            return ""
        done: list[str] = []
        for key, step in (("quantity", self._set_quantity), ("note", self._type_note)):
            if key not in todo:
                continue
            try:
                ok = await step(todo[key], state, tc_id)
            except DeviceOfflineError:
                raise
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.warning(f"Form {key} not applied by the system: {exc}")
                ok = False
            if ok:
                self._pending_form_extras.pop(key, None)
                done.append(f"quantity {todo[key]}" if key == "quantity" else
                            f"note '{todo[key]}'" + reads_note(self._note_box))
        text = f" System also set: {', '.join(done)}." if done else ""
        left = self._extras_left_text()
        return text + (f" Still to do before the form's main button: {left}" if left else "")

    async def _scroll_to_extra(self, find: Any, state: Any, tc_id: str) -> dict[str, Any] | None:
        """Down to the end of the form, where these are: the user may have scrolled while the card was open (run
        8e3f3281: the note was given up and the model was sent looking for it, L-270)."""
        for n in range(_MAX_SWIPES_TO_EXTRAS):
            if not getattr(state, "indexed_elements", None):
                return None  # the screen could not be read, or is no longer the form
            moved = await self._plain_swipe("down", state, f"{tc_id}_way_{n}", why="find_box") == MOVED
            found = find(getattr(state, "indexed_elements", None), decode_shot(getattr(state, "latest_screenshot", None)))
            if found is not None or not moved:
                return found
        return None

    def _extras_left_text(self) -> str:
        left = getattr(self, "_pending_form_extras", None) or {}
        parts = []
        if "quantity" in left:
            parts.append(
                f"set the quantity to {left['quantity']} with the − / + buttons beside the number (usually at the "
                "end of the form) and read the number again."
            )
        if "note" in left:
            parts.append(f"type the user's note '{left['note']}' into the form's note box (usually at its end).")
        return " ".join(parts)

    async def _system_click(self, idx: int, what: str, frame: Any, tc_id: str, state: Any,
                            trusted: bool = True) -> bool:
        """One tap the user chose on the card: the pixel check runs, the safety judge is not asked again.
        ``trusted=False``: every check of a tap of the model runs."""
        executor = self.executor
        data = await self._frame_bytes(frame, state)
        if data and hasattr(executor, "pre_screenshot_bytes"):
            executor.pre_screenshot_bytes = data
        self.ctx._form_applier_trusted_tap = trusted
        executor.applier_tap = trusted
        try:
            res = await executor.execute(
                "click", {"target": idx, "target_description": what}, tc_id, state, skip_observe=True
            )
        finally:
            executor.applier_tap = False
            self.ctx._form_applier_trusted_tap = False
        self._raise_if_device_offline(exec_result=res)
        return getattr(res, "status", "") == "success"

    async def _set_quantity(self, want: int, state: Any, tc_id: str) -> bool:
        shot: Any = getattr(state, "latest_screenshot", None)
        st = find_stepper(getattr(state, "indexed_elements", None) or [], decode_shot(shot))
        if st is None:
            st = await self._scroll_to_extra(find_stepper, state, f"{tc_id}_qty")
            shot = getattr(state, "latest_screenshot", None)
        if st is None:
            return False
        els = getattr(state, "indexed_elements", None) or []
        have, step = st["value"], 1 if want > st["value"] else -1
        button = st["plus"] if step > 0 else st["minus"]
        num_box = next(
            b for e in els if (b := _box(e)) and e is not st["plus"] and e is not st["minus"]
            and b[0] >= _box(st["minus"])[2] and b[2] <= _box(st["plus"])[0] and _same_mid(b, st["box"])
        )
        for k in range(abs(want - have)):
            if not await self._system_click(
                button["index"], f"quantity {'+' if step > 0 else '-'}1", shot, f"{tc_id}_qty_{k + 1}", state
            ):
                break
            for _ in range(3):  # the number may follow the tap with an animation
                shot = await self._capture_live_shot_bytes(state)
                img = decode_shot(shot)
                now = None if img is None else _read_number(img, {}, num_box)
                if now == have + step:
                    break
            if now != have + step:
                break
            have = now
        await self._refresh_live_state(state)
        return have == want

    async def _type_note(self, note: str, state: Any, tc_id: str, target: dict[str, Any] | None = None) -> bool:
        """``target``: a box the caller already matched on the live screen; typed into as is, not searched for."""
        from artemis.mcp.actuators.adb import _keyboard_shown

        shot = getattr(state, "latest_screenshot", None)
        if target is not None:
            bounds = target.get("bounds")
            if not isinstance(target.get("index"), int) or not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
                return False
            box = {"el": target, "box": tuple(int(v) for v in bounds), "title": str(target.get("text") or ""),
                   "hint": ""}
        else:
            box = find_note_box(getattr(state, "indexed_elements", None), decode_shot(shot))
            if box is None:
                box = await self._scroll_to_extra(find_note_box, state, f"{tc_id}_note")
                shot = getattr(state, "latest_screenshot", None)
        if box is None:
            return False
        from artemis.agents.flash.form_box_text import TypedBox, box_holding, boxes_holding

        self._note_box_bounds = box["box"]
        self._note_box = TypedBox(box["el"], getattr(state, "indexed_elements", None), box["title"], box["hint"])
        self._note_text_elsewhere = bool(boxes_holding(note, getattr(state, "indexed_elements", None)))
        data = await self._frame_bytes(shot, state)
        if data and hasattr(self.executor, "pre_screenshot_bytes"):
            self.executor.pre_screenshot_bytes = data
        res = await self.executor.execute(
            "input_text",
            {"target": box["el"]["index"], "text": note, "target_description": box["title"] or box["hint"]},
            f"{tc_id}_note",
            state,
        )
        self._raise_if_device_offline(exec_result=res)
        if getattr(res, "status", "") == "success":
            self._box_text_sent = True
        else:
            logger.warning(f"Form note typing failed: {getattr(res, 'text_summary', '')}")
        # after a failure too: the field may have the focus and the page may have jumped, and the ticks that follow
        # aim at the rows of ``state`` (L-266)
        if await _keyboard_shown(self.controller) is True:  # Back closes only the keyboard while it is shown
            await self.executor.execute("press_key", {"key": "back"}, f"{tc_id}_note_kb", state)
        if not await self._refresh_live_state(state):
            state.indexed_elements = []  # the page may have jumped: nothing may aim at the old rows (L-268)
            return False
        els = getattr(state, "indexed_elements", None)
        if note_in_box(note, els, box["box"]) or self._note_box.holds(note, els):
            return True
        moved = None if self._note_text_elsewhere else box_holding(note, els)
        if moved is None:
            return False
        self._note_box_bounds = tuple(int(v) for v in moved["bounds"])
        return True

    def _pending_extras_tap(self, name: str, args: dict, listed: Any) -> str | None:
        """Refuse the form's main button (wide, at the bottom) while the note / quantity is not done; at most
        ``_MAX_EXTRA_REFUSALS`` times, so a form that cannot show the result does not trap the run."""
        left = getattr(self, "_pending_form_extras", None)
        if not left or name != "click":
            return None
        els = listed if isinstance(listed, list) else []
        if self._screen_shows_form(els) is False and not getattr(self, "_form_extras_refusals", 0):
            self._pending_form_extras = {}
            return None
        boxes = [b for e in els if isinstance(e, dict) and (b := _box(e))]
        target = args.get("target")
        box = next((_box(e) for e in els if isinstance(e, dict) and e.get("index") == target), None)
        dev = getattr(getattr(self, "ctx", None), "device", None)
        w = int(getattr(dev, "device_width", 0) or 0) or max((b[2] for b in boxes), default=0)
        h = int(getattr(dev, "device_height", 0) or 0) or max((b[3] for b in boxes), default=0)
        if not box or box[1] < 0.85 * h or box[2] - box[0] < 0.25 * w:
            return None
        if "note" in left:
            from artemis.agents.flash.form_box_text import box_holding

            typed = getattr(self, "_note_box", None)
            if note_in_box(str(left["note"]), els, getattr(self, "_note_box_bounds", None)) or (
                    typed is not None and typed.holds(str(left["note"]), els)) or (
                    not getattr(self, "_note_text_elsewhere", False) and box_holding(str(left["note"]), els)):
                left.pop("note")
        self._form_extras_refusals = int(getattr(self, "_form_extras_refusals", 0) or 0) + 1
        if not left or self._form_extras_refusals > _MAX_EXTRA_REFUSALS:
            self._pending_form_extras = {}
            return None
        self._last_guard_event = {"guard": "pending_form_extras", "left": dict(left)}
        return (
            "Tap not sent: the user also asked for this on the form: " + self._extras_left_text()
            + " If it is already done, send the same tap again."
        )


def _same_mid(b: tuple[int, int, int, int], row: tuple[int, int, int, int]) -> bool:
    return abs((b[1] + b[3]) / 2 - (row[1] + row[3]) / 2) <= 0.4 * (row[3] - row[1])


def left_empty_labels(offered_fields: list[dict[str, Any]], answer: dict[str, Any],
                      note_offer: dict[str, Any] | None) -> list[str]:
    """The boxes a form card's answer left empty: its text fields with no text, and its note box when the answer
    has no note (L-237). Only an answer that picked on the card says so: custom, manual or auto say nothing."""
    if answer.get("type") not in ("option", "options"):
        return []
    given = {f.get("id") for f in answer.get("fields") or [] if isinstance(f, dict)}
    out = [str(f["label"]) for f in offered_fields or [] if f.get("label") and f.get("id") not in given]
    if isinstance(note_offer, dict) and not note_offer.get("given"):
        name = note_offer.get("title") or note_offer.get("hint")
        if name:
            out.append(str(name))
    return out


def left_empty_note(labels: list[str]) -> str:
    """The user instruction pinned to every turn once the card left text boxes empty: it outranks a MUST DO such as
    "fill the empty boxes", which kept the model typing the box's example text (device run b793b108, L-198)."""
    names = ", ".join(f"'{n}'" for n in labels[:4])
    return (f"Leave {names} empty (answered on the card): type nothing there; any MUST DO about filling boxes is "
            "done for it.")
