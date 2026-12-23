import os
import threading
import unittest
import urllib.error
from unittest.mock import patch

from lib import screening, search


class ScreeningTests(unittest.TestCase):
    def setUp(self):
        for obj in (patch.dict(os.environ, RCI_SCREENING_URL="https://example.invalid",
                               RCI_SCREENING_TOKEN="test-fixture"),
                    patch.object(screening, "_next", 0),
                    patch.object(screening, "_cache", screening.OrderedDict()),
                    patch.object(search, "ordered_rows", return_value=[]),
                    patch.object(search, "author_records", return_value=[])):
            obj.start()
            self.addCleanup(obj.stop)

    def test_external_only(self):
        data = dict(complete=False, results=[dict(doi="10.1234/ABC", title="Paper",
                    url="https://pubpeer.com/publications/ABC", comments=[dict(text="Example")])])
        with patch.object(screening, "_request", return_value=data) as request:
            result = search.search(dict(mode="author", q="A Name", aff="Private affiliation"))
            self.assertEqual(result["total"], 0)
            self.assertEqual(result["screening"]["status"], "partial")
            self.assertEqual(result["screening"]["results"][0]["discussion"]["comments"][0]["text"], "Example")
            request.assert_called_once_with("author", "A Name")

    def test_duplicates(self):
        ready = threading.Event()
        def wait(*args):
            ready.wait(2)
            return dict(results=[], complete=True)
        with patch.object(screening, "_request", side_effect=wait) as request:
            first = screening.start("author", "Test Name")
            second = screening.start("author", "Test  Name")
            self.assertIs(first, second)
            ready.set()
            self.assertEqual(screening.collect(first)["status"], "ok")
            self.assertEqual(screening.collect(screening.start("author", "Test Name"))["status"], "ok")
            request.assert_called_once()

    def test_limit(self):
        err = urllib.error.HTTPError("https://example.invalid", 429, "", {}, None)
        with patch.object(screening, "_request", side_effect=err):
            self.assertEqual(screening.collect(screening.start("author", "X"))["status"], "limited")

    def test_verification_page_is_not_a_miss(self):
        with patch.object(screening, "_request", return_value="<html>challenge</html>"):
            result = search.search(dict(mode="paper", q="10.1111/test"))
            self.assertEqual(result["screening"]["status"], "unavailable")

    def test_no_config(self):
        with patch.dict(os.environ, RCI_SCREENING_TOKEN=""):
            self.assertEqual(screening.start("author", "X")["status"], "unconfigured")

class LegacyLookupTests(unittest.TestCase):
    def test_local_default_and_override(self):
        from lib.pubpeer_config import pubpeer_key
        with patch.dict(os.environ, PUBPEER_DEVKEY=""), patch("pathlib.Path.read_text", return_value="local"):
            self.assertEqual(pubpeer_key(), "local")
            with patch.dict(os.environ, PUBPEER_DEVKEY="override"):
                self.assertEqual(pubpeer_key(), "override")

    @patch.object(search.rw, "PUBPEER_DEVKEY", "fixture")
    @patch.object(screening, "start", return_value={"status": "unconfigured", "results": []})
    def test_no_adapter_required(self, start):
        row = dict(doi="10.1234/test", title="Paper", nature="Correction", match="exact", institutions=[])
        with patch.object(search, "ordered_rows", return_value=[]), patch.object(
                search, "author_records", return_value=[row, row]), patch.object(
                search.rw, "pubpeer_batch", return_value={row["doi"]: {"total_comments": 3}}) as lookup:
            result = search.search(dict(mode="author", q="Ann Li"))
            lookup.assert_called_once_with([row["doi"]], report_error=True)
            self.assertEqual(result["screening"]["results"][0]["count"], 3)
            batch = search.search(dict(mode="batch", q="Ann Li"))["results"][0]
            self.assertEqual(batch["pubpeer_hits"], 1)
            self.assertEqual(batch["pubpeer_checked"], 1)
            direct = search.search(dict(mode="paper", q=row["doi"]))
            self.assertEqual(direct["screening"]["checked"], 1)

    @patch.object(search.rw, "PUBPEER_DEVKEY", "fixture")
    def test_partial_scan(self):
        with patch.object(search.rw, "pubpeer_batch", side_effect=[{}, None]), patch.object(search.time, "sleep"):
            hits, checked = search.scan_dois(["10.1234/" + str(i) for i in range(51)])
            self.assertEqual(len(checked), 50)
            self.assertFalse(hits)
