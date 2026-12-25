# /// script
# requires-python = ">=3.12"
# dependencies = ["requests>=2.32"]
# ///
"""Monster Siren Records, from the same public address its own site uses."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from aurestia_plugin.catalogue import Catalogue
from aurestia_plugin.run import Setup, run
from aurestia_plugin.source import PluginError, Source, track
from aurestia_plugin.web import Patient, get_json, get_text, session

API = "https://monster-siren.hypergryph.com/api"
CODECS = {"wav": ("wav", "audio/wav"), "mp3": ("mp3", "audio/mpeg"), "flac": ("flac", "audio/flac")}


class MonsterSiren(Source):
    id = "aurestia.monster-siren"
    name = "Monster Siren Records"
    capabilities = ("search", "stream", "lyrics")
    indexable = True

    def __init__(self, setup: Setup):
        self._http = session()
        self._details = Patient(lambda id: self._get(f"song/{id}", timeout=(20, 40)))
        self._songs = Catalogue(setup.data / "catalogue.json", self._load)

    def _get(self, path: str, **more: Any) -> Any:
        reply = get_json(self._http, f"{API}/{path}", **more)
        if not isinstance(reply, dict) or reply.get("code") != 0 or reply.get("data") is None:
            raise PluginError("notFound", "the site does not have this")
        return reply["data"]

    def _load(self) -> list[dict[str, Any]]:
        albums = {item["cid"]: item for item in self._get("albums", timeout=(8, 60))}
        songs = self._get("songs", timeout=(8, 60))["list"]
        # The site lists the newest first and does not say when. Songs of one album stand together, last one first.
        numbers: dict[str, int] = {}
        out = []
        for song in reversed(songs):
            album = albums.get(song["albumCid"], {})
            numbers[song["albumCid"]] = numbers.get(song["albumCid"], 0) + 1
            artists = song.get("artists") or song.get("artistes") or album.get("artistes") or ["Monster Siren Records"]
            out.append(
                track(
                    song["cid"],
                    song["name"].strip(),
                    [name.strip() for name in artists],
                    album=album.get("name"),
                    albumArtist=(album.get("artistes") or [None])[0],
                    trackNo=numbers[song["albumCid"]],
                    coverUrl=album.get("coverUrl"),
                )
            )
        return out

    def start(self) -> None:
        self._songs.refresh()

    def health(self) -> dict[str, Any]:
        return self._songs.health()

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        return self._songs.search(query, limit)

    def track(self, id: str) -> dict[str, Any]:
        return self._songs.one(id)

    def changes(self, cursor: str) -> dict[str, Any]:
        return self._songs.changes(cursor)

    def _song(self, id: str) -> dict[str, Any]:
        if not id.isdigit():
            raise PluginError("notFound", "no such song")
        return self._details.get(id)

    def stream(self, id: str, max_kbps: int | None, accept: list[str]) -> dict[str, Any]:
        # The address is signed and runs out, so it is kept for minutes only.
        url = self._song(id)["sourceUrl"]
        ending = urlsplit(url).path.rsplit(".", 1)[-1].lower()
        codec, mime = CODECS.get(ending, ("other", "application/octet-stream"))
        return {"url": url, "mime": mime, "codec": codec, "supportsRange": True}

    def lyrics(self, id: str) -> list[dict[str, Any]]:
        url = self._song(id).get("lyricUrl")
        if not url:
            return []
        return [{"format": "lrc", "lang": None, "layer": "main", "body": get_text(self._http, url)}]


if __name__ == "__main__":
    run(MonsterSiren)
