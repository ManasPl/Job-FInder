# Job-FInder — automated job sourcing agent (v1)

This is the GitHub-hosted half of Manas's job search automation. The
rest of the pipeline (Gmail reconciliation, referral-network checks,
LinkedIn/Wellfound/etc. sourcing, scoring, apply decisions) runs
interactively through Claude Code against `jobtracker.db` — see that
project's `job-search-workflow` skill. This repo does **not** replace
that; it covers the one slice that's safely automatable unattended.

## What this does

A scheduled GitHub Actions workflow (`.github/workflows/source-jobs.yml`,
every 6 hours) runs `scripts/source_jobs.py`, which:

1. Queries a list of companies' **public Greenhouse/Lever job board
   APIs** (`config/companies.json`) — no login, no scraping, no
   Firecrawl, no browser.
2. Filters postings with plain rules against
   `config/target_profile.json` — title keywords, an experience-floor
   regex, India/remote location, a disclosed-pay floor. No LLM judgment.
3. Writes genuine matches into a hosted Turso (libSQL) database's
   `agent_leads` table.

A second script, `scripts/sync_from_turso.py`, run **locally** (not in
CI), pulls new rows out of `agent_leads` into the real `jobtracker.db`
`leads` table that the interactive workflow and dashboard already use.

## What this deliberately does NOT do (and why)

This was scoped down hard from "automate the whole job search," based on
what actually makes each channel unsafe or infeasible to run unattended:

- **No Hirist, Wellfound, Instahyre, LinkedIn, Cutshort, or Shine.com
  sourcing.** These need Manas's real logged-in browser session. A
  GitHub Actions runner has no access to that, and exporting his real
  session cookies into CI secrets to fake it would be a real
  account-risk (several of these platforms already show active
  bot-detection) — not something this repo should do. Hirist, Instahyre,
  and Shine are also now permanently disqualified by Manas's own
  decision (2026-12-02), independent of the automation question.
- **No Claude/LLM scoring yet.** Manas doesn't have an Anthropic API key
  set up yet. The matching here is pure keyword/regex, which is
  noticeably dumber than the interactive Claude-assisted sourcing — it
  will miss "badge says junior, JD body says 3+ years" traps and won't
  write a nuanced `why`. Swap in a real scoring step once an API key
  exists (see "Adding Claude scoring" below) — the filter functions in
  `source_jobs.py` are written to be easy to replace, not clever.
- **No Gmail reconciliation.** Needs OAuth (client id/secret + a
  refresh token) set up as secrets — real but out of scope for v1.
- **No referral-network career-page checks beyond the public-ATS
  slice.** Most of Manas's 34 referral contacts' companies have plain
  marketing career pages with no public API — scraping those reliably
  without login and without an LLM to parse messy HTML is brittle
  per-site work, not a good v1 investment. `Matillion` (on Lever) is
  the one referral company already in `config/companies.json` as a
  proof it's wired correctly; add more referral companies here only as
  you confirm they're on Greenhouse/Lever/Ashby.

## Setup Manas still needs to do (I can't do these for you)

1. **Create a Turso database** (free tier is fine): https://turso.tech
   → `turso db create job-finder` → `turso db show job-finder --url`
   and `turso db tokens create job-finder` to get the two values below.
2. **Add two GitHub repo secrets** (Settings → Secrets and variables →
   Actions):
   - `TURSO_DATABASE_URL`
   - `TURSO_AUTH_TOKEN`
3. **Decide how your local machine reads the same data.** For now, run
   `sync_from_turso.py` locally whenever you want fresh agent leads
   pulled into `jobtracker.db` (it's idempotent — safe to run anytime).
   If you'd rather the dashboard read Turso directly instead of
   `jobtracker.db`, that's a bigger migration (moving the live DB off
   local SQLite entirely) — say so explicitly before anyone does that,
   since it changes how the whole interactive workflow reads/writes too.

## Adding more companies

Add an entry to `config/companies.json`:
```json
{ "name": "Example Co", "ats": "greenhouse", "slug": "examplecoslug" }
```
Find the slug by testing
`https://boards-api.greenhouse.io/v1/boards/<slug>/jobs` (Greenhouse) or
`https://api.lever.co/v0/postings/<slug>?mode=json` (Lever) directly —
a wrong guess just 404s, it's safe to try.

## Adding Claude scoring (once an API key exists)

Replace the rules-based `score_and_filter()` in `source_jobs.py` with a
call to the Anthropic Messages API per posting (model + API key as a
`ANTHROPIC_API_KEY` secret), passing the JD text and
`config/target_profile.json`, asking for a score + one-sentence `why` —
same shape the interactive skill already produces. This is a real
upgrade, not a rewrite; keep the public-ATS fetch layer as-is.
