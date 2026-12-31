"""Exercise the user-level send hook with synthetic desktop events and no actual sound.
Run python3 -m unittest discover -s ~/.codex/hooks/tests -p test_send_sound.py.
— GPT-6.3 Astra
"""
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import send_sound as sound


class SendSoundTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "mock.jsonl"
        self.history = self.path.with_name("history")
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.object(sound, "HISTORY", self.history))
        self.gongs = patches.enter_context(patch.object(sound, "agent_flow_gongs_enabled", return_value=True))
        self.mute = self.path.parent / ".sound-effects-muted"
        patches.enter_context(patch.object(sound, "AGENT_FLOW_MUTE", self.mute))
        self.bank = self.path.parent / 'bank'
        self.bank.mkdir()
        tracks = [dict(id=k, cents=13, strikes=[dict(file=k+s) for s in 'AB']) for k in 'xyz']
        for track in tracks:
            for hit in track['strikes']:
                (self.bank / (hit['file']+'.wav')).touch()
        self.manifest = self.bank / 'rotation.json'
        self.manifest.write_text(json.dumps(dict(volume=.35, tracks=tracks)))
        patches.enter_context(patch.object(sound, "BANK", self.bank))
        self.player = patches.enter_context(patch.object(sound.subprocess, "Popen"))
        self.schedule = patches.enter_context(patch.object(sound, "quiet_hours", create=True))
        self.schedule.current_state.return_value.silences_completion_sound.return_value = False
        self.prompt = "private example\nwith multiple lines"
        self.hook = dict(hook_event_name="UserPromptSubmit", session_id="s",
                         turn_id="t", transcript_path=str(self.path), prompt=self.prompt)
        self.start()

    def test_gong_pitch_switch_and_fallback_preserve_variation_and_original(self):
        original = self.bank / "xB.wav"
        with wave.open(str(original), "wb") as wav:
            wav.setparams((2, 2, 48000, 0, "NONE", ""))
            wav.writeframes(bytes(19200))
        before = original.read_bytes()
        tuned = original.with_suffix(sound.MATCHED_SUFFIX)
        tuned.write_bytes(before[:-1] + b"1")
        flag = self.bank / sound.MATCH_GONG_PITCH
        (self.bank / sound.PITCH_FILE).write_text("true")
        (self.bank / "stars.json").write_text('["x:B"]')
        for value in (None, "false", "true", "broken"):
            if value is not None:
                flag.write_text(value)
            sound.play_random(time.monotonic(), str(value))
            command = self.player.call_args.args[0]
            matched = value in (None, "true")
            self.assertEqual(command[-1], str(tuned if matched else original))
            self.assertEqual(float(command[-2]) == 1., matched)
        flag.write_text("true")
        self.assertEqual(original.read_bytes(), before)
        import os
        os.utime(tuned, (0, 0))
        self.assertEqual(sound.matched_gong(original), original)
        tuned.write_bytes(bytes(len(before)))
        self.assertEqual(sound.matched_gong(original), original)
        tuned.unlink()
        tuned.symlink_to(original)
        self.assertEqual(sound.matched_gong(original), original)
        tuned.unlink()
        self.assertEqual(sound.matched_gong(original), original)

    def test_warm_and_cold_send_players_use_the_exact_pitch_matched_take(self):
        original = self.bank / "xA.wav"
        with wave.open(str(original), "wb") as wav:
            wav.setparams((2, 2, 48000, 0, "NONE", ""))
            wav.writeframes(bytes(19200))
        tuned = original.with_suffix(sound.MATCHED_SUFFIX)
        tuned.write_bytes(original.read_bytes())
        (self.bank / sound.PITCH_FILE).write_text("true")
        (self.bank / "stars.json").write_text('["x:A"]')
        self.bank.chmod(0o700)
        (self.bank / "SendPlayer").touch(mode=0o700)
        with (patch.object(sound, "AUDIO", self.bank),
              patch.object(Path, "is_socket", return_value=True),
              patch("fast_player.request", side_effect=["started", "unavailable"]) as request):
            sound.play_random(time.monotonic(), "warm")
            self.assertEqual(request.call_args.args[1:3], (tuned, 0))
            self.player.assert_not_called()
            sound.play_random(time.monotonic(), "cold")
            command = self.player.call_args.args[0]
            self.assertEqual(command[5:7], [tuned.name, "0"])
            self.assertEqual(command[-1], str(tuned))

    def test_one_recording_never_plays_its_partner(self):
        stars = self.bank / "stars.json"
        for index, suffix in enumerate(("A", "B")):
            stars.write_text(json.dumps(["x:" + suffix]))
            for i in range(4):
                sound.play_random(time.monotonic(), str(i))
                self.assertEqual(self.player.call_args.args[0][-1], str(self.bank / ("x" + suffix + ".wav")))
                self.assertEqual(json.loads(self.history.read_text().splitlines()[-1])["strike"], index)

    def test_short_cue_uses_its_own_file_and_ignores_unsafe_or_missing_choices(self):
        cues = self.bank.parent / "Recording Sounds"
        cues.mkdir()
        with patch.object(sound, "CUES", cues):
            (cues / "library.json").write_text(json.dumps([dict(id=k, name="Tap", milliseconds=210)
                for k in ("click", "alias", "missing", "../wrong", "gong_x")]))
            choice = cues / "click.wav"
            choice.write_bytes(bytes(500))
            (cues / "alias.wav").symlink_to(choice)
            (cues / "gong_x.wav").write_bytes(bytes(500))
            (cues.parent / "wrong.wav").write_bytes(bytes(500))
            stars = self.bank / "stars.json"
            stars.write_text('["cue:click","cue:missing","cue:alias","cue:../wrong","cue:gong_x"]')
            for i in range(3):
                sound.play_random(time.monotonic(), str(i))
                command = self.player.call_args.args[0]
                self.assertEqual(command[0], "/usr/bin/afplay")
                self.assertEqual(command[-1], str(choice))
            self.assertIn("cue:click Tap", next(sound.recent_gongs()))
            stars.write_text('["cue:click","z:B"]')
            choice.unlink()
            sound.play_random(time.monotonic(), "last")
            self.assertEqual(self.player.call_args.args[0][-1], str(self.bank / "zB.wav"))

    def test_send_volume_applies_once_to_every_player_and_can_be_reset(self):
        choice = self.bank / ".send-volume.json"
        choice.write_text("100")
        self.bank.chmod(0o700)
        (self.bank / "SendPlayer").touch(mode=0o700)
        with (patch.object(sound, "AUDIO", self.bank),
              patch.object(Path, "is_socket", return_value=True),
              patch("fast_player.request", side_effect=["started", "unavailable"]) as request):
            sound.play_random(time.monotonic(), "warm")
            self.assertEqual(request.call_args.args[-1], 1)
            self.player.assert_not_called()
            choice.write_text("81")
            sound.play_random(time.monotonic(), "cold")
            command = self.player.call_args.args[0]
            self.assertEqual((command[7], command[12]), ("0.81", "0.81"))
        self.assertEqual([json.loads(x)["volume"] for x in self.history.read_text().splitlines()], [1, .81])
        for invalid in ("-1", "0", "101", "true", "75.5", "bad", "null"):
            choice.write_text(invalid)
            self.assertEqual(sound.send_volume(self.bank, .35), .35)
        choice.unlink()
        self.assertEqual(sound.send_volume(self.bank, .42), .42)

    def test_warm_player_falls_back_only_on_a_definite_miss(self):
        with (patch.object(sound, "AUDIO", self.bank),
              patch.object(Path, "is_socket", return_value=True),
              patch("fast_player.request", side_effect=["started","unknown","unavailable"]) as request):
            for index, expected in enumerate([0, 0, 1]):
                sound.play_random(time.monotonic(), str(index))
                self.assertEqual(self.player.call_count, expected)
            self.assertEqual(request.call_count, 3)
            self.assertEqual([json.loads(x)["status"] for x in self.history.read_text().splitlines()],
                             ["started","unknown","started"])

    def test_every_cold_send_is_one_launch_of_the_signed_player(self):
        # One launch either way, so a send can't ring twice or start a dip by itself.
        # — Claude Opus 5.6
        client = self.bank / 'SendPlayer'
        client.touch(mode=0o700)
        self.bank.chmod(0o700)
        with patch.object(sound, "AUDIO", self.bank):
            self.message()
            sound.play_for_submission(self.hook)
            self.player.assert_called_once()
            args = self.player.call_args.args[0]
            entry = json.loads(self.history.read_text().splitlines()[-1])
            self.assertEqual((entry["status"], entry["player"]), ("started", "cold"))
            self.assertEqual(args[:5], ["/bin/sh", "-c", sound.COLD, "gong-room", str(client)])
            self.assertEqual(args[5:10], [Path(args[-1]).name, str(entry["cents"]), "0.35", "", ""])
            self.assertEqual(args[10:15], ["/usr/bin/afplay", "-v", "0.35", "-q", "1"])
            self.assertEqual(self.player.call_args.kwargs["cwd"], self.bank)
            self.assertTrue(self.player.call_args.kwargs["start_new_session"])
            for change in (lambda: client.chmod(0o777), client.unlink):
                change()
                self.message()
                sound.play_for_submission(self.hook)
                self.assertEqual(self.player.call_args.args[0][0], "/usr/bin/afplay")
                self.assertEqual(json.loads(self.history.read_text().splitlines()[-1])["player"], "afplay")
            self.assertEqual(self.player.call_count, 3)

    def test_warm_player_is_never_joined_by_a_cold_one(self):
        (self.bank / 'SendPlayer').touch(mode=0o700)
        self.bank.chmod(0o700)
        with (patch.object(sound, "AUDIO", self.bank),
              patch.object(Path, "is_socket", return_value=True),
              patch("fast_player.request", side_effect=["started", "unknown", "unavailable"])):
            for expected in (0, 0, 1):
                self.message()
                sound.play_for_submission(self.hook)
                self.assertEqual(self.player.call_count, expected)

    def test_each_take_sets_its_own_maximum_on_warm_cold_and_fallback_players(self):
        shutil.copy(Path(sound.__file__).resolve().parents[1] / "assets/length.json", self.bank)
        track = json.loads(self.manifest.read_text())["tracks"][0]
        for hit, end in zip(track["strikes"], (4.1, 5.3)):
            hit["ringSeconds"] = end
            with wave.open(str(self.bank / (hit["file"] + ".wav")), "wb") as out:
                out.setparams((2, 2, 48000, 0, "NONE", ""))
                out.writeframes(bytes(4 * 48000 * 9))
        self.bank.chmod(0o700)
        player = self.bank / "SendPlayer"
        player.touch(mode=0o700)
        with (patch.object(sound, "AUDIO", self.bank),
              patch.object(sound, "choose_strike", side_effect=[(track, i, 0) for i in (0, 1, 0)]),
              patch.object(Path, "is_socket", return_value=True),
              patch("fast_player.request", side_effect=["started", "unavailable", "unavailable"]) as warm):
            for i in range(3):
                if i == 2:
                    player.unlink()
                prompt = "word " * (1000 + i)
                self.message(prompt)
                sound.play_for_submission(dict(self.hook, prompt=prompt))
        self.assertAlmostEqual(warm.call_args_list[0].kwargs["ring"][0], 4.1)
        cold, fallback = [call.args[0] for call in self.player.call_args_list]
        self.assertEqual(cold[8:10], ["5.300", "0.900"])
        self.assertEqual(fallback[4:8], ["--fade", "4.100", "0.900", "/usr/bin/afplay"])

    def test_message_length_reaches_whichever_player_rings(self):
        # Ethan asked for “long messages get long gong sounds”, so every player has to
        # follow it, and turning it off has to give back the old commands. — Claude Opus 5.6
        shutil.copy(Path(sound.__file__).resolve().parents[1] / "assets/length.json", self.bank)
        for path in self.bank.glob("*.wav"):
            with wave.open(str(path), "wb") as gong:
                gong.setparams((2, 2, 48000, 0, "NONE", ""))
                gong.writeframes(bytes(4 * 48000 * 8))
        (self.bank / "SendPlayer").touch(mode=0o700)
        self.bank.chmod(0o700)
        short, long = "private words", "private words " * 200
        with (patch.object(sound, "AUDIO", self.bank),
              patch.object(Path, "is_socket", return_value=True),
              patch("fast_player.request", side_effect=["started", "started", "unavailable", "unavailable"]) as warm):
            rings = []
            for prompt in (short, long):
                self.message(prompt)
                sound.play_for_submission(dict(self.hook, prompt=prompt))
                rings.append(warm.call_args.kwargs["ring"])
            self.player.assert_not_called()
            self.assertLess(rings[0][0], 2)
            self.assertGreater(rings[1][0], 6)
            self.message(short)
            sound.play_for_submission(dict(self.hook, prompt=short))
            command = self.player.call_args.args[0]
            seconds, fade = command[8:10]
            self.assertAlmostEqual(float(seconds), rings[0][0], delta=.2)
            self.assertEqual(command[10:17], [sys.executable, "-I", "-B", str(Path(sound.__file__).with_name(
                "message_length.py")), "--fade", seconds, fade])
            self.assertEqual(command[17], "/usr/bin/afplay")
            (self.bank / "length-choice.json").write_text('{"match": false}')
            self.message(long)
            sound.play_for_submission(dict(self.hook, prompt=long))
            self.assertIsNone(warm.call_args.kwargs["ring"])
            self.assertEqual(self.player.call_args.args[0][8:11], ["", "", "/usr/bin/afplay"])
        self.assertEqual(self.player.call_count, 2)
        entries = [json.loads(line) for line in self.history.read_text().splitlines()]
        self.assertEqual([entry.get("words") for entry in entries if entry["status"] == "started"], [2, 400, 2, None])
        self.assertEqual(json.loads((self.bank / ".send-lengths.json").read_text()), {"words": [2, 400, 2]})
        self.assertNotIn("private", self.history.read_text())

    def test_accepted_desktop_message_and_followup(self):
        self.message()
        sound.play_for_submission(self.hook)
        self.message()
        sound.play_for_submission(self.hook)
        self.assertEqual(self.player.call_count, 2)
        args = self.player.call_args.args[0]
        self.assertEqual(args[:6], ["/usr/bin/afplay", "-v", "0.35", "-q", "1", "-r"])
        self.assertTrue(Path(args[-1]).is_file())
        self.assertTrue(self.player.call_args.kwargs["start_new_session"])
        self.assertNotIn("private example", self.history.read_text())

    def test_agent_flow_mute_skips_every_player_and_never_replays_a_muted_send(self):
        stars = self.bank / "stars.json"
        stars.write_text('["x"]')
        self.mute.touch()
        self.message()
        with patch.object(sound, "play_random") as playback:
            sound.play_for_submission(self.hook)
            self.assertEqual(json.loads(self.history.read_text().splitlines()[-1])["status"], "muted")
            self.mute.unlink()
            sound.play_for_submission(self.hook)
            playback.assert_not_called()
            self.message()
            sound.play_for_submission(self.hook)
            playback.assert_called_once()
        self.assertEqual(stars.read_text(), '["x"]')
        self.player.assert_not_called()

    def test_agent_flow_picks_switch_silences_sends_without_muting_the_recorder(self):
        stars = self.bank / "stars.json"
        stars.write_text('["x"]')
        self.assertFalse(self.mute.exists())
        self.gongs.return_value = False
        self.message()
        with patch.object(sound, "play_random") as playback:
            sound.play_for_submission(self.hook)
            playback.assert_not_called()
            self.assertEqual([json.loads(line)["status"] for line in self.history.read_text().splitlines()],
                             ["accepted", "gongs-off"])
            self.gongs.return_value = True
            sound.play_for_submission(self.hook)  # Same send stays silent.
            playback.assert_not_called()
            self.message()
            sound.play_for_submission(self.hook)
            playback.assert_called_once()
        self.assertEqual(stars.read_text(), '["x"]')
        self.assertFalse(self.mute.exists())
        self.assertNotIn(self.prompt, self.history.read_text())
        self.player.assert_not_called()

    def test_independent_gong_never_replays_or_changes_recording_picks(self):
        mode = self.bank / sound.SEND_MODE_FILE
        self.gongs.return_value = False
        self.message()
        sound.play_for_submission(self.hook)
        mode.write_text('"on"')
        sound.play_for_submission(self.hook)
        self.player.assert_not_called()
        self.message()
        sound.play_for_submission(self.hook)
        self.player.assert_called_once()
        self.gongs.return_value = True
        mode.write_text('"off"')
        self.message()
        sound.play_for_submission(self.hook)
        self.player.assert_called_once()
        self.gongs.assert_called_once()
        mode.write_text('"follow"')
        self.message()
        sound.play_for_submission(self.hook)
        self.assertEqual(self.player.call_count, 2)
        self.assertEqual(self.gongs.call_count, 2)

    def test_unreadable_send_mode_never_enables_a_gong(self):
        mode = self.bank / sound.SEND_MODE_FILE
        for data in ('', 'true', '"ON"', '[]', '"on"' + ' ' * 80):
            mode.write_text(data)
            self.assertIsNone(sound.send_mode(self.bank))
            self.assertFalse(sound.send_gong_enabled(self.bank))
        mode.unlink()
        mode.symlink_to(self.bank / "missing")
        self.assertFalse(sound.send_gong_enabled(self.bank))
        self.gongs.assert_not_called()

    def test_quiet_and_speaker_mute_win_before_the_picks_switch(self):
        (self.bank / sound.SEND_MODE_FILE).write_text('"on"')
        self.mute.touch()
        self.message()
        sound.play_for_submission(self.hook)
        self.schedule.current_state.return_value.silences_completion_sound.return_value = True
        self.message()
        sound.play_for_submission(self.hook)
        self.gongs.assert_not_called()
        self.assertEqual([json.loads(line)["status"] for line in self.history.read_text().splitlines()],
                         ["accepted", "muted", "accepted", "quiet"])
        self.player.assert_not_called()

    def test_preference_timeout_stays_silent_and_does_not_retry_the_message(self):
        self.message()
        self.gongs.side_effect = subprocess.TimeoutExpired("defaults", 0.5)
        sound.play_for_submission(self.hook)
        self.gongs.side_effect = None
        sound.play_for_submission(self.hook)
        self.player.assert_not_called()
        self.assertIn('"TimeoutExpired"', self.history.read_text())

    def test_sends_ring_without_the_optional_quiet_hours_skill(self):
        # A new user has no quiet hours to respect. — Claude Opus 5.6
        with patch.object(sound, "quiet_hours", None):
            self.message()
            sound.play_for_submission(self.hook)
        self.player.assert_called_once()

    def test_live_stars_override_the_default_and_empty_means_silence(self):
        data = json.loads(self.manifest.read_bytes())
        data["defaults"] = ["x"]
        self.manifest.write_text(json.dumps(data))
        for stars, expected in [(None,"x"), (["z"],"z"), (["x","y"],"xy"), (["y"],"y")]:
            if stars is not None:
                (self.bank/"stars.json").write_text(json.dumps(stars))
            self.message()
            sound.play_for_submission(self.hook)
            self.assertIn(Path(self.player.call_args.args[0][-1]).name[0],expected)
        self.assertEqual(self.player.call_count, 4)
        for stars in ([], ["invalid-id"], "bad-data"):
            (self.bank/"stars.json").write_text(json.dumps(stars))
            self.message()
            sound.play_for_submission(self.hook)
        self.assertEqual(self.player.call_count, 4)
        self.assertIn("no-stars", self.history.read_text())

    def test_pitch_defaults_to_original_without_disabling_recorded_strikes(self):
        (self.bank / 'stars.json').write_text('["x"]')
        for raw in (None, 'false', '1', 'bad'):
            if raw is not None:
                (self.bank / sound.PITCH_FILE).write_text(raw)
            sound.play_random(time.monotonic(), str(uuid.uuid4()))
            self.assertEqual(float(self.player.call_args.args[0][-2]), 1)
        rows = [json.loads(row) for row in self.history.read_text().splitlines()]
        self.assertEqual([r['cents'] for r in rows], [0]*4)
        self.assertTrue(all(a['strike'] != b['strike'] for a, b in zip(rows, rows[1:])))

    def test_varies_gong_hit_and_pitch_even_with_concurrent_sends(self):
        (self.bank / sound.PITCH_FILE).write_text("true")
        def launch(_):
            sound.play_random(time.monotonic(), str(uuid.uuid4()))
        with ThreadPoolExecutor(5) as workers:
            list(workers.map(launch, range(80)))
        self.assertEqual(self.player.call_count, 80)
        previous = None
        last = {}
        history = [json.loads(line) for line in self.history.read_text().splitlines()]
        self.assertEqual(len(history), 80)
        for item, call in zip(history, self.player.call_args_list):
            key, strike, cents = item["gong"], item["strike"], item["cents"]
            self.assertNotEqual(key, previous)
            self.assertTrue(2 <= abs(cents) <= 13)
            if key in last:
                self.assertNotEqual(strike, last[key][0])
                self.assertGreaterEqual(abs(cents - last[key][1]), 6)
            args = call.args[0]
            self.assertAlmostEqual(float(args[-2]), 2**(cents/1200), places=7)
            self.assertEqual(Path(args[-1]).name, key+"AB"[strike]+".wav")
            previous = key
            last[key] = strike, cents

    def test_feedback_history_is_read_only_and_ignores_silent_events(self):
        self.assertEqual(list(sound.recent_gongs()), [])
        self.assertFalse(self.history.exists())
        data = json.loads(self.manifest.read_bytes())
        for track in data["tracks"]:
            track["name"] = "Tone " + track["id"]
        self.manifest.write_text(json.dumps(data))
        for key, strike, cents in [("x", 0, -4), ("y", 1, 7)]:
            sound.record("started", time.monotonic(), "private-id", gong=key, strike=strike, cents=cents)
        sound.record("quiet", time.monotonic())
        before = self.history.read_bytes()
        lines = list(sound.recent_gongs())
        self.assertEqual([line[21:] for line in lines], ["y Tone y  B  +7 cents", "x Tone x  A  -4 cents"])
        self.assertEqual(self.history.read_bytes(), before)
        self.player.assert_not_called()

    def test_ceiling_follows_the_strike_and_spacing_never_forces_an_upward_shift(self):
        track = dict(id="a", cents=13, strikes=[{"upCents": 0}, {"upCents": 5}])
        with patch.object(sound.random, "choice", side_effect=lambda items: items[-1]):
            for previous, expected in [(1, (0, -2)), (0, (1, 5))]:
                last = dict(gong="a", strike=previous, cents=-10)
                self.assertEqual(sound.choose_strike([track], [last], vary=True)[1:], expected)
            track["cents"] = 2
            last = dict(gong="a", strike=1, cents=-2)
            self.assertEqual(sound.choose_strike([track], [last], vary=True)[1:], (0, -2))

    def test_alias_of_bank_works_but_strikes_must_stay_inside(self):
        alias = self.bank.parent / "alias"
        alias.symlink_to(self.bank, target_is_directory=True)
        outside = self.bank.parent / "outside.wav"
        outside.touch()
        with patch.object(sound, "BANK", alias):
            sound.play_random(time.monotonic(), "inside")
            self.player.assert_called_once()
            for strike in self.bank.glob("*.wav"):
                strike.unlink()
                strike.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "Invalid send sound"):
                sound.play_random(time.monotonic(), "outside")
            self.player.assert_called_once()

    def test_missing_or_invalid_library_stays_silent(self):
        bad = dict(id='bad', cents=12, strikes=[dict(file='../outside')]*2)
        (self.bank.parent / 'outside.wav').touch()
        for data in (None, '{', '{"tracks":[],"volume":0.3}', json.dumps(dict(volume=.3, tracks=[bad]))):
            if data is None:
                self.manifest.unlink()
            else:
                self.manifest.write_text(data)
            self.message()
            sound.play_for_submission(self.hook)
        self.player.assert_not_called()

    def test_only_one_claim_across_concurrent_hooks(self):
        key = str(uuid.uuid4())
        with ThreadPoolExecutor(5) as workers:
            outcomes = list(workers.map(lambda _: sound.record("accepted", time.monotonic(), key), range(20)))
        self.assertEqual(sum(outcomes), 1)

    def test_no_feedback_for_unrecorded_blocked_replayed_or_unrelated_message(self):
        self.message()
        sound.play_for_submission(self.hook)
        self.message(prompt="wrong content")
        self.message(turn="different")
        self.message(session="different")
        self.message(kind="item_started")
        self.message(client="")
        with patch.object(sound.select, "kqueue") as watch:
            watch.return_value.control.return_value = []
            sound.play_for_submission(self.hook)
            sound.play_for_submission(dict(self.hook, prompt="blocked"))
        self.assertEqual(self.player.call_count, 1)

    def test_submit_before_write_and_split_text(self):
        with sound.closing(sound.select.kqueue()) as kernel, patch.object(sound.select, "kqueue") as watch:
            def publish(change, count, timeout):
                if count:
                    self.message()
                return kernel.control(change, count, timeout)
            watch.return_value.control.side_effect = publish
            sound.play_for_submission(self.hook)
        self.player.assert_called_once()

    def test_background_quiet_hours_and_completion_stay_silent(self):
        for trigger in ("automation_cron_scheduled", "app_tool_create_thread",
                        "app_tool_send_message", "realtime", "goal", None):
            self.start(trigger)
            self.message()
            sound.play_for_submission(self.hook)
        self.start(origin="codex_cli_rs")
        self.message()
        sound.play_for_submission(self.hook)
        self.start()
        self.message()
        sound.play_for_submission(dict(self.hook, hook_event_name="Stop"))
        self.schedule.current_state.return_value.silences_completion_sound.return_value = True
        sound.play_for_submission(self.hook)
        self.player.assert_not_called()
        self.assertIn('"quiet"', self.history.read_text())

    def test_real_followup_can_outlive_the_message_search_window(self):
        for trigger in ("app_tool_send_message", "composer"):
            self.start(trigger)
            with self.path.open("ab") as log:
                log.write(b'{"type":"response_item","payload":"' + b'x' * (16 * 1024 * 1024) + b'"}\n')
            other = "composer" if trigger != "composer" else "app_tool_send_message"
            self.append(dict(type="task_started", turn_id="unrelated",
                             turn_attribution=dict(turn_trigger=other)))
            self.message()
            sound.play_for_submission(self.hook)
            self.assertEqual(self.player.call_count, int(trigger == "composer"))

    def test_reuse_verifies_the_real_turn_start_and_recovers_after_a_rewrite(self):
        self.message()
        sound.play_for_submission(self.hook)
        self.message()
        with patch.object(sound, "matching_events", wraps=sound.matching_events) as scan:
            sound.play_for_submission(self.hook)
            self.assertEqual([call.args[1] for call in scan.call_args_list], [b'"UserMessage"'])
        self.assertEqual(self.player.call_count, 2)
        self.start("app_tool_send_message")
        self.message()
        sound.play_for_submission(self.hook)
        self.assertEqual(self.player.call_count, 2)
        self.start()
        data = self.path.read_bytes().replace(b'\n', b'\n{"type":"other"}\n', 1)
        self.path.write_bytes(data)
        self.message()
        sound.play_for_submission(self.hook)
        self.assertEqual(self.player.call_count, 3)

    def test_stale_or_incomplete_records_stay_silent(self):
        self.message(age=30)
        with self.path.open("a") as stream:
            stream.write('{"type":"event_msg","payload":{"item":{"type":"UserMessage"')
        with patch.object(sound.select, "kqueue") as watch:
            watch.return_value.control.return_value = []
            sound.play_for_submission(self.hook)
        self.path.unlink()
        sound.play_for_submission(self.hook)
        sound.play_for_submission(dict(self.hook, transcript_path=None))
        self.player.assert_not_called()

    def test_player_errors_do_not_break_submission(self):
        self.message()
        self.player.side_effect = OSError("no device")
        sound.play_for_submission(self.hook)
        self.assertIn('"OSError"', self.history.read_text())

    def test_history_is_private_and_bounded(self):
        for _ in range(249):
            sound.record("test", time.monotonic())
        self.assertLessEqual(len(self.history.read_text().splitlines()), 128)
        self.assertEqual(self.history.stat().st_mode & 0o077, 0)

    def start(self, trigger="composer", origin="Codex Desktop"):
        self.path.write_text(json.dumps(dict(type="session_meta", payload=dict(id="s", originator=origin)))+"\n")
        self.append(dict(type="task_started", turn_id="t", turn_attribution=dict(turn_trigger=trigger)))

    def message(self, prompt=None, client=None, turn="t", session="s", kind="item_completed", age=0):
        text = prompt or self.prompt
        content = [dict(type="text", text=text[:3]), dict(type="text", text=text[3:])]
        item = dict(type="UserMessage", client_id=str(uuid.uuid4()) if client is None else client, content=content)
        self.append(dict(type=kind, turn_id=turn, thread_id=session, item=item,
                         completed_at_ms=int((time.time()-age)*1000)))

    def append(self, payload):
        with self.path.open("a") as stream:
            stream.write(json.dumps(dict(type="event_msg", payload=payload))+"\n")


