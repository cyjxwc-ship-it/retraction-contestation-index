"""Serverless backend helpers: compact Retraction Watch index + PubPeer fetch."""
import gzip
import json
import os
import re
import time
import urllib.request

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "rw_index.json.gz")
_DATA = None

PUBPEER_DEVKEY = os.environ.get("PUBPEER_DEVKEY", "1398b6d15b1d3f1b0d1c4b9e0d0d1c4b")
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


def match_rw(name):
    surname, given = _name_tokens(name)
    out = []
    for r in _load():
        a = (r.get("authors") or "").lower()
        if not a or surname not in a:
            continue
        if given and given not in a:
            continue
        out.append(r)
    return out


def pubpeer_batch(dois):
    if not dois:
        return {}
    try:
        body = _post_json("https://pubpeer.com/v3/publications?devkey=" + PUBPEER_DEVKEY, {"dois": dois})
        fb = body.get("feedbacks", []) if isinstance(body, dict) else []
        return {p["id"].lower(): p for p in fb if isinstance(p, dict) and p.get("id")}
    except Exception:
        return {}


def _parse_comments(url):
    """Fetch a PubPeer publication page and parse its comments."""
    comments, responded = [], None
    if not url:
        return comments, responded
    try:
        page = _fetch(url)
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


def pubpeer_full(doi):
    d = (doi or "").strip().lower()
    pp = pubpeer_batch([d])
    if d not in pp:
        return {"found": False, "total_comments": 0}
    details = _feedback_details(pp[d], with_comments=True)
    return {"found": True, **details}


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
    eoc = [r for r in recs if r["nature"] == "Expression of Concern"]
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
        for a in (r.get("authors") or "").split(";"):
            a = a.strip()
            if a and surname in a.lower():
                variants.add(a)
    need_disamb = len(institutions) > 1 or len(variants) > 1
    disambiguation = {
        "needed": need_disamb,
        "matched_name_variants": sorted(variants),
        "distinct_institutions": sorted(institutions),
        "note": ("该姓名匹配到多条记录，且机构/署名变体不一致，可能对应多位同名作者，请核对机构后消歧"
                 if need_disamb else "匹配记录署名与机构一致，同名消歧风险低"),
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


def lookup_author(name):
    recs = match_rw(name)
    pp = pubpeer_batch([r["doi"] for r in recs])
    return _author_result(name, recs, pp, comments_budget=[999])


def lookup_authors(names, chunk_size=50, delay=0.4):
    """Batch lookup with segmented PubPeer retrieval to avoid rate-limiting.

    All matched DOIs are aggregated, then PubPeer is queried in chunks of
    `chunk_size` with a short `delay` between chunks (segmented retrieval).
    """
    all_dois = set()
    per = []
    for name in names:
        recs = match_rw(name)
        for r in recs:
            all_dois.add(r["doi"])
        per.append((name, recs))
    pp_map = {}
    dois = sorted(all_dois)
    for i in range(0, len(dois), chunk_size):
        pp_map.update(pubpeer_batch(dois[i:i + chunk_size]))
        if i + chunk_size < len(dois):
            time.sleep(delay)
    comments_budget = [20]  # fetch full comments for up to 20 flagged works to stay within time limit
    return [_author_result(name, recs, pp_map, comments_budget) for name, recs in per]
