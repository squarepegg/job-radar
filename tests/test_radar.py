import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import radar


def job(title="Staff Software Engineer", location="Remote - Canada", comp="", description="", workplace=""):
    return radar.Job(
        "Acme",
        "ashby",
        title,
        location,
        "https://example.com/job",
        description=description,
        comp=comp,
        workplace=workplace,
    )


class GateTests(unittest.TestCase):
    def test_staff_canada_passes(self):
        ok, reason = radar.hard_gate(job())
        self.assertTrue(ok, reason)

    def test_us_only_fails(self):
        ok, reason = radar.hard_gate(job(location="United States - Remote"))
        self.assertFalse(ok)
        self.assertIn("US-only", reason)

    def test_secondary_location_overrides_us_only(self):
        location = radar._join_locations(
            "United States - Remote", [{"location": "Toronto, Canada"}]
        )
        self.assertIn("Toronto, Canada", location)
        ok, _ = radar.hard_gate(job(location=location))
        self.assertTrue(ok)

    def test_hybrid_workplace_fails(self):
        ok, _ = radar.hard_gate(
            job(location="Toronto, Canada", workplace="Hybrid")
        )
        self.assertFalse(ok)

    def test_remote_workplace_passes(self):
        ok, _ = radar.hard_gate(
            job(location="Canada", workplace="Remote")
        )
        self.assertTrue(ok)

    def test_hybrid_description_fails(self):
        ok, _ = radar.hard_gate(
            job(
                location="Toronto, Canada",
                description="This role is hybrid and based in our Toronto office.",
            )
        )
        self.assertFalse(ok)

    def test_remote_description_passes_city_location(self):
        ok, _ = radar.hard_gate(
            job(
                location="Ontario, Canada",
                description="Mattermost offers a remote-first work environment.",
            )
        )
        self.assertTrue(ok)

    def test_city_only_no_remote_fails(self):
        ok, _ = radar.hard_gate(job(location="Toronto, Canada"))
        self.assertFalse(ok)

    def test_city_location_with_remote_jd_passes(self):
        ok, _ = radar.hard_gate(
            job(location="Toronto, Canada", description="Location: Remote, Canada")
        )
        self.assertTrue(ok)

    def test_workable_location_dicts(self):
        location = radar._join_locations(
            "", [{"city": "Toronto", "region": "Ontario", "country": "Canada"}]
        )
        self.assertEqual(location, "Toronto, Ontario, Canada")

    def test_non_engineering_titles_fail(self):
        for title in [
            "Staff, Fraud Risk Strategy",
            "Principal, Pricing Intelligence",
            "Senior Business Architect",
            "Principal Data Architect",
            "Sr. MarTech Specialist, Attribution & Performance",
            "Staff Applied Scientist",
            "Senior Developer Educator",
            "Principal CRM Consultant",
            "Senior Corporate Counsel",
            "Solution Architect (North America)",
            "Staff Demo Engineer",
            "Staff Security Engineer",
            "Senior Security Platform Engineer",
            "Staff Network Engineer (AI Infrastructure)",
            "Staff Compliance Engineer",
            "Staff Firmware Engineer",
            "Senior DevSecOps Engineer",
            "Senior Solutions Engineer",
        ]:
            ok, reason = radar.hard_gate(job(title=title))
            self.assertFalse(ok, title)

    def test_engineering_titles_pass(self):
        for title in [
            "Staff Software Engineer",
            "Staff Software Developer, Dealer Solutions",
            "Principal Engineer, Platform",
            "Member of the Technical Staff - Customer Tools",
            "Forward Deployed Engineer",
            "Staff Platform Architect",
            "Staff SRE",
        ]:
            ok, reason = radar.hard_gate(job(title=title))
            self.assertTrue(ok, f"{title}: {reason}")

    def test_anywhere_in_another_region_fails(self):
        for loc in ["Anywhere in Latin America", "Anywhere in Europe", "Anywhere in the US"]:
            ok, _ = radar.hard_gate(job(location=loc))
            self.assertFalse(ok, loc)

    def test_plain_anywhere_and_americas_pass(self):
        for loc in ["Anywhere", "Anywhere in Canada", "Remote - Europe/ Americas"]:
            ok, reason = radar.hard_gate(job(location=loc))
            self.assertTrue(ok, f"{loc}: {reason}")

    def test_manager_fails(self):
        ok, _ = radar.hard_gate(job(title="Engineering Manager"))
        self.assertFalse(ok)

    def test_senior_fails_by_default(self):
        ok, _ = radar.hard_gate(job(title="Senior Software Engineer"))
        self.assertFalse(ok)

    def test_senior_with_good_comp_passes(self):
        ok, _ = radar.hard_gate(
            job(title="Senior Software Engineer", comp="CAD 200K - 230K")
        )
        self.assertTrue(ok)

    def test_senior_with_low_comp_fails(self):
        ok, _ = radar.hard_gate(
            job(title="Senior Software Engineer", comp="CAD 120K - 150K")
        )
        self.assertFalse(ok)

    def test_senior_included(self):
        ok, _ = radar.hard_gate(
            job(title="Senior Software Engineer"), include_senior=True
        )
        self.assertTrue(ok)

    def test_remote_other_country_fails(self):
        ok, _ = radar.hard_gate(job(location="Remote Poland"))
        self.assertFalse(ok)

    def test_remote_us_only_fails(self):
        ok, _ = radar.hard_gate(job(location="Remote (US)"))
        self.assertFalse(ok)

    def test_remote_us_can_passes(self):
        ok, _ = radar.hard_gate(job(location="Remote (US / CAN)"))
        self.assertTrue(ok)

    def test_bare_remote_passes(self):
        ok, _ = radar.hard_gate(job(location="Remote"))
        self.assertTrue(ok)

    def test_americas_passes(self):
        ok, _ = radar.hard_gate(job(location="Remote - Americas"))
        self.assertTrue(ok)

    def test_north_america_passes(self):
        ok, _ = radar.hard_gate(job(location="North America"))
        self.assertTrue(ok)

    def test_chief_of_staff_fails(self):
        ok, _ = radar.hard_gate(job(title="Chief of Staff to the CEO"))
        self.assertFalse(ok)

    def test_staff_accountant_fails(self):
        ok, _ = radar.hard_gate(job(title="Staff Accountant"))
        self.assertFalse(ok)

    def test_business_systems_fails(self):
        ok, _ = radar.hard_gate(job(title="Business Systems Architect"))
        self.assertFalse(ok)

    def test_ml_engineer_fails(self):
        ok, _ = radar.hard_gate(
            job(
                title="Senior Machine Learning Engineer",
                comp="USD 200K - 250K",
            )
        )
        self.assertFalse(ok)

    def test_low_comp_fails(self):
        ok, reason = radar.hard_gate(job(comp="CAD 120K - 150K"))
        self.assertFalse(ok)
        self.assertIn("comp below", reason)

    def test_dollar_below_band_fails(self):
        ok, _ = radar.hard_gate(job(comp="$120K - $150K"))
        self.assertFalse(ok)

    def test_dollar_above_band_passes(self):
        ok, _ = radar.hard_gate(job(comp="$200K - $250K"))
        self.assertTrue(ok)

    def test_hybrid_only_fails(self):
        ok, _ = radar.hard_gate(job(location="Toronto, Canada (hybrid)"))
        self.assertFalse(ok)

    def test_remote_or_hybrid_passes(self):
        ok, _ = radar.hard_gate(job(location="Remote or hybrid, Canada"))
        self.assertTrue(ok)

    def test_hard_golang_fails(self):
        ok, reason = radar.hard_gate(
            job(
                description=(
                    "2+ years of software application development "
                    "experience using Golang"
                )
            )
        )
        self.assertFalse(ok)
        self.assertIn("Golang", reason)

    def test_hard_rust_requirement_fails(self):
        ok, reason = radar.hard_gate(job(description="You have 8+ years of experience writing Rust."))
        self.assertFalse(ok)
        self.assertEqual(reason, "hard Rust requirement")

    def test_required_list_with_preferred_language_still_fails(self):
        ok, reason = radar.hard_gate(job(description="- Deep knowledge of at least one of Rust, C++, or Go (Rust preferred)"))
        self.assertFalse(ok)
        self.assertEqual(reason, "hard Rust requirement")

    def test_language_that_is_preferred_passes(self):
        for text in ["Go experience is preferred; strong experience in another language is welcome.", "Preferably proficient in Go or TypeScript."]:
            ok, reason = radar.hard_gate(job(description=text))
            self.assertTrue(ok, f"{text}: {reason}")

    def test_deeply_competent_in_a_language_list_fails(self):
        ok, reason = radar.hard_gate(job(description="- Deeply competent in some of the technologies we use: Go, networking, Kubernetes"))
        self.assertFalse(ok)
        self.assertEqual(reason, "hard Golang requirement")

    def test_cpp_requirement_fails(self):
        ok, reason = radar.hard_gate(job(description="Strong C++ expertise is required."))
        self.assertFalse(ok)
        self.assertEqual(reason, "hard C++ requirement")

    def test_rust_as_a_plus_or_alternative_passes(self):
        ok, reason = radar.hard_gate(job(description="Rust is a plus. 5+ years of experience with Kotlin."))
        self.assertTrue(ok, reason)
        ok, reason = radar.hard_gate(job(description="Experience with Rust or Python required."))
        self.assertTrue(ok, reason)

    def test_trust_and_swiftly_are_not_languages(self):
        ok, reason = radar.hard_gate(job(description="10+ years of experience building trust. Move swiftly."))
        self.assertTrue(ok, reason)

    def test_go_to_market_is_not_golang(self):
        for text in [
            "5+ years of experience in go-to-market strategy.",
            "Strong Go-to-market experience is required.",
            "You have 5+ years helping teams go further and must have grit.",
            "Expertise in Go to market planning is essential.",
        ]:
            ok, reason = radar.hard_gate(job(description=text))
            self.assertTrue(ok, f"{text}: {reason}")

    def test_capital_go_still_gates(self):
        ok, reason = radar.hard_gate(job(description="You have 5+ years of professional Go experience."))
        self.assertFalse(ok)
        self.assertEqual(reason, "hard Golang requirement")

    def test_expert_postgres_requirement_fails(self):
        for text in [
            "Expert-level PostgreSQL",
            "Deep experience with PostgreSQL or MySQL in production on Aurora or RDS",
            "You know Postgres internals and performance tuning.",
        ]:
            ok, reason = radar.hard_gate(job(description=text))
            self.assertFalse(ok, text)
            self.assertEqual(reason, "hard Postgres expertise requirement")

    def test_ordinary_postgres_mentions_pass(self):
        for text in [
            "Experience with PostgreSQL, Redis and Kafka.",
            "Node.js and NestJS with PostgreSQL; deep expertise in a comparable stack transfers well.",
            "Advanced Postgres is a plus.",
            "We use PostgreSQL. Deep experience in distributed systems.",
        ]:
            ok, reason = radar.hard_gate(job(description=text))
            self.assertTrue(ok, f"{text}: {reason}")

    def test_dbre_title_fails(self):
        ok, _ = radar.hard_gate(job(title="Staff Site Reliability Engineer (DBRE), AWS & Databases"))
        self.assertFalse(ok)

    def test_golang_stack_fails(self):
        ok, _ = radar.hard_gate(
            job(description="Our stack is built using Golang.")
        )
        self.assertFalse(ok)

    def test_go_is_a_plus_passes(self):
        ok, _ = radar.hard_gate(
            job(description="Experience with Go is a plus.")
        )
        self.assertTrue(ok)

    def test_go_or_python_passes(self):
        ok, _ = radar.hard_gate(
            job(description="Proficiency in Go or Python.")
        )
        self.assertTrue(ok)

    def test_go_learn_quickly_passes(self):
        ok, _ = radar.hard_gate(
            job(
                description=(
                    "Proficiency in Go or demonstrated ability to learn "
                    "it quickly."
                )
            )
        )
        self.assertTrue(ok)

    def test_go_list_with_python_passes(self):
        ok, _ = radar.hard_gate(
            job(
                description=(
                    "Strong engineering ability (Go, Python, TypeScript, "
                    "or similar)."
                )
            )
        )
        self.assertTrue(ok)


