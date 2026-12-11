"""Knowledge base admin: documents, coverage, chunk viewer, and the Ask playground."""

from __future__ import annotations

import time

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agent.graph import _lookup
from app.agent.understanding import llm_understand
from app.api.deps import ERROR_RESPONSES, DbSession
from app.auth import CurrentUser
from app.db.models import Ingredient, KbChunk, KbDocument
from app.errors import NotFoundError, RateLimitedError
from app.kb.answer import INFO_SECTIONS, build_query, format_answer, grounded_answer, ingredients_of, llm_generate, safety_reply
from app.kb.search import MIN_SCORE, retrieve
from app.ratelimit import ask_limiter

router = APIRouter(prefix="/api/admin/kb", tags=["admin: knowledge base"], responses=ERROR_RESPONSES)


@router.get("/documents")
def documents(db: DbSession):
    rows = db.execute(select(KbDocument, func.count(KbChunk.id)).outerjoin(KbChunk)
                      .group_by(KbDocument.id).order_by(KbDocument.ingredient_key)).all()
    return [{"id": d.id, "ingredient_key": d.ingredient_key, "source": d.source, "title": d.title, "url": d.url,
             "label_date": d.label_date, "fetched_at": d.fetched_at.isoformat(), "chunks": n} for d, n in rows]


@router.get("/coverage")
def coverage(db: DbSession):
    covered = set(db.scalars(select(KbDocument.ingredient_key).distinct()))
    names = list(db.scalars(select(Ingredient.name).order_by(Ingredient.name)))
    return {"ingredients": len(names), "covered": len([n for n in names if n in covered]),
            "missing": [n for n in names if n not in covered],
            "chunks": db.scalar(select(func.count(KbChunk.id)))}


@router.get("/documents/{document_id}/chunks")
def chunks(document_id: int, db: DbSession):
    if db.get(KbDocument, document_id) is None:
        raise NotFoundError("Document not found", document_id=document_id)
    rows = db.scalars(select(KbChunk).where(KbChunk.document_id == document_id).order_by(KbChunk.section, KbChunk.chunk_index))
    return [{"id": c.id, "section": c.section, "chunk_index": c.chunk_index, "text": c.text} for c in rows]


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@router.post("/ask")
def ask(body: AskIn, db: DbSession, user: CurrentUser):
    """Playground: shows every step (understanding → query → retrieved chunks with scores → answer)."""
    if not ask_limiter.allow(f"user:{user.id}"):
        raise RateLimitedError("Too many questions in a minute. Please wait a moment.")
    started = time.perf_counter()
    if (safe := safety_reply(body.question)) is not None:
        return {"answer": safe, "steps": {"safety": True}}
    u, usage = llm_understand(body.question, "state=IDLE")
    meds, _ = _lookup(db, [i.raw_name for i in u.items])
    ingredients = ingredients_of(db, meds)
    keys = [i.name for i in ingredients] or None
    sections = sorted({s for t in u.info_types for s in INFO_SECTIONS.get(t, [])}) or None
    query = build_query(body.question, ingredients, list(u.info_types))
    candidates = retrieve(db, query, ingredient_keys=keys, sections=sections, k=6, gate=False)
    hits = [h for h in candidates[:4]] if candidates and max(h.dense for h in candidates[:4]) >= MIN_SCORE else []
    answer, gen_usage = (grounded_answer(body.question, hits, llm_generate) if hits else (None, {}))
    return {
        "answer": format_answer(answer, hits) if answer else "Not available: no relevant label text passed the relevance gate.",
        "steps": {
            "understanding": u.model_dump(), "medicines": [m.name for m in meds], "ingredients": keys,
            "sections": sections, "query": query, "min_score": MIN_SCORE, "gate_passed": bool(hits),
            "retrieved": [{"chunk_id": h.chunk_id, "ingredient": h.ingredient_key, "section": h.section,
                           "cosine": h.dense, "rrf": h.score, "text": h.text} for h in candidates],
            "tokens": {"understand": usage, "generate": gen_usage},
            "total_ms": round((time.perf_counter() - started) * 1000),
        },
    }
