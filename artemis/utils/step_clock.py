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

"""Where the time between two recorded steps went, for the timing table of the interface (L-274).

The parts of a step run in several tasks and threads and overlap (a wait for a still screen takes screenshots), so
intervals are kept and each moment is given to one phase only; what no phase covers is ``other``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import functools
import inspect
import threading
import time
from typing import Any

#: The first phase of this order that is open owns the moment: the inner work comes before what waits for it.
PHASES = ("user", "capture", "read", "action", "wait", "ai")

_CURRENT: ContextVar[StepClock | None] = ContextVar("artemis_step_clock", default=None)


class StepClock:
    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._since = now()
        self._open: dict[object, tuple[str, float]] = {}
        self._done: list[tuple[str, float, float]] = []
        self._counts: dict[str, int] = {}

    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        key = object()
        with self._lock:
            self._open[key] = (name, self._now())
        try:
            yield
        finally:
            with self._lock:
                _, start = self._open.pop(key)
                self._done.append((name, start, self._now()))
                self._counts[name] = self._counts.get(name, 0) + 1

    def take(self) -> dict[str, Any]:
        """Seconds per phase since the last call, and how often each ran. A phase still open is split here."""
        with self._lock:
            since, now = self._since, self._now()
            spans = self._done + [(name, start, now) for name, start in self._open.values()]
            counts, self._counts, self._done, self._since = self._counts, {}, [], now
        spans = [(name, max(start, since), end) for name, start, end in spans if end > since]
        cuts = sorted({since, now, *(t for _, start, end in spans for t in (start, end))})
        seconds = dict.fromkeys((*PHASES, "other"), 0.0)
        for a, b in zip(cuts, cuts[1:], strict=False):
            running = {name for name, start, end in spans if start <= a and end >= b}
            seconds[next((p for p in PHASES if p in running), "other")] += b - a
        return {
            "total_s": round(now - since, 3),
            "seconds": {name: round(s, 3) for name, s in seconds.items() if s >= 0.001},
            "counts": counts,
        }


def start_clock() -> StepClock:
    """A new clock for this run; the tasks and threads started from here on report to it."""
    clock = StepClock()
    _CURRENT.set(clock)
    return clock


@contextmanager
def timed_phase(name: str) -> Iterator[None]:
    clock = _CURRENT.get()
    if clock is None:
        yield
        return
    with clock.phase(name):
        yield


def timed(name: str) -> Callable:
    """Decorator form of :func:`timed_phase`, for plain and async functions."""

    def wrap(fn: Callable) -> Callable:
        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def run_async(*args: Any, **kwargs: Any) -> Any:
                with timed_phase(name):
                    return await fn(*args, **kwargs)

            return run_async

        @functools.wraps(fn)
        def run(*args: Any, **kwargs: Any) -> Any:
            with timed_phase(name):
                return fn(*args, **kwargs)

        return run

    return wrap
