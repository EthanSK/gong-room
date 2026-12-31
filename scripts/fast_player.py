"""Reuse a private macOS player for sends while the local picker runs. — GPT-6.3 Astra"""
import json
from pathlib import Path
import os
import select
import stat
import socket
import subprocess
import threading

from send_sound import MATCHED_SUFFIX


def request(audio, path, cents, volume, ring=None):
    """An absent listener is a normal cold start. Only retry a definite miss. — GPT-6.3 Astra"""
    hit = dict(file=path.name, cents=cents, volume=volume)
    if ring:
        # A player built before lengths ignores these and rings in full. — Claude Opus 5.6
        hit.update(seconds=round(ring[0], 3), fade=round(ring[1], 3))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(.5)
        try:
            client.connect(str(audio / ".player.sock"))
            client.sendall(json.dumps(hit).encode()+b"\n")
        except OSError:
            return "unavailable"
        try:
            result = client.recv(1)
        except OSError:
            return "unknown"
        return {b"1":"started", b"0":"unavailable"}.get(result, "unknown")


def installed_player(audio):
    """Use only the signed-in user's private directory. — GPT-6.3 Astra"""
    executable = audio / "SendPlayer"
    if audio.is_symlink() or not executable.is_file() or executable.is_symlink() or audio.stat().st_mode & 0o077:
        return
    if executable.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH) or not executable.stat().st_uid == audio.stat().st_uid == os.getuid():
        return
    return executable


def start(audio, rotation):
    executable = installed_player(audio)
    addr = audio / ".player.sock"
    if not executable or len(os.fsencode(addr)) >= 104:
        return
    allowed = {h["file"]+suffix for t in rotation["tracks"] for h in t["strikes"]
               for suffix in (".wav", MATCHED_SUFFIX)}
    def serve():
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            if addr.is_socket():
                addr.unlink()
            server.bind(str(addr))
            with subprocess.Popen([str(executable.resolve())], cwd=audio, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
                try:
                    if not select.select([child.stdout], [], [], 5)[0] or child.stdout.readline() != b"ready\n":
                        child.kill()
                        return
                    server.listen(8)
                    while child.poll() is None:
                        conn, _ = server.accept()
                        with conn:
                            conn.settimeout(.5)
                            try:
                                with conn.makefile('rb') as data:
                                    line = data.readline(512)
                                request = json.loads(line)
                                if (not line.endswith(b"\n") or request["file"] not in allowed
                                        or (audio / request["file"]).is_symlink()):
                                    conn.sendall(b"0")
                                    continue
                                child.stdin.write(line)
                                child.stdin.flush()
                                if not select.select([child.stdout], [], [], 1)[0]:
                                    child.kill()
                                    return
                                reply = child.stdout.readline()
                                conn.sendall(b"1" if reply == b"started\n" else b"0")
                            except (ValueError, KeyError, TypeError, OSError):
                                continue
                finally:
                    addr.unlink(missing_ok=True)
    threading.Thread(target=serve, daemon=True, name="send-player").start()
