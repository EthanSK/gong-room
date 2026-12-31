"""Codex calls this asynchronous UserPromptSubmit hook for a send sound.

Ethan's "genuinely sent" means the desktop chat recorded the outgoing message.
The hook can start before that happens. Wait for the matching completed user
item, never for a mouse click or a model reply. — GPT-6.3 Astra
"""
from __future__ import annotations
from contextlib import closing, contextmanager
from importlib import import_module
import fcntl
import json
import mmap
import os
from pathlib import Path
import random
import select
import subprocess
import sys
import time
from uuid import UUID

HERE = Path.home() / ".codex/hooks"
BANK = Path(__file__).resolve().parents[1] / "assets"
AUDIO = HERE / "send-gongs"
PITCH_FILE = ".send-pitch.json"
MATCH_GONG_PITCH = ".match-gong-pitch.json"
MATCHED_SUFFIX = ".pitch-v1.wav"
SEND_MODE_FILE = ".send-mode.json"
SEND_MODES = ("follow", "on", "off")
HISTORY = HERE / "send-sound-history.jsonl"
AGENT_FLOW_MUTE = Path.home() / "Library/Application Support/AgentFlow/.sound-effects-muted"
CUES = AGENT_FLOW_MUTE.parent / "Recording Sounds"
DESKTOP_SENDS = {"composer", "queue", "side_chat", "queued_side_chat", "edit_user_message",
                 "notification_reply", "avatar_quick_chat", "avatar_follow_up"}
# Quiet hours are optional. Agent Flow's sound choices apply either way. — GPT-6.3 Astra
QUIET_HOURS = HERE.parent / "skills/speak-action-reminder/scripts"
quiet_hours = None


