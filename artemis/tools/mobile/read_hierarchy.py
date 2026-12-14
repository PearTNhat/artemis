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

from typing import Any

from langchain_core.tools import BaseTool
from pydantic import BaseModel

from artemis.core.tool_failure import ToolFailure
from artemis.context import ArtemisContext
from artemis.data_engine.trace import trace_langchain_tool
from artemis.drivers.base import BaseDeviceDriver
from artemis.graph.state import State
from artemis.tools.base import ArtemisTool, ToolCategory
from artemis.tools.tool_wrapper import ToolWrapper
from artemis.utils.cython_compat import CyFunctionDetector
from third_party.mobile_use.utils.logger import get_logger

logger = get_logger(__name__)


class GetUiHierarchyArgs(BaseModel):
    """Arguments schema for getting UI hierarchy."""

    model_config = {"ignored_types": (CyFunctionDetector,)}


GET_UI_HIERARCHY_DOCSTRING = (
    "[DIAGNOSTIC] Retrieves the current screen UI hierarchy XML using a persistent"
    " UI Automator client.\n\nUse this instead of running 'uiautomator dump'"
    " command via adb shell, as it is much faster and more stable."
)


class GetUiHierarchyTool(ArtemisTool):
    """Universal tool for retrieving screen UI hierarchy XML."""

    def __init__(self, category: ToolCategory = "diagnostic"):
        super().__init__(
            name="get_ui_hierarchy",
            description=GET_UI_HIERARCHY_DOCSTRING,
            args_schema=GetUiHierarchyArgs,
            category=category,
        )

    # pylint: disable=too-many-arguments,too-many-positional-arguments
    async def execute(
        self,
        driver: BaseDeviceDriver | None = None,
        ctx: ArtemisContext | None = None,
        tool_call_id: str | None = None,  # pylint: disable=unused-argument
        state: State | None = None,  # pylint: disable=unused-argument
        **kwargs: Any,
    ) -> str:
        logger.info("get_ui_hierarchy tool called.")
        return ToolFailure(
            "get_ui_hierarchy is disabled: observations are screenshot -> SVG only, the"
            " accessibility XML tree is not read."
        )


# Universal tool instance & aliases
get_ui_hierarchy = GetUiHierarchyTool()
GetUiHierarchy = GetUiHierarchyTool
GetUIHierarchy = GetUiHierarchyTool


def get_ui_hierarchy_tool(ctx: ArtemisContext) -> BaseTool:
    """Exports get_ui_hierarchy as a LangChain BaseTool."""
    return trace_langchain_tool(get_ui_hierarchy.to_langchain_tool(ctx), ctx)


ui_hierarchy_wrapper = ToolWrapper(
    tool_fn_getter=get_ui_hierarchy_tool,
    on_success_fn=lambda output: output,
    on_failure_fn=lambda error: f"Failed to retrieve UI hierarchy: {error}",
)
