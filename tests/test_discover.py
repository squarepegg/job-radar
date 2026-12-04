import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discover
import radar

def job(title, location, description="", workplace=""):
    return radar.Job("Acme", "ashby", title, location, "https://x/1", description=description, workplace=workplace)


class SlugTests(unittest.TestCase):
    def test_lowercases_dedupes_and_tags_ats(self):
        self.assertEqual(
            discover.clean_slugs("ashby", ["Playlab", "playlab", " Acme "]),
            {("ashby", "playlab"), ("ashby", "acme")},
        )

    def test_drops_junk_slugs(self):
        self.assertEqual(discover.clean_slugs("lever", ["12345", "", "has space", "a/b", None, 7]), set())

    def test_unsupported_ats_or_shape_is_ignored(self):
        self.assertEqual(discover.clean_slugs("personio", ["acme"]), set())
        self.assertEqual(discover.clean_slugs("ashby", {"acme": 1}), set())


class QualifyTests(unittest.TestCase):
    def test_canada_remote_engineer_qualifies(self):
        self.assertEqual(len(discover.remote_canada_engineering([job("Software Engineer", "Canada - Remote", workplace="Remote")])), 1)

    def test_any_seniority_counts(self):
        self.assertEqual(len(discover.remote_canada_engineering([job("Senior Developer", "Remote, Canada")])), 1)

    def test_us_only_remote_does_not(self):
        self.assertEqual(discover.remote_canada_engineering([job("Software Engineer", "United States - Remote")]), [])

    def test_bare_remote_without_canada_evidence_does_not(self):
        self.assertEqual(discover.remote_canada_engineering([job("Software Engineer", "Remote")]), [])

    def test_bare_remote_with_canada_in_description_does(self):
        self.assertEqual(
            len(discover.remote_canada_engineering([job("Backend Engineer", "Remote", description="Open to candidates in Canada and the US.")])),
            1,
        )

    def test_toronto_hybrid_does_not(self):
        self.assertEqual(discover.remote_canada_engineering([job("Software Engineer", "Toronto, Canada", workplace="Hybrid")]), [])

    def test_non_engineering_and_managers_do_not(self):
        self.assertEqual(discover.remote_canada_engineering([job("Account Executive", "Canada - Remote", workplace="Remote")]), [])
        self.assertEqual(discover.remote_canada_engineering([job("Engineering Manager", "Canada - Remote", workplace="Remote")]), [])


if __name__ == "__main__":
    unittest.main()
