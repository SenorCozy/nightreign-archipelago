"""Recovery journal for additive AP rewards. The DLL remembers calls until the game exits."""
import hashlib
import json
import sqlite3
from contextlib import closing


def scope(seed, team, slot):
    encoded = json.dumps([seed, team, slot], separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


KINDS = {"murk": "murk_applied", "earth": "se_sigils_applied", "sigil": "sigils_applied"}


class Journal:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "currency.sqlite3"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS credits (
                owner TEXT, kind TEXT, paid INTEGER NOT NULL, session TEXT, amount INTEGER,
                PRIMARY KEY(owner,kind))""")

    def prepare(self, owner, kind, legacy_paid, total, session, amount):
        """Commit intent before contacting the DLL. Preserve any unresolved operation verbatim."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO credits VALUES (?,?,?,NULL,NULL)", (owner, kind, legacy_paid))
            paid, pending, value = db.execute(
                "SELECT paid,session,amount FROM credits WHERE owner=? AND kind=?", (owner, kind)).fetchone()
            if paid >= total:
                return paid, None, None
            if pending is None:
                db.execute("UPDATE credits SET session=?,amount=? WHERE owner=? AND kind=?",
                           (session, amount, owner, kind))
                return paid, session, amount
            return paid, pending, value

    def finish(self, owner, kind, paid, session, credited):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("""UPDATE credits SET paid=paid+?,session=NULL,amount=NULL
                                 WHERE owner=? AND kind=? AND paid=? AND session=?""",
                              (int(credited), owner, kind, paid, session)).rowcount == 1

    def pending(self, owner):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""SELECT kind,paid,session,amount FROM credits
                                 WHERE owner=? AND session IS NOT NULL ORDER BY kind""", (owner,)).fetchall()

    def resume(self, owner, kind, paid):
        """Co-op /coop resume (a save copied from another PC): mark receipts 1..paid as already in the save. Only raises
        the count, and never while an operation is unresolved. Returns the count now recorded."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO credits VALUES (?,?,0,NULL,NULL)", (owner, kind))
            db.execute("UPDATE credits SET paid=MAX(paid,?) WHERE owner=? AND kind=? AND session IS NULL",
                       (int(paid), owner, kind))
            return db.execute("SELECT paid FROM credits WHERE owner=? AND kind=?", (owner, kind)).fetchone()[0]


async def deliver(journal, dll, owner, runtime, kind, amount, total, legacy_paid):
    """Return confirmed count and an actionable message for an ambiguous previous-process grant."""
    while True:
        paid, pending, value = journal.prepare(owner, kind, legacy_paid, total, runtime, amount)
        if pending is None:
            return paid, None
        if pending != runtime:
            return paid, (f"Unconfirmed {kind} receipt {paid + 1} (+{value}) from a previous game. "
                          "Use /receipts to review it.")
        # Zero-value caches still count towards receipt ordinals.
        if value:
            raw = await dll(f"/apcredit?scope={owner}&session={runtime}&kind={kind}&index={paid + 1}&amount={value}")
            try:
                result = json.loads(raw or "null")
            except ValueError:
                result = None
            if result == {"credited": False}:
                journal.finish(owner, kind, paid, pending, False)
                return paid, None
            if result != {"credited": True}:
                return paid, None  # request or acknowledgement lost, same operation will be retried
        journal.finish(owner, kind, paid, pending, True)
