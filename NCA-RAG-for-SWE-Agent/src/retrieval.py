"""Document chunking, storage, and retrieval components for railway passenger rights."""

import re
from abc import ABC, abstractmethod
from typing import Optional, List, Any

from rank_bm25 import BM25Okapi

from chunking import Chunk


class RetrieverStrategy(ABC):
    """Abstract base class for chunk retrieval strategies."""

    def __init__(self, chunks: List[Chunk]):
        """
        Initialize the retrieval strategy with document chunks.

        Args:
            chunks: The corpus of Chunk objects to index and search over.
        """
        self.chunks = chunks

    @staticmethod
    @abstractmethod
    def _tokenize(text: str) -> List[str]:
        """
        Tokenize input text into a list of word tokens.

        Args:
            text: Raw input string.

        Returns:
            List of normalized string tokens.
        """

    @abstractmethod
    def _fit(self) -> Any:
        """
        Build and cache mathematical index structures (vocabulary, frequencies, index models).
        """

    @abstractmethod
    def retrieve(self, query: str, top_k: int = 3) -> List[Chunk]:
        """
        Score and retrieve the top-k most relevant chunks for a given query.

        Args:
            query: The search query string.
            top_k: Number of highest-ranking chunks to return.

        Returns:
            List of the top-k matching Chunk instances.
        """


class BM25Strategy(RetrieverStrategy):
    """Lexical retrieval strategy implementing the BM25 algorithm via rank-bm25."""

    def __init__(self, chunks: List[Chunk]):
        """
        Initialize and fit the BM25 index once for the given chunk corpus.

        Args:
            chunks: List of Chunk objects to index.
        """
        super().__init__(chunks)
        self._bm25_index: Optional[BM25Okapi] = None
        self._fit()

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        """
        Tokenize and lower-case text into alphanumeric words.

        Args:
            text: Raw input string.

        Returns:
            List of lower-case tokens.
        """
        return re.findall(r"\w+", text.lower())

    def _fit(self) -> BM25Okapi:
        """
        Build the BM25 index over the chunk corpus once and cache it in memory.

        Returns:
            The fitted BM25Okapi index instance.
        """
        if self._bm25_index is None:
            tokenized_corpus = [self._tokenize(chunk.text) for chunk in self.chunks]
            self._bm25_index = BM25Okapi(tokenized_corpus)
        assert self._bm25_index is not None
        return self._bm25_index

    def retrieve(self, query: str, top_k: int = 3) -> List[Chunk]:
        """
        Tokenize the query and retrieve top-k chunks using the pre-computed BM25 index.

        Args:
            query: The search query string.
            top_k: Number of highest-scoring chunks to return.

        Returns:
            List of top-k Chunk objects ranked by BM25 relevance.
        """
        if self._bm25_index is None:
            self._fit()

        query_tokens = self._tokenize(query)
        if not query_tokens:
            return self.chunks[:top_k]

        assert self._bm25_index is not None
        return self._bm25_index.get_top_n(query_tokens, self.chunks, n=top_k)


# ---------------------------------------------------------------------------
# Code-aware BM25
# ---------------------------------------------------------------------------

STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i if in into is it its me my of on or "
    "please should so than that the their them then there these this to use using was what when "
    "where which while who why will with without you your".split()
)
_RAW_TOKEN_RE = re.compile(r"(?<![\w-])-{1,2}[a-z0-9][\w-]*|[a-z0-9]+(?:[-_.][a-z0-9]+)*")
_RULE_CODE_RE = re.compile(r"^[a-z]{1,4}\d{2,4}$")


def is_code_like(token: str) -> bool:
    """True for CLI flags, compound config keys, rule codes and suppression comments."""
    return (
        token.startswith("-")
        or any(ch in token for ch in "-_.:")
        or bool(_RULE_CODE_RE.match(token))
    )


