#!/usr/bin/env python3
"""The active chunking x retrieval combo. Each `combo/<chunker>__<retriever>` branch only edits
the two constants below.

Default: mdh23 + bm25code, the winner of the Dec 2026 comparison of 8 lexical combos on the first
3 SWE-bench Verified issues (Markdown sections split on ##/###, code-aware BM25 with a title/keys
field and an exact-key bonus).

Environment overrides (offline evaluation only): RAG_CHUNKER, RAG_RETRIEVER.

CLI:
  python3 src/combo.py --name          prints <chunker>__<retriever>
  python3 src/combo.py --needs-dense   exits 0 if the retriever needs embeddings, else 1
"""

import os
import sys

ACTIVE_CHUNKER = "mdh23"
ACTIVE_RETRIEVER = "bm25code"

# Retrievers that need the dense model and precomputed embeddings (stdlib-only module).
DENSE_RETRIEVERS = frozenset({"hybrid"})


def active_chunker() -> str:
    return os.environ.get("RAG_CHUNKER") or ACTIVE_CHUNKER


def active_retriever() -> str:
    return os.environ.get("RAG_RETRIEVER") or ACTIVE_RETRIEVER


def combo_name() -> str:
    return f"{active_chunker()}__{active_retriever()}"


def needs_dense() -> bool:
    return active_retriever() in DENSE_RETRIEVERS


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--name"]:
        print(combo_name())
        sys.exit(0)
    if args == ["--needs-dense"]:
        sys.exit(0 if needs_dense() else 1)
    print(__doc__.strip(), file=sys.stderr)
    sys.exit(2)
