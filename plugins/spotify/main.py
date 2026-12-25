# /// script
# requires-python = ">=3.12"
# dependencies = ["requests>=2.32", "yt-dlp", "ytmusicapi>=1.12"]
# ///
"""Spotify: what is in somebody's library there, through Spotify's own Web API.

Spotify gives other apps no sound. So a song is looked for on YouTube Music and played from there.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import os
import re
import secrets
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests
from aurestia_plugin.catalogue import Catalogue
from aurestia_plugin.run import Setup, run
from aurestia_plugin.source import Page, PluginError, Source, track
from aurestia_plugin.web import session
from aurestia_plugin.youtube import YouTubeMusic

log = logging.getLogger(__name__)
API = "https://api.spotify.com/v1"
ACCOUNTS = "https://accounts.spotify.com"
SCOPES = "user-library-read playlist-read-private playlist-read-collaborative"
ID = re.compile(r"[A-Za-z0-9]{22}")
CLIENT = re.compile(r"[0-9a-f]{32}")
SEARCH_PAGE = 10
LONGEST_WAIT_S = 30


class Account:
    """The sign-in: OAuth with PKCE, which needs no secret of the app."""

    def __init__(self, client: str, port: int, file: Path):
        self.client = client.strip()
        self.redirect = f"http://127.0.0.1:{port}/callback"
        self._file = file
        self._http = requests.Session()
        self._lock = threading.Lock()
        self._started: dict[str, tuple[str, float]] = {}
        self._access = ""
        self._until = 0.0
        self._refresh = ""
        try:
            kept = json.loads(file.read_text(encoding="utf-8"))
            if kept.get("client") == self.client:
                self._refresh = kept["refresh"]
        except (OSError, ValueError, KeyError):
            pass

    @property
    def signed_in(self) -> bool:
        return bool(self._refresh)

    def begin(self) -> str:
        """The address of Spotify's own sign-in page."""
        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(24)
        now = time.time()
        with self._lock:
            self._started = {key: value for key, value in self._started.items() if value[1] > now - 900}
            self._started[state] = (verifier, now)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        asked = {
            "client_id": self.client,
            "response_type": "code",
            "redirect_uri": self.redirect,
            "scope": SCOPES,
            "state": state,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
        return f"{ACCOUNTS}/authorize?{urlencode(asked)}"

    def finish(self, state: str, code: str) -> None:
        with self._lock:
            started = self._started.pop(state, None)
        if started is None or started[1] < time.time() - 900:
            raise PluginError("unauthorized", "This sign-in is too old. Start it again.")
        self._ask(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect,
                "client_id": self.client,
                "code_verifier": started[0],
            }
        )

    def _ask(self, form: dict[str, str]) -> None:
        try:
            reply = self._http.post(f"{ACCOUNTS}/api/token", data=form, timeout=(5, 12))
        except requests.RequestException as error:
            raise PluginError("unavailable", "Spotify did not answer") from error
        if reply.status_code in (400, 401):
            if form["grant_type"] == "refresh_token":
                self.sign_out()
            raise PluginError("unauthorized", "Spotify wants you to sign in again")
        try:
            reply.raise_for_status()
            answer = reply.json()
            self._access = answer["access_token"]
        except (requests.RequestException, ValueError, KeyError) as error:
            raise PluginError("unavailable", "Spotify did not answer as expected") from error
        self._until = time.time() + float(answer.get("expires_in", 3600)) - 60
        if answer.get("refresh_token"):
            self._refresh = answer["refresh_token"]
            self._keep()

    def _keep(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        fresh = self._file.with_suffix(".new")
        # Only for this user, from the first moment on.
        with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            json.dump({"client": self.client, "refresh": self._refresh}, out)
        fresh.replace(self._file)

    def sign_out(self) -> None:
        self._access = self._refresh = ""
        self._until = 0.0
        self._file.unlink(missing_ok=True)

    def token(self) -> str:
        with self._lock:
            if not self._refresh:
                raise PluginError("unauthorized", "Open the page of the Spotify plugin and sign in")
            if self._until < time.time():
                self._ask({"grant_type": "refresh_token", "refresh_token": self._refresh, "client_id": self.client})
            return self._access


def plain(text: str) -> str:
    """Without accents, brackets and signs, to compare titles from two places."""
    text = re.sub(r"\((feat|ft|with)[^)]*\)|\[[^]]*\]|- .*(remaster|version|mix|edit).*$", " ", text.casefold())
    text = unicodedata.normalize("NFKD", text)
    return " ".join(re.findall(r"\w+", "".join(c for c in text if not unicodedata.combining(c))))


def likeness(wanted: dict[str, Any], found: dict[str, Any]) -> float:
    """0 to 1: whether two entries are the same recording. The length says most, titles are written in many ways."""
    ours, theirs = plain(wanted["title"]), plain(found["title"])
    if not ours or not theirs:
        title = 1.0 if wanted["title"].casefold() == found["title"].casefold() else 0.0
    elif ours == theirs:
        title = 1.0
    else:
        a, b = set(ours.split()), set(theirs.split())
        title = len(a & b) / len(a | b)
    people = {plain(name) for name in wanted["artists"]} & {plain(name) for name in found["artists"]}
    apart = abs(wanted.get("durationMs", 0) - found.get("durationMs", 0)) / 1000
    length = max(0.0, 1 - max(0.0, apart - 2) / 10)
    return 0.4 * title + 0.2 * bool(people) + 0.4 * length


def song(item: dict[str, Any] | None, album: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """A track of Spotify as the app wants it. `None` for podcasts, local files and what is gone."""
    if not item or item.get("type", "track") != "track" or item.get("is_local") or not item.get("id"):
        return None
    album = album or item.get("album") or {}
    pictures = album.get("images") or []
    year = str(album.get("release_date") or "")[:4]
    return track(
        item["id"],
        item["name"],
        [person["name"] for person in item.get("artists") or [] if person.get("name")] or ["Unknown artist"],
        album=album.get("name"),
        albumArtist=((album.get("artists") or [{}])[0]).get("name"),
        discNo=item.get("disc_number"),
        trackNo=item.get("track_number"),
        year=int(year) if year.isdigit() else None,
        durationMs=item.get("duration_ms"),
        coverUrl=pictures[0]["url"] if pictures else None,
    )


class Spotify(Source):
    id = "aurestia.spotify"
    name = "Spotify"
    capabilities = ("search", "stream", "lyrics", "playlists")
    indexable = True

    def __init__(self, setup: Setup):
        self._account = Account(setup.settings.get("client_id", ""), setup.port, setup.data / "account.json")
        self._http = session()
        self._sound = YouTubeMusic()
        self._library = Catalogue(setup.data / "library.json", self._load, 1800)
        self._lists_file = setup.data / "playlists.json"
        self._lists: list[dict[str, Any]] = self._read(self._lists_file, [])
        self._matches_file = setup.data / "matches.json"
        self._matches: dict[str, str] = self._read(self._matches_file, {})
        self._seen: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _read(file: Path, otherwise: Any) -> Any:
        try:
            value = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return otherwise
        return value if isinstance(value, type(otherwise)) else otherwise

    @staticmethod
    def _write(file: Path, value: Any) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        fresh = file.with_suffix(".new")
        fresh.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        fresh.replace(file)

    def _get(self, path: str, patient: bool = False, **query: Any) -> dict[str, Any]:
        """`patient` is for the background. In a request the app would not wait that long."""
        url = path if path.startswith(f"{API}/") else f"{API}/{path}"
        while True:
            headers = {"Authorization": f"Bearer {self._account.token()}"}
            try:
                reply = self._http.get(url, params=query or None, headers=headers, timeout=(4, 8))
            except requests.RequestException as error:
                raise PluginError("unavailable", "Spotify did not answer") from error
            if reply.status_code != 429:
                break
            asked = reply.headers.get("Retry-After", "")
            wait = int(asked) if asked.isdigit() else 5
            if not patient or wait > LONGEST_WAIT_S:
                raise PluginError("rateLimited", "Spotify wants a break", wait * 1000)
            time.sleep(wait + 1)
        if reply.status_code == 401:
            raise PluginError("unauthorized", "Spotify wants you to sign in again")
        if reply.status_code == 403:
            raise PluginError(
                "unauthorized", "Spotify refused: the owner of the app needs Premium, and you must be one of its users"
            )
        if reply.status_code == 404:
            raise PluginError("notFound", "Spotify does not have this")
        try:
            reply.raise_for_status()
            return reply.json()
        except (requests.RequestException, ValueError) as error:
            raise PluginError("unavailable", f"Spotify answered {reply.status_code}") from error

    def _all(self, path: str, **query: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = self._get(path, patient=True, **query)
        while True:
            out += page.get("items") or []
            following = page.get("next")
            if not following:
                return out
            page = self._get(following, patient=True)

    def _load(self) -> list[dict[str, Any]]:
        """Liked songs, saved albums and the songs of the user's own playlists."""
        songs: dict[str, dict[str, Any]] = {}

        def add(item: dict[str, Any] | None) -> str | None:
            if item is None:
                return None
            songs.setdefault(item["id"], item)
            return item["id"]

        for entry in self._all("me/tracks", limit=50):
            made = song(entry.get("track") or entry.get("item"))
            add(made and made | {"liked": True})
        for entry in self._all("me/albums", limit=50):
            album = entry.get("album") or {}
            inside = album.get("tracks") or {}
            items = inside.get("items") or []
            if inside.get("next") and ID.fullmatch(album.get("id") or ""):
                items = self._all(f"albums/{album['id']}/tracks", limit=50)
            for item in items:
                add(song(item, album))
        lists = []
        for entry in self._all("me/playlists", limit=50):
            if not entry or not ID.fullmatch(entry.get("id") or ""):
                continue
            try:
                items = self._all(f"playlists/{entry['id']}/items", limit=50)
            except PluginError as error:
                # Spotify shows the songs of a playlist only to those who own it or work on it.
                log.info("a playlist stays out: %s", error.message)
                continue
            ids = [add(song(item.get("item") or item.get("track"))) for item in items]
            lists.append(
                {
                    "id": entry["id"],
                    "name": entry["name"],
                    "items": [id for id in ids if id],
                    "revision": entry.get("snapshot_id"),
                    "writable": False,
                }
            )
        self._lists = lists
        self._write(self._lists_file, lists)
        if not songs:
            raise PluginError("unavailable", "there are no songs in your Spotify library yet")
        return list(songs.values())

    def _ready(self) -> None:
        if not CLIENT.fullmatch(self._account.client):
            raise PluginError("unauthorized", "Enter the client ID in the settings of the Spotify plugin")
        if not self._account.signed_in:
            raise PluginError("unauthorized", "Open the page of the Spotify plugin and sign in")

    def start(self) -> None:
        if self._account.signed_in:
            self._library.refresh()

    def health(self) -> dict[str, Any]:
        self._ready()
        return self._library.health()

    def changes(self, cursor: str) -> dict[str, Any]:
        self._ready()
        return self._library.changes(cursor)

    def playlists(self) -> list[dict[str, Any]]:
        self._ready()
        self._library.tracks()
        return self._lists

    def playlist(self, id: str) -> dict[str, Any]:
        for one in self.playlists():
            if one["id"] == id:
                return one
        raise PluginError("notFound", "no such playlist")

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        self._ready()
        if not query.strip():
            return []
        out: list[dict[str, Any]] = []
        for offset in range(0, min(limit, 30), SEARCH_PAGE):
            found = self._get("search", q=query, type="track", limit=SEARCH_PAGE, offset=offset).get("tracks") or {}
            out += [made for item in found.get("items") or [] if (made := song(item))]
            if not found.get("next"):
                break
        with self._lock:
            if len(self._seen) > 2000:
                self._seen.clear()
            self._seen |= {item["id"]: item for item in out}
        return out[:limit]

    def track(self, id: str) -> dict[str, Any]:
        self._ready()
        with self._lock:
            known = self._seen.get(id)
        if known is None:
            known = self._library.tracks().get(id) if self._account.signed_in else None
        if known is None:
            if not ID.fullmatch(id):
                raise PluginError("notFound", "no such song")
            known = song(self._get(f"tracks/{id}"))
        if known is None:
            raise PluginError("notFound", "no such song")
        return known

    def _video(self, id: str) -> str:
        with self._lock:
            known = self._matches.get(id)
        if known:
            return known
        wanted = self.track(id)
        found = self._sound.search(f"{wanted['title']} {wanted['artists'][0]}", 10)
        best = max(found, key=lambda item: likeness(wanted, item), default=None)
        if best is None or likeness(wanted, best) < 0.6:
            raise PluginError("unavailable", "this song was not found on YouTube Music")
        with self._lock:
            self._matches[id] = best["id"]
            self._write(self._matches_file, self._matches)
        return best["id"]

    def stream(self, id: str, max_kbps: int | None, accept: list[str]) -> dict[str, Any]:
        return self._sound.stream(self._video(id), max_kbps, accept)

    def lyrics(self, id: str) -> list[dict[str, Any]]:
        return self._sound.lyrics(self._video(id))

    def page(self, path: str, query: dict[str, str]) -> Page | None:
        if path == "/setup":
            return Page(self._setup_page())
        if path == "/login":
            if not CLIENT.fullmatch(self._account.client):
                return Page(to="/setup")
            return Page(to=self._account.begin())
        if path == "/callback":
            try:
                if "code" not in query:
                    raise PluginError("unauthorized", "Spotify did not sign you in.")
                self._account.finish(query.get("state", ""), query["code"])
            except PluginError as error:
                return Page(self._setup_page(error.message), status=400)
            self._library.forget()
            self._library.refresh()
            return Page(to="/setup")
        return None

    def _setup_page(self, problem: str = "") -> str:
        redirect = html.escape(self._account.redirect)
        if self._account.signed_in:
            state = (
                "<p class=good>You are signed in. Your library is being read, go back to Aurestia.</p>"
                "<p><a href=/login>Sign in as somebody else</a></p>"
            )
        elif CLIENT.fullmatch(self._account.client):
            state = "<p><a class=button href=/login>Sign in with Spotify</a></p>"
        else:
            state = "<p>Then come back here to sign in.</p>"
        wrong = f"<p class=bad>{html.escape(problem)}</p>" if problem else ""
        return PAGE.format(redirect=redirect, state=state, wrong=wrong)


PAGE = """<!doctype html><html lang=en><meta charset=utf-8><title>Spotify in Aurestia</title>
<meta name=viewport content="width=device-width"><style>
:root {{ color-scheme: light dark; font: 16px/1.6 system-ui, sans-serif }}
body {{ max-width: 38rem; margin: 12vh auto; padding: 0 1.5rem }}
h1 {{ font-size: 1.6rem }} code {{ padding: .15em .4em; border-radius: .4em; background: #8883 }}
li {{ margin: .5em 0 }} .button {{ display: inline-block; padding: .6em 1.2em; border-radius: .7em;
background: CanvasText; color: Canvas; text-decoration: none; font-weight: 600 }}
.good {{ color: #2a9d5c }} .bad {{ color: #d1495b }}
</style><h1>Spotify in Aurestia</h1>{wrong}
<p>Aurestia reads your liked songs, saved albums and your own playlists. Spotify gives other apps no sound, so songs are
played from YouTube Music.</p>
<ol><li>Open <a href="https://developer.spotify.com/dashboard">developer.spotify.com/dashboard</a> and create an app.
Spotify asks for a Premium account.</li>
<li>As redirect URI enter <code>{redirect}</code> and choose <b>Web API</b>.</li>
<li>Copy its <b>Client ID</b> into Aurestia: Settings, Plugins, Spotify.</li></ol>{state}</html>
"""


if __name__ == "__main__":
    run(Spotify)
