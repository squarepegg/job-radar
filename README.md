# job-radar

Watch the public job boards of every company that is hiring for the role you want, apply your own hard
constraints, and get a short ranked digest. Standard library only, no accounts, no scraping of LinkedIn.

LinkedIn's feed is ranked by engagement and recruiter spend, and it cannot enforce "Staff IC, remote from Canada,
at least CAD 180k, no hard Rust requirement". The applicant-tracking systems behind company career pages expose
their open reqs, with the full job description, through public JSON endpoints. This tool polls those, gates on
your constraints, scores what survives, and tells you what is new, what closed, and what reposted.

It is an opinionated personal tool. The defaults describe its author's search; `preferences.py` is where you
describe yours.

## Supported boards

| ATS | Slug in `companies.csv` |
|---|---|
| Greenhouse | `acme` from `boards.greenhouse.io/acme` |
| Lever | `acme` from `jobs.lever.co/acme` |
| Ashby | `acme` from `jobs.ashbyhq.com/acme` |
| Gem | `acme` from `jobs.gem.com/acme` |
| Workable | `acme` from `apply.workable.com/acme` |
| SmartRecruiters | `acme` from `jobs.smartrecruiters.com/acme` |
| Workday | `<tenant>.<wdN>/<Site>`, e.g. `openlane.wd115/OPENLANE_Careers` (undocumented endpoint, may change) |

Not supported: iCIMS, Rippling, Pinpoint and custom career sites. Put those in the watchlist with `ats=manual`
as a reminder; the radar skips them.

## Quick start

```bash
git clone https://github.com/squarepegg/job-radar && cd job-radar
cp companies.example.csv companies.csv        # your watchlist
python3 radar.py                              # new eligible roles
python3 radar.py --all                        # include roles seen before
python3 radar.py --all --hide-applied --limit 500 --out unapplied.md
```

Needs Python 3.12 or newer. The output is `digest.md` (also printed); state lives in `seen.json`. Both are
gitignored, along with your watchlist, contacts and status files.

## Describe your search: `preferences.py`

Everything personal lives in one file: the title gate (what counts as your seniority and your discipline), the
location rules, the compensation floor, hard-skill gates (a required language or a required database depth),
the score weights, and company-name aliases. Edit the regexes and numbers; `radar.py` imports them.

| Gate | Default rule |
|---|---|
| Title | Staff, Principal, Senior Staff, Lead Engineer, Architect or Forward Deployed, and the title must name an engineering job. Managers, directors, designers, sales, security, network and similar are excluded. Senior is allowed only with a posted band above the floor (`--include-senior` lifts that). |
| Location | Canada, a Canadian province, "Americas", "North America", "anywhere" or a bare "Remote". US-only, hybrid-only, on-site and remote-in-another-region are gated. |
| Compensation | A posted band below CAD 180k is gated. A bare `$` is treated as CAD. Unposted pay is flagged, not gated. |
| Freshness | Older than 60 days is gated (`--max-age 0` disables). |
| Hard skills | A hard requirement for Go, Rust, C++, Elixir, Erlang, Haskell, Swift, Scala or OCaml, or expert-level PostgreSQL or MySQL, gates the role. "A plus", "preferred" and "X or Python" do not. |

The score (0 to 100) orders the digest: weighted themes (streaming, correctness, AI, integration, observability,
domain), seniority and posted pay. Each role shows the themes it matched (`Why`) and the ones it lacks (`Gap`).
Read the reasons; the number is only a sort key.

## Finding boards you have not heard of

The watchlist should not be the limit. `discover.py` merges public lists of boards (about 19k) and fetches each
once:

```bash
python3 discover.py harvest    # merge public board lists into universe.csv
python3 discover.py qualify    # check each board, write discovered.csv
python3 discover.py all
```

A board qualifies when at least one engineering role is open to Canada remotely, at any seniority. `radar.py`
scans `companies.csv` plus `discovered.csv`, applying the same gates. Dead boards and boards with nothing
relevant are rechecked every 30 days (dead ones every 90). A full qualify takes a few minutes.
`--no-discovered` scans only your watchlist. Aggregator boards that post other companies' roles are excluded
(`EXCLUDE` in `discover.py`).

The seed lists are fetched at run time from
[jayraj0975/public-ats-job-feeds](https://github.com/jayraj0975/public-ats-job-feeds) and
[Feashliaa/job-board-aggregator](https://github.com/Feashliaa/job-board-aggregator); nothing from them is
redistributed here. Change the Canada rules in `remote_canada_engineering` to qualify boards for your own region.

`resolve.py` turns `ats=auto` watchlist rows into a real board by guessing common slugs and probing each ATS.
`python3 resolve.py --verify` checks every row.

## What changed, closed and reposted

A role missing from a board's complete feed is marked closed and listed under `Closed since last run` if it was
eligible when last seen. A role that comes back is listed under `Reposted`. Nothing is closed when the board
errored, the feed is capped (SmartRecruiters 100, Workday 500), the feed is empty, or more than half of a
board's roles (of four or more) vanish at once; those boards appear under `Closure checks skipped`.

## Tracking what you applied to

Three ways, combined:

- `status.csv` (`company,status,notes`): `applied`, `interviewing` and `rejected` mark a company as applied;
  `not_applied` and `evaluating` override the next rule.
- `--applied-dir DIR` (or env `JOBRADAR_APPLIED_DIR`): a folder with one subfolder per company, each holding a PDF
  whose name contains `resume`. A company with such a folder counts as applied.
- `contacts.csv` (`company,contact,name,relationship,notes`): shows a warm-path contact next to each role.
  Fill it from your own connections export. Nothing is scraped and nothing is sent to anyone.

`--hide-applied` removes applied companies from the digest. Copy the `*.example.csv` files to see the formats.

## Daily run

```bash
0 8 * * * /absolute/path/to/job-radar/run.sh >> /absolute/path/to/job-radar/radar.log 2>&1
```

`run.sh` refreshes discovery on Mondays, then runs the radar. Extra arguments pass through to `radar.py`.

## Using it with an interview coach

The radar finds and ranks roles; it does not write your resume or prepare you for interviews. See
[docs/coach-integration.md](docs/coach-integration.md) for how it fits with
[interview-coach-skill](https://github.com/noamseg/interview-coach-skill): digest, then JD decode, then a tailored
resume and letter, then the radar stops showing roles you applied to.

## Limits

- Heuristics, not an LLM. Read the gated table: a US-only role with a high score is a candidate for a
  recruiter question, not an automatic skip.
- Compensation parsing is best effort. Salary, remote status and location are extracted from free text and can
  be wrong. Check the original posting.
- Job feeds belong to their providers and can change or disappear. Poll politely (the defaults use 8 workers and a
  short delay), follow each site's terms, and do not run it faster than you need.
- Boards in no public list, and ATSes without a public endpoint, are invisible to discovery.

## Tests

```bash
python3 -m unittest discover -s tests
```

## License

[MIT](LICENSE)
