#!/usr/bin/env python3
"""Unit checks for every chunker, plus a chunk-store stats table.

Run from the repo root: python3 tests/check_chunkers.py
Checks: no empty chunk, tags preserved, unique ids, no chunk over 450 words (except mdh23).
"""

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from chunking import word_count  # noqa: E402
from constants import DOCUMENTS  # noqa: E402
from registry import CHUNKERS, build_chunks  # noqa: E402

MAX_WORDS = 450


def main() -> int:
    failures = []
    doc_tags = {d["doc_id"]: d["tags"] for d in DOCUMENTS}
    rows = []
    for name in CHUNKERS:
        chunks = build_chunks(name)
        words = [word_count(c.text) for c in chunks]
        ids = [c.chunk_id for c in chunks]
        if len(set(ids)) != len(ids):
            failures.append(f"{name}: duplicate chunk ids")
        for c, w in zip(chunks, words):
            if not c.text.strip():
                failures.append(f"{name}: empty chunk {c.chunk_id}")
            if c.tags != doc_tags[c.doc_id]:
                failures.append(f"{name}: tags changed on {c.chunk_id}: {c.tags}")
            if name != "mdh23" and w > MAX_WORDS:
                failures.append(f"{name}: {c.chunk_id} has {w} words (> {MAX_WORDS})")
        if {c.doc_id for c in chunks} != set(doc_tags):
            failures.append(f"{name}: some documents produced no chunks")
        rows.append((name, len(chunks), int(statistics.median(words)), max(words), sum(words)))

    print("| chunker | chunks | median words | max words | total stored words |")
    print("|---|---:|---:|---:|---:|")
    for row in rows:
        print("| {} | {} | {} | {} | {} |".format(*row))
    if failures:
        print("\nFAILED:")
        for f in failures:
            print(" -", f)
        return 1
    print("\nAll chunker checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