def play_for_submission(event: dict) -> None:
    """Stay silent outside desktop sends and never write prompt text to disk. — GPT-6.3 Astra"""
    if event.get("hook_event_name") != "UserPromptSubmit" or not event.get("transcript_path"):
        return
    started = time.monotonic()
    try:
        with Path(event["transcript_path"]).open("rb") as transcript:
            header = json.loads(transcript.readline())["payload"]
            if header.get("originator") != "Codex Desktop" or header.get("id") != event["session_id"]:
                return
            message_id = claim_recorded_message(transcript, event)
        if not message_id:
            return
        if quiet_hours and quiet_hours.current_state().silences_completion_sound():
            record("quiet", started, message_id)
            return
        # Agent Flow’s speaker button mutes automatic effects, including the
        # Codex send gong, without editing the starred rotation. — GPT-6.3 Astra
        if AGENT_FLOW_MUTE.exists():
            record("muted", started, message_id)
            return
        # Claim first so switching gongs back on never replays a silent send.
        # This also skips every player and its optional Spotify dip. — GPT-6.3 Astra
        if not send_gong_enabled(audio_directory(BANK)):
            record("gongs-off", started, message_id)
            return
        play_random(started, message_id, event["prompt"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        record(type(error).__name__, started)


def send_gong_enabled(audio: Path) -> bool:
    """“Gong mode” can be on for Codex while Agent Flow keeps normal recording cues. — GPT-6.3 Astra"""
    mode = send_mode(audio)
    return agent_flow_gongs_enabled() if mode == "follow" else mode == "on"


def send_mode(audio: Path) -> str | None:
    """Keep the old shared switch until a choice is made. An unreadable choice stays silent. — GPT-6.3 Astra"""
    path = audio / SEND_MODE_FILE
    try:
        if path.is_symlink() or path.stat().st_size > 64 or not path.is_file():
            return None
        mode = json.loads(path.read_bytes())
        return mode if mode in SEND_MODES else None
    except FileNotFoundError:
        return "follow"
    except (ValueError, OSError):
        return None


def agent_flow_gongs_enabled() -> bool:
    """Read Agent Flow’s “Use picks and gongs” each send, even when the app is closed. — GPT-6.3 Astra"""
    # Follow the current macOS preference directly, never a cached copy.
    # An absent key (including standalone Gong Room) defaults to on, like Agent Flow.
    result = subprocess.run(
        ["/usr/bin/defaults", "read", "com.ethansk.VoiceInkPlusPlus", "AgentFlowUsePicksAndGongs"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=0.5,
    )
    if result.returncode == 1:
        return True
    if result.returncode != 0 or result.stdout.strip() not in (b"0", b"1"):
        raise ValueError("Unreadable Agent Flow sound preference")
    return result.stdout.strip() == b"1"


def vary_pitch(audio: Path) -> bool:
    """“Vary pitch” is opt-in. The A/B recordings are independent. — GPT-6.3 Astra"""
    setting = audio / PITCH_FILE
    try:
        return (not setting.is_symlink() and setting.is_file() and setting.stat().st_size <= 64
                and json.loads(setting.read_bytes()) is True)
    except (OSError, ValueError):
        return False


def matched_gong(original: Path) -> Path:
    """Agent Flow prepares the measured version. A missing switch defaults to on.
    Never reuse a render from before a loudness change, or follow a link.
    """
    setting = original.parent / MATCH_GONG_PITCH
    tuned = original.with_suffix(MATCHED_SUFFIX)
    try:
        if not tuned.is_file() or tuned.is_symlink() or original.is_symlink() or setting.is_symlink():
            return original
        if setting.exists() and (not setting.is_file() or setting.stat().st_size > 64
                                 or json.loads(setting.read_bytes()) is not True):
            return original
        source, result = original.stat(), tuned.stat()
        if (44 < source.st_size == result.st_size and result.st_mtime_ns >= source.st_mtime_ns):
            with tuned.open("rb") as stream:
                header = stream.read(44)
            if (header[:4] == b"RIFF" and header[8:16] == b"WAVEfmt " and header[36:40] == b"data"
                    and int.from_bytes(header[40:44], "little") == source.st_size - 44):
                return tuned
    except (OSError, ValueError):
        pass
    return original


def send_volume(audio: Path, default: float) -> float:
    """Make every matched strike audible over music without changing previews or recording cues. — GPT-6.3 Astra"""
    setting = audio / ".send-volume.json"
    try:
        if setting.is_file() and not setting.is_symlink() and setting.stat().st_size <= 64:
            percent = json.loads(setting.read_bytes())
            if type(percent) is int and 1 <= percent <= 100:
                return percent / 100
    except (OSError, ValueError):
        pass
    return default


def play_random(started: float, message_id: str, prompt: str = "") -> None:
    """Start one gong and let its long tail outlive the submit hook. — GPT-6.3 Astra"""
    rotation = json.loads((BANK / "rotation.json").read_bytes())
    tracks = selected_tracks(rotation, BANK)
    if not tracks:
        record("no-stars", started, message_id)
        return
    audio = audio_directory(BANK)
    volume = send_volume(audio, float(rotation["volume"]))
    if not 0 < volume <= 1:
        raise ValueError("Invalid send volume")
    with locked_history() as (log, lines):
        # Hold the lock only through launch so concurrent sends can't repeat a gong.
        gong, strike, cents = choose_strike(tracks, list(recent_starts(lines)), vary=vary_pitch(audio))
        hit = gong["strikes"][strike]
        stem = hit["file"]
        cue = gong["id"].startswith("cue:")
        source = CUES if cue else audio
        path = source / (stem + ".wav")
        # macOS can expose the same folder as /var and /private/var. Resolve
        # both sides while still rejecting files outside the sound bank.
        if path.resolve().parent != source.resolve() or not path.is_file() or (cue and path.is_symlink()):
            raise ValueError("Invalid send sound")
        if not cue:
            matched = matched_gong(path)
            if matched != path:
                path, cents = matched, 0
        command = ["/usr/bin/afplay", "-v", str(volume), "-q", "1",
                   "-r", f"{2**(cents / 1200):.8f}", str(path)]
        # “Long messages get long gong sounds.” Choosing the gong comes first, so a long
        # message never narrows the starred set. — Claude Opus 5.6
        lengths = sibling("message_length")
        words = lengths.authored_words(prompt) if lengths else None
        ring = lengths.ring(words, path, BANK, audio, hit.get("ringSeconds")) if lengths and not cue else None
        details = {}
        if ring:
            seconds, fade = (f"{n:.3f}" for n in ring)
            details = dict(words=words, seconds=float(seconds))
            command = [sys.executable, "-I", "-B", lengths.__file__, "--fade", seconds, fade, *command]
        launch_ms = round((time.monotonic() - started) * 1000)
        # Reuse the local player if the picker is running. Never double a
        # gong when the player accepted it but the reply got lost. — GPT-6.3 Astra
        status, player, client = "unavailable", "warm", None
        fast_player = sibling("fast_player") if audio == AUDIO and not cue else None
        if fast_player:
            try:
                if (audio / ".player.sock").is_socket():
                    status = fast_player.request(audio, path, cents, volume, ring=ring)
                if status == "unavailable":
                    client = fast_player.installed_player(audio)
            except OSError:
                pass
        # The player that makes the sound asks for its own dip, at its first audible
        # sample. This hook never does, because a launch isn't a sound. — Claude Opus 5.6
        if status == "unavailable":
            player = "cold" if client else "afplay"
            if client:
                command = ["/bin/sh", "-c", COLD, "gong-room", str(client), path.name, str(cents), str(volume),
                           *((seconds, fade) if ring else ("", "")), *command]
            subprocess.Popen(command, cwd=audio, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
            status = "started"
        append_record(log, status, started, message_id, player=player, launch_ms=launch_ms,
                      gong=gong["id"], strike=strike, cents=cents, volume=volume, **details)
        if lengths:
            lengths.remember(words, BANK, audio)


# Exit 69 means the player couldn't start, 64 is an older build and 126/127
# mean launch failed. Never retry a crash, abort or kill. Audio may already
# have started, and “double playing” is worse than skipping the fallback.
# — Claude Opus 5.6, GPT-6.3 Astra
COLD = """"$1" --play "$2" "$3" "$4" ${5:+"$5" "$6"}
case $? in 64|69|126|127) shift 6; exec "$@";; esac"""


def sibling(name: str):
    """An optional module sits beside the real file, not the hook's link. — Claude Opus 5.6"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        return import_module(name)
    except ImportError:
        return None
    finally:
        sys.path.pop(0)


def audio_directory(bank: Path) -> Path:
    """Installed WAVs are rebuildable. Isolated tests own their own directory. — GPT-6.3 Astra"""
    return AUDIO if bank == Path(__file__).resolve().parents[1] / "assets" else bank


def selected_tracks(rotation: dict, bank: Path) -> list:
    """Use the existing set until the first star. Clearing the last star silences sends. — GPT-6.3 Astra"""
    stars = read_stars(bank)
    allowed = rotation.get("defaults") if stars is None else stars
    if allowed is None:
        return rotation["tracks"]
    keys = set(allowed)
    tracks = []
    for track in rotation["tracks"]:
        key = track["id"]
        hits = [i for i, suffix in enumerate((":A", ":B")) if key + suffix in keys]
        if key in keys or len(hits) == 2:
            tracks.append(track)
        elif hits:
            tracks.append(dict(track, selectedStrike=hits[0]))
    if any(key.startswith("cue:") for key in keys):
        tracks.extend(recording_cues(keys))
    return tracks


def recording_cues(keys: set[str]):
    """Use only installed Agent Flow sounds. A missing cue must not silence other picks. — GPT-6.3 Astra"""
    catalog = CUES / "library.json"
    try:
        if catalog.is_symlink() or not catalog.is_file() or catalog.stat().st_size > 4_194_304:
            return
        clips = json.loads(catalog.read_bytes())
    except (ValueError, OSError):
        return
    if not isinstance(clips, list):
        return
    seen = set()
    for clip in clips:
        if not isinstance(clip, dict):
            continue
        key, duration = clip.get("id"), clip.get("milliseconds")
        if (not isinstance(key, str) or "cue:" + key not in keys or key in seen
                or not 1 <= len(key) <= 96 or key.startswith("gong_") or not key.isascii()
                or not all(c.isalnum() or c in "-_" for c in key)
                or type(duration) is not int or not 1 <= duration <= 3000):
            continue
        path = CUES / (key + ".wav")
        try:
            if path.is_symlink() or not path.is_file() or not 44 <= path.stat().st_size <= 4_194_304:
                continue
        except OSError:
            continue
        seen.add(key)
        yield dict(id="cue:" + key, name=clip.get("name", key), cents=25,
                   selectedStrike=0, strikes=[dict(file=key)])


def read_stars(bank: Path) -> list[str] | None:
    """Read the same local selection the Gong Room edits, even after its tab closes. — GPT-6.3 Astra"""
    try:
        ids = json.loads((bank / "stars.json").read_bytes())
    except FileNotFoundError:
        return None
    if not isinstance(ids, list) or not all(isinstance(key, str) for key in ids):
        raise ValueError("Invalid star list")
    return ids


def recent_starts(lines):
    """“The one just before” means a playback, excluding silent or failed attempts. — GPT-6.3 Astra"""
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if (isinstance(entry, dict) and entry.get("status") == "started"
                and isinstance(entry.get("gong"), str) and entry.get("strike") in (0, 1)
                and type(entry.get("cents")) is int):
            yield entry


def recent_gongs():
    """Read the private hook log without claiming a send, trimming it or showing message IDs."""
    if not HISTORY.exists():
        return
    names = {t["id"]: t.get("name", "") for t in json.loads((BANK / "rotation.json").read_bytes())["tracks"]}
    with HISTORY.open() as log:
        fcntl.flock(log, fcntl.LOCK_SH)
        lines = log.readlines()
    cues = None
    for entry in recent_starts(lines):
        key = entry["gong"]
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry["at"]))
        if key.startswith("cue:") and cues is None:
            keys = {item["gong"] for item in recent_starts(lines)}
            cues = {t["id"]: t["name"] for t in recording_cues(keys)}
            names.update(cues)
        take = "" if key.startswith("cue:") else "  " + "AB"[entry["strike"]]
        yield f'{stamp}  {key} {names.get(key, "")}{take}  {entry["cents"]:+d} cents'


def choose_strike(tracks: list, recent: list, *, vary: bool = False) -> tuple[dict, int, int]:
    """Alternate strikes and only retune when requested. — GPT-6.3 Astra"""
    if not tracks:
        raise ValueError("No send sounds")
    previous = recent[0]["gong"] if recent else None
    gong = random.choice([t for t in tracks if t["id"] != previous] or tracks)
    last = next((r for r in recent if r["gong"] == gong["id"]), None)
    strike = gong.get("selectedStrike")
    if strike is None:
        strike = 1 - last["strike"] if last else random.randrange(2)
    limit = gong["cents"]
    count = 1 if gong["id"].startswith("cue:") else 2
    if not 2 <= limit <= 30 or len(gong["strikes"]) != count or strike not in range(count):
        raise ValueError("Invalid send variations")
    # Preserve the measured ceiling even when the other strike just used a
    # nearby pitch. Relax the spacing first, never raise a high ring. — GPT-6.3 Astra
    upper = gong["strikes"][strike].get("upCents", limit)
    if type(upper) is not int or not 0 <= upper <= limit:
        raise ValueError("Invalid upper pitch limit")
    if not vary:
        return gong, strike, 0
    offsets = [c for c in range(-limit, upper + 1) if abs(c) >= 2]
    spaced = [c for c in offsets if not last or abs(c - last["cents"]) >= min(6, limit / 2)]
    return gong, strike, random.choice(spaced or offsets)


def claim_recorded_message(transcript, event: dict) -> str | None:
    """Observe file writes only while this submit is pending. Never slow down Codex. — GPT-6.3 Astra"""
    started = time.monotonic()
    with closing(select.kqueue()) as changes:
        watch = select.kevent(transcript.fileno(), filter=select.KQ_FILTER_VNODE,
                              flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                              fflags=select.KQ_NOTE_WRITE | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME)
        changes.control([watch], 0, 0)
        while True:
            with mmap.mmap(transcript.fileno(), 0, access=mmap.ACCESS_READ) as data:
                lower = max(0, len(data) - 16 * 1024 * 1024)
                for _, entry in matching_events(data, b'"UserMessage"', lower):
                    if entry.get("thread_id") != event["session_id"] or entry.get("turn_id") != event["turn_id"]:
                        continue
                    item = entry.get("item", {})
                    if entry.get("type") != "item_completed" or item.get("type") != "UserMessage":
                        continue
                    # A blocked repeat must never borrow an older send's confirmation. — GPT-6.3 Astra
                    if entry.get("completed_at_ms", 0) < (time.time() - 5) * 1000:
                        break
                    if not item.get("client_id") or not matches_prompt(item, event["prompt"]):
                        continue
                    offset = desktop_start(data, event["turn_id"])
                    if offset is None:
                        record("other-trigger", started)
                        return None
                    message_id = str(UUID(item["client_id"]))
                    if record("accepted", started, message_id, turn_start=offset):
                        return message_id
            remaining = 2 - (time.monotonic() - started)
            if remaining <= 0 or not changes.control(None, 1, remaining):
                record("no-new-message", started)
                return None


def matches_prompt(item: dict, prompt: str) -> bool:
    """Compare in memory. A typed follow-up can share its predecessor's turn ID. — GPT-6.3 Astra"""
    texts = [part["text"] for part in item["content"] if part.get("type") == "text"]
    return prompt == "".join(texts)


def desktop_start(data: mmap.mmap, turn_id: str) -> int | None:
    """Exclude automated turns, background agent handoffs and Voice transcriptions. — GPT-6.3 Astra"""
    # Recheck the actual event at a previous send's byte offset. A stale
    # hint (including one from a different chat) can't authorize a sound.
    with locked_history() as (_, lines):
        hints = lines[-32:]
    for line in reversed(hints):
        if '"turn_start"' not in line:
            continue
        try:
            offset = json.loads(line)["turn_start"]
            if type(offset) is not int or not 0 < offset < len(data) or data[offset - 1] != 10:
                continue
            end = data.find(b"\n", offset, offset + 65536)
            if end < 0 or data.find(b'"task_started"', offset, end) < 0:
                continue
            row = json.loads(data[offset:end])
            entry = row["payload"]
            if (row["type"] == "event_msg" and entry["type"] == "task_started"
                    and entry["turn_id"] == turn_id):
                return offset if entry["turn_attribution"]["turn_trigger"] in DESKTOP_SENDS else None
        except (ValueError, KeyError, TypeError):
            continue
    # A fresh follow-up can share a turn that started many megabytes ago.
    # Search backwards to its exact start, even across other tasks. Only
    # the new message itself has to be near the end. — GPT-6.3 Astra
    for offset, entry in matching_events(data, b'"task_started"', 0):
        if entry.get("type") == "task_started" and entry.get("turn_id") == turn_id:
            return offset if entry.get("turn_attribution", {}).get("turn_trigger") in DESKTOP_SENDS else None
    return None


def matching_events(data: mmap.mmap, marker: bytes, lower: int):
    """Decode only matching, complete records, newest first. — GPT-6.3 Astra"""
    end = len(data)
    while (pos := data.rfind(marker, lower, end)) >= 0:
        start = data.rfind(b"\n", lower, pos) + 1
        finish = data.find(b"\n", pos, end)
        end = start
        if start == 0:
            return
        if finish >= 0:
            row = json.loads(data[start:finish])
            if row.get("type") == "event_msg":
                yield start, row["payload"]


def record(status: str, started: float, message_id: str = "", **details) -> bool:
    """Keep a small local history and claim each desktop message once across concurrent hooks. — GPT-6.3 Astra"""
    with locked_history() as (log, lines):
        if status == "accepted" and any(message_id in line for line in lines):
            return False
        append_record(log, status, started, message_id, **details)
        return True


@contextmanager
def locked_history():
    with open(HISTORY, "a+", opener=lambda path, flags: os.open(path, flags, 0o600)) as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        log.seek(0)
        lines = log.readlines()
        if len(lines) >= 128:
            log.seek(0)
            log.truncate()
            lines = lines[-96:]
            log.writelines(lines)
        yield log, lines


def append_record(log, status: str, started: float, message_id: str, **details):
    log.write(json.dumps(dict(at=int(time.time()), status=status, message=message_id,
                              elapsed_ms=round((time.monotonic()-started)*1000), **details))+"\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--recent"]:
        for line in recent_gongs():
            print(line)
        sys.exit(0)
    try:
        # Someone who set quiet hours keeps them. If their copy is broken, stay silent
        # rather than ring in the middle of the night. — Claude Opus 5.6
        if QUIET_HOURS.is_dir():
            sys.path.insert(0, str(QUIET_HOURS))
            import quiet_hours
        play_for_submission(json.load(sys.stdin))
    except ImportError:
        record("quiet-hours-unavailable", time.monotonic())
    except (OSError, ValueError, TypeError, AttributeError):
        pass  # A failed optional cue must never affect a send. — GPT-6.3 Astra
