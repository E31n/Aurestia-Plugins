"""Starts a plugin with what the app put into its environment."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .server import Server
from .source import Source


@dataclass
class Setup:
    port: int
    data: Path
    settings: dict[str, str] = field(default_factory=dict)


def run(make: Callable[[Setup], Source]) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    port = os.environ.get("AURESTIA_PLUGIN_PORT", "")
    if not port.isdigit():
        raise SystemExit("Aurestia starts this program. Put its folder into the plugin folder and switch it on there.")
    setup = Setup(
        port=int(port),
        data=Path(os.environ.get("AURESTIA_PLUGIN_DATA") or "data"),
        settings=json.loads(os.environ.get("AURESTIA_PLUGIN_SETTINGS") or "{}"),
    )
    source = make(setup)
    # The token keeps everybody else on this computer out.
    server = Server(("127.0.0.1", setup.port), source, os.environ.get("AURESTIA_PLUGIN_TOKEN") or None)
    source.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
