"""Turn SQLite documents into retrieval chunks.

* Reviews are short, so 1 review = 1 chunk: the citation ID maps to exactly what the
  student wrote.
* Tips / menu text longer than ``max_chars`` are split on sentence boundaries; sub-chunks
  get IDs ``T7.1``, ``T7.2``...
* ``embed_text`` = contextual header (place name, type, area, doc type) + text. It is
  *not* used by default: in eval/retrieval_bench.md it lowered nDCG@10 for both BM25 and
  dense (the header dilutes short reviews, and retrieval is always scoped to filtered
  place IDs, so place-name matching is not needed). Kept as an option (``FF_EMBED_HEADER``).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

MAX_CHARS = 800  # ~200 tokens
_SENT_SPLIT = re.compile(r"(?<=[.!?;])\s+")


@dataclass
class Chunk:
    chunk_id: str            # cite_id or cite_id.n
    doc_id: int
    place_id: int
    text: str                # raw text shown to users / LLM
    embed_text: str          # text with contextual header, used for indexing
    payload: dict[str, Any] = field(default_factory=dict)


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """Greedy sentence packing into pieces of at most ``max_chars`` (a single long
    sentence is kept whole rather than cut mid-word)."""
    if len(text) <= max_chars:
        return [text]
    pieces, cur = [], ""
    for sent in _SENT_SPLIT.split(text):
        if cur and len(cur) + 1 + len(sent) > max_chars:
            pieces.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        pieces.append(cur)
    return pieces


def chunks_from_row(row: sqlite3.Row, max_chars: int = MAX_CHARS) -> list[Chunk]:
    """Build chunks for one ``iter_documents`` row (documents joined with places)."""
    header = f"{row['place_name']} ({row['place_type']}, {row['area']}) - {row['doc_type']}: "
    payload = {
        "doc_id": row["id"],
        "cite_id": row["cite_id"],
        "place_id": row["place_id"],
        "place_name": row["place_name"],
        "place_type": row["place_type"],
        "module": row["module"],
        "campus": row["campus"],
        "doc_type": row["doc_type"],
        "aspects": json.loads(row["aspects"]),
        "sentiment": row["sentiment"],
        "rating": row["rating"],
        "author_kind": row["author_kind"],
        "created_at": row["created_at"],
        "synthetic": bool(row["synthetic"]),
    }
    pieces = [row["text"]] if row["doc_type"] == "review" else split_text(row["text"], max_chars)
    out = []
    for i, piece in enumerate(pieces, start=1):
        cid = row["cite_id"] if len(pieces) == 1 else f"{row['cite_id']}.{i}"
        out.append(Chunk(cid, row["id"], row["place_id"], piece, header + piece,
                         {**payload, "chunk_id": cid, "text": piece}))
    return out
