#!/usr/bin/env python3
"""Resolve ats=auto watchlist rows to a public ATS board.

Usage:
  python3 resolve.py --limit 10
  python3 resolve.py --verify

`--verify` probes every existing ats/slug pair and reports OK or FAIL without
changing the file. Resolution guesses common slugs, then tries Ashby,
Greenhouse, Lever, Workable, SmartRecruiters and Gem in that order and stops at the
first board that returns a valid payload.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
USER_AGENT = "job-radar-resolver/1.0"
TIMEOUT = 15
SLEEP = 0.2

PROBES = {
    "ashby": (
        "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
        "jobs",
    ),
    "greenhouse": (
        "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
        "jobs",
    ),
    "lever": ("https://api.lever.co/v0/postings/{slug}?mode=json", None),
    "workable": (
        "https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true",
        "jobs",
    ),
    "smartrecruiters": (
        "https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=1",
        "content",
    ),
    "gem": ("https://api.gem.com/job_board/v0/{slug}/job_posts/", None),
}

ALIASES = {
    "1password": ["1password"],
    "customer.io": ["customerio", "customer-io"],
    "honeycomb": ["honeycomb", "honeycombio"],
    "neo financial": ["neofinancial", "neo-financial"],
    "owner.com": ["owner", "owner-com"],
    "gc ai": ["gcai", "gc-ai"],
    "blackpoint cyber": ["blackpointcyber", "blackpoint"],
    "top hat": ["tophat", "top-hat"],
    "clover health": ["cloverhealth", "clover"],
    "tempo": ["tempo-io", "tempoio"],
}


def get_json(url: str):
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def probe(ats: str, slug: str) -> bool:
    template, key = PROBES[ats]
    try:
        data = get_json(template.format(slug=slug))
    except Exception:
        return False
    if key is None:
        return isinstance(data, list) and len(data) > 0
    if not isinstance(data, dict):
        return False
    items = data.get(key)
    if not isinstance(items, list):
        return False
    if ats == "smartrecruiters":
        return bool(data.get("totalFound")) or bool(items)
    return bool(items)


def candidates(name: str) -> list[str]:
    base = name.lower().replace("&", "and")
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    out: list[str] = list(ALIASES.get(name.lower(), []))
    out.extend([base, base.replace("-", "")])
    for suffix in (
        "-inc",
        "-health",
        "-labs",
        "-technologies",
        "-technology",
        "-systems",
        "-software",
        "-ai",
        "-io",
        "-com",
        "-financial",
        "-cyber",
    ):
        if base.endswith(suffix):
            out.append(base[: -len(suffix)])
    out.append(base.split("-")[0])
    return list(dict.fromkeys(slug for slug in out if slug))


def resolve(company: str) -> tuple[str | None, str | None]:
    for slug in candidates(company):
        for ats in PROBES:
            if probe(ats, slug):
                return ats, slug
            time.sleep(SLEEP)
    return None, None


def read_watchlist(path: Path):
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader), reader.fieldnames or []


def write_watchlist(path: Path, rows, fieldnames):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watchlist", type=Path, default=ROOT / "companies.csv")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--verify",
        action="store_true",
        help="probe existing rows and report failures without changing the file",
    )
    args = parser.parse_args(argv)

    rows, fieldnames = read_watchlist(args.watchlist)
    if not fieldnames:
        print("Watchlist has no header.", file=sys.stderr)
        return 2

    if args.verify:
        failures = 0
        for row in rows:
            ats = (row.get("ats") or "").strip().lower()
            slug = (row.get("slug") or "").strip()
            if ats not in PROBES or not slug:
                continue
            ok = probe(ats, slug)
            print(f"{'OK  ' if ok else 'FAIL'} {row['company']:<24} {ats:<14} {slug}")
            failures += 0 if ok else 1
            time.sleep(SLEEP)
        print(f"\n{failures} failure(s).")
        return 0 if failures == 0 else 1

    targets = [
        row for row in rows if (row.get("ats") or "").strip().lower() == "auto"
    ]
    if not targets:
        print("No ats=auto rows. Add a company with ats=auto to resolve it.")
        return 0

    changed = 0
    for row in targets[: args.limit]:
        ats, slug = resolve(row["company"])
        if ats:
            row["ats"] = ats
            row["slug"] = slug
            changed += 1
            print(f"OK   {row['company']:<24} -> {ats}:{slug}")
        else:
            print(f"MISS {row['company']:<24} (add ats/slug by hand)")
    if changed:
        write_watchlist(args.watchlist, rows, fieldnames)
    print(f"\n{changed} resolved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