class ColdLauncherTests(unittest.TestCase):
    """Run the real launcher with stand-ins for both players. Neither makes a sound. — Claude Opus 5.6"""
    def test_afplay_takes_over_only_when_nothing_played(self):
        endings = [("exit 0", False), ("exit 1", False), ("kill -TERM $$", False),
                   ("exit 134", False), ("exit 137", False), ("kill -KILL $$", False), ("exit 64", True),
                   ("exit 69", True), ("not executable", True), (None, True)]
        for (ending, falls_back), ring in itertools.product(endings, ([], ["1.5", "0.6"])):
            with self.subTest(ending, ring=ring), tempfile.TemporaryDirectory(prefix="a $HOME 'b") as folder:
                log = Path(folder) / "log"
                client = Path(folder) / "SendPlayer"
                if ending:
                    client.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> log\n' + ending + "\n")
                    client.chmod(0o600 if ending == "not executable" else 0o700)
                subprocess.run(["/bin/sh", "-c", sound.COLD, "gong-room", str(client), "one gong.wav", "-7", "0.35",
                                *(ring or ["", ""]),
                                "/bin/sh", "-c", 'printf "%s\\n" fallback "$1" >> log', "", "a 'path'.wav"],
                               cwd=folder, stderr=subprocess.DEVNULL, timeout=10)
                lines = log.read_text().splitlines()
                tried = [] if ending in (None, "not executable") else ["--play", "one gong.wav", "-7", "0.35", *ring]
                self.assertEqual(lines, tried + (["fallback", "a 'path'.wav"] if falls_back else []))


