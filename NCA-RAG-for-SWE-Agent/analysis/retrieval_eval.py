#!/usr/bin/env python3
"""Offline retrieval eval for every chunker x retriever combo (no Docker, no agent).

Usage (repo root; hybrid combos need fastembed):
  python3 analysis/retrieval_eval.py [--gold analysis/gold_queries.json]
                                     [--out analysis/results/retrieval_eval.json] [--combos a__b,...]

Per combo: hit@1, hit@3, MRR@3 and mean returned words for the top 3 chunks, with the query's
tags applied (as the agent is told to). hit@3_notags repeats hit@3 without tag filtering.
A hit means a top-k chunk contains the `expect` string. Combos that return more than
1,500 words per query on average are flagged: one giant chunk "hits" almost everything.
"""

import argparse
import json
import re
import sys
from itertools import product
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from chunking import Chunk, word_count  # noqa: E402
from constants import DOCUMENTS, embeddings_cache_path  # noqa: E402
from registry import CHUNKERS, RETRIEVERS, build_chunks, get_retriever  # noqa: E402

TOP_K = 3
WORDS_FLAG = 1500


def expect_re(expect: str) -> re.Pattern:
    return re.compile(r"(?<![\w-])" + re.escape(expect) + r"(?![\w-])", re.IGNORECASE)


def first_hit(results: List[Chunk], pattern: re.Pattern) -> int:
    for rank, chunk in enumerate(results, start=1):
        if pattern.search(chunk.text):
            return rank
    return 0


def filter_tags(chunks: List[Chunk], tags: List[str]) -> List[Chunk]:
    return [c for c in chunks if all(t in {x.lower() for x in c.tags} for t in tags)]


def ensure_embeddings(chunker: str) -> None:
    if not embeddings_cache_path(chunker).is_file():
        import os

        os.environ["RAG_CHUNKER"] = chunker
        from prewarm import build_embeddings

        build_embeddings(chunker)


def eval_combo(chunker: str, retriever: str, queries: List[Dict[str, Any]],
               chunks: List[Chunk]) -> Dict[str, Any]:
    per_query = []
    for q in queries:
        pattern = expect_re(q["expect"])
        tagged = filter_tags(chunks, q.get("tags", []))
        results = get_retriever(tagged, retriever, chunker).retrieve(q["query"], top_k=min(TOP_K, len(tagged)))
        rank = first_hit(results, pattern)
        untagged = get_retriever(chunks, retriever, chunker).retrieve(q["query"], top_k=TOP_K)
        per_query.append({
            "query": q["query"], "tool": q.get("tool"), "expect": q["expect"], "rank": rank,
            "rank_notags": first_hit(untagged, pattern),
            "words": sum(word_count(c.text) for c in results),
            "top_ids": [c.chunk_id for c in results],
        })
    n = len(per_query)
    mean_words = sum(r["words"] for r in per_query) / n
    return {
        "combo": f"{chunker}__{retriever}",
        "hit@1": round(sum(r["rank"] == 1 for r in per_query) / n, 3),
        "hit@3": round(sum(r["rank"] > 0 for r in per_query) / n, 3),
        "mrr@3": round(sum(1 / r["rank"] for r in per_query if r["rank"]) / n, 3),
        "hit@3_notags": round(sum(r["rank_notags"] > 0 for r in per_query) / n, 3),
        "mean_words": round(mean_words, 1),
        "over_1500_words": mean_words > WORDS_FLAG,
        "queries": per_query,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gold", type=Path, default=ROOT / "analysis" / "gold_queries.json")
    ap.add_argument("--out", type=Path, default=ROOT / "analysis" / "results" / "retrieval_eval.json")
    ap.add_argument("--combos", default="", help="Comma-separated combos (default: all 12).")
    args = ap.parse_args()

    queries = json.loads(args.gold.read_text())["queries"]
    corpus = "\n".join(d["text"] for d in DOCUMENTS)
    missing = [q["expect"] for q in queries if not expect_re(q["expect"]).search(corpus)]
    assert not missing, f"expect strings not found in the docs: {missing}"

    combos = [tuple(c.split("__")) for c in args.combos.split(",") if c] or list(product(CHUNKERS, RETRIEVERS))
    results = []
    for chunker, retriever in combos:
        chunks = build_chunks(chunker)
        if retriever == "hybrid":
            ensure_embeddings(chunker)
        results.append(eval_combo(chunker, retriever, queries, chunks))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"top_k": TOP_K, "n_queries": len(queries), "results": results}, indent=2))

    print(f"Offline retrieval eval: {len(queries)} queries, top {TOP_K}\n")
    print("| combo | hit@1 | hit@3 | MRR@3 | hit@3 no tags | mean returned words |")
    print("|---|---:|---:|---:|---:|---:|")
    for r in sorted(results, key=lambda r: (-r["hit@3"], -r["mrr@3"], r["mean_words"])):
        flag = " ⚠ >1500" if r["over_1500_words"] else ""
        print(f"| {r['combo']} | {r['hit@1']} | {r['hit@3']} | {r['mrr@3']} | {r['hit@3_notags']} | {r['mean_words']}{flag} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
