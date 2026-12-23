from flask import jsonify, request

from .search import search


def search_api():
    params = request.form if request.method == "POST" else request.args
    try:
        return jsonify(search(params))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
