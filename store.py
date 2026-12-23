"""SQLite locally, Postgres when DATABASE_URL is set. Lists read small columns, not whole chats."""
import os
import time

from sqlalchemy import (JSON, Boolean, Column, Float, Integer, MetaData, String, Table,
                        create_engine, delete, func, insert, select, text)

url = os.getenv("DATABASE_URL", "sqlite:///app.db").replace("postgresql://", "postgresql+psycopg://")
db = create_engine(url, pool_pre_ping=True)
meta = MetaData()
chats = Table("chats", meta, Column("id", String, primary_key=True), Column("data", JSON),
              Column("brand", String), Column("reason", String), Column("status", String),
              Column("handler", String), Column("lang", String), Column("phone", String),
              Column("eval", Boolean), Column("created", Float), Column("resolved_at", Float),
              Column("rescued", Boolean), Column("next_due", Float, index=True))
events = Table("timeline", meta, Column("id", Integer, primary_key=True), Column("conv_id", String, index=True),
               Column("at", Float), Column("type", String), Column("actor", String), Column("detail", String))
meta.create_all(db)
if db.dialect.name == "postgresql":  # Supabase: block its public REST API from reading these tables
    with db.begin() as c:
        for table in meta.tables:
            c.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))


def save(cid, d, next_due):
    state = d["conv"]["state"]
    row = dict(id=cid, data=d, brand=d["brand"], reason=d["reason"], handler=d["handler"],
               status="needs_human" if d["needs_human"] and state != "stopped" else state,
               lang=d["conv"]["lang"], phone=d["phone"], eval=d["eval"], created=d["created"],
               resolved_at=d["resolved_at"], next_due=next_due,
               rescued=bool(d["resolved_at"] and d["actions"] and d["actions"][-1] != "rto"))
    with db.begin() as c:
        c.execute(delete(chats).where(chats.c.id == cid))
        c.execute(insert(chats).values(**row))


def load(cid):
    with db.connect() as c:
        return c.execute(select(chats.c.data).where(chats.c.id == cid)).scalar()


def summaries(limit):
    cols = [col for col in chats.c if col.name not in ("data", "phone", "next_due")]
    with db.connect() as c:
        query = select(*cols).order_by(chats.c.created.desc()).limit(limit)
        return [dict(r._mapping) for r in c.execute(query)]


def metrics():
    """Counted inside the database, over every chat."""
    with db.connect() as c:
        total, resolved, seconds = c.execute(select(
            func.count(), func.count(chats.c.resolved_at),
            func.avg(chats.c.resolved_at - chats.c.created))).one()
        rescued = c.execute(select(func.count()).where(chats.c.rescued.is_(True))).scalar()
        cost = sum(float(v) for v in c.execute(select(events.c.detail).where(events.c.type == "LLM_USED")).scalars())
    return {"llm_rupees_per_rescue": round(cost / rescued, 3) if rescued else 0, "contacted": total, "resolved": resolved,
            "rescued_pct": round(100 * rescued / total, 1) if total else 0,
            "avg_minutes_to_resolve": round(float(seconds or 0) / 60, 1)}


def ids():
    with db.connect() as c:
        return set(c.execute(select(chats.c.id)).scalars())


def due(now):
    with db.connect() as c:
        return c.execute(select(chats.c.id).where(chats.c.next_due <= now)).scalars().all()


def stopped_phones():
    with db.connect() as c:
        return set(c.execute(select(chats.c.phone).where(chats.c.status == "stopped")).scalars())


def log(cid, type, actor, detail=""):
    with db.begin() as c:
        c.execute(insert(events).values(conv_id=cid, at=time.time(), type=type, actor=actor, detail=detail))


def timeline(cid):
    with db.connect() as c:
        rows = c.execute(select(events).where(events.c.conv_id == cid).order_by(events.c.id))
        return [dict(r._mapping) for r in rows]
