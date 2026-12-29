"""Message lengths, using made-up messages and silent sounds. - Claude Opus 5.6"""
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
import wave

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import message_length as lengths

ASSETS = SCRIPTS.parent / "assets"


def tone(path, seconds, level=12000, channels=2):
    with wave.open(str(path), "wb") as out:
        out.setparams((channels, 2, 48000, 0, "NONE", ""))
        out.writeframes(array("h", [level]).tobytes() * round(seconds * 48000) * channels)


class LengthTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        shutil.copy(ASSETS / "length.json", self.folder)
        self.policy = lengths.load_policy(self.folder)

    def seconds(self, words, natural=8.0, counts=()):
        place = lengths.rank(words, list(counts), self.policy["starting"]["words"])
        length = lengths.gong_length(self.policy, place, natural)
        return length[0] if length else natural

    def test_longer_messages_always_ring_at_least_as_long(self):
        for natural in (1, 3.2, 6.8, 9.7, 25):
            rings = [self.seconds(words, natural) for words in range(0, 900)]
            self.assertEqual(rings, sorted(rings))
            # Not merely a number that changed. The range is wide enough to notice.
            self.assertGreater(rings[-1] / rings[0], 2.4)
            self.assertLessEqual(rings[-1], natural)
            self.assertGreaterEqual(rings[0], min(self.policy["gong"]["shortest"], natural * .4) * .999)

    def test_one_enormous_message_does_not_shrink_the_others(self):
        ordinary = [10, 20, 30, 40, 50] * 40
        before = self.seconds(30, counts=ordinary)
        after = self.seconds(30, counts=[*ordinary, 10**9])
        self.assertAlmostEqual(before, after, delta=.05)
        self.assertLessEqual(self.seconds(10**12, counts=ordinary), 8)

    def test_your_own_messages_take_over_from_the_starting_guesses(self):
        wordy = [400] * 2000
        self.assertGreater(self.seconds(60), 3)
        self.assertLess(self.seconds(60, counts=wordy), 1.6)

    def test_a_cut_always_fades_and_never_outlasts_the_ring(self):
        for natural in (1, 6.8, 25):
            for step in range(101):
                length = lengths.gong_length(self.policy, step / 100, natural)
                if length:
                    seconds, fade = length
                    self.assertLessEqual(fade, seconds)
                    self.assertLessEqual(seconds, natural)
                    self.assertGreater(fade, .02)

    def test_measured_ring_still_scales_and_fades_even_at_top_rank(self):
        rings = [lengths.gong_length(self.policy, i / 100, 9.68, 5.4) for i in range(101)]
        self.assertTrue(all(a[0] < b[0] for a, b in zip(rings, rings[1:])))
        self.assertTrue(all(.02 < fade < seconds for seconds, fade in rings))
        self.assertAlmostEqual(rings[-1][0], 5.4)
        self.assertLess(rings[-1][1], 1)
        for invalid in (None, 0, -1, "5.4", True, float("nan"), 60):
            self.assertIsNone(lengths.gong_length(self.policy, 1, 9.68, invalid))

    def test_only_words_the_person_wrote_count(self):
        for prompt, words in [
            ("Fix the gong please", 4),
            ("  \n ", 0),
            ("One — two … three", 3),
            ("# Files mentioned by the user:\n## a.txt: /tmp/a.txt\nLots of context words here\n"
             "## My request for Codex:\nRead it", 2),
            ("# In app browser:\n- 9 tabs\n## My request:\nquoted\n## My request for Codex:\nGo now please", 3),
            ("Look `<selection>` here\n\nRead the [full prompt](/tmp/Prompts/a.md) if you need more context.", 2),
            ("[↗](/Users/someone/AgentFlow/Prompts/a.md) Do this", 2),
            ('<codex_selection source="x">many copied words in a selection</codex_selection>\nTidy this', 2),
            ("<response-preferences>be brief and kind</response-preferences>"
             "<speech>Make it louder</speech><app_selection>not mine</app_selection><typed_text>now</typed_text>", 4),
            ("<speech>go now</speech><codex_selection><speech>someone else talking</speech></codex_selection>", 2),
            ('<send_user_message_question_reply>[{"question":"a very long question","answer":"Yes please"}]'
             "</send_user_message_question_reply>", 2),
            ('# Response annotations\n<response-annotations>[{"text":"a long quote","annotation":"Too long"}]'
             "</response-annotations>\n## My request for Codex:\nShorten it", 4),
        ]:
            with self.subTest(prompt[:40]):
                self.assertEqual(lengths.authored_words(prompt), words)
        for prompt in ("<heartbeat>\nwake up", '<codex_delegation source="x">do it', "<realtime_delegation>hi",
                       '<channel source="telegram">hi', "[BRIDGE-123] hi"):
            self.assertIsNone(lengths.authored_words(prompt))

    def test_sends_are_remembered_as_bounded_private_numbers(self):
        lengths.save(self.folder / lengths.COUNTS, {"words": list(range(1, 2000))})
        for words in (2000, 2001, 2002):
            lengths.remember(words, self.folder, self.folder)
        self.assertEqual(lengths.load_counts(self.folder), list(range(3, 2003)))
        path = self.folder / lengths.COUNTS
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(set(json.loads(path.read_text())), {"words"})

    def test_a_damaged_list_or_setting_never_stops_a_gong(self):
        tone(self.folder / "gong.wav", 4)
        ring = lambda: lengths.ring(5, self.folder / "gong.wav", self.folder, self.folder)
        usual = ring()
        for damage in ("", "[]", '{"words": 4}', '{"words": ["private", -1, true]}'):
            (self.folder / lengths.COUNTS).write_text(damage)
            self.assertEqual(ring(), usual)
            lengths.remember(7, self.folder, self.folder)
            self.assertEqual(lengths.load_counts(self.folder), [7])
            (self.folder / lengths.COUNTS).unlink()
        (self.folder / "length.json").write_text('{"gong": {"shortest": 0, "share": 0}}')
        self.assertIsNone(ring())
        lengths.remember(7, self.folder, self.folder)
        shutil.copy(ASSETS / "length.json", self.folder)
        (self.folder / "gong.wav").write_bytes(b"not a sound")
        self.assertIsNone(ring())

    def test_switch_is_on_until_turned_off(self):
        self.assertTrue(lengths.is_on(self.folder))
        lengths.set_on(self.folder, False)
        self.assertFalse(lengths.is_on(self.folder))
        self.assertIsNone(lengths.ring(5, self.folder / "gong.wav", self.folder, self.folder))
        lengths.remember(5, self.folder, self.folder)
        self.assertFalse((self.folder / lengths.COUNTS).exists())
        lengths.set_on(self.folder, True)
        self.assertTrue(lengths.is_on(self.folder))
        with self.assertRaises(ValueError):
            lengths.set_on(self.folder, 1)

    def test_calibration_keeps_the_newest_messages_a_person_sent(self):
        # A newer Codex file wins over the one it replaced.
        sqlite3.connect(self.folder / "thread_history_9.sqlite").close()
        history = sqlite3.connect(self.folder / "thread_history_10.sqlite")
        history.execute("CREATE TABLE thread_items (thread_id, item_type, item_json, created_at_ms)")

        def add(thread, text, at, client="same", kind="userMessage"):
            history.execute("INSERT INTO thread_items VALUES (?, ?, ?, ?)", (thread, kind, json.dumps(
                {"clientId": client, "content": [{"type": "text", "text": text}, {"type": "image"}]}), at))
        add("mine", "newest one here", 30, "c")
        add("mine", "first", 10, "a")
        add("fork", "first", 10, "a")
        add("mine", "sent by another agent", 20, None)
        add("mine", "<heartbeat> tick", 25, "d")
        add("mine", "a reply", 26, "e", "agentMessage")
        add("made by an agent", "do this task now", 40, None)
        add("made by an agent", "my reply", 50, "b")
        history.commit()
        history.close()
        result = lengths.calibrate(self.folder, self.folder, self.folder)
        self.assertEqual(result, {"counted": 3, "skipped": 3, "kept": 3})
        self.assertEqual(lengths.load_counts(self.folder), [1, 3, 2])
        self.assertNotIn("first", (self.folder / lengths.COUNTS).read_text())


