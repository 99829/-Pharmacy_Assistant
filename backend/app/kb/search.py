"""Hybrid retrieval: embeddings (meaning) + BM25 (exact words), fused with RRF.

The vector index is a NumPy matrix of normalised bge-small embeddings loaded
from kb_chunks (fine for a few thousand chunks; swap for Chroma/pgvector at scale).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import KbChunk, KbDocument

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_DIR = Path(__file__).resolve().parents[2] / "data" / "models"
RRF_K = 60
BM25_WEIGHT = 0.5  # keyword votes count half: Hinglish/generic words made full weight worse (see evals)
MIN_SCORE = 0.60  # relevance gate: off-topic max 0.56, real questions mostly >= 0.70 (evals/run_rag.py)
DEFAULT_MODE = "dense"  # evals: dense Hit@4 0.96 vs hybrid 0.88 (ingredient filter already covers exact names)


@lru_cache
def embedder():
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_DIR))


@dataclass
class Hit:
    chunk_id: int
    ingredient_key: str
    section: str
    text: str
    title: str
    url: str | None
    label_date: str | None
    dense: float  # cosine similarity
    score: float  # fused RRF score


class _Index:
    def __init__(self, db: Session) -> None:
        rows = db.execute(
            select(KbChunk.id, KbChunk.ingredient_key, KbChunk.section, KbChunk.text, KbChunk.embedding,
                   KbDocument.title, KbDocument.url, KbDocument.label_date)
            .join(KbDocument).where(KbChunk.embedding.is_not(None)).order_by(KbChunk.id)
        ).all()
        self.rows = rows
        self.vectors = (np.vstack([np.frombuffer(r.embedding, dtype=np.float32) for r in rows])
                        if rows else np.zeros((0, 384), dtype=np.float32))


_cache: dict[str, object] = {}


def index(db: Session) -> _Index:
    """Rebuilt only when chunks change (count + max id)."""
    version = tuple(db.execute(select(func.count(KbChunk.id), func.max(KbChunk.id))
                               .where(KbChunk.embedding.is_not(None))).one())
    if _cache.get("version") != version:
        _cache.update(version=version, index=_Index(db))
    return _cache["index"]


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def retrieve(db: Session, query: str, *, ingredient_keys: list[str] | None = None,
             sections: list[str] | None = None, k: int = 4, mode: str = DEFAULT_MODE,
             gate: bool = True) -> list[Hit]:
    idx = index(db)
    candidates = [i for i, r in enumerate(idx.rows)
                  if (not ingredient_keys or r.ingredient_key in ingredient_keys)
                  and (not sections or r.section in sections)]
    if not candidates:
        return []

    qvec = np.asarray(next(iter(embedder().query_embed([query]))), dtype=np.float32)
    qvec /= np.linalg.norm(qvec)
    dense = idx.vectors[candidates] @ qvec  # cosine (vectors are normalised)
    dense_rank = {candidates[i]: r for r, i in enumerate(np.argsort(-dense)[:20])}

    bm25 = BM25Okapi([_tokens(idx.rows[i].text) for i in candidates])
    bm_scores = bm25.get_scores(_tokens(query))
    bm_rank = {candidates[i]: r for r, i in enumerate(np.argsort(-bm_scores)[:20]) if bm_scores[i] > 0}

    fused: dict[int, float] = {}
    if mode in ("hybrid", "dense"):
        for i, r in dense_rank.items():
            fused[i] = fused.get(i, 0) + 1 / (RRF_K + r)
    if mode in ("hybrid", "bm25"):
        for i, r in bm_rank.items():
            fused[i] = fused.get(i, 0) + (BM25_WEIGHT if mode == "hybrid" else 1) / (RRF_K + r)

    cos = dict(zip(candidates, dense.tolist(), strict=True))
    top = sorted(fused, key=fused.get, reverse=True)[:k]
    if gate and (not top or max(cos[i] for i in top) < MIN_SCORE):
        return []  # nothing relevant enough: better to say "not available" than guess
    return [Hit(chunk_id=idx.rows[i].id, ingredient_key=idx.rows[i].ingredient_key, section=idx.rows[i].section,
                text=idx.rows[i].text, title=idx.rows[i].title, url=idx.rows[i].url,
                label_date=idx.rows[i].label_date, dense=round(cos[i], 3), score=round(fused[i], 4))
            for i in top]
