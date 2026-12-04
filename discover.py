#!/usr/bin/env python3
"""Find every ATS board that is hiring engineers who can work remotely from Canada.

No ATS offers a directory of its customers, so this works in two steps:

  harvest   Merge public, probe-verified board lists (SEEDS below) into universe.csv.
  qualify   Fetch each unchecked board once. A board qualifies when at least one
            engineering role is open to Canada remotely (the hard gate minus title
            seniority and age). Qualifying boards are written to discovered.csv,
            which radar.py scans daily alongside companies.csv.

Usage:
  python3 discover.py harvest
  python3 discover.py qualify [--limit 500] [--recheck-days 30] [--workers 12]
  python3 discover.py all
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import radar

ROOT = Path(__file__).resolve().parent
UNIVERSE = ROOT / "universe.csv"
STATE = ROOT / "universe-state.json"
DISCOVERED = ROOT / "discovered.csv"

# Public lists of boards. Each returns {ats: [slug, ...]} after parsing.
SEEDS = (
    (
        "https://raw.githubusercontent.com/jayraj0975/public-ats-job-feeds/main/data/seed_slugs.json",
        lambda data: data.get("boards", {}),
    ),
    (
        "https://raw.githubusercontent.com/Feashliaa/job-board-aggregator/main/data/ashby_companies.json",
        lambda data: {"ashby": data},
    ),
    (
        "https://raw.githubusercontent.com/Feashliaa/job-board-aggregator/main/data/lever_companies.json",
        lambda data: {"lever": data},
    ),
    (
        "https://raw.githubusercontent.com/Feashliaa/job-board-aggregator/main/data/greenhouse_companies.json",
        lambda data: {"greenhouse": data},
    ),
)
# Aggregators post other companies' roles; they are not employers.
EXCLUDE = {"jobgether"}
SUPPORTED = {"ashby", "greenhouse", "lever", "workable"}
SLUG_OK = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
ENG_TITLE = re.compile(
    r"\b(engineer|developer|architect|sre|software|platform|backend|back-end|"
    r"infrastructure|devops)\b",
    re.I,
)


def clean_slugs(ats: str, slugs) -> set[tuple[str, str]]:
    out = set()
    if ats not in SUPPORTED or not isinstance(slugs, list):
        return out
    for slug in slugs:
        if isinstance(slug, str):
            slug = slug.strip().lower()
            if SLUG_OK.match(slug) and not slug.isdigit():
                out.add((ats, slug))
    return out


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "job-radar-discover/1.0 (personal)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def harvest() -> int:
    found: set[tuple[str, str]] = set()
    for url, parse in SEEDS:
        try:
            boards = parse(json.loads(_get(url)))
        except Exception as exc:
            print(f"  skipped {url.rsplit('/', 1)[-1]}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        added = set()
        for ats, slugs in boards.items():
            added |= clean_slugs(ats, slugs)
        print(f"  {url.rsplit('/', 1)[-1]:<28} {len(added)} boards", file=sys.stderr)
        found |= added
    existing = set(read_universe())
    merged = existing | found
    with UNIVERSE.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["ats", "slug"])
        writer.writerows(sorted(merged))
    print(f"universe: {len(merged)} boards ({len(merged) - len(existing)} new)", file=sys.stderr)
    return len(merged) - len(existing)


def read_universe() -> list[tuple[str, str]]:
    if not UNIVERSE.exists():
        return []
    with UNIVERSE.open(newline="") as handle:
        return [(r["ats"], r["slug"]) for r in csv.DictReader(handle)]


def remote_canada_engineering(jobs) -> list:
    """Engineering roles a Canadian can do remotely, ignoring seniority and age."""
    out = []
    for job in jobs:
        if not ENG_TITLE.search(job.title or "") or radar.TITLE_BAD.search(job.title or ""):
            continue
        location = job.location or ""
        signal = radar.workplace_signal(job)
        if signal in {"hybrid", "onsite", "on-site"}:
            continue
        if "hybrid" in location.lower() and not radar.LOC_REMOTE.search(location):
            continue
        ok, _ = radar.location_ok(location)
        explicit = bool(
            radar.LOC_CANADA.search(location)
            or radar.LOC_AMERICAS.search(location)
            or "anywhere" in location.lower()
            or re.search(r"\bcanada\b", job.description or "", re.I)
        )
        remote = signal == "remote" or bool(radar.LOC_REMOTE.search(location))
        if ok and explicit and remote:
            out.append(job)
    return out


def _fetch_greenhouse_light(slug: str):
    """Greenhouse without descriptions: qualification only needs title and location."""
    data = radar.get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    for job in data.get("jobs", []):
        yield radar.Job(
            slug,
            "greenhouse",
            job.get("title", ""),
            radar._join_locations((job.get("location") or {}).get("name"), job.get("offices")),
            job.get("absolute_url", ""),
        )


def check_board(ats: str, slug: str) -> dict:
    try:
        if ats == "greenhouse":
            jobs = list(_fetch_greenhouse_light(slug))
        else:
            jobs = list(radar.FETCHERS[ats](slug, slug))
    except Exception as exc:
        return {"status": "dead", "error": type(exc).__name__}
    hits = remote_canada_engineering(jobs)
    return {
        "status": "qualified" if hits else "no",
        "roles": len(jobs),
        "hits": len(hits),
        "example": hits[0].title if hits else "",
    }


def _save(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")


def qualify(limit: int, recheck_days: int, workers: int) -> None:
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    today = date.today()
    universe = read_universe()
    due = []
    for ats, slug in universe:
        entry = state.get(f"{ats}/{slug}")
        if entry:
            age = (today - date.fromisoformat(entry["checked"])).days
            # dead boards are rechecked rarely; others on the recheck interval
            if age < (recheck_days * 3 if entry["status"] == "dead" else recheck_days):
                continue
        due.append((ats, slug))
    due = due[:limit]
    print(f"checking {len(due)} of {len(universe)} boards", file=sys.stderr)

    def work(item):
        result = check_board(*item)
        time.sleep(0.05)
        return item, result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, (item, result) in enumerate(pool.map(work, due), 1):
            state[f"{item[0]}/{item[1]}"] = {**result, "checked": today.isoformat()}
            if index % 200 == 0:
                print(f"  {index}/{len(due)}", file=sys.stderr)
                _save(state)
    _save(state)

    watchlist = ROOT / "companies.csv"
    tracked = set()
    if watchlist.exists():
        with watchlist.open(newline="") as handle:
            tracked = {(r["ats"].strip().lower(), r["slug"].strip().lower()) for r in csv.DictReader(handle)}
    with DISCOVERED.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["company", "ats", "slug", "priority", "notes"])
        for key in sorted(state):
            entry = state[key]
            ats, slug = key.split("/", 1)
            if entry["status"] != "qualified" or (ats, slug) in tracked or slug in EXCLUDE:
                continue
            writer.writerow(
                [slug, ats, slug, 3, f"discovered; {entry['hits']} remote-Canada eng role(s), e.g. {" ".join(entry["example"].split())}"]
            )
    counts: dict[str, int] = {}
    for entry in state.values():
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    print(f"state: {counts}", file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("command", choices=["harvest", "qualify", "all"])
    parser.add_argument("--limit", type=int, default=100_000)
    parser.add_argument("--recheck-days", type=int, default=30)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args(argv)
    if args.command in {"harvest", "all"}:
        harvest()
    if args.command in {"qualify", "all"}:
        qualify(args.limit, args.recheck_days, args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
