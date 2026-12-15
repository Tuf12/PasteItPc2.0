"""Unit tests for script & dialogue parser."""

import unittest

from pasteit.parser import DialogueSegment, extract_speakers, parse_script


class ScriptParserTest(unittest.TestCase):
    def test_screenplay_format(self):
        script = """
SARAH
Don't look back. Keep running!

JOHN
(whispering)
I can't. My leg is hurt.
"""
        segments = parse_script(script)
        speakers = extract_speakers(segments)

        self.assertEqual(speakers, ["Sarah", "John"])
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0].speaker, "Sarah")
        self.assertEqual(segments[0].text, "Don't look back. Keep running!")
        self.assertEqual(segments[1].speaker, "John")
        self.assertIn("My leg is hurt", segments[1].text)
        self.assertEqual(segments[1].parenthetical, "whispering")

    def test_bracketed_tags_format(self):
        script = """
[Narrator] The storm rolled over the hills.
[Arthur (angry)]: You lied to all of us!
[Elena]: I had no choice.
"""
        segments = parse_script(script)
        speakers = extract_speakers(segments)

        self.assertEqual(speakers, ["Narrator", "Arthur", "Elena"])
        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[0].speaker, "Narrator")
        self.assertEqual(segments[1].speaker, "Arthur")
        self.assertEqual(segments[1].emotion, "angry")
        self.assertEqual(segments[1].text, "You lied to all of us!")
        self.assertEqual(segments[2].speaker, "Elena")
        self.assertEqual(segments[2].text, "I had no choice.")

    def test_inline_script_cues(self):
        script = """
Alice: Where did you get that key?
Bob (nervous): It was left on the front porch.
Alice: That's impossible.
"""
        segments = parse_script(script)
        speakers = extract_speakers(segments)

        self.assertEqual(speakers, ["Alice", "Bob"])
        self.assertEqual(len(segments), 3)
        self.assertEqual(segments[0].speaker, "Alice")
        self.assertEqual(segments[1].speaker, "Bob")
        self.assertEqual(segments[1].emotion, "nervous")
        self.assertEqual(segments[2].speaker, "Alice")

    def test_prose_dialogue_attribution(self):
        prose = '"We have to leave now," Sarah whispered. Tom shouted, "Get down!"'
        segments = parse_script(prose, enable_prose_heuristics=True)
        speakers = extract_speakers(segments)

        self.assertIn("Sarah", speakers)
        self.assertIn("Tom", speakers)
        sarah_seg = next(s for s in segments if s.speaker == "Sarah")
        self.assertEqual(sarah_seg.text, "We have to leave now,")
        self.assertEqual(sarah_seg.emotion, "whispered")

        tom_seg = next(s for s in segments if s.speaker == "Tom")
        self.assertEqual(tom_seg.text, "Get down!")
        self.assertEqual(tom_seg.emotion, "shouted")

    def test_narrator_fallback_on_plain_text(self):
        text = "The afternoon was warm and quiet. A single breeze drifted through the trees."
        segments = parse_script(text)
        speakers = extract_speakers(segments)

        self.assertEqual(speakers, ["Narrator"])
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].speaker, "Narrator")
        self.assertEqual(segments[0].text, text)


if __name__ == "__main__":
    unittest.main()
