"""Local paper ledger for exact-pool snapshots."""

import sqlite3
from contextlib import closing
from decimal import Decimal

FEE = Decimal(".003")
IMPACT = Decimal(".002")
NOTIONAL = Decimal(25)


def evaluate(db_path, snapshot):
    instant = snapshot["observed_at"]
    with closing(sqlite3.connect(db_path)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("""
          CREATE TABLE IF NOT EXISTS paper_cash(id INTEGER PRIMARY KEY, balance TEXT NOT NULL, last_sample INTEGER NOT NULL);
          INSERT OR IGNORE INTO paper_cash VALUES(1,'1000',0);
          CREATE TABLE IF NOT EXISTS paper_positions(
            id INTEGER PRIMARY KEY, pool TEXT NOT NULL, mint TEXT NOT NULL, entered INTEGER NOT NULL,
            exit_time INTEGER, quantity TEXT NOT NULL, entry TEXT NOT NULL, mark TEXT NOT NULL, pnl TEXT
          );
        """)
        db.execute("BEGIN IMMEDIATE")
        account = db.execute("SELECT balance,last_sample FROM paper_cash WHERE id=1").fetchone()
        balance = Decimal(account["balance"])
        if instant > account["last_sample"]:
            for item in snapshot["pools"]:
                price = Decimal(item.get("price") or 0)
                if price <= 0:
                    continue
                old = db.execute("SELECT * FROM paper_positions WHERE pool=? AND mint=? AND exit_time IS NULL",
                                 (item["pool"],item["mint"])).fetchone()
                if old:
                    quantity, entry = Decimal(old["quantity"]), Decimal(old["entry"])
                    if price <= entry*Decimal(".95") or price >= entry*Decimal("1.10"):
                        proceeds = quantity*price*(1-IMPACT)*(1-FEE)
                        balance += proceeds
                        db.execute("UPDATE paper_positions SET exit_time=?,mark=?,pnl=? WHERE id=?",
                                   (instant,str(price),str(proceeds-quantity*entry*(1+FEE)),old["id"]))
                    else:
                        db.execute("UPDATE paper_positions SET mark=? WHERE id=?",(str(price),old["id"]))
                    continue
                mint = item["evidence"]
                if (mint["status"]!="verified" or mint["mintAuthority"] or mint["freezeAuthority"]
                        or Decimal(item["liquidity"] or 0)<25000 or Decimal(item["volume_24h"] or 0)<10000
                        or balance<NOTIONAL*(1+FEE)
                        or db.execute("SELECT COUNT(*) FROM paper_positions WHERE exit_time IS NULL").fetchone()[0]>=4):
                    continue
                entry = price*(1+IMPACT)
                balance -= NOTIONAL*(1+FEE)
                db.execute("INSERT INTO paper_positions(pool,mint,entered,quantity,entry,mark) VALUES(?,?,?,?,?,?)",
                           (item["pool"],item["mint"],instant,str(NOTIONAL/entry),str(entry),str(price)))
            db.execute("UPDATE paper_cash SET balance=?,last_sample=? WHERE id=1",(str(balance),instant))
        records = db.execute("SELECT pool,entered,exit_time,entry,mark,pnl FROM paper_positions ORDER BY id DESC LIMIT 30")
        return {"cash":str(balance),"positions":[dict(row) for row in records]}
