"""
Minimal Turso (hosted libSQL) client using only the stdlib + requests,
talking to Turso's HTTP pipeline API directly rather than depending on an
unverified third-party SDK version. See:
https://docs.turso.tech/sdk/http/reference

Expects TURSO_DATABASE_URL (either "libsql://<db>.turso.io" or the
equivalent "https://<db>.turso.io" form — both are normalized here) and
TURSO_AUTH_TOKEN in the environment.
"""
from __future__ import annotations

import os
import requests

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS agent_leads (
  id            TEXT PRIMARY KEY,
  company       TEXT NOT NULL,
  role          TEXT,
  location      TEXT,
  source        TEXT,
  link          TEXT,
  why           TEXT,
  match_score   INTEGER DEFAULT 0,
  found_at      TEXT DEFAULT (datetime('now')),
  synced        INTEGER DEFAULT 0
)
"""


def _base_url() -> str:
    url = os.environ["TURSO_DATABASE_URL"]
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    return url.rstrip("/")


def _execute(statements: list[tuple[str, list]]) -> dict:
    token = os.environ["TURSO_AUTH_TOKEN"]
    body = {
        "requests": [
            {"type": "execute", "stmt": {"sql": sql, "args": [
                {"type": "text", "value": str(a)} if not isinstance(a, int) else
                {"type": "integer", "value": str(a)}
                for a in args
            ]}}
            for sql, args in statements
        ] + [{"type": "close"}]
    }
    resp = requests.post(
        f"{_base_url()}/v2/pipeline",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=body,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def write_leads(leads: list[dict]) -> None:
    _execute([(CREATE_TABLE_SQL, [])])
    for lead in leads:
        _execute([(
            """INSERT OR IGNORE INTO agent_leads
               (id, company, role, location, source, link, why, match_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [lead["id"], lead["company"], lead["role"], lead["location"],
             lead["source"], lead["link"], lead["why"], lead.get("match_score", 0)],
        )])
    print(f"Wrote {len(leads)} lead(s) to agent_leads (duplicates ignored by id).")
