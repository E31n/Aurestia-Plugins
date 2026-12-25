# /// script
# requires-python = ">=3.12"
# dependencies = ["requests>=2.32", "yt-dlp", "ytmusicapi>=1.12"]
# ///
"""YouTube Music without an account."""

from aurestia_plugin.run import run
from aurestia_plugin.youtube import YouTubeMusic

if __name__ == "__main__":
    run(lambda _: YouTubeMusic())
