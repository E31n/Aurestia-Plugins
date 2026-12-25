"""YouTube Music without an account, and Metal Scar Radio, whose songs are published there."""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from ytmusicapi import YTMusic
from ytmusicapi.exceptions import YTMusicError

from .catalogue import Catalogue
from .source import PluginError, Source, track

log = logging.getLogger(__name__)
VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
METAL_SCAR = "UC_wSsatRjjuF1xPlN9mtAPw"


def picture(thumbnails: list[dict[str, Any]] | None, side: int = 544) -> str | None:
    """The address carries the size, so a large one can be asked for."""
    if not thumbnails:
        return None
    url = thumbnails[-1]["url"]
    return re.sub(r"=w\d+-h\d+.*$", f"=w{side}-h{side}-l90-rj", url)


def codec_of(name: str) -> str:
    if name.startswith("mp4a.40.2"):
        return "aac"
    if name.startswith("mp4a"):
        return "heAac"
    return name if name in ("opus", "vorbis", "mp3", "flac") else "other"


def choose(formats: list[dict[str, Any]], max_kbps: int | None, accept: list[str]) -> dict[str, Any]:
    """The best sound the app can play within its limit. If nothing is small enough, the smallest."""
    sound = [
        item
        for item in formats
        if item.get("acodec") not in (None, "none")
        and item.get("vcodec") in (None, "none")
        and item.get("protocol") in ("https", "http")
        and item.get("url")
    ]
    wanted = {name.casefold() for name in accept}
    playable = [item for item in sound if not wanted or codec_of(item["acodec"]).casefold() in wanted]
    if not playable:
        raise PluginError("unavailable", "this song has no sound the app can play")
    fits = [item for item in playable if not max_kbps or (item.get("abr") or 0) <= max_kbps]
    if fits:
        return max(fits, key=lambda item: (item.get("abr") or 0, codec_of(item["acodec"]) == "opus"))
    return min(playable, key=lambda item: item.get("abr") or 0)


