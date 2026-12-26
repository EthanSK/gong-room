"""Test the whole private level path with an isolated library and no audio output."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import wave
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import level_match
from serve import make_server


def fixture(channels):
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as audio:
        audio.setparams((channels, 2, 48000, 0, 'NONE', ''))
        audio.writeframes(struct.pack('<6h', -10000, 10000, -5000, 5000, 0, 0)*4000)
    return stream.getvalue()


class LevelTests(unittest.TestCase):
    def test_pcm_linear_and_safe(self):
        for channels in (1,2):
            original = fixture(channels)
            self.assertEqual(level_match.matched(original, 6, 0), original)
            for amount,expected in [(50,14125),(100,19953)]:
                audio = level_match.matched(original, 6, amount)
                self.assertEqual(audio[:44],original[:44])
                self.assertEqual(len(audio),len(original))
                samples = struct.unpack_from('<6h',audio,44)
                self.assertEqual(samples[0],-expected)
                self.assertAlmostEqual(samples[3], expected/2, delta=1)
                self.assertEqual(samples[-1],0)
        clipped = level_match.matched(fixture(2), 18, 100)
        self.assertEqual(struct.unpack_from('<2h',clipped,44),(-32768,32767))
        for amount in (-1, True, 101, .9, None):
            with self.assertRaises(ValueError):
                level_match.matched(original, 5, amount)

    def test_cache_and_audition_share_one_adjustment(self):
        with TemporaryDirectory() as td:
            root=Path(td)
            (root/'packs').mkdir()
            original=fixture(2)
            with ZipFile(root/'packs'/'test.zip','w') as z:
                for name in ('a','b'):
                    z.writestr(name+'.wav',original)
            tracks=[dict(id='g',pack='test',strikes=[dict(file='a',gainDb=6),dict(file='b',gainDb=-3)])]
            (root/'rotation.json').write_text(json.dumps(dict(tracks=tracks,defaults=['g'])))
            (root/'stars.json').write_text('["g"]')
            with make_server(root,0) as server:
                url='http://'+server.host
                thread=Thread(target=server.serve_forever,kwargs={'poll_interval':.02})
                thread.start()
                def update(amount,origin=url):
                    request=Request(url+'/api/match',data=json.dumps(dict(amount=amount)).encode(),
                                    headers={'Origin':origin,'Content-Type':'application/json'})
                    with urlopen(request,timeout=5) as reply:
                        return json.load(reply)
                try:
                    for n in (0,100,40,100,0):
                        self.assertEqual(update(n)['amount'],n)
                        self.assertEqual(level_match.strength(root),n)
                        with urlopen(url+'/Strikes/a.wav') as response:
                            self.assertEqual(response.read(),original)
                        for hit in tracks[0]['strikes']:
                            self.assertEqual((root/(hit['file']+'.wav')).read_bytes(),
                                             level_match.matched(original,hit['gainDb'],n))
                    for n,origin,code in [(78,'https://example.org',403),(True,url,400),(101,url,400)]:
                        with self.assertRaises(HTTPError) as failure:
                            update(n,origin)
                        self.assertEqual(failure.exception.code,code)
                        failure.exception.close()
                    self.assertEqual(level_match.strength(root),0)
                    with ThreadPoolExecutor(3) as pool:
                        list(pool.map(update,[10,45,90]))
                    gain=level_match.strength(root)
                    for hit in tracks[0]['strikes']:
                        self.assertEqual((root/(hit['file']+'.wav')).read_bytes(),
                                         level_match.matched(original,hit['gainDb'],gain))
                    self.assertEqual((root/'stars.json').read_text(),'["g"]')
                finally:
                    server.shutdown()
                    thread.join(2)
