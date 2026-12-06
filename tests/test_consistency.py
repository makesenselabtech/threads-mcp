"""Everything the server tells the model must name tools that exist: instructions, capabilities and next_steps."""

import asyncio
import re
import unittest
from pathlib import Path

import threads_mcp.mcp_common as common

SRC = Path(common.__file__).parent
NOT_TOOLS = {"threads_mcp"}                 # the package name, not a tool


def real_tools():
    return {t.name for t in asyncio.run(common.build_server().list_tools())}


class ConsistencyTests(unittest.TestCase):
    def test_every_tool_named_in_text_exists(self):
        tools = real_tools()
        files = [*(SRC / "instructions").glob("*.md"), SRC / "help.py", SRC / "next_steps.py"]
        for path in files:
            named = set(re.findall(r"\bthreads_[a-z_]+\b", path.read_text(encoding="utf-8"))) - NOT_TOOLS
            self.assertFalse(named - tools, f"{path.name} names tools that do not exist: {sorted(named - tools)}")

    def test_every_toolset_has_instructions_and_every_tool_a_description(self):
        for name in common.TOOLSET_MODULES:
            self.assertTrue((SRC / "instructions" / f"{name}.md").exists(), name)
        for tool in asyncio.run(common.build_server().list_tools()):
            self.assertGreater(len(tool.description or ""), 40, tool.name)
