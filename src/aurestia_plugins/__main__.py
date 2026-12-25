from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from .catalogue import default_folder
from .monster_siren import MonsterSiren
from .server import Server
from .youtube import MetalScar, Player, YouTubeMusic


def main() -> None:
    parser = argparse.ArgumentParser(prog="aurestia-plugins", description="Sources for Aurestia on this computer.")
    parser.add_argument("--host", default="127.0.0.1", help="another address needs a token")
    parser.add_argument("--port", type=int, default=4780)
    parser.add_argument("--folder", type=Path, default=default_folder(), help="where the catalogues are kept")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    # Not an argument: those can be read by every program on the computer.
    token = os.environ.get("AURESTIA_PLUGINS_TOKEN") or None
    if args.host not in ("127.0.0.1", "localhost", "::1") and not token:
        parser.error("set AURESTIA_PLUGINS_TOKEN before opening the service to the network")

    player = Player()
    sources = [MonsterSiren(args.folder), MetalScar(player, args.folder), YouTubeMusic(player)]
    server = Server((args.host, args.port), sources, token)
    for source in sources:
        source.start()
        print(f"{source.name}: http://{args.host}:{server.server_port}/{source.path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
