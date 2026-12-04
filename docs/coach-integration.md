# Using job-radar with interview-coach-skill

[interview-coach-skill](https://github.com/noamseg/interview-coach-skill) is a coaching skill for an AI coding
assistant: it decodes job descriptions, tailors resumes and cover letters, preps and debriefs interviews, and
keeps a `coaching_state.md` between sessions. job-radar does the step before all of that: finding and ranking the
roles worth that effort. The two share no code; they share a folder convention and a human in the loop.

```
job-radar              interview coach                 job-radar
digest.md  ---->  decode <JD link>  ---->  resume / cover  ---->  PDFs in <applied-dir>/<Company>/
(ranked roles)    (fit, gaps, verdict)     (JD-targeted)           (radar stops listing that company)
```

## The loop

1. **Find.** Run `python3 radar.py --all --hide-applied --limit 500 --out unapplied.md`. Each role shows its score,
   the themes it matched, the gaps, and an open link.
2. **Decide.** Paste the link or the JD into the coach and run `decode`. It gives a fit verdict and the gaps worth
   knowing before you spend an evening on materials. Gaps the radar printed (`Gap:`) are a good prompt for that
   conversation.
3. **Build.** Run `resume` and `cover` for the role. If your coach writes per-company output, for example
   `materials/resume/out/<Company>/Resume.pdf`, point the radar at that folder:

   ```bash
   export JOBRADAR_APPLIED_DIR=~/projects/interview-coach-skill/materials/resume/out
   python3 radar.py --hide-applied
   ```

   A company folder containing a PDF whose name includes `resume` now counts as applied.
4. **Correct the guess.** A folder only means "materials exist", not "submitted". Record the truth in `status.csv`:
   `applied`, `interviewing` or `rejected` hide the company; `not_applied` or `evaluating` show it even when a
   resume exists (for example a resume built only to evaluate a role).
5. **Repeat.** `Closed since last run` tells you when a role you cared about disappeared, and `Reposted` when it
   came back.

## Keeping the two consistent

- Put your search constraints in `preferences.py` once and keep the coach's profile (target role, seniority,
  location, compensation floor) in agreement. If the coach says "no Go requirement" and the radar does not, you
  will see roles the coach then talks you out of.
- When the coach teaches you a new dealbreaker ("expert-level Postgres rules me out"), add it to
  `preferences.py` as a hard-skill gate so the radar stops surfacing it.
- The radar never reads `coaching_state.md`, and the coach never needs the radar. Either works alone.

## What stays private

`companies.csv`, `contacts.csv`, `status.csv`, `discovered.csv`, `seen.json` and the digests describe your search
and other people. They are gitignored here; keep them out of any repository you publish, and treat a contacts
file as other people's personal data.
