"""Test the Gong Room HTTP controls against the real hook using isolated preferences. — GPT-6.3 Astra"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import json
import sys
import time
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from serve import make_server
import message_length
import send_sound


class RoomTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bank=Path(temp.name)
        self.rotation=json.loads((Path(__file__).resolve().parents[2]/'assets/rotation.json').read_bytes())
        (self.bank/'rotation.json').write_text(json.dumps(self.rotation))
        for track in self.rotation['tracks']:
            for strike in track['strikes']:
                (self.bank/(strike['file']+'.wav')).touch()
        self.server=make_server(self.bank,0)
        self.url='http://'+self.server.host
        self.thread=Thread(target=self.server.serve_forever,kwargs={'poll_interval':.02})
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_dip_uses_current_host_limits_and_stores_only_overrides(self):
        def apply(change, origin=self.url):
            req=Request(self.url+'/api/dip', data=json.dumps(change).encode(),
                        headers={'Origin':origin,'Content-Type':'application/json'})
            with urlopen(req,timeout=2) as response:
                return json.load(response)
        self.assertEqual(apply({})['state'],'missing')
        spec={key:dict(min=1,max=10,default=5) for key in ('db','attackMs','holdMs','releaseMs')}
        config=self.bank/'.dip.json'
        with patch('serve.installed_player',return_value=self.bank/'SendPlayer'), \
                patch('serve.subprocess.check_output',return_value=json.dumps(dict(state='ready',controls=spec)).encode()):
            self.assertEqual(apply({})['controls']['db']['value'],5)
            self.assertFalse(config.exists())
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(apply,[{'db':6},{'holdMs':7}]))
            self.assertEqual(json.loads(config.read_text()),{'db':6,'holdMs':7})
            self.assertFalse(config.stat().st_mode&0o077)
            for invalid in ({'db':-1},{'holdMs':11},{'db':True},{'app':'other'},{'reset':1},[1]):
                with self.assertRaises(HTTPError) as err:
                    apply(invalid)
                self.assertEqual(err.exception.code,400)
                err.exception.close()
            with self.assertRaises(HTTPError) as err:
                apply({'db':3},'https://example.com')
            self.assertEqual(err.exception.code,403)
            err.exception.close()
            self.assertEqual(apply({'reset':True})['controls']['db']['value'],5)
            self.assertEqual(json.loads(config.read_text()),{})
            self.assertFalse((self.bank/'stars.json').exists())

    def test_star_to_hook(self):
        self.assertIsNone(self.select()['stars'])
        self.assertEqual(len(send_sound.selected_tracks(self.rotation,self.bank)),12)
        with (patch.object(send_sound,'BANK',self.bank),
              patch.object(send_sound,'HISTORY',self.bank/'history'),
              patch.object(send_sound.subprocess,'Popen') as play):
            for key,value,expected in [('O03',True,['O03']),('N11',True,['O03','N11']),
                                       ('O03',False,['N11']),('N11',False,[])]:
                self.assertEqual(self.select(key,value)['stars'],expected)
                self.assertEqual(self.select()['stars'],expected)
                self.assertEqual((self.bank/'stars.json').stat().st_mode & 0o077,0)
                play.reset_mock()
                send_sound.play_random(time.monotonic(),'test')
                if expected:
                    play.assert_called_once()
                    filename=Path(play.call_args.args[0][-1]).stem
                    self.assertIn(filename,[s['file'] for t in self.rotation['tracks']
                                             if t['id'] in expected for s in t['strikes']])
                else:
                    play.assert_not_called()
        self.assertEqual(send_sound.selected_tracks(self.rotation,self.bank),[])

    def test_length_switch_is_shared_with_the_hook(self):
        def turn(value,origin=self.url,body=None):
            data=json.dumps({'match':value} if body is None else body).encode()
            with urlopen(Request(self.url+'/api/length',data,{'Origin':origin,'Content-Type':'application/json'}),
                         timeout=5) as response:
                return json.load(response)['length']
        self.assertTrue(self.select()['length'])
        for value in (False,True):
            self.assertIs(turn(value),value)
            self.assertIs(self.select()['length'],value)
            self.assertIs(message_length.is_on(self.bank),value)
        for bad in ({'match':1},{'match':None},{'on':True},{'match':True,'id':'x'},[1]):
            with self.assertRaises(HTTPError) as error:
                turn(None,body=bad)
            self.assertEqual(error.exception.code,400)
            error.exception.close()
        with self.assertRaises(HTTPError) as error:
            turn(False,'https://example.com')
        self.assertEqual(error.exception.code,403)
        error.exception.close()
        self.assertTrue(message_length.is_on(self.bank))
        self.assertEqual((self.bank/'length-choice.json').stat().st_mode & 0o077,0)
        self.assertFalse((self.bank/'stars.json').exists())

    def test_only_codex_uses_the_local_send_mode(self):
        def choose(data,origin=self.url):
            req=Request(self.url+'/api/send-mode',json.dumps(data).encode(),
                        {'Origin':origin,'Content-Type':'application/json'})
            with urlopen(req,timeout=5) as response:
                return json.load(response)['sendMode']
        self.assertEqual(self.select()['sendMode'],'follow')
        self.select('O03')
        with patch.object(send_sound,'agent_flow_gongs_enabled',return_value=False) as recording:
            for mode,enabled in [('on',True),('off',False),('follow',False)]:
                self.assertEqual(choose({'mode':mode}),mode)
                self.assertEqual(self.select()['sendMode'],mode)
                self.assertIs(send_sound.send_gong_enabled(self.bank),enabled)
            recording.assert_called_once()
            recording.return_value=True
            self.assertTrue(send_sound.send_gong_enabled(self.bank))
        for bad in ({'mode':True},{'mode':'yes'},{'mode':['on']},{'mode':'on','id':'x'},None):
            with self.assertRaises(HTTPError) as err:
                choose(bad)
            self.assertEqual(err.exception.code,400)
            err.exception.close()
        with self.assertRaises(HTTPError) as err:
            choose({'mode':'on'},'https://example.com')
        self.assertEqual(err.exception.code,403)
        err.exception.close()
        self.assertEqual(self.select()['sendMode'],'follow')
        self.assertEqual((self.bank/send_sound.SEND_MODE_FILE).stat().st_mode&0o077,0)
        self.assertEqual(self.select()['stars'],['O03'])

    def test_parallel_edits_keep_all_ids(self):
        keys=[t['id'] for t in self.rotation['tracks']]
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(self.select,keys))
        self.assertEqual(self.select()['stars'],keys)
        self.assertEqual(len(keys),len(set(keys)))
        self.assertEqual(sum(t['new'] for t in self.rotation['tracks']),12)
        self.assertEqual({t['maker'] for t in self.rotation['tracks']},{'Codex','Opus'})
        self.assertTrue(all(t['cents'] in range(2,31) for t in self.rotation['tracks']))

    def test_older_pair_edits_preserve_native_selections(self):
        (self.bank/'stars.json').write_text('["C01:B","cue:click"]')
        self.assertEqual(set(self.select("C02")["stars"]), {"C01:B","C02","cue:click"})
        self.assertEqual(set(self.select("C01")["stars"]), {"C01","C02","cue:click"})
        self.assertEqual(set(self.select("C01",False)["stars"]), {"C02","cue:click"})

    def test_rejects_other_sites_unknown_sounds_and_bad_types(self):
        for change,code in [({'key':'BOGUS'},400),({'starred':1},400),
                            ({'origin':'https://example.com'},403),({'host':'example.com'},404)]:
            with self.assertRaises(HTTPError) as error:
                self.select(**dict({'key':'C01'},**change))
            self.assertEqual(error.exception.code,code)
            error.exception.close()
        self.assertIsNone(self.select()['stars'])

    def select(self,key=None,starred=True,origin=None,host=None):
        body=json.dumps(dict(id=key,starred=starred)).encode() if key else None
        headers={'Origin':origin or self.url,'Content-Type':'application/json','Host':host or self.server.host}
        with urlopen(Request(self.url+'/api/stars',body,headers),timeout=5) as r:
            return json.load(r)


if __name__=='__main__':
    unittest.main()
