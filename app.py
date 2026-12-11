"""Retraction & Contestation Index — minimal web service.

Serves the static lookup page and two JSON endpoints:
  GET /                 -> web/index.html
  GET /api/works        -> data/index.json
  GET /api/author?name=Given Surname[&affiliation=Institution]  -> live author profile

Run locally:  pip install -r requirements.txt && python app.py
Production:   gunicorn app:app --bind 0.0.0.0:$PORT
"""
import json
import os

from flask import Flask, jsonify, request, send_from_directory

import build

app = Flask(__name__, static_folder="web", static_url_path="")


@app.route("/")
def index():
    return send_from_directory("web", "index.html")


@app.route("/api/health")
def health():
    return jsonify({"ok": True, "openalex_key_configured": bool(build.openalex_key())})


@app.route("/api/works")
def api_works():
    with open(os.path.join(build.DATA_DIR, "index.json"), encoding="utf-8") as f:
        return jsonify(json.load(f))


@app.route("/api/author")
def api_author():
    name = (request.args.get("name") or "").strip()
    if not name:
        return jsonify({"error": "missing ?name= parameter"}), 400
    affiliation = request.args.get("affiliation") or None
    key = (request.args.get("api_key") or "").strip() or None
    try:
        return jsonify(build.lookup_author(name, affiliation, key=key))
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 500


@app.route("/api/work")
def api_work():
    doi = (request.args.get("doi") or "").strip()
    if not doi:
        return jsonify({"error": "missing ?doi= parameter"}), 400
    try:
        return jsonify(build.lookup_work(doi))
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
