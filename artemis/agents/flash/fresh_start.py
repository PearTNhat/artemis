"""Fresh start of the app at the beginning of a run (L-222).

``manage_app(launch)`` only brings the app to the front: a new request then starts on whatever page an earlier
run left open (run 22d349df opened on a shop page and wandered from there). The first launch of a run is turned
into ``restart`` (force-stop, then launch), so every request starts from the app's home screen. Later launches in
the same run (back to the app after a detour) are left as they are. Off with ``flash.fresh_start_app = false``.
"""

from __future__ import annotations

from typing import Any


def fresh_start_args(name: str, args: Any, already_started: bool) -> Any:
    """``args`` with ``action='restart'`` when this is the run's first ``manage_app(launch)``."""
    if already_started or name != "manage_app" or not isinstance(args, dict):
        return args
    if str(args.get("action") or "launch").strip().lower() != "launch":
        return args
    return {**args, "action": "restart"}


class FreshStartMixin:
    """Turns the first app launch of a run into a restart."""

    def _fresh_start_args(self, name: str, args: Any) -> Any:
        if name != "manage_app":
            return args
        if not getattr(self, "fresh_start_app", False):
            return args
        done = bool(getattr(self, "_fresh_start_done", False))
        self._fresh_start_done = True  # any app action of the model ends the window: the run has started
        return fresh_start_args(name, args, done)
