"""Internal adapter contract, independent of the vendor's private API schema."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

_pool = ThreadPoolExecutor(max_workers=2)
_lock = threading.Lock()
_cache = OrderedDict()
_pending = {}
_next = 0.0


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _request(kind, query):
    url = os.environ["RCI_SCREENING_URL"]
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS required")
    req = urllib.request.Request(url, json.dumps({kind: query}).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "Authorization": "Bearer " + os.environ["RCI_SCREENING_TOKEN"]})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=8) as resp:
        if resp.headers.get_content_type() != "application/json":
            raise ValueError("Not JSON")
        return json.loads(resp.read(4000000))


def _normalize(data):
    if not isinstance(data.get("results"), list) or type(data.get("complete")) is not bool:
        raise ValueError("Missing screening status")
    rows = {}
    for item in data["results"]:
        url = item["url"]
        if not re.fullmatch(r"https://pubpeer[.]com/publications/[A-Za-z0-9]+", url):
            raise ValueError("Invalid discussion URL")
        doi = (item.get("doi") or "").lower().strip()
        comments = [dict(text=c["text"], author=c.get("author"), date=c.get("date"),
                         is_author_response=bool(c.get("is_author_response")))
                    for c in item.get("comments", []) if c.get("text")]
        rows[doi or url] = dict(doi=doi, title=item.get("title") or doi or url, hit=True,
                                discussion=dict(url=url, comments=comments,
                                                total_comments=item.get("total_comments")))
    return dict(status="ok" if data["complete"] else "partial", results=list(rows.values()))


def _run(key):
    try:
        return _normalize(_request(*key))
    except urllib.error.HTTPError as exc:
        return dict(status="limited" if exc.code == 429 else "unavailable", results=[])
    except Exception:
        return dict(status="unavailable", results=[])


def _finish(key, future):
    global _next
    result = future.result()
    with _lock:
        _pending.pop(key, None)
        if result["status"] == "limited":
            _next = max(_next, time.monotonic() + 60)
        ttl = 300 if result["status"] in ("ok", "partial") else 30
        _cache[key] = (time.monotonic() + ttl, result)
        while len(_cache) > 32:
            _cache.popitem(last=False)


def start(kind, query):
    global _next
    if not os.getenv("RCI_SCREENING_URL") or not os.getenv("RCI_SCREENING_TOKEN"):
        return dict(status="unconfigured", results=[])
    key = (kind, " ".join(query.split()))
    now = time.monotonic()
    with _lock:
        if key in _cache and _cache[key][0] > now:
            return dict(_cache[key][1], cached=True)
        if key in _pending:
            return _pending[key]
        if now < _next or len(_pending) >= 2:
            return dict(status="limited", results=[])
        _next = now + 1
        future = _pending[key] = _pool.submit(_run, key)
    future.add_done_callback(lambda f: _finish(key, f))
    return future


def collect(task):
    if isinstance(task, dict):
        return task
    try:
        return task.result(timeout=9)
    except Exception:
        return dict(status="unavailable", results=[])
