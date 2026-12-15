# Retraction & Contestation Index (RCI)

An **open, DOI-keyed index of retractions and post-publication contestations** — the seed of a public *trust layer* over the scholarly citation graph.

It answers, per work:

- Was this work retracted, corrected, or flagged with an expression of concern — and **why**?
- Who are the authors and institutions behind it?
- How heavily cited is it (and therefore how far its influence may have already spread)?

> **Principle:** RCI records **public events only**. A retraction is a fact; it is *never* a judgment that an author committed misconduct. Every signal carries a source, a source URL, an `as_of` timestamp, and a confidence level. Missing data is reported as *"not yet scanned"* — **never** as *"clean"*.

---

## 🚀 Live service (deployed)

**URL**: https://retraction-contestation-index.vercel.app

以下为原有服务的查询接口。新版检索界面与本地预览见下文。

| 查询 | Endpoint |
|---|---|
| 论文（DOI） | `/api/work?doi=10.xxxx/yyyy` |
| 作者（姓名） | `/api/author?name=Given+Surname` |
| 批量作者 | `/api/authors?names=Name1\|Name2\|Name3` |

### 数据来源（线上版 — 全部真实公开数据库，零 AI 调用）

| 数据 | 来源 | 是否联网 |
|---|---|---|
| 撤稿类型/原因/日期/期刊/作者/机构/标题 | **Retraction Watch** 官方 CSV（Crossref 托管），压缩为 `data/rw_index.json.gz` | 否（读本地） |
| PubPeer 评论全文（编号/评论人/角色/日期/投票/正文） | **PubPeer** 公开 API + 页面解析 | 是（实时） |

> **线上服务不调用任何大模型 / AI。** OpenAlex、Crossref、Semantic Scholar 只出现在本地离线构建脚本 `build.py`（用于 h-index / 引用数富化），**未上线**。线上答案的每一个字，要么来自 Retraction Watch 官方登记，要么是 PubPeer 用户的评论原文。

### 数据新鲜度 & 自动更新

撤稿数据通过 GitHub Actions 定时任务（`.github/workflows/update-rw-data.yml`）**每天 02:00 UTC 自动刷新**：

1. 下载最新 Retraction Watch CSV → 重建索引；
2. 若有变化 → **`amend` 合并提交 + `force-push`**（避免 git 历史以 ~12MB/天 膨胀）；
3. **自动清理**旧的工作流运行记录（只保留最近 7 次）；
4. 推送触发 Vercel 自动重新部署。

手动触发：GitHub 仓库 → **Actions** → *Update Retraction Watch data* → **Run workflow**。

---

## Search workspace / 检索工作台

Run `python preview.py` from the repository root with Python 3.8+ and open
http://127.0.0.1:8765. The preview uses the bundled Retraction Watch snapshot.
Only the discussion button requests live PubPeer data. For Flask, install
`requirements.txt` and run `python app.py`. Run `python -m unittest -v test_search`
to check the matching rules.

- `GET /api/search?mode=author&q=Ping+Liu&aff=Otago` ranks paper-level affiliation
  matches within full and weaker name groups. Use distinctive words like Otago.
  Generic words such as University alone provide no evidence. Add `require=1`
  to filter, `strict=1` for full or surname-first signatures, and `co=...` for
  a separate coauthor signature. No author-to-institution link is inferred.
- `mode=paper` accepts a DOI, DOI link or title keywords in `q`. Each notice is
  a separate record. Both modes accept `nature`, `sort=date` and `offset`
  (ten events per page). Counts refer to notices, not unique papers or people.
- POST form fields `mode=batch` and `q` to the same route for up to 50 lines.
  Use a name followed by a tab or comma and optional affiliation. Enter given
  name first in batch mode. Use the individual search for “Surname, Given”.
