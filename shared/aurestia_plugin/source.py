"""What every source offers. A method that a source does not have answers with `unsupported`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar


class PluginError(Exception):
    """An answer the app understands. `code` is one of the protocol's codes."""

    STATUS: ClassVar[dict[str, int]] = {
        "unauthorized": 401,
        "notFound": 404,
        "unsupported": 501,
        "rateLimited": 429,
        "unavailable": 503,
        "invalid": 400,
    }

    def __init__(self, code: str, message: str, retry_after_ms: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after_ms = retry_after_ms

    @property
    def status(self) -> int:
        return self.STATUS[self.code]


def track(id: str, title: str, artists: list[str], **more: Any) -> dict[str, Any]:
    """One track of the protocol, without the fields that are not known."""
    base = {"id": id, "title": title, "artists": artists}
    return base | {key: value for key, value in more.items() if value is not None}


@dataclass
class Page:
    html: str = ""
    status: int = 200
    # Sends the browser there instead.
    to: str | None = None


class Source:
    id: ClassVar[str]
    name: ClassVar[str]
    version: ClassVar[str] = "0.1.0"
    capabilities: ClassVar[tuple[str, ...]] = ()
    indexable: ClassVar[bool] = False

    def manifest(self, auth: bool) -> dict[str, Any]:
        return {
            "asp": 1,
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "auth": "bearer" if auth else "none",
            "capabilities": list(self.capabilities),
            "indexable": self.indexable,
        }

    def start(self) -> None:
        """Called once, before the first request. Must not block."""

    def health(self) -> dict[str, Any]:
        return {"ok": True, "message": None}

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        raise PluginError("unsupported", "this source has no search")

    def track(self, id: str) -> dict[str, Any]:
        raise PluginError("unsupported", "this source has no track lookup")

    def album(self, id: str) -> dict[str, Any]:
        raise PluginError("unsupported", "this source has no albums")

    def artist(self, id: str) -> dict[str, Any]:
        raise PluginError("unsupported", "this source has no artists")

    def stream(self, id: str, max_kbps: int | None, accept: list[str]) -> dict[str, Any]:
        raise PluginError("unsupported", "this source cannot play")

    def lyrics(self, id: str) -> list[dict[str, Any]]:
        raise PluginError("unsupported", "this source has no lyrics")

    def similar(self, id: str, limit: int) -> list[dict[str, Any]]:
        raise PluginError("unsupported", "this source does not know similar songs")

    def playlists(self) -> list[dict[str, Any]]:
        raise PluginError("unsupported", "this source has no playlists")

    def playlist(self, id: str) -> dict[str, Any]:
        raise PluginError("unsupported", "this source has no playlists")

    def page(self, path: str, query: dict[str, str]) -> Page | None:
        """A page for the browser. Everybody on this computer can open it, so it must not give anything away."""
        return None

    def changes(self, cursor: str) -> dict[str, Any]:
        raise PluginError("unsupported", "this source cannot be indexed")
