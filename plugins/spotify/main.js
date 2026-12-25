// The library of a Spotify account. Spotify gives other apps no sound, so songs are played from YouTube Music.

// <youtube>
// YouTube Music without an account. This part is the same in every plugin that plays from there: `python bundle.py`.
const MUSIC = "https://music.youtube.com";
const YOUTUBE = "https://www.youtube.com";
// Who we say we are. Most apps of YouTube get no address they could play, these two do; the first one always so far.
const APPS = {
  producer: {
    number: 92,
    agent: "com.google.ios.youtubeproducer/0.147.945 (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)",
    client: { clientName: "IOS_PRODUCER", clientVersion: "0.147.945", deviceMake: "Apple", deviceModel: "iPhone16,2", osName: "iPhone", osVersion: "18.3.2.22D82" },
  },
  vision: {
    number: 101,
    agent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
    client: { clientName: "VISIONOS", clientVersion: "1.02", deviceMake: "Apple", deviceModel: "RealityDevice17,1", osName: "visionOS", osVersion: "26.5.23O471" },
  },
  site: {
    number: 67,
    agent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
    client: { clientName: "WEB_REMIX", clientVersion: "1.20260707.12.00" },
  },
  // The only one that is told when each line is sung.
  phone: {
    number: 21,
    agent: "com.google.android.apps.youtube.music/7.21.50 (Linux; U; Android 14)",
    client: { clientName: "ANDROID_MUSIC", clientVersion: "7.21.50" },
  },
};
const ONLY_SONGS = "EgWKAQIIAWoMEA4QChADEAQQCRAF";
const DAY_MS = 24 * 3600_000;
let visitor = null;

function visit() {
  const kept = aurestia.store.get("visitor");
  if (kept && kept.until > Date.now()) return kept.name;
  return null;
}

function ask(path, app, body, query = "") {
  const { number, agent, client } = APPS[app];
  const site = app === "site" ? MUSIC : YOUTUBE;
  visitor ??= visit();
  const headers = {
    "content-type": "application/json",
    "user-agent": agent,
    "x-youtube-client-name": String(number),
    "x-youtube-client-version": client.clientVersion,
    "x-goog-visitor-id": visitor,
    origin: site,
  };
  const context = { client: { ...client, hl: "en", gl: "US", userAgent: agent, visitorData: visitor ?? undefined } };
  const reply = aurestia.http(`${site}/youtubei/v1/${path}?prettyPrint=false${query}`, {
    method: "POST", headers, body: { ...body, context }, timeoutMs: 9000, secondAfterMs: 3500,
  });
  if (reply.status === 429) throw aurestia.error("rateLimited", "YouTube wants a break", 60_000);
  if (!reply.ok) throw aurestia.error("unavailable", `YouTube answered ${reply.status}`);
  const page = reply.json();
  const name = page.responseContext?.visitorData;
  if (!visitor && name) {
    visitor = name;
    aurestia.store.set("visitor", { name, until: Date.now() + DAY_MS });
  }
  return page;
}

/** Everything called `name` in a page, however deep. The pages change their build more often than their parts. */
function* every(node, name) {
  if (Array.isArray(node)) {
    for (const one of node) yield* every(one, name);
  } else if (node && typeof node === "object") {
    for (const key in node) {
      if (key === name) yield node[key];
      else yield* every(node[key], name);
    }
  }
}
const first = (node, name) => every(node, name).next().value;
const words = runs => (runs ?? []).map(run => run.text).join("");
const lengthOf = text => /^\d+(:\d\d)+$/.test(text ?? "") ? text.split(":").reduce((all, part) => all * 60 + Number(part), 0) * 1000 : undefined;
const kindOf = run => first(run.navigationEndpoint, "pageType");

/** The address carries the size, so a large picture can be asked for. */
function picture(node) {
  const url = first(node, "thumbnails")?.at(-1)?.url;
  return url?.replace(/=w\d+-h\d+.*$/, "=w544-h544-l90-rj");
}

function credits(runs) {
  const people = runs.filter(run => kindOf(run) === "MUSIC_PAGE_TYPE_ARTIST").map(run => run.text);
  return {
    artists: people.length ? people : [runs[0]?.text ?? "Unknown artist"],
    album: runs.find(run => kindOf(run) === "MUSIC_PAGE_TYPE_ALBUM")?.text,
    durationMs: runs.map(run => lengthOf(run.text)).find(Boolean),
  };
}

