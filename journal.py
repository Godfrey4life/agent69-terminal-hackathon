"""Persistent evidence watchlist and transition alerts for the local edition."""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal


def record(path, snapshot):
    instant = snapshot["observed_at"]
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("""
          CREATE TABLE IF NOT EXISTS watchlist(pool TEXT PRIMARY KEY, mint TEXT NOT NULL, observed INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS inbox(pool TEXT NOT NULL, observed INTEGER NOT NULL, kind TEXT NOT NULL,
                                           PRIMARY KEY(pool,observed,kind));
          CREATE TABLE IF NOT EXISTS model_decisions(pool TEXT NOT NULL, observed INTEGER NOT NULL,
                                                     body TEXT NOT NULL, PRIMARY KEY(pool,observed));
          CREATE TABLE IF NOT EXISTS journal_cursor(id INTEGER PRIMARY KEY, observed INTEGER NOT NULL);
          INSERT OR IGNORE INTO journal_cursor VALUES(1,0);
        """)
        db.execute("BEGIN IMMEDIATE")
        if instant > db.execute("SELECT observed FROM journal_cursor WHERE id=1").fetchone()[0]:
            for row in snapshot["pools"]:
                pool, mint = row["pool"], row["evidence"]
                qualifies = (mint["status"]=="verified" and mint["mintAuthority"] is None
                             and mint["freezeAuthority"] is None and Decimal(row["liquidity"] or 0)>=25000
                             and Decimal(row["volume_24h"] or 0)>=10000)
                previous = db.execute("SELECT mint FROM watchlist WHERE pool=?",(pool,)).fetchone()
                if qualifies:
                    db.execute("INSERT OR REPLACE INTO watchlist VALUES(?,?,?)",(pool,row["mint"],instant))
                    if previous is None or previous["mint"]!=row["mint"]:
                        db.execute("INSERT INTO inbox VALUES(?,?,?)",(pool,instant,"watchlist_added"))
                elif previous and mint["status"]=="verified":
                    db.execute("DELETE FROM watchlist WHERE pool=?",(pool,))
                    db.execute("INSERT INTO inbox VALUES(?,?,?)",(pool,instant,"watchlist_removed"))
            expired = db.execute("SELECT pool FROM watchlist WHERE observed<?",(instant-86400,)).fetchall()
            db.executemany("INSERT INTO inbox VALUES(?,?,?)",
                           ((row["pool"],instant,"evidence_expired") for row in expired))
            db.execute("DELETE FROM watchlist WHERE observed<?",(instant-86400,))
            review = snapshot.get("research") or {}
            if review.get("status")=="available":
                db.execute("INSERT OR IGNORE INTO model_decisions VALUES(?,?,?)",
                           (review["pool"],review["observed_at"],json.dumps(review)))
            db.execute("UPDATE journal_cursor SET observed=? WHERE id=1",(instant,))
            db.execute("DELETE FROM inbox WHERE observed<?",(instant-30*86400,))
            db.execute("DELETE FROM model_decisions WHERE observed<?",(instant-30*86400,))
        return {
            "watchlist":[dict(row) for row in db.execute("SELECT * FROM watchlist ORDER BY observed DESC,pool LIMIT 50")],
            "alerts":[dict(row) for row in db.execute("SELECT * FROM inbox ORDER BY observed DESC,pool LIMIT 20")],
            "decisions":[json.loads(row[0]) for row in db.execute(
                "SELECT body FROM model_decisions ORDER BY observed DESC,pool LIMIT 10")],
        }
