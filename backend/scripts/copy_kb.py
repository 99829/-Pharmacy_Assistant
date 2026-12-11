"""Copy the knowledge base (kb_documents + kb_chunks) from one database to another.

Rebuilding the KB from openFDA takes ~15 minutes; copying your local one to the
deployed Postgres takes seconds.

    python -m scripts.copy_kb --to "postgresql://user:pass@host/db?sslmode=require"
    (--from defaults to your local backend/pharma.sqlite)
"""

import argparse

from sqlalchemy import func, select, text

from app.config import BACKEND_DIR, Settings
from app.db.models import KbChunk, KbDocument
from app.db.session import build_engine

TABLES = [KbDocument.__table__, KbChunk.__table__]  # parents first


def copy_kb(source_url: str, target_url: str, batch: int = 200) -> dict[str, int]:
    source, target = build_engine(source_url), build_engine(target_url)
    counts = {}
    with source.connect() as src, target.begin() as dst:
        for table in reversed(TABLES):
            dst.execute(table.delete())  # replace, don't merge
        for table in TABLES:
            rows = [dict(r._mapping) for r in src.execute(select(table))]
            for i in range(0, len(rows), batch):
                dst.execute(table.insert(), rows[i:i + batch])
            counts[table.name] = len(rows)
            if target.dialect.name == "postgresql" and rows:
                # ids were copied as-is, so move the id sequence past them
                top = dst.scalar(select(func.max(table.c.id)))
                dst.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), {top})"))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="source", default=f"sqlite:///{(BACKEND_DIR / 'pharma.sqlite').as_posix()}")
    parser.add_argument("--to", dest="target", required=True)
    args = parser.parse_args(argv)
    # Settings() turns postgres:// into postgresql+psycopg://
    counts = copy_kb(Settings(database_url=args.source).database_url, Settings(database_url=args.target).database_url)
    print("Copied:", ", ".join(f"{name} {n}" for name, n in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
