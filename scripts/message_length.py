"""Ring a send gong for longer when the message is longer.

Ethan asked for sounds based on "all my past messages", so "long messages get long gong
sounds". A message is ranked against the last 2,000 you sent, from 0 for the shortest to
1 for the longest. Ranking copes with one enormous message, which would flatten every other
gong if raw word counts set the length.

- Only word counts are ever saved, in a private file beside the unpacked sounds.
- assets/length.json holds every number. Agent Flow reads the same file, so never copy one
  into code. Agent Flow ranks recordings by their seconds, because its saved word counts
  include attached context.
- A gong is only ever shortened. Use the end of this strike's audible decay
  when the meter found a long faint tail. Previews still use the original.

What the numbers in length.json do:
- history: how many recent messages to compare with. recent: how many recordings Agent Flow
  uses to guess the next one when it starts.
- gong: the shortest ring in seconds, or that share of a gong too short for it.
- cue: how far Agent Flow may shorten or lengthen a short sound, and the longest in seconds.
- fade: how much of a shortened ring fades out.
- starting: general guesses, mixed in with your own so the first few messages still vary.

    python3 scripts/message_length.py              Show what is saved
    python3 scripts/message_length.py --calibrate  Count your past Codex messages again
    python3 scripts/message_length.py --off        Ring every gong in full (--on to undo)

- Claude Opus 5.6
"""
from __future__ import annotations
from array import array
from contextlib import closing
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile
import wave

ASSETS = Path(__file__).resolve().parents[1] / "assets"
COUNTS = ".send-lengths.json"
CHOICE = "length-choice.json"


def ring(words: int | None, sound: Path, bank: Path, audio: Path,
         ring_end: float | None = None) -> tuple[float, float] | None:
    """Seconds to play and how many of those fade out. None plays the whole gong."""
    if words is None or not is_on(bank):
        return None
    try:
        with wave.open(str(sound)) as file:
            natural = file.getnframes() / file.getframerate()
        policy = load_policy(bank)
        place = rank(words, load_counts(audio), policy["starting"]["words"])
        return gong_length(policy, place, natural, ring_end)
    except (OSError, EOFError, ValueError, KeyError, TypeError, ArithmeticError, wave.Error):
        return None  # A damaged setting should cost you the length, not the gong. - Claude Opus 5.6


def gong_length(policy: dict, place: float, natural: float,
                ring_end: float | None = None) -> tuple[float, float] | None:
    """Equal steps in rank sound like equal steps in length, so multiply rather than add.

    Scale the whole range to the measured ending instead of capping the result.
    Otherwise the longest messages would all get the same ring. — GPT-6.3 Astra
    """
    longest = ring_end if type(ring_end) in (float, int) and 0 < ring_end < natural else natural
    shortest = min(policy["gong"]["shortest"], policy["gong"]["share"] * longest)
    seconds = shortest * (longest / shortest) ** place
    # At the top of the range keep the body of the strike intact. Give a
    # trimmed ending the same gentle release as the shortest ring. Using
    # longest - seconds alone would skip the fade and play the full WAV.
    fade = min(policy["fade"] * seconds, natural - seconds)
    if longest < natural:
        fade = min(fade, (longest - seconds) + policy["fade"] * shortest)
    return (seconds, fade) if fade > .02 else None


def rank(value: float, counts: list, starting: list) -> float:
    """Where a message falls among recent ones. The starting guesses matter less with each send."""
    known = [*starting, *counts]
    return (sum(n < value for n in known) + sum(n == value for n in known) / 2) / len(known)


