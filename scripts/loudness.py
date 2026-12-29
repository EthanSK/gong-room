"""Work out how loud each strike sounds, and the gain that makes them all sound alike.

    python3 scripts/loudness.py          Measure new or changed strikes and save every gain.
    python3 scripts/loudness.py --check  Say if anything needs measuring. Changes nothing.

Averaging a whole file calls a long gong quiet because of its tail, and a peak meter calls
a tiny click loud. This listens for the loudest moment instead, roughly as an ear would:

- A-weighting, because low and very high notes sound quieter at everyday volumes.
- Narrow pitch bands that hide their quieter neighbours, then add up. A shimmering gong
  sounds louder than a pure bowl with the same energy.
- A tenth of a second to take a sound in, so a 70 ms tap isn't scored like a held note.
- The loudest 400 ms in LUFS to keep a bright tap from being turned down too far.

The answer is one fixed gain per strike. Nothing is squashed, and the tail keeps its shape.
Players multiply by 10 ** (amount * gainDb / 20), where amount runs from 0 (off) to 1.

Measurements are kept in assets/loudness.json, so an unchanged strike is never measured
twice. It also holds the level everything is matched to. That's chosen once, so adding
sounds later doesn't move the old ones. Delete the file to choose it again.
— Claude Opus 5.6, GPT-6.3 Astra
"""
from array import array
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median
from zipfile import ZipFile
import argparse
import cmath
import io
import json
import math
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
METHOD = 4  # Raise this if the measurement changes, so every strike is measured again.
# No matched strike peaks above this many dB. The gap covers MP3 decoding and pitch changes,
# which can both land a little higher than the original samples.
CEILING = -2.0
# A sharp tap can run out of room before it sounds loud enough. The whole library may drop
# by up to this many dB so the tap can keep up.
GIVE = 4.0

RATE = 48000
FRAME = 2048  # 43 ms, read every 21 ms.
HOP = FRAME // 2
EAR = 0.1  # Seconds the ear takes to gather a sound.
SOFTEN = 0.4  # Ten times the energy in a band sounds about 2.5 times as loud.
STEPS = 4  # Bands in each Bark, the ear's own unit of pitch.
UP, DOWN = (10 ** (-slope / 10 / STEPS) for slope in (12, 27))  # A band hides higher notes more than lower ones.


def analyze(wav_bytes, target=None):
    """Measure one 48 kHz, 16-bit, mono or stereo WAV.

    loudness is the blended score in dB. Only momentaryLUFS is a LUFS reading.
    Without a target, this matches the library, so run this file once first.
    — Claude Opus 5.6, GPT-6.3 Astra
    """
    heard = measure(wav_bytes)
    if target is None:
        target = json.loads((ROOT / "assets/loudness.json").read_bytes())["target"]
    return {"gainDb": gain(heard, target), **heard}


def gain(heard, target):
    """Reach the target, or stop at the ceiling. — Claude Opus 5.6"""
    return round(min(target - heard["loudness"], CEILING - heard["peakDb"]), 2) + 0.0


def up_cents(limit, ring_hz):
    """Ethan's “already quite high” gongs get progressively less upward pitch variation.

    The middle of this bank rings near 350 Hz. An octave higher, only vary down.
    Keep these anchors fixed so adding a sound never retunes the others. — GPT-6.3 Astra
    """
    return round(limit * min(1, max(0, (700 - ring_hz) / 350)))


# Listening

def ring_end(blocks, peak_window, duration):
    """Measure a useful end for sends. Keep the full recording for previews. — GPT-6.3 Astra"""
    # A tail with "pretty much nothing happening" can last several seconds.
    # Read backwards through the same stereo 100 ms blocks as the loudness
    # meter. Keep later swells AND at least 99.9% of the weighted energy.
    quiet = peak_window / 4 * 10 ** (-24 / 10)
    budget = sum(blocks) * .001
    for index in reversed(range(len(blocks))):
        budget -= blocks[index]
        if blocks[index] >= quiet or budget <= 0:
            end = (index + 1) / 10
            # Ignore ordinary short decays. Leave half a second beyond the
            # last significant sound for the player's smooth release.
            return round(end + .5, 1) if duration - end >= 2 else None
    return None