class FadedFallbackTests(unittest.TestCase):
    """Run the real fallback with a stand-in for afplay, so nothing makes a sound. - Claude Opus 5.6"""
    def setUp(self):
        temp = TemporaryDirectory(prefix="a $HOME 'b")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.sound = self.folder / "one gong.wav"
        self.player = self.folder / "player"
        self.player.write_text('#!/bin/sh\necho "$1" >> calls\ncp "$2" heard\n')
        self.player.chmod(0o700)

    def play(self, seconds="1.5", fade="0.5"):
        subprocess.run([sys.executable, "-I", "-B", lengths.__file__, "--fade", seconds, fade,
                        str(self.player), "-q", str(self.sound)], cwd=self.folder, check=True, timeout=10)
        self.assertEqual((self.folder / "calls").read_text(), "-q\n")

    def test_plays_one_shorter_copy_that_fades_to_nothing(self):
        tone(self.sound, 4)
        original = self.sound.read_bytes()
        self.play()
        with wave.open(str(self.folder / "heard")) as heard:
            self.assertEqual((heard.getnframes(), heard.getframerate(), heard.getnchannels()), (72000, 48000, 2))
            samples = array("h", heard.readframes(72000))
        self.assertEqual(set(samples[:96000]), {12000})
        tail = samples[96000:]
        self.assertEqual(list(tail), sorted(tail, reverse=True))
        self.assertLess(tail[-1], 5)
        self.assertEqual(self.sound.read_bytes(), original)

    def test_plays_the_original_once_when_no_copy_can_be_made(self):
        self.sound.write_bytes(b"not a sound")
        self.play()
        self.assertEqual((self.folder / "heard").read_bytes(), b"not a sound")


if __name__ == "__main__":
    unittest.main()
