"""Companion tools over the in-process MCP server. No port and no speech."""

import json
import tempfile
import unittest
from pathlib import Path

from pasteit.api import create_app
from pasteit.mcp_proxy import studio_url
from pasteit.mcp_server import TOOLS


def _text(result) -> str:
    return result.content[0].text


class CompanionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.app = create_app(Path(self._tmp.name))

    def tearDown(self):
        self.app.state.runner.shutdown()
        self.app.state.store.close()
        self._tmp.cleanup()

    def test_tools_resources_and_revision(self):
        import asyncio

        asyncio.run(self._round_trip())

    async def _round_trip(self):
        server = self.app.state.mcp
        listed = {tool.name: tool for tool in await server.list_tools()}
        self.assertEqual(set(listed), {tool.name for tool in TOOLS})
        self.assertTrue(listed["list_projects"].annotations.read_only_hint)
        self.assertTrue(listed["delete_project"].annotations.destructive_hint)
        self.assertTrue(listed["delete_unused_lines"].annotations.destructive_hint)
        self.assertNotIn("store", listed["list_projects"].input_schema.get("properties", {}))
        self.assertIn("format", listed["export_audio"].input_schema.get("properties", {}))
        self.assertNotIn("fmt", listed["export_audio"].input_schema.get("properties", {}))
        self.assertIn("engine", listed["create_character"].input_schema.get("properties", {}))
        self.assertIn("/mcp", {getattr(route, "path", None) for route in self.app.routes})

        project = json.loads(_text(await server.call_tool("create_project", {"title": "Companion"})))
        chapter = json.loads(
            _text(await server.call_tool("create_chapter", {"project_id": project["id"], "title": "Chapter 1"}))
        )
        scene = json.loads(
            _text(
                await server.call_tool(
                    "create_scene",
                    {
                        "project_id": project["id"],
                        "chapter_id": chapter["id"],
                        "title": "Opening",
                        "draft": "Narrator: Hello.",
                    },
                )
            )
        )
        first = json.loads(_text(await server.call_tool("read_scene", {"scene_id": scene["id"]})))
        written = json.loads(
            _text(
                await server.call_tool(
                    "write_scene",
                    {
                        "scene_id": scene["id"],
                        "draft": "Narrator: Hello there.",
                        "revision": first["revision"],
                    },
                )
            )
        )
        self.assertEqual(written["draft"], "Narrator: Hello there.")
        resource = await server.read_resource(f"pasteit://scene/{scene['id']}/script")
        contents = list(resource)
        body = json.loads(contents[0].content)
        self.assertEqual(body["draft"], "Narrator: Hello there.")
        reverted = json.loads(
            _text(
                await server.call_tool(
                    "revert_scene",
                    {"scene_id": scene["id"], "revision": first["revision"]},
                )
            )
        )
        self.assertEqual(reverted["draft"], "Narrator: Hello.")
        tree = await server.read_resource(f"pasteit://project/{project['id']}/tree")
        self.assertIn("Opening", list(tree)[0].content)

    def test_proxy_url_points_at_the_running_studio(self):
        self.assertEqual(studio_url(), "http://127.0.0.1:8000/mcp")