def code_tokenize(text: str) -> List[str]:
    """Lower-case tokens that keep flags and compound keys whole and also emit their parts.

    `--baseline-commit` -> `--baseline-commit`, `baseline-commit`, `baseline`, `commit`
    `lint.extend-select` -> `lint.extend-select`, `extend-select`, `lint`, `extend`, `select`
    `E501` -> `e501`. Common English stopwords are dropped (never flags or compounds).
    """
    tokens: List[str] = []
    for raw in _RAW_TOKEN_RE.findall(text.lower()):
        if raw.startswith("-"):
            tokens.append(raw)
            raw = raw.lstrip("-")
            if not raw:
                continue
        if any(ch in raw for ch in "-_."):
            tokens.append(raw)
            for dotted in raw.split("."):
                if dotted != raw and any(ch in dotted for ch in "-_"):
                    tokens.append(dotted)
            tokens.extend(p for p in re.split(r"[-_.]", raw) if p and p not in STOPWORDS)
        elif raw not in STOPWORDS:
            tokens.append(raw)
    return tokens


class CodeAwareBM25Strategy(RetrieverStrategy):
    """BM25Okapi over a code-aware tokenizer, with title/keys fields and an exact-key bonus.

    - Each chunk is indexed as text + title + keys repeated `key_boost` times.
    - Exact-key bonus: a code-like query token (flag, config key, rule code, suppression
      comment) that equals one of a chunk's `keys` ranks that chunk first. When no chunk in the
      corpus has keys, the bonus falls back to an exact token match in the chunk text.
    """

    def __init__(self, chunks: List[Chunk], key_boost: int = 3):
        super().__init__(chunks)
        self.key_boost = key_boost
        self._bm25_index: Optional[BM25Okapi] = None
        self._text_tokens: List[set] = []
        self._fit()

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return code_tokenize(text)

    def _doc_tokens(self, chunk: Chunk) -> List[str]:
        tokens = self._tokenize(chunk.text)
        title = getattr(chunk, "title", "")
        # The title is already the text prefix for heading-path chunkers; index it only once.
        if title and not chunk.text.startswith(f"[{title}]"):
            tokens += self._tokenize(title)
        for key in getattr(chunk, "keys", []) or []:
            tokens += self._tokenize(key) * self.key_boost
        return tokens

    def _fit(self) -> BM25Okapi:
        if self._bm25_index is None:
            corpus = [self._doc_tokens(c) for c in self.chunks]
            self._text_tokens = [set(self._tokenize(c.text)) for c in self.chunks]
            self._bm25_index = BM25Okapi([doc or ["<empty>"] for doc in corpus])
        return self._bm25_index

    def _bonus(self, query: str, query_tokens: List[str]) -> List[int]:
        """Number of exact code-like key matches per chunk."""
        code_tokens = {t for t in query_tokens if is_code_like(t)}
        q_norm = " ".join(query.lower().split())
        has_keys = any(getattr(c, "keys", None) for c in self.chunks)
        bonus = []
        for idx, chunk in enumerate(self.chunks):
            if has_keys:
                hits = 0
                for key in chunk.keys:
                    k = key.lower()
                    if (" " in k or ":" in k) and k in q_norm:
                        hits += 1
                    elif k in code_tokens or (k.startswith("-") and k.lstrip("-") in code_tokens):
                        hits += 1
                bonus.append(hits)
            else:
                bonus.append(len(code_tokens & self._text_tokens[idx]))
        return bonus

    def ranked(self, query: str) -> List[int]:
        """All chunk indices, best first."""
        query_tokens = self._tokenize(query)
        if not query_tokens:
            query_tokens = re.findall(r"\w+", query.lower())
        if not query_tokens:
            return list(range(len(self.chunks)))
        scores = self._fit().get_scores(query_tokens)
        bonus = self._bonus(query, query_tokens)
        return sorted(range(len(self.chunks)), key=lambda i: (-bonus[i], -scores[i], i))

    def retrieve(self, query: str, top_k: int = 3) -> List[Chunk]:
        return [self.chunks[i] for i in self.ranked(query)[:top_k]]


