"""Text cleaning and chunking."""

import unittest

from pasteit.textutil import chunk_text, markdown_to_speech, suggest_title


class TextUtilTest(unittest.TestCase):
    def test_title_uses_the_first_heading(self):
        self.assertEqual(suggest_title("# Market notes\n\nBody"), "Market notes")

    def test_code_fences_and_links_become_speech(self):
        source = "\n".join(
            [
                "Read this.",
                "",
                "```python",
                "SECRET CODE",
                "```",
                "",
                "See the [full note](https://example.com/secret) today.",
            ]
        )
        spoken = markdown_to_speech(source, skip_code_blocks=True)
        self.assertNotIn("SECRET CODE", spoken)
        self.assertNotIn("https://example.com", spoken)
        self.assertIn("full note", spoken)
        self.assertIn("Read this.", spoken)

    def test_heading_marks_and_broken_rules_are_not_spoken(self):
        spoken = markdown_to_speech("# Chapter 1: Dawn\n\nYou don't lack discipline.\n\n\\-\\--\n\n\\")
        self.assertNotIn("#", spoken)
        self.assertNotIn("\\", spoken)
        self.assertIn("Chapter 1, Dawn", spoken)
        self.assertNotIn("Chapter 1:", spoken)
        self.assertIn("You don't lack discipline.", spoken)

    def test_chunks_stay_within_the_hard_limit(self):
        chunks = chunk_text("word " * 5000, target=200)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 400)
            self.assertTrue(chunk.strip())

    def test_short_paragraphs_pack_together(self):
        chunks = chunk_text("One.\n\nTwo.\n\nThree.", target=500)
        self.assertEqual(chunks, ["One.\n\nTwo.\n\nThree."])


if __name__ == "__main__":
    unittest.main()
