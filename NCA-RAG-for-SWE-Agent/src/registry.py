"""Name -> strategy registry for chunkers and retrievers, plus cached chunk loading."""

import json
from typing import Callable, Dict, List, Optional

from chunk_store import ChunkStore
from chunking import (Chunk, ChunkingStrategy, CliDocChunker, HeaderPathChunker,
                      MarkdownHeaderChunker, SlidingWindowChunker)
from combo import DENSE_RETRIEVERS, active_chunker, active_retriever
from constants import (DOCUMENTS, FASTEMBED_CACHE_DIR, chunks_cache_path, embedding_ids_path,
                       embeddings_cache_path)
from retrieval import (BM25Strategy, CodeAwareBM25Strategy, DenseIndexMissing, HybridRRFStrategy,
                       RetrieverStrategy, load_dense_model)

CHUNKERS: Dict[str, Callable[[], ChunkingStrategy]] = {
    "mdh23": lambda: MarkdownHeaderChunker(),
    "mdh23ctx": lambda: HeaderPathChunker(max_words=300, overlap_words=50),
    "clidoc": lambda: CliDocChunker(max_words=300, overlap_words=50),
    "win300": lambda: SlidingWindowChunker(window_words=300, overlap_words=60),
}

RETRIEVERS = ("bm25", "bm25code", "hybrid")


def _check(name: str, valid) -> None:
    if name not in valid:
        raise ValueError(f"Unknown strategy {name!r}. Valid names: {', '.join(valid)}")


def get_chunker(name: Optional[str] = None) -> ChunkingStrategy:
    name = name or active_chunker()
    _check(name, CHUNKERS)
    return CHUNKERS[name]()


def build_chunks(chunker: Optional[str] = None) -> List[Chunk]:
    return get_chunker(chunker).chunk(DOCUMENTS)


def load_chunks(chunker: Optional[str] = None, force: bool = False) -> List[Chunk]:
    """Load the chunk cache for a chunker, building it if missing (or if force)."""
    chunker = chunker or active_chunker()
    _check(chunker, CHUNKERS)
    path = chunks_cache_path(chunker)
    store = ChunkStore()
    if not force:
        try:
            return store.load(path)
        except FileNotFoundError:
            pass
    chunks = build_chunks(chunker)
    store.store(chunks, path)
    return chunks


def load_embeddings(chunker: Optional[str] = None) -> Dict[str, "object"]:
    """chunk_id -> vector, from the cache written by prewarm.py. Raises if missing."""
    import numpy as np

    chunker = chunker or active_chunker()
    emb_path, ids_path = embeddings_cache_path(chunker), embedding_ids_path(chunker)
    if not emb_path.is_file() or not ids_path.is_file():
        raise DenseIndexMissing(
            f"Dense embeddings not found at {emb_path}. Run `python3 src/prewarm.py` first "
            "(install.sh does this for dense combos)."
        )
    matrix = np.load(emb_path)
    ids = json.loads(ids_path.read_text())
    return {cid: matrix[i] for i, cid in enumerate(ids)}


def get_retriever(chunks: List[Chunk], name: Optional[str] = None,
                  chunker: Optional[str] = None) -> RetrieverStrategy:
    name = name or active_retriever()
    _check(name, RETRIEVERS)
    if name == "bm25":
        return BM25Strategy(chunks)
    if name == "bm25code":
        return CodeAwareBM25Strategy(chunks)
    assert name in DENSE_RETRIEVERS
    chunker = chunker or active_chunker()
    if chunker not in _EMBEDDINGS:
        _EMBEDDINGS[chunker] = load_embeddings(chunker)
    if "model" not in _DENSE_MODEL:
        _DENSE_MODEL["model"] = load_dense_model(str(FASTEMBED_CACHE_DIR), local_only=True)
    return HybridRRFStrategy(chunks, embeddings=_EMBEDDINGS[chunker], model=_DENSE_MODEL["model"])


# Per-process caches (one rag_tool call loads each once; the offline eval reuses them).
_EMBEDDINGS: Dict[str, Dict[str, object]] = {}
_DENSE_MODEL: Dict[str, object] = {}
