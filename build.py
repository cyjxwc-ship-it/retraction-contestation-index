#!/usr/bin/env python3
"""Retraction & Contestation Index (RCI) — build script.

Builds `data/index.json` + `data/index.csv` from public sources:
  1. Retraction Watch database (Crossref public dataset, gitlab CSV)  — retraction reason/date
  2. Crossref REST API                                                 — title/venue/year/citation count
  3. PubPeer                                                           — post-publication contestation (comments/updates)

Pure stdlib; runs on Python 3.8+.
"""
import csv
import hashlib
import html as htmlmod
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, "cache")
DATA_DIR = os.path.join(BASE_DIR, "data")

RW_URL = "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv"
RW_CACHE = os.path.join(CACHE_DIR, "retraction_watch.csv")
OPENALEX_CACHE_DIR = os.path.join(CACHE_DIR, "openalex_cache")

MAILTO = "retraction-contestation-index@example.com"
UA = "RetractionContestationIndex/0.1 (mailto:%s)" % MAILTO

# PubPeer batch endpoint. devkey is the one PubPeer's browser extension uses for
# DOI batch lookups; override via env PUBPEER_DEVKEY.
PUBPEER_DEVKEY = os.environ.get("PUBPEER_DEVKEY", "1398b6d15b1d3f1b0d1c4b9e0d0d1c4b")
PUBPEER_BATCH = "https://pubpeer.com/v3/publications?devkey=" + PUBPEER_DEVKEY

NATURES = {"Retraction", "Expression of Concern", "Correction", "Reinstatement"}
NATURE_IS_RETRACTED = {"Retraction", "Reinstatement"}


class QuotaExhausted(Exception):
    """Raised when the OpenAlex daily API budget is exhausted (HTTP 429 daily_budget)."""


_OPENALEX_QUOTA_EXHAUSTED = False


def log(msg):
    print("[rci] " + msg, file=sys.stderr, flush=True)


def fetch(url, binary=False, retries=3, timeout=120):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            return data if binary else data.decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def post_json(url, payload, timeout=90):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json",
        "User-Agent": UA,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# ---------------------------------------------------------------- Retraction Watch

def ensure_rw():
    if os.path.exists(RW_CACHE) and os.path.getsize(RW_CACHE) > 1_000_000:
        log("using cached Retraction Watch CSV (%d bytes)" % os.path.getsize(RW_CACHE))
        return
    os.makedirs(CACHE_DIR, exist_ok=True)
    log("downloading Retraction Watch CSV (~68 MB) ...")
    data = fetch(RW_URL, binary=True, timeout=600)
    with open(RW_CACHE, "wb") as f:
        f.write(data)
    log("cached to %s (%d bytes)" % (RW_CACHE, len(data)))


def parse_rw():
    with open(RW_CACHE, "r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for r in reader:
            doi = (r.get("OriginalPaperDOI") or "").strip().lower()
            nature = (r.get("RetractionNature") or "").strip()
            if not doi or nature not in NATURES:
                continue
            rows.append({
                "doi": doi,
                "nature": nature,
                "reason": (r.get("Reason") or "").strip(),
                "date": (r.get("RetractionDate") or "").strip(),
                "journal": (r.get("Journal") or "").strip(),
                "publisher": (r.get("Publisher") or "").strip(),
                "authors": (r.get("Author") or "").strip(),
                "institution": (r.get("Institution") or "").strip(),
            })
    seen = {}
    for r in rows:
        seen.setdefault(r["doi"], r)
    uniq = list(seen.values())
    uniq.sort(key=lambda r: r["date"], reverse=True)
    return uniq


_RW_ROWS = None
_RW_BY_DOI = None


def rw_rows():
    """Full deduped Retraction Watch rows, cached in memory."""
    global _RW_ROWS
    if _RW_ROWS is None:
        ensure_rw()
        _RW_ROWS = parse_rw()
    return _RW_ROWS


def rw_by_doi():
    """DOI -> Retraction Watch record map (full database)."""
    global _RW_BY_DOI
    if _RW_BY_DOI is None:
        _RW_BY_DOI = {r["doi"]: r for r in rw_rows()}
    return _RW_BY_DOI


def get_rw_record(doi):
    """Full Retraction Watch record for a DOI (exact match), or None."""
    return rw_by_doi().get((doi or "").strip().lower())


# ---------------------------------------------------------------- Crossref

def enrich_crossref(doi):
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi) + "?mailto=" + MAILTO
    try:
        msg = json.loads(fetch(url, retries=2, timeout=60))["message"]
    except Exception:
        return None
    title = msg.get("title", [""])
    title = title[0] if title else ""
    venue = msg.get("container-title", [""])
    venue = venue[0] if venue else ""
    year = None
    try:
        year = msg["issued"]["date-parts"][0][0]
    except Exception:
        year = None
    return {
        "title": title,
        "venue": venue,
        "year": year,
        "cited_by_count": msg.get("is-referenced-by-count", 0) or 0,
    }


