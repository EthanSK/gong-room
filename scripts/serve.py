"""Keep the Gong Room and its live star controls on this Mac at port 49968. — GPT-6.3 Astra"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlparse
from zipfile import ZipFile, BadZipFile
import fcntl
import json
import os
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from send_sound import BANK, SEND_MODE_FILE, SEND_MODES, read_stars, audio_directory, send_mode
import level_match
import message_length
from fast_player import installed_player

out=audio_directory(BANK)


def dip_settings(directory, change):
    """Only the approved player talks to the audio host. No web request plays or dips audio."""
    keys={'db','attackMs','holdMs','releaseMs'}
    if not isinstance(change,dict) or not (not change or set(change)=={'reset'} and change['reset'] is True
            or len(change)==1 and change.keys()<=keys and type(next(iter(change.values()))) is int):
        raise ValueError
    player=installed_player(directory)
    if not player:
        return {'state':'missing'}
    try:
        raw=subprocess.check_output([str(player),'--settings'],timeout=1,stdin=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        status=json.loads(raw)
        fields=status['controls']
        if not isinstance(fields,dict) or fields.keys()!=keys:
            return {'state':status['state']}
        for spec in fields.values():
            if not all(type(spec[k]) is int for k in ('min','default','max')) or not (
                    0 <= spec['min'] <= spec['default'] <= spec['max'] <= 60000):
                raise ValueError
    except (OSError,subprocess.SubprocessError,KeyError,TypeError,ValueError):
        return {'state':'unavailable'}
    record=directory/'.dip.json'
    try:
        old=json.loads(record.read_bytes()) if record.is_file() and not record.is_symlink() else {}
    except ValueError:
        old={}
    overrides={}
    for key,spec in fields.items():
        value=old.get(key) if isinstance(old,dict) and not change.get('reset') else None
        if key in change:
            value=change[key]
            if not spec['min'] <= value <= spec['max']:
                raise ValueError
        if type(value) is int and spec['min'] <= value <= spec['max'] and value!=spec['default']:
            overrides[key]=value
        spec['value']=overrides.get(key,spec['default'])
    if change and not all(spec['min']==spec['max'] for spec in fields.values()):
        level_match.private_file(record,json.dumps(overrides).encode())
    return {'state':status['state'],'controls':fields}


def make_server(bank=BANK,port=49968):
    """Read the installed catalogue so only playable sounds are offered. — GPT-6.3 Astra"""
    rotation=json.loads((bank/'rotation.json').read_bytes())
    page=(out/'Gong-Room.html','text/html; charset=utf-8')
    files={'/':page,'/Gong-Room.html':page}
    originals={}
    for track in rotation['tracks']:
        if Path(track['pack']).name != track['pack']:
            raise ValueError('Invalid sound pack')
        for hit in track['strikes']:
            stem=hit['file']
            if Path(stem).name!=stem:
                raise ValueError('Invalid audio filename')
            # Previews adjust gain live, so decode the original rather than applying it twice.
            originals['/Strikes/'+stem+'.wav']=(bank/'packs'/(track['pack']+'.zip'),stem+'.wav')
            files['/Strikes/'+stem+'.mp3']=(audio_directory(bank)/(stem+'.mp3'),'audio/mpeg')
    server=ThreadingHTTPServer(('127.0.0.1',port),Audition)
    server.host='%s:%d'%server.server_address
    server.files=files
    server.originals=originals
    server.keys=[t['id'] for t in rotation['tracks']]
    server.defaults=rotation['defaults']
    server.bank=bank
    server.lock=Lock()
    server.dip_lock=Lock()
    return server


class Audition(BaseHTTPRequestHandler):
    timeout=8

    def do_GET(self,head=False):
        url=urlparse(self.path).path
        if self.headers.get('Host')!=self.server.host:
            self.send_error(404)
            return
        if url=='/api/stars':
            try:
                self.selection(read_stars(self.server.bank),head)
            except (OSError,ValueError):
                self.send_error(503)
            return
        if url in self.server.originals:
            archive,name=self.server.originals[url]
            try:
                with ZipFile(archive) as z:
                    self.respond(z.read(name),'audio/wav',head)
            except (OSError,KeyError,BadZipFile):
                self.send_error(503)
            return
        if url not in self.server.files:
            self.send_error(404)
            return
        file,typ=self.server.files[url]
        self.respond(file.read_bytes(),typ,head)

    def do_POST(self):
        # Only this page can change one known sound at a time. — GPT-6.3 Astra
        if self.path not in ('/api/stars','/api/match','/api/length','/api/dip','/api/send-mode') or self.headers.get('Host')!=self.server.host:
            self.send_error(404)
            return
        if self.headers.get('Origin')!='http://'+self.server.host or self.headers.get_content_type()!='application/json':
            self.send_error(403)
            return
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=256 or self.headers.get('Transfer-Encoding'):
                raise ValueError
            data=json.loads(self.rfile.read(size))
            if self.path=='/api/send-mode':
                if not isinstance(data,dict) or set(data)!={'mode'} or data['mode'] not in SEND_MODES:
                    raise ValueError
                audio=audio_directory(self.server.bank)
                with self.server.lock:
                    level_match.private_file(audio/SEND_MODE_FILE,json.dumps(data['mode']).encode())
                    saved=send_mode(audio)
                self.respond(json.dumps({'sendMode':saved}).encode(),'application/json',False)
                return
            if self.path=='/api/dip':
                with self.server.dip_lock:
                    settings=dip_settings(audio_directory(self.server.bank),data)
                self.respond(json.dumps(settings).encode(),'application/json',False)
                return
            if self.path=='/api/match':
                if not isinstance(data,dict) or set(data)!={'amount'}:
                    raise ValueError
                level_match.set_strength(self.server.bank,audio_directory(self.server.bank),data['amount'])
                self.selection(read_stars(self.server.bank))
                return
            if self.path=='/api/length':
                if not isinstance(data,dict) or set(data)!={'match'}:
                    raise ValueError
                with self.server.lock:
                    message_length.set_on(self.server.bank,data['match'])
                self.selection(read_stars(self.server.bank))
                return
            if (not isinstance(data,dict) or set(data)!={'id','starred'} or
                    data['id'] not in self.server.keys or type(data['starred']) is not bool):
                raise ValueError
        except (TypeError,ValueError):
            self.send_error(400)
            return
        except (OSError,KeyError,BadZipFile):
            self.send_error(503)
            return
        try:
            with self.server.lock, open(self.server.bank/'.stars.lock', 'a',
                    opener=lambda path,flags:os.open(path,flags|os.O_NOFOLLOW,0o600)) as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                ids=set(read_stars(self.server.bank) or [])
                # The older page only edits whole gongs. Preserve individual strikes
                # and recording sounds selected in Agent Flow. — GPT-6.3 Astra
                ids.difference_update({data['id']+':A', data['id']+':B'})
                (ids.add if data['starred'] else ids.discard)(data['id'])
                chosen=[key for key in self.server.keys if key in ids]
                chosen.extend(sorted(key for key in ids if key.startswith('cue:') or
                                     (key.endswith((':A',':B')) and key[:-2] in self.server.keys)))
                save_stars(self.server.bank,chosen)
            self.selection(chosen)
        except (OSError,ValueError):
            self.send_error(503)

    def selection(self,stars,head=False):
        data={'stars':stars,'defaults':self.server.defaults,
              'sendMode':send_mode(audio_directory(self.server.bank)),
              'amount':level_match.strength(audio_directory(self.server.bank)),
              'length':message_length.is_on(self.server.bank)}
        self.respond(json.dumps(data).encode(),'application/json',head)

    def respond(self,raw,typ,head):
        self.send_response(200)
        self.send_header('Content-Type',typ)
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        if not head:
            self.wfile.write(raw)

    def do_HEAD(self):self.do_GET(True)
    def log_message(self,*args):pass


def save_stars(bank,ids):
    """Replace the selection atomically so a simultaneous send always reads a complete list. — GPT-6.3 Astra"""
    dest=bank/'stars.json'
    temp=dest.with_suffix('.json.new')
    with open(temp,'w',opener=lambda path,flags:os.open(path,flags|os.O_NOFOLLOW,0o600)) as output:
        json.dump(ids,output)
        output.flush()
        os.fsync(output.fileno())
    temp.replace(dest)


if __name__=='__main__':
    with make_server() as server:
        from fast_player import start
        start(out, json.loads((BANK/'rotation.json').read_bytes()))
        server.serve_forever()
