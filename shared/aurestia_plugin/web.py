"""Requests to the sites: one connection pool, short waits, a second try."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .source import PluginError


def session() -> requests.Session:
    made = requests.Session()
    retry = Retry(total=2, backoff_factor=0.3, status_forcelist=(502, 503, 504), allowed_methods=("GET",))
    made.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
    made.headers["User-Agent"] = "Mozilla/5.0 (compatible; aurestia-plugin)"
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


class Patient:
    """Answers of a site that sometimes takes half a minute, for an app that waits twenty seconds.

    A second request starts when the first one is slow, and the first answer counts. Both go on after the app has
    given up, so that its next try finds the answer here.
    """

    def __init__(
        self, ask: Callable[[str], Any], wait_s: float = 17.0, second_after_s: float = 4.0, keep_s: float = 300.0
    ):
        self._ask = ask
        self._wait_s = wait_s
        self._second_after_s = second_after_s
        self._keep_s = keep_s
        self._pool = ThreadPoolExecutor(8, thread_name_prefix="patient")
        self._lock = threading.Lock()
        self._running: dict[str, list[Future[Any]]] = {}
        self._known: dict[str, tuple[float, Any]] = {}

    def _start(self, key: str) -> None:
        def work() -> Any:
            answer = self._ask(key)
            with self._lock:
                now = time.monotonic()
                self._known = {k: v for k, v in self._known.items() if v[0] > now}
                self._known[key] = (now + self._keep_s, answer)
            return answer

        self._running.setdefault(key, []).append(self._pool.submit(work))

    def get(self, key: str) -> Any:
        begun = time.monotonic()
        while True:
            with self._lock:
                known = self._known.get(key)
                if known and known[0] > time.monotonic():
                    self._running.pop(key, None)
                    return known[1]
                running = [one for one in self._running.get(key, []) if not (one.done() and one.exception() is None)]
                self._running[key] = running
                passed = time.monotonic() - begun
                failed = [one for one in running if one.done()]
                if failed and len(failed) == len(running) and len(running) >= 2:
                    self._running.pop(key, None)
                    raise failed[-1].exception() or PluginError("unavailable", "the site did not answer")
                if not running or (len(running) == 1 and (failed or passed >= self._second_after_s)):
                    self._start(key)
                waiting = [one for one in self._running[key] if not one.done()]
            if passed >= self._wait_s:
                raise PluginError("unavailable", "the site is very slow right now", 3_000)
            wait(waiting, timeout=min(0.5, self._wait_s - passed), return_when=FIRST_COMPLETED)
