#!/usr/bin/env python3
"""
Run this LOCALLY (not in GitHub Actions) to pull new rows the cloud agent
found in Turso's `agent_leads` staging table into your real jobtracker.db
`leads` table, then mark them synced so they aren't pulled twice.

Usage:
  TURSO_DATABASE_URL=... TURSO_AUTH_TOKEN=... \\
    python3 scripts/sync_from_turso.py /path/to/jobtracker.db
"""
from __future__ import annotations

import os
import sqlite3
import sys

import requests

from turso_client import _base_url, _execute  # noqa: reuse the same helpers


def fetch_unsynced() -> list[dict]:
    result = _execute([("SELECT id, company, role, location, source, link, why, match_score FROM agent_leads WHERE synced = 0", [])])
    rows = result["results"][0]["response"]["result"]["rows"]
    cols = ["id", "company", "role", "location", "source", "link", "why", "match_score"]
    return [dict(zip(cols, [c.get("value") for c in row])) for row in rows]


def mark_synced(ids: list[str]) -> None:
    for i in ids:
        _execute([("UPDATE agent_leads SET synced = 1 WHERE id = ?", [i])])


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    db_path = sys.argv[1]

    leads = fetch_unsynced()
    if not leads:
        print("Nothing new to sync.")
        return

    conn = sqlite3.connect(db_path)
    inserted = 0
    for lead in leads:
        cur = conn.execute(
            "SELECT 1 FROM leads WHERE id = ?", (lead["id"],)
        )
        if cur.fetchone():
            continue
        conn.execute(
            """INSERT INTO leads (id, company, role, location, source, link, why, match_score, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new')""",
            (lead["id"], lead["company"], lead["role"], lead["location"],
             lead["source"], lead["link"], lead["why"], lead.get("match_score") or 0),
        )
        inserted += 1
    conn.commit()
    conn.close()

    mark_synced([l["id"] for l in leads])
    print(f"Synced {inserted} new lead(s) into {db_path} ({len(leads) - inserted} already present).")


if __name__ == "__main__":
    main()
