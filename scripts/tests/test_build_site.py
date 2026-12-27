"""Build the real website offline and check what would go public. — Claude Opus 5.6"""
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_site

ROOT = Path(__file__).resolve().parents[2]


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links, self.ids, self.gongs, self.shapes = [], [], [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if "data-gong" in attrs:
            self.gongs.append((attrs["data-gong"], attrs["href"]))
        if tag == "use":
            self.shapes.append(attrs["href"][1:])
        for name in ("href", "src"):
            if attrs.get(name):
                self.links.append(attrs[name])


class SiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.out = Path(cls.temp.name) / "site"
        build_site.build(cls.out)
        cls.html = (cls.out / "index.html").read_text(encoding="utf-8")
        cls.page = Page(cls.html)
        cls.tracks = json.loads((ROOT / "assets/rotation.json").read_bytes())["tracks"]

    def test_every_gong_plays_without_the_script(self):
        self.assertEqual({key for key, _ in self.page.gongs}, {track["id"] for track in self.tracks})
        self.assertEqual(len(self.page.gongs), len(self.tracks))
        for _, sound in self.page.gongs:
            self.assertTrue((self.out / sound).is_file(), sound)

    def test_the_script_gets_both_strikes_and_nothing_extra(self):
        data = re.search(r'id="catalogue">(.*?)</script>', self.html, re.S).group(1)
        gongs = json.loads(data)
        settings = {hit["file"]: hit for track in self.tracks for hit in track["strikes"]}
        for gong in gongs:
            self.assertEqual(set(gong), {"id", "name", "maker", "about", "cents", "hits"})
            self.assertEqual(len(gong["hits"]), 2)
            for hit in gong["hits"]:
                self.assertEqual(set(hit), {"file", "wave", "gain", "upCents"})
                self.assertEqual(hit["gain"], settings[hit["file"]]["gainDb"])
                self.assertEqual(hit["upCents"], settings[hit["file"]]["upCents"])
                self.assertTrue((self.out / "gongs" / (hit["file"] + ".mp3")).is_file())

    def test_every_gong_can_be_found_by_kind_and_place(self):
        hung = re.findall(r'data-kind="([^"]*)" data-place="([^"]*)"', self.html)
        self.assertEqual(len(hung), len(self.tracks))
        kinds = re.findall(r'name="kind" value="([^"]*)"', self.html)
        self.assertEqual(len(kinds), len(set(kinds)))
        self.assertEqual(set(kinds), {"", *(kind for kind, _ in hung)})
        places = dict(re.findall(r'<option value="([^"]+)">[^<]*\((\d+)\)</option>', self.html))
        found = [place for _, place in hung if place]
        self.assertEqual(places, {place: str(found.count(place)) for place in found})
        # A new country in the catalogue needs a line in PLACES, or nobody can choose it.
        for track in self.tracks:
            if " · " in track["subtitle"]:
                self.assertTrue(build_site.place_of(track["subtitle"]), track["subtitle"])

    def test_descriptions_become_the_right_drawing_and_place(self):
        for words, shape, place in (("Japan · mokugyō wood drum", "wood", "Japan"), ("Java · kempul", "gong", "Indonesia"),
                                    ("Hammered bell plate", "gong", ""), ("Cast bell in a stone chapel", "bell", ""),
                                    ("Vietnam · đàn đá stone bars", "bars", "Vietnam"), ("India · temple ghanta", "bell", "India"),
                                    ("Low Burmese knob gong", "gong", "Myanmar"), ("Temple bowl on a drumhead", "bowl", "")):
            self.assertEqual((build_site.shape_of(words), build_site.place_of(words)), (shape, place), words)

    def test_controls_wait_for_the_script(self):
        # Without it they'd do nothing, and every gong is still a plain link.
        self.assertRegex(self.html, r'<div class="tools" id="tools" hidden>')
        self.assertRegex(self.html, r'<input id="match" type="range" min="0" max="100" value="100"')

    def test_links_ids_and_drawings_exist(self):
        self.assertEqual(len(self.page.ids), len(set(self.page.ids)))
        self.assertLessEqual(set(self.page.shapes), set(self.page.ids))
        self.assertEqual(set(self.page.shapes), {"gong", "bell", "bowl", "drum", "wood", "bars", "handpan", "chime"})
        for link in self.page.links:
            if link.startswith("#"):
                self.assertIn(link[1:], self.page.ids)
            elif not link.startswith("https://"):
                self.assertTrue((self.out / link.split("?")[0]).is_file(), link)
        script = (self.out / "site.js").read_text(encoding="utf-8")
        for name in re.findall(r"\$\('#([\w-]+)'\)", script):
            self.assertIn(name, self.page.ids)

    def test_nothing_loads_from_another_site_or_this_mac(self):
        for name in ("site.js", "site.css"):
            text = (self.out / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https?://|//localhost|@import")
        self.assertIn("connect-src 'self'", self.html)
        self.assertNotIn("autoplay", self.html)

    def test_private_or_unexpected_files_stop_the_build(self):
        with self.copy() as root:
            # Private choices beside the public files never travel.
            (root / "assets/stars.json").write_text('["T01"]')
            (root / "user-preferences.md").write_text("private")
            (root / "site/notes.txt").write_text("private")
            build_site.build(root / "clean", root)
            self.assertFalse(any("stars" in p.name or "private" in p.name or p.name == "notes.txt"
                                 for p in (root / "clean").rglob("*")))
            page = root / "site/index.html"
            page.write_text(page.read_text(encoding="utf-8").replace("</main>", "/Users/someone</main>"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "/Users/"):
                build_site.build(root / "leak", root)
            with self.assertRaises(FileExistsError):
                build_site.build(root / "clean", root)

    def test_unsafe_names_are_rejected(self):
        for name in ("../outside", "a/b", "", "x.mp3", "naïve"):
            with self.assertRaises(ValueError):
                build_site.plain(name)

    def copy(self):
        """A second repository with the public sources and none of the private ones. — Claude Opus 5.6"""
        temp = TemporaryDirectory()
        root = Path(temp.name)
        (root / "assets").mkdir()
        shutil.copytree(ROOT / "site", root / "site")
        shutil.copy(ROOT / "assets/rotation.json", root / "assets/rotation.json")
        (root / "assets/packs").symlink_to(ROOT / "assets/packs")

        class Copy:
            def __enter__(self):
                return root

            def __exit__(self, *_):
                temp.cleanup()
        return Copy()


if __name__ == "__main__":
    unittest.main()