# ---------------------------------------------------------------- OpenAlex

def openalex_key():
    k = os.environ.get("OPENALEX_API_KEY")
    if k:
        return k.strip()
    p = os.path.join(CACHE_DIR, "openalex_key.txt")
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return f.read().strip()
    return None


def openalex_fetch(url, key=None):
    k = key or openalex_key()
    if k:
        url += ("&" if "?" in url else "?") + "api_key=" + k
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try:
                body = e.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            if "budget" in body.lower() or "rate limit" in body.lower():
                raise QuotaExhausted(body[:200])
        raise


def openalex_author(name, affiliation=None, key=None):
    """Disambiguate a person name to an OpenAlex author entity (cached)."""
    global _OPENALEX_QUOTA_EXHAUSTED
    cache_key = "author_" + hashlib.sha1((name + "|" + (affiliation or "")).encode("utf-8")).hexdigest()
    cache_path = os.path.join(OPENALEX_CACHE_DIR, cache_key + ".json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    url = "https://api.openalex.org/authors?search=" + urllib.parse.quote(name) + "&per-page=10"
    try:
        data = openalex_fetch(url, key=key)
    except QuotaExhausted:
        _OPENALEX_QUOTA_EXHAUSTED = True
        return None
    except Exception:
        return None
    tokens = [t for t in re.split(r"[\s,]+", name.strip()) if t]
    surname = tokens[-1].lower() if tokens else ""
    best = None
    best_score = -1.0
    for a in data.get("results", []):
        nm = (a.get("display_name") or "").lower()
        if surname and surname not in nm:
            continue
        score = 1.0
        if affiliation:
            insts = " ".join((i.get("display_name") or "") for i in (a.get("last_known_institutions") or [])).lower()
            aff_toks = set(re.findall(r"[a-z0-9]+", affiliation.lower()))
            inst_toks = set(re.findall(r"[a-z0-9]+", insts))
            if aff_toks:
                score += 0.5 * (len(aff_toks & inst_toks) / len(aff_toks))
        if score > best_score:
            best_score = score
            best = a
    try:
        os.makedirs(OPENALEX_CACHE_DIR, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(best, f)
    except Exception:
        pass
    return best


def openalex_works(author_id, max_works=300, key=None):
    """List an author's works (DOIs + retraction flag + citation count) — cached."""
    global _OPENALEX_QUOTA_EXHAUSTED
    cache_key = "works_" + hashlib.sha1(author_id.encode("utf-8")).hexdigest()
    cache_path = os.path.join(OPENALEX_CACHE_DIR, cache_key + ".json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    aid = author_id.rstrip("/").split("/")[-1]
    base = "https://api.openalex.org/works?filter=author.id:%s&per-page=100&sort=cited_by_count:desc" % aid
    works = []
    cursor = "*"
    while cursor and len(works) < max_works:
        try:
            data = openalex_fetch(base + "&cursor=" + urllib.parse.quote(cursor), key=key)
        except QuotaExhausted:
            _OPENALEX_QUOTA_EXHAUSTED = True
            break
        except Exception:
            break
        for w in data.get("results", []):
            works.append({
                "doi": (w.get("doi") or "").strip().lower(),
                "title": w.get("title") or "",
                "year": w.get("publication_year"),
                "is_retracted": bool(w.get("is_retracted")),
                "cited_by_count": w.get("cited_by_count", 0) or 0,
            })
        cursor = (data.get("meta") or {}).get("next_cursor")
        if not cursor:
            break
    works = works[:max_works]
    try:
        os.makedirs(OPENALEX_CACHE_DIR, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(works, f)
    except Exception:
        pass
    return works


# ---------------------------------------------------------------- PubPeer

def pubpeer_batch(dois, chunk=40):
    """Return ({doi: pubpeer_record}, success) for DOIs that have PubPeer comments.

    The v3/publications endpoint returns only papers that HAVE comments, so absence
    from the result means "scanned, no comments" — provided the request succeeded.
    """
    out = {}
    success = False
    for i in range(0, len(dois), chunk):
        c = dois[i:i + chunk]
        for attempt in range(3):
            try:
                body = post_json(PUBPEER_BATCH, {"dois": c})
                success = True
                pubs = body if isinstance(body, list) else (body.get("feedbacks") or [])
                for p in pubs:
                    if isinstance(p, dict):
                        doi = (p.get("id") or "").strip().lower()
                        if doi:
                            out[doi] = p
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(6 * (attempt + 1))
                    continue
                log("pubpeer batch HTTP %d (attempt %d)" % (e.code, attempt + 1))
                break
            except Exception as e:  # noqa: BLE001
                log("pubpeer batch error: %s" % e)
                break
        time.sleep(1)
    return out, success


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


def pubpeer_comments(url, full=False):
    """Extract comments from a PubPeer publication page.

    PubPeer ships the page data as a <script type="application/json"> block
    (Inertia props) whose `props.comments` array holds each comment's
    `contentMarkdown`, `user`, `role`, and `date`.

    full=False -> first 5 comments (for compact author profiles).
    full=True  -> every comment with its complete markdown text.
    """
    try:
        page = fetch(url, retries=2, timeout=60)
    except Exception:
        return None, None
    m = re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        return None, None
    try:
        data = json.loads(m.group(1))
    except Exception:
        return None, None
    comments = _find_list(data, "comments") or []
    out = []
    author_responded = False
    for c in comments:
        if not isinstance(c, dict):
            continue
        if (c.get("role") or "").lower() == "author":
            author_responded = True
        text = (c.get("contentMarkdown") or c.get("contentHtml") or "").strip()
        if text:
            out.append({
                "author": c.get("user") or "",
                "role": c.get("role") or "",
                "date": c.get("date") or "",
                "text": text,
            })
    if full:
        return out, author_responded
    return out[:5], author_responded


def enrich_pubpeer(works):
    dois = [w["doi"] for w in works]
    pp, ok = pubpeer_batch(dois)
    if not ok:
        log("WARNING: PubPeer batch unavailable — marking pubpeer as not-scanned")
    for w in works:
        doi = w["doi"]
        if not ok:
            w["signals"]["pubpeer"] = {"scanned": False, "error": "PubPeer unavailable during build"}
            continue
        if doi in pp:
            p = pp[doi]
            url = p.get("url") or None
            comments, responded = pubpeer_comments(url) if url else (None, None)
            w["signals"]["pubpeer"] = {
                "scanned": True,
                "total_comments": p.get("total_comments", 0) or 0,
                "url": url,
                "updates": [u.get("type") for u in (p.get("updates") or []) if isinstance(u, dict) and u.get("type")],
                "last_commented_at": p.get("last_commented_at") or None,
                "author_responded": responded,
                "comment_excerpts": [
                    {"author": c["author"], "role": c["role"], "date": c["date"], "excerpt": c["text"][:400]}
                    for c in (comments or [])
                ],
            }
        else:
            w["signals"]["pubpeer"] = {
                "scanned": True,
                "total_comments": 0,
                "url": None,
                "updates": [],
                "last_commented_at": None,
                "author_responded": None,
                "comment_excerpts": [],
            }


def pubpeer_full(doi):
    """Full PubPeer record for a DOI: counts, updates, and every comment (full text)."""
    d = (doi or "").strip().lower()
    if not d:
        return {"found": False, "scanned": False}
    pp, ok = pubpeer_batch([d])
    if not ok:
        return {"found": False, "scanned": False, "error": "PubPeer unavailable"}
    if d not in pp:
        return {"found": False, "scanned": True, "total_comments": 0}
    p = pp[d]
    url = p.get("url") or None
    comments, responded = pubpeer_comments(url, full=True) if url else (None, None)
    return {
        "found": True,
        "scanned": True,
        "total_comments": p.get("total_comments", 0) or 0,
        "url": url,
        "updates": [u.get("type") for u in (p.get("updates") or []) if isinstance(u, dict) and u.get("type")],
        "last_commented_at": p.get("last_commented_at") or None,
        "author_responded": responded,
        "comments": comments or [],
    }


def lookup_work(doi):
    """Unified work record: Retraction Watch + full PubPeer + Crossref metadata."""
    d = (doi or "").strip().lower()
    meta = enrich_crossref(d) if d else None
    return {
        "schema_version": "0.1",
        "entity": "work",
        "doi": d,
        "work": {
            "title": (meta or {}).get("title", "") or "",
            "venue": (meta or {}).get("venue", "") or "",
            "year": (meta or {}).get("year"),
        },
        "retraction": get_rw_record(d),
        "pubpeer": pubpeer_full(d),
        "as_of": time.strftime("%Y-%m-%d"),
    }


# ---------------------------------------------------------------- build

def build(candidates=250, limit=30):
    ensure_rw()
    rows = parse_rw()
    log("retraction records with DOI: %d" % len(rows))
    pool = rows[:candidates]
    log("enriching %d candidates via Crossref ..." % len(pool))

    enriched = []
    for i, r in enumerate(pool):
        meta = enrich_crossref(r["doi"])
        if meta is None:
            meta = {"title": "", "venue": r["journal"], "year": None, "cited_by_count": 0}
        nature = r["nature"]
        rec = {
            "doi": r["doi"],
            "work": {
                "title": meta["title"] or "",
                "title_retraction_prefixed": bool(meta["title"]) and meta["title"].upper().startswith("RETRACTED"),
                "venue": meta["venue"] or r["journal"],
                "year": meta["year"],
                "identifiers": {"openalex": None, "pubmed": None},
            },
            "signals": {
                "retraction": {
                    "is_retracted": nature in NATURE_IS_RETRACTED,
                    "type": nature.lower().replace(" ", "_"),
                    "reason": r["reason"] or None,
                    "date": r["date"] or None,
                    "notices": ["Retraction Watch record"],
                    "source": ["Retraction Watch"],
                    "source_url": "https://gitlab.com/crossref/retraction-watch-data",
                    "as_of": time.strftime("%Y-%m-%d"),
                    "confidence": "high",
                },
                "pubpeer": None,
                "citation_contamination": None,
            },
            "authors": [a.strip() for a in r["authors"].split(";") if a.strip()],
            "institutions": [a.strip() for a in r["institution"].split(";") if a.strip()],
            "cited_by_count": meta["cited_by_count"],
        }
        enriched.append(rec)
        if (i + 1) % 25 == 0:
            log("  enriched %d/%d" % (i + 1, len(pool)))
        time.sleep(0.2)

    enriched.sort(key=lambda r: r["cited_by_count"], reverse=True)
    top = enriched[:limit]

    log("enriching PubPeer for %d final works ..." % len(top))
    enrich_pubpeer(top)

    out = {
        "schema_version": "0.1",
        "index": "Retraction & Contestation Index (RCI)",
        "as_of": time.strftime("%Y-%m-%d"),
        "count": len(top),
        "works": top,
    }

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "index.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    with open(os.path.join(DATA_DIR, "index.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["doi", "title", "venue", "year", "retraction_type",
                    "retraction_date", "reason", "cited_by_count", "pubpeer_comments", "authors"])
        for r in top:
            pp = r["signals"].get("pubpeer") or {}
            w.writerow([
                r["doi"], r["work"]["title"], r["work"]["venue"], r["work"]["year"],
                r["signals"]["retraction"]["type"], r["signals"]["retraction"]["date"],
                r["signals"]["retraction"]["reason"], r["cited_by_count"],
                pp.get("total_comments", ""),
                "; ".join(r["authors"]),
            ])

    with_comments = [w for w in top if (w["signals"].get("pubpeer") or {}).get("total_comments")]
    log("wrote data/index.json (%d works) + data/index.csv" % len(top))
    log("  works with PubPeer comments: %d/%d" % (len(with_comments), len(top)))
    for r in top[:5]:
        pp = r["signals"].get("pubpeer") or {}
        log("  top: %s | cits=%d | pubpeer=%s | %s" % (
            r["doi"], r["cited_by_count"], pp.get("total_comments", "?"), r["work"]["title"][:50]))


# ---------------------------------------------------------------- author lookup

def match_rw(name, affiliation=None):
    """Match a person name against the Retraction Watch database.

    Returns a list of records (deduped by DOI) whose author field contains the
    surname and given name, scored by institution overlap when an affiliation hint
    is supplied. This is a *name match*, not an identity proof.
    """
    rows = rw_rows()
    tokens = [t for t in re.split(r"[\s,]+", name.strip()) if t]
    surname = tokens[-1].lower() if tokens else name.strip().lower()
    given = tokens[0].lower() if len(tokens) > 1 else ""
    out = []
    for r in rows:
        a_field = (r.get("authors") or "").lower()
        if not a_field or surname not in a_field:
            continue
        if given and given not in a_field:
            continue
        score = 0.35  # name-match base
        inst = (r.get("institution") or "").lower()
        if affiliation and inst:
            aff_toks = set(re.findall(r"[a-z0-9]+", affiliation.lower()))
            inst_toks = set(re.findall(r"[a-z0-9]+", inst))
            if aff_toks:
                score += 0.45 * (len(aff_toks & inst_toks) / len(aff_toks))
        out.append(dict(r, score=round(score, 2)))
    best = {}
    for r in out:
        if r["doi"] not in best or r["score"] > best[r["doi"]]["score"]:
            best[r["doi"]] = r
    return sorted(best.values(), key=lambda r: r["score"], reverse=True)


def s2_hindex(name):
    """Best-effort h-index from Semantic Scholar author search (free, no key)."""
    url = ("https://api.semanticscholar.org/graph/v1/author/search?query="
           + urllib.parse.quote(name) + "&fields=name,hIndex,paperCount,affiliations&limit=3")
    try:
        data = json.loads(fetch(url, retries=2, timeout=60))
    except Exception:
        return None
    q = name.lower()
    for a in data.get("data", []):
        nm = (a.get("name") or "").lower()
        if nm and nm == q:
            return {"name": a.get("name"), "h_index": a.get("hIndex"),
                    "paper_count": a.get("paperCount"), "source": "Semantic Scholar"}
    return None


def lookup_author(name, affiliation=None, key=None):
    """Build a unified author integrity profile from public sources."""
    global _OPENALEX_QUOTA_EXHAUSTED
    _OPENALEX_QUOTA_EXHAUSTED = False
    rw = match_rw(name, affiliation)
    retractions = [r for r in rw if r["nature"] == "Retraction"]
    eocs = [r for r in rw if r["nature"] == "Expression of Concern"]
    corrections = [r for r in rw if r["nature"] == "Correction"]

    # OpenAlex disambiguation + full works list
    oa_author = openalex_author(name, affiliation, key=key)
    oa_meta = None
    works = []
    if oa_author:
        oa_meta = {
            "openalex_id": oa_author.get("id"),
            "orcid": oa_author.get("orcid"),
            "h_index": (oa_author.get("summary_stats") or {}).get("h_index"),
            "works_count": oa_author.get("works_count"),
            "cited_by_count": oa_author.get("cited_by_count"),
            "topics": [t.get("display_name") for t in (oa_author.get("topics") or [])[:5]],
            "last_known_institutions": [i.get("display_name") for i in (oa_author.get("last_known_institutions") or [])],
        }
        works = openalex_works(oa_author.get("id"), key=key)

    # PubPeer across the author's FULL corpus (not only retracted works)
    scan_dois = list(dict.fromkeys([w["doi"] for w in works if w["doi"]] + [r["doi"] for r in rw]))[:300]
    pp, pp_ok = pubpeer_batch(scan_dois) if scan_dois else ({}, True)
    flagged_works = [{"doi": doi, "total_comments": p.get("total_comments", 0), "url": p.get("url") or None}
                     for doi, p in pp.items()]

    oa_retracted = [w for w in works if w.get("is_retracted")]

    h = (oa_meta or {}).get("h_index")
    h_source = "OpenAlex"
    if h is None:
        s2 = s2_hindex(name)
        h = (s2 or {}).get("h_index")
        h_source = "Semantic Scholar"

    profile = {
        "schema_version": "0.1",
        "entity": "author",
        "name": name,
        "affiliation_hint": affiliation,
        "openalex_quota_exhausted": _OPENALEX_QUOTA_EXHAUSTED,
        "identity": {
            "confidence": "high" if oa_author else ("medium" if rw else "low"),
            "openalex_disambiguated": bool(oa_author),
            "note": "Disambiguated against OpenAlex; name-matched against Retraction Watch. Verify at the paper level before acting.",
        },
        "openalex": oa_meta,
        "retraction_watch": {
            "matched_records": len(rw),
            "retraction_count": len(retractions),
            "expression_of_concern_count": len(eocs),
            "correction_count": len(corrections),
            "works": [
                {"doi": r["doi"], "journal": r["journal"], "nature": r["nature"],
                 "reason": r["reason"] or None, "date": r["date"] or None,
                 "institution": r["institution"] or None}
                for r in rw[:50]
            ],
        },
        "pubpeer": {
            "scanned": pp_ok,
            "works_scanned": len(scan_dois),
            "flagged_works": flagged_works,
            "flagged_count": len(flagged_works),
        },
        "openalex_works": {
            "scanned_works": len(works),
            "retracted_works": len(oa_retracted),
            "retracted_dois": [w["doi"] for w in oa_retracted[:50]],
        },
        "h_index": {"h_index": h, "source": h_source},
        "as_of": time.strftime("%Y-%m-%d"),
    }
    return profile


if __name__ == "__main__":
    import argparse
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", type=int, default=250)
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--author", type=str, default=None)
    ap.add_argument("--affiliation", type=str, default=None)
    ap.add_argument("--doi", type=str, default=None)
    args = ap.parse_args()
    if args.doi:
        print(json.dumps(lookup_work(args.doi), ensure_ascii=False, indent=2))
    elif args.author:
        p = lookup_author(args.author, args.affiliation)
        slug = re.sub(r"[^a-z0-9]+", "-", args.author.lower()).strip("-") or "author"
        os.makedirs(DATA_DIR, exist_ok=True)
        path = os.path.join(DATA_DIR, "author_%s.json" % slug)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False, indent=2)
        log("wrote %s" % path)
        print(json.dumps(p, ensure_ascii=False, indent=2))
    else:
        build(candidates=args.candidates, limit=args.limit)
