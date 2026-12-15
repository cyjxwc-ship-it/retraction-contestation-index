import unittest
from unittest.mock import patch

from lib import rw


@patch.object(rw, "PUBPEER_DEVKEY", "")
class DiscussionTests(unittest.TestCase):
    doi = "10.1186/s12943-019-0958-6"

    def test_snapshot_without_network(self):
        with patch.object(rw, "_fetch", side_effect=OSError):
            result = rw.pubpeer_full(self.doi.upper())
        self.assertTrue(result["snapshot"])
        self.assertIn("Figure 5h", result["comments"][0]["text"])

    def test_public_page_supersedes_excerpt(self):
        page = '<script type="application/json">{"comments":[{"contentMarkdown":"Updated text"}]}</script>'
        with patch.object(rw, "_fetch", return_value=page):
            result = rw.pubpeer_full(self.doi)
        self.assertNotIn("snapshot", result)
        self.assertEqual(result["comments"][0]["text"], "Updated text")

    def test_unknown_doi_is_not_zero_comments(self):
        self.assertTrue(rw.pubpeer_full("10.0000/unknown")["unavailable"])

class AuthorCoverageTests(unittest.TestCase):
    def test_non_retracted_work(self):
        from lib.search import search
        import json
        page = {"message": {"items": [{"DOI": "10.1234/NEW", "title": ["New work"],
                                       "author": [{"given": "Ann", "family": "Li"}]}]}}
        with patch.object(rw, "_fetch", return_value=json.dumps(page)), patch.object(rw, "PUBPEER_DEVKEY", ""):
            row = search(dict(mode="publications", q="Ann Li"))["papers"][0]
            self.assertTrue(row["matched"])
            self.assertFalse(row["checked"])
            self.assertNotIn("hit", row)
        with patch.object(rw, "_fetch", return_value=json.dumps(page)), patch.object(
                rw, "pubpeer_batch", return_value={"10.1234/new": {"total_comments": 2}}):
            row = search(dict(mode="publications", q="Ann Li"))["papers"][0]
            self.assertTrue(row["hit"])
            self.assertEqual(row["count"], 2)

    def test_all_pages_and_deduplication(self):
        from lib import search
        records = [dict(doi="10.1111/" + str(i), title="Test", nature="Correction") for i in range(12)]
        with patch.object(search, "ordered_rows", return_value=[]), patch.object(
                search, "author_records", return_value=records + [records[-1]]), patch.object(
                rw, "discussion_index", return_value={"10.1111/11": {"found": True}}):
            result = search.search(dict(mode="author", q="Ann Li"))
            self.assertEqual(result["candidate_dois"], 12)
            self.assertEqual(len(result["discussions"]), 1)
            self.assertEqual(result["discussions"][0]["doi"], "10.1111/11")
