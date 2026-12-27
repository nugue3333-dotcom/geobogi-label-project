"""Pilot entitlements. Only the operator can post verified grants. No payment processing."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import time

# One-time trial per account. Bundles are test offers in won, never an instruction to bill.
PACKS = {"printer": (20, 0), "light": (10, 4900), "standard": (50, 19900), "business": (200, 49900)}
TRIAL = 3
TTL = 900


class Refused(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(str(status))


class CreditBook:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        if not self.path.is_absolute():
            raise ValueError("absolute path required")
        self.clock = clock
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS credit_grants(
                ref TEXT PRIMARY KEY, account TEXT NOT NULL, pack TEXT NOT NULL, units INTEGER NOT NULL,
                posted INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS grant_account ON credit_grants(account);
            CREATE TABLE IF NOT EXISTS credit_jobs(
                job TEXT PRIMARY KEY, account TEXT NOT NULL, state TEXT NOT NULL, created INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS job_account ON credit_jobs(account,state);
            CREATE TABLE IF NOT EXISTS credit_arms(
                job TEXT PRIMARY KEY, armed_at INTEGER NOT NULL);
            """)

    @contextmanager
    def transaction(self, account):
        if not re.fullmatch(r"[a-z0-9_-]{1,48}", account):
            raise Refused(400)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = int(self.clock())
            db.execute("UPDATE credit_jobs SET state='expired' WHERE account=? AND state IN ('held','ready') "
                       "AND created<=?", (account, now-TTL))
            db.execute("INSERT OR IGNORE INTO credit_grants VALUES(?,?,'trial',?,?)",
                       ("trial/"+account,account,TRIAL,now))
            yield db, now

    @staticmethod
    def summary(db, account):
        total = db.execute("SELECT SUM(units) FROM credit_grants WHERE account=?", (account,)).fetchone()[0]
        states = dict(db.execute("SELECT state,COUNT(*) FROM credit_jobs WHERE account=? GROUP BY state", (account,)))
        held = sum(states.get(state, 0) for state in ("held", "ready", "armed"))
        spent = states.get("used",0)
        return dict(total=total, held=held, spent=spent, available=total-held-spent)

    def grant(self, account, pack, reference):
        if pack not in PACKS or not re.fullmatch(r"[a-f0-9]{32}", reference):
            raise Refused(400)
        # Only a digest of a stable, opaque fulfillment ID is retained.
        ref = sha256(reference.encode()).hexdigest()
        with self.transaction(account) as (db, now):
            result = db.execute("INSERT OR IGNORE INTO credit_grants VALUES(?,?,?,?,?)",
                                (ref,account,pack,PACKS[pack][0],now))
            if db.execute("SELECT account,pack FROM credit_grants WHERE ref=?", (ref,)).fetchone() != (account,pack):
                raise Refused(409)
            return dict(posted=bool(result.rowcount), **self.summary(db,account))

    def unresolved(self, account):
        """Read-only operator view. Age starts at the first successful arm."""
        if not re.fullmatch(r"[a-z0-9_-]{1,48}", account):
            raise Refused(400)
        with closing(sqlite3.connect(self.path)) as db:
            now = int(self.clock())
            rows = db.execute("""
                SELECT job, armed_at FROM credit_jobs JOIN credit_arms USING(job)
                WHERE account=? AND state='armed' ORDER BY armed_at, job
            """, (account,))
            return [dict(job=job, age_seconds=max(0, now-armed_at)) for job, armed_at in rows]

    def resolve(self, account, job, decision, *, verified=False):
        if verified is not True or decision not in ("commit", "cancel"):
            raise Refused(400)
        return self._act(account, decision, job, armed_only=True)

    def act(self, account, action="balance", job=""):
        return self._act(account, action, job, armed_only=False)

    def _act(self, account, action, job, *, armed_only):
        if action != "balance" and not re.fullmatch(r"[a-f0-9]{32}", job):
            raise Refused(400)
        with self.transaction(account) as (db, now):
            if action == "balance":
                return self.summary(db, account)
            row = db.execute("SELECT state FROM credit_jobs WHERE job=? AND account=?", (job,account)).fetchone()
            if action == "hold":
                if row:
                    raise Refused(409)
                if not self.summary(db,account)["available"]:
                    raise Refused(402)
                try:
                    db.execute("INSERT INTO credit_jobs VALUES(?,?,'held',?)", (job,account,now))
                except sqlite3.IntegrityError:
                    raise Refused(409) from None
                return self.summary(db,account)
            if not row:
                raise Refused(404)
            state = row[0]
            if action == "status":
                return dict(state=state, **self.summary(db,account))
            transitions = {"ready": (("held",), "ready"), "arm": (("ready",), "armed"),
                           "commit": (("ready","armed"), "used"),
                           "cancel": (("held","ready","armed"), "cancelled")}
            if action not in transitions:
                raise Refused(404)
            allowed, target = transitions[action]
            if armed_only:
                # A repeat resolution must refer to a job that actually passed through armed.
                if not db.execute("SELECT 1 FROM credit_arms WHERE job=?", (job,)).fetchone():
                    raise Refused(409)
                allowed = ("armed",)
            if state in allowed:
                if action == "arm":
                    db.execute("INSERT INTO credit_arms VALUES(?,?)", (job, now))
                db.execute("UPDATE credit_jobs SET state=? WHERE job=? AND account=?", (target,job,account))
            elif state != target:
                raise Refused(409)
            return dict(state=target, **self.summary(db,account))


def main():
    parser = argparse.ArgumentParser(description="운영자 전용 시험 이용권 관리", allow_abbrev=False)
    parser.add_argument("action",choices=["balance","grant","unresolved","resolve"])
    parser.add_argument("account")
    parser.add_argument("--pack",choices=PACKS)
    parser.add_argument("--reference",help="주문별로 고정된 익명 32자리 소문자 16진 식별자")
    parser.add_argument("--job", help="미정산 변환 번호")
    parser.add_argument("--decision", choices=["commit","cancel"])
    parser.add_argument("--verified",action="store_true")
    args = parser.parse_args()
    env = os.environ
    try:
        if env.get("CL_CREDITS") != "pilot" or args.account not in json.loads(env["CL_RELAY_CLIENTS"]).values():
            raise ValueError
        if not Path(env["CL_RELAY_DB"]).is_file():
            raise ValueError
        book = CreditBook(env["CL_RELAY_DB"])
        if args.action == "grant":
            if not (args.verified and args.pack and args.reference):
                raise ValueError
            result = book.grant(args.account,args.pack,args.reference)
        elif args.action == "unresolved":
            result = book.unresolved(args.account)
        elif args.action == "resolve":
            result = book.resolve(args.account, args.job or "", args.decision, verified=args.verified)
        else:
            result = book.act(args.account)
    except (ValueError,KeyError,AttributeError,Refused,sqlite3.Error):
        parser.error("시험 설정, 등록 계정, 구매·적용 확인, 변환 번호와 정산 상태를 확인하세요.")
    print(json.dumps(result,sort_keys=True))


if __name__ == "__main__":
    main()
