"""
Storage layer. SQLite for local/dev; swap DATABASE_URL to Postgres for
a persistent production deploy (Cloud Run's local disk is ephemeral).
"""
from sqlalchemy import create_engine, Column, String, Float, Text, DateTime
from sqlalchemy.orm import declarative_base, sessionmaker
from datetime import datetime, timezone

from app.config import DATABASE_URL

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


class Document(Base):
    __tablename__ = "documents"

    id = Column(String, primary_key=True)
    filename = Column(String, nullable=False)
    status = Column(String, nullable=False)  # auto_approved | pending_review | blocked | approved
    extracted_json = Column(Text, nullable=True)
    reviewed_json = Column(Text, nullable=True)
    flagged_fields = Column(Text, nullable=True)  # comma-separated
    blocked_reason = Column(Text, nullable=True)
    image_path = Column(String, nullable=True)
    cost_usd = Column(Float, default=0.0)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def init_db():
    Base.metadata.create_all(bind=engine)


def get_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