# ---------------------------------------------------------------------------
# Hybrid: code-aware BM25 + dense (fastembed) fused with reciprocal rank fusion
# ---------------------------------------------------------------------------

DENSE_MODEL_NAME = "BAAI/bge-small-en-v1.5"


class DenseIndexMissing(RuntimeError):
    """Raised when the dense model or the precomputed embeddings are not available."""


def load_dense_model(cache_dir: str, local_only: bool = True):
    """Load the fastembed model from the local cache (no silent fallback)."""
    try:
        from fastembed import TextEmbedding  # imported lazily: only dense combos install it
    except ImportError as exc:
        raise DenseIndexMissing(
            "fastembed is not installed; install requirements-dense.txt (install.sh does this "
            "for dense combos)."
        ) from exc
    try:
        return TextEmbedding(model_name=DENSE_MODEL_NAME, cache_dir=cache_dir,
                             local_files_only=local_only)
    except Exception as exc:  # noqa: BLE001 - surface any model loading problem clearly
        raise DenseIndexMissing(
            f"Could not load dense model {DENSE_MODEL_NAME} from {cache_dir}: {exc}. "
            "Run `python3 src/prewarm.py` first."
        ) from exc


class HybridRRFStrategy(RetrieverStrategy):
    """Reciprocal rank fusion of CodeAwareBM25 and dense cosine similarity.

    Args:
        chunks: the (tag-filtered) chunks to search.
        embeddings: mapping chunk_id -> unit-normalized vector (precomputed by prewarm.py).
        model: a loaded fastembed TextEmbedding used to embed queries.
        rrf_k: RRF constant. depth: how many top results from each side are fused.
    """

    def __init__(self, chunks: List[Chunk], embeddings: Any, model: Any,
                 rrf_k: int = 60, depth: int = 20):
        super().__init__(chunks)
        import numpy as np

        missing = [c.chunk_id for c in chunks if c.chunk_id not in embeddings]
        if missing:
            raise DenseIndexMissing(
                f"No precomputed embedding for {len(missing)} chunk(s) (e.g. {missing[0]}). "
                "The embedding cache does not match the chunk cache; run `python3 src/prewarm.py`."
            )
        self._np = np
        self.model = model
        self.rrf_k = rrf_k
        self.depth = depth
        self.lexical = CodeAwareBM25Strategy(chunks)
        self.matrix = np.stack([embeddings[c.chunk_id] for c in chunks]) if chunks else None

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return code_tokenize(text)

    def _fit(self) -> Any:
        return self.matrix

    def dense_ranked(self, query: str) -> List[int]:
        np = self._np
        q = np.asarray(next(iter(self.model.query_embed([query]))), dtype=np.float32)
        q = q / (np.linalg.norm(q) or 1.0)
        sims = self.matrix @ q
        return sorted(range(len(self.chunks)), key=lambda i: (-float(sims[i]), i))

    def ranked(self, query: str) -> List[int]:
        lexical = self.lexical.ranked(query)[: self.depth]
        dense = self.dense_ranked(query)[: self.depth]
        fused = {}
        for ranking in (lexical, dense):
            for rank, idx in enumerate(ranking, start=1):
                fused[idx] = fused.get(idx, 0.0) + 1.0 / (self.rrf_k + rank)
        lex_pos = {idx: pos for pos, idx in enumerate(lexical)}
        order = sorted(fused, key=lambda i: (-fused[i], lex_pos.get(i, len(lexical)), i))
        rest = [i for i in range(len(self.chunks)) if i not in fused]
        return order + rest

    def retrieve(self, query: str, top_k: int = 3) -> List[Chunk]:
        return [self.chunks[i] for i in self.ranked(query)[:top_k]]
