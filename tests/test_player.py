"""Dock commands. They do not start a server or play audio."""

import tempfile
import unittest
from pathlib import Path

from pasteit.errors import PasteItError
from pasteit.mcp_server import get_player_state, player_control
from pasteit.player import Player
from pasteit.store import Store


class PlayerCommandTest(unittest.TestCase):
    def test_speed_is_playback_rate_only(self):
        player = Player()
        command = player.control("rate", rate=1.25)
        self.assertEqual(command["action"], "rate")
        self.assertEqual(command["rate"], 1.25)
        self.assertEqual(player.snapshot()["rate"], 1.25)
        with self.assertRaises(PasteItError):
            player.control("rate", rate=2)

    def test_next_scene_and_reported_time(self):
        tmp = tempfile.TemporaryDirectory()
        store = Store(Path(tmp.name) / "studio.sqlite")
        player = Player()
        try:
            project = store.create_project("Book")
            chapter = store.create_chapter(project["id"], "One")
            first = store.create_scene(project["id"], chapter["id"], "A", "Hello.")
            second = store.create_scene(project["id"], chapter["id"], "B", "There.")
            player.report(scene_id=first["id"], time=4.5, playing=True)
            state = get_player_state(player)
            self.assertEqual(state["scene_id"], first["id"])
            self.assertEqual(state["time"], 4.5)
            command = player_control(player, store, "next")
            self.assertEqual(command["action"], "next")
            self.assertEqual(command["scene_id"], second["id"])
            with self.assertRaises(PasteItError):
                player_control(player, store, "next")
        finally:
            store.close()
            tmp.cleanup()
