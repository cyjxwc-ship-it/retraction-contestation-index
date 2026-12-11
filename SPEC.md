# Retraction & Contestation Index (RCI) — Specification v0.1

> **中文速览**：这是一个以 DOI 为键的、开放的「撤稿 + 发表后质疑」索引，目标是成为学术引用图之上的「可信层」。
> 它只记录公开可查的事件（某论文被撤稿、被谁质疑），**绝不**断言「谁学术不端」。这是给未来技术合伙人、基金与数据用户的规范文件。
> 数据 CC0，schema 开放，任何工具（OpenAlex/Crossref/Scholar/期刊/研究者）都能在它上面盖东西——和 OpenAlex 同一个物种。

---

## 1. Purpose

Build an **open, DOI-keyed index of retractions and post-publication contestations**, forming the seed of a public **trust layer** over the scholarly citation graph. It answers, per work / author / venue:

- Was this work retracted, corrected, or flagged with an expression of concern — and why?
- Has this work been publicly contested (PubPeer), how seriously, and did the author respond?
- Does this work cite retracted work, or is it cited by retracted work (citation contamination)?
- At author and venue level: how many retractions / contestations, and is the pattern systematic or isolated?

## 2. Principles

1. **Record public events only. Never assert misconduct.** A retraction is a fact; authorship of that retraction is a fact; "this author is fraudulent" is a judgment we never make.
2. **DOI (or a stable ID) is the atomic key.**
3. **Every signal carries `source` + `source_url` + `as_of` + `confidence`.**
4. **Separate three kinds of data**: *factual record* (a retraction exists), *allegation* (a PubPeer comment), *aggregate* (an author has N retractions). They must never be conflated.
5. **Open schema, CC0 data** (mirroring OpenAlex). Paid value-adds live *on top*, never on the base data.

## 3. Entities (v0.1)

| Entity | Key | Canonical fields |
|---|---|---|
| `work` | DOI | title, venue, year, authors[], identifiers{openalex, pubmed, arxiv} |
| `author` | disambiguated ID (ORCID → OpenAlex author ID) | name, affiliations[], identifiers{orcid, openalex, scopus} |
| `institution` | OpenAlex/ROR ID | name, country |
| `venue` | ISSN | name, publisher |

v0.1 covers `work` (retraction + PubPeer) **and** an on-demand `author` integrity profile (§5b); institution/venue aggregates remain v0.2.

## 4. Signals

### 4.1 Work-level

| Signal | Values / fields | Sources |
|---|---|---|
| `retraction` | `type` ∈ {retraction, expression_of_concern, correction, reinstatement}; `reason` (controlled vocab + free text); `date` | Retraction Watch (Crossref), Crossref `update-to`/`is-retracted-by`, OpenAlex `is_retracted` |
| `pubpeer` | `scanned`, `total_comments`, `updates[]`, `author_responded`, `comment_excerpts[]`, `url`, `last_commented_at` | PubPeer |
| `citation_contamination` | `cites_retracted[]` (DOIs), `cited_by_retracted[]` (DOIs) | Crossref references, OpenAlex citations |

### 4.2 Author-level aggregates (v0.2)

`retraction_count`, `contested_count`, `retraction_share` (retractions / total works), `pattern` ∈ {none, isolated, systematic}, `identity_confidence`.

### 4.3 Venue-level aggregates (v0.2)

`retraction_count`, `retraction_rate` (per 1,000 papers), `paper_mill_exposure` (share of retractions flagged paper-mill).

## 5. Record schema (JSON)

```json
{
  "schema_version": "0.1",
  "doi": "10.1016/S0140-6736(97)11096-0",
  "work": {
    "title": "Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive developmental disorder in children",
    "title_retraction_prefixed": true,
    "venue": "The Lancet",
    "year": 1998,
    "identifiers": { "openalex": null, "pubmed": null }
  },
  "signals": {
    "retraction": {
      "is_retracted": true,
      "type": "retraction",
      "reason": null,
      "date": null,
      "notices": ["OpenAlex is_retracted=True"],
      "source": ["OpenAlex"],
      "source_url": "https://api.openalex.org/works/doi:10.1016/S0140-6736(97)11096-0",
      "as_of": "2026-12-08",
      "confidence": "high"
    },
    "pubpeer": {
      "scanned": true,
      "total_comments": 12,
      "url": "https://pubpeer.com/publications/0000000",
      "updates": ["RETRACTED"],
      "last_commented_at": "2024-05-01",
      "author_responded": false,
      "comment_excerpts": []
    },
    "citation_contamination": null
  }
}
```

