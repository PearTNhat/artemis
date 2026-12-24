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

"""Icon-naming model probe."""

from artemis.core.diagnostics.probes.base import BaseProbe
from artemis.core.diagnostics.schema import (
    ProbeAction,
    ProbeCategory,
    ProbeResult,
    ProbeStatus,
)
from artemis.vision.svg_convert.icon_models import FILES, INSTALL_COMMAND, missing_files, model_dir


class IconModelProbe(BaseProbe):
    """Checks the models that name icons without text; the screen is read without them, with fewer names."""

    @property
    def probe_id(self) -> str:
        return "icon_models"

    @property
    def category(self) -> ProbeCategory:
        return ProbeCategory.TOOLCHAIN

    @property
    def is_blocker(self) -> bool:
        return False

    async def probe(self) -> ProbeResult:
        missing = {name: [str(p) for p in absent] for name in FILES if (absent := missing_files(name))}
        folder = model_dir("dekho").parent
        return ProbeResult(
            id=self.probe_id,
            category=self.category,
            title="Icon Naming Models",
            status=ProbeStatus.WARN if missing else ProbeStatus.PASS,
            is_blocker=self.is_blocker,
            summary=f"Missing {' & '.join(missing)}" if missing else "Ready",
            description=(
                f"Icons without text get fewer or no names, so the AI may miss icon buttons. Expected in {folder}."
                if missing
                else f"Models found in {folder}."
            ),
            metadata={"missing": missing, "folder": str(folder)},
            actions=[ProbeAction(action_type="hint", label="Install icon models", payload=INSTALL_COMMAND)]
            if missing
            else [],
        )
