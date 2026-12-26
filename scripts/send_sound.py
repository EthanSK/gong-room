"""Codex calls this asynchronous UserPromptSubmit hook for a subtle send sound.

Ethan's "genuinely sent" means the desktop chat recorded the outgoing message.
The hook can start before that happens. Wait for the matching completed user
item, never for a mouse click or a model reply. — GPT-6.3 Astra
"""
from __future__ import annotations
from contextlib import closing, contextmanager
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
HISTORY = HERE / "send-sound-history.jsonl"
DESKTOP_SENDS = {"composer", "queue", "side_chat", "queued_side_chat", "edit_user_message",
                 "notification_reply", "avatar_quick_chat", "avatar_follow_up"}
# Quiet hours come from a separate, optional skill. None means it isn't installed, so
# every send rings. — Claude Opus 5.6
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
        play_random(started, message_id)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        record(type(error).__name__, started)


def play_random(started: float, message_id: str) -> None:
    """Start one gong and let its long tail outlive the submit hook. — GPT-6.3 Astra"""
    rotation = json.loads((BANK / "rotation.json").read_bytes())
    tracks = selected_tracks(rotation, BANK)
    if not tracks:
        record("no-stars", started, message_id)
        return
    volume = float(rotation["volume"])
    if not 0 < volume <= 1:
        raise ValueError("Invalid send volume")
    with locked_history() as (log, lines):
        # Hold the lock only through launch so concurrent sends can't repeat a gong.
        recent = []
        for line in reversed(lines):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("status") == "started" and entry.get("gong"):
                recent.append(entry)
        gong, strike, cents = choose_strike(tracks, recent)
        stem = gong["strikes"][strike]["file"]
        audio = audio_directory(BANK)
        path = audio / (stem + ".wav")
        # macOS can expose the same folder as /var and /private/var. Resolve
        # both sides while still rejecting files outside the sound bank.
        if path.resolve().parent != audio.resolve() or not path.is_file():
            raise ValueError("Invalid send sound")
        command = ["/usr/bin/afplay", "-v", str(volume), "-q", "1",
                   "-r", f"{2**(cents / 1200):.8f}", str(path)]
        launch_ms = round((time.monotonic() - started) * 1000)
        # Reuse the local player if the picker is running. Never double a
        # gong when the player accepted it but the reply got lost. — GPT-6.3 Astra
        status = "unavailable"
        if audio == AUDIO and (audio / ".player.sock").is_socket():
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            try:
                import fast_player
                status = fast_player.request(audio, path, cents, volume)
            except (ImportError, OSError):
                pass
            finally:
                sys.path.pop(0)
        player = "warm"
        if status == "unavailable":
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
            status, player = "started", "afplay"
        append_record(log, status, started, message_id, player=player, launch_ms=launch_ms,
                      gong=gong["id"], strike=strike, cents=cents)
    # The warm player notifies the host itself on AVAudioPlayer.play(). For
    # afplay, a successful launch is the only signal available to the hook.
    if player == "afplay" and audio == AUDIO and volume > 0:
        dip_after_launch(audio)


def dip_after_launch(audio: Path) -> None:
    """Optional signed client. A missing host or helper never changes the send result."""
    try:
        if not (Path.home() / "Library/Application Support/LumaBeat/playback.sock").is_socket():
            return
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from fast_player import installed_player
            client = installed_player(audio)
        finally:
            sys.path.pop(0)
        if client is None:
            return
        subprocess.Popen([str(client), "--afplay-started"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                         start_new_session=True)
    except (ImportError, OSError, subprocess.SubprocessError):
        pass


def audio_directory(bank: Path) -> Path:
    """Installed WAVs are rebuildable. Isolated tests own their own directory. — GPT-6.3 Astra"""
    return AUDIO if bank == Path(__file__).resolve().parents[1] / "assets" else bank


def selected_tracks(rotation: dict, bank: Path) -> list:
    """Use the existing set until the first star. Clearing the last star silences sends. — GPT-6.3 Astra"""
    stars = read_stars(bank)
    allowed = rotation.get("defaults") if stars is None else stars
    return [track for track in rotation["tracks"] if allowed is None or track["id"] in allowed]


def read_stars(bank: Path) -> list[str] | None:
    """Read the same local selection the Gong Room edits, even after its tab closes. — GPT-6.3 Astra"""
    try:
        ids = json.loads((bank / "stars.json").read_bytes())
    except FileNotFoundError:
        return None
    if not isinstance(ids, list) or not all(isinstance(key, str) for key in ids):
        raise ValueError("Invalid star list")
    return ids


def choose_strike(tracks: list, recent: list) -> tuple[dict, int, int]:
    """Vary the hit and pitch each time a particular gong comes around. — GPT-6.3 Astra"""
    if not tracks:
        raise ValueError("No send sounds")
    previous = recent[0]["gong"] if recent else None
    gong = random.choice([t for t in tracks if t["id"] != previous] or tracks)
    last = next((r for r in recent if r["gong"] == gong["id"]), None)
    strike = 1 - last["strike"] if last else random.randrange(2)
    limit = gong["cents"]
    if not 2 <= limit <= 30 or len(gong["strikes"]) != 2:
        raise ValueError("Invalid send variations")
    offsets = [c for c in range(-limit, limit + 1)
               if abs(c) >= 2 and (not last or abs(c - last["cents"]) >= min(6, limit / 2))]
    return gong, strike, random.choice(offsets)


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
