"""Build Aurestia release archives and the installation catalog. No network access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("Use a numeric major.minor.patch version")
    return value


def archive(path, folders):
    with zipfile.ZipFile(path, "w") as output:
        for folder in folders:
            for name, limit in [("plugin.json", 65536), ("main.js", 2 * 1024 * 1024)]:
                file = folder / name
                if file.is_symlink() or not file.is_file():
                    raise ValueError(f"Missing or linked file: {file}")
                content = file.read_text(encoding="utf-8").encode()
                if not content.strip() or len(content) > limit:
                    raise ValueError(f"Invalid length: {file}")
                item = zipfile.ZipInfo(f"{folder.name}/{name}")
                item.create_system = 3
                item.external_attr = 0o100644 << 16
                output.writestr(item, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(release, out, root=ROOT / "plugins"):
    version(release)
    folders = sorted(p for p in root.iterdir() if p.is_dir())
    if not 1 <= len(folders) <= 100 or len({f.name.lower() for f in folders}) != len(folders):
        raise ValueError("Provide 1 to 100 distinct plugin folders")
    out.mkdir(parents=True, exist_ok=True)
    entries = []
    for folder in folders:
        if folder.is_symlink() or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,63}", folder.name) or folder.name.endswith("."):
            raise ValueError(f"Invalid plugin folder: {folder}")
        meta = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
        if meta["id"] != folder.name or meta.get("main") != "main.js" or meta.get("run"):
            raise ValueError(f"Expected a matching script manifest: {folder.name}")
        fields = [meta["name"], meta.get("description", ""), meta.get("author", "")]
        hosts = meta.get("hosts", [])
        if not isinstance(hosts, list) or len(hosts) > 64 or not fields[0].strip() or any(
            not isinstance(v, str) or len(v) > 300 or not all(c.isprintable() for c in v)
            for v in fields + hosts
        ):
            raise ValueError(f"Invalid catalog fields: {folder.name}")
        asset = f"{folder.name}-{version(meta['version'])}.zip"
        digest = archive(out / asset, [folder])
        entries.append(dict(id=folder.name, title=fields[0], description=fields[1], author=fields[2],
                            version=meta["version"], hosts=hosts, asset=asset, sha256=digest))
    data = json.dumps(dict(schemaVersion=1, version=release, plugins=entries), ensure_ascii=False, indent=2) + "\n"
    if len(data.encode()) > 256 * 1024:
        raise ValueError("Catalog exceeds 256 KiB")
    (out / "aurestia.plugin").write_bytes(data.encode())
    archive(out / f"aurestia-plugins-all-{release}.zip", folders)
    (out / "LICENSE").write_bytes((ROOT / "LICENSE").read_bytes())
    return entries


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", type=version)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    for plugin in build(args.version, args.out):
        print(plugin["asset"], plugin["sha256"])
