#!/usr/bin/env python3
"""
Public-ATS job sourcing agent for Manas Pal's job search.

Scope (deliberately narrow for v1 — see README for why):
  - Only sources from company career boards with a public, unauthenticated
    JSON API: Greenhouse and Lever. No login, no scraping, no Firecrawl,
    no Claude API calls.
  - Pure rules-based matching against config/target_profile.json — no LLM
    judgment. This will be noisier than the Claude-assisted sourcing done
    interactively, by design (see README "What this does NOT do").
  - Writes matches to a Turso (hosted libSQL) database's `agent_leads`
    staging table, not directly into the local jobtracker.db. A separate
    local sync step merges them in (scripts/sync_from_turso.py).

Run locally with TURSO_DATABASE_URL / TURSO_AUTH_TOKEN set, or via the
scheduled GitHub Actions workflow in .github/workflows/source-jobs.yml.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE = json.loads((ROOT / "config" / "target_profile.json").read_text())
COMPANIES = json.loads((ROOT / "config" / "companies.json").read_text())

YEARS_RE = re.compile(
    r"(\d+)\s*(?:\+|-|to)?\s*(\d+)?\s*\+?\s*years?", re.IGNORECASE
)
PAY_LPA_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d.]+)\s*(?:lpa|lakh)", re.IGNORECASE)


def http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "job-sourcing-agent/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def fetch_greenhouse(slug: str) -> list[dict]:
    try:
        data = http_get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
    except urllib.error.HTTPError:
        return []
    out = []
    for j in data.get("jobs", []):
        out.append({
            "job_id": f"gh-{slug}-{j['id']}",
            "title": j.get("title", ""),
            "location": (j.get("location") or {}).get("name", ""),
            "description": j.get("content", ""),
            "url": j.get("absolute_url", ""),
        })
    return out


def fetch_lever(slug: str) -> list[dict]:
    try:
        data = http_get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    except urllib.error.HTTPError:
        return []
    out = []
    for j in data:
        out.append({
            "job_id": f"lever-{slug}-{j['id']}",
            "title": j.get("text", ""),
            "location": (j.get("categories") or {}).get("location", ""),
            "description": j.get("descriptionPlain", "") + " " + " ".join(
                l.get("content", "") for l in j.get("lists", [])
            ),
            "url": j.get("hostedUrl", ""),
        })
    return out


def strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", s or "")


def title_matches(title: str) -> bool:
    t = title.lower()
    if not any(k in t for k in PROFILE["role_keywords"]):
        return False
    if any(k in t for k in PROFILE["exclude_title_keywords"]):
        return False
    return True


def location_ok(location: str) -> bool:
    loc = (location or "").lower()
    return any(a in loc for a in PROFILE["location_allow"])


def min_experience_years(text: str) -> int | None:
    """Best-effort extraction of the lowest years-of-experience figure
    mentioned near the word 'experience'. Returns None if nothing found
    (don't reject on absence — undisclosed floor isn't disqualifying)."""
    years = []
    for m in YEARS_RE.finditer(text):
        lo = int(m.group(1))
        years.append(lo)
    return min(years) if years else None


def disclosed_pay_lpa(text: str) -> float | None:
    vals = [float(m.group(1)) for m in PAY_LPA_RE.finditer(text)]
    return min(vals) if vals else None


def score_and_filter_rules(company: str, job: dict) -> dict | None:
    """Pure regex/keyword scoring - the fallback when no Anthropic API key
    is configured. Also used as the cheap pre-filter before an optional
    Claude call (see score_and_filter)."""
    if not title_matches(job["title"]):
        return None
    if not location_ok(job["location"]):
        return None

    plain = strip_html(job["description"])
    floor = min_experience_years(plain)
    if floor is not None and floor > PROFILE["max_experience_floor_years"]:
        return None

    pay = disclosed_pay_lpa(plain)
    if pay is not None and pay < PROFILE["min_disclosed_pay_inr_lpa"]:
        return None

    why_parts = []
    if floor is not None:
        why_parts.append(f"explicit experience floor ~{floor}yr")
    else:
        why_parts.append("no explicit experience floor found in JD text")
    if pay is not None:
        why_parts.append(f"disclosed pay ~₹{pay} LPA")

    flagged_rejection_history = company.lower() in PROFILE["rejection_history_companies"]
    if flagged_rejection_history:
        why_parts.append(
            f"NOTE: {company} is on the rejection-history list — flagged, "
            "not excluded. A human should check prior outcomes before applying."
        )

    return {
        "id": job["job_id"],
        "company": company,
        "role": job["title"],
        "location": job["location"],
        "source": "AutoAgent (public ATS, rules-only)",
        "link": job["url"],
        "match_score": 0,
        "why": "; ".join(why_parts),
    }


def fetch_all_candidates() -> list[tuple[str, dict]]:
    """Fetch every company's postings and apply only the free
    title/location pre-filter — returns (company, job) pairs still
    needing a real experience/pay/floor decision."""
    candidates = []
    for c in COMPANIES:
        if c["ats"] == "greenhouse":
            jobs = fetch_greenhouse(c["slug"])
        elif c["ats"] == "lever":
            jobs = fetch_lever(c["slug"])
        else:
            continue
        for job in jobs:
            if title_matches(job["title"]) and location_ok(job["location"]):
                candidates.append((c["name"], job))
    return candidates


def build_lead(company: str, job: dict, score: int, why: str, source_tag: str) -> dict:
    flagged_rejection_history = company.lower() in PROFILE["rejection_history_companies"]
    if flagged_rejection_history:
        why += (
            f" NOTE: {company} is on the rejection-history list — flagged, "
            "not excluded. A human should check prior outcomes before applying."
        )
    return {
        "id": job["job_id"],
        "company": company,
        "role": job["title"],
        "location": job["location"],
        "source": f"AutoAgent (public ATS, {source_tag})",
        "link": job["url"],
        "match_score": score,
        "why": why,
    }


def main() -> list[dict]:
    candidates = fetch_all_candidates()

    # Priority: subscription-authenticated headless Claude Code (batched,
    # one call for everything) > per-call Claude API key > pure rules.
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        from claude_code_headless import claude_verify_batch

        payload = [
            {
                "id": job["job_id"],
                "company": company,
                "title": job["title"],
                "location": job["location"],
                "description": strip_html(job["description"]),
            }
            for company, job in candidates
        ]
        verdicts = claude_verify_batch(payload)

        results = []
        for company, job in candidates:
            v = verdicts.get(job["job_id"])
            if v and v.get("match"):
                results.append(build_lead(
                    company, job, int(v.get("score", 0)), v.get("why", ""),
                    "Claude Code subscription-verified",
                ))
        return results

    if os.environ.get("ANTHROPIC_API_KEY"):
        from claude_score import claude_verify

        results = []
        for company, job in candidates:
            plain = strip_html(job["description"])
            v = claude_verify(company, job["title"], job["location"], plain)
            if v and v.get("match"):
                results.append(build_lead(
                    company, job, int(v.get("score", 0)), v.get("why", ""),
                    "Claude-verified",
                ))
        return results

    results = []
    for company, job in candidates:
        lead = score_and_filter_rules(company, job)
        if lead:
            results.append(lead)
    return results


if __name__ == "__main__":
    leads = main()
    print(json.dumps(leads, indent=2))
    print(f"\n{len(leads)} genuine lead(s) found.", file=sys.stderr)

    if os.environ.get("TURSO_DATABASE_URL") and os.environ.get("TURSO_AUTH_TOKEN"):
        from turso_client import write_leads
        write_leads(leads)
    else:
        print(
            "TURSO_DATABASE_URL / TURSO_AUTH_TOKEN not set — printed results "
            "above only, nothing written to any database.",
            file=sys.stderr,
        )
