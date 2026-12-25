"""No test talks to a site. The replies are made up in the shape of the real ones."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from aurestia_plugins import monster_siren, youtube
from aurestia_plugins.catalogue import PAGE, Catalogue
from aurestia_plugins.server import Server
from aurestia_plugins.source import PluginError, Source, track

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
    return monster_siren.MonsterSiren(tmp_path)


@pytest.fixture
def served():
    servers = []

    def start(*sources, token=None):
        server = Server(("127.0.0.1", 0), sources, token)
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


def test_a_single_that_is_on_the_album_comes_once(tmp_path, monkeypatch):
    def ask(_, what, *args, **__):
        if what == "get_artist":
            return {"albums": {"results": [{"browseId": "album"}]}, "singles": {"results": [{"browseId": "single"}]}}
        videos = {"album": ["aaaaaaaaaaa", "bbbbbbbbbbb"], "single": ["ccccccccccc"]}[args[0]]
        return {
            "title": args[0], "artists": [{"name": "Radio"}], "year": "2026",
            "tracks": [{"videoId": v, "title": "xy"[n], "duration_seconds": 90} for n, v in enumerate(videos)],
        }  # fmt: skip

    monkeypatch.setattr(youtube.MetalScar, "_ask", ask)
    songs = youtube.MetalScar(youtube.Player(), tmp_path).changes("")["upserts"]
    assert [(item["id"], item["album"]) for item in songs] == [("aaaaaaaaaaa", "album"), ("bbbbbbbbbbb", "album")]


class Small(Source):
    path = "small"
    id = "org.example.small"
    name = "Small"
    capabilities = ("search",)

    def search(self, query, limit):
        return [track("1", query, ["A"])][:limit]

    def track(self, id):
        raise RuntimeError("secret detail")


def test_routes_and_errors(served):
    call = served(Small())
    status, manifest = call("/small/manifest")
    assert status == 200 and manifest["asp"] == 1 and manifest["auth"] == "none"
    assert call("/small/search?q=a%20b&limit=3")[1]["items"][0]["title"] == "a b"
    assert call("/small/lyrics/1")[0] == 501
    assert call("/other/manifest")[0] == 404
    status, reply = call("/small/tracks/1")
    assert status == 500 and "secret" not in json.dumps(reply)
    assert call("/small/stream/1", body=[1])[1]["code"] == "invalid"


def test_the_token_guards_everything_but_the_manifest(served):
    call = served(Small(), token="right")
    assert call("/small/manifest")[1]["auth"] == "bearer"
    assert call("/small/health")[0] == 401
    assert call("/small/health", Authorization="Bearer wrong")[0] == 401
    assert call("/small/health", Authorization="Bearer right")[0] == 200


def test_a_foreign_name_for_this_computer_is_refused(served):
    call = served(Small())
    assert call("/small/health", Host="evil.example:80")[0] == 401
