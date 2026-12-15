# Deploy（当前线上部署 = Vercel serverless）

**公开网址**：https://retraction-contestation-index.vercel.app（Vercel **Hobby 免费档**，永久免费、无需绑卡）

## 架构

```
浏览器 (index.html 前端，OpenAlex 风格)
   ↓ fetch
Vercel serverless 函数 (api/index.py → lib/rw.py)
   ├─ 撤稿记录  ← 读本地 data/rw_index.json.gz（Retraction Watch，压缩，不联网）
   └─ PubPeer 评论 ← 实时联网抓 PubPeer 公开 API + 页面
```

线上查询只用 **Retraction Watch + PubPeer** 两个真实数据源，**零 AI 调用**。OpenAlex / Crossref / Semantic Scholar 只出现在本地 `build.py`（离线富化 h-index/引用数），未上线。

## 关键文件

| 文件 | 作用 |
|---|---|
| `api/index.py` | Vercel 入口（Flask，前端 + API 分发） |
| `lib/rw.py` | 后端逻辑（撤稿匹配 + PubPeer 抓取 + 消歧 + 批量分段检索） |
| `index.html` | 前端（单文件，内嵌 CSS/JS） |
| `preprocess.py` | 把撤稿 CSV 压缩成 `data/rw_index.json.gz`（确定化输出，`mtime=0`） |
| `vercel.json` | 路由重写 + 函数超时 60s |
| `.github/workflows/update-rw-data.yml` | 每日自动更新 + 自动清理 |

## 数据自动更新（每天）

GitHub Actions 定时任务每天 **02:00 UTC** 运行：

1. 下载最新 Retraction Watch CSV（`gitlab.com/crossref/retraction-watch-data`）
2. `python preprocess.py` 重建索引
3. 有变化 → `git commit --amend` + `git push --force`（**避免 git 历史堆积**）
4. **自动清理**旧的 workflow 运行记录（保留最近 7 次）
5. 推送 → Vercel 自动重新部署

**手动触发**：GitHub 仓库 → Actions → *Update Retraction Watch data* → Run workflow。

**为什么用 amend 而非普通提交**：索引文件 12MB，每天一个新提交会让 git 历史以 ~12MB/天 膨胀（一年 ~4GB）。amend + force-push 让数据提交永远只保留一个。

## 手动更新撤稿数据（本地）

```bash
# 1. 下载最新 CSV
curl -fsSL "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv" -o cache/retraction_watch.csv

# 2. 重建索引
python preprocess.py

# 3. 提交推送（触发 Vercel 重新部署）
git add data/rw_index.json.gz
git commit -m "chore: refresh Retraction Watch data"
git push origin main
```

## 重新部署到 Vercel

项目已在 Vercel 上线并绑定 GitHub 仓库 `cyjxwc-ship-it/retraction-contestation-index`（Framework Preset = **Other**，不是 Flask）。任何 push 到 `main` 都会自动重新部署。

若需从零重建：Vercel → Add New Project → Import GitHub 仓库 → **Framework Preset 选 Other** → Deploy。

## 本地运行（离线开发版）

```bash
pip install -r requirements.txt
python app.py            # http://localhost:8000（旧版 Flask，用 build.py + 完整 CSV）
```

> 注：`app.py` + `build.py` 是「离线构建/本地版」（含 OpenAlex/Crossref/Semantic Scholar 富化），与线上 Vercel serverless 版（`api/index.py` + `lib/rw.py`）是两套实现。线上版更轻量（只 RW + PubPeer）。

## Optional screening adapter

Single author and paper searches call an institution-operated HTTPS adapter only
when both RCI_SCREENING_URL and RCI_SCREENING_TOKEN are set on the server.
This is the RCI contract, not a documented PubPeer endpoint. Obtain authorized
access through https://pubpeer.com/integrations and map the vendor response in
the adapter before enabling it. Never send a token to an untrusted endpoint.

POST with Bearer authentication and one JSON field (author, doi or title).
Return application/json with a boolean complete and a results array. Example:

    {"complete":true,"results":[{"doi":"10.1234/example","title":"Example","url":"https://pubpeer.com/publications/ABC","total_comments":1,"comments":[{"author":"Peer","date":"2026-01-01","text":"Example"}]}]}

Return complete=false for partial coverage. Return HTTP 429 when throttled.
Only include comments licensed for display. Caching (5 minutes for results,
30 seconds for errors), request coalescing and limits are per Python process.
Enforce the account quota centrally in the adapter across serverless instances.
Batch name summaries remain local. Crossref expansion is independent.

## DOI lookup

The original DOI batch lookup runs when the screening adapter is absent or
unavailable. Set PUBPEER_DEVKEY on the server using your own authorized key.
For local use only, the default is read from ~/.rci/pubpeer_key.txt if the
environment variable is empty. Restart the Python process after changing it.
Without either setting, local excerpts remain available and live lookup is
marked as unchecked. Only matched DOIs are covered in this mode.

## Daily export

The GitHub Actions daily import is scheduled at 00:17 UTC. RCI_PUBPEER_EXPORT_URL
is a repository secret for a licensed HTTPS export, not a PubPeer search page.
RCI_PUBPEER_EXPORT_TOKEN is optional. The export must allow public redistribution
including Git history. This is a custom import schema, not a vendor endpoint.
The complete export replaces the prior snapshot. Each result needs a DOI,
title, authors (list of names), total_comments and a PubPeer publication URL.
Optional comments contain text, author and date. See test_daily.py for an example.
Without a feed, the workflow warns and leaves the snapshot date unchanged.
