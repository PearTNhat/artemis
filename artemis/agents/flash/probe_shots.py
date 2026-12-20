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

"""Screenshot helpers shared by the form probe, the form applier and the tick measurement.

(Split out of the retired XML-era ``dimmed_options`` module, L-214: in SVG mode a disabled option is
already marked on the real text pixels by ``choice_controls.mark_disabled``.)
"""

import io
from pathlib import Path
from typing import Any

from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


def load_screenshot(source: Any) -> Any:
    """A PIL RGB image from a path or raw bytes; ``None`` when unreadable."""
    if source is None:
        return None
    try:
        from PIL import Image

        if isinstance(source, (bytes, bytearray)):
            return Image.open(io.BytesIO(bytes(source))).convert("RGB")
        if isinstance(source, (str, Path)) and str(source) and Path(source).is_file():
            with Image.open(source) as img:
                return img.convert("RGB")
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.debug(f"Screenshot unreadable: {exc}")
    return None


def screenshot_of(res: Any, state: Any = None) -> Any:
    """The freshest screenshot of an executor result (bytes, then path), else the state's."""
    raw = getattr(res, "screenshot_bytes", None) if res is not None else None
    if isinstance(raw, (bytes, bytearray)) and raw:
        return bytes(raw)
    path = getattr(res, "screenshot_path", None) if res is not None else None
    if path:
        return path
    return getattr(state, "latest_screenshot", None) if state is not None else None

