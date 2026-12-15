"""Unit tests for content-hashed audio caching."""

import tempfile
import time
import unittest
from pathlib import Path

from pasteit.cache import AudioCache, compute_chunk_key


class AudioCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.cache_dir = self.base / "cache"
        self.src_dir = self.base / "src"
        self.src_dir.mkdir(parents=True, exist_ok=True)
        self.cache = AudioCache(self.cache_dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_chunk_key_deterministic(self):
        speech = {
            "engine": "kokoro",
            "model": "kokoro",
            "voice": "af_bella",
            "speed": 1.0,
            "instructions": "",
        }
        key1 = compute_chunk_key("Hello world", speech)
        key2 = compute_chunk_key("Hello world", speech)
        key_different = compute_chunk_key("Hello world!", speech)

        self.assertEqual(key1, key2)
        self.assertNotEqual(key1, key_different)
        self.assertEqual(len(key1), 32)

    def test_put_get_and_stats(self):
        key = "0123456789abcdef0123456789abcdef"
        self.assertFalse(self.cache.has(key))
        self.assertIsNone(self.cache.get(key))

        # Create dummy file to put
        src = self.src_dir / "test.wav"
        src.write_bytes(b"RIFF" + b"\x00" * 100)

        stored = self.cache.put_file(key, src)
        self.assertTrue(stored.is_file())
        self.assertTrue(self.cache.has(key))

        # Check retrieval
        cached = self.cache.get(key)
        self.assertIsNotNone(cached)
        self.assertEqual(cached.read_bytes(), b"RIFF" + b"\x00" * 100)

        # Check stats
        stats = self.cache.stats()
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["misses"], 1)
        self.assertEqual(stats["total_files"], 1)
        self.assertGreater(stats["size_bytes"], 0)

    def test_cache_hit_latency_sub_10ms(self):
        key = "abcdef0123456789abcdef0123456789"
        src = self.src_dir / "sample.wav"
        src.write_bytes(b"RIFF" + b"\x00" * 50)
        self.cache.put_file(key, src)

        # Benchmark 1000 retrievals
        start = time.perf_counter()
        for _ in range(100):
            hit = self.cache.get(key)
            self.assertIsNotNone(hit)
        elapsed = time.perf_counter() - start
        avg_ms = (elapsed / 100) * 1000

        # Must be well under 10ms (typically under 0.05ms)
        self.assertLess(avg_ms, 10.0, f"Average cache hit latency was {avg_ms:.2f}ms")

    def test_clear_cache(self):
        key = "aabbccddeeff00112233445566778899"
        src = self.cache_dir / "item.wav"
        src.write_bytes(b"RIFFDATA")
        self.cache.put_file(key, src)
        self.assertTrue(self.cache.has(key))

        cleared = self.cache.clear()
        self.assertGreater(cleared, 0)
        self.assertFalse(self.cache.has(key))


if __name__ == "__main__":
    unittest.main()
