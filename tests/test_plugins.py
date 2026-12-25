"""No test talks to a site. The replies are made up in the shape of the real ones."""

import importlib.util
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from aurestia_plugin import web, youtube
from aurestia_plugin.catalogue import PAGE, Catalogue
from aurestia_plugin.run import Setup
from aurestia_plugin.server import Server
from aurestia_plugin.source import PluginError, Source, track

ROOT = Path(__file__).parent.parent


def program(name):
    """`main.py` of a plugin, which is no package."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "plugins" / name / "main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


monster_siren = program("monster-siren")
spotify = program("spotify")

ALBUMS = [{"cid": "1", "name": "Tin Harbour", "coverUrl": "https://example.org/a.png", "artistes": ["The Label"]}]
SONGS = [
    {"cid": "12", "name": "Second (Instrumental)", "albumCid": "1", "artists": ["The Label", "Guest"]},
    {"cid": "11", "name": " First ", "albumCid": "1", "artists": ["The Label"]},
]


@pytest.fixture
def siren(tmp_path, monkeypatch):
    replies = {
        "albums": ALBUMS,
        "songs": {"list": SONGS},
        "song/11": {"sourceUrl": "https://example.org/x/first.wav?sign=1", "lyricUrl": "https://example.org/l.lrc"},
        "song/12": {"sourceUrl": "https://example.org/x/second.mp3", "lyricUrl": None},
    }

    def answer(_, url, **__):
        found = replies.get(url.removeprefix(monster_siren.API + "/"))
        return {"code": 0 if found else 1, "data": found}

    monkeypatch.setattr(monster_siren, "get_json", answer)
    monkeypatch.setattr(monster_siren, "get_text", lambda *_: "[00:01.00]la")
    return monster_siren.MonsterSiren(Setup(1, tmp_path))


@pytest.fixture
def served():
    servers = []

    def start(source, token=None):
        server = Server(("127.0.0.1", 0), source, token)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(path, body=None, **headers):
            data = None if body is None else json.dumps(body).encode()
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", data, headers)
            try:
                with urllib.request.urlopen(request, timeout=5) as reply:
                    return reply.status, json.load(reply)
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)

        return call

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_siren_maps_songs_and_albums(siren):
    first, second = siren.changes("")["upserts"]
    assert first == {
        "id": "11", "title": "First", "artists": ["The Label"], "album": "Tin Harbour", "albumArtist": "The Label",
        "trackNo": 1, "coverUrl": "https://example.org/a.png",
    }  # fmt: skip
    assert second["trackNo"] == 2 and second["artists"] == ["The Label", "Guest"]
    assert [hit["id"] for hit in siren.search("harbour guest", 5)] == ["12"]


def test_siren_asks_for_a_fresh_address_and_names_the_codec(siren):
    assert siren.stream("11", None, [])["codec"] == "wav"
    assert siren.stream("12", 128, ["mp3"])["mime"] == "audio/mpeg"
    assert siren.lyrics("11")[0]["body"] == "[00:01.00]la" and siren.lyrics("12") == []
    for id in ("99", "../albums"):
        with pytest.raises(PluginError) as error:
            siren.stream(id, None, [])
        assert error.value.code == "notFound"


def test_changes_come_in_pages_and_only_once(tmp_path):
    songs = [track(str(n), f"Song {n}", ["A"]) for n in range(PAGE + 5)]
    book = Catalogue(tmp_path / "x.json", lambda: songs)
    first = book.changes("")
    assert first["more"] and len(first["upserts"]) == PAGE
    second = book.changes(first["cursor"])
    assert not second["more"] and [item["id"] for item in second["upserts"]] == [str(n) for n in range(PAGE, PAGE + 5)]
    assert book.changes(second["cursor"]) == {"upserts": [], "removed": [], "cursor": second["cursor"], "more": False}
    assert book.changes("something else")["more"]
    # The next start has it from the disk and does not ask the site.
    again = Catalogue(tmp_path / "x.json", lambda: pytest.fail("asked again"))
    deadline = time.time() + 5
    while not (tmp_path / "x.json").exists() and time.time() < deadline:
        time.sleep(0.01)
    again = Catalogue(tmp_path / "x.json", lambda: pytest.fail("asked again"))
    assert len(again.tracks()) == PAGE + 5


def test_a_site_that_is_down_is_named_and_keeps_the_old_songs(tmp_path):
    def broken():
        raise PluginError("unavailable", "the site did not answer")

    empty = Catalogue(tmp_path / "x.json", broken)
    with pytest.raises(PluginError, match="did not answer"):
        empty.tracks(wait_s=0.3)
    (tmp_path / "y.json").write_text(json.dumps({"fetchedAt": 0, "tracks": [track("1", "Old", ["A"])]}))
    assert "1" in Catalogue(tmp_path / "y.json", broken).tracks()


FORMATS = [
    {"acodec": "opus", "vcodec": "none", "protocol": "https", "abr": 130, "url": "u1", "ext": "webm"},
    {"acodec": "opus", "vcodec": "none", "protocol": "https", "abr": 65, "url": "u2", "ext": "webm"},
    {"acodec": "mp4a.40.2", "vcodec": "none", "protocol": "https", "abr": 129, "url": "u3", "ext": "m4a"},
    {"acodec": "opus", "vcodec": "none", "protocol": "m3u8_native", "abr": 900, "url": "u4"},
    {"acodec": "mp4a.40.2", "vcodec": "avc1", "protocol": "https", "abr": 999, "url": "u5"},
]


@pytest.mark.parametrize(
    ("limit", "accept", "url"),
    [(None, [], "u1"), (100, [], "u2"), (None, ["aac"], "u3"), (32, ["opus"], "u2"), (32, ["AAC"], "u3")],
)
def test_the_best_sound_within_the_limit(limit, accept, url):
    assert youtube.choose(FORMATS, limit, accept)["url"] == url


def test_nothing_playable_is_an_error():
    with pytest.raises(PluginError):
        youtube.choose(FORMATS, None, ["flac"])


def test_youtube_songs_are_mapped():
    item = {
        "videoId": "abcdefghijk", "title": "T", "artists": [{"name": "A", "id": None}], "album": {"name": "B"},
        "duration_seconds": 61, "thumbnails": [{"url": "https://yt3.googleusercontent.com/x=w60-h60-l90-rj"}],
    }  # fmt: skip
    made = youtube.song(item)
    assert made["durationMs"] == 61000 and made["album"] == "B"
    assert made["coverUrl"] == "https://yt3.googleusercontent.com/x=w544-h544-l90-rj"
    assert youtube.song(item | {"isAvailable": False}) is None
    assert youtube.seconds_of("1:02:03") == 3723 and youtube.seconds_of("live") is None


class Small(Source):
    id = "org.example.small"
    name = "Small"
    capabilities = ("search",)

    def search(self, query, limit):
        return [track("1", query, ["A"])][:limit]

    def track(self, id):
        raise RuntimeError("secret detail")


def test_routes_and_errors(served):
    call = served(Small())
    status, manifest = call("/manifest")
    assert status == 200 and manifest["asp"] == 1 and manifest["auth"] == "none"
    assert call("/search?q=a%20b&limit=3")[1]["items"][0]["title"] == "a b"
    assert call("/lyrics/1")[0] == 501
    assert call("/other")[0] == 501
    status, reply = call("/tracks/1")
    assert status == 500 and "secret" not in json.dumps(reply)
    assert call("/stream/1", body=[1])[1]["code"] == "invalid"


def test_the_token_guards_everything_but_the_manifest(served):
    call = served(Small(), token="right")
    assert call("/manifest")[1]["auth"] == "bearer"
    assert call("/health")[0] == 401
    assert call("/health", Authorization="Bearer wrong")[0] == 401
    assert call("/health", Authorization="Bearer right")[0] == 200


def test_a_foreign_name_for_this_computer_is_refused(served):
    call = served(Small())
    assert call("/health", Host="evil.example:80")[0] == 401


def test_every_plugin_can_be_installed(tmp_path):
    sys.path.insert(0, str(ROOT))
    import install

    for name in ("monster-siren", "youtube-music", "spotify"):
        folder = install.install(name, tmp_path)
        manifest = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
        assert manifest["id"] == name and (folder / manifest["run"][-1]).is_file()
        assert (folder / "aurestia_plugin" / "run.py").is_file()


CLIENT = "0" * 32
A, B, C, LIST, OTHER = (letter * 22 for letter in "abcde")


def entry(id, name, artist="Nobody", ms=180_000):
    return {
        "id": id, "type": "track", "name": name, "artists": [{"name": artist}], "duration_ms": ms, "track_number": 1,
        "album": {"name": "Tin Harbour", "release_date": "2024-05-01", "images": [{"url": "https://example.org/c"}]},
    }  # fmt: skip


class Reply:
    def __init__(self, status, body, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise spotify.requests.HTTPError(str(self.status_code))


class FakeSpotify:
    """Its API in small, with the names Spotify uses since February 2026."""

    def __init__(self):
        self.asked, self.forms = [], []

    def get(self, url, params=None, headers=None, timeout=None):
        assert headers["Authorization"] == "Bearer access"
        path = url.removeprefix(spotify.API + "/")
        self.asked.append((path, params))
        pages = {
            "me/tracks": {"items": [{"track": entry(A, "First")}], "next": f"{spotify.API}/me/tracks?offset=50"},
            "me/tracks?offset=50": {"items": [{"track": entry(B, "Second")}, {"track": None}], "next": None},
            "me/albums": {"items": [], "next": None},
            "me/playlists": {"items": [{"id": LIST, "name": "Mine", "snapshot_id": "s1"}, {"id": OTHER, "name": "Theirs"}]},
            f"playlists/{LIST}/items": {"items": [{"item": entry(C, "Third")}, {"item": entry(A, "First")}]},
            "search": {"tracks": {"items": [entry(C, "Third")], "next": None}},
        }
        if path == f"playlists/{OTHER}/items":
            return Reply(403, {})
        return Reply(200, pages[path]) if path in pages else Reply(404, {})

    def post(self, url, data=None, timeout=None):
        self.forms.append(data)
        return Reply(200, {"access_token": "access", "refresh_token": "again", "expires_in": 3600})


@pytest.fixture
def site():
    return FakeSpotify()


@pytest.fixture
def music(tmp_path, site):
    made = spotify.Spotify(Setup(4711, tmp_path, {"client_id": CLIENT}))
    made._http = made._account._http = site
    return made


def sign_in(music):
    asked = parse_qs(urlsplit(music.page("/login", {}).to).query)
    return music.page("/callback", {"state": asked["state"][0], "code": "c"}), asked


def test_spotify_signs_in_with_pkce_and_keeps_it(music, site, tmp_path):
    with pytest.raises(PluginError) as error:
        music.health()
    assert error.value.code == "unauthorized"
    assert "Sign in with Spotify" in music.page("/setup", {}).html
    back, asked = sign_in(music)
    assert back.to == "/setup" and asked["redirect_uri"] == ["http://127.0.0.1:4711/callback"]
    form = site.forms[0]
    digest = spotify.hashlib.sha256(form["code_verifier"].encode()).digest()
    assert spotify.base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == asked["code_challenge"][0]
    assert music.health()["ok"]
    assert spotify.Account(CLIENT, 1, tmp_path / "account.json").signed_in
    assert not spotify.Account("1" * 32, 1, tmp_path / "account.json").signed_in, "another app, another sign-in"


def test_spotify_refuses_a_sign_in_nobody_started(music):
    page = music.page("/callback", {"state": "made up", "code": "c"})
    assert page.status == 400 and not music._account.signed_in
    assert "<script>" not in music._setup_page("<script>")


def test_spotify_reads_the_library_and_own_playlists(music):
    sign_in(music)
    songs = {item["id"]: item for item in music.changes("")["upserts"]}
    assert set(songs) == {A, B, C}
    assert songs[A]["liked"] is True and "liked" not in songs[C]
    assert songs[A]["year"] == 2024 and songs[A]["durationMs"] == 180_000
    lists = music.playlists()
    assert [(one["name"], one["items"], one["writable"]) for one in lists] == [("Mine", [C, A], False)]


def test_spotify_songs_are_matched_by_length_and_name(music, monkeypatch):
    sign_in(music)
    right = track("rightrightr", "Third (feat. Somebody)", ["Nobody"], durationMs=181_000)
    live = track("livelivelil", "Third", ["Nobody"], durationMs=290_000)
    other = track("otherothero", "Harbour", ["Someone"], durationMs=100_000)
    monkeypatch.setattr(music._sound, "search", lambda *_: [other, live, right])
    monkeypatch.setattr(music._sound, "stream", lambda video, *_: {"url": video})
    assert music.search("third", 5)[0]["id"] == C
    assert music.stream(C, None, [])["url"] == "rightrightr"
    monkeypatch.setattr(music._sound, "search", lambda *_: [other])
    with pytest.raises(PluginError, match="not found on YouTube Music"):
        music.stream(A, None, [])


def test_pages_need_no_token_but_everything_else_does(served, music):
    call = served(music, token="right")
    assert call("/changes")[0] == 401
    with pytest.raises(json.JSONDecodeError):
        call("/setup")


def test_a_slow_site_is_asked_twice_and_remembered():
    asked = []

    def slow(key):
        asked.append(key)
        time.sleep(0.6 if len(asked) == 1 else 0.05)
        return len(asked)

    patient = web.Patient(slow, wait_s=2, second_after_s=0.1)
    begun = time.monotonic()
    assert patient.get("a") == 2 and time.monotonic() - begun < 0.59, "the second one was faster"
    assert patient.get("a") and len(asked) == 2, "asked no more"


def test_an_answer_that_comes_too_late_is_there_the_next_time():
    def slow(key):
        time.sleep(0.4)
        return key

    patient = web.Patient(slow, wait_s=0.15, second_after_s=9)
    with pytest.raises(PluginError, match="very slow"):
        patient.get("a")
    time.sleep(0.4)
    begun = time.monotonic()
    assert patient.get("a") == "a" and time.monotonic() - begun < 0.1


def test_a_site_that_says_no_is_believed_the_second_time():
    asked = []

    def no(key):
        asked.append(key)
        raise PluginError("notFound", "no such song")

    with pytest.raises(PluginError, match="no such song"):
        web.Patient(no, wait_s=2, second_after_s=9).get("a")
    assert len(asked) == 2
