#!/usr/bin/env python3
"""Install-time warm-up for rag_tool (run by install.sh, inside each container).

- Builds the chunk cache for the active chunker.
- For dense retrievers: downloads the embedding model into output/fastembed_cache and writes
  output/emb__<chunker>__<docs_sha8>.npy (+ .ids.json).

Exits non-zero on failure so install.sh can print "rag_tool prewarm FAILED".
"""

import json
import sys
import time

from combo import active_chunker, combo_name, needs_dense
from constants import FASTEMBED_CACHE_DIR, embedding_ids_path, embeddings_cache_path
from registry import load_chunks


def build_embeddings(chunker: str) -> int:
    import numpy as np

    from retrieval import load_dense_model

    chunks = load_chunks(chunker)
    FASTEMBED_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    model = load_dense_model(str(FASTEMBED_CACHE_DIR), local_only=False)
    vectors = np.asarray(list(model.passage_embed([c.text for c in chunks])), dtype=np.float32)
    vectors /= np.clip(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12, None)
    np.save(embeddings_cache_path(chunker), vectors)
    embedding_ids_path(chunker).write_text(json.dumps([c.chunk_id for c in chunks]))
    # Make sure query-time loading works offline from the local cache.
    load_dense_model(str(FASTEMBED_CACHE_DIR), local_only=True)
    return len(chunks)


def main() -> int:
    start = time.time()
    chunker = active_chunker()
    chunks = load_chunks(chunker)
    msg = f"rag_tool prewarm: combo={combo_name()} chunks={len(chunks)}"
    if needs_dense():
        n = build_embeddings(chunker)
        msg += f" embeddings={n}"
    print(f"{msg} ({time.time() - start:.1f}s)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - report any failure to install.sh
        print(f"rag_tool prewarm error: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
