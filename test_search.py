import unittest
from unittest.mock import patch

from lib import search


def row(authors, institution="", nature="Retraction", date="1/1/2020"):
    return dict(authors=authors, institution=institution, nature=nature,
                doi="10.1111/test", title="A study of health", date=date)


class SearchTest(unittest.TestCase):
    def setUp(self):
        data = [row("Wei Wang;Wen Wang;José Li", "University of Otago"),
                row("Wang Wei", "Zhejiang University", "Correction", "2/1/2022"),
                row("W. Wang"), row("Wei T Wang"), row("Weilin Wang;Wei Wangle")]
        mock = patch.object(search.rw, "_load", return_value=data)
        mock.start()
        self.addCleanup(mock.stop)
        for f in (search.index, search.ordered_rows):
            f.cache_clear()
            self.addCleanup(f.cache_clear)

    def test_variants_and_substrings(self):
        hits = search.author_records("Wei Wang")
        self.assertEqual([h["match"] for h in hits], ["exact", "reversed", "middle", "initial"])
        self.assertEqual(hits[0]["signatures"], ["Wei Wang"])
        self.assertEqual(len(search.author_records("Wang, Wei", strict=True)), 2)
        self.assertFalse(search.author_records("Wang", strict=True))

    def test_paper_evidence(self):
        self.assertEqual(len(search.author_records("Jose Li", "Otago", require_aff=True)), 1)
        self.assertFalse(search.author_records("Wei Wang", "University", require_aff=True))
        self.assertEqual(len(search.author_records("Wei Wang", coauthor="Jose Li")), 1)
        self.assertFalse(search.author_records("Wei Wang", coauthor="Wei Wang"))

    def test_events(self):
        result = search.search(dict(mode="paper", q="https://doi.org/10.1111/TEST"))
        self.assertEqual(result["total"], 5)
        self.assertEqual(result["works"][0]["nature"], "Correction")
        self.assertEqual(search.search(dict(mode="paper", q="health study", nature="Correction"))["total"], 1)

    def test_batch(self):
        result = search.search(dict(mode="batch", q="Wei Wang\tOtago\nJose Li"))
        self.assertEqual(result["results"][0]["related"], 1)
        self.assertEqual(result["results"][1]["full"], 1)
        with self.assertRaises(ValueError):
            search.search(dict(mode="batch", q="\n".join(map(str, range(51)))))
