"""Work after every successful scan: relationships, generated pages, documentation health."""
from __future__ import annotations

from pathlib import Path

from . import docs, health, relations, search


def refresh(db_path: Path) -> dict:
    edges = relations.rebuild(db_path)
    pages = docs.generate(db_path)
    scored = health.recompute(db_path)
    indexed = search.reindex_all(db_path)
    return {**edges, **pages, **scored, "indexed": indexed}
