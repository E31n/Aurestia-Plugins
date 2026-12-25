"""Requests to the sites: one connection pool, short waits, a second try."""

from __future__ import annotations

from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .source import PluginError


def session() -> requests.Session:
    made = requests.Session()
    retry = Retry(total=3, backoff_factor=0.3, status_forcelist=(502, 503, 504), allowed_methods=("GET",))
    made.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
    made.headers["User-Agent"] = "Mozilla/5.0 (compatible; aurestia-plugins)"
    return made


def get_json(http: requests.Session, url: str, timeout: tuple[float, float] = (5, 12)) -> Any:
    try:
        reply = http.get(url, timeout=timeout)
        reply.raise_for_status()
        return reply.json()
    except requests.HTTPError as error:
        code = "notFound" if error.response.status_code == 404 else "unavailable"
        raise PluginError(code, f"the site answered {error.response.status_code}") from error
    except (requests.RequestException, ValueError) as error:
        raise PluginError("unavailable", "the site did not answer") from error


def get_text(http: requests.Session, url: str) -> str:
    try:
        reply = http.get(url, timeout=(5, 12))
        reply.raise_for_status()
        reply.encoding = "utf-8"
        return reply.text
    except requests.RequestException as error:
        raise PluginError("unavailable", "the site did not answer") from error
