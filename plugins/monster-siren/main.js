// Monster Siren Records, from the same public address its own site uses. That site is slow outside of China.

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

const API = "https://monster-siren.hypergryph.com/api";
const FORMATS = { wav: ["wav", "audio/wav"], mp3: ["mp3", "audio/mpeg"], flac: ["flac", "audio/flac"] };

function get(path, patience) {
  const reply = aurestia.http(`${API}/${path}`, patience);
  if (!reply.ok && reply.status !== 404) throw aurestia.error("unavailable", `the site answered ${reply.status}`);
  const { code, data } = reply.ok ? reply.json() : {};
  if (code !== 0 || !data) throw aurestia.error("notFound", "the site does not have this");
  return data;
}

function details(id) {
  if (!/^\d+$/.test(id)) throw aurestia.error("notFound", "no such song");
  return get(`song/${id}`, { timeoutMs: 17_000, secondAfterMs: 4_000, keepMs: 5 * 60_000 });
}

function load() {
  const patience = { timeoutMs: 60_000, secondAfterMs: 15_000 };
  const albums = new Map(get("albums", patience).map(album => [album.cid, album]));
  const numbers = new Map();
  // The site lists the newest first and does not say when. Songs of one album stand together, the last one first.
  return get("songs", patience).list.reverse().map(song => {
    const album = albums.get(song.albumCid);
    const trackNo = (numbers.get(song.albumCid) ?? 0) + 1;
    numbers.set(song.albumCid, trackNo);
    const people = [song.artists, song.artistes, album?.artistes].find(names => names?.length) ?? ["Monster Siren Records"];
    return {
      id: song.cid,
      title: song.name.trim(),
      artists: people.map(name => name.trim()),
      album: album?.name,
      albumArtist: album?.artistes?.[0],
      trackNo,
      coverUrl: album?.coverUrl,
    };
  });
}

export default {
  refresh: () => catalogue.refresh(6, load),
  health: catalogue.health,
  search: ({ query, limit }) => catalogue.search(query, limit),
  track: ({ id }) => catalogue.find(id),
  changes: ({ cursor }) => catalogue.changes(cursor),
  stream({ id }) {
    // The address is signed and runs out, so it is only kept for minutes.
    const url = details(id).sourceUrl;
    const ending = /\.(\w+)(?:$|\?)/.exec(url)?.[1]?.toLowerCase();
    const [codec, mime] = FORMATS[ending] ?? ["other", "application/octet-stream"];
    return { url, mime, codec, supportsRange: true };
  },
  lyrics({ id }) {
    const url = details(id).lyricUrl;
    if (!url) return [];
    const reply = aurestia.http(url, { keepMs: 60_000 });
    return reply.ok ? [{ format: "lrc", lang: null, layer: "main", body: reply.text() }] : [];
  },
};
