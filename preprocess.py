#!/usr/bin/env python3
"""Pre-process the Retraction Watch CSV into a compact gzipped JSON for serverless deployment."""
import csv
import gzip
import json
import os

BASE = os.path.dirname(os.path.abspath(__file__))
RW_CACHE = os.path.join(BASE, "cache", "retraction_watch.csv")
OUT = os.path.join(BASE, "data", "rw_index.json.gz")


def main():
    rows = []
    with open(RW_CACHE, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            doi = (r.get("OriginalPaperDOI") or "").strip().lower()
            if not doi:
                continue
            rows.append({
                "doi": doi,
                "title": (r.get("Title") or "").strip(),
                "nature": (r.get("RetractionNature") or "").strip(),
                "reason": (r.get("Reason") or "").strip(),
                "date": (r.get("RetractionDate") or "").strip(),
                "journal": (r.get("Journal") or "").strip(),
                "publisher": (r.get("Publisher") or "").strip(),
                "authors": (r.get("Author") or "").strip(),
                "institution": (r.get("Institution") or "").strip(),
            })
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.GzipFile(OUT, "wb", mtime=0) as f:
        f.write(payload)
    print("wrote", OUT, "with", len(rows), "records,", os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