def authored_words(prompt: str) -> int | None:
    """Count what the person wrote. None means they didn't write this message.

    Codex puts open tabs, files and selected text above "My request". Agent Flow adds a link
    to the full prompt, and older versions pasted the captured context too. Counting any of
    that would make a three-word message sound enormous. - Claude Opus 5.6
    """
    text = prompt.strip()
    if text.startswith(MACHINE):
        return None
    if text.startswith("<send_user_message_question_reply>"):
        return sum(count(reply.get("answer", "")) for reply in embedded_list(text))
    notes = 0
    if text.startswith("# Response annotations"):
        notes = sum(count(note.get("annotation", "")) for note in embedded_list(text))
    heading = None
    for heading in REQUEST.finditer(text):
        pass
    if heading:
        text = text[heading.end():]
    # Someone else's speech can sit inside a selection, so drop what was captured first.
    text = CAPTURED.sub(" ", text)
    spoken = AUTHORED.findall(text)
    text = " ".join(part for _, part in spoken) if spoken else CONTEXT.sub(" ", text)
    return notes + count(text)


# Automations, other agents and Voice handoffs.
MACHINE = ("<heartbeat", "<codex_delegation", "<realtime_delegation", "<channel ", "[BRIDGE-")
REQUEST = re.compile(r"(?m)^## My request(?: for Codex)?:[ \t]*$")
AUTHORED = re.compile(r"(?s)<(speech|speech_segment|typed_text)\b[^>]*>(.*?)</\1>")
CAPTURED = re.compile(r"(?s)<(codex_selection|app_selection|potential_tts)\b[^>]*>.*?</\1>")
CONTEXT = re.compile(
    r"<[a-z_/][^<>]*>"                                                           # markers and screenshots
    r"|(?m:^Read the \[full prompt\]\([^)\n]*\)[^\n]*$)"                         # Agent Flow's last line
    r"|\[(?:full prompt|↗)\]\([^)\n]*\)"
    r"|\\[a-zA-Z]+|\\[()]|\#[0-9a-fA-F]{6}\b")                                   # colouring


def count(text: str) -> int:
    return sum(any(c.isalnum() for c in word) for word in text.split())


def embedded_list(text: str) -> list:
    """Codex wraps question replies and annotations in tags around a JSON list."""
    start = text.find("[{")
    if start < 0:
        return []
    try:
        found, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return []
    return [item for item in found if isinstance(item, dict)]


def is_on(bank: Path) -> bool:
    """One switch for both apps, kept beside the stars they already share. On until turned off."""
    try:
        return json.loads((bank / CHOICE).read_bytes())["match"] is not False
    except (OSError, ValueError, KeyError, TypeError):
        return True


def set_on(bank: Path, value: bool) -> None:
    if type(value) is not bool:
        raise ValueError("Choose on or off")
    save(bank / CHOICE, {"match": value})


def load_policy(bank: Path) -> dict:
    return json.loads((bank / "length.json").read_bytes())


def load_counts(audio: Path) -> list:
    """An unreadable file only loses the personal part. The gong still rings."""
    try:
        counts = json.loads((audio / COUNTS).read_bytes())["words"]
        return [n for n in counts if type(n) is int and n > 0]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def remember(words: int | None, bank: Path, audio: Path) -> None:
    """Add one number after the gong has started. The caller holds the send history's lock."""
    if not words or not is_on(bank):
        return
    try:
        recent = [*load_counts(audio), words][-load_policy(bank)["history"]:]
        save(audio / COUNTS, {"words": recent})
    except (OSError, ValueError, KeyError, TypeError):
        pass


def save(path: Path, value: dict) -> None:
    """Readers always find a whole file, and only you can open it."""
    temp = path.with_name(path.name + ".new")
    with open(temp, "w", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW, 0o600)) as out:
        json.dump(value, out)
    temp.replace(path)