function inList(row) {
  const id = row.playlistItemData?.videoId;
  const [title, about] = (row.flexColumns ?? []).map(column => column.musicResponsiveListItemFlexColumnRenderer?.text?.runs ?? []);
  if (!id || !title?.length || !about) return null;
  return { id, title: words(title), ...credits(about), coverUrl: picture(row.thumbnail), codec: "opus" };
}

function inQueue(entry) {
  if (!entry?.videoId || entry.unplayableText) return null;
  const about = entry.longBylineText?.runs ?? [];
  const durationMs = lengthOf(words(entry.lengthText?.runs));
  return { id: entry.videoId, title: words(entry.title?.runs), ...credits(about), durationMs, coverUrl: picture(entry.thumbnail), codec: "opus" };
}

const youtube = {
  search(query, limit) {
    if (!query.trim()) return [];
    const found = new Map();
    let page = ask("search", "site", { query, params: ONLY_SONGS });
    for (let turn = 0; ; turn++) {
      for (const row of every(page, "musicResponsiveListItemRenderer")) {
        const song = inList(row);
        if (song) found.set(song.id, song);
      }
      const more = first(page, "nextContinuationData")?.continuation;
      if (found.size >= limit || !more || turn === 2) return [...found.values()].slice(0, limit);
      const next = encodeURIComponent(more);
      page = ask("search", "site", {}, `&ctoken=${next}&continuation=${next}&type=next`);
    }
  },

  track(id) {
    const page = ask("next", "site", { videoId: id, isAudioOnly: true });
    for (const entry of every(page, "playlistPanelVideoRenderer")) {
      if (entry.videoId === id) return inQueue(entry);
    }
    return null;
  },

  similar(id, limit) {
    const page = ask("next", "site", { videoId: id, playlistId: `RDAMVM${id}`, isAudioOnly: true });
    const near = [...every(page, "playlistPanelVideoRenderer")].map(inQueue).filter(song => song && song.id !== id).slice(0, limit);
    return near.map((song, place) => ({ id: song.id, score: 1 - place / (near.length + 1) }));
  },

  stream({ id, maxKbps, accept }) {
    if (!/^[\w-]{11}$/.test(id)) throw aurestia.error("notFound", "no such song");
    visitor ??= visit();
    if (!visitor) this.track(id);
    let why = "YouTube does not play this song here";
    for (const name of ["producer", "vision"]) {
      const page = ask("player", name, { videoId: id, contentCheckOk: true, racyCheckOk: true });
      const all = (page.streamingData?.adaptiveFormats ?? []).filter(one => one.url && one.mimeType.startsWith("audio/") && !one.isDrc);
      if (all.length) return choose(all, APPS[name].agent, maxKbps, accept);
      why = page.playabilityStatus?.reason ?? why;
    }
    throw aurestia.error("unavailable", why);
  },

  lyrics(id) {
    const tabs = [...every(ask("next", "site", { videoId: id, isAudioOnly: true }), "tabRenderer")];
    const browseId = tabs.map(tab => tab.endpoint?.browseEndpoint?.browseId).find(place => place?.startsWith("MPLY"));
    if (!browseId) return [];
    const timed = first(ask("browse", "phone", { browseId }), "timedLyricsData");
    if (timed?.length) {
      const line = ({ lyricLine, cueRange }) => `[${stamp(Number(cueRange.startTimeMilliseconds))}]${lyricLine}`;
      return [{ format: "lrc", lang: null, layer: "main", body: timed.map(line).join("\n") }];
    }
    const body = words(first(ask("browse", "site", { browseId }), "description")?.runs);
    return body ? [{ format: "plain", lang: null, layer: "main", body }] : [];
  },
};

function stamp(ms) {
  const two = value => String(value).padStart(2, "0");
  return `${two(Math.floor(ms / 60_000))}:${two(Math.floor(ms / 1000) % 60)}.${two(Math.floor(ms / 10) % 100)}`;
}

