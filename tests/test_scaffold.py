"""Scaffold checks that do not start the server or a speech process."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from pasteit.data import DEFAULT_DATA_DIR, ensure_data_dir
from pasteit.net import dns_name_from_status, ipv4_from_text, listen_hosts, serve_proxies_port, usable_bind_address


class DataDirTest(unittest.TestCase):
    def test_default_is_not_the_pasteitpc_library(self):
        live = Path.home() / ".local" / "share" / "pasteit"
        self.assertEqual(DEFAULT_DATA_DIR.name, "pasteit-studio")
        self.assertNotEqual(DEFAULT_DATA_DIR, live)

    def test_ensure_creates_cache_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = ensure_data_dir(Path(tmp) / "studio")
            self.assertTrue((root / "cache" / "lines").is_dir())
            self.assertTrue((root / "cache" / "previews").is_dir())


class BindTest(unittest.TestCase):
    def test_loopback_is_always_included(self):
        self.assertEqual(listen_hosts(None), ["127.0.0.1"])

    def test_tailscale_address_is_added(self):
        self.assertEqual(listen_hosts("100.100.1.2"), ["127.0.0.1", "100.100.1.2"])

    def test_unspecified_and_loopback_are_rejected(self):
        self.assertFalse(usable_bind_address("0.0.0.0"))
        self.assertFalse(usable_bind_address("127.0.0.1"))
        self.assertEqual(listen_hosts("0.0.0.0"), ["127.0.0.1"])

    def test_ipv4_from_text_reads_tailscale_output(self):
        self.assertEqual(ipv4_from_text("100.88.12.4\n"), "100.88.12.4")
        sample = "3: tailscale0    inet 100.88.12.4/32 scope global tailscale0"
        self.assertEqual(ipv4_from_text(sample), "100.88.12.4")
        self.assertIsNone(ipv4_from_text("127.0.0.1"))


class PhoneHttpsTest(unittest.TestCase):
    def test_dns_name_drops_the_trailing_dot(self):
        payload = {"Self": {"DNSName": "optimalx.tail9c9176.ts.net."}}
        self.assertEqual(dns_name_from_status(payload), "optimalx.tail9c9176.ts.net")
        self.assertIsNone(dns_name_from_status({}))

    def test_serve_status_matches_only_our_port(self):
        other = {
            "TCP": {"8443": {"HTTPS": True}},
            "Web": {
                "optimalx.tail9c9176.ts.net:8443": {
                    "Handlers": {"/": {"Proxy": "http://127.0.0.1:8420"}}
                }
            },
        }
        self.assertFalse(serve_proxies_port(other, 8000))
        self.assertTrue(serve_proxies_port(other, 8420, https_port=8443))
        studio = {
            "TCP": {"443": {"HTTPS": True}},
            "Web": {
                "optimalx.tail9c9176.ts.net": {
                    "Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}
                }
            },
        }
        self.assertTrue(serve_proxies_port(studio, 8000))
        self.assertFalse(serve_proxies_port(studio, 8420))


class EventStreamTest(unittest.TestCase):
    def test_close_ends_a_waiting_stream(self):
        from pasteit.events import Hub

        async def scenario():
            hub = Hub()
            stream = hub.stream()
            pending = asyncio.create_task(anext(stream))
            await asyncio.sleep(0.05)
            hub.close()
            with self.assertRaises(StopAsyncIteration):
                await pending
            await stream.aclose()

        asyncio.run(scenario())
