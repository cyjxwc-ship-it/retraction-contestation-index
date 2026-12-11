"""RCI query API + frontend — Vercel serverless (Flask)."""
import os

from flask import Flask, Response, jsonify, request

import lib.rw as rw

app = Flask(__name__)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _index_html():
    try:
        with open(os.path.join(_ROOT, "index.html"), "r", encoding="utf-8") as f:
            return Response(f.read(), mimetype="text/html; charset=utf-8")
    except Exception:
        return jsonify({"ok": True, "api": ["/api/work?doi=...", "/api/author?name=..."]})


def _dispatch():
    doi = (request.args.get("doi") or "").strip()
    name = (request.args.get("name") or "").strip()
    names = (request.args.get("names") or "").strip()
    if doi:
        return jsonify(rw.lookup_work(doi))
    if names:
        name_list = [n.strip() for n in names.split("|") if n.strip()]
        return jsonify({"results": rw.lookup_authors(name_list), "count": len(name_list)})
    if name:
        return jsonify(rw.lookup_author(name))
    return _index_html()


@app.route("/")
def root():
    return _dispatch()


@app.errorhandler(404)
def not_found(e):
    return _dispatch()