`null` = "not yet enriched", never "clean". A null `pubpeer` means "we have not scanned it", not "no comments".

## 5b. Author integrity profile (on-demand query)

The **author is the primary query entity**: give a name, get every public integrity
signal for that name, unified from Retraction Watch + PubPeer + OpenAlex + Semantic
Scholar. The profile disambiguates the name against OpenAlex (author ID, full works,
h-index) so name-matched retraction records can be checked against a real identity.

```bash
python build.py --author "Given Surname" --affiliation "Institution"
# -> data/author_given-surname.json
```

```json
{
  "schema_version": "0.1",
  "entity": "author",
  "name": "Nurul Nadia Rudi",
  "affiliation_hint": "Universiti Tun Hussein Onn Malaysia",
  "identity": { "confidence": "high", "note": "name-matched; verify at paper level before acting" },
  "retraction_watch": {
    "matched_records": 2,
    "retraction_count": 2,
    "expression_of_concern_count": 0,
    "correction_count": 0,
    "works": [ { "doi": "...", "nature": "Retraction", "reason": "...", "date": "...", "institution": "..." } ]
  },
  "pubpeer": { "scanned": true, "flagged_works": [], "flagged_count": 0 },
  "h_index": { "h_index": 0, "source": "Semantic Scholar" },
  "as_of": "2026-12-08"
}
```

A name match is **not** an identity proof; the profile reports confidence and keeps
each record's paper-level institution so a human can disambiguate.

## 6. Sources & mapping

| Source | Provides | License | Access |
|---|---|---|---|
| Retraction Watch (via Crossref dataset) | retraction records + reasons + dates | public dataset | gitlab CSV (~73k rows) |
| Crossref | `update-to`/`is-retracted-by` relations; references | open | REST API |
| OpenAlex | `is_retracted`, works/authors/venues, citations | CC0 | REST API |
| PubPeer | post-publication comments (DOI-keyed) | public web | DOI batch endpoint + page parse (no official API) |
| *(later)* paper-mill detectors, replication projects | paper-mill flags, replication status | TBD | TBD |

## 7. Confidence & verification

- `high` = record matches name **and** institution/journal/DOI cross-check.
- `medium` = name matches, partial cross-check.
- `low` = name-only match (explicitly flagged as "name-match only, confirm before acting").
- Identity anchors are `VERIFIED / PARTIAL / UNVERIFIED` (≥2 independent public sources for VERIFIED).
- **Legal guardrail**: only public records are stored; every signal links its source; a "no record" is always reported as "not found in scanned sources", never "clean".

## 8. Out of scope (v0.1)

- Image-manipulation / ML forensics (Proofig, ImageTwin, STM Integrity Hub lane).
- Citation *sentiment* (Scite lane).
- Replication scoring.
- Non-English coverage (a later, valuable extension — do not let it block the seed).

## 9. Roadmap

- **v0.1 (now)** — schema + methodology + seed (curated high-profile retracted/contested works), open on GitHub/Zenodo.
- **v0.2** — author/venue aggregates + a minimal public lookup ("paste a DOI → trust record").
- **v0.3** — API + citation-contamination edges + community contributions.
- **v1.0** — the open trust layer; grant-funded; others build on it.

## 10. Sustainability

OpenAlex model: **base data free/CC0, paid services on top**. Funders in this exact lane already exist — Open Philanthropy granted $900k to the Center for Scientific Integrity (Retraction Watch's parent) for "paper trustworthiness" (Medical Evidence Project); Arcadia / Wellcome / Navigation Fund fund OpenAlex. A dedicated "research integrity graph" is a fundable metascience project.

## 11. Seed

Live seed records (verified against Crossref/OpenAlex on 2026-12-08) live in `seed/works-sample.json`.
