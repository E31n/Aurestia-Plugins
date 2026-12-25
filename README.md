# Aurestia plugins

Three sources for Aurestia, served by one small program on your own computer.

| Source | Address | What it brings |
|---|---|---|
| Monster Siren Records | `http://127.0.0.1:4780/monster-siren` | The whole catalogue in the library, lossless sound, lyrics |
| Metal Scar Radio | `http://127.0.0.1:4780/metal-scar` | The music of Arknights: Endfield in the library |
| YouTube Music | `http://127.0.0.1:4780/youtube-music` | Search, similar songs, lyrics where there are some. Without an account |

## Start

You need [uv](https://docs.astral.sh/uv/).

```sh
uv run aurestia-plugins
```

In Aurestia, open **Sources**, choose **Plugin** and enter one of the addresses. Repeat it for the others you want. The program has to run while you listen.

The first start fetches the catalogues, which takes up to a minute. They are kept in `%LOCALAPPDATA%\aurestia-plugins` or `~/.cache/aurestia-plugins` and fetched again every six hours.

## For other devices

The program only answers this computer. To reach it from a phone, set a token first and enter the same one in Aurestia:

```sh
AURESTIA_PLUGINS_TOKEN=<a long random text> uv run aurestia-plugins --host 0.0.0.0
```

The token travels unencrypted, so use this in a network you trust.

## Good to know

- Monster Siren uses the address its own web site uses. It is not documented, so it can change. It is slow outside China, which is why the catalogue is kept.
- Metal Scar Radio has no site to play from. Its songs come from the official artist page on YouTube Music.
- When YouTube stops playing, update its reader: `uv lock --upgrade-package yt-dlp`.
- No sound is stored. The app plays straight from the sites. Their terms apply to you.

## Work on it

`uv run pytest` needs no network. A new source is one class in `src/aurestia_plugins/` with the methods of `Source`, added in `__main__.py`.
