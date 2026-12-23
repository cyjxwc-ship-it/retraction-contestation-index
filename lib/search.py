"""Paper-level evidence. Never infer an author-institution link by position."""
import re
import unicodedata
from functools import lru_cache
import json
import time
from urllib.parse import unquote, urlencode

from . import rw, screening


def words(value):
    if value.isascii():
        return tuple(re.findall(r"[a-z0-9]+", value.lower()))
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return tuple(re.findall(r"[^\W_]+", "".join(
        c for c in normalized if not unicodedata.combining(c))))


def doi(value):
    return unquote(re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
                          "", value.strip(), flags=re.I)).strip().lower()


def name_match(query, actual):
    if not query or not actual:
        return ""
    if len(query) == 1:
        return "partial" if query[0] in actual else ""
    if query == actual:
        return "exact"
    if len(query) > 1 and query == actual[-1:] + actual[:-1]:
        return "reversed"
    # Only skip middle names when the first and last tokens agree.
    if len(query) == 2 and len(actual) > 2 and query == (actual[0], actual[-1]):
        return "middle"
    if len(query) == len(actual) and query[-1] == actual[-1] and all(
            a == b or (min(len(a), len(b)) == 1 and a[0] == b[0])
            for a, b in zip(query[:-1], actual[:-1])):
        return "initial"
    return ""


def institutions(value, query):
    tokens = set(words(query))
    target = tokens - rw._GENERIC_AFF
    if not target:
        return []
    return [s.strip() for s in value.split(";") if target <= set(words(s))]


def date_key(record):
    m = re.match(r"(\d+)/(\d+)/(\d{4})", record["date"])
    return tuple(int(m[i]) for i in (3, 1, 2)) if m else (0, 0, 0)


@lru_cache(maxsize=1)
def ordered_rows():
    return sorted(rw._load(), key=date_key, reverse=True)


@lru_cache(maxsize=1)
def index():
    rows = ordered_rows()
    # Compact postings by author token. Normalize full signatures only for candidates.
    postings = {}
    for i, row in enumerate(rows):
        for token in set(words(row["authors"])):
            postings.setdefault(token, []).append(i)
    return rows, postings


RANK = {"exact": 0, "reversed": 1, "middle": 2, "initial": 3, "partial": 4}


def author_records(name, affiliation="", coauthor="", strict=False, require_aff=False):
    rows, postings = index()
    query, other = words(name), words(coauthor)
    if not query:
        return []
    results = []
    candidates = postings.get(query[-1], ())
    if len(query) > 1 and len(query[0]) > 1:
        first = set(postings.get(query[0], ()))
        if not strict:
            first.update(postings.get(query[0][0], ()))
        candidates = (i for i in candidates if i in first)
    for i in candidates:
        row = rows[i]
        authors = [a.strip() for a in row["authors"].split(";") if a.strip()]
        tokens = [words(a) for a in authors]
        matches = []
        for j, signature in enumerate(tokens):
            kind = name_match(query, signature)
            if not kind or (strict and RANK[kind] > 1):
                continue
            partners = [authors[k] for k, t in enumerate(tokens)
                        if other and k != j and name_match(other, t) in ("exact", "reversed")]
            if other and not partners:
                continue
            matches.append((RANK[kind], j, kind, partners))
        if not matches:
            continue
        _, _, kind, partners = min(matches)
        hits = institutions(row["institution"], affiliation) if affiliation else []
        if require_aff and affiliation and not hits:
            continue
        results.append(dict(row, match=kind, signatures=[authors[m[1]] for m in sorted(matches)],
                            institutions=hits, partners=partners))
    results.sort(key=lambda r: (RANK[r["match"]] > 1, not r["institutions"], RANK[r["match"]]))
    return results


def scan_dois(keys):
    """Use the original DOI lookup for all matches before UI pagination."""
    keys = list(dict.fromkeys(k.lower().strip() for k in keys if k))
    hits, checked = {}, set()
    if rw.PUBPEER_DEVKEY:
        deadline = time.monotonic() + 18
        for i in range(0, len(keys), 50):
            if time.monotonic() >= deadline:
                break
            if i:
                time.sleep(.4)
            chunk = keys[i:i + 50]
            found = rw.pubpeer_batch(chunk, report_error=True)
            if found is None:
                break
            checked.update(chunk)
            hits.update((k, found[k]) for k in chunk if k in found)
    return hits, checked