def calibrate(bank: Path, audio: Path, codex: Path = Path.home() / ".codex") -> dict:
    """Read the local Codex history once and keep the newest word counts.

    The desktop app gives an ID to each message a person sends. Automations and handoffs
    from other agents have none. Go by that rather than who started the chat, because
    many replies go to chats an agent created. - Claude Opus 5.6
    """
    counts, skipped = {}, 0
    with closing(database(codex, "thread_history")) as history:
        for raw, sent in history.execute(
                "SELECT item_json, created_at_ms FROM thread_items WHERE item_type = 'userMessage'"):
            item = json.loads(raw)
            text = "".join(part.get("text", "") for part in item["content"] if part.get("type") == "text")
            words = authored_words(text) if item.get("clientId") else None
            if words:
                # A forked chat repeats its messages under the same ID.
                counts[item["clientId"]] = (sent, words)
            else:
                skipped += 1
    ordered = [words for _, words in sorted(counts.values())]
    kept = ordered[-load_policy(bank)["history"]:]
    if kept:
        save(audio / COUNTS, {"words": kept})
    return {"counted": len(ordered), "skipped": skipped, "kept": len(kept)}


def database(codex: Path, name: str):
    """Codex adds a version number to each file name. Open the newest without writing to it."""
    import sqlite3
    files = [p for p in codex.glob(name + "_*.sqlite") if p.stem.rsplit("_", 1)[1].isdigit()]
    if not files:
        raise FileNotFoundError(f"No Codex {name} on this Mac")
    newest = max(files, key=lambda p: int(p.stem.rsplit("_", 1)[1]))
    return sqlite3.connect(newest.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def faded_copy(source: Path, target: Path, seconds: float, fade: float) -> None:
    """afplay can only stop dead, so give it a copy that already fades out. - Claude Opus 5.6"""
    with wave.open(str(source)) as sound:
        shape = sound.getparams()
        length = min(sound.getnframes(), round(seconds * shape.framerate))
        samples = array("h", sound.readframes(length))
    if shape.sampwidth != 2 or not length:
        raise ValueError("Expected 16-bit PCM")
    if sys.byteorder != "little":
        samples.byteswap()
    tail = max(1, min(length, round(fade * shape.framerate)))
    width = shape.nchannels
    for frame in range(length - tail, length):
        left = (length - frame) / tail
        # The same smooth curve GongVoice.swift uses.
        gain = left * left * (3 - 2 * left)
        for index in range(frame * width, (frame + 1) * width):
            samples[index] = int(samples[index] * gain)
    if sys.byteorder != "little":
        samples.byteswap()
    with wave.open(str(target), "wb") as out:
        out.setparams((width, 2, shape.framerate, 0, "NONE", ""))
        out.writeframes(samples.tobytes())


def play_faded(seconds: float, fade: float, command: list) -> int:
    """Run the fallback player once, on a faded copy if one can be made. - Claude Opus 5.6"""
    with tempfile.TemporaryDirectory(prefix="gong-") as folder:
        try:
            copy = Path(folder) / "gong.wav"
            faded_copy(Path(command[-1]), copy, seconds, fade)
            command = [*command[:-1], str(copy)]
        except (OSError, EOFError, ValueError, wave.Error):
            pass
        return subprocess.run(command).returncode


def show(bank: Path, audio: Path) -> None:
    policy, counts = load_policy(bank), load_counts(audio)
    print("On" if is_on(bank) else "Off", "·", len(counts), "messages saved as word counts")
    known = sorted([*policy["starting"]["words"], *counts])
    for place in (.05, .25, .5, .75, .95):
        words = known[int(place * len(known))]
        length = gong_length(policy, rank(words, counts, policy["starting"]["words"]), 8)
        print(f"  {words:>5} words   {length[0] if length else 8:4.1f} s of an 8 s gong")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fade"]:
        sys.exit(play_faded(float(sys.argv[2]), float(sys.argv[3]), sys.argv[4:]))
    import argparse
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from send_sound import AUDIO
    parser = argparse.ArgumentParser(description="Match send gongs to the length of each message.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--calibrate", action="store_true", help="Count your past Codex messages again.")
    choice.add_argument("--on", action="store_true", help="Ring longer for longer messages.")
    choice.add_argument("--off", action="store_true", help="Ring every gong in full.")
    parser.add_argument("--into", type=Path, default=AUDIO, help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.calibrate:
        print(json.dumps(calibrate(ASSETS, options.into)))
    elif options.on or options.off:
        set_on(ASSETS, options.on)
    show(ASSETS, options.into)
