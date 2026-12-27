"""Operator-side estimates for standard Gemini 3.1 Flash-Lite (image/text). No payload storage."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re
import sqlite3

KST = timezone(timedelta(hours=9))
MODEL = "gemini-3.1-flash-lite"
# USD per billion tokens == nanodollars per token. Standard tier, no batch, cache storage or tools.
# https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite
NANO = 1_000_000_000
RATE = "3.1-flash-lite-standard-20261227"


def money(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,9})?", value):
        raise ValueError("positive USD amount required")
    number = int(Decimal(value)*NANO)
    if number < 1:
        raise ValueError("positive USD amount required")
    return number


def dollars(value):
    return f"{value // NANO}.{value % NANO:09d}"


def estimate(counts):
    if not isinstance(counts, dict):
        return None
    prompt = counts.get("promptTokenCount")
    output = counts.get("candidatesTokenCount")
    thought = counts.get("thoughtsTokenCount", 0)
    cached = counts.get("cachedContentTokenCount", 0)
    total = counts.get("totalTokenCount")
    tools = counts.get("toolUsePromptTokenCount", 0)
    if any(type(x) is not int or not 0 <= x <= 100_000_000
           for x in (prompt, output, thought, cached, total, tools)):
        return None
    if tools or not prompt or cached > prompt or total != prompt+output+thought:
        return None
    amount = (prompt-cached)*250 + cached*25 + (output+thought)*1500
    return prompt, cached, output, thought, amount


class Meter:
    def __init__(self, db, daily, monthly, total, *, budget=None, hold="0.05"):
        if any(type(n) is not int or not 1 <= n <= 10_000_000 for n in (daily, monthly, total)):
            raise ValueError("positive call limits required")
        self.db = Path(db)
        if not self.db.is_absolute():
            raise ValueError("absolute database path required")
        self.limits = daily, monthly, total
        self.budget = money(budget) if budget is not None else None
        self.hold = money(hold)
        if self.hold > NANO or (self.budget is not None and self.hold > self.budget):
            raise ValueError("invalid per-request hold")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS usage (account TEXT, period TEXT, calls INTEGER NOT NULL,"
                        " PRIMARY KEY(account, period))")
            con.execute("""CREATE TABLE IF NOT EXISTS charges (
                ticket INTEGER PRIMARY KEY AUTOINCREMENT, month TEXT NOT NULL, account TEXT NOT NULL,
                rate TEXT NOT NULL, state TEXT NOT NULL, hold INTEGER NOT NULL,
                prompt INTEGER, cached INTEGER, output INTEGER, thought INTEGER, amount INTEGER)""")
            con.execute("CREATE INDEX IF NOT EXISTS charges_month ON charges(month,account)")

    def reserve(self, account, at=None):
        day = (at or datetime.now(KST)).astimezone(KST).date().isoformat()
        month = day[:7]
        keys = ((account, day), (account, month), ("*", month))
        with closing(sqlite3.connect(self.db, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            for key, limit in zip(keys, self.limits):
                row = con.execute("SELECT calls FROM usage WHERE account=? AND period=?", key).fetchone()
                if row and row[0] >= limit:
                    return False
            if self.budget is not None:
                summary = self._summary(con, month, "*")
                if summary["held"]+summary["estimated"]+self.hold > self.budget:
                    return False
            con.executemany("INSERT INTO usage VALUES(?,?,1) ON CONFLICT(account,period) "
                            "DO UPDATE SET calls=calls+1", keys)
            return con.execute("INSERT INTO charges(month,account,rate,state,hold) VALUES(?,?,?,'pending',?)",
                               (month, account, RATE, self.hold)).lastrowid

    def settle(self, ticket, counts, success):
        values = estimate(counts) or (None,)*5
        with closing(sqlite3.connect(self.db, timeout=5)) as con, con:
            result = con.execute("UPDATE charges SET state=?,prompt=?,cached=?,output=?,thought=?,amount=? "
                                 "WHERE ticket=? AND state='pending'",
                                 ("ok" if success else "error", *values, ticket))
            if result.rowcount != 1:
                raise ValueError("invalid or already finalized request")

    def _summary(self, con, month, account):
        row = con.execute("SELECT calls FROM usage WHERE account=? AND period=?", (account,month)).fetchone()
        calls = row[0] if row else 0
        sql = """SELECT COUNT(*), SUM(state='ok'), SUM(state='error'), SUM(state='pending'),
            COUNT(amount), SUM(prompt), SUM(cached), SUM(output), SUM(thought), SUM(amount),
            SUM(CASE WHEN amount IS NULL THEN hold ELSE 0 END) FROM charges WHERE month=?"""
        params = [month]
        if account != "*":
            sql += " AND account=?"
            params.append(account)
        fields = "tracked ok error pending measured prompt cached output thought estimated held".split()
        stats = dict(zip(fields,(n or 0 for n in con.execute(sql, params).fetchone())))
        # R5.9 has counts but no cost records. Reserve conservatively for each unmeasured prior call.
        if stats["tracked"] > calls:
            raise ValueError("accounting data mismatch")
        legacy = calls-stats["tracked"]
        stats["held"] += legacy*self.hold
        return dict(stats, calls=calls, legacy=legacy, unknown=calls-stats["measured"])

    def report(self, month=None, account="*"):
        month = month or datetime.now(KST).strftime("%Y-%m")
        if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
            raise ValueError("invalid month")
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN")
            stats = self._summary(con, month, account)
            total = stats if account == "*" else self._summary(con, month, "*")
            available = max(0,self.budget-total["estimated"]-total["held"]) if self.budget else None
            return dict(month_kst=month, model=MODEL,
                        estimate_usd=dollars(stats.pop("estimated")), reserved_usd=dollars(stats.pop("held")),
                        global_available_usd=dollars(available) if available is not None else None, **stats)
