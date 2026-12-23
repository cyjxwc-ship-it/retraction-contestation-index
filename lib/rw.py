"""Serverless backend helpers: compact Retraction Watch index + PubPeer fetch."""
from functools import lru_cache
import gzip
import json
import os
import re
import time
import urllib.request

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "rw_index.json.gz")
_DATA = None

from lib.pubpeer_config import pubpeer_key
PUBPEER_DEVKEY = pubpeer_key()
UA = "RCI/0.1"


def _load():
    global _DATA
    if _DATA is None:
        with gzip.open(_PATH, "rt", encoding="utf-8") as f:
            _DATA = json.load(f)
    return _DATA


def _fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _post_json(url, payload, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _find_list(obj, key):
    if isinstance(obj, dict):
        if key in obj and isinstance(obj[key], list):
            return obj[key]
        for v in obj.values():
            r = _find_list(v, key)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_list(v, key)
            if r:
                return r
    return None


def get_rw_record(doi):
    d = (doi or "").strip().lower()
    for r in _load():
        if r["doi"] == d:
            return r
    return None


def _name_tokens(name):
    tokens = [t for t in re.split(r"[\s,]+", (name or "").strip()) if t]
    surname = tokens[-1].lower() if tokens else ""
    given = tokens[0].lower() if len(tokens) > 1 else ""
    return surname, given


_GENERIC_AFF = {"university", "college", "institute", "of", "the", "and", "for",
                "hospital", "center", "centre", "school", "department", "dept",
                "univ", "national", "medical", "technology", "science", "sciences"}


def _affiliation_key(affiliation):
    """Extract the most distinctive token from an affiliation for matching/highlighting."""
    a = (affiliation or "").strip().lower()
    if not a:
        return ""
    tokens = [t for t in re.split(r"[\s,;，；]+", a) if t and t not in _GENERIC_AFF]
    return tokens[0] if tokens else a


def _split_name_aff(text):
    """Split 'Name, Affiliation' (comma / full-width comma / tab) into (name, affiliation)."""
    t = (text or "").strip()
    for sep in (",", "，", "\t"):
        if sep in t:
            name, aff = t.split(sep, 1)
            return name.strip(), aff.strip()
    return t, ""


def match_rw(name, affiliation=None):
    from .search import author_records
    return author_records(name, affiliation or "", require_aff=True)


def pubpeer_batch(dois, report_error=False):
    if not PUBPEER_DEVKEY:
        return None if report_error else {}
    if not dois:
        return {}
    try:
        body = _post_json("https://pubpeer.com/v3/publications?devkey=" + PUBPEER_DEVKEY, {"dois": dois})
        fb = body if isinstance(body, list) else body["feedbacks"]
        if not isinstance(fb, list):
            raise ValueError("Invalid response")
        return {p["id"].lower(): p for p in fb if isinstance(p, dict) and p.get("id")}
    except Exception:
        if report_error:
            return None
        return {}


def _parse_comments(url):
    """Fetch a PubPeer publication page and parse its comments."""
    comments, responded = [], None
    if not url:
        return comments, responded
    try:
        page = _fetch(url, timeout=10)
        m = re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', page, re.S)
        data = json.loads(m.group(1)) if m else {}
        for c in (_find_list(data, "comments") or []):
            if not isinstance(c, dict):
                continue
            if c.get("isAuthorResponse") or (c.get("role") or "").lower() == "author":
                responded = True
            text = (c.get("contentMarkdown") or c.get("contentHtml") or "").strip()
            if text:
                comments.append({
                    "number": c.get("number"),
                    "author": c.get("user") or "",
                    "role": c.get("role") or "",
                    "date": c.get("date") or "",
                    "created_at": c.get("createdAt") or "",
                    "text": text,
                    "upvotes": c.get("upvotes") or 0,
                    "downvotes": c.get("downvotes") or 0,
                    "is_author_response": bool(c.get("isAuthorResponse")),
                    "is_editor_response": bool(c.get("isEditorResponse")),
                })
    except Exception:
        pass
    return comments, responded


def _feedback_details(p, with_comments=False):
    url = p.get("url")
    d = {
        "total_comments": p.get("total_comments", 0) or 0,
        "url": url,
        "updates": [u.get("type") for u in (p.get("updates") or []) if isinstance(u, dict) and u.get("type")],
        "last_commented_at": p.get("last_commented_at"),
    }
    if with_comments:
        comments, responded = _parse_comments(url)
        d["comments"] = comments
        d["author_responded"] = responded
    return d


@lru_cache(maxsize=1)
def discussion_index():
    try:
        with open(os.path.join(os.path.dirname(_PATH), "index.json"), encoding="utf8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    try:
        with open(os.path.join(os.path.dirname(_PATH), "pubpeer_daily.json"), encoding="utf8") as f:
            daily = json.load(f)
        if daily["records"]:
            return {doi: dict(found=True, snapshot=daily["as_of"], **record)
                    for doi, record in daily["records"].items()}
    except (OSError, ValueError, KeyError):
        pass
    index = {}
    for w in data["works"]:
        pp = w["signals"].get("pubpeer") or {}
        url = pp.get("url") or ""
        if not re.fullmatch(r"https://pubpeer[.]com/publications/[A-Za-z0-9]+", url):
            continue
        index[w["doi"].strip().lower()] = dict(
            found=True, snapshot=data["as_of"], url=url,
            authors=w.get("authors", []), title=w["work"]["title"],
            total_comments=pp.get("total_comments"),
            comments=[dict(author=c.get("author"), role=c.get("role"), text=c["excerpt"])
                      for c in pp.get("comment_excerpts", []) if c.get("excerpt")])
    return index


def pubpeer_full(doi):
    d = (doi or "").strip().lower()
    saved = discussion_index().get(d)
    pp = pubpeer_batch([d], report_error=True)
    if pp and d in pp:
        details = _feedback_details(pp[d], with_comments=True)
        if details["comments"] or not saved:
            return {"found": True, **details}
    elif saved:
        comments, responded = _parse_comments(saved["url"])
        if comments:
            return dict(found=True, comments=comments, url=saved["url"],
                        author_responded=responded)
    if saved:
        return saved
    if pp is None:
        return {"found": False, "unavailable": True}
    return {"found": False, "total_comments": 0}


def lookup_work(doi):
    d = (doi or "").strip().lower()
    return {
        "schema_version": "0.1",
        "entity": "work",
        "doi": d,
        "retraction": get_rw_record(d),
        "pubpeer": pubpeer_full(d),
        "as_of": time.strftime("%Y-%m-%d"),
    }


def _author_result(name, recs, pp_map, comments_budget=None):
    surname, given = _name_tokens(name)
    ret = [r for r in recs if r["nature"] == "Retraction"]
    eoc = [r for r in recs if r["nature"].casefold() == "expression of concern"]
    cor = [r for r in recs if r["nature"] == "Correction"]
    flagged = []
    for r in recs:
        p = pp_map.get(r["doi"])
        if not p:
            continue
        with_comments = bool(comments_budget and comments_budget[0] > 0 and (p.get("total_comments", 0) or 0) > 0)
        fw = _feedback_details(p, with_comments=with_comments)
        fw["doi"] = r["doi"]
        if with_comments and comments_budget:
            comments_budget[0] -= 1
        flagged.append(fw)
    institutions = set()
    variants = set()
    for r in recs:
        inst = (r.get("institution") or "").strip()
        if inst:
            institutions.add(inst)
        variants.update(r.get("signatures", []))
    need_disamb = bool(recs)
    disambiguation = {
        "needed": need_disamb,
        "matched_name_variants": sorted(variants),
        "distinct_institutions": sorted(institutions),
        "note": "Candidate records only. Verify identity with the original paper.",
    }
    return {
        "schema_version": "0.1",
        "entity": "author",
        "name": name,
        "matched_surname": surname,
        "matched_given": given,
        "identity": {"confidence": "medium" if recs else "low",
                     "note": "name-matched against Retraction Watch; verify at paper level"},
        "retraction_watch": {
            "matched_records": len(recs),
            "retraction_count": len(ret),
            "expression_of_concern_count": len(eoc),
            "correction_count": len(cor),
            "works": recs[:50],
        },
        "pubpeer": {"flagged_works": flagged, "flagged_count": len(flagged)},
        "disambiguation": disambiguation,
        "as_of": time.strftime("%Y-%m-%d"),
    }


def lookup_author(name, affiliation=None):
    recs = match_rw(name, affiliation)
    pp = pubpeer_batch([r["doi"] for r in recs])
    res = _author_result(name, recs, pp, comments_budget=[999])
    res["affiliation_filter"] = (affiliation or "").strip() or None
    res["affiliation_key"] = _affiliation_key(affiliation)
    return res


def lookup_authors(names, chunk_size=50, delay=0.4):
    """Batch lookup with segmented PubPeer retrieval to avoid rate-limiting.

    All matched DOIs are aggregated, then PubPeer is queried in chunks of
    `chunk_size` with a short `delay` between chunks (segmented retrieval).
    """
    all_dois = set()
    per = []
    for text in names:
        name, aff = _split_name_aff(text)
        recs = match_rw(name, aff)
        for r in recs:
            all_dois.add(r["doi"])
        per.append((name, aff, recs))
    pp_map = {}
    dois = sorted(all_dois)
    for i in range(0, len(dois), chunk_size):
        pp_map.update(pubpeer_batch(dois[i:i + chunk_size]))
        if i + chunk_size < len(dois):
            time.sleep(delay)
    comments_budget = [20]  # fetch full comments for up to 20 flagged works to stay within time limit
    results = []
    for name, aff, recs in per:
        res = _author_result(name, recs, pp_map, comments_budget)
        res["affiliation_filter"] = aff or None
        res["affiliation_key"] = _affiliation_key(aff)
        results.append(res)
    return results