function choose(formats, agent, maxKbps, accept) {
  const sound = formats.map(one => {
    const name = /codecs="([^"]+)"/.exec(one.mimeType)?.[1] ?? "";
    const codec = name.startsWith("mp4a.40.2") ? "aac" : name.startsWith("mp4a") ? "heAac" : name;
    return { one, codec, kbps: Math.round((one.averageBitrate ?? one.bitrate) / 1000) };
  });
  const wanted = accept.map(name => name.toLowerCase());
  const playable = sound.filter(({ codec }) => !wanted.length || wanted.includes(codec.toLowerCase()));
  if (!playable.length) throw aurestia.error("unavailable", "this song has no sound the app can play");
  const fits = playable.filter(({ kbps }) => !maxKbps || kbps <= maxKbps);
  // The best that is allowed. When nothing is small enough, the smallest.
  const best = fits.length
    ? fits.reduce((a, b) => b.kbps > a.kbps ? b : a)
    : playable.reduce((a, b) => b.kbps < a.kbps ? b : a);
  const ends = /[?&]expire=(\d+)/.exec(best.one.url)?.[1];
  return {
    url: best.one.url,
    headers: { "User-Agent": agent },
    mime: best.one.mimeType.split(";")[0],
    codec: best.codec,
    bitrateKbps: best.kbps,
    supportsRange: true,
    contentLength: Number(best.one.contentLength) || null,
    expiresAt: ends ? Number(ends) * 1000 : null,
  };
}
// </youtube>

// <catalogue>
// A whole catalogue that is kept, for sites that are too slow to be asked every time. Fetched in `refresh`, never while
// somebody waits. The same in every plugin that has one: `python bundle.py`.
const CATALOGUE = "catalogue";
const PAGE = 400;

/** Another version of the plugin may have left something else there. */
function kept() {
  const found = aurestia.store.get(CATALOGUE);
  return Array.isArray(found?.songs) && found.revision ? found : null;
}

const catalogue = {
  /** `load` gives all songs. It runs when the ones we have are older than `hours`. */
  refresh(hours, load) {
    const now = Date.now();
    if (now - (kept()?.fetchedAt ?? 0) < hours * 3600_000) return;
    const songs = load();
    if (!songs.length) throw aurestia.error("unavailable", "there are no songs yet");
    const revision = aurestia.sha256(JSON.stringify(songs)).slice(0, 8).map(byte => byte.toString(16).padStart(2, "0")).join("");
    aurestia.store.set(CATALOGUE, { fetchedAt: now, revision, songs });
    console.log(`${songs.length} songs`);
  },
  forget: () => aurestia.store.delete(CATALOGUE),
  health: () => kept() ? { ok: true } : { ok: false, message: "The songs are still being fetched. Try again in a minute." },
  get() {
    const found = kept();
    if (!found) throw aurestia.error("unavailable", "the songs are still being fetched", 15_000);
    return found;
  },
  find: id => catalogue.get().songs.find(song => song.id === id) ?? null,
  /** Every word must be somewhere. Titles that begin with the text come first. */
  search(query, limit) {
    const simple = text => (text ?? "").normalize("NFKC").toLowerCase();
    const needle = simple(query).trim();
    const words = needle.split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const hits = [];
    for (const song of catalogue.get().songs) {
      const title = simple(song.title);
      const text = [title, simple(song.album), ...song.artists.map(simple)].join(" ");
      if (words.every(word => text.includes(word))) {
        hits.push([title.startsWith(needle) ? 0 : title.includes(needle) ? 1 : 2, title, song]);
      }
    }
    hits.sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : 1));
    return hits.slice(0, limit).map(hit => hit[2]);
  },
  /** Page by page, or nothing while the app has this one. The cursor is `revision`, or `revision:offset` in between. */
  changes(cursor) {
    const { revision, songs } = catalogue.get();
    const [had, offset] = cursor.split(":");
    if (had === revision && offset === undefined) return { upserts: [], removed: [], cursor: revision, more: false };
    const begin = had === revision ? Number(offset) || 0 : 0;
    const end = begin + PAGE;
    const more = end < songs.length;
    return { upserts: songs.slice(begin, end), removed: [], cursor: more ? `${revision}:${end}` : revision, more };
  },
};
// </catalogue>

const API = "https://api.spotify.com/v1";
const ACCOUNTS = "https://accounts.spotify.com";
const SCOPES = "user-library-read playlist-read-private playlist-read-collaborative";
const CLIENT = (aurestia.settings.client_id ?? "").trim();
const REDIRECT = `${aurestia.address}/callback`;
const LOGIN_MS = 15 * 60_000;
const isClient = /^[0-9a-f]{32}$/.test(CLIENT);
const isId = text => /^[A-Za-z0-9]{22}$/.test(text ?? "");
const form = values => Object.entries(values).map(pair => pair.map(encodeURIComponent).join("=")).join("&");

