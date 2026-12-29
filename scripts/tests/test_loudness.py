"""Check the loudness matching with made-up sounds, then check the real library is up to date. — Claude Opus 5.6"""
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import io
import json
import math
import sys
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import loudness

TARGET = -30.0


def tone(pitches, seconds, level=0.25, fade=None):
    """Mix pure notes, all equally strong. fade is the time in seconds to fall to about a third."""
    each = level / math.sqrt(len(pitches))
    return soft([sum(each * math.sin(2 * math.pi * pitch * n / 48000) for pitch in pitches)
                 * (math.exp(-n / 48000 / fade) if fade else 1) for n in range(round(seconds * 48000))])


def soft(samples):
    """Ease in and out over 5 ms. A sudden edge is a click, and a click is loud. — Claude Opus 5.6"""
    return [value * min(1, n / 240, (len(samples) - n) / 240) for n, value in enumerate(samples)]


def wav(left, right=None, rate=48000, width=2):
    samples = left if right is None else [value for pair in zip(left, right) for value in pair]
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setparams((1 if right is None else 2, width, rate, 0, "NONE", "not compressed"))
        out.writeframes(array("h", (round(32767 * value) for value in samples)).tobytes() if width == 2 else bytes(960))
    return file.getvalue()


def heard(samples, right=None):
    return loudness.measure(wav(samples, right))["loudness"]


