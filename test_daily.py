import unittest
from unittest.mock import patch
from lib import search
from refresh_pubpeer import normalize


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.payload = dict(as_of="2025-05-03", complete=True, redistributable=True,
                            count=1, results=[dict(doi="10.1000/ABC", title="A paper",
                            authors=["Ann Li"], total_comments=1, comments=[dict(text="Test")],
                            url="https://pubpeer.com/publications/ABC")])

    def test_no_rw_match(self):
        data = normalize(self.payload, "2025-05-02")
        with patch.object(search.rw, "discussion_index", return_value=data["records"]), patch.object(
                search, "ordered_rows", return_value=[]), patch.object(
                search, "author_records", return_value=[]), patch.object(
                search.screening, "start", return_value={"status":"unconfigured","results":[]}), patch.object(
                search.rw, "PUBPEER_DEVKEY", ""):
            self.assertEqual(search.search(dict(q="Ann Li"))["discussions"][0]["doi"], "10.1000/abc")
            self.assertEqual(len(search.search(dict(q="10.1000/ABC",mode="paper"))["screening"]["results"]),1)

    def test_invalid_exports(self):
        for change in [dict(complete=False),dict(redistributable=False),dict(as_of="2024-01-01"),
                       dict(count=2),dict(results=[],count=0)]:
            with self.assertRaises(ValueError):
                normalize(dict(self.payload,**change), "2025-05-02")
