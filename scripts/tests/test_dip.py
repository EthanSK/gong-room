"""Exercise the real Swift client on disposable sockets. Never contact a live player."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest


@unittest.skipUnless(sys.platform == 'darwin', 'macOS player')
class TestDip(unittest.TestCase):
    def test_local_messages_and_deadline(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            main=root/'main.swift'
            main.write_text('''
import Foundation
let path = CommandLine.arguments[2]
let started = DispatchTime.now().uptimeNanoseconds
var results: [String] = []
if CommandLine.arguments[1] == "dip" {
    let cue = GongDip.Cue(at: path)
    // The second call proves that one gong can never ask twice.
    results = [cue?.send(peak: 0.25) ?? "unavailable", cue?.send(peak: 0.5) ?? "unavailable"]
} else {
    var suffix = ""
    let state = GongDip.status(at: path) { _, reason in
        if let reason { suffix = "-" + reason }
    }
    results = [state + suffix, "unavailable"]
}
print(results[0], results[1], DispatchTime.now().uptimeNanoseconds - started)
''')
            exe=root/'client'
            subprocess.run(['swiftc', str(main), str(Path(__file__).resolve().parents[1]/'GongDip.swift'),
                            '-o', str(exe)],check=True)
            def run(op, path):
                state, again, ns=subprocess.check_output([str(exe), op, path],timeout=5,text=True,cwd=temp).split()
                self.assertLess(int(ns),400_000_000)
                self.assertEqual(again,'unavailable')
                return state
            self.assertEqual(run('status','nonexistent'), 'unavailable')
            self.assertEqual(run('dip','/'+('a'*130)), 'unavailable')
            for index,(op,reply,expected) in enumerate([
                    ('status',b'{"v":1,"state":"ready","ok":true}\n','ready'),
                    ('dip',b'{"v":1,"state":"dipping","ok":true}\n','dipping'),
                    ('dip',b'{"v":1,"state":"off","ok":false}\n','off'),
                    ('dip',b'bad\n','unavailable'),('dip',None,'unavailable'),
                    ('dip',b'{"v":1,"state":"dipping","ok":true}\n','dipping'),
                    ('status',b'{"v":1,"state":"unavailable","reason":"route"}\n','unavailable-route')]):
                if index==5:
                    (root/'.dip.json').write_text('{"holdMs":200,"db":4,"v":2,"fake":7}')
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
                    # Bind a short name even on systems with a long TMPDIR.
                    address=str(index)
                    previous=os.getcwd()
                    try:
                        os.chdir(root)
                        server.bind(address)
                    finally:
                        os.chdir(previous)
                    server.listen(1)
                    server.settimeout(3)
                    messages=[]
                    def handle():
                        with server.accept()[0] as conn:
                            conn.settimeout(2)
                            messages.extend(json.loads(line) for line in conn.recv(4096).splitlines())
                            if reply:
                                conn.sendall(reply[:5])
                                conn.sendall(reply[5:])
                            else:
                                time.sleep(.48)
                    thread=threading.Thread(target=handle)
                    thread.start()
                    try:
                        self.assertEqual(run(op,address),expected)
                    finally:
                        thread.join(4)
                    self.assertEqual(messages,[dict(v=1,op=op,**({'peak':.25} if op=='dip' else {}),
                                                    **({'db':4,'holdMs':200} if index==5 else {}))])
