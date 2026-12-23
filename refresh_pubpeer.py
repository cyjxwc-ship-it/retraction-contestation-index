"""Import a licensed, redistributable daily export. Never request PubPeer HTML."""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import urllib.request
from urllib.parse import urlsplit

TARGET = Path("data/pubpeer_daily.json")


def normalize(payload, previous):
    day = date.fromisoformat(payload["as_of"])
    if not date.fromisoformat(previous) <= day <= datetime.now(timezone.utc).date():
        raise ValueError("Stale or future snapshot")
    if payload.get("complete") is not True or payload.get("redistributable") is not True:
        raise ValueError("Only complete, redistributable exports may be published")
    records = {}
    for item in payload["results"]:
        key = item["doi"].strip().lower()
        if not re.fullmatch(r"10[.]\d{4,9}/\S+", key) or key in records:
            raise ValueError("Invalid or duplicate DOI")
        if not re.fullmatch(r"https://pubpeer[.]com/publications/[A-Za-z0-9]+", item["url"]):
            raise ValueError("Invalid discussion URL")
        authors = item["authors"]
        if not isinstance(authors, list) or not authors or not all(isinstance(a,str) and a.strip() for a in authors):
            raise ValueError("Invalid authors")
        comments = []
        for c in item.get("comments", []):
            if not isinstance(c["text"], str) or not c["text"].strip():
                raise ValueError("Missing comment text")
            comments.append(dict(text=c["text"][:400], author=str(c.get("author") or ""), date=str(c.get("date") or "")))
        total = item["total_comments"]
        if type(total) is not int or total < max(1, len(comments)) or not isinstance(item["title"], str):
            raise ValueError("Invalid article")
        records[key] = dict(title=item["title"], authors=authors, url=item["url"],
                            total_comments=total, comments=comments)
    if not records or len(records) != payload["count"]:
        raise ValueError("Empty or incomplete export")
    return dict(as_of=day.isoformat(), records=records)


def refresh():
    url = os.environ.get("RCI_PUBPEER_EXPORT_URL")
    if not url:
        print("::warning::No licensed export configured. Keeping the last snapshot.")
        return
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS required")
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    if os.getenv("RCI_PUBPEER_EXPORT_TOKEN"):
        request.add_unredirected_header("Authorization", "Bearer " + os.environ["RCI_PUBPEER_EXPORT_TOKEN"])
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.loads(response.read(24000000))
    previous = json.loads(TARGET.read_text("utf8"))["as_of"]
    data = normalize(payload, previous)
    tmp = TARGET.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1)+"\n", encoding="utf8")
    tmp.replace(TARGET)


if __name__ == "__main__":
    try:
        refresh()
    except Exception:
        raise SystemExit("PubPeer export unavailable or invalid. Previous snapshot retained.")
