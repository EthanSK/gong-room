"""Build the public Gong Room website from the same catalogue and packs the skill uses.

    python3 scripts/build_site.py _site

Nothing is copied by folder. Only the files named here can leave the repository, so a
star list or a private note sitting beside them can't end up online. — Claude Opus 5.6
"""
from hashlib import sha256
from html import escape
from pathlib import Path
from zipfile import ZipFile
import subprocess
import argparse
import json

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("index.html", "404.html", "site.css", "site.js", "icon.svg")
RACKS = {"regions": "Across Asia", "after-stars": "Water and wood", "originals": "Originals", "temples": "Temple set"}
# Words that only belong on someone's own Mac. — Claude Opus 5.6
PRIVATE = ("/Users/", "/home/", "stars.json", "user-preferences", "127.0.0.1", "localhost", "send-sound-history")


def build(out, root=ROOT):
    """Write a complete site into a new or empty folder. — Claude Opus 5.6"""
    rotation = json.loads((root / "assets/rotation.json").read_bytes())
    tracks = sorted(rotation["tracks"], key=lambda track: track["number"])
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError(f"{out} isn’t empty. Choose a new folder.")
    strikes(root, tracks, out / "gongs")
    pages = {name: (root / "site" / name).read_text(encoding="utf-8") for name in PAGES}
    volume = str(round(100 * rotation["volume"]))
    values = {"{{COUNT}}": str(len(tracks)), "{{VOLUME}}": volume,
              "{{FIRST}}": escape(tracks[0]["strikes"][0]["file"]),
              "{{CSS}}": versioned("site.css", pages), "{{JS}}": versioned("site.js", pages),
              "<!--RACKS-->": racks(tracks), "<!--CATALOGUE-->": catalogue(tracks)}
    for name, text in pages.items():
        if name.endswith(".html"):
            for token, value in values.items():
                text = text.replace(token, value)
        (out / name).write_text(text, encoding="utf-8")
    subprocess.run(["/usr/bin/swift", str(ROOT / "scripts/Preview.swift"), str(out/"preview.png")], check=True)
    check(out, tracks)
    return len(tracks)


def strikes(root, tracks, folder):
    """Copy each strike's MP3 out of its pack. The full-quality WAVs stay in the repository. — Claude Opus 5.6"""
    folder.mkdir()
    for pack in sorted({track["pack"] for track in tracks}):
        with ZipFile(root / "assets/packs" / (plain(pack) + ".zip")) as archive:
            for track in tracks:
                if track["pack"] == pack:
                    for hit in track["strikes"]:
                        name = plain(hit["file"]) + ".mp3"
                        (folder / name).write_bytes(archive.read(name))


def plain(name):
    """Names become files and web addresses, so allow nothing but a simple name. — Claude Opus 5.6"""
    if not name.replace("-", "").isalnum() or not name.isascii():
        raise ValueError(f"Unexpected name {name!r}")
    return name


def versioned(name, pages):
    """A changed file gets a new address, so a returning visitor never mixes old and new. — Claude Opus 5.6"""
    return f"{name}?v={sha256(pages[name].encode()).hexdigest()[:12]}"


def racks(tracks):
    """Hang every gong as a link to its sound, so the page works before its script does. — Claude Opus 5.6"""
    html = []
    for pack in dict.fromkeys(track["pack"] for track in tracks):
        group = [track for track in tracks if track["pack"] == pack]
        title = RACKS.get(pack, pack.replace("-", " ").capitalize())
        html.append(f'      <h3 class="rack-title">{escape(title)} <span>{len(group)}</span></h3>\n      <ul class="rack">')
        html.extend(hanging(track) for track in group)
        html.append("      </ul>")
    return "\n".join(html)


def hanging(track):
    # Longer rings come from bigger gongs. The rest only stops a row looking stamped out.
    ring = max(hit["duration"] for hit in track["strikes"])
    size = round(62 + 5.2 * min(ring, 10))
    odd = sha256(track["id"].encode()).digest()
    style = f"--size:{size}px;--drop:{20 + odd[0] % 5 * 5}px;--tone:{odd[1] % 5 * 11}%"
    shape = shape_of(track["subtitle"])
    return (f'        <li><a class="gong" data-gong="{escape(track["id"])}" data-maker="{escape(track["maker"])}" '
            f'href="gongs/{plain(track["strikes"][0]["file"])}.mp3" style="{style}">'
            f'<span class="hang" data-shape="{shape}"><svg aria-hidden="true" focusable="false"><use href="#{shape}"/></svg>'
            f'<span class="halo"></span></span>'
            f'<span class="words"><strong>{escape(track["name"])}</strong> <small>{escape(track["subtitle"])}</small> '
            f'<small class="maker">{escape(track["maker"])}</small></span></a></li>')


def shape_of(subtitle):
    """Draw what the description says it is. A bell plate is flat like a gong, and a
    bell in a stone chapel is still a bell, so the order matters. — Claude Opus 5.6"""
    words = subtitle.lower()
    for word, shape in (("bell plate", "gong"), ("bowl", "bowl"), ("bell", "bell"), ("drum", "drum"),
                        ("handpan", "handpan"), ("stone chime", "chime"), ("basalt", "chime")):
        if word in words:
            return shape
    return "gong"


def catalogue(tracks):
    """Name each public field, so a new private one never tags along. — Claude Opus 5.6"""
    data = [dict(id=track["id"], name=track["name"], maker=track["maker"], about=track["subtitle"], cents=track["cents"],
                 hits=[dict(file=hit["file"], wave=hit["wave"]) for hit in track["strikes"]]) for track in tracks]
    # An escaped < can't close the script tag that holds this.
    return json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")


def check(out, tracks):
    """Refuse to publish anything missing, unexpected, unfilled or private. — Claude Opus 5.6"""
    expected = set(PAGES) | {"preview.png"} | {f"gongs/{hit['file']}.mp3" for track in tracks for hit in track["strikes"]}
    found = {str(path.relative_to(out)) for path in out.rglob("*") if not path.is_dir()}
    if found != expected:
        raise ValueError(f"Unexpected website files: {sorted(found ^ expected)}")
    for name in sorted(found):
        data = (out / name).read_bytes()
        leaked = [word for word in PRIVATE if word.encode() in data]
        if leaked:
            raise ValueError(f"{name} contains {leaked}")
        if name.endswith(".mp3"):
            if not (data.startswith(b"ID3") or data[:1] == b"\xff"):
                raise ValueError(f"{name} isn’t an MP3")
        elif name.endswith(".html") and (b"{{" in data or b"<!--RACKS" in data or b"<!--CATALOGUE" in data):
            raise ValueError(f"{name} still has a blank to fill in")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the public Gong Room website.")
    parser.add_argument("out", type=Path, help="a new or empty folder")
    out = parser.parse_args().out
    print(f"{build(out)} gongs hung in {out}")
