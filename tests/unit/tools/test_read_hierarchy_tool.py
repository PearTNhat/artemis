"""get_ui_hierarchy is disabled: observations are screenshot -> SVG only, the XML tree is never read."""

import pytest

from artemis.tools.mobile.read_hierarchy import GetUiHierarchyTool


@pytest.mark.asyncio
async def test_get_ui_hierarchy_never_reads_the_xml_tree():
    class Client:
        def get_hierarchy(self):
            raise AssertionError("the accessibility tree must not be read")

    class Ctx:
        ui_adb_client = Client()

    res = await GetUiHierarchyTool()(ctx=Ctx())
    assert "disabled" in str(res)
