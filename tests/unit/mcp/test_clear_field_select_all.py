"""Clearing a field before typing must not select the whole page when no text field holds focus (run d2075d46:
the tap hit a form label, Ctrl+A highlighted the Chrome page)."""

import asyncio

from artemis.drivers.android.adb_driver import AndroidAdbDriver


class _Dev:
    def __init__(self):
        self.cmds = []

    def shell(self, cmd):
        self.cmds.append(cmd)
        return ""


def _driver(ime_out):
    d = object.__new__(AndroidAdbDriver)
    d._device = _Dev()

    async def execute_shell(cmd, timeout_seconds=3.0):
        if isinstance(ime_out, Exception):
            raise ime_out
        return ime_out

    d.execute_shell = execute_shell
    return d


def _clear(d):
    asyncio.run(d._clear_focused_field(None))
    return " ".join(d._device.cmds)


def test_no_select_all_when_no_text_field_has_the_keyboard():
    cmd = _clear(_driver("  mInputShown=false"))
    assert "keycombination 113 29" not in cmd
    assert "input keyevent 67 67" in cmd  # backspaces still clear a focused field without a soft keyboard


def test_select_all_while_the_keyboard_is_up():
    assert "keycombination 113 29" in _clear(_driver("  mInputShown=true"))


def test_unreadable_keyboard_state_keeps_the_full_clear():
    assert "keycombination 113 29" in _clear(_driver(RuntimeError("adb")))
