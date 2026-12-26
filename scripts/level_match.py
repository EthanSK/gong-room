"""Render a user's level choice into the disposable native playback cache.

The zip files are the originals. The web mixer can adjust the same measurement
as a sound plays. SendPlayer, afplay and Agent Flow already read the local WAVs,
so none needs to analyse a strike, or even read settings on the playback path.
"""
from array import array
from contextlib import contextmanager
import ctypes
import fcntl
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
from zipfile import ZipFile


def strength(directory):
    try:
        value = json.loads((directory/'.match.json').read_bytes())['amount']
        if type(value) is int and 0 <= value <= 100:
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return 100


def private_file(path, data):
    """Keep readers on a complete file even during a control change."""
    if path.is_symlink():
        raise ValueError('Unexpected symlink')
    if path.is_file() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def rendering(directory):
    with open(directory/'.match.lock','a',opener=lambda p,f:os.open(p, f|os.O_NOFOLLOW, 0o600)) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def scale(pcm, factor):
    # On a Mac use Accelerate's saturating PCM conversion. Keep the installer
    # independent of Python audioop (removed in 3.13) and third-party modules.
    if sys.platform == 'darwin':
        dsp = ctypes.CDLL('/System/Library/Frameworks/Accelerate.framework/Accelerate')
        n = len(pcm)//2
        samples = (ctypes.c_int16*n).from_buffer_copy(pcm)
        floats = (ctypes.c_float*n)()
        step, count = ctypes.c_long(1), ctypes.c_ulong(n)
        dsp.vDSP_vflt16(samples, step, floats, step, count)
        dsp.vDSP_vsmul(floats, step, ctypes.byref(ctypes.c_float(factor)), floats, step, count)
        dsp.vDSP_vclip(floats, step, ctypes.byref(ctypes.c_float(-32768)),
                       ctypes.byref(ctypes.c_float(32767)), floats, step, count)
        dsp.vDSP_vfixr16(floats, step, samples, step, count)
        return bytes(samples)
    values = array('h', pcm)
    if sys.byteorder != 'little':
        values.byteswap()
    result = array('h', (max(-32768, min(32767, round(v*factor))) for v in values))
    if sys.byteorder != 'little':
        result.byteswap()
    return result.tobytes()


def matched(wav, gain_db, amount):
    """Ethan's 'same apparent volume' is one fixed gain, never a moving compressor."""
    if type(amount) is not int or not 0 <= amount <= 100 or not math.isfinite(gain_db) or abs(gain_db)>60:
        raise ValueError('Invalid level')
    if not gain_db or not amount:
        return wav
    if wav[:4]!=b'RIFF' or wav[8:12]!=b'WAVE':
        raise ValueError('Invalid WAV')
    pos, valid = 12, False
    while pos+8 <= len(wav):
        tag,size = struct.unpack_from('<4sI',wav,pos)
        pos += 8
        if pos+size > len(wav):
            break
        if tag==b'fmt ' and size>=16:
            code,channels,_,_,_,bits = struct.unpack_from('<HHIIHH',wav,pos)
            valid = code==1 and channels in (1,2) and bits==16
        if tag==b'data' and valid and size>0 and not size%2:
            pcm = scale(wav[pos:pos+size],10**(gain_db*amount/2000))
            return wav[:pos]+pcm+wav[pos+size:]
        pos += size+(size%2)
    raise ValueError('Expected 16-bit PCM')


def render(bank, directory, tracks, amount, *, install=False):
    """Rebuild from lossless originals once, when installed or the slider settles."""
    if type(amount) is not int or not 0 <= amount <= 100:
        raise ValueError('Invalid amount')
    seen = set()
    for pack in sorted({t['pack'] for t in tracks}):
        if Path(pack).name != pack:
            raise ValueError('Invalid pack')
        with ZipFile(bank/'packs'/(pack+'.zip')) as archive:
            for track in tracks:
                if track['pack'] != pack:
                    continue
                for hit in track['strikes']:
                    stem = hit['file']
                    if Path(stem).name!=stem or stem in seen:
                        raise ValueError('Invalid strike')
                    seen.add(stem)
                    raw = archive.read(stem+'.wav')
                    private_file(directory/(stem+'.wav'), matched(raw,hit.get('gainDb',0),amount))
                    if install:
                        private_file(directory/(stem+'.mp3'),archive.read(stem+'.mp3'))
    private_file(directory/'.match.json',json.dumps({'amount':amount}).encode())
    return seen


def set_strength(bank,directory,value):
    with rendering(directory):
        tracks = json.loads((bank/'rotation.json').read_bytes())['tracks']
        render(bank,directory,tracks,value)
