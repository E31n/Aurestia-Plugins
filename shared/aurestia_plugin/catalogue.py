"""A whole catalogue, kept on disk. The sites are slow and far away; the app waits ten seconds at most."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .source import PluginError

log = logging.getLogger(__name__)
PAGE = 400


class Catalogue:
    """Tracks by id. `load` fetches all of them; it runs in the background, never inside a request."""

    def __init__(self, file: Path, load: Callable[[], list[dict[str, Any]]], max_age_s: float = 6 * 3600):
        self._file = file
        self._load = load
        self._max_age_s = max_age_s
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._working = False
        self._problem: str | None = None
        self._tracks: dict[str, dict[str, Any]] = {}
        self._revision = ""
        self._fetched_at = 0.0
        self._read()

    def _read(self) -> None:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            self._put(data["tracks"], float(data["fetchedAt"]))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("%s is not readable and will be fetched again: %s", self._file.name, error)

    def _put(self, tracks: list[dict[str, Any]], fetched_at: float) -> None:
        text = json.dumps(tracks, ensure_ascii=False, sort_keys=True)
        with self._lock:
            self._tracks = {item["id"]: item for item in tracks}
            self._revision = hashlib.sha256(text.encode()).hexdigest()[:16]
            self._fetched_at = fetched_at
        self._ready.set()

    def forget(self) -> None:
        """It belongs to somebody who has signed out."""
        with self._lock:
            self._tracks = {}
            self._revision = ""
            self._fetched_at = 0.0
        self._ready.clear()
        self._file.unlink(missing_ok=True)

    def refresh(self) -> None:
        """Fetch again if it is old. Returns at once."""
        with self._lock:
            if self._working or time.time() - self._fetched_at < self._max_age_s:
                return
            self._working = True
        threading.Thread(target=self._work, name=f"load {self._file.stem}", daemon=True).start()

    def _work(self) -> None:
        try:
            tracks = self._load()
            if not tracks:
                raise PluginError("unavailable", "the site sent an empty catalogue")
            now = time.time()
            self._put(tracks, now)
            self._problem = None
            self._file.parent.mkdir(parents=True, exist_ok=True)
            part = self._file.with_suffix(".part")
            part.write_text(json.dumps({"fetchedAt": now, "tracks": tracks}, ensure_ascii=False), encoding="utf-8")
            part.replace(self._file)
            log.info("%s: %d songs", self._file.stem, len(tracks))
        except Exception as error:  # noqa: BLE001 - a background thread has nobody else to tell
            self._problem = str(error)
            log.warning("%s could not be loaded: %s", self._file.stem, error)
        finally:
            with self._lock:
                self._working = False

    def tracks(self, wait_s: float = 8.0) -> dict[str, dict[str, Any]]:
        self.refresh()
        if not self._ready.wait(wait_s):
            raise PluginError("unavailable", self._problem or "the catalogue is still loading", 15_000)
        with self._lock:
            return self._tracks

    def health(self) -> dict[str, Any]:
        self.refresh()
        if self._ready.wait(8.0):
            return {"ok": True, "message": None}
        return {"ok": False, "message": self._problem or "The catalogue is still loading. Try again in a minute."}

    def one(self, id: str) -> dict[str, Any]:
        found = self.tracks().get(id)
        if found is None:
            raise PluginError("notFound", "no such song")
        return found

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        """Every word must be somewhere; titles that start with the text come first."""
        needle = query.casefold().strip()
        words = needle.split()
        if not words:
            return []
        hits = []
        for item in self.tracks().values():
            title = item["title"].casefold()
            text = " ".join([title, item.get("album", "").casefold(), *(a.casefold() for a in item["artists"])])
            if all(word in text for word in words):
                hits.append((not title.startswith(needle), needle not in title, title, item))
        hits.sort(key=lambda hit: hit[:3])
        return [hit[3] for hit in hits[:limit]]

    def changes(self, cursor: str) -> dict[str, Any]:
        """The whole catalogue page by page, or nothing while it is the one the app has.

        A cursor is `<revision>` when done and `<revision>:<offset>` in between. Songs that left the
        site are not announced: the app keeps playing what it has, and the song itself says that it is gone.
        """
        tracks = self.tracks()
        with self._lock:
            revision = self._revision
        done, _, offset = cursor.partition(":")
        if done == revision and not offset:
            return {"upserts": [], "removed": [], "cursor": revision, "more": False}
        start = int(offset) if done == revision and offset.isdigit() else 0
        items = list(tracks.values())
        end = start + PAGE
        more = end < len(items)
        return {
            "upserts": items[start:end],
            "removed": [],
            "cursor": f"{revision}:{end}" if more else revision,
            "more": more,
        }
