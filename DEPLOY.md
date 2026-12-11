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