// ---- the account: OAuth with PKCE, which needs no secret of the app ---------------------------------------------

const account = {
  read() {
    const kept = JSON.parse(aurestia.secrets.get("account") ?? "null");
    return kept?.client === CLIENT ? kept : null;
  },
  keep: kept => aurestia.secrets.set("account", JSON.stringify({ client: CLIENT, ...kept })),

  /** The address of Spotify's own sign-in page. */
  begin() {
    const verifier = base64(aurestia.random(48));
    const state = base64(aurestia.random(24));
    aurestia.secrets.set("login", JSON.stringify({ verifier, state, until: Date.now() + LOGIN_MS }));
    const code_challenge = base64(aurestia.sha256(verifier));
    return `${ACCOUNTS}/authorize?${form({
      client_id: CLIENT, response_type: "code", redirect_uri: REDIRECT, scope: SCOPES, state, code_challenge_method: "S256", code_challenge,
    })}`;
  },

  finish(state, code) {
    const login = JSON.parse(aurestia.secrets.get("login") ?? "null");
    aurestia.secrets.delete("login");
    if (!login || login.state !== state || login.until < Date.now()) {
      throw aurestia.error("unauthorized", "This sign-in is too old. Start it again.");
    }
    const reply = token({ grant_type: "authorization_code", code, redirect_uri: REDIRECT, code_verifier: login.verifier });
    if (!reply) throw aurestia.error("unauthorized", "Spotify did not accept the sign-in.");
    account.keep(reply);
  },

  access() {
    const kept = account.read();
    if (!kept) throw aurestia.error("unauthorized", "Open the page of the Spotify plugin and sign in");
    if (kept.until > Date.now()) return kept.access;
    const reply = token({ grant_type: "refresh_token", refresh_token: kept.refresh });
    if (reply) {
      account.keep({ refresh: kept.refresh, ...reply });
      return reply.access;
    }
    // Another instance may have been quicker. Each of these tokens is good for one time.
    const now = account.read();
    if (now && now.refresh !== kept.refresh) return now.access;
    aurestia.secrets.delete("account");
    throw aurestia.error("unauthorized", "Spotify wants you to sign in again");
  },
};

/** `null` when Spotify says no. */
function token(values) {
  const reply = aurestia.http(`${ACCOUNTS}/api/token`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: form({ ...values, client_id: CLIENT }),
  });
  if (reply.status === 400 || reply.status === 401) return null;
  if (!reply.ok) throw aurestia.error("unavailable", `Spotify answered ${reply.status}`);
  const { access_token: access, expires_in = 3600, refresh_token: refresh } = reply.json();
  return { access, until: Date.now() + (expires_in - 60) * 1000, ...(refresh ? { refresh } : null) };
}

function base64(bytes) {
  const signs = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
  let out = "";
  for (let at = 0; at < bytes.length; at += 3) {
    const [a, b, c] = [bytes[at], bytes[at + 1], bytes[at + 2]];
    out += signs[a >> 2] + signs[((a & 3) << 4) | ((b ?? 0) >> 4)];
    if (b !== undefined) out += signs[((b & 15) << 2) | ((c ?? 0) >> 6)];
    if (c !== undefined) out += signs[c & 63];
  }
  return out;
}

// ---- the library ------------------------------------------------------------------------------------------------

/** `patient` is for the background. In a call the app would not wait that long. */
function get(path, query = {}, patient = false) {
  const url = path.startsWith(`${API}/`) ? path : `${API}/${path}`;
  const values = form(query);
  for (;;) {
    const reply = aurestia.http(values ? `${url}?${values}` : url, { headers: { authorization: `Bearer ${account.access()}` } });
    if (reply.ok) return reply.json();
    if (reply.status === 429) {
      const wait = Number(reply.header("retry-after")) || 5;
      if (!patient || wait > 30) throw aurestia.error("rateLimited", "Spotify wants a break", wait * 1000);
      for (let left = wait + 1; left > 0; left -= 10) aurestia.sleep(Math.min(left, 10) * 1000);
      continue;
    }
    if (reply.status === 401) throw aurestia.error("unauthorized", "Spotify wants you to sign in again");
    if (reply.status === 403) {
      throw aurestia.error("unauthorized", "Spotify refused: the owner of the app needs Premium, and you must be one of its users");
    }
    if (reply.status === 404) throw aurestia.error("notFound", "Spotify does not have this");
    throw aurestia.error("unavailable", `Spotify answered ${reply.status}`);
  }
}

