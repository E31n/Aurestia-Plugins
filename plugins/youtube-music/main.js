// YouTube Music and general YouTube video search. Without an account.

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

// General YouTube search is interactive only. Spotify matching and similar-song
// lookups continue to use the shared song catalogue.
function videoResult(entry) {
  const lockup = entry.metadata?.lockupMetadataViewModel;
  if (entry.contentType && entry.contentType !== "LOCKUP_CONTENT_TYPE_VIDEO") return null;
  const id = entry.videoId ?? entry.contentId;
  const title = entry.title?.simpleText ?? lockup?.title?.content ?? words(entry.title?.runs);
  if (!/^[\w-]{11}$/.test(id) || !title || entry.unplayableText || entry.isPlayable === false || entry.upcomingEventData) return null;
  const overlay = first(entry, "thumbnailOverlayTimeStatusRenderer");
  if (overlay?.style === "LIVE" || overlay?.style === "UPCOMING") return null;
  const duration = entry.lengthText ?? overlay?.text;
  const badges = [...every(entry.contentImage, "thumbnailBadgeViewModel")];
  if (badges.some(badge => ["LIVE", "UPCOMING"].includes(badge.text?.content ?? badge.text))) return null;
  const durationMs = lengthOf(duration?.simpleText ?? words(duration?.runs))
    ?? badges.map(badge => lengthOf(badge.text?.content ?? badge.text)).find(Boolean);
  const byline = entry.ownerText ?? entry.shortBylineText ?? entry.longBylineText;
  const channel = byline?.simpleText ?? words(byline?.runs);
  const rows = first(lockup, "metadataRows");
  const author = channel || rows?.[0]?.metadataParts?.[0]?.text?.content;
  const thumbnail = entry.thumbnail ?? first(entry.contentImage, "imageViewModel");
  const url = picture(thumbnail) ?? thumbnail?.sources?.at(-1)?.url;
  const coverUrl = url?.startsWith("https://") ? url : undefined;
  return { id, title, artists: author ? [author] : [], durationMs, coverUrl, video: true };
}

function videos(query, limit) {
  const version = "2.20260707.01.00";
  const reply = aurestia.http(`${YOUTUBE}/youtubei/v1/search?prettyPrint=false`, {
    method: "POST", timeoutMs: 3500,
    headers: {
      "content-type": "application/json", "user-agent": APPS.site.agent, origin: YOUTUBE,
      "x-youtube-client-name": "1", "x-youtube-client-version": version,
    },
    body: {
      context: { client: { clientName: "WEB", clientVersion: version, hl: "en", gl: "US" } },
      query, params: "EgIQAQ%3D%3D", // Videos, without a Music category constraint.
    },
  });
  if (reply.status === 429) throw aurestia.error("rateLimited", "YouTube wants a break", 60_000);
  if (!reply.ok) throw aurestia.error("unavailable", `YouTube search answered ${reply.status}`);
  const page = reply.json();
  const results = page.contents?.twoColumnSearchResultsRenderer?.primaryContents ?? page.contents;
  const found = new Map();
  for (const kind of ["videoRenderer", "lockupViewModel", "compactVideoRenderer"]) {
    for (const entry of every(results, kind)) {
      const video = videoResult(entry);
      if (video && !found.has(video.id)) found.set(video.id, video);
      if (found.size >= limit) return [...found.values()];
    }
  }
  return [...found.values()];
}

function search({ query, limit = 40, songsOnly = false }) {
  query = query.trim();
  if (!query || limit <= 0) return [];
  if (songsOnly) return youtube.search(query, limit);
  let songs = [], other = [], failure;
  try {
    songs = youtube.search(query, limit);
  } catch (error) {
    if (error.code === "rateLimited") throw error;
    failure = error;
  }
  if (limit === 1 && songs.length) return songs;
  try {
    const seen = new Set(songs.map(song => song.id));
    other = videos(query, limit).filter(video => !seen.has(video.id));
  } catch (error) {
    if (!songs.length) throw failure ?? error;
  }
  if (!other.length && failure) throw failure;
  // Keep videos discoverable even in Aurestia's five-row All preview.
  const mixed = [];
  let song = 0, video = 0;
  while (mixed.length < limit && (song < songs.length || video < other.length)) {
    if (video < other.length && (song === songs.length || mixed.length % 3 === 1)) {
      mixed.push(other[video++]);
    } else {
      mixed.push(songs[song++]);
    }
  }
  return mixed;
}

export default {
  videoSearch: true,
  search,
  track: ({ id }) => youtube.track(id),
  stream: song => youtube.stream(song),
  lyrics: ({ id }) => youtube.lyrics(id),
  similar: ({ id, limit }) => youtube.similar(id, limit),
};