def momentary_and_ring(left, right):
    """Maximum 400 ms K-weighted loudness and measured end of the ring. — GPT-6.3 Astra"""
    # ITU-R BS.1770, Annex 1, tables 1 and 2. Keep the two channels independent.
    # Pad the last block so even a tap shorter than a meter window registers.
    step = RATE // 10
    blocks = [0.0] * max(4, (len(left) + step - 1) // step)
    for samples in (left, right):
        x1 = x2 = y1 = y2 = z1 = z2 = 0.0
        for n in range(len(blocks)):
            total = 0.0
            start = n * step
            for i in range(start, start + step):
                x = samples[i] if i < len(samples) else 0
                y = (1.53512485958697*x - 2.69169618940638*x1 + 1.19839281085285*x2
                     + 1.69065929318241*y1 - 0.73248077421585*y2)
                z = y - 2*y1 + y2 + 1.99004745483398*z1 - 0.99007225036621*z2
                x2, x1, y2, y1, z2, z1 = x1, x, y1, y, z1, z
                total += z*z
            blocks[n] += total
    power = max(sum(blocks[n:n+4]) for n in range(len(blocks)-3))
    level = -0.691 + 10 * math.log10(power / (4 * step * 32768**2))
    return level, ring_end(blocks, power, len(left) / RATE)

def measure(wav_bytes):
    left, right = channels(wav_bytes)
    peak = max(map(abs, left + right), default=0)
    if not peak:
        raise ValueError("This recording is silent")
    # One complex number carries both channels, so each frame needs one transform, not two.
    sound = [0j] * HOP + [complex(a, b) for a, b in zip(left, right)] + [0j] * FRAME
    keep = math.exp(-HOP / RATE / EAR)
    held, loudest = [0.0] * BANDS, 0.0
    energy = [0.0] * (FRAME // 2)
    for start in range(0, len(left) + HOP, HOP):
        spectrum = fft([value * w for value, w in zip(sound[start:start + FRAME], WINDOW)])
        power = [0.0] * BANDS
        for k, band, weight in BINS:
            a, b = spectrum[k], spectrum[-k]
            value = weight * (a.real * a.real + a.imag * a.imag + b.real * b.real + b.imag * b.imag)
            power[band] += value
            energy[k] += value
        held = [keep * before + (1 - keep) * now for before, now in zip(held, power)]
        loudest = max(loudest, sensation(held))
    strike = 10 / SOFTEN * math.log10(loudest / LONE)
    level, end = momentary_and_ring(left, right)
    # The band model alone left a 28 dB gap between momentary levels. Give
    # the meter more weight, retaining some sensitivity to short hits and bass.
    # One gain still applies to the whole file, including the uncompressed tail.
    # A gong can have several strong notes. The median frequency of its
    # audible energy is less sensitive to a brief metallic click than a peak.
    half = sum(energy) / 2
    for k, value in enumerate(energy):
        half -= value
        if half <= 0:
            break
    return {"loudness": round(0.6 * level + 0.4 * strike, 2),
            "ringHz": round(k * RATE / FRAME), "ringSeconds": end,
            "momentaryLUFS": round(level, 2), "strikeDb": round(strike, 2),
            "peakDb": round(20 * math.log10(peak / 32768), 2)}


def channels(wav_bytes):
    """A mono sound plays from both speakers, so it counts as both. — Claude Opus 5.6"""
    try:
        with wave.open(io.BytesIO(wav_bytes)) as wav:
            count, width, rate, frames = wav.getparams()[:4]
            if count not in (1, 2) or width != 2 or rate != RATE:
                raise ValueError("Expected a 48 kHz, 16-bit, mono or stereo WAV")
            samples = array("h", wav.readframes(frames))
    except (wave.Error, EOFError) as error:
        raise ValueError("Expected a WAV") from error
    return samples[::count], samples[count - 1::count]


def fft(x):
    """Python has no transform built in, and one short one keeps this free of installs. — Claude Opus 5.6"""
    size = len(x)
    if size == 4:
        a, b, c, d = x
        even, odd, across, turn = a + c, b + d, a - c, -1j * (b - d)
        return [even + odd, across + turn, even - odd, across - turn]
    evens = fft(x[::2])
    odds = [turn * value for turn, value in zip(TURNS[size], fft(x[1::2]))]
    return [a + b for a, b in zip(evens, odds)] + [a - b for a, b in zip(evens, odds)]


def sensation(power):
    """Spread each band over its neighbours, then add up how strongly every band is felt. — Claude Opus 5.6"""
    felt, spread = [], 0.0
    for band in power:
        spread = spread * UP + band
        felt.append(spread)
    total = spread = 0.0
    for band, here in zip(reversed(power), reversed(felt)):
        total += (here + spread) ** SOFTEN
        spread = (spread + band) * DOWN
    return total


def bark(hertz):
    return 26.81 * hertz / (1960 + hertz) - 0.53


def a_weight(hertz):
    """The standard A curve, as power. — Claude Opus 5.6"""
    f = hertz * hertz
    curve = 12194**2 * f * f / ((f + 20.6**2) * math.sqrt((f + 107.7**2) * (f + 737.9**2)) * (f + 12194**2))
    return 10**0.2 * curve * curve


WINDOW = [math.sin(math.pi * (n + 0.5) / FRAME) for n in range(FRAME)]
TURNS = {size: [cmath.exp(-2j * math.pi * k / size) for k in range(size // 2)]
         for size in (8, 16, 32, 64, 128, 256, 512, 1024, 2048)}
# Each frequency's place, the band it falls in and its weight. A full-scale tone adds up to 1.
BINS = [(k, max(0, int(STEPS * bark(k * RATE / FRAME))), 2 * a_weight(k * RATE / FRAME) / (FRAME * 32768) ** 2)
        for k in range(1, FRAME // 2)]
BANDS = BINS[-1][1] + 1
LONE = sensation([1.0 if band == BANDS // 2 else 0.0 for band in range(BANDS)])


# The library

def read(root):
    """Return the catalogue, each strike's pack and checksum, the measurements still true and the target."""
    rotation = json.loads((root / "assets/rotation.json").read_bytes())
    files = {}
    for pack in sorted({track["pack"] for track in rotation["tracks"]}):
        path = root / "assets/packs" / f"{pack}.zip"
        with ZipFile(path) as archive:
            for track in rotation["tracks"]:
                if track["pack"] == pack:
                    for hit in track["strikes"]:
                        # The ZIP already holds a checksum, so nothing needs unpacking to spot a change.
                        files[hit["file"]] = path, f"{archive.getinfo(hit['file'] + '.wav').CRC:08x}"
    saved = root / "assets/loudness.json"
    kept = json.loads(saved.read_bytes()) if saved.is_file() else {}
    if kept.get("method") != METHOD:
        # The user’s matching target survives a new measurement method.
        kept = {"strikes": {}, "target": kept.get("target")}
    known = {name: heard for name, heard in kept["strikes"].items()
             if name in files and heard["crc"] == files[name][1]
             and "ringHz" in heard and "ringSeconds" in heard}
    return rotation, files, known, kept.get("target")


def strikes(rotation):
    return [hit for track in rotation["tracks"] for hit in track["strikes"]]


def settings(track, measurement, target):
    """Derive all playback settings from the same recording. — GPT-6.3 Astra"""
    return {"gainDb": gain(measurement, target),
            "ringSeconds": measurement["ringSeconds"],
            "upCents": up_cents(track["cents"], measurement["ringHz"])}


def stale(root=ROOT):
    """Name every strike whose saved gain is missing or out of date. — Claude Opus 5.6"""
    rotation, _, known, target = read(root)
    return [hit["file"] for track in rotation["tracks"] for hit in track["strikes"]
            if target is None or hit["file"] not in known
            or not settings(track, known[hit["file"]], target).items() <= hit.items()]


def refresh(root=ROOT):
    """Measure what's new, then write gainDb beside each strike. Returns what it measured. — Claude Opus 5.6"""
    catalogue = root / "assets/rotation.json"
    before = catalogue.read_bytes()
    rotation, files, known, target = read(root)
    due = [name for name in files if name not in known]
    jobs = [(files[name][0], name + ".wav") for name in due]
    if len(jobs) > 1:
        with ProcessPoolExecutor() as pool:
            heard = list(pool.map(measure_packed, jobs))
    else:
        heard = [measure_packed(job) for job in jobs]
    for name, result in zip(due, heard):
        known[name] = {"crc": files[name][1], **result}
    if target is None:
        target = familiar(known.values())
    kept = {"method": METHOD, "target": target, "strikes": {hit["file"]: known[hit["file"]] for hit in strikes(rotation)}}
    replace(root / "assets/loudness.json", json.dumps(kept, indent=1).encode() + b"\n")
    for track in rotation["tracks"]:
        for hit in track["strikes"]:
            hit.update(settings(track, known[hit["file"]], target))
    if catalogue.read_bytes() != before:
        raise RuntimeError("rotation.json changed during measuring. Run this again. It’ll be quick.")
    ending = b"\n" if before.endswith(b"\n") else b""
    replace(catalogue, json.dumps(rotation, indent=1).encode() + ending)
    return due


def measure_packed(job):
    path, name = job
    with ZipFile(path) as archive:
        try:
            return measure(archive.read(name))
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from error


def familiar(heard):
    """Keep the middle of the library where it is, unless a strike has no room to join it. — Claude Opus 5.6"""
    middle = median(strike["loudness"] for strike in heard)
    reach = min(strike["loudness"] + CEILING - strike["peakDb"] for strike in heard)
    return round(max(middle - GIVE, min(middle, reach)), 2)


def replace(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    new = path.with_name(path.name + ".new")
    new.write_bytes(data)
    new.replace(path)


def report(root=ROOT):
    rotation, _, known, target = read(root)
    levels = [known[hit["file"]]["loudness"] for hit in strikes(rotation)]
    gains = [hit["gainDb"] for hit in strikes(rotation)]
    after = [level + change for level, change in zip(levels, gains)]
    print(f"Loudness ran from {min(levels):.1f} to {max(levels):.1f} dB. "
          f"Matched, it runs from {min(after):.1f} to {max(after):.1f}.")
    print(f"Gains run from {min(gains):+.1f} to {max(gains):+.1f} dB. "
          f"The middle strike moves {target - median(levels):+.1f} dB.")
    for hit, level in zip(strikes(rotation), after):
        if target - level > 0.05:
            print(f"  {hit['file']} stays {target - level:.1f} dB quieter, because any more could clip.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Match how loud every strike sounds.")
    parser.add_argument("--check", action="store_true", help="say if anything needs measuring, and change nothing")
    if parser.parse_args().check:
        old = stale()
        print(f"{len(old)} strikes need measuring." if old else "Every strike is up to date.")
        sys.exit(bool(old))
    print(f"Measured {len(refresh())} strikes.")
    report()