function all(path) {
  const out = [];
  let page = get(path, { limit: 50 }, true);
  for (;;) {
    out.push(...(page.items ?? []));
    if (!page.next) return out;
    page = get(page.next, {}, true);
  }
}

/** A track of Spotify as the app wants it. `null` for podcasts, local files and what is gone. */
function song(item, album = item?.album ?? {}) {
  if (!item?.id || (item.type ?? "track") !== "track" || item.is_local) return null;
  const people = (item.artists ?? []).map(one => one.name).filter(Boolean);
  return {
    id: item.id,
    title: item.name,
    artists: people.length ? people : ["Unknown artist"],
    album: album.name,
    albumArtist: album.artists?.[0]?.name,
    discNo: item.disc_number,
    trackNo: item.track_number,
    year: Number(String(album.release_date ?? "").slice(0, 4)) || undefined,
    durationMs: item.duration_ms,
    coverUrl: album.images?.[0]?.url,
  };
}

/** Liked songs, saved albums and the songs of the user's own playlists. */
function load() {
  const songs = new Map();
  const add = one => {
    if (one && !songs.has(one.id)) songs.set(one.id, one);
    return one?.id;
  };
  for (const entry of all("me/tracks")) {
    const one = song(entry.track ?? entry.item);
    add(one && { ...one, liked: true });
  }
  for (const { album } of all("me/albums")) {
    const inside = album?.tracks ?? {};
    const items = inside.next && isId(album.id) ? all(`albums/${album.id}/tracks`) : inside.items ?? [];
    for (const item of items) add(song(item, album));
  }
  const lists = [];
  for (const entry of all("me/playlists")) {
    if (!isId(entry?.id)) continue;
    try {
      const ids = all(`playlists/${entry.id}/items`).map(one => add(song(one.item ?? one.track))).filter(Boolean);
      lists.push({ id: entry.id, name: entry.name, items: ids, revision: entry.snapshot_id, writable: false });
    } catch (error) {
      // Spotify shows the songs of a playlist only to those who own it or work on it.
      if (!["notFound", "unauthorized"].includes(error.code) || !account.read()) throw error;
      console.log("a playlist stays out:", error.message);
    }
  }
  aurestia.store.set("playlists", lists);
  return [...songs.values()];
}

function ready() {
  if (!isClient) throw aurestia.error("unauthorized", "Enter the client ID in the settings of the Spotify plugin");
  if (!account.read()) throw aurestia.error("unauthorized", "Open the page of the Spotify plugin and sign in");
}

function playlists() {
  ready();
  return aurestia.store.get("playlists") ?? [];
}

// ---- the same song on YouTube Music -----------------------------------------------------------------------------

/** Without accents, brackets and signs, to compare titles from two places. */
const plain = text => text
  .toLowerCase()
  .replace(/\((feat|ft|with)[^)]*\)|\[[^\]]*\]|- .*(remaster|version|mix|edit).*$/g, " ")
  .normalize("NFKD")
  .replace(/\p{M}/gu, "")
  .match(/[\p{L}\p{N}]+/gu)
  ?.join(" ") ?? "";

/** 0 to 1: whether two entries are the same recording. The length says most, titles are written in many ways. */
function likeness(wanted, found) {
  const [ours, theirs] = [plain(wanted.title), plain(found.title)];
  let title = ours && ours === theirs ? 1 : 0;
  if (!title && ours && theirs) {
    const [a, b] = [new Set(ours.split(" ")), new Set(theirs.split(" "))];
    const both = [...a].filter(word => b.has(word)).length;
    title = both / (a.size + b.size - both);
  }
  const names = new Set(wanted.artists.map(plain));
  const people = found.artists.some(name => names.has(plain(name))) ? 1 : 0;
  const apart = Math.abs((wanted.durationMs ?? 0) - (found.durationMs ?? 0)) / 1000;
  return 0.4 * title + 0.2 * people + 0.4 * Math.max(0, 1 - Math.max(0, apart - 2) / 10);
}

