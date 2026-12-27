// Metal Scar Radio. Only releases linked by the artist page belong in the library.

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

const ARTIST = "UC_wSsatRjjuF1xPlN9mtAPw";
const NAME = "Metal Scar Radio";
const browse = body => ask("browse", "site", body);

function* pages(body) {
  const seen = new Set();
  for (;;) {
    const page = browse(body);
    yield page;
    const token = first(first(page, "continuationItemRenderer"), "continuationCommand")?.token
      ?? first(page, "nextContinuationData")?.continuation;
    if (!token) return;
    if (seen.has(token) || seen.size >= 50) throw aurestia.error("unavailable", "Incomplete release list");
    seen.add(token);
    body = { continuation: token };
  }
}

function releases() {
  const page = browse({ browseId: ARTIST });
  const found = new Map();
  for (const shelf of every(page, "musicCarouselShelfRenderer")) {
    const header = shelf.header?.musicCarouselShelfBasicHeaderRenderer;
    if (!["Albums", "Singles & EPs", "Singles"].includes(words(header?.title?.runs))) continue;
    const more = first(header.moreContentButton, "browseEndpoint") ?? first(header.title, "browseEndpoint");
    const source = more?.browseId ? pages({ browseId: more.browseId, params: more.params }) : [shelf.contents];
    for (const part of source) {
      for (const card of every(part, "musicTwoRowItemRenderer")) {
        const id = card.navigationEndpoint?.browseEndpoint?.browseId;
        if (id && first(card.navigationEndpoint, "pageType") === "MUSIC_PAGE_TYPE_ALBUM") {
          found.set(id, { title: words(card.title?.runs), cover: picture(card.thumbnailRenderer) });
        }
      }
    }
  }
  return found;
}

// YouTube sometimes supplies a name without an artist link, especially for guest credits.
function artists(runs) {
  return (runs ?? []).map(run => run.text?.trim()).filter(name => name && ![",", "&", "•"].includes(name));
}

function tracks(id, card) {
  // Storage keys must be lowercase. YouTube IDs are case sensitive.
  const key = "release-" + aurestia.sha256(id).slice(0, 16).map(byte => byte.toString(16).padStart(2, "0")).join("");
  const previous = aurestia.store.get(key);
  if (previous?.songs?.length && Date.now() - previous.at < 7 * DAY_MS) return previous.songs;
  const songs = [];
  let album = card.title, coverUrl = card.cover, year, by;
  for (const page of pages({ browseId: id })) {
    const header = first(page, "musicResponsiveHeaderRenderer");
    if (header) {
      album = words(header.title?.runs) || album;
      coverUrl = picture(header.thumbnail) ?? coverUrl;
      year = Number(words(header.subtitle?.runs).match(/\b(?:19|20)\d{2}\b/)?.[0]) || undefined;
      by = artists(header.straplineTextOne?.runs);
    }
    const list = first(page, "musicShelfRenderer") ?? first(page, "musicPlaylistShelfRenderer")
      ?? first(page, "musicShelfContinuation") ?? first(page, "appendContinuationItemsAction");
    for (const row of every(list, "musicResponsiveListItemRenderer")) {
      const video = row.playlistItemData?.videoId;
      if (!/^[\w-]{11}$/.test(video ?? "") || row.musicItemRendererDisplayPolicy?.endsWith("GREY_OUT")) continue;
      const [heading, credits] = (row.flexColumns ?? []).map(c => c.musicResponsiveListItemFlexColumnRenderer?.text?.runs);
      const title = words(heading).trim();
      if (!title || !album) continue;
      const names = artists(credits);
      songs.push({
        id: video, title, album, albumArtist: NAME, year, coverUrl,
        artists: names.length ? names : by?.length ? by : [NAME],
        trackNo: Number(words(row.index?.runs)) || songs.length + 1,
        durationMs: lengthOf(words(first(row.fixedColumns, "runs"))),
      });
    }
  }
  if (!songs.length) throw aurestia.error("unavailable", "No track metadata for " + card.title);
  aurestia.store.set(key, { at: Date.now(), songs });
  return songs;
}

function load() {
  const unique = new Map();
  for (const [id, card] of releases()) {
    for (const song of tracks(id, card)) {
      if (!unique.has(song.id)) unique.set(song.id, song);
    }
  }
  return [...unique.values()];
}

export default {
  refresh: () => catalogue.refresh(12, load),
  health: catalogue.health,
  changes: ({ cursor }) => catalogue.changes(cursor),
  search: ({ query, limit }) => catalogue.search(query, limit),
  track: ({ id }) => catalogue.find(id),
  stream(request) {
    if (!catalogue.find(request.id)) throw aurestia.error("notFound", "Unknown Metal Scar Radio track");
    return youtube.stream(request);
  },
};
