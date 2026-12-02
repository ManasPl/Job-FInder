"""
Scoring via headless Claude Code, authenticated with Manas's own Claude
Pro/Max subscription (CLAUDE_CODE_OAUTH_TOKEN, from `claude setup-token`
run locally) instead of a metered Anthropic API key.

Chosen deliberately despite two known tradeoffs (see README):
  - The token has no auto-refresh. When it expires, this silently stops
    working until someone runs `claude setup-token` again and updates
    the GitHub secret. If leads dry up for no apparent reason, check
    this first.
  - Unattended scheduled CI use of a personal subscription token is in
    a genuinely unclear spot re: Anthropic's intended usage pattern —
    Manas chose to proceed anyway with that known.

This calls the `claude` CLI directly in headless/print mode (`claude -p`,
prompt piped via stdin), not the `anthropics/claude-code-action` GitHub
Action — simpler to keep in line with the rest of this repo's plain
Python/requests style, no extra Action dependency.

If ANTHROPIC_API_KEY is also set, this (CLAUDE_CODE_OAUTH_TOKEN) takes
priority — see source_jobs.py's main().
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

PROMPT_TEMPLATE = """You are screening job postings for a specific candidate \
profile. For EACH posting below, decide match/no-match and a score, the same \
way a careful human reviewer would: read the real JD text, not just the \
title — job titles and platform-assigned seniority badges are frequently \
wrong (a "Software Engineer II" title can have a real 1-year floor; a \
"Junior" title can secretly require 3+ years). Apply the lower-bound-matters-\
most rule: a posting asking for a range like "1-4 years" is a fine match, \
one asking for a strict "3+ years" is not.

Candidate profile: ~1.75-2 years combined experience (internship + \
full-time), stack centered on Python, Node.js, Java, SQL, Redis, MongoDB, \
Docker, Kubernetes, ETL pipelines, microservices, CI/CD. Role priority: \
Software Engineer > Backend Developer > Python Developer. Location: India \
or fully remote only. Reject outright if disclosed pay is well below \
roughly INR 8-9 LPA (undisclosed pay is NOT a reason to reject). Also flag \
(do not reject solely for this) the "AI-agent-shipping trap": requiring \
demonstrated PRIOR PRODUCTION experience shipping LLM/AI-agent features to \
end users (using AI coding assistants internally is fine, not a flag).

Do not use any tools, do not read or write any files, do not explore the \
repository — you have everything you need below. Respond with ONLY a JSON \
object mapping each posting's "id" to its verdict, no other text, no \
markdown code fences:

{{"<id>": {{"match": true|false, "score": 0-100, "why": "one honest sentence"}}, ...}}

Postings:
{postings_json}
"""


def _extract_json_object(text: str) -> dict:
    text = text.strip()
    # Strip a markdown fence if Claude added one despite instructions not to.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    return json.loads(text)


def claude_verify_batch(postings: list[dict]) -> dict[str, dict]:
    """postings: [{"id", "company", "title", "location", "description"}, ...]
    Returns {id: {"match", "score", "why"}} — only call sites that care
    about a specific id should look it up; absence means "not a match or
    couldn't be verified", treat the same as a reject."""
    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return {}
    if not postings:
        return {}

    compact = [
        {
            "id": p["id"],
            "company": p["company"],
            "title": p["title"],
            "location": p["location"],
            "description": p["description"][:4000],
        }
        for p in postings
    ]
    prompt = PROMPT_TEMPLATE.format(postings_json=json.dumps(compact, indent=2))

    try:
        result = subprocess.run(
            ["claude", "-p"],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except FileNotFoundError:
        print(
            "claude CLI not found in this environment — is it installed? "
            "Falling back to no Claude verification for this run.",
            file=sys.stderr,
        )
        return {}

    if result.returncode != 0:
        print(
            f"claude -p exited {result.returncode}: {result.stderr[:1000]}",
            file=sys.stderr,
        )
        return {}

    try:
        return _extract_json_object(result.stdout)
    except json.JSONDecodeError:
        print(
            f"Could not parse claude -p output as JSON, treating as no "
            f"verified matches this run. Raw output (truncated):\n"
            f"{result.stdout[:1000]}",
            file=sys.stderr,
        )
        return {}
