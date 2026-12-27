"""Build the optional native send player with the Mac's Swift compiler. — GPT-6.3 Astra"""
from pathlib import Path
import argparse
from tempfile import TemporaryDirectory
import os
import plistlib
import shutil
import subprocess
import sys

IDENTIFIER = "com.ethansk.GongRoom.SendPlayer"
SOURCES = ["SendPlayer.swift", "GongVoice.swift", "GongDip.swift"]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from send_sound import AUDIO


def install(identity='-'):
    """Install only a complete executable, in the user's own private cache. — GPT-6.3 Astra"""
    AUDIO.mkdir(mode=0o700, parents=True, exist_ok=True)
    if AUDIO.is_symlink() or AUDIO.stat().st_uid != os.getuid() or AUDIO.stat().st_mode & 0o077:
        raise PermissionError("Gong Room needs a private sound folder owned by this user.")
    with TemporaryDirectory() as scratch, TemporaryDirectory(dir=AUDIO) as stage:
        # Show “Sound Player” to other apps. The existing executable path and
        # signing identifier keep installed hooks and saved approvals working.
        info = Path(scratch) / "Info.plist"
        info.write_bytes(plistlib.dumps({"CFBundleDisplayName": "Sound Player",
                                        "CFBundleIdentifier": IDENTIFIER}))
        candidate = Path(scratch) / "SendPlayer"
        subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", "-module-cache-path",
                        str(Path(scratch) / "modules"), *(str(ROOT / name) for name in SOURCES),
                        "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT",
                        "-Xlinker", "__info_plist", "-Xlinker", str(info),
                        "-o", str(candidate)], check=True)
        output = Path(stage) / "SendPlayer"
        shutil.copyfile(candidate, output)
        output.chmod(0o700)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", identity, "--options", "runtime",
                        "--identifier", IDENTIFIER, str(output)], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(output)], check=True)
        output.replace(AUDIO / "SendPlayer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--identity', default='-', help='Optional signing identity for a trusted local build.')
    install(parser.parse_args().identity)
    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "room.py"), "--restart"], check=True)
