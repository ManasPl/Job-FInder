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
- **Claude scoring is wired in (`scripts/claude_score.py`), active once
  `ANTHROPIC_API_KEY` is set as a secret.** A cheap title/location
  pre-filter still runs first (free, cuts API volume); postings that
  pass get their real JD text sent to Claude (Haiku — cheap, fast, this
  is bulk pass/fail classification not deep reasoning) for the same
  "badge says junior, JD body says 3+ years" judgment the interactive
  skill applies. Without the key, it falls back to the pure
  keyword/regex scoring (`score_and_filter_rules`), which is noticeably
  dumber — set the key up when you're ready, see "Setup" below.
  **Important: the API key is just text-in/text-out to the Claude
  model — it has no browser and no access to anything you're logged
  into. It does not change the fact that Hirist/Wellfound/Instahyre/
  LinkedIn/Cutshort/Shine need your real session, which this repo still
  does not and should not try to fake.**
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
2. **Add GitHub repo secrets** (Settings → Secrets and variables →
   Actions):
   - `TURSO_DATABASE_URL`
   - `TURSO_AUTH_TOKEN`
   - `ANTHROPIC_API_KEY` (optional — create at console.anthropic.com →
     Settings → API Keys, after adding a payment method under Billing.
     Set a monthly spend limit there too since this runs unattended.
     Without this secret, scoring silently falls back to rules-only.)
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

## Tuning Claude scoring

`scripts/claude_score.py` holds the system prompt and model choice
(`MODEL = "claude-haiku-5-5"`). If you want a stronger model for more
nuanced calls, or want to adjust what counts as a match (pay floor,
rejection-history list, AI-shipping-trap wording), edit the prompt there
and/or `config/target_profile.json` — both are read fresh on every run,
no code changes needed for profile tweaks.