class ListeningTests(unittest.TestCase):
    def test_only_a_long_quiet_tail_shortens_the_ring(self):
        loud = [1.] * 20
        faint = [.00001] * 40
        self.assertEqual(loudness.ring_end(loud + faint, 4, 6), 2.5)
        self.assertIsNone(loudness.ring_end(loud + faint[:12], 4, 3.2))
        self.assertIsNone(loudness.ring_end(loud + faint + [0.01], 4, 6.1))
        # A soft but sustained note still has enough energy to keep.
        self.assertIsNone(loudness.ring_end(loud + [.003] * 40, 4, 6))

    def test_late_swell_on_the_other_channel_keeps_the_original_ending(self):
        note = tone([360], .5)
        quiet = [0] * (3 * 48000)
        left = note + quiet
        cut = loudness.measure(wav(left))["ringSeconds"]
        self.assertAlmostEqual(cut, 1, delta=.11)
        self.assertIsNone(loudness.measure(wav(left, quiet + note))["ringSeconds"])

    def test_pitch_follows_the_ringing_sound_on_either_channel(self):
        for hz, cap in [(190, 14), (515, 7), (900, 0)]:
            note = tone([hz], 0.5)
            for channels in [(note,), ([0] * len(note), note), (note, [-s for s in note])]:
                ring = loudness.measure(wav(*channels))["ringHz"]
                self.assertAlmostEqual(hz, ring, delta=12)
                self.assertEqual(loudness.up_cents(14, ring), cap)

    def test_the_gain_lands_on_the_target(self):
        for sound in (tone([1000], 0.07), tone([110, 173, 290], 1, 0.1, 0.4), tone([500, 2100, 5300], 0.5, 0.05, 0.1)):
            result = loudness.analyze(wav(sound), TARGET)
            matched = [value * 10 ** (result["gainDb"] / 20) for value in sound]
            self.assertAlmostEqual(heard(matched), TARGET, delta=0.1)

    def test_half_the_level_is_six_db_quieter(self):
        self.assertAlmostEqual(heard(tone([700], 0.5)) - heard(tone([700], 0.5, 0.125)), 6.02, delta=0.05)

    def test_mono_counts_as_both_speakers(self):
        sound = tone([440], 0.3)
        self.assertEqual(heard(sound), heard(sound, sound))
        self.assertAlmostEqual(heard(sound) - heard(sound, [0] * len(sound)), 3.01, delta=0.05)

    def test_a_long_tail_costs_nothing(self):
        hit = tone([300, 820], 0.4, fade=0.1)
        self.assertEqual(heard(hit), heard(hit + [0] * 96000))
        # Averaging the file would put a ringing gong far below the same hit cut short.
        gong = tone([200, 330], 3, fade=1)
        self.assertAlmostEqual(heard(gong), heard(soft(gong[:36000])), delta=0.05)

    def test_a_tap_sounds_quieter_than_a_held_note(self):
        held, tap = [loudness.measure(wav(tone([1000], length))) for length in (1, 0.07)]
        gap = {key: held[key] - tap[key] for key in ("strikeDb", "loudness", "momentaryLUFS")}
        self.assertGreater(gap["strikeDb"], 1.5)
        self.assertLess(gap["strikeDb"], 5.5)
        # The short strike model tempers the extra boost a 400 ms meter would give a click.
        self.assertLess(gap["strikeDb"], gap["loudness"])
        self.assertLess(gap["loudness"], gap["momentaryLUFS"])
        self.assertAlmostEqual(held["momentaryLUFS"], -12.0, delta=0.1)
        self.assertAlmostEqual(tap["momentaryLUFS"], -20.0, delta=0.1)

    def test_low_notes_sound_quieter_and_shimmer_sounds_louder(self):
        middle, bass, shimmer = [loudness.measure(wav(tone(notes, 0.5))) for notes in
                                 ([1000], [60], [300, 500, 800, 1200, 1800, 2700, 4000, 6000])]
        self.assertLess(bass["strikeDb"], middle["strikeDb"] - 15)
        self.assertLess(bass["loudness"], middle["loudness"] - 10)
        self.assertGreater(bass["loudness"], bass["strikeDb"])
        self.assertGreater(shimmer["loudness"], middle["loudness"] + 4)

    def test_nearby_pitches_measure_alike(self):
        # Pitch bands have edges. A note crossing one mustn't jump in level.
        levels = [heard(tone([pitch], 0.4)) for pitch in range(950, 1060, 11)]
        self.assertLess(max(levels) - min(levels), 1)

    def test_full_gain_never_reaches_clipping(self):
        click = tone([1500], 0.02, 0.9, 0.004)
        result = loudness.analyze(wav(click), 0)
        self.assertEqual(result["gainDb"], round(loudness.CEILING - result["peakDb"], 2))
        self.assertLess(max(map(abs, click)) * 10 ** (result["gainDb"] / 20), 0.8)

    def test_unusable_recordings_are_refused(self):
        for data in (b"", b"not a wav", wav([0] * 4800), wav([0.1] * 100, rate=44100), wav([], width=1)):
            with self.assertRaises(ValueError):
                loudness.analyze(data, TARGET)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "assets/packs").mkdir(parents=True)
        self.catalogue = self.root / "assets/rotation.json"
        self.saved = self.root / "assets/loudness.json"
        self.catalogue.write_text(json.dumps({"volume": 0.35, "tracks": [
            {"id": key, "cents": 15, "subtitle": "Đàn · stone", "pack": "small", "strikes": [
                {"file": f"{key}-{side}", "duration": 0.2} for side in "AB"]} for key in ("Low", "High")]}, indent=1))
        # Equal amplitudes isolate pitch weighting. High-B separately tests a level change.
        self.sounds = {"Low-A": tone([150], 0.2), "Low-B": tone([160], 0.2),
                       "High-A": tone([900], 0.2), "High-B": tone([950], 0.2, 0.05)}
        self.pack()

    def pack(self):
        with ZipFile(self.root / "assets/packs/small.zip", "w") as archive:
            for name, sound in self.sounds.items():
                archive.writestr(name + ".wav", wav(sound))

    def gains(self):
        return {hit["file"]: hit["gainDb"] for hit in loudness.strikes(json.loads(self.catalogue.read_bytes()))}

    def test_only_new_sounds_are_measured_and_old_gains_stay(self):
        original = json.loads(self.catalogue.read_bytes())
        self.assertEqual(loudness.stale(self.root), list(self.sounds))
        self.assertEqual(loudness.refresh(self.root), list(self.sounds))
        self.assertEqual(loudness.stale(self.root), [])
        first, files = self.gains(), (self.catalogue.read_bytes(), self.saved.read_bytes())
        self.assertGreater(first["Low-A"], first["High-A"])

        self.assertEqual(loudness.refresh(self.root), [])
        self.assertEqual(files, (self.catalogue.read_bytes(), self.saved.read_bytes()))

        self.sounds["High-B"] = tone([950], 0.2, 0.025)
        self.pack()
        self.assertEqual(loudness.stale(self.root), ["High-B"])
        self.assertEqual(loudness.refresh(self.root), ["High-B"])
        self.assertAlmostEqual(self.gains()["High-B"], first["High-B"] + 6.02, delta=0.1)
        self.assertEqual({**self.gains(), "High-B": 0}, {**first, "High-B": 0})

        # Nothing in the catalogue changes except the measured settings.
        rotation = json.loads(self.catalogue.read_bytes())
        for hit in loudness.strikes(rotation):
            del hit["gainDb"]
            self.assertIsNone(hit.pop("ringSeconds"))
            self.assertEqual(hit.pop("upCents"), 15 if hit["file"].startswith("Low") else 0)
        self.assertEqual(rotation, original)

    def test_missing_tail_is_remeasured_without_moving_the_target(self):
        loudness.refresh(self.root)
        saved = json.loads(self.saved.read_bytes())
        del saved["strikes"]["Low-A"]["ringSeconds"]
        saved["target"] = -29
        self.saved.write_text(json.dumps(saved))
        self.assertIn("Low-A", loudness.stale(self.root))
        self.assertEqual(loudness.refresh(self.root), ["Low-A"])
        self.assertEqual(json.loads(self.saved.read_bytes())["target"], -29)
        self.assertFalse(loudness.stale(self.root))

    def test_stale_pitch_limit_is_fixed_without_remeasuring(self):
        loudness.refresh(self.root)
        rotation = json.loads(self.catalogue.read_bytes())
        loudness.strikes(rotation)[-1]["upCents"] = 15
        self.catalogue.write_text(json.dumps(rotation))
        self.assertEqual(loudness.stale(self.root), ["High-B"])
        self.assertEqual(loudness.refresh(self.root), [])
        self.assertEqual(loudness.stale(self.root), [])

    def test_the_library_only_drops_as_far_as_allowed(self):
        level = [{"loudness": -30.0, "peakDb": -12.0}] * 5
        self.assertEqual(loudness.familiar(level), -30)
        self.assertEqual(loudness.familiar(level + [{"loudness": -32.0, "peakDb": -2.0}]), -32)
        self.assertEqual(loudness.familiar(level + [{"loudness": -50.0, "peakDb": -2.0}]), -30 - loudness.GIVE)

    def test_the_real_library_is_measured(self):
        self.assertEqual(loudness.stale(), [], "Run python3 scripts/loudness.py")
        saved = json.loads((loudness.ROOT / "assets/loudness.json").read_bytes())
        for hit in loudness.strikes(json.loads((loudness.ROOT / "assets/rotation.json").read_bytes())):
            self.assertLessEqual(saved["strikes"][hit["file"]]["peakDb"] + hit["gainDb"], loudness.CEILING + 0.011)

    def test_matching_narrows_the_meter_gap_between_bells_and_deep_gongs(self):
        saved = json.loads((loudness.ROOT / "assets/loudness.json").read_bytes())
        sounds = saved["strikes"].values()
        matched = [s["momentaryLUFS"] + loudness.gain(s, saved["target"]) for s in sounds]
        strike_only = [s["momentaryLUFS"] - s["strikeDb"] for s in sounds]
        self.assertLess(max(matched) - min(matched), (max(strike_only) - min(strike_only)) / 2)


if __name__ == "__main__":
    unittest.main()
