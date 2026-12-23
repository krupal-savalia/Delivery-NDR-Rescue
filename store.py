"""Two tables. SQLite locally; set DATABASE_URL to Postgres when deployed."""
import os
import time

from sqlalchemy import JSON, Column, Float, Integer, MetaData, String, Table, create_engine, delete, insert, select

url = os.getenv("DATABASE_URL", "sqlite:///app.db").replace("postgresql://", "postgresql+psycopg://")
db = create_engine(url, pool_pre_ping=True)
meta = MetaData()
convs = Table("convs", meta, Column("id", String, primary_key=True), Column("data", JSON))
events = Table("timeline", meta, Column("id", Integer, primary_key=True), Column("conv_id", String, index=True),
               Column("at", Float), Column("type", String), Column("actor", String), Column("detail", String))
meta.create_all(db)


def save(cid, data):
    with db.begin() as c:
        c.execute(delete(convs).where(convs.c.id == cid))
        c.execute(insert(convs).values(id=cid, data=data))


def load(cid):
    with db.connect() as c:
        return c.execute(select(convs.c.data).where(convs.c.id == cid)).scalar()


def all_convs():
    with db.connect() as c:
        return c.execute(select(convs)).all()


def log(cid, type, actor, detail=""):
    with db.begin() as c:
        c.execute(insert(events).values(conv_id=cid, at=time.time(), type=type, actor=actor, detail=detail))


def timeline(cid):
    with db.connect() as c:
        rows = c.execute(select(events).where(events.c.conv_id == cid).order_by(events.c.id))
        return [dict(r._mapping) for r in rows]