class BandTests(unittest.TestCase):
    def test_cad_band(self):
        self.assertEqual(radar.parse_band("CAD 150K – 200K"), (150000, 200000, "CAD"))

    def test_ca_dollar_band(self):
        self.assertEqual(
            radar.parse_band("CA$138,445 – $173,056"), (138445, 173056, "CAD")
        )

    def test_usd_band(self):
        self.assertEqual(
            radar.parse_band("USD 200,000 - 250,000"), (200000, 250000, "USD")
        )

    def test_dollar_band(self):
        self.assertEqual(radar.parse_band("$150k - $200k"), (150000, 200000, ""))

    def test_trailing_period_after_amount(self):
        self.assertEqual(radar.parse_band("Pay $190,000.00 - $213,400.00."), (190000, 213400, ""))

    def test_malformed_number_is_not_a_band(self):
        self.assertIsNone(radar.parse_band("version 1.2.3 - 4.5.6"))

    def test_no_band(self):
        self.assertIsNone(radar.parse_band("competitive"))


class ScoreTests(unittest.TestCase):
    def test_streaming_ai_scores_higher(self):
        strong = radar.score_job(
            job(
                description=(
                    "Kafka event-driven streaming, idempotency, evals, "
                    "agents, APIs"
                )
            )
        )
        weak = radar.score_job(job(description="Sales and marketing"))
        self.assertGreater(strong[0], weak[0])

    def test_gap_names_missing_capability(self):
        _, _, gap = radar.score_job(job(description="Sales and marketing"))
        self.assertIn("streaming", gap)

    def test_score_capped_at_100(self):
        text = (
            "kafka streaming distributed idempotency ai agents evals apis sdk "
            "observability on-call identity consent"
        )
        score, _, _ = radar.score_job(job(description=text * 5))
        self.assertLessEqual(score, 100)