function video(id) {
  const matches = aurestia.store.get("matches") ?? {};
  if (matches[id]) return matches[id];
  const wanted = track(id);
  const found = youtube.search(`${wanted.title} ${wanted.artists[0]}`, 10).map(one => [likeness(wanted, one), one.id]);
  const [score, best] = found.reduce((a, b) => b[0] > a[0] ? b : a, [0, null]);
  if (score < 0.6) throw aurestia.error("unavailable", "this song was not found on YouTube Music");
  aurestia.store.set("matches", { ...aurestia.store.get("matches"), [id]: best });
  return best;
}

function track(id) {
  ready();
  const known = kept()?.songs.find(one => one.id === id);
  if (known) return known;
  const one = isId(id) ? song(get(`tracks/${id}`)) : null;
  if (!one) throw aurestia.error("notFound", "no such song");
  return one;
}

// ---- the page ---------------------------------------------------------------------------------------------------

const safe = text => String(text).replace(/[&<>"']/g, sign => `&#${sign.charCodeAt(0)};`);

function setup(problem = "") {
  const state = account.read()
    ? `<p class=good>You are signed in. Your library is being read, go back to Aurestia.</p><p><a href=/login>Sign in as somebody else</a></p>`
    : isClient
      ? `<p><a class=button href=/login>Sign in with Spotify</a></p>`
      : `<p>Then come back here to sign in.</p>`;
  return `<!doctype html><html lang=en><meta charset=utf-8><title>Spotify in Aurestia</title>
<meta name=viewport content="width=device-width"><style>
:root { color-scheme: light dark; font: 16px/1.6 system-ui, sans-serif }
body { max-width: 38rem; margin: 12vh auto; padding: 0 1.5rem }
h1 { font-size: 1.6rem } code { padding: .15em .4em; border-radius: .4em; background: #8883 }
li { margin: .5em 0 } .button { display: inline-block; padding: .6em 1.2em; border-radius: .7em;
background: CanvasText; color: Canvas; text-decoration: none; font-weight: 600 }
.good { color: #2a9d5c } .bad { color: #d1495b }
</style><h1>Spotify in Aurestia</h1>${problem && `<p class=bad>${safe(problem)}</p>`}
<p>Aurestia reads your liked songs, saved albums and your own playlists. Spotify gives other apps no sound, so songs are
played from YouTube Music.</p>
<ol><li>Open <a href="https://developer.spotify.com/dashboard">developer.spotify.com/dashboard</a> and create an app.
Spotify asks for a Premium account.</li>
<li>As redirect URI enter <code>${safe(REDIRECT)}</code> and choose <b>Web API</b>.</li>
<li>Copy its <b>Client ID</b> into Aurestia: Settings, Plugins, Spotify.</li></ol>${state}</html>`;
}

function page({ path, query }) {
  if (path === "/setup") return setup();
  if (path === "/login") return { to: isClient ? account.begin() : "/setup" };
  if (path !== "/callback") return null;
  try {
    if (!query.code) throw aurestia.error("unauthorized", "Spotify did not sign you in.");
    account.finish(query.state, query.code);
  } catch (error) {
    return { status: 400, html: setup(error.message) };
  }
  catalogue.forget();
  return { to: "/setup" };
}

export default {
  refresh() {
    if (isClient && account.read()) catalogue.refresh(0.5, load);
  },
  health() {
    ready();
    return catalogue.health();
  },
  search({ query, limit }) {
    ready();
    if (!query.trim()) return [];
    const out = [];
    for (let offset = 0; offset < Math.min(limit, 30); offset += 10) {
      const { tracks } = get("search", { q: query, type: "track", limit: 10, offset });
      out.push(...(tracks?.items ?? []).map(one => song(one)).filter(Boolean));
      if (!tracks?.next) break;
    }
    return out.slice(0, limit);
  },
  track: ({ id }) => track(id),
  changes({ cursor }) {
    ready();
    return catalogue.changes(cursor);
  },
  playlists,
  playlist: ({ id }) => playlists().find(one => one.id === id),
  stream: ({ id, ...how }) => youtube.stream({ ...how, id: video(id) }),
  lyrics: ({ id }) => youtube.lyrics(video(id)),
  page,
};
