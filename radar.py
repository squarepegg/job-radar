#!/usr/bin/env python3
"""Daily job radar over public ATS APIs.

Polls a watchlist of company ATS boards, applies hard eligibility gates,
scores the survivors against a Staff backend/platform profile, and writes a
Markdown digest of new roles.

No LinkedIn scraping. ATS APIs are public and intended for this.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from preferences import (
    MIN_COMP_CAD,
    TITLE_OK,
    TITLE_SENIOR,
    TITLE_BAD,
    TITLE_ENG,
    LOC_CANADA,
    LOC_AMERICAS,
    LOC_REMOTE,
    LOC_US_ONLY,
    GROUPS,
    LABELS,
    LANG,
    LANG_ANON,
    GO_HARD,
    GO_ALT,
    GO_SOFT,
    LANG_NAMES,
    DB_EXPERT,
    ANYWHERE_ELSEWHERE,
    RESUME_ALIASES,
)

ROOT = Path(__file__).resolve().parent
USER_AGENT = "job-radar/1.0 (personal job search)"
TIMEOUT = 20
SLEEP = 0.2
WORKERS = 8
DEFAULT_WATCHLIST = ROOT / "companies.csv"
DEFAULT_DISCOVERED = ROOT / "discovered.csv"
DEFAULT_SEEN = ROOT / "seen.json"
DEFAULT_OUT = ROOT / "digest.md"
# Closed-role detection: a role is only marked closed when its board fetched
# cleanly, was not capped by the API page size, and did not lose most of its
# roles at once (a broken feed looks like a mass closure).
CAPPED_AT = {"smartrecruiters": 100, "workday": 500}
DROP_CHECK_MIN_OPEN = 4
DROP_RATIO = 0.5

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_BAND = re.compile(
    r"(?:(CAD|USD|EUR|GBP|CA\$|\$)\s*)?"
    r"(\d[\d,.]*)\s*([kK])?"
    r"\s*(?:-|–|—|\bto\b)\s*"
    r"(?:(CAD|USD|EUR|GBP|CA\$|\$)\s*)?"
    r"(\d[\d,.]*)\s*([kK])?",
    re.I,
)
_COMP_HINT = re.compile(r"(?:salary|compensation|pay range|base pay|pay)\b", re.I)


@dataclass
class Job:
    company: str
    ats: str
    title: str
    location: str
    url: str
    description: str = ""
    published: str | int | float | None = None
    comp: str = ""
    workplace: str = ""


# ---------------------------------------------------------------- text helpers


def strip_html(value: str) -> str:
    return _WS.sub(" ", _TAG.sub(" ", html.unescape(value or ""))).strip()


def _join_locations(*values) -> str:
    parts: list[str] = []

    def add(value) -> None:
        if not value:
            return
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict):
            explicit = value.get("location") or value.get("name")
            if explicit:
                parts.append(explicit)
            else:
                place = ", ".join(
                    str(value[key])
                    for key in ("city", "region", "state", "country")
                    if value.get(key)
                )
                if place:
                    parts.append(place)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                add(item)

    for value in values:
        add(value)
    return "; ".join(
        dict.fromkeys(part.strip() for part in parts if part and part.strip())
    )


def _amount(num: str, suffix: str | None) -> int:
    value = float(num.replace(",", "").rstrip("."))
    if suffix or value < 1000:
        value *= 1000
    return int(value)


def parse_band(text: str) -> tuple[int, int, str] | None:
    """Parse 'CAD 150K - 200K', 'USD 200,000-250,000', '$150k-$200k'."""
    if not text:
        return None
    match = _BAND.search(text)
    if not match:
        return None
    raw = (match.group(1) or match.group(4) or "").upper()
    if raw in {"CA$", "C$"}:
        currency = "CAD"
    else:
        currency = raw.replace("$", "")
    try:
        low = _amount(match.group(2), match.group(3))
        high = _amount(match.group(5), match.group(6))
    except ValueError:  # e.g. "1.2.3": not a salary
        return None
    if high < low:
        low, high = high, low
    return low, high, currency


def comp_text(job: Job) -> str:
    if job.comp:
        return job.comp
    if not job.description:
        return ""
    for match in _BAND.finditer(job.description):
        window = job.description[max(0, match.start() - 120) : match.start()]
        if _COMP_HINT.search(window):
            return match.group(0)
    return ""


def comp_high_cad(job: Job) -> float | None:
    parsed = parse_band(comp_text(job))
    if not parsed:
        return None
    _, high, currency = parsed
    return high * (1.35 if currency == "USD" else 1.0)


def age_days(published: str | int | float | None) -> int | None:
    if published is None:
        return None
    try:
        if isinstance(published, (int, float)):
            moment = datetime.fromtimestamp(published / 1000, tz=timezone.utc)
        else:
            moment = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - moment).days
    except (ValueError, OSError, OverflowError):
        return None


# ------------------------------------------------------------------- gating


_REMOTE_MARKERS = (
    "remote-first",
    "fully remote",
    "100% remote",
    "remote work",
    "remote position",
    "work remotely",
    "#li-remote",
    "location: remote",
    "remote, canada",
)
_HYBRID_MARKERS = ("#li-hybrid", "hybrid")
_ONSITE_MARKERS = ("on-site", "onsite", "in-office", "in office")


def workplace_signal(job: Job) -> str:
    if job.workplace:
        return job.workplace.strip().lower()
    text = (job.description or "").lower()
    if any(marker in text for marker in _REMOTE_MARKERS):
        return "remote"
    if any(marker in text for marker in _HYBRID_MARKERS):
        return "hybrid"
    if any(marker in text for marker in _ONSITE_MARKERS):
        return "onsite"
    return ""


def hard_skill_reason(job: Job) -> str:
    text = job.description or ""
    if not text:
        return ""
    for match in GO_HARD.finditer(text):
        window = text[max(0, match.start() - 90) : match.end() + 90]
        if GO_SOFT.search(window) or GO_ALT.search(window):
            continue
        if "or similar" in window.lower() and re.search(
            r"\b(?:python|typescript|java|kotlin|c#|ruby|node)\b",
            window,
            re.I,
        ):
            continue
        found = re.search(LANG_ANON, match.group(0), re.I)
        name = found.group(0).lower() if found else "language"
        return f"hard {LANG_NAMES.get(name, name.capitalize())} requirement"
    for match in DB_EXPERT.finditer(text):
        window = text[max(0, match.start() - 90) : match.end() + 90]
        if GO_SOFT.search(window) or re.search(
            r"transfer|comparable|similar|equivalent", window, re.I
        ):
            continue
        return "hard Postgres expertise requirement"
    return ""


def location_ok(location: str) -> tuple[bool, str]:
    if not location:
        return True, ""
    low = location.lower().strip()
    if LOC_US_ONLY.search(location) and not (
        LOC_CANADA.search(location) or LOC_AMERICAS.search(location)
    ):
        return False, "US-only location"
    if (
        LOC_CANADA.search(location)
        or LOC_AMERICAS.search(location)
        or ("anywhere" in low and not ANYWHERE_ELSEWHERE.search(location))
    ):
        return True, ""
    if low in {"remote", "remote only", "remote-first", "distributed"}:
        return True, ""
    if LOC_REMOTE.search(location):
        return False, f"remote but not Canada ({location})"
    return False, f"location not Canada/remote ({location})"


def hard_gate(
    job: Job,
    include_senior: bool = False,
    max_age: int | None = 60,
    senior_min_comp: int = MIN_COMP_CAD,
) -> tuple[bool, str]:
    title = job.title or ""
    if TITLE_BAD.search(title):
        return False, "non-IC or manager title"
    if not TITLE_ENG.search(title):
        return False, "not an engineering title"
    if not TITLE_OK.search(title):
        if not TITLE_SENIOR.search(title):
            return False, "title below Staff/Principal"
        if not include_senior:
            high = comp_high_cad(job)
            if high is None or high < senior_min_comp:
                return False, (
                    "Senior without a posted band above "
                    f"CAD {senior_min_comp:,}"
                )

    hard_skill = hard_skill_reason(job)
    if hard_skill:
        return False, hard_skill

    location = job.location or ""
    signal = workplace_signal(job)
    if signal in {"hybrid", "onsite", "on-site"}:
        return False, f"{signal} (not remote)"
    if "hybrid" in location.lower() and not LOC_REMOTE.search(location):
        return False, "hybrid (not remote)"
    ok, reason = location_ok(location)
    if not ok:
        return False, reason
    if (
        LOC_CANADA.search(location)
        and not LOC_REMOTE.search(location)
        and "anywhere" not in location.lower()
        and signal != "remote"
    ):
        return False, "Canada city only; no remote evidence"

    age = age_days(job.published)
    if max_age and age is not None and age > max_age:
        return False, f"stale ({age}d old)"

    band = comp_text(job)
    parsed = parse_band(band)
    if parsed:
        _, high, currency = parsed
        if not currency:
            currency = "CAD"  # conservative: a bare $ is treated as CAD
        cad_high = high * (1.35 if currency == "USD" else 1.0)
        if cad_high < MIN_COMP_CAD:
            return False, f"comp below CAD {MIN_COMP_CAD:,}"
    return True, ""


def _seniority_points(title: str) -> int:
    if re.search(r"\b(staff|principal|senior staff|architect)\b", title, re.I):
        return 15
    if re.search(r"\b(lead engineer|forward deployed)\b", title, re.I):
        return 12
    if TITLE_SENIOR.search(title):
        return 8
    return 4


def _comp_points(text: str) -> int:
    parsed = parse_band(text)
    if not parsed:
        return 0
    _, high, currency = parsed
    cad_high = high * (1.35 if currency == "USD" else 1.0)
    if cad_high >= 250_000:
        return 10
    if cad_high >= 200_000:
        return 8
    if cad_high >= MIN_COMP_CAD:
        return 5
    return 0


def score_job(job: Job) -> tuple[int, str, str]:
    text = " ".join(
        [job.title, job.location, job.description, comp_text(job)]
    ).lower()
    total = _seniority_points(job.title) + _comp_points(comp_text(job))
    why: list[tuple[int, str]] = []
    gaps: list[tuple[int, str]] = []
    for name, weight, pattern in GROUPS:
        hits = len({match.group(0).lower() for match in pattern.finditer(text)})
        points = round(weight * min(hits, 3) / 3)
        total += points
        if points:
            why.append((points, name))
        else:
            gaps.append((weight, name))
    why_text = ", ".join(LABELS[name] for _, name in sorted(why, reverse=True)[:3])
    gap_text = ", ".join(LABELS[name] for _, name in sorted(gaps, reverse=True)[:2])
    return min(total, 100), why_text or "no strong match", gap_text or "none obvious"


def job_flags(job: Job) -> list[str]:
    flags: list[str] = []
    age = age_days(job.published)
    if age is None:
        flags.append("date unknown")
    elif age > 30:
        flags.append(f"posted {age}d ago")
    location = job.location or ""
    if not location:
        flags.append("location unknown")
    text = (job.description or "").lower()
    if "quarterly" in text and "in-person" in text:
        flags.append("quarterly in-person")
    elif "travel" in text and ("onsite" in text or "on-site" in text):
        flags.append("customer travel")
    if not comp_text(job):
        flags.append("comp not posted")
    return flags


# ------------------------------------------------------------------- fetchers


def get_json(url: str):
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def fetch_ashby(company: str, slug: str):
    data = get_json(
        f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
        "?includeCompensation=true"
    )
    for job in data.get("jobs", []):
        compensation = job.get("compensation") or {}
        yield Job(
            company=company,
            ats="ashby",
            title=job.get("title", ""),
            location=_join_locations(
                job.get("location"), job.get("secondaryLocations")
            ),
            url=job.get("jobUrl", ""),
            description=job.get("descriptionPlain")
            or strip_html(job.get("descriptionHtml", "")),
            published=job.get("publishedAt"),
            comp=compensation.get("compensationTierSummary")
            or compensation.get("scrapeableCompensationSalarySummary")
            or "",
            workplace=job.get("workplaceType", ""),
        )


def fetch_greenhouse(company: str, slug: str):
    data = get_json(
        f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    )
    for job in data.get("jobs", []):
        location = _join_locations(
            (job.get("location") or {}).get("name"), job.get("offices")
        )
        yield Job(
            company=company,
            ats="greenhouse",
            title=job.get("title", ""),
            location=location,
            url=job.get("absolute_url", ""),
            description=strip_html(html.unescape(job.get("content", "") or "")),
            published=job.get("first_published") or job.get("updated_at"),
        )


def fetch_lever(company: str, slug: str):
    data = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    for job in data:
        salary = job.get("salaryRange") or {}
        comp = ""
        if salary.get("min") and salary.get("max"):
            comp = (
                f"{salary.get('currency', '')} "
                f"{salary['min']:,} - {salary['max']:,}"
            )
        created = job.get("createdAt")
        published = (
            datetime.fromtimestamp(created / 1000, tz=timezone.utc).isoformat()
            if isinstance(created, (int, float))
            else None
        )
        yield Job(
            company=company,
            ats="lever",
            title=job.get("text", ""),
            location=_join_locations(
                (job.get("categories") or {}).get("location"),
                (job.get("categories") or {}).get("allLocations"),
            ),
            url=job.get("hostedUrl", ""),
            description=job.get("descriptionPlain")
            or strip_html(job.get("description", "")),
            published=published,
            comp=comp,
        )


def fetch_workable(company: str, slug: str):
    data = get_json(
        f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"
    )
    for job in data.get("jobs", []):
        location = _join_locations(
            job.get("city"),
            job.get("state"),
            job.get("country"),
            job.get("locations"),
        )
        if job.get("telecommuting"):
            location = f"{location} (remote)".strip()
        yield Job(
            company=company,
            ats="workable",
            title=job.get("title", ""),
            location=location,
            url=job.get("url", ""),
            description=strip_html(job.get("description", "")),
            published=job.get("published_on"),
        )


def fetch_smartrecruiters(company: str, slug: str):
    data = get_json(
        f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"
    )
    for job in data.get("content", []):
        location = job.get("location") or {}
        place = ", ".join(
            part for part in (location.get("city"), location.get("country")) if part
        )
        yield Job(
            company=company,
            ats="smartrecruiters",
            title=job.get("name", ""),
            location=place,
            url=f"https://jobs.smartrecruiters.com/{slug}/{job.get('id')}",
            published=job.get("releasedDate"),
        )


WORKDAY_PAGE = 20
WORKDAY_MAX_JOBS = CAPPED_AT["workday"]


def post_json(url: str, payload: dict):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def fetch_workday(company: str, slug: str):
    """slug is `<tenant>.<wdN>/<site>`, e.g. `openlane.wd115/OPENLANE_Careers`.

    Workday's CXS endpoint is undocumented. The listing has no description, so
    detail is fetched only for titles that could pass the title gate; every
    role is still yielded so closed-role detection sees the whole board.
    """
    host, site = slug.split("/", 1)
    tenant = host.split(".")[0]
    base = f"https://{host}.myworkdayjobs.com"
    api = f"{base}/wday/cxs/{tenant}/{site}"
    postings: list[dict] = []
    total = None
    while total is None or (len(postings) < total and len(postings) < WORKDAY_MAX_JOBS):
        page = post_json(
            f"{api}/jobs",
            {
                "appliedFacets": {},
                "limit": WORKDAY_PAGE,
                "offset": len(postings),
                "searchText": "",
            },
        )
        total = total or page.get("total") or 0  # later pages report 0
        batch = page.get("jobPostings") or []
        if not batch:
            break
        postings.extend(batch)
        time.sleep(SLEEP)
    now = datetime.now(timezone.utc)
    for posting in postings:
        title = posting.get("title", "")
        path = posting.get("externalPath", "")
        if not path:
            continue
        info: dict = {}
        if (TITLE_OK.search(title) or TITLE_SENIOR.search(title)) and not TITLE_BAD.search(title):
            try:
                info = get_json(f"{api}{path}").get("jobPostingInfo") or {}
            except Exception:  # one bad detail must not drop the board
                info = {}
            time.sleep(SLEEP)
        start = info.get("startDate")
        if start and age_days(start) is not None and age_days(start) < 0:
            start = None  # future start date is not a posting date
        yield Job(
            company=company,
            ats="workday",
            title=title,
            location=_join_locations(
                info.get("location") or posting.get("locationsText"),
                info.get("additionalLocations"),
            ),
            url=f"{base}/{site}{path}",
            description=strip_html(info.get("jobDescription", "")),
            published=start,
            workplace=info.get("remoteType", ""),
        )


def fetch_gem(company: str, slug: str):
    """Gem public board API; slug is the board id in jobs.gem.com/<slug>."""
    for job in get_json(f"https://api.gem.com/job_board/v0/{slug}/job_posts/"):
        yield Job(
            company=company,
            ats="gem",
            title=job.get("title", ""),
            location=_join_locations(
                job.get("location"),
                [office.get("location") for office in job.get("offices") or []],
            ),
            url=job.get("absolute_url", ""),
            description=job.get("content_plain")
            or strip_html(job.get("content", "")),
            published=job.get("first_published_at"),
            workplace=(job.get("location_type") or "").replace("_", " "),
        )

FETCHERS = {
    "ashby": fetch_ashby,
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "workable": fetch_workable,
    "smartrecruiters": fetch_smartrecruiters,
    "workday": fetch_workday,
    "gem": fetch_gem,
}


# --------------------------------------------------------------------- driver


def load_watchlist(path: Path):
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            ats = (row.get("ats") or "").strip().lower()
            slug = (row.get("slug") or "").strip()
            if ats in FETCHERS and slug:
                yield row


def load_contacts(path: Path) -> dict[str, dict]:
    contacts: dict[str, dict] = {}
    if not path.exists():
        return contacts
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            company = (row.get("company") or "").strip().lower()
            if company:
                contacts[company] = row
    return contacts


def load_status(path: Path) -> dict[str, str]:
    statuses: dict[str, str] = {}
    if not path.exists():
        return statuses
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            company = (row.get("company") or "").strip()
            if company:
                statuses[canonical_company(company)] = (
                    row.get("status") or ""
                ).strip().lower()
    return statuses




def canonical_company(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "", (name or "").lower())
    return RESUME_ALIASES.get(key, key)


def load_resume_companies(path: Path) -> set[str]:
    """Companies with a resume PDF in <path>/<Company>/ (the applied directory)."""
    companies: set[str] = set()
    if not path.exists():
        return companies
    for child in path.iterdir():
        if not child.is_dir():
            continue
        has_resume = any(
            entry.is_file()
            and "resume" in entry.name.lower()
            and entry.suffix.lower() == ".pdf"
            for entry in child.iterdir()
        )
        if has_resume:
            companies.add(canonical_company(child.name))
    return companies


def fetch_all(rows):
    """Fetch every board. Returns (jobs, errors, live, skipped).

    live maps company -> set of job URLs for boards whose feed is complete;
    skipped lists (company, reason) for boards whose feed cannot prove a
    role is gone.
    """
    jobs: list[Job] = []
    errors: list[tuple[str, str, str, str]] = []
    live: dict[str, set[str]] = {}
    skipped: list[tuple[str, str]] = []

    def fetch_one(row):
        company = row["company"]
        ats = row["ats"].strip().lower()
        slug = row["slug"].strip()
        try:
            fetched = list(FETCHERS[ats](company, slug))
            time.sleep(SLEEP)
            return row, fetched, None
        except Exception as exc:  # per-board isolation
            return row, None, exc

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(fetch_one, rows))
    for row, fetched, exc in results:
        company = row["company"]
        ats = row["ats"].strip().lower()
        slug = row["slug"].strip()
        if exc is not None:
            errors.append((company, ats, slug, f"{type(exc).__name__}: {exc}"))
            print(
                f"  {company:<24} {ats:<14} {slug:<24} ERROR {exc}",
                file=sys.stderr,
            )
            continue
        jobs.extend(fetched)
        cap = CAPPED_AT.get(ats)
        if cap and len(fetched) >= cap:
            skipped.append((company, f"feed capped at {cap} roles"))
        else:
            live[company] = {job.url for job in fetched if job.url}
        print(
            f"  {company:<24} {ats:<14} {slug:<24} {len(fetched):>4} roles",
            file=sys.stderr,
        )
    return jobs, errors, live, skipped


def reconcile_closed(seen: dict[str, dict], live: dict[str, set[str]], today: str):
    """Mark roles missing from a complete feed as closed; reopen reposted ones.

    Mutates seen. Returns (closed, reopened, suspect): entries (with url) that
    changed state, and (company, reason) for boards left untouched because the
    feed looks broken.
    """
    closed: list[dict] = []
    reopened: list[dict] = []
    suspect: list[tuple[str, str]] = []
    for company, urls in live.items():
        entries = {
            url: entry
            for url, entry in seen.items()
            if url and entry.get("company") == company
        }
        for url in urls:
            entry = entries.get(url)
            if entry and entry.get("closed"):
                del entry["closed"]
                reopened.append({"url": url, **entry})
        open_urls = [url for url, entry in entries.items() if not entry.get("closed")]
        missing = [url for url in open_urls if url not in urls]
        if not missing:
            continue
        if not urls:
            suspect.append((company, f"feed empty; {len(missing)} open roles not closed"))
            continue
        if (
            len(open_urls) >= DROP_CHECK_MIN_OPEN
            and len(missing) > DROP_RATIO * len(open_urls)
        ):
            suspect.append(
                (
                    company,
                    f"{len(missing)} of {len(open_urls)} roles vanished at once; "
                    "not closed",
                )
            )
            continue
        for url in missing:
            entries[url]["closed"] = today
            closed.append({"url": url, **entries[url]})
    return closed, reopened, suspect


def _cell(value) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_digest(
    boards,
    fetched,
    eligible,
    gated,
    errors,
    contacts,
    priorities,
    args,
    closed=(),
    reopened=(),
    skipped=(),
) -> str:
    today = datetime.now(timezone.utc).date().isoformat()
    us_only_excluded = sum(
        1 for item in gated if item["reason"] == "US-only location"
    )
    gated = [item for item in gated if item["reason"] != "US-only location"]
    new_eligible = [item for item in eligible if item["new"]]
    shown = eligible if args.all else new_eligible
    if args.hide_applied:
        shown = [item for item in shown if not item["pipeline"]]
    shown = sorted(
        shown,
        key=lambda item: (
            -item["score"],
            item["age"] if item["age"] is not None else 9999,
        ),
    )
    shown = shown[: args.limit]
    shown_gated = gated if args.all else [item for item in gated if item["new"]]
    shown_gated = sorted(
        shown_gated,
        key=lambda item: (
            -item.get("score", 0),
            age_days(item["job"].published) or 9999,
        ),
    )
    priority_keys = {key for key, value in priorities.items() if value == 1}
    priority_gated = [
        item
        for item in shown_gated
        if canonical_company(item["job"].company) in priority_keys
    ]
    other_gated = [
        item
        for item in shown_gated
        if canonical_company(item["job"].company) not in priority_keys
    ]
    gated_limit = 100 if args.company else 20
    priority_gated = priority_gated[:gated_limit]
    other_gated = other_gated[:gated_limit]

    lines = [
        f"# Job radar — {today}",
        "",
        f"{boards} boards · {fetched} roles fetched · "
        f"{len(eligible)} eligible · {len(new_eligible)} new to radar · "
        f"{sum(1 for item in eligible if item['pipeline'])} with a resume on file · "
        f"{len(gated)} gated · {us_only_excluded} US-only excluded · "
        f"{len(errors)} errors",
        "",
        "`NEW` means new to this scanner, not new to you. "
        "A company folder under your applied directory (`--applied-dir`) marks it as applied.",
        "",
        f"## {'All eligible' if args.all else 'New eligible'} ({len(shown)})",
        "",
    ]
    if not shown:
        lines.append("None.")
        lines.append("")
    for item in shown:
        job = item["job"]
        star = " **NEW**" if item["new"] else ""
        lines.append(f"### {item['score']} — {job.company} — {job.title}{star}")
        lines.append("")
        lines.append(f"- **Location:** {job.location or 'unknown'}")
        lines.append(f"- **Comp:** {item['comp'] or 'not posted'}")
        lines.append(
            f"- **Posted:** {item['age']}d ago"
            if item["age"] is not None
            else "- **Posted:** unknown"
        )
        lines.append(f"- **Why:** {item['why']}")
        lines.append(f"- **Gap:** {item['gap']}")
        if item["pipeline"]:
            lines.append(
                "- **Pipeline:** resume PDF on file — you already applied by your rule"
            )
        contact = contacts.get(job.company.strip().lower())
        if contact:
            who = contact.get("contact") or contact.get("name") or "contact"
            relationship = contact.get("relationship") or ""
            suffix = f" ({relationship})" if relationship else ""
            lines.append(f"- **Warm path:** {who}{suffix}")
        else:
            lines.append("- **Warm path:** —")
        if item["flags"]:
            lines.append(f"- **Flags:** {', '.join(item['flags'])}")
        lines.append(f"- [Open]({job.url})")
        lines.append("")
    if closed:
        lines.append(f"## Closed since last run ({len(closed)})")
        lines.append("")
        lines.append("| Score | Company | Role | Pipeline | Listed since | Link |")
        lines.append("|---|---|---|---|---|---|")
        for item in sorted(closed, key=lambda c: (not c["pipeline"], -c.get("score", 0))):
            lines.append(
                f"| {item.get('score', '—')} | {_cell(item['company'])} | "
                f"{_cell(item.get('title', ''))} | "
                f"{'resume on file' if item['pipeline'] else '—'} | "
                f"{item.get('first_seen', '?')} | [Last link]({item['url']}) |"
            )
        lines.append("")
    if reopened:
        lines.append(f"## Reposted ({len(reopened)})")
        lines.append("")
        for item in reopened:
            lines.append(
                f"- {item['company']} — {item.get('title', '')} "
                f"(first seen {item.get('first_seen', '?')}) "
                f"[Open]({item['url']})"
            )
        lines.append("")
    if skipped:
        lines.append(f"## Closure checks skipped ({len(skipped)})")
        lines.append("")
        for company, reason in skipped:
            lines.append(f"- {company}: {reason}")
        lines.append("")

    if priority_gated:
        lines.append(f"## Priority gated ({len(priority_gated)})")
        lines.append("")
        lines.append("| Score | Company | Role | Reason | Location | Link |")
        lines.append("|---|---|---|---|---|---|")
        for item in priority_gated:
            job = item["job"]
            lines.append(
                f"| {item.get('score', 0)} | {_cell(job.company)} | "
                f"{_cell(job.title)} | {_cell(item['reason'])} | "
                f"{_cell(job.location or 'unknown')} | [Open]({job.url}) |"
            )
        lines.append("")

    lines.append(f"## Gated ({len(other_gated)})")
    lines.append("")
    if not other_gated:
        lines.append("None.")
    else:
        lines.append("| Score | Company | Role | Reason | Location | Link |")
        lines.append("|---|---|---|---|---|---|")
        for item in other_gated:
            job = item["job"]
            lines.append(
                f"| {item.get('score', 0)} | {_cell(job.company)} | "
                f"{_cell(job.title)} | {_cell(item['reason'])} | "
                f"{_cell(job.location or 'unknown')} | [Open]({job.url}) |"
            )
    lines.append("")

    lines.append(f"## Errors ({len(errors)})")
    lines.append("")
    if not errors:
        lines.append("None.")
    else:
        lines.append("| Company | ATS | Slug | Error |")
        lines.append("|---|---|---|---|")
        for company, ats, slug, error in errors:
            lines.append(
                f"| {_cell(company)} | {_cell(ats)} | {_cell(slug)} | "
                f"{_cell(error)} |"
            )
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watchlist", type=Path, default=DEFAULT_WATCHLIST)
    parser.add_argument("--seen", type=Path, default=DEFAULT_SEEN)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument(
        "--all", action="store_true", help="include roles seen on earlier runs"
    )
    parser.add_argument(
        "--include-senior",
        action="store_true",
        help="include Senior-only titles even when comp is not posted",
    )
    parser.add_argument(
        "--senior-min-comp",
        type=int,
        default=MIN_COMP_CAD,
        help="Senior titles need a posted band above this CAD floor (default 180000)",
    )
    parser.add_argument(
        "--max-age",
        type=int,
        default=60,
        help="drop roles older than N days (0 disables; default 60)",
    )
    parser.add_argument(
        "--hide-applied",
        action="store_true",
        help="hide companies you have applied to (status.csv or --applied-dir)",
    )
    parser.add_argument(
        "--applied-dir",
        type=Path,
        default=Path(os.environ["JOBRADAR_APPLIED_DIR"]) if os.environ.get("JOBRADAR_APPLIED_DIR") else None,
        help="folder with one subfolder per company you applied to, each holding a "
        "PDF whose name contains 'resume' (env JOBRADAR_APPLIED_DIR)",
    )
    parser.add_argument(
        "--company",
        help="only this company (case-insensitive substring)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="do not write seen.json or digest.md"
    )
    parser.add_argument(
        "--no-discovered",
        action="store_true",
        help="skip discovered.csv (boards found by discover.py)",
    )
    args = parser.parse_args(argv)

    rows = list(load_watchlist(args.watchlist)) if args.watchlist.exists() else []
    if args.watchlist == DEFAULT_WATCHLIST and not args.no_discovered:
        tracked = {(r["ats"].strip().lower(), r["slug"].strip().lower()) for r in rows}
        if DEFAULT_DISCOVERED.exists():
            rows += [
                row
                for row in load_watchlist(DEFAULT_DISCOVERED)
                if (row["ats"].strip().lower(), row["slug"].strip().lower()) not in tracked
            ]
    if args.company:
        needle = args.company.lower()
        rows = [row for row in rows if needle in row["company"].lower()]
    if not rows:
        print(
            f"No usable rows in {args.watchlist}. First run? "
            "cp companies.example.csv companies.csv",
            file=sys.stderr,
        )
        return 2

    priorities: dict[str, int] = {}
    for row in rows:
        try:
            value = int(row.get("priority") or 2)
        except ValueError:
            value = 2
        priorities[canonical_company(row["company"])] = value

    seen: dict[str, dict] = {}
    if args.seen.exists():
        try:
            seen = json.loads(args.seen.read_text())
        except json.JSONDecodeError:
            seen = {}
    seen_before = set(seen)
    today = datetime.now(timezone.utc).date().isoformat()
    contacts = load_contacts(ROOT / "contacts.csv")
    statuses = load_status(ROOT / "status.csv")
    resume_companies = (
        load_resume_companies(args.applied_dir) if args.applied_dir else set()
    )

    print(f"Scanning {len(rows)} boards…", file=sys.stderr)
    jobs, errors, live, skipped = fetch_all(rows)

    unique: dict[str, Job] = {}
    for job in jobs:
        key = job.url or f"{job.company}|{job.title}|{job.location}"
        unique.setdefault(key, job)

    eligible: list[dict] = []
    gated: list[dict] = []
    for job in unique.values():
        ok, reason = hard_gate(
            job, args.include_senior, args.max_age, args.senior_min_comp
        )
        new = job.url not in seen_before
        if ok:
            score, why, gap = score_job(job)
            key = canonical_company(job.company)
            pipeline = key in resume_companies
            if statuses.get(key) in {"applied", "interviewing", "rejected"}:
                pipeline = True
            elif statuses.get(key) in {"not_applied", "evaluating"}:
                pipeline = False
            eligible.append(
                {
                    "job": job,
                    "score": score,
                    "why": why,
                    "gap": gap,
                    "age": age_days(job.published),
                    "comp": comp_text(job),
                    "flags": job_flags(job),
                    "new": new,
                    "pipeline": pipeline,
                }
            )
        else:
            score, _, _ = score_job(job)
            gated.append(
                {"job": job, "reason": reason, "new": new, "score": score}
            )
        entry = seen.setdefault(job.url, {"first_seen": today})
        entry.update(
            company=job.company,
            title=job.title,
            last_seen=today,
            eligible=ok,
            score=score,
        )

    closed, reopened, suspect = reconcile_closed(seen, live, today)
    skipped = skipped + suspect
    closed_shown = []
    for item in closed:
        key = canonical_company(item["company"])
        pipeline = key in resume_companies
        if statuses.get(key) in {"applied", "interviewing", "rejected"}:
            pipeline = True
        elif statuses.get(key) in {"not_applied", "evaluating"}:
            pipeline = False
        if item.get("eligible"):
            closed_shown.append({**item, "pipeline": pipeline})

    digest = render_digest(
        len(rows),
        len(unique),
        eligible,
        gated,
        errors,
        contacts,
        priorities,
        args,
        closed=closed_shown,
        reopened=reopened,
        skipped=skipped,
    )
    print(digest)
    if not args.dry_run:
        args.out.write_text(digest)
        args.seen.write_text(json.dumps(seen, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