def search(params):
    mode = params.get("mode", "author")
    q = params.get("q", "").strip()
    if mode == "publications":
        return publications(q, params.get("cursor", "*"))
    task = None
    if mode in ("author", "paper") and words(q) and len(q) <= 512:
        key = doi(q)
        kind = "author" if mode == "author" else ("doi" if key.startswith("10.") and "/" in key else "title")
        task = screening.start(kind, key if kind == "doi" else q)
    rows = ordered_rows()
    if mode == "home":
        return dict(size=len(rows), **discussion_page(rows[:5]))
    if not words(q):
        raise ValueError("请输入有效的检索词")
    if mode == "batch":
        lines = list(dict.fromkeys(s.strip() for s in q.splitlines() if s.strip()))
        if len(lines) > 50:
            raise ValueError("每次最多查询 50 行")
        summaries, groups = [], []
        for line in lines:
            name, aff = rw._split_name_aff(line)
            found = author_records(name, aff)
            groups.append({r["doi"].lower() for r in found if r.get("doi")})
            summaries.append(dict(name=name, aff=aff, count=len(found),
                                  full=sum(RANK[r["match"]] <= 1 for r in found),
                                  related=sum(bool(r["institutions"]) for r in found)))
        hits, checked = scan_dois(sorted(set().union(*groups)))
        saved = rw.discussion_index()
        for row, keys in zip(summaries, groups):
            row.update(pubpeer_hits=len(keys.intersection(hits)),
                       pubpeer_checked=len(keys & checked), doi_count=len(keys),
                       pubpeer_saved=len(keys.intersection(saved)))
        return {"results": summaries}
    if mode == "author":
        results = author_records(q, params.get("aff", ""), params.get("co", ""),
                                 params.get("strict") == "1", params.get("require") == "1")
    elif mode == "paper":
        key = doi(q)
        if key.startswith("10.") and "/" in key:
            results = [r for r in rows if r["doi"] == key]
        else:
            terms = set(words(q))
            results = [r for r in rows if terms <= set(words(r["title"]))]
    else:
        raise ValueError("未知检索类型")
    saved = rw.discussion_index()
    evidence = dict(snapshot_date=next((v.get("snapshot") for v in saved.values()), None),
                    snapshot_count=len(saved))
    if mode == "paper":
        evidence["snapshot_matches"] = [dict(doi=k, title=v.get("title"), discussion=v)
            for k, v in saved.items() if (k == key if key.startswith("10.") and "/" in key
            else set(words(q)) <= set(words(v.get("title") or "")))]
    if mode == "author":
        saved = rw.discussion_index()
        candidates = {r["doi"].lower(): r for r in results if r.get("doi")}
        if not params.get("co") and params.get("require") != "1":
            query = words(q)
            for k, v in saved.items():
                if any(name_match(query, words(n)) in ("exact", "reversed", "middle")
                       for n in v.get("authors", [])):
                    candidates.setdefault(k, dict(title=v.get("title") or k))
        evidence.update(candidate_dois=len(candidates),
                        discussions=[dict(doi=k, title=r["title"], discussion=saved[k])
                                     for k, r in candidates.items() if k in saved])
    if task is not None:
        remote = screening.collect(task)
        if remote["status"] in ("unconfigured", "unavailable") and rw.PUBPEER_DEVKEY:
            titles = {r["doi"].lower(): r["title"] for r in results if r.get("doi")}
            if kind == "doi":
                titles.setdefault(key, key)
            hits, checked = scan_dois(titles)
            remote = dict(source="doi", checked=len(checked), candidates=len(titles),
                          status="ok" if checked and len(checked) == len(titles)
                          else "partial" if checked else "unavailable" if titles else "empty",
                          results=[dict(doi=k, title=titles[k], hit=True, count=v.get("total_comments"))
                                   for k, v in hits.items()])
        if remote["status"] == "unconfigured":
            remote = dict(status="snapshot", results=evidence.pop("snapshot_matches", []))
        evidence["screening"] = remote
        if mode == "author":
            known = {r["doi"] for r in remote["results"] if (r.get("discussion") or {}).get("comments")}
            evidence["discussions"] = [r for r in evidence["discussions"] if r["doi"] not in known]
    counts = {}
    for r in results:
        counts[r["nature"]] = counts.get(r["nature"], 0) + 1
    category = params.get("nature")
    if category:
        results = [r for r in results if r["nature"] == category]
    if params.get("sort") == "date":
        results.sort(key=date_key, reverse=True)
    start = max(0, int(params.get("offset", 0)))
    page = results[start:start + 10]
    return dict(total=len(results), counts=counts, **evidence, **discussion_page(page))


def discussion_page(page):
    saved = rw.discussion_index()
    return dict(pubpeer_inline=bool(rw.PUBPEER_DEVKEY),
                works=[dict(r, discussion=saved.get(r["doi"].lower())) for r in page])

def publications(name, cursor):
    """One page of author candidates, independent of the Retraction Watch index."""
    if not words(name) or len(name) > 200 or not cursor or len(cursor) > 8192:
        raise ValueError("请检查作者姓名或重新开始检索。")
    params = {"query.author": name, "rows": 40, "cursor": cursor,
              "select": "DOI,title,author"}
    try:
        raw = rw._fetch("https://api.crossref.org/works?" + urlencode(params), timeout=15)
        data = json.loads(raw)["message"]
        items = data["items"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("Crossref 暂不可用，未完成查询。")
    page = {}
    for item in items:
        key = doi(item.get("DOI") or "")
        if not key.startswith("10.") or "/" not in key:
            continue
        authors = item.get("author") or []
        names = [" ".join(filter(None, (a.get("given"), a.get("family"))))
                 or a.get("name", "") for a in authors]
        matched = [n for n in names if name_match(words(name), words(n))]
        page[key] = dict(doi=key, title=(item.get("title") or [key])[0],
                         signature=", ".join(matched or names[:3]), matched=bool(matched))
    live = rw.pubpeer_batch(list(page), report_error=True) if page else {}
    saved = rw.discussion_index()
    for key, row in page.items():
        row["checked"] = live is not None
        if key in saved:
            row["discussion"] = saved[key]
        if live and key in live:
            row["hit"] = True
            row["count"] = live[key].get("total_comments")
    return dict(papers=list(page.values()), examined=len(items),
                cursor=data.get("next-cursor") if len(items) == 40 else None)
