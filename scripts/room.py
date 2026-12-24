"""Install the private sound packs and refresh the local picker. Run with --serve to open its HTTP endpoint. — GPT-6.3 Astra"""
from pathlib import Path
from zipfile import ZipFile
import argparse, base64, json, math, os, subprocess, sys, time, urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parent))
from send_sound import BANK, AUDIO, HERE

ROOT=Path(__file__).resolve().parent
LABEL='com.ethansk.codex.gong-room.49968'
URL='http://127.0.0.1:49968/Gong-Room.html'


def build(out=AUDIO):
    """Rebuild only disposable playback files. Never rewrite stars during an update. — GPT-6.3 Astra"""
    root=BANK/'web'
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    rotation=json.loads((BANK/'rotation.json').read_bytes())
    tracks=rotation['tracks']
    names=set()
    for pack in sorted({t['pack'] for t in tracks}):
        if Path(pack).name!=pack:
            raise ValueError('Invalid pack')
        with ZipFile(BANK/'packs'/(pack+'.zip')) as archive:
            for t in tracks:
                if t['pack']!=pack:
                    continue
                for hit in t['strikes']:
                    stem=hit['file']
                    if Path(stem).name!=stem or stem in names:
                        raise ValueError('Invalid strike')
                    names.add(stem)
                    for ext in ('.wav','.mp3'):
                        path=out/(stem+ext)
                        write_private(path,archive.read(path.name))
    audio={k:base64.b64encode((out/(k+'.mp3')).read_bytes()).decode() for k in sorted(names)}
    html=(root/'room.html').read_text()
    for token,part in [('/*OPUS*/','opus.css'),('/*ROOM*/','room.css'),('/*PLAYER*/','player.js')]:
        html=html.replace(token,(root/part).read_text())
    html=html.replace('<!--RIDGES-->',ridges()).replace('/*TRACKS*/',json.dumps(tracks,separators=(',',':')))
    html=html.replace('/*MP3*/',json.dumps(audio,separators=(',',':')))
    html=html.replace('DEFAULT_VOLUME',str(round(100*rotation['volume'])))

    write_private(out/'Gong-Room.html',html.encode())
    print(len(tracks),'sounds,',len(names),'strikes')


def link_hook():
    """Keep the existing trusted command pointing directly to the installed skill. — GPT-6.3 Astra"""
    for name in ['send_sound.py','tests/test_send_sound.py']:
        link=HERE/name
        target=ROOT/name
        link.parent.mkdir(mode=0o700,exist_ok=True,parents=True)
        if link.is_symlink() and link.resolve()==target:
            continue
        if link.exists() or link.is_symlink():
            raise FileExistsError(f'Another file owns {link}')
        link.symlink_to(target)


def serve(restart=False):
    """Reuse the same private address for every preview during this login. — GPT-6.3 Astra"""
    source=ROOT/'serve.py'
    domain='gui/'+str(os.getuid())+'/'+LABEL
    result=subprocess.run(['/bin/launchctl','print',domain],capture_output=True,text=True)
    if not result.returncode:
        if str(source) not in result.stdout:
            raise RuntimeError('A different server owns this label')
        if restart:
            subprocess.run(['/bin/launchctl','remove',LABEL],check=True)
            for _ in range(50):
                if subprocess.run(['/bin/launchctl','print',domain],capture_output=True).returncode:
                    break
                time.sleep(.05)
    if restart or result.returncode:
        subprocess.run(['/bin/launchctl','submit','-l',LABEL,'--',sys.executable,'-I','-B',str(source)],check=True)
    expected=(AUDIO/'Gong-Room.html').read_bytes()
    for _ in range(50):
        try:
            with urllib.request.urlopen(URL,timeout=2) as response:
                if response.read()==expected:
                    print(URL)
                    return
        except OSError:
            pass
        time.sleep(.1)
    raise RuntimeError('The local preview did not load the installed version')


def write_private(path,data):
    if path.is_file() and path.read_bytes()==data:
        return
    temp=path.with_suffix(path.suffix+'.new')
    with open(temp,'wb',opener=lambda p,f:os.open(p,f|os.O_NOFOLLOW,0o600)) as f:
        f.write(data)
    temp.replace(path)


def ridges():
    lines=[]
    for n in range(30):
        points=[]
        for x in range(0,706,5):
            y=94+n*2.65+math.sin(x*.015-n*.052)*20+math.sin(x*.028+n*.038)*11+math.cos(x*.007-n*.075)*27
            points.append('%d,%.1f'%(x,y))
        lines.append('<polyline fill="none" stroke="url(#fog)" stroke-width=".65" points="'+' '.join(points)+'"/>')
    return ''.join(lines)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--serve',action='store_true',help='Start the picker if it is not running.')
    parser.add_argument('--restart',action='store_true',help='Restart the picker after catalogue or server edits.')
    parser.add_argument('--install',action='store_true',help='Link the recovered send hook into Codex.')
    args=parser.parse_args()
    build()
    if args.install:link_hook()
    if args.serve or args.restart:serve(args.restart)
