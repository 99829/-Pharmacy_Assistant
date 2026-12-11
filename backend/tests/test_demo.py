"""Demo safety: reset keeps logins + knowledge base; chat is rate limited."""

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.api import admin_demo
from app.db.models import AdminUser, KbDocument, Order, Pharmacy
from tests.test_chat_api import send


def test_reset_keeps_logins_and_knowledge_base(seeded_engine):
    Session = sessionmaker(bind=seeded_engine, expire_on_commit=False)
    with Session() as db:
        db.add(KbDocument(ingredient_key="x", source="MANUAL", title="t", content_hash="h"))
        db.commit()
        admin_ids = set(db.scalars(select(AdminUser.id)))

    admin_demo._lock.acquire()  # the endpoint holds the lock; reset_demo releases it
    admin_demo.reset_demo(Session, months=0)

    assert admin_demo._status["error"] is None
    with Session() as db:
        assert set(db.scalars(select(AdminUser.id))) == admin_ids  # same users, tokens still valid
        assert db.scalar(select(func.count()).select_from(KbDocument)) == 1
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        assert db.scalar(select(func.count()).select_from(Pharmacy)) == 40


def test_chat_rate_limit(client, monkeypatch):
    monkeypatch.setattr("app.api.chat._process_and_push", lambda *a, **k: None)  # no LLM calls
    results = [send(client, f"hi {i}", f"rl{i}").json() for i in range(11)]
    assert sum(r["accepted"] for r in results) == 10
    assert results[-1]["limited"] == 1
