"""Local recovery for credit decisions only. Never journal pictures, tokens or results."""
from contextlib import closing, contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3

from .ai_gemini import GeminiUnavailable


class Outbox:
    def __init__(self, folder, session):
        self.path = Path(folder) / "ai-recovery.sqlite3"
        self.scope = sha256((session.host + "\0" + session.token).encode()).hexdigest()

    @contextmanager
    def connect(self):
        try:
            with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS decisions (
                    scope TEXT NOT NULL, job TEXT NOT NULL, action TEXT NOT NULL
                    CHECK(action IN ('review','commit','cancel')), PRIMARY KEY(scope,job))""")
                yield db
        except sqlite3.Error:
            raise GeminiUnavailable("이용권 복구 기록을 저장하거나 읽지 못했습니다. 저장 공간과 폴더 권한을 확인하세요.") from None

    def stage(self, job):
        # A crash between the editor mutation and recording its outcome needs human review.
        with self.connect() as db:
            db.execute("INSERT INTO decisions VALUES(?,?,'review')", (self.scope, job))

    def decide(self, job, applied):
        action = "commit" if applied else "cancel"
        with self.connect() as db:
            changed = db.execute("UPDATE decisions SET action=? WHERE scope=? AND job=? AND action='review'",
                                 (action, self.scope, job))
            if changed.rowcount != 1:
                raise GeminiUnavailable("적용 결과를 기록하지 못했습니다. 운영자 확인이 필요합니다.")

    def forget(self, job, action):
        with self.connect() as db:
            db.execute("DELETE FROM decisions WHERE scope=? AND job=? AND action=?", (self.scope, job, action))

    def pending(self):
        with self.connect() as db:
            return db.execute("SELECT job,action FROM decisions WHERE scope=? ORDER BY rowid", (self.scope,)).fetchall()


def settle(folder, session, action):
    """Only remove the matching decision after a validated acknowledgement."""
    result = session.credits(action)
    Outbox(folder, session).forget(session.job, action)
    return result


def reconcile(folder, session):
    box = Outbox(folder, session)
    # Never infer success from elapsed time, local template contents or balance changes.
    for job, action in box.pending():
        client = replace(session, job=job)
        try:
            status = client.credits("status")["state"]
        except GeminiUnavailable:
            # An inaccessible old job must not prevent other valid jobs from settling.
            continue
        if status in ("cancelled", "expired", "used"):
            box.forget(job, action)
        elif action == "cancel" or (action == "commit" and status == "armed"):
            try:
                settle(folder, client, action)
            except GeminiUnavailable:
                continue
    result = session.credits()
    remaining = box.pending()
    result["pending"] = len(remaining)
    if remaining:
        result["pending_job"] = remaining[0][0]
    return result
