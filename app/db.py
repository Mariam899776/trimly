"""Database models. SQLite locally, Postgres in production (DATABASE_URL)."""
import os
from datetime import datetime

from sqlalchemy import (Boolean, Column, DateTime, ForeignKey, Index, Integer,
                        String, create_engine)
from sqlalchemy.orm import declarative_base, sessionmaker

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.utcnow()


class Link(Base):
    __tablename__ = "links"
    id = Column(Integer, primary_key=True)
    code = Column(String(40), unique=True, nullable=False, index=True)
    url = Column(String(2048), nullable=False)
    token_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=True)
    max_clicks = Column(Integer, nullable=True)
    clicks = Column(Integer, default=0, nullable=False)
    disabled = Column(Boolean, default=False, nullable=False)
    disabled_reason = Column(String(40), nullable=True)
    creator_hash = Column(String(64), nullable=True)


class Click(Base):
    __tablename__ = "clicks"
    id = Column(Integer, primary_key=True)
    link_id = Column(Integer, ForeignKey("links.id", ondelete="CASCADE"), nullable=False)
    ts = Column(DateTime, default=utcnow, nullable=False)
    visitor = Column(String(16), nullable=False)  # daily-rotating anonymous hash
    referrer = Column(String(255), nullable=True)  # host only
    browser = Column(String(30), nullable=True)
    os = Column(String(30), nullable=True)
    device = Column(String(20), nullable=True)
    is_bot = Column(Boolean, default=False, nullable=False)
    __table_args__ = (Index("ix_clicks_link_ts", "link_id", "ts"),)


class Report(Base):
    __tablename__ = "reports"
    id = Column(Integer, primary_key=True)
    link_id = Column(Integer, ForeignKey("links.id", ondelete="CASCADE"), nullable=False)
    reporter = Column(String(64), nullable=False)
    reason = Column(String(200), nullable=True)
    ts = Column(DateTime, default=utcnow, nullable=False)


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String(40), primary_key=True)
    value = Column(String(400), nullable=False)


def make_engine(url: str | None = None):
    url = url or os.environ.get("DATABASE_URL", "sqlite:///trimly.db")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs.update(pool_size=5, max_overflow=10)
    eng = create_engine(url, **kwargs)
    schema = os.environ.get("DB_SCHEMA")
    if schema and not url.startswith("sqlite"):
        # lets several small apps share one Postgres instance, each in its own schema
        from sqlalchemy import event

        @event.listens_for(eng, "connect")
        def _set_schema(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            cur.execute(f'SET search_path TO "{schema}"')
            cur.close()
            dbapi_conn.commit()
    return eng


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(eng=None):
    try:
        Base.metadata.create_all(eng or engine)
    except Exception:  # two workers racing to create tables
        Base.metadata.create_all(eng or engine)
