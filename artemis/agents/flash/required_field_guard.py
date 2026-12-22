"""Guard: the primary bottom button of a form, tapped while the form on the screen still lacks something (L-220).

Run 4a244be7 (Grab address form): the model tapped "Xác nhận địa chỉ" with a required option group untouched,
then again with the error line "Vui lòng cho tài xế biết …" under an empty required box, three times. A tap on
the sticky bottom action bar is refused once per state of the form while ``form_errors.open_required_items``
finds an error-marked field / group or a radio group with nothing chosen. The required mark '*' is not used:
OCR often drops it (run 4a244be7), and an empty box the app needs is marked by the app itself on submit. Sent again, the tap goes through (the model may know the form is complete).

A box the user chose to leave empty on a card is not held against the tap (L-198): the app may accept it; if it
does not, its error line comes back as an error item, and that one does count.
"""

from __future__ import annotations

from typing import Any

from artemis.agents.flash.form_errors import open_required_items


def is_bottom_cta(el: dict | None, width: int, height: int) -> bool:
    """A wide block in the bottom band of the screen: the sticky primary action bar."""
    if not isinstance(el, dict):
        return False
    b = el.get("bounds")
    kind = str(el.get("data_kind") or el.get("kind") or "").lower()
    if kind not in ("block", "outline") or not isinstance(b, (list, tuple)) or len(b) != 4:
        return False
    return b[1] >= 0.80 * height and (b[2] - b[0]) >= 0.45 * width


def required_field_note(
    name: str,
    target: Any,
    target_el: dict | None,
    elements: list[dict] | None,
    width: int,
    height: int,
    left_empty: list[str] | None,
    refused: set,
    options_left: set[str] | None = None,
) -> str | None:
    """The refusal text, or ``None``. ``refused`` remembers the (target, open items) already refused once.
    ``options_left``: options the user saw on a card and chose none of; their group is answered, not open (L-253)."""
    if name not in ("click", "long_press") or not is_bottom_cta(target_el, width, height):
        return None
    skip = {" ".join(str(x).split()).lower() for x in left_empty or [] if str(x).strip()}
    items = [
        it for it in open_required_items(elements, height)
        if "marked as an error" in it or not any(s and s in it.lower() for s in skip)
        and not (it.startswith("options ") and any(f"'{o}'" in it for o in options_left or ()))
    ]
    if not items:
        return None
    key = (target, tuple(items))
    if key in refused:
        return None
    refused.add(key)
    label = " ".join(str(target_el.get("text") or "").split())
    return (
        f"Tap not sent: [{target}] '{label}' submits this form, and the form still lacks: {'; '.join(items)}. "
        "Fill these first. A value the user has not given you (a choice, the text of a box) is theirs to give: ask "
        "them with ask_user_choice (kind='form_options', the choices as options, the boxes in text_fields), apply "
        f"the answers, then tap [{target}]. If the form really is complete, send the same tap again."
    )


class RequiredFieldGuardMixin:
    """Refuses once a tap on the bottom action bar while the form still lacks a required answer."""

    def _note_options_left(self, norm_args: dict, answer: dict) -> None:
        """Remembers the options of every group the user's answer left empty."""
        if answer.get("type") not in ("option", "options"):
            return
        chosen = {str(i) for i in answer.get("option_ids") or [answer.get("option_id")]}
        options = [o for o in norm_args.get("options") or [] if isinstance(o, dict)]
        groups = [{str(i) for i in g.get("option_ids") or []} for g in norm_args.get("groups") or []
                  if isinstance(g, dict)] or [{str(o.get("id")) for o in options}]
        left = {i for ids in groups if not ids & chosen for i in ids}
        self._form_options_left = {
            " ".join(str(o.get("label") or "").split()) for o in options if str(o.get("id")) in left}

    def _required_field_tap(self, name: str, args: dict, index_elements: Any, state: Any) -> str | None:
        target = args.get("target") if isinstance(args, dict) else None
        if isinstance(target, list) and len(target) == 1:
            target = target[0]
        if not isinstance(target, int) or isinstance(target, bool):
            return None
        listed = index_elements if isinstance(index_elements, list) else getattr(state, "indexed_elements", None)
        target_el = next((e for e in listed or [] if isinstance(e, dict) and e.get("index") == target), None)
        if target_el is None:
            return None
        dev = getattr(getattr(self, "ctx", None), "device", None)
        sw = int(getattr(dev, "device_width", 0) or 0)
        sh = int(getattr(dev, "device_height", 0) or 0)
        boxes = [e["bounds"] for e in listed or [] if isinstance(e, dict)
                 and isinstance(e.get("bounds"), (list, tuple)) and len(e["bounds"]) == 4]
        sw = sw or max((int(b[2]) for b in boxes), default=1080)
        sh = sh or max((int(b[3]) for b in boxes), default=1920)
        refused = getattr(self, "_required_field_refused", None)
        if not isinstance(refused, set):
            refused = self._required_field_refused = set()
        return required_field_note(
            name, target, target_el, listed, sw, sh, getattr(self, "_fields_left_empty", None), refused,
            getattr(self, "_form_options_left", None),
        )
