import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from catalog import build, ROOT


class CatalogTest(unittest.TestCase):
    def test_release_is_consistent(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            build("1.2.0", out)
            manifest = json.loads((out / "aurestia.plugin").read_bytes())
            self.assertEqual(manifest["schemaVersion"], 1)
            self.assertEqual(manifest["version"], "1.2.0")
            for plugin in manifest["plugins"]:
                key = plugin["id"]
                path = out / plugin["asset"]
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), plugin["sha256"])
                with zipfile.ZipFile(path) as z:
                    self.assertEqual(z.namelist(), [key + "/plugin.json", key + "/main.js"])
                    meta = json.loads(z.read(key + "/plugin.json"))
                    self.assertEqual(meta["name"], plugin["title"])
                    for field in ("id", "version", "description", "hosts", "author"):
                        self.assertEqual(meta[field], plugin[field])
            self.assertEqual({p["id"] for p in manifest["plugins"]},
                             {p.name for p in (ROOT / "plugins").iterdir() if p.is_dir()})
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            build("1.2.0", out)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})

    def test_rejects_wrong_folder_and_native_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plugin = root / "plugins" / "radio"
            plugin.mkdir(parents=True)
            for meta in (dict(id="other", main="main.js"), dict(id="radio", run=["exec"])):
                (plugin / "plugin.json").write_text(json.dumps(meta))
                with self.assertRaises(ValueError):
                    build("1.2.0", root / "out", root / "plugins")
                self.assertFalse((root / "out" / "aurestia.plugin").exists())
