"""One active exercise per deployment. Keep old attempts for evidence export."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import JSON, Column, Integer, MetaData, String, Table, insert, select, update

from core.company import describe, new_attempt

metadata = MetaData()
current = Table("lab_current", metadata, Column("id", Integer, primary_key=True),
                Column("revision", Integer, nullable=False), Column("state", JSON, nullable=False))
events = Table("lab_events", metadata, Column("id", Integer, primary_key=True),
               Column("attempt", String, index=True), Column("time", String),
               Column("actor", String), Column("message", String))
archives = Table("lab_archives", metadata, Column("attempt", String, primary_key=True),
                 Column("state", JSON), Column("revision", Integer))


def record(db, state, entries):
    db.execute(insert(events), [
        dict(attempt=state["attempt"], time=datetime.now(timezone.utc).isoformat(),
             actor=actor, message=message) for actor, message in entries
    ])


# Keep structured evidence separate from timeline text. Only the file endpoint
# writes successful access observations. A reset starts a new attempt namespace.
accesses = Table("lab_accesses", metadata, Column("id", Integer, primary_key=True),
                 Column("attempt", String, index=True), Column("document", String),
                 Column("status", Integer))


def record_access(db, state, key, name, status):
    db.execute(insert(accesses).values(attempt=state["attempt"], document=key, status=status))
    record(db, state, [("Company", f"Maya · {name} · HTTP {status}")])


def handbook_read(db, state):
    return db.scalar(select(accesses.c.id).where(
        accesses.c.attempt == state["attempt"], accesses.c.document == "handbook",
        accesses.c.status == 200).limit(1)) is not None


def initialize(engine):
    metadata.create_all(engine)
    with engine.begin() as db:
        if db.scalar(select(current.c.id)) is None:
            state, opening = new_attempt("defend")
            db.execute(insert(current).values(id=1, revision=1, state=state))
            record(db, state, opening)


def load(db, attempt=None):
    row = db.execute(select(current.c.revision, current.c.state)).one()
    if not attempt or attempt == row.state["attempt"]:
        return row
    archived = db.execute(select(archives.c.revision, archives.c.state)
                          .where(archives.c.attempt == attempt)).first()
    if archived is None:
        raise HTTPException(404, "Unknown attempt.")
    return archived


def save(db, revision, state, entries):
    result = db.execute(update(current).where(current.c.revision == revision)
                        .values(revision=revision+1, state=state))
    if result.rowcount != 1:
        raise HTTPException(409, "Exercise changed. Refresh and retry.")
    record(db, state, entries)
    return snapshot(db, revision+1, state)


def reset(db, mode, expected):
    revision, old = load(db)
    if expected != revision:
        raise HTTPException(409, "Exercise changed. Refresh and retry.")
    state, opening = new_attempt(mode)
    result = save(db, revision, state, opening)
    db.execute(insert(archives).values(attempt=old["attempt"], revision=revision, state=old))
    record(db, old, [("System", "Attempt archived on reset.")])
    return result


def snapshot(db, revision, state, full=False):
    query = select(events).where(events.c.attempt == state["attempt"]).order_by(events.c.id.desc())
    if not full:
        query = query.limit(50)
    result = describe(state)
    result.update(revision=revision, events=[dict(row) for row in db.execute(query).mappings()])
    if full:
        result.update(history=state["history"], schema_version=1)
    return result
