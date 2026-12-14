#!/usr/bin/env python3
"""Build the chunk cache for a chunker (default: the active combo's chunker) and print stats.

Usage: python3 src/process_docs.py [--chunker NAME] [--force]
"""

import argparse
import statistics
from typing import List

from chunking import Chunk, word_count
from combo import active_chunker
from constants import chunks_cache_path
from registry import CHUNKERS, load_chunks


def chunk_stats(chunks: List[Chunk]) -> dict:
    words = [word_count(c.text) for c in chunks]
    return {
        "chunks": len(chunks),
        "median_words": int(statistics.median(words)) if words else 0,
        "max_words": max(words) if words else 0,
        "total_words": sum(words),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunker", default=None, choices=sorted(CHUNKERS))
    parser.add_argument("--force", action="store_true", help="Rebuild even if the cache exists.")
    args = parser.parse_args()

    chunker = args.chunker or active_chunker()
    chunks = load_chunks(chunker, force=args.force)
    stats = chunk_stats(chunks)
    print(f"{chunker}: {stats} -> {chunks_cache_path(chunker)}")


if __name__ == '__main__':
    main()
