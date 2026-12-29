# Plugins for Aurestia

| Plugin | What it brings |
|---|---|
| Metal Scar Radio | Arknights: Endfield albums, singles and EPs from YouTube Music |
| Monster Siren Records | The whole catalogue in the library, lossless sound, lyrics |
| YouTube Music | Search songs and general YouTube videos, similar songs and available lyrics. No account required. |
| Spotify | Your liked songs, saved albums and own playlists, and search. The sound comes from YouTube Music |

## License and third-party content

The original plugin code and tools in this repository are available under the [MIT License](LICENSE). Include the notice when you redistribute them. Third-party names, services, recordings, artwork and lyrics remain subject to their own terms. No music or artwork is included in the plugin downloads.

For a credit correction or removal request, [contact the maintainers](https://github.com/E31n/Aurestia-Plugins/issues) with the affected page or file and a link identifying the work. Keep account details and credentials private.

## Install

On **Android with Aurestia v0.0.4 or later**, extract the ZIP and choose **Settings → Plugins → Import plugin folder**. Select the individual folder containing `plugin.json` and `main.js`. Review the requested network hosts before you enable the plugin.

### Desktop

[Download the latest ZIPs](https://github.com/E31n/Aurestia-Plugins/releases/latest). Choose one plugin or the all-in-one bundle. Extract the ZIP directly into the folder from step 1, then skip to step 3. Each plugin needs its own folder containing `main.js` and `plugin.json`.

1. In Aurestia: **Settings, Plugins, Open the plugin folder**.
2. Paste folders from `plugins/` into it.
3. **Look again**, and switch on what you want.

Nothing else has to be installed. `python install.py` copies all of them for you.

A plugin runs in a sandbox: it reaches the sites named in its `plugin.json`, and never your files or other programs.

## Metal Scar Radio

The first refresh reads albums, singles and EPs from the [Metal Scar Radio artist page](https://music.youtube.com/channel/UC_wSsatRjjuF1xPlN9mtAPw). It may take a minute to populate the library. The plugin checks for new releases every 12 hours and reuses individual track lists for up to a week.

Playback uses the YouTube Music ID listed on each release. The plugin works on its own, so you do not need to enable the separate YouTube Music plugin. Availability depends on YouTube Music and your region.

## Spotify

Spotify wants everybody who uses its Web API to have an app of their own there. The plugin has a page that says how, step by step: **Open its page** in Settings, Plugins. In short:

1. Create an app at developer.spotify.com/dashboard. This needs a Premium account.
2. Enter the redirect address the page shows, and choose Web API.
3. Copy the client ID into the settings of the plugin, open its page again and sign in.

Spotify gives other apps no sound. A song is looked for on YouTube Music by title, artist and length, and played from there. What is not found there cannot be played. Playlists of other people stay out, because Spotify does not show their songs to other apps. The sign-in is kept in the keychain of your computer and allows reading your library, nothing else.

## Good to know

- Monster Siren uses the address its own web site uses. It is not documented, so it can change. It is slow outside China, which is why the catalogue is kept.
- YouTube gives the sound only to some of its own apps, and changes which. When songs stop playing, look at `APPS` in `js/youtube.js`: yt-dlp keeps a list of them in `yt_dlp/extractor/youtube/_base.py`.
- No sound is stored. The terms of the sites apply to you.

## Write one

A folder with `plugin.json` and `main.js`. Everything a script can use is in Aurestia's `plan/contracts/09`; Monster Siren is the example to begin with.

`js/` has the parts that several plugins share. `python bundle.py` puts them into each `main.js` between their marks, so that a plugin is always one file.

`node --test` runs the plugins with a made-up internet. For the real one, in the checkout of Aurestia:

```sh
AURESTIA_TRY=…/plugins/youtube-music AURESTIA_ASK="/search?q=a" cargo test -p au-engine --lib try_a_plugin -- --ignored --nocapture
```
