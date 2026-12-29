// `node --test`: the plugins with a made-up internet. The app has a test that runs them for real, see README.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";

async function plugin(name, sites, settings = {}) {
  const store = new Map(), secrets = new Map(), asked = [];
  const box = map => ({ get: key => map.get(key) ?? null, set: (key, value) => void map.set(key, value), delete: key => void map.delete(key) });
  globalThis.aurestia = {
    settings, address: "http://127.0.0.1:7", store: box(store), secrets: box(secrets),
    http(url, options = {}) {
      asked.push({ url, ...options });
      const [status, body] = sites(url, options);
      const text = typeof body === "string" ? body : JSON.stringify(body);
      return { status, ok: status < 300, header: () => null, text: () => text, json: () => JSON.parse(text) };
    },
    error: (code, message) => Object.assign(new Error(message), { code }),
    sha256: text => [...createHash("sha256").update(text).digest()],
    random: count => [...randomBytes(count)],
    sleep() {},
  };
  const source = readFileSync(new URL(`plugins/${name}/main.js`, import.meta.url), "utf8");
  const { default: made } = await import(`data:text/javascript,${encodeURIComponent(source + `\n// ${Math.random()}`)}`);
  return { made, asked, store, secrets };
}

test("every plugin is one whole file", () => {
  execFileSync("python", ["bundle.py", "--check"], { cwd: import.meta.dirname });
});

test("Monster Siren keeps its catalogue and gives it page by page", async () => {
  const songs = Array.from({ length: 900 }, (_, n) => ({ cid: String(n), name: ` Song ${n} `, albumCid: String(n >> 1), artists: [] }));
  const albums = Array.from({ length: 450 }, (_, n) => ({ cid: String(n), name: `Album ${n}`, artistes: ["Siren"], coverUrl: "https://web.hycdn.cn/a.jpg" }));
  const { made, asked, store } = await plugin("monster-siren", url => {
    if (url.endsWith("/albums")) return [200, { code: 0, data: albums }];
    if (url.endsWith("/songs")) return [200, { code: 0, data: { list: songs } }];
    if (url.endsWith("/song/3")) return [200, { code: 0, data: { sourceUrl: "https://res01.hycdn.cn/x/3.WAV?k=1", lyricUrl: null } }];
    return [200, { code: 1, data: null }];
  });
  store.set("catalogue", { fetchedAt: Date.now(), tracks: [] });
  assert.equal(made.health().ok, false, "that is from an older version");
  assert.throws(() => made.search({ query: "song", limit: 5 }), { code: "unavailable" });
  made.refresh();
  made.refresh();
  assert.equal(asked.length, 2, "the second time it is still fresh");
  const got = [];
  for (let cursor = "", more = true; more;) {
    const page = made.changes({ cursor });
    got.push(...page.upserts);
    ({ cursor, more } = page);
    if (!more) assert.equal(made.changes({ cursor }).upserts.length, 0);
  }
  assert.equal(new Set(got.map(song => song.id)).size, 900);
  const [odd, even] = [got.find(song => song.id === "3"), got.find(song => song.id === "2")];
  assert.deepEqual([odd.trackNo, even.trackNo, odd.title, odd.album, odd.artists], [1, 2, "Song 3", "Album 1", ["Siren"]]);
  assert.equal(made.search({ query: "SONG 14", limit: 5 })[0].id, "14");
  assert.deepEqual(made.stream({ id: "3" }).codec, "wav");
  assert.throws(() => made.stream({ id: "4" }), { code: "notFound" });
  assert.throws(() => made.stream({ id: "../x" }), { code: "notFound" });
});

const row = (id, title, artist, length) => ({
  musicResponsiveListItemRenderer: {
    playlistItemData: { videoId: id },
    flexColumns: [[{ text: title }], [
      { text: artist, navigationEndpoint: { browseEndpoint: { pageType: "MUSIC_PAGE_TYPE_ARTIST" } } }, { text: " • " }, { text: length },
    ]].map(runs => ({ musicResponsiveListItemFlexColumnRenderer: { text: { runs } } })),
  },
});
const format = (codecs, bitrate, more) => ({ url: "https://r1.googlevideo.com/v?expire=2000000000", mimeType: `audio/mp4; codecs="${codecs}"`, bitrate, contentLength: "9", ...more });

function tube(url, { body }) {
  if (url.includes("/search?")) return [200, { responseContext: { visitorData: "v" }, contents: [row("AAAAAAAAAAA", "Yukitoki (Remix)", "Someone", "9:10"), row("BBBBBBBBBBB", "Yukitoki", "Nagi", "4:29")] }];
  if (url.includes("/player?") && body.context.client.clientName === "IOS_PRODUCER") return [200, { playabilityStatus: { status: "ERROR", reason: "gone" } }];
  if (url.includes("/player?")) return [200, { streamingData: { adaptiveFormats: [format("mp4a.40.2", 130_000), format("opus", 160_000), format("opus", 200_000, { isDrc: true }), format("mp4a.40.5", 48_000)] } }];
  throw new Error(url);
}

test("YouTube search includes regular videos, preserves music metadata and keeps one entry per ID", async () => {
  const video = (videoId, title) => ({ videoRenderer: {
    videoId, title: { runs: [{ text: title }] }, ownerText: { runs: [{ text: "Studio" }] },
    lengthText: { simpleText: "1:02:03" }, thumbnail: { thumbnails: [{ url: "https://i.ytimg.com/a.jpg" }] },
  } });
  const { made, asked } = await plugin("youtube-music", (url, { body }) => {
    assert.equal(body.query, "demo");
    if (url.startsWith("https://music.youtube.com/")) return [200, { contents: [
      row("AAAAAAAAAAA", "Song A", "Artist", "3:28"), row("BBBBBBBBBBB", "Song B", "Artist", "4:28"),
      row("CCCCCCCCCCC", "Song C", "Artist", "4:18"),
    ] }];
    assert.ok(url.startsWith("https://www.youtube.com/"));
    assert.equal(body.context.client.clientName, "WEB");
    return [200, { contents: { twoColumnSearchResultsRenderer: { primaryContents: [
      video("AAAAAAAAAAA", "Duplicate"), video("DDDDDDDDDDD", "Interview"), video("DDDDDDDDDDD", "Repeated"),
      { lockupViewModel: { contentId: "EEEEEEEEEEE", contentType: "LOCKUP_CONTENT_TYPE_VIDEO",
        metadata: { lockupMetadataViewModel: { title: { content: "Workshop" },
          metadata: { contentMetadataViewModel: { metadataRows: [{ metadataParts: [{ text: { content: "Channel" } }] }] } } } },
        contentImage: { thumbnailViewModel: { overlays: [{ thumbnailBadgeViewModel: { text: "13:04" } }] } },
      } },
      { lockupViewModel: { contentId: "playlist", contentType: "LOCKUP_CONTENT_TYPE_PLAYLIST" } },
      video("bad", "Malformed ID"),
      { videoRenderer: { videoId: "FFFFFFFFFFF", title: { simpleText: "Later" }, upcomingEventData: {} } },
    ] } } }];
  });
  assert.deepEqual(made.search({ query: "  ", limit: 10 }), []);
  assert.deepEqual(made.search({ query: "demo", limit: 0 }), []);
  assert.equal(asked.length, 0);
  const results = made.search({ query: " demo ", limit: 5 });
  assert.equal(asked.length, 2);
  assert.deepEqual(results.map(hit => hit.title), ["Song A", "Interview", "Song B", "Song C", "Workshop"]);
  assert.deepEqual(results.filter(hit => hit.video).map(hit => [hit.id, hit.artists[0], hit.durationMs]),
    [["DDDDDDDDDDD", "Studio", 3723000], ["EEEEEEEEEEE", "Channel", 784000]]);
  assert.equal(results[1].coverUrl, "https://i.ytimg.com/a.jpg");
  assert.equal(made.search({ query: "demo", limit: 2 }).length, 2);
  assert.deepEqual(made.search({ query: "demo", limit: 4, songsOnly: true }).map(hit => hit.title), ["Song A", "Song B", "Song C"]);
  assert.equal(asked.length, 5);
});

test("YouTube search can return videos alone and survives a failed second service", async () => {
  for (const status of [200, 503]) {
    const { made } = await plugin("youtube-music", url => url.startsWith("https://music.youtube.com/")
      ? [status, { contents: [] }]
      : [200, { contents: [{ videoRenderer: { videoId: "XXXXXXXXXXX", title: { simpleText: "Talk" } } }] }]);
    assert.equal(made.search({ query: "demo" })[0].video, true);
  }
  const { made } = await plugin("youtube-music", url => url.startsWith("https://music.youtube.com/")
    ? [200, { contents: [row("AAAAAAAAAAA", "Only song", "Someone", "3:00")] }] : [503, {}]);
  assert.deepEqual(made.search({ query: "demo", limit: 5 }).map(hit => hit.title), ["Only song"]);
});

test("YouTube Music tries its second app and keeps to the limit", async () => {
  const { made, asked } = await plugin("youtube-music", tube);
  assert.deepEqual(made.search({ query: "yukitoki", limit: 1 }).map(song => [song.id, song.artists, song.durationMs]), [["AAAAAAAAAAA", ["Someone"], 550_000]]);
  const ask = (maxKbps, accept = []) => made.stream({ id: "BBBBBBBBBBB", maxKbps, accept });
  assert.deepEqual([ask(null).codec, ask(null).bitrateKbps, ask(null).expiresAt], ["opus", 160, 2_000_000_000_000]);
  assert.equal(ask(140).codec, "aac");
  assert.equal(ask(10).codec, "heAac", "the smallest when all are too large");
  assert.equal(ask(null, ["AAC"]).codec, "aac");
  assert.throws(() => ask(null, ["flac"]), { code: "unavailable" });
  assert.equal(asked.at(-1).headers["x-goog-visitor-id"], "v");
});

test("Spotify signs in, reads the library and plays the same song from YouTube Music", async () => {
  const client = "0123456789abcdef0123456789abcdef", id = n => String(n).padStart(22, "0");
  const track = n => ({ id: id(n), name: "Yukitoki", artists: [{ name: "Nagi" }], duration_ms: 270_000, album: { name: "A", release_date: "2013-04-17" } });
  let tokens = 0, says429 = 1;
  const { made, asked, secrets } = await plugin("spotify", (url, options) => {
    if (url.includes("youtube.com")) return tube(url, options);
    if (url.endsWith("/api/token")) return options.body.includes("refresh_token=bad") ? [400, {}] : [200, { access_token: `t${++tokens}`, refresh_token: `r${tokens}`, expires_in: tokens === 1 ? 0 : 3600 }];
    assert.match(options.headers.authorization, /^Bearer t\d$/);
    if (says429-- > 0) return [429, {}];
    if (url.includes("/me/tracks?limit=50")) return [200, { items: [{ track: track(1) }, { track: { ...track(2), is_local: true } }], next: "https://api.spotify.com/v1/me/tracks?offset=50" }];
    if (url.includes("/me/tracks?offset=50")) return [200, { items: [{ track: track(3) }] }];
    if (url.includes("/me/albums")) return [200, { items: [] }];
    if (url.includes("/me/playlists")) return [200, { items: [{ id: id(8), name: "Mine", snapshot_id: "s" }, { id: id(9), name: "Of others" }] }];
    if (url.includes(`/playlists/${id(8)}/`)) return [200, { items: [{ item: track(4) }, { item: null }] }];
    return [404, {}];
  }, { client_id: client });

  assert.throws(() => made.health(), { code: "unauthorized" });
  made.refresh();
  assert.equal(asked.length, 0, "nobody is signed in");
  const to = new URL(made.page({ path: "/login", query: {} }).to);
  const login = JSON.parse(secrets.get("login"));
  assert.equal(to.searchParams.get("code_challenge"), createHash("sha256").update(login.verifier).digest("base64url"));
  assert.equal(to.searchParams.get("redirect_uri"), "http://127.0.0.1:7/callback");
  assert.equal(made.page({ path: "/callback", query: { state: "guess", code: "c" } }).status, 400);
  assert.equal(made.page({ path: "/callback", query: { state: login.state, code: "c" } }).status, 400, "and each one counts once");
  made.page({ path: "/login", query: {} });
  assert.equal(made.page({ path: "/callback", query: { state: JSON.parse(secrets.get("login")).state, code: "c" } }).to, "/setup");

  made.refresh();
  assert.equal(made.health().ok, true);
  assert.deepEqual(made.changes({ cursor: "" }).upserts.map(song => [song.id, song.liked, song.year]), [[id(1), true, 2013], [id(3), true, 2013], [id(4), undefined, 2013]]);
  assert.deepEqual(made.playlists().map(list => [list.name, list.items]), [["Mine", [id(4)]]]);
  assert.equal(made.stream({ id: id(1), maxKbps: null, accept: [] }).codec, "opus");
  assert.ok(asked.some(one => one.url.includes("/player?") && one.body.videoId === "BBBBBBBBBBB"), "the one that is as long");

  secrets.set("account", JSON.stringify({ client, access: "t9", refresh: "bad", until: 0 }));
  assert.throws(() => made.search({ query: "a", limit: 5 }), { code: "unauthorized" });
  assert.equal(secrets.has("account"), false);
  assert.match(made.page({ path: "/setup", query: {} }), /Sign in with Spotify/);
});

test("Metal Scar Radio indexes only releases and plays their exact YouTube IDs", async () => {
  const text = value => ({ runs: [{ text: value }] });
  const card = id => ({ musicTwoRowItemRenderer: {
    title: text(id), navigationEndpoint: { browseEndpoint: { browseId: id, pageType: "MUSIC_PAGE_TYPE_ALBUM" } },
  } });
  const shelf = (name, contents, more) => ({ musicCarouselShelfRenderer: {
    contents, header: { musicCarouselShelfBasicHeaderRenderer: {
      title: text(name), moreContentButton: more && { browseEndpoint: { browseId: more, params: "all" } },
    } },
  } });
  const release = (name, id, title, guest) => ({
    header: { musicResponsiveHeaderRenderer: {
      title: text(name), subtitle: text("Album • 2026"), straplineTextOne: text("Metal Scar Radio"),
      thumbnail: { thumbnails: [{ url: "https://example.test/cover" }] },
    } },
    contents: [{ musicShelfRenderer: { contents: [{ musicResponsiveListItemRenderer: {
      playlistItemData: { videoId: id }, index: text("3"),
      flexColumns: [
        { musicResponsiveListItemFlexColumnRenderer: { text: text(title) } },
        { musicResponsiveListItemFlexColumnRenderer: { text: { runs: guest
          ? [{ text: "Metal Scar Radio" }, { text: " & " }, { text: guest }] : [] } } },
      ],
      fixedColumns: [{ musicResponsiveListItemFixedColumnRenderer: { text: text("2:05") } }],
    } }] } }],
  });
  let broken = false;
  const { made, store, asked } = await plugin("metal-scar", (url, options) => {
    const { browseId, params, continuation } = options.body;
    if (url.includes("/player?")) {
      assert.equal(options.body.videoId, "BBBBBBBBBBB");
      return tube(url, options);
    }
    assert.match(url, /\/browse\?/);
    if (browseId === "UC_wSsatRjjuF1xPlN9mtAPw") return [200, {
      responseContext: { visitorData: "v" },
      contents: [
        shelf("Albums", [card("MPRE_A")]),
        shelf("Singles & EPs", [card("preview")], "expanded"),
        shelf("Fans might also like", [card("unrelated")]),
      ],
    }];
    if (browseId === "expanded") {
      assert.equal(params, "all");
      return [200, { items: [card("MPRE_A"), { continuationItemRenderer: { continuationCommand: { token: "more" } } }] }];
    }
    if (continuation === "more") return [200, { items: [card("MPRE_a"), ...(broken ? [card("bad")] : [])] }];
    if (browseId === "MPRE_A") return [200, release("Soundtrack", "AAAAAAAAAAA", "First song", "Guest")];
    if (browseId === "MPRE_a") return [200, release("Single", "BBBBBBBBBBB", "Second song")];
    if (browseId === "bad") return [200, {}];
    throw Error("Unexpected lookup " + browseId);
  });

  made.refresh();
  const batch = made.changes({ cursor: "" });
  assert.deepEqual(batch.upserts.map(song => song.id), ["AAAAAAAAAAA", "BBBBBBBBBBB"]);
  assert.equal(made.health().ok, true);
  assert.deepEqual(made.search({ query: "guest sound", limit: 1 })[0], {
    id: "AAAAAAAAAAA", title: "First song", artists: ["Metal Scar Radio", "Guest"], album: "Soundtrack",
    albumArtist: "Metal Scar Radio", trackNo: 3, year: 2026, durationMs: 125000, coverUrl: "https://example.test/cover",
  });
  assert.deepEqual(made.track({ id: "BBBBBBBBBBB" }).artists, ["Metal Scar Radio"]);
  assert.equal(made.changes({ cursor: batch.cursor }).upserts.length, 0);
  for (const key of store.keys()) assert.match(key, /^[a-z0-9_-]{1,64}$/);
  made.refresh();
  assert.equal(asked.length, 5);
  assert.throws(() => made.stream({ id: "CCCCCCCCCCC" }), { code: "notFound" });
  assert.equal(made.stream({ id: "BBBBBBBBBBB", accept: ["aac"], maxKbps: 140 }).codec, "aac");

  broken = true;
  store.get("catalogue").fetchedAt = 0;
  assert.throws(() => made.refresh(), { code: "unavailable" });
  assert.deepEqual(made.changes({ cursor: "" }), batch, "a partial refresh must preserve the working catalogue");
  assert.equal(asked.filter(r => r.body.browseId === "MPRE_A").length, 1);
});