class Player:
    """Addresses of the sound. They hold for hours, so one is asked for only once."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._known: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def formats(self, video: str) -> list[dict[str, Any]]:
        if not VIDEO.fullmatch(video):
            raise PluginError("notFound", "no such song")
        with self._lock:
            until, formats = self._known.get(video, (0.0, []))
        if until > time.time():
            return formats
        options = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True, "socket_timeout": 8}
        try:
            with yt_dlp.YoutubeDL(options) as reader:
                info = reader.extract_info(f"https://music.youtube.com/watch?v={video}", download=False)
        except yt_dlp.utils.DownloadError as error:
            log.info("%s: %s", video, error)
            raise PluginError("unavailable", "YouTube does not play this song here") from error
        formats = info.get("formats") or []
        # Five minutes less than the shortest promise in the addresses.
        ends = [int(parse_qs(urlsplit(f.get("url") or "").query).get("expire", ["0"])[0]) for f in formats]
        until = min([end for end in ends if end], default=time.time() + 600) - 300
        with self._lock:
            if len(self._known) > 200:
                self._known.clear()
            self._known[video] = (until, formats)
        return formats

    def stream(self, video: str, max_kbps: int | None, accept: list[str]) -> dict[str, Any]:
        best = choose(self.formats(video), max_kbps, accept)
        ends = parse_qs(urlsplit(best["url"]).query).get("expire")
        agent = (best.get("http_headers") or {}).get("User-Agent")
        return {
            "url": best["url"],
            "headers": {"User-Agent": agent} if agent else {},
            "mime": f"audio/{'webm' if best.get('ext') == 'webm' else 'mp4'}",
            "codec": codec_of(best["acodec"]),
            "bitrateKbps": round(best.get("abr") or 0) or None,
            "supportsRange": True,
            "contentLength": best.get("filesize"),
            "expiresAt": int(ends[0]) * 1000 if ends else None,
        }


class YouTube(Source):
    """What both sources share."""

    def __init__(self, player: Player):
        self._player = player
        self._local = threading.local()

    @property
    def _music(self) -> YTMusic:
        # Its session is not meant for several threads.
        if not hasattr(self._local, "music"):
            self._local.music = YTMusic()
        return self._local.music

    def _ask(self, what: str, *args: Any, **more: Any) -> Any:
        try:
            return getattr(self._music, what)(*args, **more)
        except YTMusicError as error:
            raise PluginError("notFound", "YouTube Music does not have this") from error
        except (OSError, KeyError, TypeError, IndexError, ValueError) as error:
            log.info("%s failed: %r", what, error)
            raise PluginError("unavailable", "YouTube Music did not answer as expected") from error

    def stream(self, id: str, max_kbps: int | None, accept: list[str]) -> dict[str, Any]:
        return self._player.stream(id, max_kbps, accept)

    def lyrics(self, id: str) -> list[dict[str, Any]]:
        page = self._ask("get_watch_playlist", id, limit=1).get("lyrics")
        found = page and self._ask("get_lyrics", page, timestamps=True)
        if not found:
            return []
        lines = found["lyrics"]
        if isinstance(lines, str):
            return [{"format": "plain", "lang": None, "layer": "main", "body": lines}]
        body = "\n".join(
            f"[{line.start_time // 60000:02}:{line.start_time % 60000 / 1000:05.2f}]{line.text}" for line in lines
        )
        return [{"format": "lrc", "lang": None, "layer": "main", "body": body}]


def names(people: list[dict[str, Any]] | None) -> list[str]:
    return [person["name"] for person in people or [] if person.get("name")] or ["Unknown artist"]


def song(item: dict[str, Any], **more: Any) -> dict[str, Any] | None:
    """A song of YouTube Music as the app wants it. `None` when it cannot be played."""
    if not item.get("videoId") or item.get("isAvailable") is False:
        return None
    album = item.get("album")
    seconds = item.get("duration_seconds")
    known = {
        "album": album.get("name") if isinstance(album, dict) else album,
        "trackNo": item.get("trackNumber"),
        "durationMs": seconds * 1000 if seconds else None,
        "coverUrl": picture(item.get("thumbnails") or item.get("thumbnail")),
        "codec": "opus",
    }
    return track(item["videoId"], item["title"], names(item.get("artists")), **(known | more))


class YouTubeMusic(YouTube):
    path = "youtube-music"
    id = "aurestia.youtube-music"
    name = "YouTube Music"
    capabilities = ("search", "stream", "lyrics", "similar")

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        found = self._ask("search", query, filter="songs", limit=min(limit, 100))
        return [made for item in found if (made := song(item))][:limit]

    def track(self, id: str) -> dict[str, Any]:
        for item in self._ask("get_watch_playlist", id, limit=1)["tracks"]:
            if item.get("videoId") == id and (made := song(item | {"duration_seconds": seconds_of(item.get("length"))})):
                return made
        raise PluginError("notFound", "no such song")

    def album(self, id: str) -> dict[str, Any]:
        return {"tracks": album_tracks(self._ask("get_album", id))}

    def artist(self, id: str) -> dict[str, Any]:
        top = self._ask("get_artist", id).get("songs") or {}
        return {"tracks": [made for item in top.get("results", []) if (made := song(item))]}

    def similar(self, id: str, limit: int) -> list[dict[str, Any]]:
        near = self._ask("get_watch_playlist", id, radio=True, limit=min(limit + 1, 100))["tracks"]
        ids = [item["videoId"] for item in near if item.get("videoId") and item["videoId"] != id][:limit]
        return [{"id": video, "score": round(1 - place / (len(ids) + 1), 3)} for place, video in enumerate(ids)]


def seconds_of(length: str | None) -> int | None:
    if not length or not re.fullmatch(r"[\d:]+", length):
        return None
    total = 0
    for part in length.split(":"):
        total = total * 60 + int(part)
    return total


def album_tracks(album: dict[str, Any]) -> list[dict[str, Any]]:
    year = album.get("year")
    shared = {
        "album": album["title"],
        "albumArtist": names(album.get("artists"))[0],
        "coverUrl": picture(album.get("thumbnails")),
        "year": int(year) if year and str(year).isdigit() else None,
    }
    return [made for item in album.get("tracks", []) if (made := song(item, **shared))]


class MetalScar(YouTube):
    path = "metal-scar"
    id = "aurestia.metal-scar"
    name = "Metal Scar Radio"
    capabilities = ("search", "stream", "lyrics")
    indexable = True

    def __init__(self, player: Player, folder: Path):
        super().__init__(player)
        self._songs = Catalogue(folder / "metal-scar.json", self._load)

    def _load(self) -> list[dict[str, Any]]:
        page = self._ask("get_artist", METAL_SCAR)
        releases: list[dict[str, Any]] = []
        for kind in ("albums", "singles"):
            part = page.get(kind) or {}
            if part.get("browseId") and part.get("params"):
                releases += self._ask("get_artist_albums", part["browseId"], part["params"], limit=None)
            else:
                releases += part.get("results", [])
        with ThreadPoolExecutor(3) as pool:
            albums = list(pool.map(lambda item: album_tracks(self._ask("get_album", item["browseId"])), releases))
        # A single often comes again on the album. Albums stand first, so theirs stays.
        out: dict[tuple[str, int], dict[str, Any]] = {}
        for item in (item for album in albums for item in album):
            out.setdefault((item["title"].casefold(), item.get("durationMs", 0) // 3000), item)
        return list(out.values())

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
