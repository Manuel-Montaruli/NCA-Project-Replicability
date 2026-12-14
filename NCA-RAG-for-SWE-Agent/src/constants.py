import hashlib
from pathlib import Path
from typing import List, Dict, Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DOCS_DIR = PROJECT_ROOT / "docs"

RUFF_DOCS_DIR = DOCS_DIR / "ruff"

RUFF_FORMATTER_FILE = RUFF_DOCS_DIR / "formatter.md"
RUFF_LINTER_FILE = RUFF_DOCS_DIR / "linter.md"

SEMGREP_DOCS_DIR = DOCS_DIR / "semgrep"

SEMGREP_CLIDOCS_FILE = SEMGREP_DOCS_DIR / "semgrepCLI.md"

OUTPUT_DIR = PROJECT_ROOT / "output"
FASTEMBED_CACHE_DIR = OUTPUT_DIR / "fastembed_cache"

DOCUMENTS: List[Dict[str, Any]] = [
    {"doc_id": "1",
     "tags": ["semgrep"],
     "text": SEMGREP_CLIDOCS_FILE.read_text(encoding="utf-8")},
    {"doc_id": "2",
     "tags": ["ruff", "check"],
     "text": RUFF_LINTER_FILE.read_text(encoding="utf-8")},
    {"doc_id": "3",
     "tags": ["ruff", "format"],
     "text": RUFF_FORMATTER_FILE.read_text(encoding="utf-8")},
]


def docs_sha8() -> str:
    """First 8 hex digits of the SHA-256 of the three docs, so caches follow doc changes."""
    digest = hashlib.sha256()
    for doc in DOCUMENTS:
        digest.update(doc["text"].encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()[:8]


def chunks_cache_path(chunker: str) -> Path:
    """Chunk cache keyed by chunker and docs, e.g. output/chunks__clidoc__1a2b3c4d.pkl."""
    return OUTPUT_DIR / f"chunks__{chunker}__{docs_sha8()}.pkl"


def embeddings_cache_path(chunker: str) -> Path:
    """Dense embedding cache for a chunker, e.g. output/emb__clidoc__1a2b3c4d.npy."""
    return OUTPUT_DIR / f"emb__{chunker}__{docs_sha8()}.npy"


def embedding_ids_path(chunker: str) -> Path:
    """Chunk ids, in row order, for the embedding matrix."""
    return OUTPUT_DIR / f"emb__{chunker}__{docs_sha8()}.ids.json"