- The rule-based matcher does not establish identity or infer misconduct.
  Check original publications and author identifiers before drawing conclusions.
  Related open-source work: [S2AND](https://github.com/allenai/S2AND).
  This project does not run its model.

## Legacy data builder and static demo

```bash
# 1. Build the index from public sources (Python 3.8+, stdlib only)
python build.py                 # -> data/index.json + data/index.csv

# 2. Open the lookup page
#    (any static file server, or just double-click web/index.html)
python -m http.server 8000      # then open http://localhost:8000/web/

# 3. Look up an author's FULL integrity record (unified: retractions + PubPeer + h-index)
python build.py --author "Given Surname" --affiliation "Institution"
# -> data/author_given-surname.json

# 4. Look up a paper by DOI — FULL Retraction Watch record + ALL PubPeer comments (full text)
python build.py --doi "10.1016/S0140-6736(20)31180-6"
```

No API key is required. The pipeline downloads the Retraction Watch database (Crossref public dataset) and enriches it with Crossref metadata (title / venue / year / citation count).

---

## Repository layout

```
build.py            # reproducible pipeline (Retraction Watch + Crossref)
SPEC.md             # the v0.1 specification (schema, principles, roadmap)
data/index.json     # the built index (CC0)
data/index.csv      # the same records as a flat table
web/index.html      # static "paste a DOI → trust record" lookup
seed/               # hand-verified anchor records (schema examples)
```

---

## Data model (v0.1)

Each work record:

```json
{
  "doi": "10.1016/S0140-6736(97)11096-0",
  "work": { "title": "...", "venue": "The Lancet", "year": 1998, "identifiers": {} },
  "signals": {
    "retraction": {
      "is_retracted": true,
      "type": "retraction",
      "reason": "...",
      "date": "2010-02-02",
      "source": ["Retraction Watch"],
      "source_url": "https://gitlab.com/crossref/retraction-watch-data",
      "as_of": "2026-12-08",
      "confidence": "high"
    },
    "pubpeer": null,
    "citation_contamination": null
  },
  "authors": ["..."],
  "institutions": ["..."],
  "cited_by_count": 1234
}
```

Full schema and the three-way **fact / allegation / aggregate** separation: see [SPEC.md](SPEC.md).

---

## Sources & provenance

| Source | What it provides |
|---|---|
| **Retraction Watch** (via the Crossref public dataset) | retraction reason + date + nature + authors + institutions |
| **Crossref** | title / venue / year / citation count |
| **PubPeer** | post-publication contestation (comment count / updates / author response / comment excerpts) |
| **OpenAlex** | author disambiguation + full works list + retraction flags + h-index |

The raw Retraction Watch CSV (~68 MB) is cached locally under `cache/` and is **not** committed; the transformed `data/index.json` is.

---

## Design principles

1. **Record public events only. Never assert misconduct.**
2. **DOI is the atomic key**; every signal carries `source` + `source_url` + `as_of` + `confidence`.
3. **Separate three kinds of data**: *factual record* (a retraction exists) vs *allegation* (a PubPeer comment) vs *aggregate* (an author has N retractions).
4. **`null` ≠ clean.** Absence is reported honestly.
5. **Open schema, CC0 data** — mirroring OpenAlex: base data free, paid value-adds on top.

---

## Roadmap

- **v0.1 (this repo)** — schema + methodology + seed (top-cited retractions from the recent Retraction Watch corpus).
- **v0.2** — author / institution / venue aggregates + PubPeer enrichment + a hosted lookup.
- **v0.3** — public API + citation-contamination edges ("this work cites / is cited by retracted work").
- **v1.0** — the open trust layer, grant-funded, that other tools build on.

---

## Funding context

This is a fundable metascience direction. Open Philanthropy granted **$900,000** to the Center for Scientific Integrity (Retraction Watch's parent) for the *Medical Evidence Project* — "forensic metascience … to determine a paper's trustworthiness." Arcadia / Wellcome / Navigation Fund fund OpenAlex. A dedicated open *integrity graph* sits in the same lane.

---

## Deploy

Live at **https://retraction-contestation-index.vercel.app** — see [DEPLOY.md](DEPLOY.md) for the Vercel serverless deployment, the daily auto-update workflow, and manual data refresh. Full legal terms: [DISCLAIMER.md](DISCLAIMER.md).

## License

- **Data** (`data/`, `seed/`): [CC0 1.0 Universal](LICENSE) (public domain dedication).
- **Code** (`build.py`, `web/`): [MIT](LICENSE-CODE).