class AgentFlowPreferenceTests(unittest.TestCase):
    def test_uses_only_the_shared_boolean_and_defaults_to_on_without_agent_flow(self):
        with patch.object(sound.subprocess, "run") as read:
            for code, value, enabled in [(0, b"0\n", False), (0, b"1\n", True), (1, b"", True)]:
                read.return_value = subprocess.CompletedProcess([], code, stdout=value)
                self.assertIs(sound.agent_flow_gongs_enabled(), enabled)
            self.assertEqual(read.call_args.args[0], ["/usr/bin/defaults", "read",
                             "com.ethansk.VoiceInkPlusPlus", "AgentFlowUsePicksAndGongs"])
            self.assertLessEqual(read.call_args.kwargs["timeout"], 1)

    def test_malformed_result_does_not_authorise_a_gong(self):
        for code, value in [(0, b"unexpected"), (-9, b"1")]:
            with patch.object(sound.subprocess, "run", return_value=subprocess.CompletedProcess([], code, stdout=value)):
                with self.assertRaises(ValueError):
                    sound.agent_flow_gongs_enabled()


class HookEntryTests(unittest.TestCase):
    """Run the real hook in a throwaway home, stopping before a send. — Claude Opus 5.6"""
    def test_quiet_hours_are_optional_but_a_broken_copy_stays_silent(self):
        for quiet_hours, expected in [(None, ""), ("", ""), ("import missing_module", "quiet-hours-unavailable")]:
            with self.subTest(quiet_hours=quiet_hours), tempfile.TemporaryDirectory() as home:
                hooks = Path(home) / ".codex/hooks"
                hooks.mkdir(parents=True)
                if quiet_hours is not None:
                    folder = Path(home) / ".codex/skills/speak-action-reminder/scripts"
                    folder.mkdir(parents=True)
                    (folder / "quiet_hours.py").write_text(quiet_hours)
                result = subprocess.run([sys.executable, "-I", "-B", sound.__file__], input="{}", text=True,
                                        capture_output=True, env={"HOME": home}, timeout=20)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                history = hooks / "send-sound-history.jsonl"
                self.assertEqual(history.exists(), bool(expected))
                if expected:
                    self.assertIn(expected, history.read_text())
