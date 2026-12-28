"""Ring made-up gongs through Apple's offline output, which makes no sound. A disposable
socket stands in for the playback host, so the real one is never contacted. The clock the
fake device reports is this Mac's own, so the tests can check when each request really
arrived. — Claude Opus 5.6
"""
from array import array
from pathlib import Path
from zipfile import ZipFile
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
from enable_fast import SOURCES

BENCH='''
import AudioToolbox
import Foundation

// Pulls sound in 512-sample buffers, one buffer ahead, like a real 44.1 kHz speaker.
final class Bench {
    let mode: String
    var onset: UInt64 = 0, loudest: Float = 0, heard = 0, ending: Float = 0
    private var recent: Float = 0
    private var stopping = false
    private let done = DispatchSemaphore(value: 0), lock = NSLock()
    init(_ mode: String) { self.mode = mode }

    var speaker: Speaker {
        Speaker(kind: kAudioUnitSubType_GenericOutput,
                prepare: { [self] unit in
                    guard mode == "mono" else { return }
                    var format = AudioStreamBasicDescription(
                        mSampleRate: 44100, mFormatID: kAudioFormatLinearPCM,
                        mFormatFlags: kAudioFormatFlagsNativeFloatPacked, mBytesPerPacket: 4, mFramesPerPacket: 1,
                        mBytesPerFrame: 4, mChannelsPerFrame: 1, mBitsPerChannel: 32, mReserved: 0)
                    guard AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, 0,
                                               &format, UInt32(MemoryLayout.size(ofValue: format))) == noErr
                    else { fatalError("The offline output refused mono") }
                },
                start: { [self] unit in
                    if mode == "refused" { return -1 }
                    if mode == "slow" { Thread.sleep(forTimeInterval: 0.6) }
                    Thread { self.pump(unit) }.start()
                    return noErr
                },
                stop: { [self] _ in
                    lock.lock(); stopping = true; lock.unlock()
                    done.wait()
                    return noErr
                })
    }

    private func pump(_ unit: AudioUnit) {
        let count = 512, second = AudioGetHostClockFrequency()
        let channels = mode == "mono" ? 1 : 2
        let list = AudioBufferList.allocate(maximumBuffers: channels)
        for index in 0..<channels {
            list[index] = AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(count * 4),
                                      mData: UnsafeMutableRawPointer.allocate(byteCount: count * 4, alignment: 16))
        }
        let begin = mach_absolute_time() + UInt64(0.03 * second)
        var cycle = 0
        while true {
            lock.lock(); let end = stopping; lock.unlock()
            if end { break }
            let output = begin + UInt64(Double(cycle * count) / 44100 * second)
            mach_wait_until(output - UInt64(0.012 * second))
            var stamp = AudioTimeStamp()
            stamp.mSampleTime = Double(cycle * count)
            stamp.mFlags = .sampleTimeValid
            if mode != "clockless" {
                stamp.mHostTime = mode == "late" ? output - UInt64(second) : output
                stamp.mFlags = [.sampleTimeValid, .hostTimeValid]
            }
            var flags = AudioUnitRenderActionFlags()
            for index in 0..<channels { list[index].mDataByteSize = UInt32(count * 4) }
            guard AudioUnitRender(unit, &flags, &stamp, 0, UInt32(count), list.unsafeMutablePointer) == noErr
            else { fatalError("The offline output failed") }
            for frame in 0..<count {
                let level = abs(list[0].mData!.assumingMemoryBound(to: Float.self)[frame])
                loudest = max(loudest, level)
                // The peak over the last few milliseconds, sampled whenever it can still be heard.
                recent = max(level, recent * 0.99)
                if level >= GongVoice.audible { ending = recent }
                guard level >= GongVoice.audible else { continue }
                if heard == 0 { onset = output + UInt64(Double(frame) / 44100 * second) }
                heard += 1
            }
            cycle += 1
        }
        done.signal()
    }
}

let arguments = CommandLine.arguments
let mode = arguments[1], volume = Float(arguments[2])!, times = Int(arguments[3])!
var results: [[String: Any]] = []
let every = DispatchGroup(), lock = NSLock()
for _ in 0..<times {
    let bench = Bench(mode)
    var hit = Strike(file: "gong.wav", cents: 14, volume: volume)
    if arguments.count > 4 { hit.seconds = Double(arguments[4]); hit.fade = Double(arguments[5]) }
    guard let voice = GongVoice(hit, host: "host",
                                speaker: bench.speaker) else { fatalError("The gong was rejected") }
    every.enter()
    var accepted = false
    accepted = voice.start { finished in
        lock.lock()
        let nanoseconds = Double(bench.onset) / AudioGetHostClockFrequency() * 1e9
        results.append(["finished": finished, "loudest": bench.loudest, "seconds": Double(bench.heard) / 44100,
                        "ending": bench.ending,
                        "onset": nanoseconds])
        lock.unlock()
        every.leave()
    }
    lock.lock(); results.append(["accepted": accepted]); lock.unlock()
    if mode == "stopped" { Thread.sleep(forTimeInterval: 0.1); voice.stop() }
    if times > 1 { Thread.sleep(forTimeInterval: 0.2) }
}
every.wait()
print(String(decoding: try! JSONSerialization.data(withJSONObject: results), as: UTF8.self))
'''