class HelperTests(unittest.TestCase):
    def test_strip_html(self):
        self.assertEqual(radar.strip_html("<p>Hello&nbsp;world</p>"), "Hello world")

    def test_age_days(self):
        published = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        self.assertEqual(radar.age_days(published), 3)

    def test_age_days_epoch(self):
        published = int(
            (datetime.now(timezone.utc) - timedelta(days=2)).timestamp() * 1000
        )
        self.assertEqual(radar.age_days(published), 2)


class PipelineTests(unittest.TestCase):
    def test_company_key_strips_punctuation_and_case(self):
        self.assertEqual(radar.canonical_company("Customer.io"), "customerio")
        self.assertEqual(radar.canonical_company("Acme, Inc."), "acmeinc")

    def test_company_aliases(self):
        radar.RESUME_ALIASES["acmestaff"] = "acme"
        try:
            self.assertEqual(radar.canonical_company("Acme-Staff"), "acme")
        finally:
            del radar.RESUME_ALIASES["acmestaff"]

    def test_resume_companies_from_output_tree(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Acme-Staff").mkdir()
            (root / "Acme-Staff" / "Resume.pdf").write_bytes(b"%PDF")
            (root / "Globex").mkdir()
            (root / "Globex" / "Resume.pdf").write_bytes(b"%PDF")
            (root / "Ignored").mkdir()
            (root / "Ignored" / "letter.pdf").write_bytes(b"%PDF")
            found = radar.load_resume_companies(root)
            self.assertEqual(found, {"acmestaff", "globex"})


class ReconcileTests(unittest.TestCase):
    def seen(self, n=5, company="Acme"):
        return {
            f"https://x/{i}": {"company": company, "title": f"R{i}", "first_seen": "2026-11-01"}
            for i in range(n)
        }

    def test_missing_role_closes_once(self):
        seen = self.seen()
        live = {"Acme": {f"https://x/{i}" for i in range(4)}}
        closed, reopened, suspect = radar.reconcile_closed(seen, live, "2026-12-04")
        self.assertEqual([c["url"] for c in closed], ["https://x/4"])
        self.assertEqual(seen["https://x/4"]["closed"], "2026-12-04")
        closed, _, _ = radar.reconcile_closed(seen, live, "2026-12-05")
        self.assertEqual(closed, [])
        self.assertEqual(seen["https://x/4"]["closed"], "2026-12-04")

    def test_reposted_role_reopens(self):
        seen = self.seen()
        seen["https://x/4"]["closed"] = "2026-11-20"
        live = {"Acme": {f"https://x/{i}" for i in range(5)}}
        closed, reopened, _ = radar.reconcile_closed(seen, live, "2026-12-04")
        self.assertEqual([r["url"] for r in reopened], ["https://x/4"])
        self.assertNotIn("closed", seen["https://x/4"])
        self.assertEqual(closed, [])

    def test_mass_vanish_is_suspect_not_closed(self):
        seen = self.seen()
        live = {"Acme": {"https://x/0"}}
        closed, _, suspect = radar.reconcile_closed(seen, live, "2026-12-04")
        self.assertEqual(closed, [])
        self.assertEqual(suspect[0][0], "Acme")
        self.assertFalse(any("closed" in e for e in seen.values()))

    def test_empty_feed_is_suspect(self):
        seen = self.seen(2)
        closed, _, suspect = radar.reconcile_closed(seen, {"Acme": set()}, "2026-12-04")
        self.assertEqual(closed, [])
        self.assertEqual(len(suspect), 1)

    def test_small_board_can_close_one_role(self):
        seen = self.seen(3)
        live = {"Acme": {"https://x/0", "https://x/1"}}
        closed, _, suspect = radar.reconcile_closed(seen, live, "2026-12-04")
        self.assertEqual(len(closed), 1)
        self.assertEqual(suspect, [])

    def test_other_boards_and_unfetched_boards_untouched(self):
        seen = {**self.seen(2), **self.seen(2, company="Other")}
        live = {"Acme": {"https://x/0", "https://x/1"}}
        closed, _, _ = radar.reconcile_closed(seen, live, "2026-12-04")
        self.assertEqual(closed, [])
        self.assertFalse(any("closed" in e for e in seen.values()))

    def test_capped_board_never_enters_live(self):
        rows = [{"company": "Cap", "ats": "smartrecruiters", "slug": "cap"}]
        full = [radar.Job("Cap", "smartrecruiters", "t", "Canada", f"https://c/{i}") for i in range(100)]
        radar.FETCHERS["smartrecruiters"], orig = (lambda c, s: iter(full)), radar.FETCHERS["smartrecruiters"]
        radar.SLEEP, sleep = 0, radar.SLEEP
        try:
            _, _, live, skipped = radar.fetch_all(rows)
        finally:
            radar.FETCHERS["smartrecruiters"] = orig
            radar.SLEEP = sleep
        self.assertEqual(live, {})
        self.assertEqual(skipped[0][0], "Cap")


class WorkdayTests(unittest.TestCase):
    def run_fetch(self, postings, details):
        pages = [postings[i:i + 20] for i in range(0, len(postings), 20)]
        calls = {"detail": []}

        def fake_post(url, payload):
            offset = payload["offset"]
            return {
                "total": len(postings) if offset == 0 else 0,  # Workday quirk
                "jobPostings": pages[offset // 20] if offset // 20 < len(pages) else [],
            }

        def fake_get(url):
            calls["detail"].append(url)
            return {"jobPostingInfo": details}

        saved = (radar.post_json, radar.get_json, radar.SLEEP)
        radar.post_json, radar.get_json, radar.SLEEP = fake_post, fake_get, 0
        try:
            return list(radar.fetch_workday("Acme", "acme.wd1/Site")), calls
        finally:
            radar.post_json, radar.get_json, radar.SLEEP = saved

    def test_paginates_past_first_page_and_fetches_detail_only_for_candidates(self):
        postings = [
            {"title": f"Cashier {i}", "externalPath": f"/job/x/Cashier-{i}", "locationsText": "Toronto"}
            for i in range(45)
        ]
        postings.append(
            {"title": "Staff Software Engineer", "externalPath": "/job/x/Staff-1", "locationsText": "2 Locations"}
        )
        details = {
            "location": "Remote, United States",
            "additionalLocations": ["Remote, Canada"],
            "jobDescription": "<p>Build things</p>",
            "remoteType": "Remote",
            "startDate": "2020-01-01",
        }
        jobs, calls = self.run_fetch(postings, details)
        self.assertEqual(len(jobs), 46)
        self.assertEqual(len(calls["detail"]), 1)
        staff = jobs[-1]
        self.assertEqual(staff.url, "https://acme.wd1.myworkdayjobs.com/Site/job/x/Staff-1")
        self.assertIn("Remote, Canada", staff.location)
        self.assertEqual(staff.workplace, "Remote")
        self.assertEqual(staff.description, "Build things")
        ok, reason = radar.hard_gate(staff)
        self.assertFalse(ok)  # 2020 start date is stale
        self.assertIn("stale", reason)

    def test_future_start_date_is_not_a_posting_date(self):
        postings = [{"title": "Staff Engineer", "externalPath": "/job/x/S", "locationsText": "Remote"}]
        jobs, _ = self.run_fetch(postings, {"startDate": "2999-01-01", "location": "Canada"})
        self.assertIsNone(jobs[0].published)


if __name__ == "__main__":
    unittest.main()
