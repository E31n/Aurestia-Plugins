"""Puts plugins into the plugin folder of Aurestia: `python install.py [name ...] [--to FOLDER]`."""

import argparse
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).parent


def plugin_folder() -> Path:
    if sys.platform == "win32":
        root = Path(os.environ["APPDATA"]) / "Aurestia" / "config"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "Aurestia" / "config"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "aurestia"
    return root / "plugins"


def install(name: str, folder: Path) -> Path:
    """Each one gets a copy of what they share, so that a folder can be passed on by itself."""
    to = folder / name
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(HERE / "plugins" / name, to, dirs_exist_ok=True, ignore=skip)
    shutil.copytree(HERE / "shared" / "aurestia_plugin", to / "aurestia_plugin", dirs_exist_ok=True, ignore=skip)
    return to


def main() -> None:
    names = sorted(entry.name for entry in (HERE / "plugins").iterdir() if (entry / "plugin.json").is_file())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", help=f"some of {', '.join(names)}; all of them without a name")
    parser.add_argument("--to", type=Path, default=None, help="another plugin folder")
    args = parser.parse_args()
    unknown = set(args.names) - set(names)
    if unknown:
        parser.error(f"there is no {', '.join(sorted(unknown))}")
    folder = args.to or plugin_folder()
    for name in args.names or names:
        print(install(name, folder))


if __name__ == "__main__":
    main()