class Host:
    """Records when each connection opened and when every request arrived."""
    def __init__(self, root, reply=b'{"v":1,"state":"dipping","ok":true}\n'):
        self.reply=reply
        self.opened=[]
        self.requests=[]
        self.server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        previous=os.getcwd()
        try:
            os.chdir(root)  # Bind a short name even on systems with a long TMPDIR.
            self.server.bind('host')
        finally:
            os.chdir(previous)
        self.server.listen(8)
        threading.Thread(target=self.accept,daemon=True).start()

    def accept(self):
        while True:
            try:
                conn,_=self.server.accept()
            except OSError:
                return
            self.opened.append(clock())
            threading.Thread(target=self.read,args=(conn,),daemon=True).start()

    def read(self,conn):
        with conn, conn.makefile('rb') as lines:
            for line in lines:
                self.requests.append((clock(),json.loads(line)))
                if self.reply:
                    conn.sendall(self.reply)


def clock():
    return time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)


def gong(path, lead=.5, tone=.4, level=.5, right=1):
    """Silence, then one steady tone, in the pack's own format."""
    with wave.open(str(path),'wb') as out:
        out.setparams((2,2,48000,0,'NONE',''))
        frames=array('h',bytes(4*round(lead*48000)))
        for n in range(round(tone*48000)):
            sample=round(32767*level*math.sin(2*math.pi*440*n/48000))
            frames.extend([sample,sample*right])
        out.writeframes(frames.tobytes())


