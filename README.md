# Plugins for Aurestia

| Plugin | What it brings |
|---|---|
| Monster Siren Records | The whole catalogue in the library, lossless sound, lyrics |
| YouTube Music | Search, similar songs, lyrics where there are some. Without an account |
| Spotify | Your liked songs, saved albums and own playlists, and search. The sound comes from YouTube Music |

## Install

You need [uv](https://docs.astral.sh/uv/). Then:

```sh
python install.py            # all of them
python install.py spotify    # only one
```

This copies them into the plugin folder. In Aurestia open **Settings, Plugins**, choose **Look again** and switch on what you want. The first start fetches what a plugin needs, which takes up to a minute.

By hand it is the same: each plugin is a folder with a `plugin.json`, a program, and a copy of `shared/aurestia_plugin`.

## Spotify

Spotify wants everybody who uses its Web API to have an app of their own there. The plugin has a page that says how, step by step: **Open its page** in Settings, Plugins. In short:

1. Create an app at developer.spotify.com/dashboard. This needs a Premium account.
2. Enter the redirect address the page shows, and choose Web API.
3. Copy the client ID into the settings of the plugin, open its page again and sign in.

Spotify gives other apps no sound. A song is looked for on YouTube Music by title, artist and length, and played from there. What is not found there cannot be played. Playlists of other people stay out, because Spotify does not show their songs to other apps.

The sign-in is kept in the plugin's data folder in a file only you can read. It allows reading your library, nothing else.

## Good to know

- Monster Siren uses the address its own web site uses. It is not documented, so it can change. It is slow outside China, which is why the catalogue is kept.
- When YouTube stops playing: `uv cache clean yt-dlp`, then switch the plugin off and on.
- No sound is stored. The terms of the sites apply to you.

## Write one

A plugin can be written in any language. Aurestia starts the program named in `run` with these in its environment:

| Name | What it is |
|---|---|
| `AURESTIA_PLUGIN_PORT` | Listen on this port of `127.0.0.1` |
| `AURESTIA_PLUGIN_TOKEN` | Every request brings it as `Authorization: Bearer …`, except `GET /manifest` |
| `AURESTIA_PLUGIN_DATA` | A folder for your files |
| `AURESTIA_PLUGIN_SETTINGS` | A JSON object with a text for each setting of `plugin.json` |

In Python, take `shared/aurestia_plugin`: one class with the methods of `Source`, and `run(...)`. `plugins/youtube-music/main.py` is the shortest example.

`uv run pytest` needs no network.
