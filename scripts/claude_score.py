"""
Optional Claude-based scoring step. Only activates when ANTHROPIC_API_KEY
is set — source_jobs.py falls back to pure rules-based scoring without it.

Uses Haiku (cheap, fast) since this is bulk pass/fail classification over
many postings, not open-ended reasoning — same judgment call the
interactive job-search-workflow skill would make, just cheaper per call.
Swap MODEL below if you want a stronger/pricier model instead.
"""
from __future__ import annotations

import json
import os

import requests

MODEL = "claude-haiku-5-5"
API_URL = "https://api.anthropic.com/v1/messages"

SYSTEM_PROMPT = """You are screening a single job posting for a specific \
candidate profile. Read the real JD text, not just the title - job titles \
and platform-assigned seniority badges are frequently wrong (a "Software \
Engineer II" title can have a real 1-year floor; a "Junior" title can \
secretly require 3+ years). Apply the lower-bound-matters-most rule: a \
posting asking for a *range* like "1-4 years" is a fine match, one asking \
for a strict "3+ years" is not.

Candidate profile: ~1.75-2 years combined experience (internship + \
full-time), stack centered on Python, Node.js, Java, SQL, Redis, MongoDB, \
Docker, Kubernetes, ETL pipelines, microservices, CI/CD. Role priority: \
Software Engineer > Backend Developer > Python Developer. Location: India \
or fully remote only. Reject outright if disclosed pay is well below \
roughly INR 8-9 LPA (undisclosed pay is NOT a reason to reject).

Also flag (do not reject solely for this) if the posting shows the \
"AI-agent-shipping trap": requiring demonstrated PRIOR PRODUCTION \
experience shipping LLM/AI-agent features to end users (not just using \
AI coding assistants internally, which is fine).

Respond with ONLY a JSON object, no other text:
{"match": true|false, "score": 0-100, "why": "one honest sentence, \
including any caveat (years stretch, domain mismatch, pay, AI-shipping-trap \
flag, etc.)"}
"""


def claude_verify(company: str, title: str, location: str, description: str) -> dict | None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    user_content = (
        f"Company: {company}\nTitle: {title}\nLocation: {location}\n\n"
        f"Job description:\n{description[:6000]}"
    )

    resp = requests.post(
        API_URL,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": MODEL,
            "max_tokens": 300,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": user_content}],
        },
        timeout=30,
    )
    resp.raise_for_status()
    text = resp.json()["content"][0]["text"].strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Model didn't return clean JSON - treat as "couldn't verify", skip
        # rather than guess.
        return None
