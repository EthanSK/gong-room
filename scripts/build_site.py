"""Build the public Gong Room website from the same catalogue and packs the skill uses.

    python3 scripts/build_site.py _site

Nothing is copied by folder. Only the files named here can leave the repository, so a
star list or a private note sitting beside them can't end up online. — Claude Opus 5.6
"""
from collections import Counter
from hashlib import sha256
from html import escape
from pathlib import Path
from zipfile import ZipFile
import subprocess
import argparse
import json
import re

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("index.html", "404.html", "site.css", "site.js", "icon.svg")
RACKS = {"wood-and-bronze": "Wood and bronze", "regions": "Across Asia", "after-stars": "Water and wood",
         "originals": "Originals", "temples": "Temple set"}
# The first words found in a description decide its drawing. A bell plate is flat like a
# gong, and a bell in a stone chapel is still a bell, so the order matters. — Claude Opus 5.6
SHAPES = (("bell plate", "gong"), ("bowl", "bowl"), ("bell", "bell"), ("ghanta", "bell"),
          ("wood drum", "wood"), ("wooden temple drum", "wood"), ("drum", "drum"), ("handpan", "handpan"),
          ("xylophone", "bars"), ("saron", "bars"), ("stone bars", "bars"), ("stone chime", "chime"), ("basalt", "chime"))
# Drawings grouped the way someone would look for them.
KINDS = {"Gongs": ("gong",), "Bells": ("bell",), "Bowls": ("bowl",), "Drums": ("drum", "wood"),
         "Bars and chimes": ("bars", "chime"), "Handpans": ("handpan",)}
# How each place starts in a description, such as Java or Javanese for Indonesia.
PLACES = {"Cambodia": ("cambodia",), "China": ("china", "chinese"), "Himalayas": ("himalaya",), "India": ("india",),
          "Indonesia": ("indonesia", "java", "bali"), "Japan": ("japan",), "Korea": ("korea",),
          "Myanmar": ("myanmar", "burmese"), "Philippines": ("philippine", "mindanao"), "Thailand": ("thai",),
          "Vietnam": ("vietnam",)}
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
    pages["site.js"] = (root / "site/variation.js").read_text(encoding="utf-8") + "\n" + pages["site.js"]
    volume = str(round(100 * rotation["volume"]))
    # The great gong should sound like one, even as a plain link.
    first = next(track for track in tracks if shape_of(track["subtitle"]) == "gong")
    values = {"{{COUNT}}": str(len(tracks)), "{{VOLUME}}": volume,
              "{{FIRST}}": escape(first["strikes"][0]["file"]),
              "{{CSS}}": versioned("site.css", pages), "{{JS}}": versioned("site.js", pages),
              "<!--KINDS-->": kinds(tracks), "<!--PLACES-->": places(tracks),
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
        title = escape(RACKS.get(pack, pack.replace("-", " ").capitalize()))
        new = " <em>New</em>" if all(track["new"] for track in group) else ""
        html.append(f'      <div class="set"><h3 class="rack-title">{title}{new} <span>{len(group)}</span></h3>\n      <ul class="rack">')
        html.extend(hanging(track) for track in group)
        html.append("      </ul></div>")
    return "\n".join(html)


def kinds(tracks):
    """A picture button for each kind of instrument. — Claude Opus 5.6"""
    counts = Counter(kind_of(track["subtitle"]) for track in tracks)
    html = [kind_button("", "All", "", len(tracks), " checked")]
    html.extend(kind_button(kind, kind, f'<svg aria-hidden="true" focusable="false"><use href="#{shapes[0]}"/></svg>', counts[kind])
                for kind, shapes in KINDS.items() if counts[kind])
    return "\n".join(html)


def kind_button(value, words, picture, count, checked=""):
    return (f'          <label><input type="radio" name="kind" value="{escape(value)}"{checked}>'
            f'<span>{picture}{escape(words)} <small>{count}</small></span></label>')


def places(tracks):
    counts = Counter(place_of(track["subtitle"]) for track in tracks)
    return "".join(f'<option value="{place}">{place} ({counts[place]})</option>' for place in PLACES if counts[place])


def hanging(track):
    # Longer rings come from bigger gongs. The rest only stops a row looking stamped out.
    ring = max(hit["duration"] for hit in track["strikes"])
    size = round(62 + 5.2 * min(ring, 10))
    odd = sha256(track["id"].encode()).digest()
    style = f"--size:{size}px;--drop:{20 + odd[0] % 5 * 5}px;--tone:{odd[1] % 5 * 11}%"
    shape = shape_of(track["subtitle"])
    return (f'        <li><a class="gong" data-gong="{escape(track["id"])}" data-maker="{escape(track["maker"])}" '
            f'data-kind="{kind_of(track["subtitle"])}" data-place="{place_of(track["subtitle"])}" '
            f'href="gongs/{plain(track["strikes"][0]["file"])}.mp3" style="{style}">'
            f'<span class="hang" data-shape="{shape}"><svg aria-hidden="true" focusable="false"><use href="#{shape}"/></svg>'
            f'<span class="halo"></span></span>'
            f'<span class="words"><strong>{escape(track["name"])}</strong> <small>{escape(track["subtitle"])}</small> '
            f'<small class="maker">{escape(track["maker"])}</small></span></a></li>')


def shape_of(subtitle):
    """Draw what the description says it is. — Claude Opus 5.6"""
    return next((shape for words, shape in SHAPES if words in subtitle.lower()), "gong")


def kind_of(subtitle):
    return next(kind for kind, shapes in KINDS.items() if shape_of(subtitle) in shapes)


def place_of(subtitle):
    """Say where the idea came from, or nothing if the description doesn't. — Claude Opus 5.6"""
    words = re.findall(r"\w+", subtitle.lower())
    return next((place for place, starts in PLACES.items() if any(word.startswith(starts) for word in words)), "")


def catalogue(tracks):
    """Name each public field, so a new private one never tags along. The gain comes from
    loudness.py, so the page never has to measure anything. — Claude Opus 5.6"""
    data = [dict(id=track["id"], name=track["name"], maker=track["maker"], about=track["subtitle"], cents=track["cents"],
                 hits=[dict(file=hit["file"], wave=hit["wave"], gain=hit["gainDb"], upCents=hit["upCents"])
                       for hit in track["strikes"]])
            for track in tracks]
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
        elif name.endswith(".html") and re.search(rb"\{\{|<!--[A-Z]", data):
            raise ValueError(f"{name} still has a blank to fill in")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the public Gong Room website.")
    parser.add_argument("out", type=Path, help="a new or empty folder")
    out = parser.parse_args().out
    print(f"{build(out)} gongs hung in {out}")