@unittest.skipUnless(sys.platform=='darwin','macOS player')
class VoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.build=Path(temp.name)
        (cls.build/'main.swift').write_text(BENCH)
        compiler=['/usr/bin/xcrun','swiftc','-O','-module-cache-path',str(cls.build/'modules')]
        # The audio code is the installed player's own. Only its speaker and host differ.
        subprocess.run([*compiler,str(cls.build/'main.swift'),
                        *(str(SCRIPTS/name) for name in SOURCES if name!='SendPlayer.swift'),
                        '-o',str(cls.build/'bench')],check=True)
        subprocess.run([*compiler,*(str(SCRIPTS/name) for name in SOURCES),'-o',str(cls.build/'SendPlayer')],check=True)

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        gong(self.root/'gong.wav')

    def ring(self, mode='normal', volume=.4, times=1, host=True, length=(), **kw):
        server=Host(self.root,**kw) if host else None
        result=subprocess.run([str(self.build/'bench'),mode,str(volume),str(times),*map(str,length)],cwd=self.root,timeout=30,
                              capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        if server:
            time.sleep(.05)
            server.server.close()
        rows=json.loads(result.stdout)
        return [r for r in rows if 'finished' in r],[r['accepted'] for r in rows if 'accepted' in r],server

    def test_one_dip_leaves_with_the_first_audible_sample(self):
        [gong],accepted,host=self.ring()
        self.assertEqual((accepted,gong['finished']),([True],True))
        self.assertEqual(len(host.requests),1)
        arrived,request=host.requests[0]
        self.assertEqual({k:v for k,v in request.items() if k!='peak'},{'v':1,'op':'dip'})
        late=(arrived-gong['onset'])/1e6
        # Two milliseconds covers the sound the rate converter reads ahead.
        self.assertGreater(late,-2)
        # Asking at launch was at least 361 ms out. This leaves room for a busy test Mac.
        self.assertLess(late,150)
        # The host had the whole silent opening to check who was calling.
        self.assertGreater((gong['onset']-host.opened[0])/1e6,300)
        self.assertAlmostEqual(request['peak'],.2,delta=.01)
        # The whole gong came out at its usual level.
        self.assertAlmostEqual(gong['loudest'],.2,delta=.01)
        self.assertAlmostEqual(gong['seconds'],.4/2**(14/1200),delta=.02)

    def test_full_volume_reaches_the_output_and_one_soundpost_dip(self):
        [hit],accepted,host=self.ring(volume=1)
        self.assertEqual(accepted,[True])
        self.assertTrue(hit["finished"])
        self.assertAlmostEqual(hit["loudest"],.5,delta=.01)
        self.assertEqual(len(host.requests),1)
        self.assertAlmostEqual(host.requests[0][1]["peak"],.5,delta=.01)

    def test_shorter_message_ends_the_ring_early_without_a_click(self):
        # The length has to reach the speaker, not only the request. — Claude Opus 5.6
        gong(self.root/'gong.wav',lead=.02,tone=1.5)
        for mode in ('normal','mono'):
            heard=[]
            for length in ((.5,.3),(1,.3),()):
                with self.subTest(mode=mode,length=length):
                    [hit],_,host=self.ring(mode,length=length)
                    heard.append(hit['seconds'])
                    self.assertTrue(hit['finished'])
                    self.assertAlmostEqual(hit['loudest'],.2,delta=.01)
                    self.assertEqual(len(host.requests),1)
                    if length:
                        self.assertAlmostEqual(hit['seconds'],length[0]-.02,delta=.05)
                        self.assertLess(hit['ending'],.02)
                    (self.root/'host').unlink()
            self.assertEqual(heard,sorted(heard))
            self.assertGreater(heard[2],2.5*heard[0])

    def test_a_mono_headset_hears_both_sides(self):
        gong(self.root/'gong.wav',right=0)
        [gong_],_,host=self.ring('mono')
        self.assertAlmostEqual(gong_['loudest'],.1,delta=.01)
        self.assertAlmostEqual(host.requests[0][1]['peak'],.1,delta=.01)
        self.assertEqual(len(host.requests),1)

    def test_overlapping_gongs_each_ask_once(self):
        gongs,accepted,host=self.ring(times=3)
        self.assertEqual(accepted,[True]*3)
        self.assertEqual(len(host.requests),3)
        for (arrived,_),onset in zip(sorted(host.requests,key=lambda r:r[0]),sorted(g['onset'] for g in gongs)):
            self.assertGreater((arrived-onset)/1e6,-2)
            self.assertLess((arrived-onset)/1e6,150)

    def test_nothing_audible_means_no_dip(self):
        [gong_],_,host=self.ring(volume=0)
        self.assertEqual((gong_['finished'],host.opened),(True,[]))
        (self.root/'host').unlink()
        gong(self.root/'gong.wav',level=.002)
        [gong_],_,host=self.ring(volume=.4)
        self.assertEqual((gong_['finished'],gong_['seconds'],host.requests),(True,0,[]))

    def test_a_gong_that_never_sounds_never_asks(self):
        for mode,accepted,finished in [('refused',False,False),('stopped',True,True)]:
            with self.subTest(mode):
                [gong],started,host=self.ring(mode)
                self.assertEqual((started,gong['finished'],host.requests),([accepted],finished,[]))
                (self.root/'host').unlink()

    def test_a_slow_speaker_is_not_a_miss(self):
        [gong],accepted,host=self.ring('slow')
        self.assertEqual((accepted,gong['finished'],len(host.requests)),([True],True,1))
        self.assertGreater((host.requests[0][0]-gong['onset'])/1e6,-2)

    def test_late_dips_are_dropped_and_a_device_without_a_clock_still_works(self):
        _,_,host=self.ring('late')
        self.assertEqual(host.requests,[])
        (self.root/'host').unlink()
        [gong],_,host=self.ring('clockless')
        self.assertEqual(len(host.requests),1)
        self.assertLess(abs(host.requests[0][0]-gong['onset'])/1e6,150)

    def test_host_problems_never_change_the_gong(self):
        for kw in ({'host':False},{'reply':None},{'reply':b'{"v":1,"state":"denied","ok":false}\n'}):
            with self.subTest(kw):
                [gong],_,host=self.ring(**kw)
                self.assertTrue(gong['finished'])
                self.assertAlmostEqual(gong['seconds'],.4/2**(14/1200),delta=.02)
                if host:
                    self.assertEqual(len(host.requests),1)
                    (self.root/'host').unlink()

    def test_player_refuses_old_and_broken_requests_without_a_sound(self):
        # Every one of these ends before the player opens a speaker or a socket.
        for arguments,code in [(['--afplay-started'],64),(['--play'],64),(['--play','missing.wav','5','.3'],69),
                               (['--play','../gong.wav','5','.3'],69),(['--play','gong.wav','99','.3'],69),
                               (['--play','gong.wav','5','2'],69),(['--play','gong.wav','x','.3'],69),
                               (['--play','gong.wav','5','.3','1'],64),(['--play','gong.wav','5','.3','x','1'],69),
                               (['--play','gong.wav','5','.3','0','0'],69),(['--play','gong.wav','5','.3','nan','1'],69)]:
            with self.subTest(arguments):
                result=subprocess.run([str(self.build/'SendPlayer'),*arguments],cwd=self.root,timeout=10,
                                      stdin=subprocess.DEVNULL)
                self.assertEqual(result.returncode,code)


class CatalogueTests(unittest.TestCase):
    def test_every_strike_is_loud_enough_to_notice(self):
        """A gong whose start never passes the player's threshold would never ask for a dip."""
        source=(SCRIPTS/'GongVoice.swift').read_text()
        audible=float(source.split('static let audible: Float = ')[1].split()[0])
        assets=SCRIPTS.parent/'assets'
        rotation=json.loads((assets/'rotation.json').read_bytes())
        for track in rotation['tracks']:
            with ZipFile(assets/'packs'/(track['pack']+'.zip')) as pack:
                for hit in track['strikes']:
                    with pack.open(hit['file']+'.wav') as raw, wave.open(raw) as sound:
                        opening=array('h',sound.readframes(sound.getframerate()))
                    # The quietest it can be is the original, or the matched copy if that is lower.
                    gain=rotation['volume']*10**(min(0,hit.get('gainDb',0))/20)
                    first=next((n//2 for n,v in enumerate(opening) if abs(v)*gain/32768>=audible),None)
                    self.assertIsNotNone(first,hit['file'])
                    self.assertLess(first/48,50,hit['file'])


if __name__=='__main__':
    unittest.main()
